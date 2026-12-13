import json
from pathlib import Path
import pytest

from addon_forge.agent_workflow import run_plan
from addon_forge.config import Config
from addon_forge.scenario_plan import evaluate, validate_plan, watch_paths


def setup_plan(tmp_path, peers=0, checks=None, spec=None, **extra):
    addon = tmp_path / "ForgeExample"
    addon.mkdir(parents=True)
    (addon / "ForgeExample.toc").write_text("## Interface: 30300\nForgeExample.lua\n")
    (addon / "ForgeExample.lua").write_text("local frame = CreateFrame('Frame')\n")
    if spec:
        (addon / "tests").mkdir()
        (addon / "tests" / "x.spec.lua").write_text(spec)
    plan = tmp_path / "acceptance.json"
    plan.write_text(json.dumps({
        "version":1, "addon":"ForgeExample","character":"Forgechar",
        "peers":peers,"checks":checks or [{"type":"player_in_world","value":True}], **extra
    }))
    cfg=Config(wow_dir=tmp_path/"test-wow", realm_dir=tmp_path/"realm")
    return cfg,plan


def test_preview_does_not_mutate_or_open_wow(tmp_path, monkeypatch):
    cfg, plan=setup_plan(tmp_path)
    def never(*args,**kwargs):
        pytest.fail("preview may not start the client")
    monkeypatch.setattr("addon_forge.browser_session.BrowserClient", never)
    monkeypatch.setattr("addon_forge.browser_session.check_checkout", never)
    result = run_plan(cfg,plan)
    assert result["status"]=="plan_only" and result["backend"] == "browser"
    assert "Run offline headless specs" in result["operations"]


def test_failing_offline_spec_stops_before_deploy(tmp_path, monkeypatch):
    cfg,plan=setup_plan(tmp_path, spec="test('broken', function() expect(1).toBe(2) end)\n")
    def never(*a, **k):
        pytest.fail("a failing offline spec must not reach the client")
    monkeypatch.setattr("addon_forge.browser_session.BrowserClient", never)
    monkeypatch.setattr("addon_forge.browser_session.check_checkout", never)
    result = run_plan(cfg, plan, approve=True)
    assert result["status"] == "failed" and result["stage"] == "offline"
    assert result["offline"]["failures"][0]["failed_tests"][0]["name"] == "broken"


BASE = {"version": 1, "addon": "X1", "character": "Test", "peers": 0}


def test_new_checks_are_strict_about_keys_and_values():
    ok = validate_plan({**BASE, "checks": [
        {"type": "frame_text_contains", "frame": "XFrame", "value": "ready"},
        {"type": "global_equals", "path": "XDB.history.1.item", "value": "Abyssal Crest"},
        {"type": "chat_contains", "value": "won by"},
        {"type": "event_fired", "value": "LOOT_OPENED"},
        {"type": "no_lua_errors", "value": True}]})
    assert watch_paths(ok) == ("XDB.history.1.item",)
    for bad in ({"type": "global_equals", "path": "XDB[1]", "value": 1},
                {"type": "global_equals", "path": "XDB.a", "value": {"nested": 1}},
                {"type": "frame_text_contains", "value": "x"},
                {"type": "event_fired", "value": "loot_opened"},
                {"type": "chat_contains", "value": "line\nbreak"},
                {"type": "no_lua_errors", "value": False}):
        with pytest.raises(ValueError):
            validate_plan({**BASE, "checks": [bad]})
    with pytest.raises(ValueError):
        validate_plan({**BASE, "fixtures": ["teleport"], "checks": [{"type": "player_in_world", "value": True}]})
    with pytest.raises(ValueError):
        validate_plan({**BASE, "peers": 1, "fixtures": ["master_loot"],
                       "checks": [{"type": "player_in_world", "value": True}]})


def test_evaluate_new_checks_against_snapshot():
    plan = validate_plan({**BASE, "checks": [
        {"type": "frame_text_contains", "frame": "XFrame", "value": "ready"},
        {"type": "global_equals", "path": "XDB.count", "value": 3},
        {"type": "global_equals", "path": "XDB.flag", "value": True},
        {"type": "global_equals", "path": "XDB.gone", "value": None},
        {"type": "chat_contains", "value": "won by Bob"},
        {"type": "event_fired", "value": "LOOT_OPENED"},
        {"type": "no_lua_errors", "value": True}]})
    good = {"completed": True, "errors": {}, "snapshot": {
        "frames": {"XFrame": {"shown": True, "visible": True, "text": "X ready"}},
        "values": {"XDB.count": 3, "XDB.flag": True}, "chat": ["[Loot] crest won by Bob (97)."],
        "events": {"LOOT_OPENED": 2}}}
    assert evaluate(plan, good)["status"] == "passed"
    bad = {"completed": True, "errors": ["Core.lua:3: boom"], "snapshot": {
        "frames": {"XFrame": {"shown": True, "visible": True, "text": "X loading"}},
        "values": {"XDB.count": "3", "XDB.flag": 1, "XDB.gone": 0}, "chat": {}, "events": {}}}
    checks = evaluate(plan, bad)["checks"]
    assert [c["passed"] for c in checks] == [False] * 7


