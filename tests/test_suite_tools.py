"""forge new, the MCP tool server, and the SDK bridge/API-dump transports."""
import io
import json
from pathlib import Path

import pytest

from addon_forge import bridge, mcp_server, wowapi
from addon_forge.config import Config
from addon_forge.headless import run_specs
from addon_forge.scaffold import new_addon
from addon_forge.scenario_plan import load_plan
from addon_forge.validate import check_addon, is_valid


@pytest.fixture(autouse=True)
def no_client_dump(monkeypatch, tmp_path):
    monkeypatch.setattr(wowapi, "DUMP_PATH", tmp_path / "no-dump.txt")


def test_scaffold_passes_static_offline_and_plan_validation(tmp_path):
    made = new_addon("RaidTimer", root=tmp_path)
    addon = Path(made["addon"])
    assert is_valid(check_addon(addon)), check_addon(addon)
    result = run_specs(addon)
    assert result["status"] == "passed", result
    assert result["tests"] == 10   # 5 tests (one the layout test of FR-2.11), each in enUS and deDE (FR-4.12)
    plan = load_plan(Path(made["plan"]))
    assert {c["type"] for c in plan["checks"]} >= {"frame_visible", "global_equals", "no_lua_errors"}
    with pytest.raises(FileExistsError):
        new_addon("RaidTimer", root=tmp_path)
    with pytest.raises(ValueError):
        new_addon("../Escape", root=tmp_path)


def rpc_session(tmp_path, *messages, allow=False):
    out = io.StringIO()
    lines = "\n".join(json.dumps(m) for m in messages) + "\n"
    mcp_server.serve(tmp_path, tmp_path / "forge.toml", allow_fixtures=allow,
                     stdin=io.StringIO(lines), stdout=out)
    return [json.loads(line) for line in out.getvalue().splitlines()]


def call(i, tool, **arguments):
    return {"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": tool, "arguments": arguments}}


def test_mcp_handshake_lists_tools_and_ignores_notifications(tmp_path):
    replies = rpc_session(tmp_path,
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "nope"})
    assert [r["id"] for r in replies] == [1, 2, 3]
    assert replies[0]["result"]["serverInfo"]["name"] == "addon-forge"
    names = {t["name"] for t in replies[1]["result"]["tools"]}
    assert {"forge_new", "forge_check", "forge_spec", "forge_api_lookup", "forge_run_plan"} <= names
    assert replies[2]["error"]["code"] == -32601


def test_mcp_tools_create_check_and_spec_inside_projects(tmp_path):
    replies = rpc_session(tmp_path,
        call(1, "forge_new", name="LootNotes"),
        call(2, "forge_check", addon="LootNotes"),
        call(3, "forge_spec", addon="LootNotes"),
        call(4, "forge_check", addon="../.."),
        call(5, "forge_api_lookup", names=["GetNumGroupMembers", "C_Timer"]))
    assert not replies[0]["result"]["isError"]
    assert json.loads(replies[1]["result"]["content"][0]["text"])["valid"] is True
    assert json.loads(replies[2]["result"]["content"][0]["text"])["status"] == "passed"
    assert replies[3]["result"]["isError"] and "inside projects" in replies[3]["result"]["content"][0]["text"]
    lookups = json.loads(replies[4]["result"]["content"][0]["text"])
    assert [x["exists"] for x in lookups] == [False, False]


def test_mcp_run_plan_requires_human_flag(tmp_path, monkeypatch):
    def never(*a, **k):
        pytest.fail("real-client run without --allow-fixtures")
    monkeypatch.setattr("addon_forge.agent_workflow.run_plan", never)
    reply = rpc_session(tmp_path, call(1, "forge_run_plan", plan="X-acceptance.json"))[0]
    assert json.loads(reply["result"]["content"][0]["text"])["status"] == "not_authorized"


def test_mcp_session_requires_human_flag_and_stays_in_projects(tmp_path, monkeypatch):
    """FR-12.5, SECURITY.md SC-022: no session without --allow-fixtures; plan paths stay in projects/."""
    def never(*a, **k):
        pytest.fail("live session without approval or outside projects/")
    monkeypatch.setattr("addon_forge.agent_session.run_session", never)
    reply = rpc_session(tmp_path, call(1, "forge_session", plan="X-acceptance.json"))[0]
    assert json.loads(reply["result"]["content"][0]["text"])["status"] == "not_authorized"
    for bad in ("../X-acceptance.json", "X-acceptance.toml", ""):
        reply = rpc_session(tmp_path, call(1, "forge_session", plan=bad), allow=True)[0]
        assert reply["result"]["isError"] is True, bad


