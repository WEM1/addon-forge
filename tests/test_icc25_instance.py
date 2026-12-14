"""FR-10.23: the icc25_instance fixture and its instance_boss_kill step."""
import pytest

from addon_forge.scenario_plan import validate_plan

BASE = {"version": 1, "addon": "ForgeExample", "character": "Test", "peers": 0}
CHECKS = [{"type": "player_in_world", "value": True}]
FIXTURES = ["master_loot", "icc25_instance"]
KILL = {"type": "instance_boss_kill", "value": "lord_marrowgar"}


def test_the_step_names_a_fixed_boss_and_needs_the_fixture():
    ok = validate_plan({**BASE, "fixtures": FIXTURES, "steps": [KILL], "checks": CHECKS})
    assert ok["steps"] == [KILL] and ok["fixtures"] == FIXTURES
    for bad in ("36612", "lady_deathwhisper", ".instance unbind all", 631):
        with pytest.raises(ValueError, match="instance_boss_kill"):
            validate_plan({**BASE, "fixtures": FIXTURES, "steps": [{**KILL, "value": bad}], "checks": CHECKS})
    with pytest.raises(ValueError, match="icc25_instance fixture"):
        validate_plan({**BASE, "fixtures": ["master_loot"], "steps": [KILL], "checks": CHECKS})
    with pytest.raises(ValueError, match="master_loot"):
        validate_plan({**BASE, "fixtures": ["icc25_instance"], "checks": CHECKS})


def test_the_fixture_runs_with_master_loot_alone():
    for other in ("raid_lead", "boe_loot", "boss_loot", "boss_fight"):
        with pytest.raises(ValueError, match="master_loot alone"):
            validate_plan({**BASE, "fixtures": [*FIXTURES, other], "checks": CHECKS})
    with pytest.raises(ValueError, match="peers=0"):
        validate_plan({**BASE, "peers": 1, "fixtures": FIXTURES, "checks": CHECKS})


def test_the_step_goes_to_the_fixture_bot():
    from addon_forge.plan_steps import StepFailed, run_steps

    class Peer:
        def __init__(self, answer="ok"):
            self.sent, self.answer = [], answer

        def instance_boss_kill(self, name):
            self.sent.append(name)
            return self.answer
    peer = Peer()
    log = run_steps([KILL], 9, rpc=None, sleep=lambda s: None, peer=peer)
    assert log[0]["result"] == "ok" and peer.sent == ["lord_marrowgar"]
    with pytest.raises(StepFailed, match="not_saved"):
        run_steps([KILL], 9, rpc=None, peer=Peer("not_saved"))
    with pytest.raises(StepFailed, match="no_fixture_peer"):
        run_steps([KILL], 9, rpc=None)


def test_the_bot_gets_only_the_fixed_command(tmp_path):
    from addon_forge.loot_scenario import FixturePeer

    class Proc:
        def poll(self):
            return None
    peer = FixturePeer(tmp_path, Proc(), "Flo", client=None)
    (tmp_path / "cmd-001.done.json").write_text('{"result": "ok"}')
    assert peer.instance_boss_kill("lord_marrowgar") == "ok"
    assert '"action": "instance_boss_kill"' in (tmp_path / "cmd-001.json").read_text()
    with pytest.raises(ValueError):
        peer.instance_boss_kill("sindragosa")


def test_the_browser_backend_runs_it_within_a_longer_time_limit():
    from addon_forge.browser_session import SESSION_BASE_SECONDS, session_limit, unsupported
    plan = {**BASE, "fixtures": FIXTURES, "steps": [KILL], "checks": CHECKS}
    assert unsupported(plan) == []
    assert session_limit(plan) == SESSION_BASE_SECONDS + 120 + 60


def test_the_preview_names_the_level_the_unbind_and_the_boss():
    from addon_forge.loot_scenario import fixture_plan
    plan = fixture_plan(instance=True)
    text = " ".join(plan["changes"])
    assert plan["fixture"] == "icc25_instance"
    assert "level 80" in text and ".instance unbind 631 1" in text and "Lord Marrowgar (36612)" in text
    assert "Crimson Templar" not in text


