"""The browser backend (REQUIREMENTS.md FR-16, SECURITY.md SC-027) without a browser.

A fake client stands in for wotlk-client: it answers the fixed Lua templates
and the bridge call as the page would. Live runs are recorded in the spec.
"""
import json
import subprocess
from pathlib import Path

import pytest

from addon_forge import browser_client as bc
from addon_forge.browser_client import BrowserClient, BrowserError, check_checkout, stage_addon
from addon_forge.browser_session import _not_implemented, run_browser_session, unsupported
from addon_forge.config import Config, load_config

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "ForgeExample"


def _plan(tmp_path, **extra):
    import shutil
    shutil.copytree(EXAMPLE, tmp_path / "ForgeExample")
    plan = tmp_path / "ForgeExample-acceptance.json"
    body = {"version": 1, "addon": "ForgeExample", "character": "Forgechar", "peers": 0,
            "checks": [{"type": "player_in_world", "value": True}], **extra}
    plan.write_text(json.dumps(body))
    cfg = Config(wow_dir=tmp_path / "wow", automation_backend="browser",
                 browser_client_dir=tmp_path / "wotlk-client")
    return cfg, plan


def _report(run_id, errors=None):
    return {"runId": run_id, "completed": True, "bridgeVersion": 5, "schemaVersion": 5,
            "tests": [{"name": "bridge_loaded", "status": "passed"}], "errors": errors or [],
            "snapshot": {"player": {"exists": True, "name": "Forgechar", "inWorld": True}}}


class FakeClient:
    """Answers like wotlk-client's automation commands; records what Forge sent."""

    instances = []

    def __init__(self, *, errors=None, **kwargs):
        self.kwargs, self.sent, self.errors_in_report = kwargs, [], errors
        self.run_dir = kwargs["run_dir"]
        self.addons_dir = self.run_dir / "addons"
        self.wtf_dir = self.run_dir / "wtf"
        self.addons_dir.mkdir(parents=True, exist_ok=True)
        self.entered, self.logged_out, self.closed = [], [], False
        FakeClient.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.closed = True

    def wait_page(self, page):
        pass

    def enter_world(self, character, *, page="1"):
        self.entered.append((page, character))

    def rpc(self, page="1"):
        def call(method, params, expected_pid=None):
            code = params["code"]
            self.sent.append((page, code))
            if "RunJSON" in code:
                run_id = json.loads("[" + code.split("RunJSON(")[1].split(")")[0] + "]")[1]
                return {"ok": True, "result": json.dumps(_report(run_id, self.errors_in_report))}
            return {"ok": True, "result": "ok"}
        return call

    def command(self, name, args=None, *, page="1", timeout=30):
        self.sent.append((page, name, args))
        return {}

    def screenshot(self, path, *, page="1"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"png")
        return path

    def errors(self, *, page="1", since=0):
        return []

    def log_marks(self, *, page="1"):
        return {}

    def logout(self, *, page="1"):
        self.logged_out.append(page)
        return True


def _factory(**options):
    return lambda **kwargs: FakeClient(**options, **kwargs)


CREDS = {"main": ("FORGETEST", "secret-main"), "member": ("FORGEMEMBER", "secret-member")}


def test_preview_starts_nothing_and_names_the_backend(tmp_path):
    cfg, plan = _plan(tmp_path)
    result = run_browser_session(cfg, plan, client_factory=lambda **_: pytest.fail("preview started a client"))
    assert result["status"] == "plan_only" and result["backend"] == "browser"
    assert any("headless Chromium" in op for op in result["operations"])


def test_unsupported_plan_parts_are_refused_before_any_process(tmp_path):
    cfg, plan = _plan(tmp_path, peers=1)
    assert unsupported(json.loads(plan.read_text())) == ["1 peer(s)"]
    result = run_browser_session(cfg, plan, approve=True, client_factory=lambda **_: pytest.fail("started"))
    assert result["status"] == "infrastructure_error" and result["stage"] == "plan"
    assert "1 peer(s)" in result["error"] and result["unsupported"] == ["1 peer(s)"]