def test_other_addons_errors_do_not_fail_this_addon():
    from addon_forge.bridge import judge
    from addon_forge.scenario_plan import split_errors
    foreign = "Interface\\AddOns\\RaidLedger\\RaidLedger.lua:158: attempt to call method 'SetTextColor'"
    own = "Interface\\AddOns\\ForgeExample\\ForgeExample.lua:3: boom"
    bare = "[string \"x\"]:1: unattributed"
    assert split_errors([foreign, own, bare], "ForgeExample") == ([own, bare], [foreign])
    base = {"completed": True, "runId": "r1", "tests": [{"name": "bridge_loaded", "status": "passed"}]}
    ok = judge({**base, "errors": [foreign]}, "r1", owner="ForgeExample")
    assert ok.status == "passed" and ok.details["foreign_errors"] == [foreign]
    assert judge({**base, "errors": [foreign]}, "r1").status == "failed"   # no owner: strict
    assert judge({**base, "errors": [own]}, "r1", owner="ForgeExample").status == "failed"
    plan = validate_plan({**BASE, "addon": "ForgeExample", "checks": [{"type": "no_lua_errors", "value": True}]})
    assert evaluate(plan, {"completed": True, "errors": [foreign], "snapshot": {}})["status"] == "passed"


def test_steps_are_strictly_validated():
    ok = validate_plan({**BASE, "steps": [
        {"type": "slash", "value": "/x1 start"}, {"type": "wait", "value": 1.5},
        {"type": "roll", "value": [1, 100]}, {"type": "click", "value": "XAward"}],
        "checks": [{"type": "player_in_world", "value": True}]})
    assert [s["type"] for s in ok["steps"]] == ["slash", "wait", "roll", "click"]
    for bad in ({"type": "slash", "value": "/x1 start; /logout"}, {"type": "slash", "value": "say hi"},
                {"type": "roll", "value": [0, 100]}, {"type": "roll", "value": [50, 10]},
                {"type": "wait", "value": 61}, {"type": "wait", "value": True},
                {"type": "click", "value": "x'] os.exit()"}, {"type": "lua", "value": "print(1)"}):
        with pytest.raises(ValueError):
            validate_plan({**BASE, "steps": [bad], "checks": [{"type": "player_in_world", "value": True}]})
    with pytest.raises(ValueError, match="180"):
        validate_plan({**BASE, "steps": [{"type": "wait", "value": 60}] * 4,
                       "checks": [{"type": "player_in_world", "value": True}]})


def test_steps_may_only_run_the_addons_own_slash_commands(tmp_path):
    cfg, plan = setup_plan(tmp_path, steps=[{"type": "slash", "value": "/logout"}])
    with pytest.raises(ValueError, match="own slash commands"):
        run_plan(cfg, plan)
    (tmp_path / "ForgeExample" / "ForgeExample.lua").write_text(
        'SLASH_FORGEEXAMPLE1 = "/forgeexample"\nSlashCmdList.FORGEEXAMPLE = function() end\n')
    cfg2, plan2 = setup_plan(tmp_path / "ok", steps=[{"type": "slash", "value": "/forgeexample start"}])
    (tmp_path / "ok" / "ForgeExample" / "ForgeExample.lua").write_text(
        'SLASH_FORGEEXAMPLE1 = "/forgeexample"\nSlashCmdList.FORGEEXAMPLE = function() end\n')
    assert run_plan(cfg2, plan2)["status"] == "plan_only"


def test_step_runner_sends_fixed_lua_and_stops_on_failure():
    from addon_forge.plan_steps import StepFailed, run_steps
    codes, waits = [], []
    def rpc(method, params=None, *, expected_pid):
        codes.append(params["code"])
        return {"ok": True, "result": "hidden" if "ForgeTestBridge.frames" in params["code"] else "ok"}
    steps = [{"type": "slash", "value": "/ledger start"}, {"type": "wait", "value": 2},
             {"type": "roll", "value": [1, 100]}, {"type": "click", "value": "RaidLedgerAward"},
             {"type": "roll", "value": [1, 100]}]
    with pytest.raises(StepFailed, match="Step 4 click 'RaidLedgerAward' failed: hidden"):
        run_steps(steps, 9, rpc=rpc, sleep=waits.append)
    assert waits == [2] and len(codes) == 3
    assert 'local cmd, rest = "/ledger", "start"' in codes[0]
    assert codes[1] == "RandomRoll(1, 100) return 'ok'"


def test_peer_and_screenshot_steps_are_validated():
    ok = validate_plan({**BASE, "fixtures": ["master_loot"], "steps": [
        {"type": "peer_roll", "value": [1, 100]}, {"type": "peer_trade", "value": 20513},
        {"type": "screenshot", "value": "roll_log"}],
        "checks": [{"type": "player_in_world", "value": True}]})
    assert [s["type"] for s in ok["steps"]] == ["peer_roll", "peer_trade", "screenshot"]
    for bad in ({"type": "peer_roll", "value": [0, 100]}, {"type": "peer_trade", "value": True},
                {"type": "peer_trade", "value": "20513"}, {"type": "peer_trade", "value": 0},
                {"type": "screenshot", "value": "../x"}, {"type": "screenshot", "value": ""}):
        with pytest.raises(ValueError):
            validate_plan({**BASE, "fixtures": ["master_loot"], "steps": [bad],
                           "checks": [{"type": "player_in_world", "value": True}]})
    with pytest.raises(ValueError, match="master_loot"):
        validate_plan({**BASE, "steps": [{"type": "peer_roll", "value": [1, 100]}],
                       "checks": [{"type": "player_in_world", "value": True}]})


