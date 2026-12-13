import json
"""Loot fixture handshakes fail closed and never claim an unverified capture."""
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from addon_forge import loot_scenario


class Proc:
    def __init__(self, exited=None, hang=False):
        self.exited, self.hang, self.killed = exited, hang, False

    def poll(self):
        return self.exited

    def wait(self, timeout=None):
        if self.hang and not self.killed:
            raise subprocess.TimeoutExpired("go", timeout)
        return 0

    def kill(self):
        self.killed = True


def fake_clock():
    now = [0.0]
    return (lambda: now[0]), (lambda s: now.__setitem__(0, now[0] + s))


def test_invalid_character_is_rejected_before_any_client_access(tmp_path):
    with pytest.raises(ValueError):
        with loot_scenario.master_loot_fixture(SimpleNamespace(), character="Bad Name", output=tmp_path,
                                               client=None):
            pytest.fail("fixture must not start")
    assert not any(tmp_path.iterdir())


def test_missing_realm_fails_before_client_access(tmp_path):
    with pytest.raises(RuntimeError, match="realm"):
        with loot_scenario.master_loot_fixture(SimpleNamespace(realm_dir=None), character="Test", output=tmp_path,
                                               client=None):
            pytest.fail("fixture must not start")


def test_partial_or_missing_state_reads_as_not_ready(tmp_path):
    path = tmp_path / "ready.json"
    assert loot_scenario._read_state(path) is None
    path.write_text('{"status": "inv', encoding="utf-8")
    assert loot_scenario._read_state(path) is None
    path.write_text('{"status": "invite_sent"}', encoding="utf-8")
    assert loot_scenario._read_state(path) == {"status": "invite_sent"}


def test_wait_reports_timeout_with_last_status(tmp_path):
    path = tmp_path / "ready.json"
    path.write_text('{"status": "invite_sent"}', encoding="utf-8")
    clock, sleep = fake_clock()
    with pytest.raises(RuntimeError, match="master_loot_ready.*last status='invite_sent'"):
        loot_scenario._wait_for_status(path, "master_loot_ready", Proc(), timeout=1,
                                       clock=clock, sleep=sleep)


def test_wait_fails_fast_when_fixture_exits(tmp_path):
    clock, sleep = fake_clock()
    with pytest.raises(RuntimeError, match="exited"):
        loot_scenario._wait_for_status(tmp_path / "ready.json", "invite_sent", Proc(exited=1),
                                       timeout=60, clock=clock, sleep=sleep)


def test_stop_kills_a_hung_fixture(tmp_path):
    proc = Proc(hang=True)
    loot_scenario._stop(proc, tmp_path / "release")
    assert proc.killed
    assert (tmp_path / "release").exists()


def test_corpse_names_are_validated_and_localized_first():
    assert loot_scenario._corpse_names({"names": ["Purpurroter Templer", "Crimson Templar"]}) == \
        ["Purpurroter Templer", "Crimson Templar"]
    assert loot_scenario._corpse_names({"names": ['x") os.exit() --', "a\\b", 3]}) == ["Forge Loot Boss"]
    assert loot_scenario._corpse_names({}) == ["Forge Loot Boss"]
    assert 'TargetUnit("Purpurroter Templer")' in loot_scenario._target_code("Purpurroter Templer")
    code = loot_scenario._target_code("Kriegshymnenschläger")
    assert 'TargetUnit("Kriegshymnenschläger")' in code  # raw UTF-8: Lua 5.1 has no escapes for it


def fake_rpc(target_ok_for=None, loot_items=0):
    calls = []
    def rpc(method, params=None, *, expected_pid):
        code = params["code"]
        calls.append(code)
        if code.startswith("TargetUnit("):
            return {"ok": True, "result": 1 if target_ok_for and target_ok_for in code else 0}
        if code.startswith("InteractUnit"):
            return {"ok": True, "result": True}
        return {"ok": True, "result": loot_items}
    return rpc, calls