def test_master_loot_runs_on_the_browser_with_its_own_client_and_bot(tmp_path, monkeypatch):
    from contextlib import contextmanager
    from addon_forge import loot_scenario
    seen = {}

    class Bot:
        def roll(self, low, high):
            seen["roll"] = (low, high)
            return "ok"

    @contextmanager
    def fixture(cfg, *, character, output, member=None, lead=False, boe=False, boss=False, fight=False, instance=False, raid=False, client=None, lane=1):
        seen.update(character=character, lead=lead, boe=boe, boss=boss, fight=fight, instance=instance, client=client)
        yield {"item": 20513, "peer": Bot()}
    monkeypatch.setattr(loot_scenario, "master_loot_fixture", fixture)
    cfg, plan = _plan(tmp_path, fixtures=["master_loot", "raid_lead"], steps=[{"type": "peer_roll", "value": [1, 100]}])
    assert unsupported(json.loads(plan.read_text())) == []
    FakeClient.instances.clear()
    result = run_browser_session(cfg, plan, approve=True, client_factory=_factory(),
                                 credentials=CREDS.get, checkout=lambda _: "c0ffee")
    assert result["status"] == "passed", result
    assert seen["character"] == "Forgechar" and seen["lead"] is True and seen["boe"] is False and seen["boss"] is False
    assert seen["fight"] is False and seen["instance"] is False
    # The browser's own fixture client: Lua through the page, no Windows key presses.
    client = seen["client"]
    assert callable(client.interact)
    assert client.rpc("lua.evaluate", {"code": "return 1"}, expected_pid=1) == {"ok": True, "result": "ok"}
    assert seen["roll"] == (1, 100) and result["fixtures"]["master_loot"]["item"] == 20513
    assert "peer" not in result["fixtures"]["master_loot"]
    # FR-10.23: an icc25_instance plan asks the fixture for the instance.
    cfg, plan = _plan(tmp_path / "icc", fixtures=["master_loot", "icc25_instance"], steps=[])
    result = run_browser_session(cfg, plan, approve=True, client_factory=_factory(),
                                 credentials=CREDS.get, checkout=lambda _: "c0ffee")
    assert result["status"] == "passed" and seen["instance"] is True and seen["boss"] is False, result


def test_walk_to_unit_sends_only_a_unit_entry():
    sent = []
    client = BrowserClient.__new__(BrowserClient)
    reply = {"arrived": True}
    client.command = lambda name, args=None, **kw: sent.append((name, args, kw["page"])) or reply
    client.walk_to_unit(36626)
    assert sent == [("walk-to", {"target": "36626", "within": 3}, "1")]
    for bad in (0, "36626", True):
        with pytest.raises(BrowserError):
            client.walk_to_unit(bad)
    reply["arrived"] = False
    with pytest.raises(BrowserError, match="did not reach"):
        client.walk_to_unit(36626)


def test_interact_target_turns_the_camera_and_right_clicks_the_unit(tmp_path):
    sent = []
    client = BrowserClient(client_dir=tmp_path, client_files=tmp_path, run_dir=tmp_path, realm=(1, 2), logins={})
    client.lua = lambda code, page="1": "0xF130000F3B0012AB"
    client.command = lambda name, args=None, page="1", timeout=30: sent.append((name, args))
    client.interact_target()
    assert sent == [("camera", {"at": "f130000f3b0012ab", "face": True}),
                    ("click-unit", {"target": "f130000f3b0012ab", "button": "RightButton"})]
    client.lua = lambda code, page="1": None
    with pytest.raises(BrowserError, match="No target"):
        client.interact_target()


def test_use_object_clicks_the_chest_only_where_the_interface_does_not_cover_it(tmp_path):
    """FR-10.19, live run 3bd0bea5f371: the camera centred the chest behind RaidLedger's window, and the
    right click went to the window. The pointer goes onto the chest first; while a frame holds the mouse
    there, the camera turns the chest aside; only a free spot gets the click."""
    sent, focus = [], iter(["RaidLedgerFrame", "RaidLedgerFrame", ""])
    client = BrowserClient(client_dir=tmp_path, client_files=tmp_path, run_dir=tmp_path, realm=(1, 2), logins={})

    def command(name, args=None, page="1", timeout=30):
        sent.append((name, args))
        return {"yaw": 1.0} if name == "camera" else {}
    client.command = command
    chain = "RaidLedgerFrame+<UIParent+"
    client.lua = lambda code, page="1": chain if "GetParent" in code else next(focus)
    client.use_object(201873)
    assert [name for name, _ in sent].count("click-unit") == 1
    assert sent[-1] == ("click-unit", {"target": "201873", "button": "RightButton"})
    turned = [args["yaw"] for name, args in sent if name == "camera" and "yaw" in args]
    assert len(turned) == 2 and all(y != 1.0 for y in turned), "the camera turned the chest out from under the window"
    client.lua = lambda code, page="1": chain if "GetParent" in code else "RaidLedgerFrame"
    sent.clear()
    with pytest.raises(BrowserError, match="covered") as covered:
        client.use_object(201873)
    assert "RaidLedgerFrame+<UIParent+" in str(covered.value), "the error names what held the mouse, and its parents"
    assert any(name == "camera" and args.get("distance") for name, args in sent), "it also zooms in"
    assert "click-unit" not in [name for name, _ in sent], "never a click that lands on the interface"
    with pytest.raises(BrowserError):
        client.use_object("201873; .gm on")


