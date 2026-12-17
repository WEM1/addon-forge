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


def test_frame_text_contains_fails_on_a_hidden_frame():
    """FR-5.2 (#175): a hidden row keeps its last text, so the check must see it shown."""
    checked = validate_plan({"version": 1, "addon": "X1", "character": "Test", "peers": 0, "checks": [
        {"type": "frame_text_contains", "frame": "Row1", "value": "OPEN"}]})

    def judged(frame):
        return evaluate(checked, {"completed": True, "errors": [], "snapshot": {"frames": {"Row1": frame}}})

    hidden = judged({"shown": True, "visible": False, "text": "OPEN Crest"})
    assert hidden["status"] == "failed" and hidden["checks"][0]["actual"] == "hidden"
    assert judged({"shown": False, "visible": False, "text": "OPEN Crest"})["checks"][0]["actual"] == "hidden"
    # A report without `visible` cannot show the frame was visible: fail closed.
    assert judged({"shown": True, "text": "OPEN Crest"})["status"] == "failed"
    shown = judged({"shown": True, "visible": True, "text": "OPEN Crest"})
    assert shown["status"] == "passed" and shown["checks"][0]["actual"] == "OPEN Crest"
    assert judged({"shown": True, "visible": True, "text": "CLOSED"})["status"] == "failed"


GC_BASE = {"version": 1, "addon": "X1", "character": "Test", "peers": 0}


def test_global_count_is_strictly_validated():
    """FR-5.2 (#176) AC-03: value 0-1000, exact keys, and it shares the 10 watched paths."""
    from addon_forge.scenario_plan import watch_paths
    ok = validate_plan({**GC_BASE, "checks": [
        {"type": "global_count", "path": "XDB.history", "value": 1},
        {"type": "global_equals", "path": "XDB.history.1.item", "value": "Crest"}]})
    assert watch_paths(ok) == ("XDB.history", "XDB.history.1.item")
    for bad in ({"type": "global_count", "path": "XDB.history", "value": -1},
                {"type": "global_count", "path": "XDB.history", "value": 1001},
                {"type": "global_count", "path": "XDB.history", "value": 1.5},
                {"type": "global_count", "path": "XDB.history", "value": True},
                {"type": "global_count", "path": "XDB[1]", "value": 1},
                {"type": "global_count", "path": "XDB.history", "value": 1, "frame": "X"},
                {"type": "global_count", "value": 1}):
        with pytest.raises(ValueError):
            validate_plan({**GC_BASE, "checks": [bad]})
    eleven = [{"type": "global_count", "path": f"XDB.t{i}", "value": 0} for i in range(6)] + \
             [{"type": "global_equals", "path": f"XDB.v{i}", "value": 0} for i in range(5)]
    with pytest.raises(ValueError):
        validate_plan({**GC_BASE, "checks": eleven})


def test_global_count_counts_a_tables_entries():
    """FR-5.2 (#176) AC-01/AC-02: judged from the bridge's v5 `counts`."""
    checked = validate_plan({**GC_BASE, "checks": [
        {"type": "global_count", "path": "XDB.history", "value": 1}]})
    two = validate_plan({**GC_BASE, "checks": [
        {"type": "global_count", "path": "XDB.history", "value": 2}]})

    def report(values, counts):
        return {"completed": True, "errors": [], "snapshot": {"values": values, "counts": counts}}

    one_award = report({"XDB.history": "<table>"}, {"XDB.history": 1})
    assert evaluate(checked, one_award)["status"] == "passed"
    result = evaluate(two, one_award)
    assert result["status"] == "failed" and result["checks"][0]["actual"] == 1
    # Not a table: fail with what was seen.
    text = evaluate(checked, report({"XDB.history": "Crest"}, {}))
    assert text["status"] == "failed" and text["checks"][0]["actual"] == "Crest"
    missing = evaluate(checked, report({}, {}))
    assert missing["status"] == "failed" and missing["checks"][0]["actual"] is None
    # An empty Lua table encodes as {} and counts 0.
    empty = validate_plan({**GC_BASE, "checks": [{"type": "global_count", "path": "XDB.history", "value": 0}]})
    assert evaluate(empty, report({"XDB.history": "<table>"}, {"XDB.history": 0}))["status"] == "passed"
    assert evaluate(empty, report({}, {}))["status"] == "failed"   # nil is not an empty table
