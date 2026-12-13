"""FR-6.17 (issue #174): counter-check a plan against an older commit, without a browser."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from addon_forge.config import Config
from addon_forge.counter_check import counter_check

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "ForgeExample"


def git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True).stdout


def _repo(tmp_path):
    """An addon repository laid out for players (FR-14.7): the addon on top, the plan in forge/.
    The first commit is the old code, the second the fix."""
    repo = tmp_path / "addons"
    shutil.copytree(EXAMPLE, repo / "ForgeExample", ignore=shutil.ignore_patterns(".forge-runs"))
    (repo / "forge").mkdir()
    plan = repo / "forge" / "ForgeExample-acceptance.json"
    plan.write_text(json.dumps({"version": 1, "addon": "ForgeExample", "character": "Forgechar", "peers": 0,
                                "checks": [{"type": "player_in_world", "value": True}]}))
    (repo / ".gitignore").write_text(".forge-runs/\n")
    core = repo / "ForgeExample" / "marker.txt"
    core.write_text("old")
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "forge@example.invalid")
    git(repo, "config", "user.name", "Forge test")
    git(repo, "config", "core.autocrlf", "false")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "old")
    old = git(repo, "rev-parse", "HEAD").strip()
    core.write_text("fixed")
    git(repo, "commit", "-q", "-am", "fix")
    cfg = Config(wow_dir=tmp_path / "wow", automation_backend="browser", browser_client_dir=tmp_path / "wotlk-client")
    return cfg, repo, plan, old


def _state(repo):
    return git(repo, "status", "--porcelain", "--untracked-files=all"), git(repo, "rev-parse", "HEAD"), \
        git(repo, "diff", "--cached")


class Runs:
    """Stands in for the live session: answers with the given outcomes and records what it ran on."""

    def __init__(self, *statuses):
        self.statuses, self.calls = list(statuses), []

    def __call__(self, cfg, plan_path, *, approve, entry, offline_gate=True):
        marker = (plan_path.parent.parent / "ForgeExample" / "marker.txt").read_text()
        self.calls.append({"plan": plan_path, "marker": marker, "offline_gate": offline_gate, "approve": approve})
        status = self.statuses.pop(0)
        evidence = plan_path.parent.parent / ".forge-runs"
        evidence.mkdir(exist_ok=True)
        (evidence / f"run{len(self.calls)}.json").write_text("{}")
        return {"status": status, "run_id": f"run{len(self.calls)}", "evidence_dir": str(evidence)}


def test_a_plan_that_fails_on_the_old_code_catches_the_change(tmp_path):
    """AC-01, AC-04: the REF run gets the old addon and the current plan, no offline gate, and the tree stays."""
    cfg, repo, plan, old = _repo(tmp_path)
    before = _state(repo)
    runs = Runs("passed", "failed")
    result = counter_check(cfg, plan, old[:7], approve=True, run=runs)
    assert result["counter_check"] == "failed_as_expected"
    assert result["status"] == "passed" and result["run_id"] == "run1"
    assert result["against"]["commit"] == old and result["against"]["ref"] == old[:7]
    assert result["against"]["result"]["run_id"] == "run2" and result["against"]["result"]["status"] == "failed"
    current, against = runs.calls
    assert current["plan"] == plan and current["marker"] == "fixed" and current["offline_gate"] is True
    assert against["marker"] == "old" and against["offline_gate"] is False and against["approve"] is True
    assert against["plan"].read_text() == plan.read_text()          # the current plan, not REF's
    tree = against["plan"].parent.parent
    assert tree.is_relative_to(repo / ".forge-runs" / "against")
    assert not (tree / "ForgeExample").exists()                      # the old sources are gone again
    assert (tree / ".forge-runs" / "run2.json").is_file()            # its evidence stays
    assert _state(repo) == before


def test_a_plan_that_passes_on_the_old_code_is_vacuous(tmp_path):
    """AC-02"""
    cfg, repo, plan, old = _repo(tmp_path)
    result = counter_check(cfg, plan, old, approve=True, run=Runs("passed", "passed"))
    assert result["counter_check"] == "vacuous"


def test_an_infrastructure_error_or_a_failing_current_run_is_inconclusive(tmp_path):
    cfg, repo, plan, old = _repo(tmp_path)
    assert counter_check(cfg, plan, old, approve=True,
                         run=Runs("passed", "infrastructure_error"))["counter_check"] == "inconclusive"
    runs = Runs("failed")
    result = counter_check(cfg, plan, old, approve=True, run=runs)
    assert result["counter_check"] == "inconclusive" and len(runs.calls) == 1   # REF never ran
    assert "did not pass" in result["against"]["reason"]


def test_an_unknown_ref_or_a_missing_addon_starts_nothing(tmp_path):
    """AC-03"""
    cfg, repo, plan, old = _repo(tmp_path)
    runs = Runs()
    with pytest.raises(ValueError, match="no-such-ref"):
        counter_check(cfg, plan, "no-such-ref", approve=True, run=runs)
    with pytest.raises(ValueError):
        counter_check(cfg, plan, "--output=x", approve=True, run=runs)
    (repo / "Companion").mkdir()
    (repo / "Companion" / "Companion.toc").write_text("## Interface: 30300\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "companion")
    data = json.loads(plan.read_text())
    plan.write_text(json.dumps({**data, "companions": ["Companion"]}))
    with pytest.raises(ValueError, match="Companion"):
        counter_check(cfg, plan, old, approve=True, run=runs)
    assert runs.calls == []


def test_without_approval_it_only_previews(tmp_path):
    cfg, repo, plan, old = _repo(tmp_path)
    before = _state(repo)
    seen = []

    def preview(cfg, plan_path, *, approve, entry, offline_gate=True):
        seen.append(approve)
        return {"status": "plan_only", "operations": ["x"]}
    result = counter_check(cfg, plan, "HEAD~1", approve=False, run=preview)
    assert result["status"] == "plan_only" and seen == [False]
    assert result["against"]["commit"] == old and "counter_check" not in result
    assert any(old[:12] in op for op in result["operations"])
    assert _state(repo) == before and not (repo / ".forge-runs").exists()


def test_the_cli_refuses_against_with_several_plans_or_lanes(tmp_path, capsys):
    from addon_forge.cli import main
    cfg, repo, plan, old = _repo(tmp_path)
    assert main(["agent", "session", str(plan), str(plan), "--against", old]) != 0
    assert main(["agent", "session", str(plan), "--lanes", "2", "--against", old]) != 0
    assert "--against" in capsys.readouterr().err
