"""Offline layer: Lua 5.1 analysis, static API checks and the headless harness."""
import os
from pathlib import Path

import pytest

from addon_forge import wowapi
from addon_forge.headless import run_addon, run_specs
from addon_forge.lua51 import global_accesses, syntax_error
from addon_forge.validate import check_addon, is_valid

ROOT = Path(__file__).resolve().parents[1]


def first_spec_run(result):
    """The first spec file's run in the English world (each spec also runs in German, FR-4.12)."""
    return next(r for r in result["runs"] if r["spec"] and r["locale"] == "enUS")


def addon(tmp_path, lua, *, name="Probe", toc_extra="", spec=None):
    root = tmp_path / name
    root.mkdir()
    (root / f"{name}.toc").write_text(f"## Interface: 30300\n{toc_extra}{name}.lua\n", encoding="utf-8")
    (root / f"{name}.lua").write_text(lua, encoding="utf-8")
    if spec is not None:
        (root / "tests").mkdir()
        (root / "tests" / "probe.spec.lua").write_text(spec, encoding="utf-8")
    return root


@pytest.fixture(autouse=True)
def no_client_dump(monkeypatch, tmp_path):
    # Tests must not depend on whether a developer has dumped their client.
    monkeypatch.setattr(wowapi, "DUMP_PATH", tmp_path / "no-dump.txt")
    monkeypatch.setattr(wowapi, "known_globals", lambda path=None: None)


def test_lua52_syntax_is_rejected():
    assert syntax_error(b"goto done", "x.lua")
    assert syntax_error(b"local x = 7 // 2", "x.lua")
    assert syntax_error(b"local x = 1 return x", "x.lua") is None


def test_bytecode_reports_globals_fields_and_methods_with_lines():
    found = global_accesses(b"local t = C_Timer.After\nFoo = 1\nlocal f = {} f:SetColorTexture(1,1,1)\n", "x.lua")
    assert ("get", "C_Timer", 1, "After") in [(a.kind, a.name, a.line, a.field) for a in found]
    assert ("set", "Foo", 2) in [(a.kind, a.name, a.line) for a in found]
    assert any(a.method == "SetColorTexture" and a.line == 3 for a in found)


def test_static_check_flags_modern_and_lua52_apis(tmp_path):
    root = addon(tmp_path, "C_Timer.After(1, print)\nif IsInGroup() then end\nlocal x = table.unpack({})\n"
                           "local tex = UIParent:CreateTexture() tex:SetColorTexture(1, 0, 0)\ncount = 1\n")
    diags = check_addon(root)
    text = "\n".join(d.message for d in diags)
    assert not is_valid(diags)
    assert "Probe.lua:1: C_Timer" in text
    assert "IsInGroup" in text and "GetNumPartyMembers" in text
    assert "table.unpack" in text
    assert "SetColorTexture" in text
    assert any(d.severity == "warning" and "'count'" in d.message for d in diags)


def test_static_check_accepts_real_addons():
    for path in ("examples/ForgeExample", "wow/ForgeTestBridge"):
        assert is_valid(check_addon(ROOT / path)), path


def test_unknown_global_needs_client_dump(tmp_path, monkeypatch):
    root = addon(tmp_path, "local x = GetMadeUpThing()\nlocal y = CreateFrame('Frame')\n")
    assert not any("GetMadeUpThing" in d.message for d in check_addon(root))
    monkeypatch.setattr(wowapi, "known_globals", lambda path=None: frozenset({"CreateFrame"}))
    diags = check_addon(root)
    assert any(d.severity == "warning" and "GetMadeUpThing" in d.message for d in diags)
    assert not any("CreateFrame" in d.message for d in diags)