def test_open_corpse_reports_which_step_failed(monkeypatch):
    monkeypatch.setattr(loot_scenario.time, "sleep", lambda s: None)
    rpc, calls = fake_rpc()
    with pytest.raises(RuntimeError, match="Could not target"):
        loot_scenario._open_corpse(["Purpurroter Templer", "Crimson Templar"], 7, rpc=rpc, loot_timeout=0,
                                   target_timeout=0)
    assert not any(c.startswith("InteractUnit") for c in calls)
    rpc, _ = fake_rpc(target_ok_for="Crimson Templar", loot_items=0)
    with pytest.raises(RuntimeError, match="Targeted corpse 'Crimson Templar', but InteractUnit"):
        loot_scenario._open_corpse(["Purpurroter Templer", "Crimson Templar"], 7, rpc=rpc, loot_timeout=0)
    rpc, _ = fake_rpc(target_ok_for="Purpurroter", loot_items=2)
    assert loot_scenario._open_corpse(["Purpurroter Templer"], 7, rpc=rpc) == ("Purpurroter Templer", 2)


def test_a_slow_client_gets_time_to_see_the_corpse(monkeypatch):
    """Found 2026-12-02 (runs 689e079a4f93, 67aa4cf2dbf2): one try failed on a slow client."""
    monkeypatch.setattr(loot_scenario.time, "sleep", lambda s: None)
    tries = []

    def rpc(method, params=None, *, expected_pid):
        code = params["code"]
        if code.startswith("TargetUnit("):
            tries.append(code)
            return {"ok": True, "result": 1 if len(tries) >= 5 and "Crimson" in code else 0}
        return {"ok": True, "result": True if code.startswith("InteractUnit") else 1}
    assert loot_scenario._open_corpse(["Purpurroter Templer", "Crimson Templar"], 7, rpc=rpc) == ("Crimson Templar", 1)
    assert len(tries) == 6, "both names, three rounds"


def test_leave_party_is_best_effort():
    def broken(*a, **k):
        raise RuntimeError("pipe closed")
    loot_scenario._leave_party(7, rpc=broken)


def test_sdk_float_numbers_count_as_open_loot(monkeypatch):
    monkeypatch.setattr(loot_scenario.time, "sleep", lambda s: None)
    def rpc(method, params=None, *, expected_pid):
        code = params["code"]
        if code.startswith("TargetUnit("):
            return {"ok": True, "result": 1.0}
        if code.startswith("InteractUnit"):
            return {"ok": True, "result": True}
        return {"ok": True, "result": 1.0}
    assert loot_scenario._open_corpse(["Purpurroter Templer"], 7, rpc=rpc, loot_timeout=0) == ("Purpurroter Templer", 1)


def test_invite_is_found_in_any_popup_slot(monkeypatch):
    monkeypatch.setattr(loot_scenario.time, "sleep", lambda s: None)
    codes = []
    def rpc(method, params=None, *, expected_pid):
        codes.append(params["code"])
        if params["code"] == loot_scenario.FIND_INVITE_CODE:
            return {"ok": True, "result": "StaticPopup2"}
        return {"ok": True, "result": True}
    loot_scenario._accept_invite(7, rpc=rpc, timeout=0)
    assert "_G['StaticPopup2Button1']" in codes[-1]


def test_missing_invite_reports_visible_popups(monkeypatch):
    monkeypatch.setattr(loot_scenario.time, "sleep", lambda s: None)
    def rpc(method, params=None, *, expected_pid):
        if params["code"] == loot_scenario.FIND_INVITE_CODE:
            return {"ok": True, "result": ""}
        return {"ok": True, "result": "CAMP"}
    with pytest.raises(RuntimeError, match="visible popups: CAMP"):
        loot_scenario._accept_invite(7, rpc=rpc, timeout=0)