def test_a_full_run_judges_the_bridge_report_and_ends_without_logout(tmp_path):
    """FR-16.23: the clients end by closing their processes, not by Logout() and its 20 s timer."""
    cfg, plan = _plan(tmp_path, steps=[{"type": "screenshot", "value": "start"}])
    FakeClient.instances.clear()
    result = run_browser_session(cfg, plan, approve=True, client_factory=_factory(),
                                 credentials=CREDS.get, checkout=lambda _: "c0ffee")
    client = FakeClient.instances[0]
    assert result["status"] == "passed", result
    assert result["backend"] == "browser" and result["client_commit"] == "c0ffee"
    assert client.entered == [("1", "Forgechar")] and client.logged_out == [] and client.closed
    assert not any("Logout" in str(sent) for sent in client.sent)
    assert (client.addons_dir / "ForgeExample").is_dir() and (client.addons_dir / "ForgeTestBridge").is_dir()
    assert not (client.addons_dir / "ForgeExample" / "tests").exists()
    # The client gets the realm, the files of the marked copy and the vault logins, never a password in a file.
    assert client.kwargs["logins"] == {"1": CREDS["main"]}
    assert "secret-main" not in (tmp_path / ".forge-runs" / f"{result['run_id']}.json").read_text()
    assert result["screenshots"]


def test_a_refused_login_names_the_clients_message(tmp_path):
    """FR-16.23 AC-04: when the realm refuses the login (for example the account is still online), the
    error names what the client showed, so the session ends as infrastructure_error, never passed."""
    from addon_forge.browser_client import BrowserClient
    client = BrowserClient(client_dir=tmp_path, client_files=tmp_path, run_dir=tmp_path, realm=(1, 2), logins={})
    client.wait_lua = lambda condition, page="1", timeout=60: False
    client.lua = lambda code, page="1": ("Dieser Account ist bereits angemeldet." if "GlueDialog" in code else None)
    with pytest.raises(BrowserError, match="bereits angemeldet"):
        client.enter_world("Forgechar", timeout=0.01)
    client.lua = lambda code, page="1": None    # no dialog: the old message stays
    with pytest.raises(BrowserError, match="reached neither character select nor the world"):
        client.enter_world("Forgechar", timeout=0.01)

    def broken(code, page="1"):
        raise BrowserError("no Lua state")
    client.lua = broken
    with pytest.raises(BrowserError, match="reached neither character select nor the world"):
        client.enter_world("Forgechar", timeout=0.01)
    cfg, plan = _plan(tmp_path / "s")

    class Refused(FakeClient):
        def enter_world(self, character, *, page="1"):
            raise BrowserError("Page 1 reached neither character select nor the world: login refused: "
                               "Dieser Account ist bereits angemeldet.")
    result = run_browser_session(cfg, plan, approve=True, client_factory=lambda **kw: Refused(**kw),
                                 credentials=CREDS.get, checkout=lambda _: "c0ffee")
    assert result["status"] == "infrastructure_error" and "bereits angemeldet" in result["error"]


def test_a_missing_client_api_is_an_infrastructure_error(tmp_path):
    cfg, plan = _plan(tmp_path)
    errors = [{"message": "Interface\\AddOns\\ForgeExample\\Core.lua:3: SetBindingClick is not implemented in wotlk-client",
               "count": 1}]
    result = run_browser_session(cfg, plan, approve=True, client_factory=_factory(errors=errors),
                                 credentials=CREDS.get, checkout=lambda _: "c0ffee")
    assert result["status"] == "infrastructure_error"
    assert "SetBindingClick" in result["error"] and "FR-16.8" in result["error"]
    assert _not_implemented(["x: GetFoo is not implemented in wotlk-client"]) == ["GetFoo"]
    assert _not_implemented([{"message": "y.lua:2: EditBox:SetFoo is not implemented in wotlk-client"}]) == ["EditBox:SetFoo"]


def test_member_plans_use_a_second_page_and_its_addon_list(tmp_path):
    cfg, plan = _plan(tmp_path, member="Raidmember", member_addons=["ForgeExample"])
    FakeClient.instances.clear()
    result = run_browser_session(cfg, plan, approve=True, client_factory=_factory(),
                                 credentials=CREDS.get, checkout=lambda _: "c0ffee")
    client = FakeClient.instances[0]
    assert result["status"] == "passed", result
    assert client.entered == [("1", "Forgechar"), ("2", "Raidmember")]
    assert client.kwargs["logins"] == {"1": CREDS["main"], "2": CREDS["member"]}


