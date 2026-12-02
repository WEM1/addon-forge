import json
import pytest
from addon_forge.scenario_plan import validate_plan, load_plan, evaluate


def plan(peers=1):
    return {"version":1,"addon":"SimpleClock","character":"Forgechar",
            "peers":peers,"checks":[{"type":"player_in_world","value":True},
                                    {"type":"target_player","value":True},
                                    {"type":"frame_visible","value":"ClockFrame"}]}


def test_validation_accepts_bounded_plan(tmp_path):
    candidate=plan()
    path=tmp_path/"scenario.json"
    path.write_text(json.dumps(candidate))
    assert load_plan(path)==candidate


def test_independent_snapshot_assertions():
    observed={"completed":True,"snapshot":{
        "player":{"exists":True},"target":{"isPlayer":True},
        "frames":{"ClockFrame":{"shown":True}},"party":{"count":0}}}
    answer=evaluate(plan(),observed)
    assert answer["status"]=="passed"
    observed["snapshot"]["frames"]["ClockFrame"]["shown"]=False
    answer=evaluate(plan(),observed)
    assert answer["status"]=="failed"
    assert answer["checks"][-1]["actual"] is False


def test_missing_telemetry_is_error_not_success():
    assert evaluate(plan(),{"completed":True})["status"]=="infrastructure_error"


@pytest.mark.parametrize("modify", [
    lambda x: x.update({"peers":5}),
    lambda x: x.update({"character":"Unknown 123"}),
    lambda x: x["checks"].append({"type":"execute_code","value":"rm -rf"}),
    lambda x: x["checks"].append({"type":"target_player","value":True}),
    lambda x: x.update({"unchecked_commands":[".server restart"]}),
    lambda x: x.update({"peers":0}),
])
def test_reject_unsafe_or_unjudgeable_plans(modify):
    candidate=plan()
    modify(candidate)
    with pytest.raises(ValueError):
        validate_plan(candidate)


def test_check_frame_not_reported_is_not_a_false_pass():
    observed={"completed":True,"snapshot":{
        "player":{"exists":True},"target":{"isPlayer":True},"frames":{}}}
    answer=evaluate(plan(),observed)
    assert answer["status"]=="failed"
    assert answer["checks"][-1]["actual"] is None


def test_sdk_only_plan_accepts_world_observation():
    candidate = {"version": 1, "addon": "SimpleClock", "character": "Test",
                 "peers": 0, "observer": "sdk",
                 "checks": [{"type": "player_in_world", "value": True}]}
    assert validate_plan(candidate) == candidate


def test_sdk_only_rejects_frame_checks_before_starting_client():
    candidate = {"version": 1, "addon": "SimpleClock", "character": "Test",
                 "peers": 0, "observer": "sdk",
                 "checks": [{"type": "frame_visible", "value": "ClockFrame"}]}
    with pytest.raises(ValueError, match="require the bridge"):
        validate_plan(candidate)


def test_sdk_only_rejects_peers():
    candidate = {"version": 1, "addon": "SimpleClock", "character": "Test",
                 "peers": 1, "observer": "sdk",
                 "checks": [{"type": "player_in_world", "value": True}]}
    with pytest.raises(ValueError, match="only player_in_world"):
        validate_plan(candidate)


def test_a_plan_may_have_up_to_30_steps_and_no_more():
    """FR-5.3 (raised from 20 on 2026-12-02): the 180 s wait budget still bounds the steps' time."""
    base = {"version": 1, "addon": "X1", "character": "Testchar", "peers": 0, "observer": "bridge",
            "checks": [{"type": "player_in_world", "value": True}]}
    plan = validate_plan({**base, "steps": [{"type": "wait", "value": 1}] * 30})
    assert len(plan["steps"]) == 30
    with pytest.raises(ValueError, match="at most 30 steps"):
        validate_plan({**base, "steps": [{"type": "wait", "value": 1}] * 31})


def test_party_fixture_needs_one_to_four_peers_and_stands_alone():
    """FR-10.11, FR-5.4 (issue #36 AC-04): party is the one fixture with peers, and only alone."""
    def party(**extra):
        return {"version": 1, "addon": "SimpleClock", "character": "Forgechar", "peers": 4,
                "fixtures": ["party"], "checks": [{"type": "party_count_at_least", "value": 4}], **extra}
    assert validate_plan(party())["fixtures"] == ["party"]
    assert validate_plan(party(peers=1))["peers"] == 1
    for bad in (party(peers=0), party(fixtures=["party", "master_loot"]), party(member="Forgemember"),
                party(observer="sdk")):
        with pytest.raises(ValueError):
            validate_plan(bad)
    with pytest.raises(ValueError, match="peers=0"):   # every other fixture still needs peers=0
        validate_plan({**party(), "fixtures": ["master_loot"]})