def test_unexpected_popup_name_is_never_used_in_lua(monkeypatch):
    monkeypatch.setattr(loot_scenario.time, "sleep", lambda s: None)
    codes = []
    def rpc(method, params=None, *, expected_pid):
        codes.append(params["code"])
        if params["code"] == loot_scenario.FIND_INVITE_CODE:
            return {"ok": True, "result": "x'] os.exit() --"}
        return {"ok": True, "result": ""}
    with pytest.raises(RuntimeError):
        loot_scenario._accept_invite(7, rpc=rpc, timeout=0)
    assert not any("os.exit" in c for c in codes)


def test_fixture_peer_numbers_commands_and_reads_results(tmp_path):
    clock, sleep = fake_clock()
    peer = loot_scenario.FixturePeer(tmp_path, Proc(), "Flobot", clock=clock, sleep=sleep)
    first = peer.send("roll", min=1, max=100)
    assert json.loads((tmp_path / "cmd-001.json").read_text()) == {"action": "roll", "min": 1, "max": 100}
    assert peer.wait(first, timeout=1) == "timeout"
    (tmp_path / "cmd-001.done.json").write_text('{"result": "ok"}')
    assert peer.wait(first, timeout=1) == "ok"
    assert peer.send("open_trade") == 2
    with pytest.raises(ValueError):
        peer.send("run_sql")


def test_fixture_peer_reports_an_exited_fixture_and_rejects_bad_names(tmp_path):
    clock, sleep = fake_clock()
    peer = loot_scenario.FixturePeer(tmp_path, Proc(exited=1), "Flobot", clock=clock, sleep=sleep)
    assert peer.roll(1, 100) == "fixture_exited"
    with pytest.raises(RuntimeError, match="bot name"):
        loot_scenario.FixturePeer(tmp_path, Proc(), "Bad'); x", clock=clock, sleep=sleep)


def test_fixture_peer_waits_until_the_bot_listens(tmp_path):
    clock, sleep = fake_clock()
    peer = loot_scenario.FixturePeer(tmp_path, Proc(), "Flobot", clock=clock, sleep=sleep)
    opening = peer.send("open_trade")
    assert peer.wait_armed(opening, timeout=1) == "timeout"
    (tmp_path / "cmd-001.armed").write_text("{}")
    assert peer.wait_armed(opening, timeout=1) == "ok"


def test_boe_variant_describes_its_own_corpse_and_item():
    plan = loot_scenario.fixture_plan(boe=True)
    text = " ".join(plan["changes"])
    # FR-10.22: Forge's BoE boss drops only Lionfur Armor, so there is no extra-drop limitation.
    assert "Lionfur Armor (item 17922" in text and "Forge BoE Boss (creature 9500003)" in text
    assert "Abyssal Crest" not in text and "Forge Loot Boss (creature 9500002)" not in text
    assert plan["fixture"] == "master_loot" and plan["limitations"] == loot_scenario.PLAN["limitations"]
    assert loot_scenario.fixture_plan() is loot_scenario.PLAN
    assert "Forge Loot Boss (creature 9500002)" in " ".join(loot_scenario.PLAN["changes"])
    assert loot_scenario._corpse_names({}, "Forge BoE Boss") == ["Forge BoE Boss"]
    assert loot_scenario._corpse_names({"names": ["Forge-BoE-Boss"]}, "Forge BoE Boss") == ["Forge-BoE-Boss"]


def test_fixture_peer_says_only_safe_text(tmp_path):
    # SC-014, T-026: the command file carries checked text; the bot builds the link.
    clock, sleep = fake_clock()
    peer = loot_scenario.FixturePeer(tmp_path, Proc(), "Flobot", clock=clock, sleep=sleep)
    number = peer.send("say", text="roll", item=20513)
    assert json.loads((tmp_path / "cmd-001.json").read_text()) == {"action": "say", "text": "roll", "item": 20513}
    (tmp_path / "cmd-001.done.json").write_text('{"result": "ok"}')
    assert peer.wait(number, timeout=1) == "ok"
    for bad in (".gm on", "roll |Hitem:1|h", "", "x" * 61):
        with pytest.raises(ValueError):
            peer.say(bad)
    assert not (tmp_path / "cmd-002.json").exists()


