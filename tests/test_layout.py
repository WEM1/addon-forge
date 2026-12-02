"""FR-14.7: an addon repository keeps its addon folders on top and Forge's files in forge/."""
import json
from pathlib import Path

import pytest

from addon_forge import layout

EXAMPLE_PLAN = Path(__file__).resolve().parents[1] / "examples" / "forge-example-scenario.json"


def _repo(tmp_path):
    """wow-addons as decided 2026-12-02: addon folders on top, plans and requirements in forge/."""
    repo = tmp_path / "wow-addons"
    for name in ("RaidLedger", "RaidWishlist"):
        (repo / name / "tests").mkdir(parents=True)
        (repo / name / f"{name}.toc").write_text("## Interface: 30300\nCore.lua\n")
    (repo / "forge").mkdir()
    for name, addon in (("RaidLedger-acceptance.json", "RaidLedger"), ("RaidWishlist-acceptance.json", "RaidWishlist"),
                        ("RaidLedger-pass-acceptance.json", "RaidLedger")):
        plan = json.loads(EXAMPLE_PLAN.read_text(encoding="utf-8"))
        plan["addon"] = addon
        (repo / "forge" / name).write_text(json.dumps(plan))
    (repo / "forge" / "RaidLedger-requirements.md").write_text("# RaidLedger\n")
    return repo


def test_a_plan_in_forge_names_addons_in_the_repository(tmp_path):
    repo = _repo(tmp_path)
    assert layout.addon_root(repo / "forge" / "RaidLedger-acceptance.json") == repo.resolve()
    beside = tmp_path / "examples" / "X-acceptance.json"
    beside.parent.mkdir()
    assert layout.addon_root(beside) == beside.parent.resolve(), "other plans keep their own folder"


def test_plans_and_requirements_are_found_in_forge(tmp_path):
    from addon_forge import release, requirements
    repo = _repo(tmp_path)
    plans = [p.name for p in release.addon_plans(repo / "RaidLedger")]
    assert plans == ["RaidLedger-acceptance.json", "RaidLedger-pass-acceptance.json"]
    assert requirements.file_of(repo / "RaidLedger") == repo / "forge" / "RaidLedger-requirements.md"
    assert requirements.file_of(repo / "RaidWishlist") == repo / "forge" / "RaidWishlist-requirements.md", \
        "a new requirements file goes where the addon's plans are"


def test_a_plan_cannot_reach_outside_its_repository(tmp_path):
    from addon_forge.browser_session import _addons
    repo = _repo(tmp_path)
    plan = repo / "forge" / "RaidLedger-acceptance.json"
    assert _addons({"addon": "RaidLedger", "companions": ["RaidWishlist"]}, plan) == [
        (repo / "RaidLedger").resolve(), (repo / "RaidWishlist").resolve()]
    (tmp_path / "Elsewhere").mkdir()
    with pytest.raises(ValueError, match="not found"):
        _addons({"addon": "../Elsewhere"}, plan)
    with pytest.raises(ValueError, match="not found"):
        _addons({"addon": "forge"}, plan)


def test_forge_test_finds_an_addon_in_the_current_folder(tmp_path, monkeypatch):
    from addon_forge import workbench
    repo = _repo(tmp_path)
    monkeypatch.chdir(repo)
    assert workbench.resolve_addon("RaidLedger") == Path("RaidLedger")
    assert [p.name for p in workbench.find_addons()] == ["RaidLedger", "RaidWishlist"]
    assert [p["plan"] for p in workbench.plans_of(Path("RaidLedger"))] == [
        "RaidLedger-acceptance.json", "RaidLedger-pass-acceptance.json"]


def test_affected_reads_a_forge_plans_addon_from_the_repository(tmp_path, monkeypatch):
    from addon_forge import affected
    repo = _repo(tmp_path)
    monkeypatch.setattr(affected, "changed_files", lambda repo, since: ["RaidLedger/Core.lua"])
    found = affected.affected(repo, since="HEAD")
    assert sorted(Path(p["plan"]).name for p in found["plans"]) == [
        "RaidLedger-acceptance.json", "RaidLedger-pass-acceptance.json"]
