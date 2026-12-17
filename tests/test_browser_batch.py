"""FR-16.19: several plans in one login; ReloadUI between them; each plan judged and logged on its own."""
import json
import shutil

import pytest

from addon_forge.browser_client import BrowserError
from addon_forge.browser_session import run_browser_batch
from test_browser_backend import CREDS, EXAMPLE, FakeClient, _plan


class ReloadingClient(FakeClient):
    def __init__(self, *, fail_reload=False, ignore_selection=False, **kwargs):
        super().__init__(**kwargs)
        self.reloads, self.fail_reload = [], fail_reload
        self.selections, self.ignore_selection, self.enabled = [], ignore_selection, {}

    def reload_ui(self, character, *, page="1", forget=()):
        self.forgotten = tuple(forget)
        if self.fail_reload:
            raise BrowserError(f"Page {page} did not come back from ReloadUI within 60 s")
        self.reloads.append((page, character))

    def select_addons(self, enabled, disabled, *, page="1"):
        """The client's EnableAddOn/DisableAddOn before ReloadUI; the reload then loads by them."""
        self.selections.append((page, tuple(enabled), tuple(disabled)))
        if not self.ignore_selection:
            self.enabled.update({name: True for name in enabled} | {name: False for name in disabled})

    def loaded_addons(self, names, *, page="1"):
        return {name: self.enabled.get(name, True) for name in names}


def _second(tmp_path, name, **extra):
    body = {"version": 1, "addon": "ForgeExample", "character": "Forgechar", "peers": 0,
            "checks": [{"type": "player_in_world", "value": True}], **extra}
    plan = tmp_path / name
    plan.write_text(json.dumps(body))
    return plan


def _run(cfg, plans, **options):
    FakeClient.instances.clear()
    return run_browser_batch(cfg, plans, approve=True, credentials=CREDS.get, checkout=lambda _: "c0ffee",
                             client_factory=lambda **kw: ReloadingClient(**options, **kw))


def test_plans_with_the_same_login_share_one_client_and_reload_between_them(tmp_path):
    cfg, first = _plan(tmp_path)
    second = _second(tmp_path, "ForgeExample-second-acceptance.json")
    third = _second(tmp_path, "ForgeExample-third-acceptance.json")
    results = _run(cfg, [first, second, third])
    assert [r["status"] for r in results] == ["passed", "passed", "passed"]
    assert len(FakeClient.instances) == 1
    client = FakeClient.instances[0]
    assert client.entered == [("1", "Forgechar")] and client.logged_out == [] and client.closed   # FR-16.23
    assert client.reloads == [("1", "Forgechar"), ("1", "Forgechar")]
    assert len({r["run_id"] for r in results}) == 3
    assert [r["batch"]["index"] for r in results] == [1, 2, 3]
    assert "login" in results[0]["timings"] and "login" not in results[1]["timings"]
    assert "reload" in results[1]["timings"] and "reload" in results[2]["timings"]
    for result in results:
        saved = json.loads((tmp_path / ".forge-runs" / f"{result['run_id']}.json").read_text(encoding="utf-8"))
        assert saved["status"] == "passed"
    log = [json.loads(line) for line in (tmp_path / ".forge-runs" / "run-log.jsonl").read_text().splitlines()]
    assert [entry["status"] for entry in log] == ["passed"] * 3
    # Each plan ran its own bridge suite under its own run ID.
    suites = [code for _, code in [s for s in client.sent if len(s) == 2] if "RunJSON" in code]
    assert len(suites) == 3


def test_plans_for_another_character_get_their_own_client(tmp_path):
    cfg, first = _plan(tmp_path)
    other = _second(tmp_path, "ForgeExample-other-acceptance.json", character="Otherchar")
    results = _run(cfg, [first, other])
    assert [r["status"] for r in results] == ["passed", "passed"]
    assert [c.entered for c in FakeClient.instances] == [[("1", "Forgechar")], [("1", "Otherchar")]]
    assert all("batch" not in r for r in results)


