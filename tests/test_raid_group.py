"""FR-10.24: the raid_group fixture and the master_looter step."""
import pytest

from addon_forge.plan_steps import StepFailed, run_steps
from addon_forge.scenario_plan import validate_plan

BASE = {"version": 1, "addon": "ForgeExample", "character": "Test", "peers": 0,
        "checks": [{"type": "player_in_world", "value": True}]}


def step(value):
    return {"type": "master_looter", "value": value}


def test_raid_group_extends_master_loot_but_not_the_instance():
    for extra in ([], ["raid_lead"], ["boe_loot"], ["boss_loot"]):
        validate_plan({**BASE, "fixtures": ["master_loot", "raid_group", *extra]})
    with pytest.raises(ValueError, match="raid_group extends"):
        validate_plan({**BASE, "fixtures": ["raid_group"]})
    with pytest.raises(ValueError, match="its own raid"):
        validate_plan({**BASE, "fixtures": ["master_loot", "raid_group", "icc25_instance"]})


def test_master_looter_takes_a_role_never_a_name_and_needs_the_lead():
    lead = {**BASE, "fixtures": ["master_loot", "raid_group", "raid_lead"]}
    for value in ("self", "peer"):
        validate_plan({**lead, "steps": [step(value)]})
    validate_plan({**lead, "member": "Raidmember", "steps": [step("member")]})
    for bad in ("Bob", "", 1, ["self"]):
        with pytest.raises(ValueError, match="master_looter"):
            validate_plan({**lead, "steps": [step(bad)]})
    with pytest.raises(ValueError, match="needs a plan with a member"):
        validate_plan({**lead, "steps": [step("member")]})
    with pytest.raises(ValueError, match="lead the group"):
        validate_plan({**BASE, "fixtures": ["master_loot"], "steps": [step("peer")]})
    with pytest.raises(ValueError, match="main client only"):
        validate_plan({**lead, "member": "Raidmember", "steps": [{**step("self"), "client": "member"}]})


def test_the_step_sends_one_fixed_call_with_the_known_names():
    class Peer:
        name = "Flobot"
    sent = []

    def rpc(method, params, *, expected_pid):
        sent.append(params["code"])
        return {"ok": True, "result": "ok"}
    run_steps([step("self"), step("peer"), step("member")], 9, rpc=rpc, peer=Peer(), member="Raidmember")
    assert [code.split("SetLootMethod")[1] for code in sent] == [
        "('master', UnitName('player')) return 'ok'", "('master', \"Flobot\") return 'ok'",
        "('master', \"Raidmember\") return 'ok'"]
    with pytest.raises(StepFailed, match="no_fixture_peer"):
        run_steps([step("peer")], 9, rpc=rpc)


def test_the_browser_runs_it_and_the_preview_names_it():
    from addon_forge.browser_session import unsupported
    from addon_forge.loot_scenario import fixture_plan
    assert unsupported({**BASE, "fixtures": ["master_loot", "raid_group", "raid_lead"], "steps": [step("peer")]}) == []
    changes = fixture_plan(raid=True, boss=True)["changes"]
    assert any("into a raid" in c for c in changes) and any("boss_loot" in c for c in changes)