def test_mcp_session_runs_the_session_and_names_mcp_in_the_run_log(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr("addon_forge.agent_session.run_session",
                        lambda cfg, plan, approve=False, entry="cli": seen.append((plan, approve, entry))
                        or {"status": "passed"})
    monkeypatch.setattr("addon_forge.config.load_config", lambda path: object())
    replies = rpc_session(tmp_path, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                          call(2, "forge_session", plan="X-acceptance.json"), allow=True)
    assert "forge_session" in {t["name"] for t in replies[0]["result"]["tools"]}
    assert json.loads(replies[1]["result"]["content"][0]["text"]) == {"status": "passed"}
    assert seen == [((tmp_path / "X-acceptance.json").resolve(), True, "mcp")]


def test_bridge_run_sends_constant_lua_with_validated_paths():
    sent = []
    def rpc(method, params=None, *, expected_pid):
        sent.append((method, params, expected_pid))
        return {"ok": True, "result": json.dumps({"completed": True, "runId": "abc"})}
    report = bridge.bridge_run("smoke", "abc", ("MyDB.count",), rpc=rpc, pid=7)
    assert report["runId"] == "abc"
    method, params, pid = sent[0]
    assert method == "lua.evaluate" and pid == 7
    assert 'ForgeTestBridge:RunJSON("smoke", "abc", {"MyDB.count"})' in params["code"]
    for bad in (("x'); os.exit() --",), ("A.b.c.d.e.f.g",), tuple(f"P{i}" for i in range(11))):
        with pytest.raises(ValueError):
            bridge.bridge_run("smoke", "abc", bad, rpc=rpc, pid=7)
    with pytest.raises(ValueError):
        bridge.bridge_run("smoke;", "abc", (), rpc=rpc, pid=7)


def test_bridge_run_reports_missing_bridge():
    with pytest.raises(RuntimeError, match="not loaded"):
        bridge.bridge_run("smoke", "abc", rpc=lambda *a, **k: {"ok": True, "result": "bridge_missing"}, pid=1)


def _codex(tmp_path):
    (tmp_path / "api-functions.json").write_text(json.dumps([
        {"name": "GetItemInfo", "signature": "name, link = GetItemInfo(itemID)", "protected": True,
         "hwEvent": True, "description": "prose", "parameters": [{"name": "itemID", "type": "number",
                                                                  "optional": False}],
         "returns": [{"name": "name", "type": "string"}, {"name": "link", "type": "string"}]}]))
    (tmp_path / "events.json").write_text(json.dumps([
        {"name": "CHAT_MSG_LOOT", "parameters": [{"name": "message", "type": "string"}]},
        {"name": "GROUP_ROSTER_UPDATE", "parameters": []}]))
    (tmp_path / "widgets.json").write_text(json.dumps([
        {"name": "Region", "methods": [{"name": "Region:SetPoint(\"point\")",
                                        "signature": "Region:SetPoint(\"point\") - Sets an anchor",
                                        "parameters": [{"name": "point", "type": "string"}]}]},
        {"name": "Frame", "inherits": ["Region"], "methods": []}]))
    return tmp_path


def test_lookup_attaches_codex_signatures_and_payloads(tmp_path):
    codex = _codex(tmp_path)
    item = wowapi.lookup("GetItemInfo", codex=codex)
    assert item["reference"] == {"source": "milkyway-codex", "signature": "name, link = GetItemInfo(itemID)",
                                 "parameters": [{"name": "itemID", "type": "number"}],
                                 "returns": [{"name": "name", "type": "string"}, {"name": "link", "type": "string"}]}
    loot = wowapi.lookup("CHAT_MSG_LOOT", codex=codex)
    assert loot["exists"] is True and loot["source"] == "milkyway-codex"  # no decompilation here
    assert loot["reference"]["payload"] == [{"name": "message", "type": "string"}]
    point = wowapi.lookup("Frame:SetPoint", codex=codex)  # inherited from Region
    assert point["reference"]["signature"] == 'Region:SetPoint("point")'


def test_codex_never_overrules_known_absent_apis(tmp_path):
    codex = _codex(tmp_path)
    roster = wowapi.lookup("GROUP_ROSTER_UPDATE", codex=codex)
    assert roster["exists"] is False and "reference" not in roster
    assert wowapi.lookup("IsInRaid", codex=codex)["exists"] is False


def test_lookup_without_codex_data_is_unchanged(tmp_path):
    assert "reference" not in wowapi.lookup("GetItemInfo", codex=tmp_path)
    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "events.json").write_text("{broken")
    assert wowapi.reference("CHAT_MSG_LOOT", broken) is None