def test_an_unpinned_or_changed_checkout_is_refused(tmp_path):
    root = tmp_path / "wotlk-client"
    (root / "src" / "gateway").mkdir(parents=True)
    (root / "package.json").write_text("{}")
    (root / "src" / "gateway" / "main.ts").write_text("")

    def git(head, status=""):
        def run(argv, **_):
            out = head if "rev-parse" in argv else status
            return subprocess.CompletedProcess(argv, 0, stdout=out + "\n", stderr="")
        return run
    assert check_checkout(root, run=git("abc"), pinned="abc") == "abc"
    with pytest.raises(BrowserError, match="Forge pins abc"):
        check_checkout(root, run=git("def"), pinned="abc")
    with pytest.raises(BrowserError, match="local changes"):
        check_checkout(root, run=git("abc", " M src/world/AddOns.ts"), pinned="abc")
    with pytest.raises(BrowserError, match="not a wotlk-client checkout"):
        check_checkout(tmp_path, run=git("abc"), pinned="abc")
    cfg, plan = _plan(tmp_path / "p")
    result = run_browser_session(cfg, plan, approve=True, client_factory=lambda **_: pytest.fail("started"),
                                 credentials=CREDS.get, checkout=lambda _: (_ for _ in ()).throw(BrowserError("pins x")))
    assert result["status"] == "infrastructure_error" and result["stage"] == "client"


def test_processes_get_loopback_and_passwords_only_in_the_gateway_environment(tmp_path, monkeypatch):
    spawned = []

    class Proc:
        pid, returncode = 4242, None

        def poll(self):
            return None

    def popen(argv, **kwargs):
        spawned.append((argv, kwargs.get("env")))
        return Proc()
    monkeypatch.setattr(BrowserClient, "_wait_http", lambda self, url, timeout: None)
    monkeypatch.setattr(bc, "find_chromium", lambda configured=None: Path("chrome"))
    client = BrowserClient(client_dir=tmp_path, client_files=tmp_path / "wow", run_dir=tmp_path / "run",
                           realm=(3724, 8085), logins={"1": ("FORGETEST", "secret-main")}, popen=popen)
    client.start()
    (gateway_argv, gateway_env), (web_argv, web_env), (chrome_argv, chrome_env) = spawned
    assert gateway_env["GATEWAY_HOST"] == "127.0.0.1" and gateway_env["TEST_PASSWORD"] == "secret-main"
    assert gateway_env["ADDONS_DIR"] == str(tmp_path / "run" / "addons")
    assert "TEST_PASSWORD" not in web_env and chrome_env is None
    assert all("secret-main" not in " ".join(argv) for argv, _ in spawned)
    assert "--host" in web_argv and "127.0.0.1" in web_argv
    assert "--headless=new" in chrome_argv and any(a.startswith("--user-data-dir=") for a in chrome_argv)
    # Only the network process leaves the sandbox (OD-012); no --no-sandbox, no user extensions.
    assert "--disable-features=NetworkServiceSandbox" in chrome_argv and "--disable-extensions" in chrome_argv
    assert "--no-sandbox" not in chrome_argv
    with pytest.raises(ValueError, match="does not send"):
        client.command("reload")


def test_stage_addon_copies_a_valid_addon_without_specs(tmp_path):
    target = stage_addon(EXAMPLE, tmp_path / "addons")
    assert (target / "ForgeExample.toc").is_file() and not (target / "tests").exists()


def test_config_reads_the_browser_section(tmp_path):
    path = tmp_path / "forge.toml"
    path.write_text('[client]\nwow_dir = "W"\nautomation_backend = "browser"\n'
                    '[browser]\nclient_dir = "C"\nlocale = "enGB"\nauth_port = 3725\n')
    cfg = load_config(path)
    assert cfg.automation_backend == "browser" and cfg.browser_locale == "enGB" and cfg.browser_auth_port == 3725
    assert cfg.browser_client_dir == (tmp_path / "C").resolve() or cfg.browser_client_dir.name == "C"
    path.write_text('[client]\nwow_dir = "W"\n[browser]\nlocale = "enUS"\n')
    with pytest.raises(ValueError, match="deDE or enGB"):
        load_config(path)


def test_removed_backends_are_refused_with_a_clear_message(tmp_path):
    """OQ-13: the real-client backends were removed; a config naming one fails with the fix."""
    from addon_forge.config import load_config
    for backend in ("wowcontrol", "win32"):
        path = tmp_path / f"{backend}.toml"
        path.write_text(f'[client]\nwow_dir = "{(tmp_path / "wow").as_posix()}"\nautomation_backend = "{backend}"\n')
        with pytest.raises(ValueError, match="removed on 2026-12-01"):
            load_config(path)
    old = tmp_path / "old.toml"
    old.write_text(f'[client]\nwow_dir = "{(tmp_path / "wow").as_posix()}"\nwine_prefix = "x"\nwindow_name = "y"\n'
                   'report_timeout = 35\nwowcontrol_realm = "z"\n')
    assert load_config(old).automation_backend == "browser"


def test_run_plan_uses_the_browser_backend(tmp_path):
    from addon_forge.agent_workflow import run_plan
    cfg, plan = _plan(tmp_path)
    result = run_plan(cfg, plan)
    assert result["status"] == "plan_only" and result["backend"] == "browser"
    assert any("headless Chromium" in op for op in result["operations"])