def test_shard_steps_run_in_the_instance_only_with_fixed_names():
    steps = [{"type": "quest_add", "value": "shadowmourne_shards"}, {"type": "instance_shard_kill", "value": "festergut"}]
    assert validate_plan({**BASE, "fixtures": FIXTURES, "steps": steps, "checks": CHECKS})["steps"] == steps
    for bad in ("festergut_25h", "lord_marrowgar", "36626"):
        with pytest.raises(ValueError, match="instance_shard_kill"):
            validate_plan({**BASE, "fixtures": FIXTURES, "steps": [{**steps[1], "value": bad}], "checks": CHECKS})
    with pytest.raises(ValueError, match="icc25_instance fixture"):
        validate_plan({**BASE, "fixtures": ["master_loot"], "steps": steps[1:], "checks": CHECKS})
    with pytest.raises(ValueError, match="boss_loot"):   # open-world bosses stay out of the instance
        validate_plan({**BASE, "fixtures": FIXTURES, "steps": [{"type": "shard_kill", "value": "festergut_25h"}],
                       "checks": CHECKS})


def test_the_instance_boss_is_killed_again_until_a_shard_at_most_ten_times(monkeypatch):
    from addon_forge import loot_scenario
    from addon_forge.loot_scenario import SHARD_SEEN_CODE, FixturePeer
    walked: list = []
    sent, seen = [], iter([False, False, True])
    peer = FixturePeer.__new__(FixturePeer)
    peer.send = lambda action, **args: sent.append((action, args)) or len(sent)
    peer.answer = lambda number, timeout: {"result": "ok", "names": ["Fauldarm"], "entry": 36626}
    peer._close_loot = lambda: True
    peer.client = type("C", (), {"pid": 1, "rpc": None, "interact": None, "walk_to_unit": staticmethod(walked.append)})()
    monkeypatch.setattr(loot_scenario, "_open_corpse", lambda *a, **k: ("Fauldarm", 4))
    peer._lua = lambda code: next(seen) if code == SHARD_SEEN_CODE else "ok"
    assert peer.instance_shard_kill("festergut") == "ok"
    assert sent == [("instance_boss_kill", {"name": "festergut"})] * 3 and walked == [36626] * 3
    sent.clear()
    peer._lua = lambda code: False if code == SHARD_SEEN_CODE else "ok"
    assert peer.instance_shard_kill("rotface") == "no_shard" and len(sent) == 10
    with pytest.raises(ValueError):
        peer.instance_shard_kill("sindragosa")


@pytest.mark.parametrize("seen, inside", [
    (["raid", 25], True),
    (["none", 0], False),    # still in the open world
    (["raid", 10], False),   # the 25-player difficulty did not apply
    (None, False),
])
def test_the_fixture_fails_unless_the_character_is_in_the_instance(seen, inside):
    from addon_forge import loot_scenario
    asked = []

    def rpc(method, params, *, expected_pid):
        asked.append((method, params["code"], expected_pid))
        return {"ok": True, "result": seen}
    if inside:
        loot_scenario.await_icc25(7, rpc=rpc, timeout=0)
    else:
        with pytest.raises(RuntimeError, match="not in Icecrown Citadel"):
            loot_scenario.await_icc25(7, rpc=rpc, timeout=0)
    assert asked[0] == ("lua.evaluate", loot_scenario.INSTANCE_SEEN_CODE, 7)


def test_a_member_may_join_and_stays_in_the_open_world():
    # FR-10.23 (2026-12-14): a second ledger in the raid, outside the instance.
    plan = validate_plan({**BASE, "member": "Raidmember", "fixtures": FIXTURES,
                          "steps": [{"type": "slash", "value": "/ledger rule on", "client": "member"},
                                    {"type": "instance_shard_kill", "value": "festergut"}],
                          "checks": CHECKS})
    assert plan["member"] == "Raidmember"
    with pytest.raises(ValueError):   # instance steps stay on the main client
        validate_plan({**BASE, "member": "Raidmember", "fixtures": FIXTURES,
                       "steps": [{"type": "instance_shard_kill", "value": "festergut", "client": "member"}],
                       "checks": CHECKS})