def test_fixture_plan_says_the_corpse_holds_only_the_fixture_item():
    # FR-10.15: the preview names the re-kill, and no limitation still promises
    # a random uncommon extra.
    for plan in (loot_scenario.fixture_plan(), loot_scenario.fixture_plan(boe=True)):
        text = " ".join(plan["changes"])
        assert "at most 8 kills" in text
        assert "uncommon or better" not in " ".join(plan["limitations"])


def test_command_files_survive_a_briefly_held_target(tmp_path, monkeypatch):
    """Windows refuses a rename while another process holds a file (live run 5340b29bd823)."""
    calls, now = [], [0.0]
    real = Path.replace

    def flaky(self, target):
        calls.append(target)
        if len(calls) < 3:
            raise PermissionError(5, "Access is denied")
        return real(self, target)

    monkeypatch.setattr(Path, "replace", flaky)
    clock = lambda: now[0]
    sleep = lambda s: now.__setitem__(0, now[0] + s)
    tmp = tmp_path / "cmd-001.tmp"
    tmp.write_text("{}", encoding="utf-8")
    loot_scenario.replace_retrying(tmp, tmp_path / "cmd-001.json", clock=clock, sleep=sleep)
    assert len(calls) == 3 and (tmp_path / "cmd-001.json").read_text(encoding="utf-8") == "{}"
    calls.clear()
    tmp.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(Path, "replace", lambda self, target: (_ for _ in ()).throw(PermissionError(5, "x")))
    with pytest.raises(PermissionError):
        loot_scenario.replace_retrying(tmp, tmp_path / "cmd-002.json", clock=clock, sleep=sleep)


def _boss_client(calls, *, faction="Alliance", target=1, loot=3):
    """A graphical client for the boss_loot steps: records the Lua and the object clicks. Its loot window
    opens on InteractUnit or an object click and shows `loot` items (0: nothing opens), and closes on
    CloseLoot; `loot=1` is a window already open that never closes."""
    window = {"open": loot == 1}

    def rpc(method, params, expected_pid=None):
        code = params["code"]
        calls.append(code)
        if "UnitFactionGroup" in code:
            return {"ok": True, "result": faction}
        if code.startswith("TargetUnit("):
            return {"ok": True, "result": target}
        if code in (loot_scenario.LOOT_OPEN_CODE, getattr(loot_scenario, "LOOT_SEEN_CODE", None)):
            return {"ok": True, "result": loot if window["open"] else 0}
        if code == loot_scenario.CLOSE_LOOT_CODE and loot != 1:
            window["open"] = False
        if "InteractUnit" in code and loot > 1:
            window["open"] = True
        return {"ok": True, "result": True}

    def use_object(entry):
        calls.append(f"use_object {entry}")
        window["open"] = loot > 1
    return SimpleNamespace(rpc=rpc, pid=7, interact=lambda: calls.append("interact"), use_object=use_object)


def test_boss_loot_steps_drive_the_bot_and_the_client_together(tmp_path):
    # FR-10.19: the bot spawns by name; the client opens the corpse, targets the boss, opens the chest.
    clock, sleep = fake_clock()
    calls = []
    peer = loot_scenario.FixturePeer(tmp_path, Proc(), "Flobot", clock=clock, sleep=sleep, client=_boss_client(calls))
    answers = [{"result": "ok", "names": ["Lord Mark'gar", "Lord Marrowgar"]},
               {"result": "ok", "names": ["Muradin Bronzebart", "Muradin Bronzebeard"]}, {"result": "ok"},
               {"result": "ok", "entry": 201873}]
    for number, answer in enumerate(answers, 1):
        (tmp_path / f"cmd-{number:03d}.done.json").write_text(json.dumps(answer))
    assert peer.boss_kill("lord_marrowgar") == "ok"
    assert json.loads((tmp_path / "cmd-001.json").read_text()) == {"action": "boss_kill", "name": "lord_marrowgar"}
    assert any(c.startswith("TargetUnit(\"Lord Mark'gar\")") for c in calls), "the localized corpse name first"
    assert peer.boss_target("gunship_battle") == "ok"
    assert json.loads((tmp_path / "cmd-002.json").read_text()) == {"action": "boss_spawn", "name": "gunship_battle",
                                                                   "faction": "Alliance"}
    assert json.loads((tmp_path / "cmd-003.json").read_text())["action"] == "boss_remove"
    assert peer.chest_open("gunship_armory") == "ok"
    assert json.loads((tmp_path / "cmd-004.json").read_text()) == {"action": "chest_spawn", "name": "gunship_armory",
                                                                   "faction": "Alliance"}
    assert "use_object 201873" in calls