def test_setup_only_previews_without_approval(tmp_path):
    from addon_forge.browser_setup import setup
    cfg = Config(wow_dir=tmp_path / "wow", browser_client_dir=tmp_path / "c")
    result = setup(cfg, run=lambda *a, **k: pytest.fail("preview ran a command"))
    assert result["status"] == "plan_only"
    assert any("Chromium build" in step for step in result["steps"]) and any("npm ci" in step for step in result["steps"])


def test_setup_refuses_a_checkout_with_local_changes(tmp_path):
    from addon_forge.browser_setup import setup
    (tmp_path / "c" / ".git").mkdir(parents=True)
    cfg = Config(wow_dir=tmp_path / "wow", browser_client_dir=tmp_path / "c")
    calls = []

    def run(argv, **kwargs):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout=" M src/x.ts\n" if "status" in argv else "", stderr="")
    with pytest.raises(RuntimeError, match="local changes"):
        setup(cfg, approve=True, run=run)
    assert not any("checkout" in argv for argv in calls)


def test_the_pinned_chromium_is_found_in_old_and_new_layouts(tmp_path):
    from addon_forge.browser_client import find_chromium
    from addon_forge.browser_setup import CHROMIUM_REVISION
    with pytest.raises(BrowserError, match=f"Chromium build {CHROMIUM_REVISION} is not installed"):
        find_chromium(root=tmp_path, platform="win32")
    old = tmp_path / f"chromium-{CHROMIUM_REVISION}" / "chrome-win" / "chrome.exe"
    old.parent.mkdir(parents=True)
    old.write_bytes(b"")
    assert find_chromium(root=tmp_path, platform="win32") == old
    new = tmp_path / f"chromium-{CHROMIUM_REVISION}" / "chrome-win64" / "chrome.exe"
    new.parent.mkdir(parents=True)
    new.write_bytes(b"")
    assert find_chromium(root=tmp_path, platform="win32") == new
    linux = tmp_path / f"chromium-{CHROMIUM_REVISION}" / "chrome-linux64" / "chrome"
    linux.parent.mkdir(parents=True)
    linux.write_bytes(b"")
    assert find_chromium(root=tmp_path, platform="linux") == linux
    # Another build never stands in for the pinned one.
    (tmp_path / "chromium-1194" / "chrome-win").mkdir(parents=True)


def test_a_client_gap_only_in_the_client_log_still_ends_as_infrastructure_error(tmp_path):
    cfg, plan = _plan(tmp_path)

    class LogOnly(FakeClient):
        def errors(self, *, page="1", since=0):
            return [{"source": "lua", "message": r"Interface\AddOns\ForgeExample\Core.lua:9: SendAddonMessage is not implemented in wotlk-client"},
                    {"source": "lua", "message": r"Interface\AddOns\Other\x.lua:1: GetFoo is not implemented in wotlk-client"}]
    result = run_browser_session(cfg, plan, approve=True, client_factory=lambda **kw: LogOnly(**kw),
                                 credentials=CREDS.get, checkout=lambda _: "c0ffee")
    assert result["status"] == "infrastructure_error"
    assert "SendAddonMessage" in result["error"] and "GetFoo" not in result["error"]


def test_evidence_keeps_the_clients_ui_messages_and_loot_packets(tmp_path):
    from addon_forge.browser_session import _evidence
    asked = []

    class Logging(FakeClient):
        def log(self, kind, match, *, page="1", since=0):
            asked.append((kind, match))
            return [{"event": match, "args": ["Ihr habt keinen Platz"]}] if kind == "events" else [{"name": "SMSG_LOOT_RESPONSE"}]
    client = Logging(run_dir=tmp_path)
    found = _evidence(client, tmp_path, "r1", {"main": "1"})
    assert asked == [("events", "UI_ERROR_MESSAGE"), ("events", "UI_INFO_MESSAGE"), ("packets", "LOOT")]
    assert len(found["client_messages"]["main"]) == 2 and found["loot_packets"]["main"] == [{"name": "SMSG_LOOT_RESPONSE"}]


def test_enter_world_waits_for_the_character_list(tmp_path):
    """Character select may show before the list arrives: Forge waits for it, then enters."""
    from addon_forge.browser_client import BrowserClient
    client = BrowserClient(client_dir=tmp_path, client_files=tmp_path, run_dir=tmp_path, realm=(1, 2), logins={})
    calls, listed = [], {"n": 0}

    def command(name, args=None, *, page="1", timeout=30):
        calls.append((name, (args or {}).get("lua") or (args or {}).get("code") or (args or {}).get("target")))
        if name == "wait":
            if args["lua"] == "GetNumCharacters() > 0":
                listed["n"] = 1
            return {"ok": True}
        if name == "state":
            return {"screen": "charselect"}
        if name == "lua":
            return {"ok": True, "values": ["Test" if listed["n"] else ""]}
        return None

    client.command = command
    client.enter_world("Test")
    waits = [what for name, what in calls if name == "wait"]
    assert "GetNumCharacters() > 0" in waits
    assert ("click", "CharSelectEnterWorldButton") in calls