def test_a_plan_that_fails_its_offline_gate_never_joins_the_batch(tmp_path):
    cfg, first = _plan(tmp_path)
    broken = tmp_path / "Broken"
    shutil.copytree(EXAMPLE, broken)
    (broken / "ForgeExample.toc").rename(broken / "Broken.toc")
    (broken / "ForgeExample.lua").write_text("local x = = 1\n")
    bad = tmp_path / "Broken-acceptance.json"
    bad.write_text(json.dumps({"version": 1, "addon": "Broken", "character": "Forgechar", "peers": 0,
                               "checks": [{"type": "player_in_world", "value": True}]}))
    results = _run(cfg, [bad, first])
    assert results[0]["status"] == "failed" and results[0]["stage"] == "static"
    assert results[1]["status"] == "passed" and len(FakeClient.instances) == 1


def test_a_reload_that_never_returns_ends_that_plan_and_the_rest_as_infrastructure_errors(tmp_path):
    cfg, first = _plan(tmp_path)
    second = _second(tmp_path, "ForgeExample-second-acceptance.json")
    third = _second(tmp_path, "ForgeExample-third-acceptance.json")
    results = _run(cfg, [first, second, third], fail_reload=True)
    assert results[0]["status"] == "passed"
    assert results[1]["status"] == "infrastructure_error" and results[1]["stage"] == "reload"
    assert "ReloadUI" in results[1]["error"]
    assert results[1]["screenshot"].endswith(results[1]["run_id"] + "-reload.png"), "a failed reload keeps what the page showed"
    assert results[2]["status"] == "infrastructure_error" and results[2]["stage"] == "batch"
    assert "independent" not in results[2]


def test_a_failed_plan_does_not_stop_the_next(tmp_path):
    cfg, first = _plan(tmp_path, checks=[{"type": "frame_visible", "value": "NoSuchFrame"}])
    second = _second(tmp_path, "ForgeExample-second-acceptance.json")
    results = _run(cfg, [first, second])
    assert [r["status"] for r in results] == ["failed", "passed"]


def test_previews_of_several_plans_start_nothing(tmp_path):
    cfg, first = _plan(tmp_path)
    second = _second(tmp_path, "ForgeExample-second-acceptance.json")
    results = run_browser_batch(cfg, [first, second], client_factory=lambda **_: pytest.fail("started"))
    assert [r["status"] for r in results] == ["plan_only", "plan_only"]


def test_reload_ui_waits_for_the_fresh_interface_and_checks_the_character(tmp_path):
    from addon_forge.browser_client import BrowserClient
    client = BrowserClient(client_dir=tmp_path, client_files=tmp_path, run_dir=tmp_path, realm=(1, 2), logins={})
    sent, answers = [], iter([False, BrowserError("no Lua state while reloading"), True])

    def wait_lua(condition, page="1", timeout=60):
        sent.append(("wait", condition))
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer
    client.wait_lua = wait_lua
    client.lua = lambda code, page="1": sent.append(("lua", code)) or "Forgechar"
    client.reload_ui("Forgechar", sleep=lambda s: None)
    assert sent[0] == ("lua", "FORGE_RELOAD_PENDING = true ReloadUI() return 'ok'")
    assert [kind for kind, _ in sent].count("wait") == 3
    assert "FORGE_RELOAD_PENDING == nil" in sent[1][1] and "ForgeTestBridge ~= nil" in sent[1][1]
    client.wait_lua = lambda condition, page="1", timeout=60: True
    client.lua = lambda code, page="1": "Someone"
    with pytest.raises(BrowserError, match="the plan wants Forgechar"):
        client.reload_ui("Forgechar", sleep=lambda s: None)
    client.wait_lua = lambda condition, page="1", timeout=60: False
    client.lua = lambda code, page="1": "ok"
    with pytest.raises(BrowserError, match="did not come back from ReloadUI within 0.01 s"):
        client.reload_ui("Forgechar", timeout=0.01, sleep=lambda s: None)


def test_reload_condition_holds_in_a_client_without_is_logged_in():
    """Found live 2026-12-02 (runs 9caa5b7b0523, f936f8eca8d8): the browser client has no IsLoggedIn,
    so a condition on it never held. The fresh bridge's own PLAYER_LOGIN count proves the login event."""
    from lupa import LuaRuntime
    from addon_forge.browser_client import BrowserClient
    lua = LuaRuntime(unpack_returned_tuples=True)
    lua.execute("PlayerFrame = { IsShown = function() return true end } "
                "ForgeTestBridge = { eventCounts = {} }")
    check = lua.eval("function() return (" + BrowserClient.RELOADED + ") and true or false end")
    assert check() is False, "the bridge is back, but PLAYER_LOGIN has not fired yet"
    lua.execute("ForgeTestBridge.eventCounts.PLAYER_LOGIN = 1")
    assert check() is True
    lua.execute("FORGE_RELOAD_PENDING = true")
    assert check() is False, "the old Lua state, before the reload took effect"
    assert "IsLoggedIn" not in BrowserClient.RELOADED