class FakePeer:
    name = "Flobot"

    def __init__(self, results=None):
        self.sent, self.results = [], results or {}

    def send(self, action, **args):
        self.sent.append(action)
        return len(self.sent)

    def wait(self, number, timeout):
        return self.results.get(self.sent[number - 1], "ok")

    def wait_armed(self, number, timeout):
        self.sent.append("armed?")
        return "ok"

    def roll(self, low, high):
        self.sent.append(f"roll {low}-{high}")
        return "ok"

    def say(self, text, item=None):
        self.sent.append(f"say {text} {item}")
        return self.results.get("say", "ok")


def lua_client(answers):
    codes = []
    def rpc(method, params=None, *, expected_pid):
        codes.append(params["code"])
        for needle, answer in answers:
            if needle in params["code"]:
                return {"ok": True, "result": answer}
        return {"ok": True, "result": "ok"}
    return rpc, codes


def test_peer_trade_runs_the_trade_handshake_in_order():
    from addon_forge.plan_steps import run_steps
    peer = FakePeer()
    rpc, codes = lua_client([("GetContainerNumSlots", "0:3")])
    log = run_steps([{"type": "peer_roll", "value": [1, 100]}, {"type": "peer_trade", "value": 20513}],
                    9, rpc=rpc, sleep=lambda s: None, peer=peer)
    assert [e["result"] for e in log] == ["ok", "ok"]
    assert peer.sent == ["roll 1-100", "open_trade", "armed?", "accept_trade"]
    assert "== '20513'" in codes[0]
    assert 'UnitName(u) == "Flobot"' in codes[1]
    assert "PickupContainerItem(0, 3) ClickTradeButton(1)" in codes[3]
    assert codes[4] == "AcceptTrade() return 'ok'"


def test_peer_trade_reports_where_it_stopped():
    from addon_forge.plan_steps import StepFailed, run_steps
    step = [{"type": "peer_trade", "value": 20513}]
    rpc, _ = lua_client([("GetContainerNumSlots", "missing")])
    with pytest.raises(StepFailed, match="item_not_in_bags:missing"):
        run_steps(step, 9, rpc=rpc, sleep=lambda s: None, peer=FakePeer())
    rpc, _ = lua_client([("GetContainerNumSlots", "1:12")])
    with pytest.raises(StepFailed, match="bot_accept:trade_not_completed") as failure:
        run_steps(step, 9, rpc=rpc, sleep=lambda s: None,
                  peer=FakePeer({"accept_trade": "trade_not_completed:TRADE_CANCELED"}))
    assert failure.value.log[0]["result"].startswith("bot_accept:")
    with pytest.raises(StepFailed, match="no_fixture_peer"):
        run_steps(step, 9, rpc=rpc, sleep=lambda s: None)


def test_peer_trade_accept_steps_are_validated():
    ok = validate_plan({**BASE, "fixtures": ["master_loot"], "steps": [
        {"type": "peer_trade_accept", "value": ["click", "RaidLedgerAwardTrade"]},
        {"type": "peer_trade_accept", "value": ["bot"]}],
        "checks": [{"type": "player_in_world", "value": True}]})
    assert [s["value"] for s in ok["steps"]] == [["click", "RaidLedgerAwardTrade"], ["bot"]]
    for bad in (["click"], ["click", "../x"], ["click", "A", "B"], ["bot", "Flobot"], ["npc"], "bot", 20513):
        with pytest.raises(ValueError, match="peer_trade_accept"):
            validate_plan({**BASE, "fixtures": ["master_loot"], "steps": [{"type": "peer_trade_accept", "value": bad}],
                           "checks": [{"type": "player_in_world", "value": True}]})
    with pytest.raises(ValueError, match="master_loot"):
        validate_plan({**BASE, "steps": [{"type": "peer_trade_accept", "value": ["bot"]}],
                       "checks": [{"type": "player_in_world", "value": True}]})


def test_peer_trade_accept_clicks_then_both_sides_accept_what_the_addon_put_in():
    # FR-10.4 (2026-12-07): the addon fills the window (RaidLedger's HANDELN); the
    # step only opens it by the addon's own button and accepts on both sides.
    from addon_forge.plan_steps import run_steps
    peer = FakePeer()
    rpc, codes = lua_client([("GetTradePlayerItemLink", "20513,20513,40000")])
    log = run_steps([{"type": "peer_trade_accept", "value": ["click", "RaidLedgerAwardTrade"]}],
                    9, rpc=rpc, sleep=lambda s: None, peer=peer)
    assert log[0]["result"] == "ok" and log[0]["traded"] == [20513, 20513, 40000]
    assert peer.sent == ["open_trade", "armed?", "accept_trade"]
    click = next(c for c in codes if "RaidLedgerAwardTrade" in c)
    assert click.index("CloseLoot()") < click.index("f:Click()")
    assert not any("PickupContainerItem" in c or "ClickTradeButton" in c for c in codes)
    assert codes[-1] == "AcceptTrade() return 'ok'"