def _log_lines(tmp_path):
    log = tmp_path / ".forge-runs" / "run-log.jsonl"
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []


def test_every_approved_live_run_is_logged_with_its_entry_point_and_addon_hash(tmp_path):
    """FR-6.12, SECURITY.md OD-008: one line per approved run; a preview writes nothing."""
    from addon_forge.browser_session import addons_hash
    cfg, plan = _plan(tmp_path)
    run_browser_session(cfg, plan, credentials=CREDS.get, checkout=lambda _: "c0ffee")
    assert _log_lines(tmp_path) == [], "a preview is not a live run"
    result = run_browser_session(cfg, plan, approve=True, client_factory=_factory(), credentials=CREDS.get,
                                 checkout=lambda _: "c0ffee")
    first = _log_lines(tmp_path)[0]
    assert first["entry"] == "cli" and first["plan"] == plan.name and first["status"] == result["status"] == "passed"
    assert first["run_ids"][0] == result["run_id"] and first["client_commit"] == "c0ffee"
    assert first["addons"] == ["ForgeExample"]
    assert first["addons_sha256"] == addons_hash([tmp_path / "ForgeExample"])
    assert "secret" not in json.dumps(first), "no credentials in the log"
    # A changed addon file changes the hash; a spec file does not.
    (tmp_path / "ForgeExample" / "tests").mkdir(exist_ok=True)
    (tmp_path / "ForgeExample" / "tests" / "x.spec.lua").write_text("test('x', function() end)\n")
    assert addons_hash([tmp_path / "ForgeExample"]) == first["addons_sha256"]
    lua = next((tmp_path / "ForgeExample").glob("*.lua"))
    lua.write_text(lua.read_text() + "\n-- changed\n")
    assert addons_hash([tmp_path / "ForgeExample"]) != first["addons_sha256"]
    # A run that fails before any client still counts, and so does an MCP run.
    def broken(_):
        raise BrowserError("checkout moved")
    run_browser_session(cfg, plan, approve=True, client_factory=_factory(), credentials=CREDS.get,
                        checkout=broken, entry="mcp")
    second = _log_lines(tmp_path)[1]
    assert second["entry"] == "mcp" and second["status"] == "infrastructure_error"
    with pytest.raises(ValueError, match="entry point"):
        run_browser_session(cfg, plan, approve=True, entry="shell")


