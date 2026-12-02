"""FR-16.20 character placeholders and FR-16.21 parallel lanes."""
import json
import threading

import pytest

from addon_forge.config import Config, load_config
from addon_forge.scenario_plan import load_plan, validate_plan
from test_browser_backend import EXAMPLE, FakeClient, _plan

BASE = {"version": 1, "addon": "X1", "character": "Testchar", "peers": 0, "observer": "bridge"}


def test_placeholders_name_the_plans_characters_and_obey_every_limit(tmp_path):
    plan = validate_plan({**BASE, "steps": [{"type": "wait_until", "value": ["chat", "gewonnen von {character} (", 5]}],
                          "checks": [{"type": "global_equals", "path": "DB.chars.{character}.won", "value": "{character}"},
                                     {"type": "chat_contains", "value": "{member} rolls"}],
                          "member": "Raidmember"})
    assert plan["steps"][0]["value"][1] == "gewonnen von Testchar ("
    assert plan["checks"][0] == {"type": "global_equals", "path": "DB.chars.Testchar.won", "value": "Testchar"}
    assert plan["checks"][1]["value"] == "Raidmember rolls"
    with pytest.raises(ValueError, match="member"):
        validate_plan({**BASE, "checks": [{"type": "chat_contains", "value": "{member} rolls"}]})
    with pytest.raises(ValueError):   # the filled-in text must still fit its limit
        validate_plan({**BASE, "checks": [{"type": "chat_contains", "value": "x" * 113 + "{character}"}]})
    path = tmp_path / "p.json"
    path.write_text(json.dumps({**BASE, "checks": [{"type": "chat_contains", "value": "{character} wins"}]}))
    assert load_plan(path)["checks"][0]["value"] == "Testchar wins"
    lane = load_plan(path, character="Zweitest")
    assert lane["character"] == "Zweitest" and lane["checks"][0]["value"] == "Zweitest wins"
    with pytest.raises(ValueError):
        load_plan(path, character="not a name")


def test_lanes_are_read_from_the_browser_section(tmp_path):
    toml = tmp_path / "forge.toml"
    toml.write_text('[client]\nwow_dir = "wow"\n[browser]\nlanes = ["lane2:Zweitest", "lane3:Dritttest"]\n')
    assert load_config(toml).browser_lanes == (("lane2", "Zweitest"), ("lane3", "Dritttest"))
    for bad in ('["member:Zweitest"]', '["lane2:x y"]', '["lane2"]', '["lane41:Zweitest"]'):
        toml.write_text(f'[client]\nwow_dir = "wow"\n[browser]\nlanes = {bad}\n')
        with pytest.raises(ValueError, match="lanes"):
            load_config(toml)


class LaneClient(FakeClient):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.thread = threading.current_thread().name

    def reload_ui(self, character, *, page="1", forget=()):
        self.entered.append((page, "reload:" + character))


def _plans(tmp_path, count, literal=()):
    cfg, first = _plan(tmp_path, checks=[{"type": "chat_contains", "value": "{character} is here"}])
    paths = [first]
    for n in range(1, count):
        body = json.loads(first.read_text())
        if n in literal:
            body["checks"] = [{"type": "chat_contains", "value": "Forgechar is here"}]
        path = tmp_path / f"ForgeExample-{n}-acceptance.json"
        path.write_text(json.dumps(body))
        paths.append(path)
    return cfg, paths


def _credentials(slot):
    return {"main": ("FORGETEST", "a"), "lane2": ("FORGELANE2", "b")}[slot]