def test_each_plan_in_a_batch_starts_without_the_saved_data_of_the_one_before(tmp_path):
    """Found live 2026-12-02 (run d493ee22186a): a reload keeps SavedVariables, a new client has none."""
    cfg, first = _plan(tmp_path)
    toc = next((tmp_path / "ForgeExample").glob("*.toc"))
    toc.write_text("## SavedVariablesPerCharacter: ForgeExampleCharDB\n" + toc.read_text(encoding="utf-8"),
                   encoding="utf-8")
    second = _second(tmp_path, "ForgeExample-second-acceptance.json")
    results = _run(cfg, [first, second])
    assert [r["status"] for r in results] == ["passed", "passed"]
    forgotten = FakeClient.instances[0].forgotten
    assert {"ForgeExampleCharDB", "ForgeTestReport"} <= set(forgotten)


def test_reload_ui_empties_only_valid_saved_variable_names_before_reloading(tmp_path):
    from addon_forge.browser_client import BrowserClient
    client = BrowserClient(client_dir=tmp_path, client_files=tmp_path, run_dir=tmp_path, realm=(1, 2), logins={})
    sent = []
    client.lua = lambda code, page="1": sent.append(code) or "Forgechar"
    client.wait_lua = lambda condition, page="1", timeout=60: True
    client.reload_ui("Forgechar", forget=("RaidLedgerDB", "ForgeTestReport"), sleep=lambda s: None)
    assert sent[0] == ('for _, n in ipairs({"RaidLedgerDB", "ForgeTestReport"}) do _G[n] = nil end '
                       "FORGE_RELOAD_PENDING = true ReloadUI() return 'ok'")
    with pytest.raises(ValueError):
        client.reload_ui("Forgechar", forget=('x") os.exit() --',), sleep=lambda s: None)


class LoggingClient(ReloadingClient):
    """A client whose error log keeps running across ReloadUI, like wotlk-client's."""
    gap = {"source": "lua", "message": r"Interface\AddOns\ForgeExample\Core.lua:9: GetFoo is not implemented in wotlk-client"}

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.log_entries, self.asked = [], []

    def rpc(self, page="1"):
        call = super().rpc(page)

        def first_plan_hits_a_gap(method, params, expected_pid=None):
            if "RunJSON" in params["code"] and not self.reloads:
                self.log_entries.append({**self.gap, "seq": len(self.log_entries) + 1})
            return call(method, params, expected_pid)
        return first_plan_hits_a_gap

    def log_marks(self, *, page="1"):
        return {"errors": len(self.log_entries), "events": 7, "packets": 9}

    def errors(self, *, page="1", since=0):
        self.asked.append(("errors", since))
        return [entry for entry in self.log_entries if entry["seq"] > since]

    def log(self, kind, match, *, page="1", since=0):
        self.asked.append((kind, since))
        return []


def test_each_plan_sees_only_its_own_client_logs(tmp_path):
    """Found live 2026-12-02: the client's logs run on across ReloadUI, so a batch's evidence was cumulative."""
    cfg, first = _plan(tmp_path)
    second = _second(tmp_path, "ForgeExample-second-acceptance.json")
    FakeClient.instances.clear()
    results = run_browser_batch(cfg, [first, second], approve=True, credentials=CREDS.get, checkout=lambda _: "c0ffee",
                                client_factory=lambda **kw: LoggingClient(**kw))
    assert results[0]["status"] == "infrastructure_error" and "GetFoo" in results[0]["error"]
    assert results[1]["status"] == "passed", "the first plan's client error never judges the second"
    assert results[1]["client_errors"]["main"] == []
    client = FakeClient.instances[0]
    assert client.asked[:4] == [("errors", 0), ("events", 0), ("events", 0), ("packets", 0)]
    assert client.asked[4:] == [("errors", 1), ("events", 7), ("events", 7), ("packets", 9)]