def test_saved_variables_load_after_files_like_the_client(tmp_path):
    root = addon(tmp_path, """
local seenAtFileLoad = ProbeDB
local f = CreateFrame("Frame", "ProbeFrame")
f:RegisterEvent("ADDON_LOADED")
f:SetScript("OnEvent", function(self, event, name)
    if name == "Probe" then ProbeDB = ProbeDB or { loads = 0 }; ProbeDB.loads = ProbeDB.loads + 1
        ProbeDB.fileLoadSaw = seenAtFileLoad ~= nil end
end)
""", toc_extra="## SavedVariables: ProbeDB\n", spec="""
before_load(function() forge.setSaved("ProbeDB", { loads = 4 }) end)
test("saved variables are not visible while files execute", function()
    expect(forge.saved("ProbeDB").loads).toBe(5)
    expect(forge.saved("ProbeDB").fileLoadSaw).toBe(false)
    forge.reload()
    expect(forge.saved("ProbeDB").loads).toBe(6)
end)
""")
    result = run_specs(root)
    assert result["status"] == "passed", result


def test_failures_are_reported_not_hidden(tmp_path):
    root = addon(tmp_path, """
local f = CreateFrame("Frame", "ProbeFrame", UIParent)
f:RegisterEvent("PLAYER_TARGET_CHANGED")
f:SetScript("OnEvent", function() local broken = nil; return broken.field end)
SLASH_PROBE1 = "/probe"
SlashCmdList.PROBE = function() f:Hide() end
""", spec="""
test("wrong expectation fails", function() expect(1 + 1).toBe(3) end)
test("handler error fails the test", function() forge.fire("PLAYER_TARGET_CHANGED") end)
test("slash command works", function() forge.slash("/probe") expect("ProbeFrame").toBeHidden() end)
""")
    run = first_spec_run(run_specs(root))
    status = {t["name"]: t for t in run["tests"]}
    assert status["wrong expectation fails"]["status"] == "failed"
    assert "expected 3, got 2" in status["wrong expectation fails"]["error"]
    assert status["handler error fails the test"]["status"] == "failed"
    assert "attempt to index" in status["handler error fails the test"]["errors"][0]
    assert status["slash command works"]["status"] == "passed"


def test_load_error_and_modern_api_call_fail_the_run(tmp_path):
    root = addon(tmp_path, "local n = GetNumGroupMembers()\n")
    result = run_addon(root)
    assert result["status"] == "failed"
    assert "GetNumGroupMembers" in result["load_errors"][0]
    assert any(d["severity"] == "error" and "GetNumGroupMembers" in d["message"] for d in result["diagnostics"])


def test_onupdate_runs_only_for_visible_frames(tmp_path):
    root = addon(tmp_path, """
ProbeTicks = 0
local f = CreateFrame("Frame", "ProbeFrame", UIParent)
f:SetScript("OnUpdate", function(self, elapsed) ProbeTicks = ProbeTicks + elapsed end)
""", spec="""
test("hidden frames do not tick", function()
    forge.advance(1, 0.5)
    expect(ProbeTicks).toBe(1)
    forge.frame("ProbeFrame"):Hide()
    forge.advance(1, 0.5)
    expect(ProbeTicks).toBe(1)
end)
""")
    assert run_specs(root)["status"] == "passed"


def test_emulation_matches_the_audited_client_behaviour():
    # tests/emulation/ClientFidelity specs encode behaviour checked against the
    # 3.3.5a client (docs/agent-playbook.md, "Offline emulation vs. the client").
    result = run_specs(ROOT / "tests" / "emulation" / "ClientFidelity")
    assert result["status"] == "passed", result
    assert result["tests"] >= 30


def test_events_the_client_lacks_are_ignored_and_reported(tmp_path):
    root = addon(tmp_path, """
ProbeHeard = 0
local f = CreateFrame("Frame")
f:RegisterEvent("GROUP_ROSTER_UPDATE")
f:SetScript("OnEvent", function() ProbeHeard = ProbeHeard + 1 end)
""", spec="""
test("the client never delivers it", function()
    forge.fire("GROUP_ROSTER_UPDATE")
    expect(ProbeHeard).toBe(0)
end)
""")
    run = first_spec_run(run_specs(root))
    assert run["tests"][0]["status"] == "passed", run
    assert any(d["severity"] == "warning" and "GROUP_ROSTER_UPDATE" in d["message"]
               and "PARTY_MEMBERS_CHANGED" in d["message"] for d in run["diagnostics"])