def test_peer_trade_accept_lets_the_bot_open_the_trade():
    from addon_forge.plan_steps import StepFailed, run_steps
    peer = FakePeer()
    rpc, codes = lua_client([("GetTradePlayerItemLink", "20513")])
    log = run_steps([{"type": "peer_trade_accept", "value": ["bot"]}], 9, rpc=rpc, sleep=lambda s: None, peer=peer)
    assert log[0]["traded"] == [20513]
    assert peer.sent == ["start_trade", "accept_trade"]
    assert not any("InitiateTrade" in c or "Click()" in c for c in codes)
    with pytest.raises(StepFailed, match="bot_open:no_open_window"):
        run_steps([{"type": "peer_trade_accept", "value": ["bot"]}], 9, rpc=rpc, sleep=lambda s: None,
                  peer=FakePeer({"start_trade": "no_open_window"}))


def test_peer_trade_accept_cancels_an_empty_window():
    from addon_forge.plan_steps import StepFailed, run_steps
    peer = FakePeer()
    rpc, codes = lua_client([("GetTradePlayerItemLink", "")])
    with pytest.raises(StepFailed, match="empty_window") as failure:
        run_steps([{"type": "peer_trade_accept", "value": ["bot"]}], 9, rpc=rpc, sleep=lambda s: None, peer=peer)
    assert failure.value.log[0]["traded"] == []
    assert "accept_trade" not in peer.sent
    assert codes[-1] == "CancelTrade() return 'ok'"
    rpc, _ = lua_client([("f:Click()", "hidden")])
    with pytest.raises(StepFailed, match="click:hidden"):
        run_steps([{"type": "peer_trade_accept", "value": ["click", "RaidLedgerAwardTrade"]}], 9, rpc=rpc,
                  sleep=lambda s: None, peer=FakePeer())


def test_screenshot_step_saves_under_its_name():
    from addon_forge.plan_steps import StepFailed, run_steps
    shots = []
    log = run_steps([{"type": "screenshot", "value": "roll_log"}], 9, rpc=None,
                    screenshot=lambda name: shots.append(name) or Path(f"step-{name}.png"))
    assert shots == ["roll_log"] and log[0]["path"] == "step-roll_log.png"
    with pytest.raises(StepFailed, match="no_screenshot_support"):
        run_steps([{"type": "screenshot", "value": "x"}], 9, rpc=None)


def test_raid_lead_fixture_extends_master_loot():
    ok = validate_plan({**BASE, "fixtures": ["master_loot", "raid_lead"],
                        "checks": [{"type": "player_in_world", "value": True}]})
    assert ok["fixtures"] == ["master_loot", "raid_lead"]
    with pytest.raises(ValueError, match="raid_lead"):
        validate_plan({**BASE, "fixtures": ["raid_lead"], "checks": [{"type": "player_in_world", "value": True}]})


def test_peer_trade_checks_distance_and_closes_the_loot_window_first():
    # Session dcd15b9bda26: the bot never saw BEGIN_TRADE while the client's
    # loot window was still open. The client closes it and checks the trade
    # distance before InitiateTrade, and says so when it cannot trade.
    from addon_forge.plan_steps import StepFailed, run_steps
    step = [{"type": "peer_trade", "value": 20513}]
    rpc, codes = lua_client([("GetContainerNumSlots", "0:3")])
    run_steps(step, 9, rpc=rpc, sleep=lambda s: None, peer=FakePeer())
    initiate = next(c for c in codes if "InitiateTrade" in c)
    assert "CheckInteractDistance(u, 2)" in initiate
    # The client's own error text is captured before the request (session f1527376db53).
    assert initiate.index("UI_ERROR_MESSAGE") < initiate.index("InitiateTrade(u)")
    assert initiate.index("CloseLoot()") < initiate.index("InitiateTrade(u)")
    rpc, _ = lua_client([("GetContainerNumSlots", "0:3"), ("InitiateTrade", "too_far")])
    with pytest.raises(StepFailed, match="initiate:too_far"):
        run_steps(step, 9, rpc=rpc, sleep=lambda s: None, peer=FakePeer())


def test_peer_trade_reports_the_client_side_when_the_bot_sees_no_trade():
    from addon_forge.plan_steps import StepFailed, run_steps
    rpc, codes = lua_client([("GetContainerNumSlots", "0:3"), ("no_trade", "no_trade,loot,far,Zu weit entfernt")])
    with pytest.raises(StepFailed, match="bot_open:no_begin_trade:no_trade,loot,far,Zu weit entfernt"):
        run_steps([{"type": "peer_trade", "value": 20513}], 9, rpc=rpc, sleep=lambda s: None,
                  peer=FakePeer({"open_trade": "no_begin_trade"}))
    assert "ForgeStepTradeErrors.last" in next(c for c in codes if "no_trade" in c)


