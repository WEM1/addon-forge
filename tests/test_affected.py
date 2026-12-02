"""FR-16.18: list the acceptance plans a change affects, with reasons, without starting anything."""
import json
import shutil
import subprocess
from pathlib import Path

from addon_forge.affected import affected

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "ForgeExample"


def _git(repo, *args):
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


def _plan(folder, name, addon, companions=(), covers=None):
    check = {"type": "player_in_world", "value": True, **({"covers": covers} if covers else {})}
    body = {"version": 1, "addon": addon, "character": "Forgechar", "peers": 0, "checks": [check],
            **({"companions": list(companions)} if companions else {})}
    (folder / name).write_text(json.dumps(body, indent=2))


def _repo(tmp_path):
    repo = tmp_path / "repo"
    plans = repo / "examples"
    plans.mkdir(parents=True)
    for addon in ("AddonOne", "AddonTwo"):
        shutil.copytree(EXAMPLE, plans / addon)
        (plans / addon / "ForgeExample.toc").rename(plans / addon / f"{addon}.toc")
    _plan(plans, "AddonOne-acceptance.json", "AddonOne", covers=["FR-A-001"])
    _plan(plans, "AddonOne-rules-acceptance.json", "AddonOne", covers=["FR-A-002"])
    _plan(plans, "AddonTwo-acceptance.json", "AddonTwo", companions=["AddonOne"])
    _plan(plans, "AddonTwo-alone-acceptance.json", "AddonTwo")
    (plans / "notes.json").write_text('{"not": "a plan"}')
    (repo / "src" / "addon_forge").mkdir(parents=True)
    (repo / "src" / "addon_forge" / "plan_steps.py").write_text("# steps\n")
    (repo / "docs").mkdir()
    (repo / "docs" / "guide.md").write_text("guide\n")
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "-c", "user.email=t@t", "-c", "user.name=t", "add", "-A")
    _git(repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "base")
    return repo, plans


def _names(result):
    return {Path(p["plan"]).name: p["reasons"] for p in result["plans"]}


def test_an_addon_change_affects_its_plans_and_the_plans_that_use_it_as_a_companion(tmp_path):
    repo, plans = _repo(tmp_path)
    (plans / "AddonOne" / "ForgeExample.lua").write_text("-- changed\n")
    found = _names(affected(repo, since="HEAD", plans_dir=plans))
    assert set(found) == {"AddonOne-acceptance.json", "AddonOne-rules-acceptance.json", "AddonTwo-acceptance.json"}
    assert found["AddonTwo-acceptance.json"] == ["companion AddonOne changed: examples/AddonOne/ForgeExample.lua"]


def test_spec_files_docs_and_unrelated_files_affect_no_plan(tmp_path):
    repo, plans = _repo(tmp_path)
    (plans / "AddonOne" / "tests" / "layout.spec.lua").write_text("-- new spec\n")
    (repo / "docs" / "guide.md").write_text("changed\n")
    (plans / "AddonOne" / "README.md").write_text("docs\n")
    (plans / "AddonOne" / "LICENSE").write_text("GPL\n")
    assert affected(repo, since="HEAD", plans_dir=plans)["plans"] == []


def test_a_changed_plan_and_the_live_path_are_found_and_covers_narrows(tmp_path):
    repo, plans = _repo(tmp_path)
    _plan(plans, "AddonTwo-alone-acceptance.json", "AddonTwo", covers=["FR-B-009"])
    found = _names(affected(repo, since="HEAD", plans_dir=plans))
    assert found == {"AddonTwo-alone-acceptance.json": ["plan changed"]}
    (repo / "src" / "addon_forge" / "plan_steps.py").write_text("# steps v2\n")
    everything = affected(repo, since="HEAD", plans_dir=plans)
    assert len(everything["plans"]) == 4
    assert all("live path changed: src/addon_forge/plan_steps.py" in p["reasons"] for p in everything["plans"])
    narrowed = _names(affected(repo, since="HEAD", plans_dir=plans, covers=["FR-A-002"]))
    assert set(narrowed) == {"AddonOne-rules-acceptance.json"}


def test_committed_and_untracked_changes_since_a_ref_both_count(tmp_path):
    repo, plans = _repo(tmp_path)
    _git(repo, "checkout", "-q", "-b", "work")
    (plans / "AddonTwo" / "ForgeExample.lua").write_text("-- committed\n")
    _git(repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qam", "change")
    (plans / "AddonOne" / "New.lua").write_text("-- untracked\n")
    found = _names(affected(repo, since="main", plans_dir=plans))
    assert set(found) == {"AddonOne-acceptance.json", "AddonOne-rules-acceptance.json",
                          "AddonTwo-acceptance.json", "AddonTwo-alone-acceptance.json"}