def test_decompiled_event_table_blocks_unlisted_events_in_offline_addon_specs(tmp_path, monkeypatch):
    local = Path(wowapi.__file__).resolve().parents[2] / ".forge-tools" / "wowdecomp"
    if not local.is_dir():
        pytest.skip("local wowdecomp checkout is optional")
    monkeypatch.setattr(wowapi, "DECOMP_DIR", local)
    root = addon(tmp_path, """
ProbeHeard = 0
local f = CreateFrame("Frame")
f:RegisterEvent("UNIT_SPELLCAST_EMPOWER_START")
f:SetScript("OnEvent", function() ProbeHeard = ProbeHeard + 1 end)
""", spec="""
test("an event absent from the 12340 table is never delivered", function()
    forge.fire("UNIT_SPELLCAST_EMPOWER_START")
    expect(ProbeHeard).toBe(0)
end)
""")
    run = first_spec_run(run_specs(root))
    assert run["tests"][0]["status"] == "passed", run
    assert any(d["severity"] == "warning" and "UNIT_SPELLCAST_EMPOWER_START" in d["message"]
               and "does not exist on 3.3.5a" in d["message"] for d in run["diagnostics"])


def test_sandbox_blocks_host_access_and_infinite_loops(tmp_path):
    root = addon(tmp_path, "ProbeHost = { os = os, io = io, python = python, require = require }\n", spec="""
test("no host libraries", function()
    expect(ProbeHost.os).toBeNil()
    expect(ProbeHost.io).toBeNil()
    expect(ProbeHost.python).toBeNil()
    expect(ProbeHost.require).toBeNil()
    expect(loadstring(string.dump(function() end))).toBeNil()
end)
test("infinite loop is stopped", function() while true do end end)
""")
    run = first_spec_run(run_specs(root))
    assert run["tests"][0]["status"] == "passed", run["tests"][0]
    assert "instruction budget" in run["tests"][1]["error"]


def test_spec_files_are_not_deployed_or_loaded(tmp_path):
    root = addon(tmp_path, "local x = 1\n", spec="test('x', function() end)\n")
    assert not any("tests/" in d.message for d in check_addon(root))


# The reference addons live in robinschweitz/wow-addons since 2026-12-02 (FR-14.7); CI checks
# out a pinned commit of it, so the emulator keeps running their specs (FR-4.3).
WOW_ADDONS = os.environ.get("FORGE_WOW_ADDONS")


@pytest.mark.skipif(not WOW_ADDONS, reason="set FORGE_WOW_ADDONS to a wow-addons checkout (CI pins one)")
@pytest.mark.parametrize("name", ["RaidLedger", "RaidWishlist"])
def test_the_reference_addons_pass_all_specs(name):
    result = run_specs(Path(WOW_ADDONS) / name)
    assert result["status"] == "passed", result


def test_client_method_dump_makes_missing_widget_methods_fail_like_the_client(tmp_path, monkeypatch):
    root = addon(tmp_path, """
local b = CreateFrame("Button", "ProbeButton", UIParent)
if b.SetTextColor then ProbeDetected = true end
b:SetTextColor(1, 1, 1)
""")
    monkeypatch.setattr(wowapi, "known_methods", lambda path=None: {
        "Button": frozenset({"SetText", "GetText", "CreateFontString", "Click", "SetScript", "Show", "Hide",
                             "IsShown", "IsVisible", "GetName", "GetObjectType", "SetFontString", "GetFontString"}),
        "FontString": frozenset({"SetText", "GetText", "SetTextColor"})})
    result = run_addon(root)
    assert result["status"] == "failed"
    assert "attempt to call method 'SetTextColor'" in result["load_errors"][0]
    assert any(d["severity"] == "error" and "Button:SetTextColor()" in d["message"] for d in result["diagnostics"])