def test_movable_plans_spread_over_the_lanes_and_literal_ones_stay_in_lane_one(tmp_path, monkeypatch):
    from addon_forge import browser_session
    from addon_forge.browser_session import run_browser_lanes
    cfg, paths = _plans(tmp_path, 4, literal=(3,))
    cfg = Config(**{**cfg.__dict__, "browser_lanes": (("lane2", "Zweitest"),)})
    monkeypatch.setattr(browser_session, "evaluate", lambda plan, report, slot: {"status": "passed", "checks": []})
    FakeClient.instances.clear()
    results = run_browser_lanes(cfg, paths, lanes=2, approve=True, credentials=_credentials,
                                checkout=lambda _: "c0ffee", client_factory=lambda **kw: LaneClient(**kw))
    assert [r["status"] for r in results] == ["passed"] * 4
    assert [r["lane"]["index"] for r in results][3] == 1, "a plan with a literal name never moves"
    lanes = {r["lane"]["index"] for r in results}
    assert lanes == {1, 2}
    clients = sorted(FakeClient.instances, key=lambda c: c.kwargs["logins"]["1"][0])
    assert [c.kwargs["logins"]["1"][0] for c in clients] == ["FORGELANE2", "FORGETEST"]
    assert clients[0].entered[0] == ("1", "Zweitest") and clients[1].entered[0] == ("1", "Forgechar")
    for result in results:
        expected = "Zweitest" if result["lane"]["index"] == 2 else "Forgechar"
        assert result["lane"]["character"] == expected and result["plan"]["character"] == expected
        assert result["plan"]["checks"][0]["value"] in (f"{expected} is here", "Forgechar is here")
    log = (tmp_path / ".forge-runs" / "run-log.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(log) == 4 and all(json.loads(line)["status"] == "passed" for line in log)


def test_more_lanes_than_configured_are_refused_before_anything_starts(tmp_path):
    from addon_forge.browser_session import run_browser_lanes
    cfg, paths = _plans(tmp_path, 2)
    with pytest.raises(ValueError, match="lanes"):
        run_browser_lanes(cfg, paths, lanes=2, approve=True, credentials=_credentials,
                          checkout=lambda _: "c0ffee", client_factory=lambda **_: pytest.fail("started"))


def test_one_lane_is_a_plain_batch(tmp_path):
    from addon_forge.browser_session import run_browser_lanes
    cfg, paths = _plans(tmp_path, 2)
    FakeClient.instances.clear()
    results = run_browser_lanes(cfg, paths, lanes=1, approve=True, credentials=_credentials,
                                checkout=lambda _: "c0ffee", client_factory=lambda **kw: LaneClient(**kw))
    assert len(FakeClient.instances) == 1 and all(r["lane"]["index"] == 1 for r in results)


def test_the_cli_refuses_lanes_that_are_not_configured(tmp_path, capsys):
    from addon_forge.cli import main
    cfg, paths = _plans(tmp_path, 2)
    toml = tmp_path / "forge.toml"
    toml.write_text("[client]\nwow_dir = \"" + (tmp_path / "wow").as_posix() + "\"\n")
    code = main(["--config", str(toml), "agent", "session", *map(str, paths), "--lanes", "2"])
    assert code != 0
    assert "[browser] lanes" in capsys.readouterr().err


def test_there_are_slots_for_39_extra_lanes_with_names_that_follow_from_the_lane():
    """FR-16.22: every plan that can move could run as its own player."""
    from addon_forge.local_account import CHARACTER_PATTERN, lane_character
    from addon_forge.vault import LANE_SLOTS, SLOTS
    assert LANE_SLOTS[0] == "lane2" and LANE_SLOTS[-1] == "lane40" and len(LANE_SLOTS) == 39
    assert set(LANE_SLOTS) <= set(SLOTS)
    names = [lane_character(k) for k in range(2, 41)]
    assert names[:2] == ["Laneaa", "Laneab"] and len(set(names)) == 39
    assert all(CHARACTER_PATTERN.fullmatch(name) for name in names)
    with pytest.raises(ValueError):
        lane_character(41)


def test_create_lanes_creates_only_the_missing_lanes_and_names_the_config_line(tmp_path):
    from types import SimpleNamespace
    from addon_forge.local_account import create_lanes
    made = []

    def create(cfg, account, character, *, slot):
        made.append((account, character, slot))
        return character
    cfg = SimpleNamespace(realm_dir=tmp_path, wow_dir=tmp_path)
    lanes = create_lanes(cfg, 3, has=lambda slot: slot == "lane3", create=create)
    assert made == [("FORGELANE2", "Laneaa", "lane2"), ("FORGELANE4", "Laneac", "lane4")]
    assert lanes == [("lane2", "Laneaa"), ("lane3", "Laneab"), ("lane4", "Laneac")]
    for bad in (0, 40):
        with pytest.raises(ValueError, match="1-39"):
            create_lanes(cfg, bad, has=lambda slot: False, create=create)


def test_the_cli_creates_lanes_and_prints_the_config_line(tmp_path, monkeypatch, capsys):
    from addon_forge import cli, local_account
    monkeypatch.setattr(local_account, "create_lanes",
                        lambda cfg, count: [("lane2", "Laneaa"), ("lane3", "Laneab")][:count])
    toml = tmp_path / "forge.toml"
    toml.write_text("[client]\nwow_dir = \"" + (tmp_path / "wow").as_posix() + "\"\n")
    assert cli.main(["--config", str(toml), "local-realm", "create-lanes", "--count", "2"]) == 0
    assert 'lanes = ["lane2:Laneaa", "lane3:Laneab"]' in capsys.readouterr().out


def test_each_lanes_fixture_gets_its_lane_and_its_own_evidence_folder(tmp_path, monkeypatch):
    """Found live 2026-12-02 (runs 71d498015e64, bed0b0854796): both lanes wrote one loot-fixture.log
    and killed their creature at the same spot."""
    from contextlib import contextmanager
    from addon_forge import browser_session, loot_scenario
    from addon_forge.browser_session import run_browser_lanes
    seen = []

    @contextmanager
    def fixture(cfg, *, character, output, lane=1, **_):
        seen.append({"character": character, "output": output, "lane": lane})
        yield {"item": 20513}
    monkeypatch.setattr(loot_scenario, "master_loot_fixture", fixture)
    monkeypatch.setattr(browser_session, "evaluate", lambda plan, report, slot: {"status": "passed", "checks": []})
    cfg, first = _plan(tmp_path, fixtures=["master_loot"],
                       checks=[{"type": "chat_contains", "value": "{character} is here"}])
    second = tmp_path / "ForgeExample-2-acceptance.json"
    second.write_text(first.read_text())
    cfg = Config(**{**cfg.__dict__, "browser_lanes": (("lane2", "Zweitest"),)})
    FakeClient.instances.clear()
    results = run_browser_lanes(cfg, [first, second], lanes=2, approve=True, credentials=_credentials,
                                checkout=lambda _: "c0ffee", client_factory=lambda **kw: LaneClient(**kw))
    assert [r["status"] for r in results] == ["passed", "passed"]
    by_lane = {s["lane"]: s for s in seen}
    assert by_lane[1]["character"] == "Forgechar" and by_lane[2]["character"] == "Zweitest"
    outputs = {r["lane"]["index"]: r["run_id"] for r in results}
    for lane, run_id in outputs.items():
        assert by_lane[lane]["output"] == tmp_path / ".forge-runs" / run_id
        assert by_lane[lane]["output"].is_dir()


def test_bot_names_the_lanes_fixture_bot_and_needs_master_loot(tmp_path):
    """FR-16.20 {bot}: found 2026-12-02 (run 5e058a420ae6), a plan that wrote Flo failed in lane 2.
    The same table is in agent_scenarios/lane_spot_test.go, so Forge and the Go fixture agree."""
    from addon_forge.scenario_plan import bot_name_start
    assert {lane: bot_name_start(lane) for lane in (0, 1, 2, 3, 27, 28, 40)} == {
        0: "Flo", 1: "Flo", 2: "Faa", 3: "Fab", 27: "Faz", 28: "Fba", 40: "Fbm"}
    loot = {**BASE, "fixtures": ["master_loot"], "checks": [{"type": "chat_contains", "value": "geht an {bot}"}]}
    assert validate_plan(loot)["checks"][0]["value"] == "geht an Flo"
    assert validate_plan(loot, lane=2)["checks"][0]["value"] == "geht an Faa"
    with pytest.raises(ValueError, match="master_loot"):
        validate_plan({**loot, "fixtures": []})
    path = tmp_path / "p.json"
    path.write_text(json.dumps(loot))
    assert load_plan(path, character="Laneaa", lane=2)["checks"][0]["value"] == "geht an Faa"


def test_no_example_plan_writes_the_bots_name():
    from pathlib import Path
    for plan in (Path(__file__).parents[1] / "examples").glob("*.json"):
        assert "Flo" not in plan.read_text(encoding="utf-8"), f"{plan.name}: write {{bot}}"