def test_mcp_and_release_runs_name_their_entry_point(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr("addon_forge.browser_session.run_browser_session",
                        lambda cfg, plan, approve=False, entry="cli", **_: seen.append(entry) or {"status": "passed"})
    from addon_forge import mcp_server
    from addon_forge.agent_workflow import run_plan
    from addon_forge.agent_session import run_session
    cfg, plan = _plan(tmp_path)
    run_plan(cfg, plan, approve=True)
    run_session(cfg, plan, approve=True, entry="release")
    assert seen == ["cli", "release"]
    assert "run-log.jsonl" in next(t["description"] for t in mcp_server.TOOLS if t["name"] == "forge_run_plan")


def test_session_time_limit_follows_the_plan():
    """FR-16.14: 240 s plus the plan's waits; lord_marrowgar 600 s until measured."""
    from addon_forge.browser_session import session_limit
    assert session_limit({"steps": []}) == 240
    assert session_limit({"steps": [{"type": "wait", "value": 60}, {"type": "slash", "value": "/x"},
                                    {"type": "wait", "value": 120}]}) == 420
    assert session_limit({"fixtures": ["lord_marrowgar"], "steps": [{"type": "wait", "value": 60}]}) == 600
    # FR-10.19: 45 s for each boss_loot step.
    assert session_limit({"fixtures": ["master_loot", "boss_loot"], "steps": [
        {"type": "boss_kill", "value": "rotface"}, {"type": "boss_target", "value": "gunship_battle"},
        {"type": "chest_open", "value": "gunship_armory"}, {"type": "wait", "value": 5}]}) == 240 + 5 + 3 * 45
    # FR-10.19 (2026-12-07): a quest_add is one boss step; a shard_kill may kill five times.
    assert session_limit({"fixtures": ["master_loot", "boss_loot"], "steps": [
        {"type": "quest_add", "value": "shadowmourne_shards"},
        {"type": "shard_kill", "value": "festergut_25h"}]}) == 240 + 45 + 5 * 45
    # FR-10.8: 60 s to start the fight, 30 s for each forge_boss step (ASSUMPTION until measured).
    assert session_limit({"fixtures": ["master_loot", "boss_fight"], "steps": [
        {"type": "forge_boss", "value": "phase_2"}, {"type": "forge_boss", "value": "kill"}]}) == 240 + 60 + 2 * 30
    from addon_forge.browser_session import unsupported
    assert unsupported({"fixtures": ["master_loot", "boss_fight"],
                        "steps": [{"type": "forge_boss", "value": "kill"}]}) == []


class HangingClient(FakeClient):
    """Hangs on entering the world until something closes it; the killed call then fails on its own."""

    def __init__(self, **kwargs):
        import threading
        super().__init__(**kwargs)
        self.killed = threading.Event()

    def close(self):
        self.killed.set()

    def enter_world(self, character, *, page="1"):
        assert self.killed.wait(10), "the watchdog never closed the client"
        raise OSError("pipe closed")   # the follow-on error a killed process gives


def test_a_hung_session_ends_at_its_time_limit_with_the_running_stage(tmp_path):
    """FR-16.14, NFR-1.5: the time limit wins over the killed call's own error, and is logged."""
    cfg, plan = _plan(tmp_path)
    result = run_browser_session(cfg, plan, approve=True, client_factory=lambda **kw: HangingClient(**kw),
                                 credentials=CREDS.get, checkout=lambda _: "c0ffee", time_limit=2)
    assert result["status"] == "infrastructure_error" and result["stage"] == "login"
    assert result["error"] == "session time limit (2 s) exceeded"
    saved = json.loads((tmp_path / ".forge-runs" / f"{result['run_id']}.json").read_text(encoding="utf-8"))
    assert saved["error"] == result["error"]
    log = (tmp_path / ".forge-runs" / "run-log.jsonl").read_text(encoding="utf-8").splitlines()
    assert json.loads(log[-1])["status"] == "infrastructure_error"
    # A session that finishes in time is untouched by the watchdog.
    assert run_browser_session(cfg, plan, approve=True, client_factory=_factory(), credentials=CREDS.get,
                               checkout=lambda _: "c0ffee", time_limit=30)["status"] == "passed"


def test_a_session_reports_how_long_each_stage_and_step_took(tmp_path):
    """FR-16.15: timings per stage and per step, as evidence only."""
    cfg, plan = _plan(tmp_path, steps=[{"type": "wait", "value": 0.1}, {"type": "screenshot", "value": "start"}])
    result = run_browser_session(cfg, plan, approve=True, client_factory=_factory(),
                                 credentials=CREDS.get, checkout=lambda _: "c0ffee")
    assert result["status"] == "passed", result
    timings = result["timings"]
    for stage in ("static", "offline", "client", "deploy", "login", "steps", "suite", "logout", "total"):
        assert isinstance(timings[stage], float) and timings[stage] >= 0, stage
    assert "fixture" not in timings, "a stage the session never reached is not listed"
    assert timings["total"] >= timings["offline"] + timings["login"]
    assert all(isinstance(step["seconds"], float) for step in result["steps"])
    saved = json.loads((tmp_path / ".forge-runs" / f"{result['run_id']}.json").read_text(encoding="utf-8"))
    assert saved["timings"] == timings
    # A run that stops early still says where its time went.
    hung = run_browser_session(cfg, plan, approve=True, client_factory=lambda **kw: HangingClient(**kw),
                               credentials=CREDS.get, checkout=lambda _: "c0ffee", time_limit=2)
    assert hung["status"] == "infrastructure_error" and "login" in hung["timings"]


def test_wait_until_runs_on_the_browser_backend(tmp_path):
    """FR-16.17 on the browser backend: the shared step runner polls the client page."""
    step = {"type": "wait_until", "value": ["frame", "ForgeExampleFrame", "Ready", 5]}
    cfg, plan = _plan(tmp_path, steps=[step])
    assert unsupported(json.loads(plan.read_text())) == []
    FakeClient.instances.clear()
    result = run_browser_session(cfg, plan, approve=True, client_factory=_factory(),
                                 credentials=CREDS.get, checkout=lambda _: "c0ffee")
    assert result["status"] == "passed", result
    assert result["steps"][0]["result"] == "ok"
    assert any("ForgeTestBridge.frames" in sent[1] and "Ready" in sent[1]
               for sent in FakeClient.instances[0].sent if len(sent) == 2)


def test_missing_chromium_libraries_stop_setup_with_the_distro_command(tmp_path, monkeypatch):
    """FR-17.9: on Linux setup checks Chromium's libraries with ldd and never installs them itself."""
    from addon_forge import browser_setup
    assert browser_setup.install_hint('ID=ubuntu\nID_LIKE=debian\n') == browser_setup.DISTRO_HINTS["debian"]
    assert browser_setup.install_hint('ID="linuxmint"\nID_LIKE="ubuntu debian"\n').startswith("sudo npx playwright@")
    assert browser_setup.install_hint("ID=fedora\n").startswith("sudo dnf install")
    assert browser_setup.install_hint("ID=endeavouros\nID_LIKE=arch\n").startswith("sudo pacman")
    assert browser_setup.install_hint("ID=alpine\n") is None
    (tmp_path / "c" / ".git").mkdir(parents=True)
    (tmp_path / "realm" / "src" / "server").mkdir(parents=True)
    chrome = tmp_path / "chrome"
    chrome.write_text("")
    cfg = Config(wow_dir=tmp_path / "wow", browser_client_dir=tmp_path / "c", realm_dir=tmp_path / "realm",
                 browser_chromium=chrome)
    monkeypatch.setattr(browser_setup.sys, "platform", "linux")
    calls = []

    def run(argv, **kwargs):
        calls.append(argv)
        if argv[-1] == "--version":
            return subprocess.CompletedProcess(argv, 0, stdout="v22.23.5\n", stderr="")
        if argv[0] == "ldd":
            return subprocess.CompletedProcess(argv, 0, stderr="", stdout=(
                "\tlibnss3.so => not found\n\tlibc.so.6 => /lib/libc.so.6 (0x1)\n\tlibgbm.so.1 => not found\n"))
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")
    with pytest.raises(RuntimeError, match="libgbm.so.1, libnss3.so") as failure:
        browser_setup.setup(cfg, approve=True, run=run)
    assert "never runs sudo" in str(failure.value)
    assert not any("sudo" in argv or "install-deps" in argv for argv in calls)


def test_party_fixture_runs_peers_on_the_browser(tmp_path, monkeypatch):
    """FR-10.11 (issue #36): peers are refused on the browser, except as the party fixture's bots."""
    from contextlib import contextmanager
    from addon_forge import party_scenario
    seen = {}

    @contextmanager
    def fixture(cfg, *, character, peers, output, client, lane=1):
        seen.update(character=character, peers=peers, client=client)
        yield {"fixture": "party", "peers": ["Fpaone", "Fpatwo"], "party_count": peers}
    monkeypatch.setattr(party_scenario, "party_fixture", fixture)
    cfg, plan = _plan(tmp_path, peers=2, fixtures=["party"])
    assert unsupported(json.loads(plan.read_text())) == []
    FakeClient.instances.clear()
    result = run_browser_session(cfg, plan, approve=True, client_factory=_factory(),
                                 credentials=CREDS.get, checkout=lambda _: "c0ffee")
    assert result["status"] == "passed", result
    assert seen["character"] == "Forgechar" and seen["peers"] == 2
    assert result["fixtures"]["party"]["peers"] == ["Fpaone", "Fpatwo"]
    assert "master_loot" not in result["fixtures"]


def test_the_member_addon_selection_is_fixed_lua_with_checked_names(tmp_path):
    """FR-16.19 (#169), SC-004: EnableAddOn/DisableAddOn and IsAddOnLoaded with JSON-encoded folder names."""
    client = BrowserClient(client_dir=tmp_path, client_files=tmp_path, run_dir=tmp_path, realm=(1, 2), logins={})
    sent = []
    client.lua = lambda code, page="1": sent.append((page, code)) or "1,0"
    client.select_addons(["RaidLedger", "ForgeTestBridge"], ["RaidWishlist"], page="2")
    assert sent[-1] == ("2", 'for _, n in ipairs({"RaidLedger", "ForgeTestBridge"}) do EnableAddOn(n) end '
                             'for _, n in ipairs({"RaidWishlist"}) do DisableAddOn(n) end return \'ok\'')
    assert client.loaded_addons(["RaidLedger", "RaidWishlist"], page="2") == {"RaidLedger": True, "RaidWishlist": False}
    for bad in (['x") DisableAllAddOns() --'], ["../x"], [""]):
        with pytest.raises(ValueError):
            client.select_addons(bad, [])
    with pytest.raises(BrowserError):
        client.loaded_addons(["A", "B", "C"])


def test_a_counter_check_run_skips_only_the_offline_specs(tmp_path, monkeypatch):
    """FR-6.17: the old code fails the new specs, so the REF run skips them; static checks still run."""
    import addon_forge.agent_workflow as workflow
    monkeypatch.setattr(workflow, "_offline", lambda addon: pytest.fail("the offline gate ran"))
    cfg, plan = _plan(tmp_path)
    result = run_browser_session(cfg, plan, approve=True, client_factory=_factory(),
                                 credentials=CREDS.get, checkout=lambda _: "c0ffee", offline_gate=False)
    assert result["status"] == "passed" and result["offline_skipped"] is True
    (tmp_path / "ForgeExample" / "ForgeExample.lua").write_bytes(b"\x1bLua\x51\x00")   # bytecode (SC-025)
    result = run_browser_session(cfg, plan, approve=True, client_factory=lambda **_: pytest.fail("started"),
                                 credentials=CREDS.get, checkout=lambda _: "c0ffee", offline_gate=False)
    assert result["status"] == "failed" and result["stage"] == "static"