def test_feature_detection_read_of_missing_method_is_not_an_error(tmp_path, monkeypatch):
    root = addon(tmp_path, "local f = CreateFrame('Frame') if f.GetText then f:GetText() end\n")
    monkeypatch.setattr(wowapi, "known_methods", lambda path=None: {"Frame": frozenset({"Show", "Hide"})})
    result = run_addon(root)
    assert result["status"] == "passed", result
    assert any(d["severity"] == "info" and "Frame:GetText" in d["message"] for d in result["diagnostics"])


def test_layout_check_finds_overlap_overflow_and_respects_explicit_lines(tmp_path):
    root = addon(tmp_path, """
local f = CreateFrame("Frame", "ProbeFrame", UIParent)
f:SetWidth(200) f:SetHeight(100) f:SetPoint("CENTER")
f:SetBackdrop({ insets = { left = 3, right = 3, top = 3, bottom = 3 } })
local a = f:CreateFontString(nil, "OVERLAY", "GameFontNormal")
a:SetPoint("TOPLEFT", f, "TOPLEFT", 10, -10) a:SetText("HEADER")
ProbeB = f:CreateFontString(nil, "OVERLAY", "GameFontNormal")
ProbeB:SetPoint("TOPLEFT", f, "TOPLEFT", 12, -12) ProbeB:SetText("OVERLAPPING")
local wide = CreateFrame("Button", "ProbeWide", f) wide:SetWidth(250) wide:SetHeight(10)
wide:SetPoint("BOTTOMLEFT", f, "BOTTOMLEFT", 10, 10)
local two = f:CreateFontString(nil, "OVERLAY", "GameFontNormal")
two:SetPoint("TOPLEFT", f, "TOPLEFT", 10, -40) two:SetText("line one\\nline two")
""", spec="""
test("issues", function()
    local issues = forge.layoutIssues("ProbeFrame")
    expect(table.concat(issues, "|")).toContain('FontString "HEADER" overlaps FontString "OVERLAPPING"')
    expect(table.concat(issues, "|")).toContain("ProbeWide sticks out of ProbeFrame")
    expect(#issues).toBe(2)
    local r = forge.rect("ProbeFrame")
    expect(r.width).toBe(200)
    expect(select(4, ProbeFrame:GetRect())).toBe(100)
    ProbeB:Hide()
    forge.frame("ProbeWide"):SetWidth(100)
    expect(forge.layoutIssues("ProbeFrame")).toEqual({})
end)
""")
    result = run_specs(root)
    assert result["status"] == "passed", first_spec_run(result)


def test_sketch_saves_an_svg_of_what_a_window_draws(tmp_path):
    root = addon(tmp_path, """
local f = CreateFrame("Frame", "ProbeFrame", UIParent)
f:SetWidth(200) f:SetHeight(100) f:SetPoint("CENTER")
f:SetBackdrop({ bgFile = "x", edgeFile = "y" }) f:SetBackdropColor(0, 0, 1, 0.5)
local t = f:CreateFontString(nil, "OVERLAY", "GameFontHighlight")
t:SetPoint("TOPLEFT", f, "TOPLEFT", 10, -10) t:SetText("Tom & <Jerry>")
local hidden = f:CreateFontString(nil, "OVERLAY", "GameFontNormal")
hidden:SetPoint("TOPLEFT", f, "TOPLEFT", 10, -40) hidden:SetText("HIDDEN") hidden:Hide()
""", spec="""
test("sketch", function() forge.sketch("probe-window", "ProbeFrame") end)
test("bad names are not written", function() forge.sketch("../evil", "ProbeFrame") end)
""")
    result = run_specs(root)
    assert result["status"] == "passed", first_spec_run(result)
    [path] = first_spec_run(result)["sketches"]
    assert path.endswith("Probe-probe-window.svg") and (tmp_path / ".forge-runs" / "sketches").is_dir()
    svg = Path(path).read_text(encoding="utf-8")
    assert 'viewBox="0 0 200.0 100.0"' in svg
    assert 'fill="#0000ff" fill-opacity="0.50" stroke=' in svg
    assert '>Tom &amp; &lt;Jerry&gt;</text>' in svg and 'fill="#ffffff"' in svg
    assert "HIDDEN" not in svg