def test_a_loot_window_an_addon_empties_at_once_still_counts_as_open(tmp_path):
    # Live runs 9a3e791607cd and f05558e8620a (2026-12-13): RaidLedger's collector emptied the chest 130 ms
    # after it opened, between two polls. The step's own Lua runs here in Lua 5.1 against such a window.
    from lupa.lua51 import LuaRuntime
    lua = LuaRuntime(unpack_returned_tuples=True)
    lua.execute("""
        items, frames = 0, {}
        LootFrame = { IsShown = function() return items > 0 end }
        function GetNumLootItems() return items end
        function CloseLoot() items = 0 end
        function UnitFactionGroup() return 'Alliance' end
        function TargetUnit() end
        function UnitExists() return 1 end
        function UnitIsDead() return 1 end
        function CreateFrame()
            local f = { SetScript = function(self, _, fn) self.fn = fn end, RegisterEvent = function(self, e) self.event = e end }
            frames[#frames + 1] = f
            return f
        end
        function flash(n)
            items = n
            for _, f in ipairs(frames) do if f.event == 'LOOT_OPENED' then f.fn(f, 'LOOT_OPENED') end end
            items = 0
        end
        function InteractUnit() flash(drops or 0) end""")
    rpc = lambda method, params, expected_pid=None: {"ok": True, "result": lua.execute(params["code"])}
    clock, sleep = fake_clock()
    contents = {"n": 2}
    client = SimpleNamespace(rpc=rpc, pid=7, interact=lambda: None,
                             use_object=lambda entry: lua.globals().flash(contents["n"]))
    peer = loot_scenario.FixturePeer(tmp_path, Proc(), "Flobot", clock=clock, sleep=sleep, client=client)
    for number in (1, 2):
        (tmp_path / f"cmd-{number:03d}.done.json").write_text('{"result": "ok", "entry": 202239}')
    assert peer.chest_open("deathbringers_cache") == "ok"
    lua.globals().drops = 3
    assert loot_scenario._open_corpse(["Lord Marrowgar"], 7, rpc=rpc, loot_timeout=0) == ("Lord Marrowgar", 3)
    # A window seen by an earlier step never opens the next one; an empty window is none.
    contents["n"] = 0
    assert peer.chest_open("deathbringers_cache") == "loot_not_opened"


def test_boss_loot_steps_take_only_fixed_names_and_say_what_failed(tmp_path):
    clock, sleep = fake_clock()
    calls = []
    peer = loot_scenario.FixturePeer(tmp_path, Proc(), "Flobot", clock=clock, sleep=sleep,
                                     client=_boss_client(calls, loot=0))
    for method, bad in (("boss_kill", "36612"), ("boss_target", ".npc add 1"), ("chest_open", "201959")):
        with pytest.raises(ValueError):
            getattr(peer, method)(bad)
    assert not (tmp_path / "cmd-001.json").exists(), "nothing reaches the bot"
    (tmp_path / "cmd-001.done.json").write_text('{"result": "ok", "entry": "201959; .gm on"}')
    assert peer.chest_open("dreamwalker_cache") == "bad_entry"
    (tmp_path / "cmd-002.done.json").write_text('{"result": "ok", "entry": 201959}')
    assert peer.chest_open("dreamwalker_cache") == "loot_not_opened"
    (tmp_path / "cmd-003.done.json").write_text('{"result": "unknown_chest"}')
    assert peer.chest_open("dreamwalker_cache") == "unknown_chest"
    no_faction = loot_scenario.FixturePeer(tmp_path / "x", Proc(), "Flobot", clock=clock, sleep=sleep,
                                           client=_boss_client([], faction="Neutral"))
    assert no_faction.boss_target("valithria_dreamwalker") == "no_faction"