def test_boe_loot_fixture_extends_master_loot():
    ok = validate_plan({**BASE, "fixtures": ["master_loot", "boe_loot"],
                        "checks": [{"type": "player_in_world", "value": True}]})
    assert ok["fixtures"] == ["master_loot", "boe_loot"]
    with pytest.raises(ValueError, match="boe_loot"):
        validate_plan({**BASE, "fixtures": ["boe_loot"], "checks": [{"type": "player_in_world", "value": True}]})


def test_companions_and_paste_steps_are_validated():
    ok = validate_plan({**BASE, "companions": ["X2"], "steps": [
        {"type": "paste", "value": ["XImport", "WL1;Test;1\n20513;ms;20;1;Crest"]}],
        "checks": [{"type": "player_in_world", "value": True}]})
    assert ok["companions"] == ["X2"] and ok["steps"][0]["type"] == "paste"
    for bad in ({"companions": ["X1"]}, {"companions": ["../X2"]}, {"companions": ["A", "B", "C", "D"]},
                {"companions": ["X2", "X2"]},
                {"steps": [{"type": "paste", "value": ["XImport", "a|Hitem"]}]},
                {"steps": [{"type": "paste", "value": ["XImport", ""]}]},
                {"steps": [{"type": "paste", "value": ["x'] os.exit()", "text"]}]},
                {"steps": [{"type": "paste", "value": ["XImport", "caf\u00e9"]}]}):
        with pytest.raises(ValueError):
            validate_plan({**BASE, **bad, "checks": [{"type": "player_in_world", "value": True}]})


def test_paste_step_sets_text_only_in_a_registered_edit_box():
    from addon_forge.plan_steps import run_steps
    codes = []
    def rpc(method, params=None, *, expected_pid):
        codes.append(params["code"])
        return {"ok": True, "result": "ok"}
    run_steps([{"type": "paste", "value": ["XImport", "WL1;Test;1\n20513;ms;20;1;\"Crest\""]}], 9, rpc=rpc)
    assert 'local b = ForgeTestBridge local f = b and b.frames and b.frames["XImport"]' in codes[0]
    assert "IsObjectType('EditBox')" in codes[0]
    assert 'f:SetText("WL1;Test;1\\n20513;ms;20;1;\\"Crest\\"")' in codes[0]


def test_paste_step_ends_after_the_client_ran_the_boxs_text_change():
    """The client runs OnTextChanged in the box's next frame (Wow.exe 0x966580, 0x965460). A click
    sent in the same frame as the paste saw a button the box had not enabled yet, and did nothing
    (RaidLedger-park-self, runs af8a30acabea and 0ba1966e4667, 2026-12-01)."""
    from addon_forge.plan_steps import StepFailed, run_steps
    codes, counts = [], iter([3, 3, 4])
    def rpc(method, params=None, *, expected_pid):
        codes.append(params["code"])
        if len(codes) == 1:
            return {"ok": True, "result": "pending:3"}
        return {"ok": True, "result": next(counts)}
    log = run_steps([{"type": "paste", "value": ["XRecipient", "Test"]}], 9, rpc=rpc, sleep=lambda s: None)
    assert log[0]["result"] == "ok"
    assert "HookScript('OnTextChanged'" in codes[0]
    assert len(codes) == 4 and all('textChanges["XRecipient"]' in code for code in codes[1:])

    def silent(method, params=None, *, expected_pid):
        return {"ok": True, "result": "pending:0" if "SetText" in params["code"] else 0}
    with pytest.raises(StepFailed, match="no_text_changed"):
        run_steps([{"type": "paste", "value": ["XRecipient", "Test"]}], 9, rpc=silent, sleep=lambda s: None)


def test_companion_errors_count_for_the_plan():
    from addon_forge.scenario_plan import split_errors
    errors = ["Interface\\AddOns\\X2\\X2.lua:3: boom", "Interface\\AddOns\\Other\\o.lua:1: x"]
    owned, foreign = split_errors(errors, ("X1", "X2"))
    assert owned == [errors[0]] and foreign == [errors[1]]
    assert split_errors(errors, "X1") == ([], errors)


def test_companion_slash_commands_may_be_used_in_steps(tmp_path):
    cfg, plan = setup_plan(tmp_path, steps=[{"type": "slash", "value": "/xtwo start"}])
    data = json.loads(plan.read_text())
    data["companions"] = ["X2"]
    plan.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="not found alongside"):
        run_plan(cfg, plan)
    (tmp_path / "X2").mkdir()
    (tmp_path / "X2" / "X2.lua").write_text('SLASH_XTWO1 = "/xtwo"\nSlashCmdList.XTWO = function() end\n')
    result = run_plan(cfg, plan)
    assert result["status"] == "plan_only"