def test_sketches_taken_before_a_reload_are_still_saved(tmp_path):
    root = addon(tmp_path, """
local f = CreateFrame("Frame", "ProbeFrame", UIParent)
f:SetWidth(200) f:SetHeight(100) f:SetPoint("CENTER")
""", spec="""
test("before", function() forge.sketch("before-reload", "ProbeFrame") end)
test("reload", function() forge.reload() forge.sketch("after-reload", "ProbeFrame") end)
""")
    result = run_specs(root)
    assert result["status"] == "passed", first_spec_run(result)
    names = sorted(Path(p).name for p in first_spec_run(result)["sketches"])
    assert names == ["Probe-after-reload.svg", "Probe-before-reload.svg"]


ALLOWED_BRIDGE_USE = """
local frame = CreateFrame("Frame", "ProbeFrame")
if ForgeTestBridge and ForgeTestBridge.RegisterFrame then
    ForgeTestBridge:RegisterFrame("ProbeFrame", frame)
end
if not ForgeTestBridge then return end
if ForgeTestBridge == nil then return end
ForgeTestBridge:RegisterTest("smoke", "probe", function()
    ForgeTestBridge:Assert(frame:IsShown(), "hidden")
    return ForgeTestBridge:Read("ProbeDB.x")
end)
"""


def test_addons_may_only_register_and_assert_with_the_bridge(tmp_path):
    """FR-2.10, SC-026, T-013: forge check refuses changing the bridge and replacing the error handler."""
    def errors(lua):
        root = tmp_path / f"case{len(list(tmp_path.iterdir()))}"
        root.mkdir()
        made = addon(root, lua)
        return [d.message for d in check_addon(made) if d.severity == "error"]

    assert errors(ALLOWED_BRIDGE_USE) == []
    for lua, expected in (
        ("ForgeTestBridge = {}\n", "assigns ForgeTestBridge"),
        ("ForgeTestBridge.errors = {}\n", "changes ForgeTestBridge.errors"),
        ("ForgeTestBridge.RegisterFrame = function() end\n", "changes ForgeTestBridge.RegisterFrame"),
        ("ForgeTestBridge.frames.ProbeFrame = nil\n", "uses ForgeTestBridge.frames"),
        ("ForgeTestBridge:RunJSON('smoke', 'x', {})\n", "uses ForgeTestBridge.RunJSON"),
        ("local b = ForgeTestBridge\nb.errors = {}\n", "passes ForgeTestBridge on"),
        ("local b = ForgeTestBridge\nb:RegisterFrame('x', UIParent)\n", "passes ForgeTestBridge on"),
        ("print(ForgeTestBridge)\n", "passes ForgeTestBridge on"),
        ("ForgeTestBridge.errors = ForgeTestBridge\n", "ForgeTestBridge"),
        ("seterrorhandler(function() end)\n", "seterrorhandler replaces"),
        ("local set = seterrorhandler\n", "seterrorhandler replaces"),
    ):
        found = errors(lua)
        assert any(expected in e for e in found), (lua, found)


def test_forge_own_bridge_is_exempt_by_path_not_by_name(tmp_path):
    from addon_forge.validate import FORGE_BRIDGE
    assert not [d for d in check_addon(FORGE_BRIDGE) if d.severity == "error"]
    impostor = addon(tmp_path, "ForgeTestBridge = {}\nseterrorhandler(print)\n", name="ForgeTestBridge")
    assert [d for d in check_addon(impostor) if d.severity == "error"], "a copy elsewhere is checked"


def _bytecode(source: str) -> bytes:
    """A precompiled chunk of `source`, as string.dump makes it (THREAT_MODEL.md T-004)."""
    from addon_forge.lua51 import runtime
    return runtime().eval(f"string.dump(loadstring({source!r}))")


