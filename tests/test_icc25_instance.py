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
    with pytest.raises(ValueError, match="master_loot alone"):
        validate_plan({**BASE, "member": "Raidmember", "fixtures": FIXTURES, "checks": CHECKS})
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