def test_two_player_plans_are_validated():
    ok = validate_plan({**BASE, "member": "Raidmember", "steps": [
        {"type": "slash", "value": "/x1 start"}, {"type": "click", "value": "XRoll", "client": "member"}],
        "checks": [{"type": "player_in_world", "value": True},
                   {"type": "global_equals", "path": "XDB.a", "value": 1, "client": "member"}]})
    assert ok["member"] == "Raidmember"
    assert ok["steps"][1] == {"type": "click", "value": "XRoll", "client": "member"}
    assert ok["checks"][1]["client"] == "member"
    assert watch_paths(ok) == () and watch_paths(ok, "member") == ("XDB.a",)
    for bad in ({"member": "Test"}, {"member": "bad name"},
                {"steps": [{"type": "click", "value": "XRoll", "client": "member"}]},
                {"member": "Raidmember", "steps": [{"type": "click", "value": "XRoll", "client": "boss"}]},
                {"member": "Raidmember", "fixtures": ["master_loot"],
                 "steps": [{"type": "peer_roll", "value": [1, 100], "client": "member"}]}):
        with pytest.raises(ValueError):
            validate_plan({**BASE, **bad, "checks": [{"type": "player_in_world", "value": True}]})


def test_checks_are_judged_against_their_own_client_report():
    plan = validate_plan({**BASE, "member": "Raidmember", "checks": [
        {"type": "chat_contains", "value": "lead"},
        {"type": "chat_contains", "value": "member", "client": "member"}]})
    main = {"completed": True, "snapshot": {"chat": ["the lead said"]}}
    member = {"completed": True, "snapshot": {"chat": ["the member said"]}}
    assert [c["passed"] for c in evaluate(plan, main)["checks"]] == [True]
    judged = evaluate(plan, member, "member")["checks"]
    assert judged == [{"type": "chat_contains", "expected": "member", "actual": "the member said",
                       "passed": True, "client": "member"}]
    assert evaluate(plan, main, "member")["status"] == "failed"


def test_member_steps_run_on_the_member_client():
    from addon_forge.plan_steps import StepFailed, run_steps
    seen = []
    def rpc(method, params=None, *, expected_pid):
        seen.append(expected_pid)
        return {"ok": True, "result": "ok"}
    steps = [{"type": "slash", "value": "/wish"}, {"type": "slash", "value": "/wish", "client": "member"}]
    shots = []
    run_steps(steps + [{"type": "screenshot", "value": "s", "client": "member"}], 9, rpc=rpc,
              pids={"member": 12}, screenshot=lambda name, client="main": shots.append((name, client)) or name)
    assert seen == [9, 12] and shots == [("s", "member")]
    with pytest.raises(StepFailed, match="member client, which is not running"):
        run_steps(steps, 9, rpc=rpc)


def test_member_addons_are_validated():
    plan = {**BASE, "member": "Raidmember", "companions": ["X2"],
            "checks": [{"type": "player_in_world", "value": True}]}
    assert validate_plan({**plan, "member_addons": ["X1"]})["member_addons"] == ["X1"]
    for bad in (["Elsewhere"], [], ["X1", "X1"], "X1"):
        with pytest.raises(ValueError):
            validate_plan({**plan, "member_addons": bad})
    with pytest.raises(ValueError):
        validate_plan({**BASE, "member_addons": ["X1"], "checks": [{"type": "player_in_world", "value": True}]})


def test_hardware_click_steps_are_validated():
    ok = validate_plan({**BASE, "steps": [{"type": "hardware_click", "value": "XCreate"}],
                        "checks": [{"type": "player_in_world", "value": True}]})
    assert ok["steps"] == [{"type": "hardware_click", "value": "XCreate"}]
    for bad in ("x'] os.exit()", "X Create", "", 7, ["XCreate"]):
        with pytest.raises(ValueError, match="hardware_click"):
            validate_plan({**BASE, "steps": [{"type": "hardware_click", "value": bad}],
                           "checks": [{"type": "player_in_world", "value": True}]})


def test_peer_say_steps_are_validated():
    # FR-5.3, SC-014, T-026: the GM bot's text can never be a command or escape.
    checks = [{"type": "player_in_world", "value": True}]
    ok = validate_plan({**BASE, "fixtures": ["master_loot"], "steps": [
        {"type": "peer_say", "value": ["roll", 20513]},
        {"type": "peer_say", "value": ["Roll now: MS 100, OS 99. Don't wait!"]}], "checks": checks})
    assert [s["value"] for s in ok["steps"]] == [["roll", 20513], ["Roll now: MS 100, OS 99. Don't wait!"]]
    for bad in (".additem 20513", "!kick Test", "/rw hi", "roll |cffff0000x", "", "a" * 61, " roll",
                "würfel", "roll\nnow", "roll;now", "-roll", "7 roll"):
        with pytest.raises(ValueError, match="peer_say"):
            validate_plan({**BASE, "fixtures": ["master_loot"],
                           "steps": [{"type": "peer_say", "value": [bad]}], "checks": checks})
    for bad in ("roll", ["roll", 0], ["roll", "20513"], ["roll", True], ["roll", 20513, 1], [], [1]):
        with pytest.raises(ValueError, match="peer_say"):
            validate_plan({**BASE, "fixtures": ["master_loot"],
                           "steps": [{"type": "peer_say", "value": bad}], "checks": checks})
    with pytest.raises(ValueError, match="master_loot"):
        validate_plan({**BASE, "steps": [{"type": "peer_say", "value": ["roll"]}], "checks": checks})