def test_log_marks_and_since_go_to_the_client(tmp_path):
    from addon_forge.browser_client import BrowserClient
    client = BrowserClient(client_dir=tmp_path, client_files=tmp_path, run_dir=tmp_path, realm=(1, 2), logins={})
    sent = []

    def command(name, args=None, *, page="1", timeout=30):
        sent.append((name, args))
        return {"logs": {"errors": 3, "events": 40, "packets": 500}} if name == "state" else {"entries": [], "last": 3}
    client.command = command
    assert client.log_marks() == {"errors": 3, "events": 40, "packets": 500}
    client.errors(since=3)
    client.log("packets", "LOOT", since=500)
    assert sent[1:] == [("errors", {"since": 3}), ("packets", {"match": "LOOT", "limit": 200, "since": 500})]
    client.command = lambda name, args=None, **_: {"screen": "world"}
    assert client.log_marks() == {}, "a client without log positions gives the whole log"


def _helper(tmp_path):
    """A second addon, so the member can load one or both."""
    helper = tmp_path / "Helper"
    helper.mkdir()
    (helper / "Helper.toc").write_text("## Interface: 30300\n## Title: Helper\nHelper.lua\n")
    (helper / "Helper.lua").write_text("local _, ns = ...\nns.ready = true\n")


def test_two_player_plans_with_different_member_addons_share_one_login(tmp_path):
    """FR-16.19 (#169) AC-01/AC-02: one client pair; before the second plan the member's page gets that
    plan's selection, and Forge checks after the reload that the member loads exactly it."""
    cfg, first = _plan(tmp_path, companions=["Helper"], member="Raidmember", member_addons=["ForgeExample"])
    _helper(tmp_path)
    second = _second(tmp_path, "ForgeExample-both-acceptance.json", companions=["Helper"], member="Raidmember",
                     member_addons=["ForgeExample", "Helper"])
    third = _second(tmp_path, "ForgeExample-one-acceptance.json", companions=["Helper"], member="Raidmember",
                    member_addons=["ForgeExample"])
    results = _run(cfg, [first, second, third])
    assert [r["status"] for r in results] == ["passed"] * 3, results
    assert len(FakeClient.instances) == 1
    client = FakeClient.instances[0]
    assert client.entered == [("1", "Forgechar"), ("2", "Raidmember")]
    assert client.selections == [("2", ("ForgeExample", "Helper", "ForgeTestBridge"), ()),
                                 ("2", ("ForgeExample", "ForgeTestBridge"), ("Helper",))]
    assert results[1]["member_loaded"] == ["ForgeExample", "Helper"]
    assert results[2]["member_loaded"] == ["ForgeExample"]
    # The first plan still gets its selection from the account's AddOns.txt before the login.
    assert "Helper: disabled" in (client.wtf_dir / "Account" / "FORGEMEMBER" / "AddOns.txt").read_text()


def test_a_member_that_loads_the_wrong_addons_ends_the_batch(tmp_path):
    """FR-16.19 (#169): a plan is never judged on the wrong add-ons."""
    cfg, first = _plan(tmp_path, companions=["Helper"], member="Raidmember", member_addons=["ForgeExample"])
    _helper(tmp_path)
    second = _second(tmp_path, "ForgeExample-both-acceptance.json", companions=["Helper"], member="Raidmember",
                     member_addons=["ForgeExample", "Helper"])
    # The member keeps loading Helper although the second plan turns it off.
    results = _run(cfg, [second, first], ignore_selection=True)
    assert results[0]["status"] == "passed"
    assert results[1]["status"] == "infrastructure_error" and "Helper" in results[1]["error"]


def test_plans_with_the_same_addons_in_another_order_share_one_login(tmp_path):
    """#169 AC-01: RaidLedger with RaidWishlist and RaidWishlist with RaidLedger stage the same add-ons."""
    cfg, first = _plan(tmp_path, companions=["Helper"], member="Raidmember", member_addons=["Helper"])
    _helper(tmp_path)
    second = _second(tmp_path, "Helper-acceptance.json", addon="Helper", companions=["ForgeExample"],
                     member="Raidmember", member_addons=["Helper", "ForgeExample"])
    results = _run(cfg, [first, second])
    assert [r["status"] for r in results] == ["passed", "passed"], results
    assert len(FakeClient.instances) == 1
    assert results[1]["member_loaded"] == ["Helper", "ForgeExample"]