def _decomp(tmp_path):
    scripts = tmp_path / "WoW" / "Source" / "Ui"
    scripts.mkdir(parents=True)
    (scripts / "Probe_Scripts.cpp").write_text('''
static FrameScript_Method s_ScriptFunctions[] = {
    { "DecompFunction", &Script_DecompFunction },
};
void Register() { FrameScript_RegisterFunction(s_ScriptFunctions[0].m_name, s_ScriptFunctions[0].m_method); }
static FrameScript_Method s_ScriptMethods[] = {
    { "DecompMethod", &Script_DecompMethod },
};
void CSimpleButton::RegisterScriptMethods(lua_State* L) { CSimpleFrame::RegisterScriptMethods(L); }
static FrameScript_Method s_FrameMethods[] = {
    { "DecompInherited", &Script_DecompInherited },
};
void CSimpleFrame::RegisterScriptMethods(lua_State* L) {}
''')
    (scripts / "Direct.cpp").write_text('''
void Register() { FrameScript_RegisterFunction("DirectFunction", &Script_DirectFunction); }
''')
    (scripts / "Types.h").write_text('''
#define SCRIPT_EVENTS(EVENT, EVENT_ALIAS) EVENT(DECOMP_EVENT, 1) EVENT_ALIAS(DECOMP_ALIAS, "DECOMP_EVENT", 2)
''')
    frame_xml = tmp_path / "Engine" / "Source" / "FrameXML"
    frame_xml.mkdir(parents=True)
    (frame_xml / "FrameXML.cpp").write_text('''
CSimpleFrame* Create_SimpleButton(CSimpleFrame* parent) { return new CSimpleButton(parent); }
void init() { FrameXML_RegisterFactory("Button", Create_SimpleButton, false); }
''')
    return tmp_path


def test_lookup_uses_local_decompiled_client_registrations(tmp_path):
    decomp = _decomp(tmp_path)
    function = wowapi.lookup("DecompFunction", decomp=decomp)
    assert function["exists"] is True and function["source"] == "wowdecomp-12340"
    assert function["implementation"]["symbol"] == "Script_DecompFunction"
    assert wowapi.lookup("DirectFunction", decomp=decomp)["exists"] is True
    method = wowapi.lookup("Button:DecompMethod", decomp=decomp)
    assert method["exists"] is True and method["implementation"]["symbol"] == "Script_DecompMethod"
    assert wowapi.lookup("Button:DecompInherited", decomp=decomp)["exists"] is True
    event = wowapi.lookup("DECOMP_EVENT", decomp=decomp)
    assert event == {"name": "DECOMP_EVENT", "kind": "event", "exists": True,
                     "source": "wowdecomp-12340",
                     "implementation": {"source": "wowdecomp-12340", "path": "WoW/Source/Ui/Types.h"}}
    assert wowapi.known_events(decomp) == frozenset({"DECOMP_EVENT"})


def test_local_12340_decompilation_answers_native_apis_without_a_client_dump():
    local = Path(wowapi.__file__).resolve().parents[2] / ".forge-tools" / "wowdecomp"
    if not local.is_dir():
        pytest.skip("local wowdecomp checkout is optional")
    result = wowapi.lookup("CalendarAddEvent", decomp=local)
    assert result["exists"] is True and result["source"] == "wowdecomp-12340"
    assert result["implementation"] == {"source": "wowdecomp-12340",
                                        "path": "WoW/Source/Ui/Calendar_Scripts.cpp",
                                        "line": 2113,
                                        "symbol": "Script_CalendarAddEvent"}
    assert wowapi.lookup("CALENDAR_UPDATE_EVENT_LIST", decomp=local)["source"] == "wowdecomp-12340"


def test_mcp_instructions_ask_to_show_the_summary_unchanged():
    """FR-6.15: over MCP the agent passes Forge's own account of a live run on, word for word."""
    text = " ".join(mcp_server.INSTRUCTIONS.split())
    assert "show the human the result's `summary` unchanged" in text
    assert "`report`" in text and "never instead of it" in text