def test_peer_say_makes_the_fixture_bot_speak():
    from addon_forge.plan_steps import StepFailed, run_steps
    peer = FakePeer()
    log = run_steps([{"type": "peer_say", "value": ["roll", 20513]}, {"type": "peer_say", "value": ["hello"]}],
                    9, rpc=None, sleep=lambda s: None, peer=peer)
    assert [e["result"] for e in log] == ["ok", "ok"]
    assert peer.sent == ["say roll 20513", "say hello None"]
    with pytest.raises(StepFailed, match="unknown_item"):
        run_steps([{"type": "peer_say", "value": ["roll", 999999]}], 9, rpc=None,
                  peer=FakePeer({"say": "unknown_item"}))
    with pytest.raises(StepFailed, match="no_fixture_peer"):
        run_steps([{"type": "peer_say", "value": ["roll"]}], 9, rpc=None)


def test_forge_boss_steps_drive_the_fixture_bot():
    """FR-10.8: each forge_boss step goes to the fixture's bot; its reason fails the step."""
    from addon_forge.plan_steps import StepFailed, run_steps

    class FightPeer:
        def __init__(self, answer="ok"):
            self.sent, self.answer = [], answer

        def forge_boss(self, value):
            self.sent.append(value)
            return self.answer
    peer = FightPeer()
    log = run_steps([{"type": "forge_boss", "value": "phase_2"}, {"type": "forge_boss", "value": "kill"}],
                    9, rpc=None, sleep=lambda s: None, peer=peer)
    assert [e["result"] for e in log] == ["ok", "ok"] and peer.sent == ["phase_2", "kill"]
    with pytest.raises(StepFailed, match="no_script_answer"):
        run_steps([{"type": "forge_boss", "value": "phase_3"}], 9, rpc=None, peer=FightPeer("no_script_answer"))
    with pytest.raises(StepFailed, match="no_fixture_peer"):
        run_steps([{"type": "forge_boss", "value": "kill"}], 9, rpc=None)


def test_hardware_click_is_the_backends_own_click():
    from addon_forge.plan_steps import StepFailed, run_steps
    seen = []
    def click(name, lua, client):
        seen.append((name, client))
        return "ok"
    log = run_steps([{"type": "hardware_click", "value": "XCreate"},
                     {"type": "hardware_click", "value": "XCreate", "client": "member"}], 9, rpc=None,
                    pids={"member": 12}, hardware_click=click)
    assert [e["result"] for e in log] == ["ok", "ok"] and seen == [("XCreate", "main"), ("XCreate", "member")]
    with pytest.raises(StepFailed, match="no_hardware_input"):
        run_steps([{"type": "hardware_click", "value": "XCreate"}], 9, rpc=None)


def test_errors_are_attributed_by_where_they_were_raised():
    """FR-6.13, SECURITY.md SC-026, THREAT_MODEL.md T-013: a fake file name in the message changes nothing."""
    from addon_forge.bridge import judge
    from addon_forge.scenario_plan import split_errors
    disguised = "Interface\\AddOns\\RaidLedger\\RaidLedger.lua:1: raised by ForgeExample"
    honest_foreign = "Interface\\AddOns\\ForgeExample\\ForgeExample.lua:3: says ForgeExample, raised elsewhere"
    blizzard = "Interface\\AddOns\\Blizzard_Calendar\\Blizzard_Calendar.lua:9: calendar bug"
    bare = "[string \"x\"]:1: no addon behind it"
    sources = {disguised: "ForgeExample", honest_foreign: "RaidLedger", blizzard: "Blizzard_Calendar"}
    errors = [disguised, honest_foreign, blizzard, bare]
    assert split_errors(errors, "ForgeExample", sources) == ([disguised, bare], [honest_foreign, blizzard])
    # A v4 report without sources keeps everything owned (fail closed).
    assert split_errors(errors, "ForgeExample", {}) == (errors, [])
    # A v3 report (no sources at all) still reads the message.
    assert split_errors([disguised, bare], "ForgeExample") == ([bare], [disguised])
    base = {"completed": True, "runId": "r1", "tests": [{"name": "bridge_loaded", "status": "passed"}]}
    assert judge({**base, "errors": [disguised], "errorSources": sources}, "r1", owner="ForgeExample").status == "failed"
    plan = validate_plan({**BASE, "addon": "ForgeExample", "checks": [{"type": "no_lua_errors", "value": True}]})
    assert evaluate(plan, {"completed": True, "errors": [disguised], "errorSources": sources,
                           "snapshot": {}})["status"] == "failed"