def test_boss_loot_fixture_plan_names_its_changes():
    plan = loot_scenario.fixture_plan(boss=True)
    text = " ".join(plan["changes"])
    assert plan["fixture"] == "boss_loot" and "boss_kill" in text and "chest_open" in text
    assert "Crimson Templar" not in text and "at most 8 kills" not in text


def test_boss_loot_steps_never_take_the_previous_loot_window_for_the_new_one(tmp_path):
    # Live run b9fc8ac2331b: the Blood Prince Council's corpse still held an item, its loot window stayed
    # open, and chest_open said "ok" without the chest ever opening. A step first closes the old window.
    clock, sleep = fake_clock()
    calls = []
    stuck = _boss_client(calls, loot=1)        # a loot window that never closes
    peer = loot_scenario.FixturePeer(tmp_path, Proc(), "Flobot", clock=clock, sleep=sleep, client=stuck)
    (tmp_path / "cmd-001.done.json").write_text('{"result": "ok", "entry": 201873}')
    assert peer.chest_open("gunship_armory") == "old_loot_open"
    assert "use_object 201873" not in calls, "no click while the old window is still open"
    assert any("CloseLoot()" in c for c in calls)
    (tmp_path / "cmd-002.done.json").write_text('{"result": "ok", "names": ["Rotface"]}')
    assert peer.boss_kill("rotface") == "old_loot_open"


def test_a_covered_chest_fails_the_step_and_keeps_the_evidence(tmp_path):
    # Live run 47a5809c3f0b: the browser's "covered" error escaped the step, so the run kept no step log.
    from addon_forge.browser_client import BrowserError
    clock, sleep = fake_clock()
    client = _boss_client([])

    def covered(entry):
        raise BrowserError("Game object 201873 is covered by the interface: RaidLedgerFrame")
    client.use_object = covered
    peer = loot_scenario.FixturePeer(tmp_path, Proc(), "Flobot", clock=clock, sleep=sleep, client=client)
    (tmp_path / "cmd-001.done.json").write_text('{"result": "ok", "entry": 201873}')
    assert peer.chest_open("gunship_armory") == "object_covered:RaidLedgerFrame"


def test_boss_target_falls_back_to_a_click_on_the_boss(tmp_path):
    # Live run 0a0e61d4ae39: TargetUnit by Muradin's name found no unit within its wait, and the step
    # failed. A player would click him; the client left-clicks the living boss by its entry.
    clock, sleep = fake_clock()
    calls = []
    client = _boss_client(calls, target=0)
    clicked = []

    def select_unit(entry):
        clicked.append(entry)
        client.selected = True
    client.selected = False
    client.select_unit = select_unit
    rpc = client.rpc
    client.rpc = lambda method, params, expected_pid=None: (
        {"ok": True, "result": 1 if client.selected else 0} if params["code"] == loot_scenario.TARGET_ALIVE_CODE
        else rpc(method, params, expected_pid))
    peer = loot_scenario.FixturePeer(tmp_path, Proc(), "Flobot", clock=clock, sleep=sleep, client=client)
    (tmp_path / "cmd-001.done.json").write_text('{"result": "ok", "names": ["Muradin Bronzebart"], "entry": 36948}')
    (tmp_path / "cmd-002.done.json").write_text('{"result": "ok"}')
    assert peer.boss_target("gunship_battle") == "ok"
    assert clicked == [36948]
    (tmp_path / "x").mkdir()
    never = loot_scenario.FixturePeer(tmp_path / "x", Proc(), "Flobot", clock=clock, sleep=sleep,
                                      client=_boss_client([], target=0))
    (tmp_path / "x" / "cmd-001.done.json").write_text('{"result": "ok", "names": ["Muradin Bronzebart"], "entry": 36948}')
    (tmp_path / "x" / "cmd-002.done.json").write_text('{"result": "ok"}')
    assert never.boss_target("gunship_battle") == "not_targeted", "no click without a client that can click"