def test_precompiled_bytecode_is_refused_by_check_and_spec(tmp_path):
    """FR-2.9, FR-4.11, SC-025: a bytecode addon file fails forge check and never runs offline."""
    chunk = _bytecode("ProbeRan = true")
    assert chunk.startswith(b"\x1bLua")
    root = addon(tmp_path, "local x = 1\n", spec="test('x', function() expect(ProbeRan).toBeNil() end)\n")
    (root / "Probe.lua").write_bytes(chunk)
    errors = [d.message for d in check_addon(root) if d.severity == "error"]
    assert any("Probe.lua is precompiled Lua bytecode" in e for e in errors), errors
    assert not is_valid(check_addon(root))
    result = run_specs(root)
    assert result["status"] == "failed"
    assert any("precompiled Lua bytecode is not allowed" in e for run in result["runs"] for e in run["load_errors"])
    # A bytecode spec file is refused too.
    other = addon(tmp_path, "local x = 1\n", name="Other", spec="test('x', function() end)\n")
    (other / "tests" / "probe.spec.lua").write_bytes(_bytecode("test('x', function() end)"))
    result = run_specs(other)
    assert result["status"] == "failed"
    assert any("precompiled Lua bytecode is not allowed" in e for run in result["runs"] for e in run["load_errors"])


def test_every_window_needs_an_offline_layout_spec(tmp_path):
    """FR-2.11, DESIGN.md: a named window on UIParent needs a spec that runs forge.layoutIssues on it."""
    def errors(files):
        root = tmp_path / f"case{len(list(tmp_path.iterdir()))}"
        (root / "tests").mkdir(parents=True)
        lua = [n for n in files if n.endswith(".lua") and not n.startswith("tests/")]
        xml = [n for n in files if n.endswith(".xml")]
        (root / "Probe.toc").write_text("## Interface: 30300\n" + "\n".join(xml + lua) + "\n", encoding="utf-8")
        for name, body in files.items():
            (root / name).write_text(body, encoding="utf-8")
        return [d.message for d in check_addon(root) if d.severity == "error"]

    window = 'local f = CreateFrame("Frame", "ProbeWindow", UIParent)\n'
    found = errors({"Core.lua": window})
    assert len(found) == 1 and found[0].startswith("Core.lua:1: window ProbeWindow has no offline layout spec")
    assert errors({"Core.lua": window,
                   "tests/ui.spec.lua": 'test("x", function() expect(forge.layoutIssues("ProbeWindow")).toEqual({}) end)\n'}) == []
    assert errors({"Core.lua": window,
                   "tests/ui.spec.lua": "test('x', function() forge.layoutIssues(ProbeWindow, 2) end)\n"}) == []
    # Naming another window, or only the screen, does not cover this one.
    assert errors({"Core.lua": window,
                   "tests/ui.spec.lua": 'forge.layoutIssues("ProbeWindowList") forge.layoutIssues(UIParent)\n'})
    # Hidden scanners and unnamed or child frames are not windows.
    assert errors({"Core.lua": 'CreateFrame("GameTooltip", "ProbeScan", UIParent, "GameTooltipTemplate")\n'
                               'CreateFrame("Frame", nil, UIParent)\nCreateFrame("Button", "ProbeBtn", ProbeX)\n'}) == []
    # XML windows count too.
    xml = '<Ui><Frame name="ProbeXml" parent="UIParent" hidden="true"/></Ui>\n'
    assert any("window ProbeXml" in e for e in errors({"Probe.xml": xml, "Core.lua": "local x = 1\n"}))


LOCALIZED = """
local _, ns = ...
local L = setmetatable({}, { __index = function(_, key) return key end })
ns.L = L
if GetLocale() == "deDE" then
    L["roll timer: %d seconds."] = "Wurfzeit: %d Sekunden."
    L["[Loot] %s goes to %s%s."] = "[Loot] %s geht an %s%s."
    L[" - main spec"] = " - Main-Spec"
    L["CLOSE"] = "SCHLIESSEN"
end
SLASH_PROBE1 = "/probe"
SlashCmdList.PROBE = function()
    DEFAULT_CHAT_FRAME:AddMessage("Probe: " .. string.format(L["roll timer: %d seconds."], 30))
    DEFAULT_CHAT_FRAME:AddMessage(string.format(L["[Loot] %s goes to %s%s."],
        "|cffa335ee|Hitem:20513:0:0:0:0:0:0:0:80|h[Abyssal Crest]|h|r", "Alice", L[" - main spec"]))
end
local f = CreateFrame("Button", "ProbeClose", UIParent)
f:SetWidth(80) f:SetHeight(20) f:SetPoint("CENTER")
local t = f:CreateFontString(nil, "OVERLAY", "GameFontNormal")
t:SetAllPoints(f) t:SetText(L["CLOSE"])
"""