def test_forge_boss_steps_are_validated():
    # FR-5.3, FR-5.4, FR-10.8: phase_2, phase_3, kill, forward only, only with the boss_fight fixture.
    checks = [{"type": "player_in_world", "value": True}]
    fixtures = ["master_loot", "boss_fight"]
    steps = [{"type": "forge_boss", "value": v} for v in ("phase_2", "phase_3", "kill")]
    ok = validate_plan({**BASE, "fixtures": fixtures, "steps": steps, "checks": checks})
    assert [s["value"] for s in ok["steps"]] == ["phase_2", "phase_3", "kill"]
    assert validate_plan({**BASE, "fixtures": fixtures, "checks": checks})["fixtures"] == fixtures
    from pathlib import Path
    from addon_forge.scenario_plan import load_plan
    example = load_plan(Path(__file__).resolve().parents[1] / "examples" / "forge-boss-fight-scenario.json")
    assert [s["value"] for s in example["steps"] if s["type"] == "forge_boss"] == ["phase_2", "phase_3", "kill"]
    for bad in ("phase_1", "phase_4", 2, ".forgeboss phase2 Testchar"):
        with pytest.raises(ValueError, match="forge_boss"):
            validate_plan({**BASE, "fixtures": fixtures, "steps": [{"type": "forge_boss", "value": bad}],
                           "checks": checks})
    for order in (("phase_3", "phase_2"), ("kill", "phase_2"), ("phase_2", "phase_2")):
        with pytest.raises(ValueError, match="forward only"):
            validate_plan({**BASE, "fixtures": fixtures, "checks": checks,
                           "steps": [{"type": "forge_boss", "value": v} for v in order]})
    with pytest.raises(ValueError, match="boss_fight fixture"):
        validate_plan({**BASE, "fixtures": ["master_loot"], "steps": steps[:1], "checks": checks})
    with pytest.raises(ValueError, match="master_loot"):
        validate_plan({**BASE, "fixtures": ["boss_fight"], "checks": checks})
    for other in ("boss_loot", "boe_loot"):
        with pytest.raises(ValueError, match="own boss"):
            validate_plan({**BASE, "fixtures": [*fixtures, other], "checks": checks})
    with pytest.raises(ValueError, match="peers=0"):
        validate_plan({**BASE, "peers": 1, "fixtures": fixtures, "checks": checks})
    with pytest.raises(ValueError, match="main client"):
        validate_plan({**BASE, "member": "Raidmember", "fixtures": fixtures, "checks": checks,
                       "steps": [{"type": "forge_boss", "value": "kill", "client": "member"}]})


def test_boss_loot_steps_are_validated():
    # FR-5.3, FR-5.4, FR-10.19: fixed boss and chest names, only with the boss_loot fixture.
    checks = [{"type": "player_in_world", "value": True}]
    fixtures = ["master_loot", "boss_loot"]
    ok = validate_plan({**BASE, "fixtures": fixtures, "steps": [
        {"type": "boss_kill", "value": "blood_prince_council"},
        {"type": "boss_target", "value": "gunship_battle"},
        {"type": "chest_open", "value": "gunship_armory"}], "checks": checks})
    assert [s["type"] for s in ok["steps"]] == ["boss_kill", "boss_target", "chest_open"]
    for kind, bad in (("boss_kill", "36612"), ("boss_kill", "the_lich_king"), ("boss_target", "lord_marrowgar"),
                      ("chest_open", 201959), ("chest_open", "gunship_armory; .gm on")):
        with pytest.raises(ValueError, match=kind):
            validate_plan({**BASE, "fixtures": fixtures, "steps": [{"type": kind, "value": bad}], "checks": checks})
    with pytest.raises(ValueError, match="boss_loot"):
        validate_plan({**BASE, "fixtures": ["master_loot"], "steps": [{"type": "boss_kill", "value": "rotface"}],
                       "checks": checks})
    with pytest.raises(ValueError, match="master_loot"):
        validate_plan({**BASE, "fixtures": ["boss_loot"], "checks": checks})
    with pytest.raises(ValueError, match="boe_loot"):
        validate_plan({**BASE, "fixtures": ["master_loot", "boss_loot", "boe_loot"], "checks": checks})
    with pytest.raises(ValueError, match="main client"):
        validate_plan({**BASE, "member": "Raidmember", "fixtures": fixtures, "checks": checks,
                       "steps": [{"type": "chest_open", "value": "dreamwalker_cache", "client": "member"}]})


def test_shadowmourne_steps_are_validated():
    # FR-10.19 (2026-12-07): the 25-player heroic bosses, the two fixed quests and shard_kill, only with boss_loot.
    checks = [{"type": "player_in_world", "value": True}]
    fixtures = ["master_loot", "boss_loot"]
    ok = validate_plan({**BASE, "fixtures": fixtures, "steps": [
        {"type": "quest_add", "value": "shadowmourne_shards"},
        {"type": "quest_add", "value": "shadowmourne_blood"},
        {"type": "boss_kill", "value": "festergut_25h"},
        {"type": "shard_kill", "value": "rotface_25h"}], "checks": checks})
    assert [s["type"] for s in ok["steps"]] == ["quest_add", "quest_add", "boss_kill", "shard_kill"]
    for kind, bad in (("quest_add", "24548"), ("quest_add", "shadowmourne_shards 24545"),
                      ("shard_kill", "festergut"), ("shard_kill", "37506")):
        with pytest.raises(ValueError, match=kind):
            validate_plan({**BASE, "fixtures": fixtures, "steps": [{"type": kind, "value": bad}], "checks": checks})
    for kind, value in (("quest_add", "shadowmourne_blood"), ("shard_kill", "festergut_25h")):
        with pytest.raises(ValueError, match="boss_loot"):
            validate_plan({**BASE, "fixtures": ["master_loot"], "steps": [{"type": kind, "value": value}],
                           "checks": checks})