def test_forge_boss_steps_ask_the_bot_with_fixed_values_only(tmp_path):
    # FR-10.8: the step reaches the bot as a fixed action; anything else never does.
    clock, sleep = fake_clock()
    peer = loot_scenario.FixturePeer(tmp_path, Proc(), "Flobot", clock=clock, sleep=sleep)
    for bad in ("phase_1", "phase2 Testchar", 3):
        with pytest.raises(ValueError):
            peer.forge_boss(bad)
    assert not (tmp_path / "cmd-001.json").exists(), "nothing reaches the bot"
    (tmp_path / "cmd-001.done.json").write_text('{"result": "ok"}')
    assert peer.forge_boss("phase_2") == "ok"
    assert json.loads((tmp_path / "cmd-001.json").read_text()) == {"action": "forge_boss", "value": "phase_2"}
    (tmp_path / "cmd-002.done.json").write_text('{"result": "no_script_answer"}')
    assert peer.forge_boss("phase_3") == "no_script_answer"


def test_boss_fight_fixture_plan_names_its_changes():
    plan = loot_scenario.fixture_plan(fight=True)
    text = " ".join(plan["changes"])
    assert plan["fixture"] == "boss_fight" and "9500001" in text and "forge_boss_fight.lua" in text
    assert "worldserver restart" in text and "INSERT IGNORE" in text
    assert "Crimson Templar" not in text and "at most 8 kills" not in text


def _shard_client(calls, seen):
    """A boss_loot client whose loot window showed a Shadowfrost Shard on the kills listed in `seen`."""
    client = _boss_client(calls)
    rpc, kills = client.rpc, {"n": 0}

    def shard_rpc(method, params, expected_pid=None):
        code = params["code"]
        if code == loot_scenario.SHARD_WATCH_CODE:
            calls.append("watch")
            return {"ok": True, "result": "ok"}
        if code == loot_scenario.SHARD_SEEN_CODE:
            kills["n"] += 1
            return {"ok": True, "result": kills["n"] in seen}
        return rpc(method, params, expected_pid)
    client.rpc = shard_rpc
    return client


def test_shadowmourne_steps_give_fixed_quests_and_kill_until_a_shard(tmp_path):
    # FR-10.19 (2026-12-07): quest_add names one of two fixed quests; shard_kill kills a 25h boss again
    # until the client saw a Shadowfrost Shard when its loot window opened ("Nachkillen bis Splitter").
    clock, sleep = fake_clock()
    calls = []
    peer = loot_scenario.FixturePeer(tmp_path, Proc(), "Flobot", clock=clock, sleep=sleep,
                                     client=_shard_client(calls, seen={3}))
    for number in range(1, 5):
        (tmp_path / f"cmd-{number:03d}.done.json").write_text('{"result": "ok", "names": ["Fauldarm", "Festergut"]}')
    assert peer.quest_add("shadowmourne_shards") == "ok"
    assert json.loads((tmp_path / "cmd-001.json").read_text()) == {"action": "quest_add", "name": "shadowmourne_shards"}
    assert peer.shard_kill("festergut_25h") == "ok"
    kills = [json.loads((tmp_path / f"cmd-{n:03d}.json").read_text()) for n in (2, 3, 4)]
    assert kills == [{"action": "boss_kill", "name": "festergut_25h"}] * 3, "three kills: the third had a shard"
    assert calls.count("watch") == 3
    with pytest.raises(ValueError):
        peer.quest_add("24548")
    with pytest.raises(ValueError):
        peer.shard_kill("festergut")