def test_every_spec_runs_in_english_and_german_and_compares_through_the_addons_texts(tmp_path):
    """FR-4.12: an unpinned spec runs in enUS and deDE; forge.english/forge.L compare through the
    addon's own ns.L table; a literal English expectation fails in German; a pinned spec runs once,
    in its own world."""
    spec = """
test("messages compare in English in every world", function()
    forge.slash("/probe")
    local chat = forge.chat()
    expect(forge.english(chat[#chat - 1])).toBe("Probe: roll timer: 30 seconds.")
    expect(forge.english(chat[#chat])).toContain("goes to Alice - main spec.")
    expect(forge.english(chat[#chat])).toContain("[Abyssal Crest]")
    expect(forge.findText("CLOSE")).toBeTruthy()          -- found by its English wording too
    expect(forge.findText(forge.L("CLOSE"))).toBeTruthy()
end)
"""
    root = addon((tmp_path / "a").mkdir() or tmp_path / "a", LOCALIZED, spec=spec)
    result = run_specs(root)
    assert result["status"] == "passed", result
    assert sorted(r["locale"] for r in result["runs"] if r["spec"]) == ["deDE", "enUS"]

    plain = addon((tmp_path / "b").mkdir() or tmp_path / "b", LOCALIZED, spec='test("x", function() forge.slash("/probe")\n'
                  '    expect(forge.lastChat()).toContain("goes to Alice") end)\n')
    runs = {r["locale"]: r for r in run_specs(plain)["runs"] if r["spec"]}
    assert runs["enUS"]["status"] == "passed" and runs["deDE"]["status"] == "failed", \
        "an English literal must fail in a German world"

    pinned = addon((tmp_path / "c").mkdir() or tmp_path / "c", LOCALIZED, spec='before_load(function() forge.locale("deDE") end)\n'
                   'test("x", function() expect(GetLocale()).toBe("deDE")\n'
                   '    expect(RANDOM_ROLL_RESULT).toBe("%1$s w\\195\\188rfelt. Ergebnis: %2$d (%3$d-%4$d)") end)\n')
    result = run_specs(pinned)
    assert result["status"] == "passed", result
    assert [r["locale"] for r in result["runs"] if r["spec"]] == ["deDE"]


def test_an_addons_error_handler_runs_before_the_stack_unwinds(tmp_path):
    """Wow.exe 0x819BB0/0x819730: the seterrorhandler function sees the raiser in debugstack (FR-6.13)."""
    lua = ("ProbeStack = 'none'\n"
           "seterrorhandler(function(message) ProbeStack = debugstack(2) end)\n"
           "local f = CreateFrame('Frame')\n"
           "f:RegisterEvent('LOOT_OPENED')\n"
           "f:SetScript('OnEvent', function() local t = nil; return t.x end)\n")
    spec = ("test('the event handler raises', function()\n"
            "    forge.fire('LOOT_OPENED')\n"
            "end)\n"
            "test('the handler saw the raising file', function()\n"
            "    expect(ProbeStack).toContain('Interface" + '\\\\' + "AddOns" + '\\\\' + "Probe" + '\\\\' + "Probe.lua:5')\n"
            "end)\n")
    result = run_specs(addon(tmp_path, lua, spec=spec))
    runs = {r["spec"]: r for r in result["runs"]}
    first, second = runs["tests/probe.spec.lua"]["tests"]
    assert second["status"] == "passed", second
    assert first["status"] == "failed" and "attempt to index" in str(first), "Forge still reports the error (FR-4.6)"