def test_shard_kill_gives_up_after_five_kills_without_a_shard(tmp_path):
    clock, sleep = fake_clock()
    peer = loot_scenario.FixturePeer(tmp_path, Proc(), "Flobot", clock=clock, sleep=sleep,
                                     client=_shard_client([], seen=set()))
    for number in range(1, 7):
        (tmp_path / f"cmd-{number:03d}.done.json").write_text('{"result": "ok", "names": ["Rotface"]}')
    assert peer.shard_kill("rotface_25h") == "no_shard"
    assert (tmp_path / "cmd-005.json").exists() and not (tmp_path / "cmd-006.json").exists(), "at most 5 kills"


def test_a_briefly_held_answer_is_read_again(tmp_path, monkeypatch):
    """Windows refuses to open a file another process holds; a whole live batch ended on it (2026-12-12)."""
    (tmp_path / "cmd-001.done.json").write_text('{"result": "ok"}')
    real, calls = Path.read_text, []

    def held(self, *args, **kwargs):
        calls.append(self)
        if len(calls) == 1:
            raise PermissionError(13, "Permission denied")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", held)
    clock, sleep = fake_clock()
    peer = loot_scenario.FixturePeer(tmp_path, Proc(), "Flobot", clock=clock, sleep=sleep)
    assert peer.wait(1, timeout=1) == "ok" and len(calls) == 2


class StaleParty:
    """A client that left a party but still counts members for `polls` more questions (FR-10.26)."""

    def __init__(self, polls, members=2):
        self.polls, self.members, self.asked = polls, members, 0

    def rpc(self, method, params, expected_pid=None):
        code = params["code"]
        if code == "return GetNumPartyMembers()":
            self.asked += 1
            return {"ok": True, "result": 0.0 if self.asked > self.polls else float(self.members)}
        if code == "return GetLocale()":
            raise LookupError("past the party check")
        return {"ok": True, "result": True}


def test_a_party_that_empties_within_five_seconds_is_waited_for():
    # FR-10.26: found live 2026-12-13, a fixed 1 s wait failed 13 plans of a batch.
    clock, sleep = fake_clock()
    client = StaleParty(polls=8)                       # empty after 2 s
    loot_scenario.wait_party_empty(1, rpc=client.rpc, clock=clock, sleep=sleep)
    assert client.asked == 9 and clock() == pytest.approx(2.0)


def test_a_party_that_never_empties_still_fails_closed():
    clock, sleep = fake_clock()
    client = StaleParty(polls=10 ** 6)
    with pytest.raises(RuntimeError, match="still in a party before fixture start"):
        loot_scenario.wait_party_empty(1, rpc=client.rpc, clock=clock, sleep=sleep)
    assert clock() == pytest.approx(5.0) and client.asked == 21


def test_a_client_that_cannot_count_its_party_fails_closed():
    clock, sleep = fake_clock()
    with pytest.raises(RuntimeError, match="still in a party before fixture start"):
        loot_scenario.wait_party_empty(1, rpc=lambda *a, **k: {"ok": False}, clock=clock, sleep=sleep)


def test_master_loot_waits_for_a_stale_party_before_it_starts(tmp_path, monkeypatch):
    monkeypatch.setattr(loot_scenario, "_preflight", lambda realm, **kwargs: ("pw", 3306))
    monkeypatch.setattr(loot_scenario.time, "sleep", lambda s: None)
    client = StaleParty(polls=3)
    fixture_client = loot_scenario.FixtureClient(rpc=client.rpc, pid=1, member_pid=None,
                                                 screenshot=lambda path, role="main": path)
    with pytest.raises(LookupError, match="past the party check"):
        with loot_scenario.master_loot_fixture(SimpleNamespace(realm_dir=tmp_path, fixtures="local"),
                                               character="Forgechar", output=tmp_path / "out",
                                               client=fixture_client):
            pytest.fail("the stub client stops the fixture before it starts")
    assert client.asked == 4
