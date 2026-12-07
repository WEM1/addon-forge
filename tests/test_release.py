"""forge release (FR-15): live plans gate a tag on the tested wow-addons commit and a website
bundle sync on its own branch; nothing is pushed."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from addon_forge.config import Config
from addon_forge import release

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")

PLAN = {"version": 1, "character": "Test", "peers": 0, "checks": [{"type": "no_lua_errors", "value": True}]}
DEMO_TOC = "## Interface: 30300\n## Title: Demo\n## Version: {}\nCore.lua\n"


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout.strip()


def make_addon(root: Path, version="2.0.0"):
    """An addon folder with its plans beside it (the layout outside wow-addons)."""
    addon = root / "Demo"
    (addon / "tests").mkdir(parents=True)
    (addon / "Demo.toc").write_text(DEMO_TOC.format(version), encoding="utf-8")
    (addon / "Core.lua").write_text("DemoDB = DemoDB or {}\n", encoding="utf-8")
    (addon / "README.md").write_text("# Demo\n", encoding="utf-8")
    (addon / "tests" / "demo.spec.lua").write_text('test("x", function() end)\n', encoding="utf-8")
    for name, owner in (("Demo-acceptance.json", "Demo"), ("Other-acceptance.json", "Other")):
        (root / name).write_text(json.dumps({**PLAN, "addon": owner}), encoding="utf-8")
    return addon


def make_repo(tmp: Path, name: str, files: dict[str, str]) -> Path:
    """A clone whose origin/main holds `files` (the GitHub repository)."""
    origin = tmp / f"{name}-origin.git"
    seed = tmp / f"{name}-seed"
    subprocess.run(["git", "init", "-q", "-b", "main", str(seed)], check=True)
    git(seed, "config", "core.autocrlf", "false")
    git(seed, "config", "user.email", "t@example.com")
    git(seed, "config", "user.name", "T")
    for path, text in files.items():
        (seed / path).parent.mkdir(parents=True, exist_ok=True)
        (seed / path).write_text(text, encoding="utf-8", newline="\n")   # stored with LF, as on GitHub
    git(seed, "add", "-A")
    git(seed, "commit", "-q", "-m", "seed")
    subprocess.run(["git", "clone", "-q", "--bare", str(seed), str(origin)], check=True)
    clone = tmp / name
    subprocess.run(["git", "clone", "-q", "-c", "core.autocrlf=false", str(origin), str(clone)], check=True)
    git(clone, "config", "user.email", "t@example.com")
    git(clone, "config", "user.name", "T")
    return clone


# wow-addons main: the development state of every addon, plans and requirements in forge/ (FR-14.7).
WOW_ADDONS = {
    ".gitignore": ".forge-runs/\n",
    "Demo/Demo.toc": DEMO_TOC.format("2.0.0"), "Demo/Core.lua": "DemoDB = DemoDB or {}\n",
    "Demo/README.md": "# Demo\n", "Demo/tests/demo.spec.lua": 'test("x", function() end)\n',
    "Other/Other.toc": "## Interface: 30300\n## Version: 1.5.0\nOther.lua\n", "Other/Other.lua": "-- unreleased\n",
    "forge/Demo-acceptance.json": json.dumps({**PLAN, "addon": "Demo"}),
    "forge/Demo-two-acceptance.json": json.dumps({**PLAN, "addon": "Demo"}),
    "forge/Other-acceptance.json": json.dumps({**PLAN, "addon": "Other"}),
}
# The website's bundle: what players download today.
WEBSITE = {
    "internal/addons/bundle/Demo/Demo.toc": "## Version: 1.0.0\n",
    "internal/addons/bundle/Other/Other.toc": "## Interface: 30300\n## Version: 1.4.0\nOther.lua\n",
    "internal/addons/bundle/Other/Other.lua": "-- released\n",
    "web/src/pages/Addons.tsx": "// Demo addon page\n", "web/src/release.ts": "// changelog: Demo 1.0.0\n",
    "README.md": "# site\n"}


class Sessions:
    def __init__(self, statuses=None, change=None):
        self.statuses, self.change, self.ran = statuses or {}, change, []

    def __call__(self, cfg, plan, approve=False):
        assert approve is True
        self.ran.append(plan.name)
        if self.change:
            self.change(len(self.ran))
        status = self.statuses.get(plan.name, "passed")
        # The shape agent_session.run_session returns: run IDs live in the bridge test result.
        checks = [{"type": "chat_contains", "value": "x", "passed": status == "passed"}]
        return {"status": status, "plan_result": {"status": status, "test": {"run_id": f"run{len(self.ran)}"},
                                                  "independent": {"status": status, "checks": checks}}}


def website_sync(calls):
    """Like cmd/sync-addons: every addon in the tree is copied into the bundle."""
    def sync(website_tree: Path, addons_tree: Path):
        calls.append({str(p.relative_to(addons_tree).as_posix()): p.read_bytes()
                      for p in addons_tree.rglob("*") if p.is_file()})
        for folder in addons_tree.iterdir():
            bundle = website_tree / "internal" / "addons" / "bundle" / folder.name
            shutil.rmtree(bundle, ignore_errors=True)
            bundle.mkdir(parents=True)
            for source in folder.iterdir():
                if source.name != "README.md":
                    shutil.copy(source, bundle / source.name)
        return "Demo: 1.0.0 -> 2.0.0 (2 files)"
    return sync


def cfg(tmp, addons=None, website=None):
    return Config(wow_dir=tmp / "WoW", release_addons_repo=addons, release_website_repo=website)


def setup(tmp_path, with_website=True):
    addons = make_repo(tmp_path, "wow-addons", WOW_ADDONS)
    (addons / ".forge-runs").mkdir()
    (addons / ".forge-runs" / "old.json").write_text('{"status": "passed"}', encoding="utf-8")
    website = make_repo(tmp_path, "raid-website", WEBSITE) if with_website else None
    return addons / "Demo", addons, website


def tags(repo):
    return git(repo, "tag", "--list").split()


def test_plans_of_an_addon_are_the_plan_files_beside_it_that_name_it(tmp_path):
    assert [p.name for p in release.addon_plans(make_addon(tmp_path))] == ["Demo-acceptance.json"]
    addon, _, _ = setup(tmp_path / "repo", with_website=False)
    assert [p.name for p in release.addon_plans(addon)] == ["Demo-acceptance.json", "Demo-two-acceptance.json"]


def test_released_files_are_the_toc_its_files_and_the_readme(tmp_path):
    addon = make_addon(tmp_path)
    assert release.release_files(addon) == ["Core.lua", "Demo.toc", "README.md"]


def test_a_license_file_is_released_with_the_addon(tmp_path):
    # FR-15.1: a GPL addon's license text travels with every released copy.
    addon = make_addon(tmp_path)
    (addon / "LICENSE").write_text("GPL-2.0-only", encoding="utf-8")
    assert release.release_files(addon) == ["Core.lua", "Demo.toc", "LICENSE", "README.md"]


def test_preview_changes_nothing_and_starts_no_client(tmp_path):
    addon, addons, website = setup(tmp_path)
    sessions = Sessions()
    before = git(addons, "branch", "-a"), git(website, "branch", "-a"), tags(addons)
    result = release.release(cfg(tmp_path, addons, website), addon, session=sessions, sync=website_sync([]))
    assert result["status"] == "plan_only"
    assert result["version"] == "2.0.0" and result["tag"] == "Demo-2.0.0"
    assert result["plans"] == ["Demo-acceptance.json", "Demo-two-acceptance.json"]
    assert result["files"] == ["Core.lua", "Demo.toc", "README.md"]
    assert result["branches"] == {"raid-website": "addons/Demo-2.0.0"}
    assert result["already_tagged"] is False
    assert sessions.ran == []
    assert (git(addons, "branch", "-a"), git(website, "branch", "-a"), tags(addons)) == before


def test_every_plan_passes_then_the_commit_gets_a_tag(tmp_path):
    addon, addons, website = setup(tmp_path)
    head = git(addons, "rev-parse", "HEAD")
    sessions, calls = Sessions(), []
    result = release.release(cfg(tmp_path, addons, website), addon, approve=True, session=sessions,
                             sync=website_sync(calls))
    assert result["status"] == "released", result
    assert sessions.ran == ["Demo-acceptance.json", "Demo-two-acceptance.json"]
    assert [p["run_id"] for p in result["plan_results"]] == ["run1", "run2"]
    # wow-addons: an annotated tag on exactly the tested commit, with the run IDs.
    assert result["commit"] == head
    assert git(addons, "rev-parse", "Demo-2.0.0^{commit}") == head
    assert git(addons, "cat-file", "-t", "Demo-2.0.0") == "tag"
    message = git(addons, "tag", "-l", "--format=%(contents)", "Demo-2.0.0")
    assert "run1" in message and "run2" in message
    assert git(addons, "branch", "--show-current") == "main"            # the user's checkout is untouched
    assert git(addons, "rev-parse", "HEAD") == head
    assert git(addons, "status", "--porcelain") == ""
    # raid-website: the website's own sync ran, on its own branch.
    assert len(calls) == 1
    assert "Version: 2.0.0" in git(website, "show", "addons/Demo-2.0.0:internal/addons/bundle/Demo/Demo.toc")
    assert "Demo-2.0.0" in git(website, "log", "-1", "--format=%b", "addons/Demo-2.0.0")
    assert git(website, "branch", "--show-current") == "main"
    assert git(website, "worktree", "list").count("\n") == 0            # Forge's worktree is gone again
    assert result["website_files_to_review"] == ["web/src/pages/Addons.tsx", "web/src/release.ts"]
    # Nothing was pushed.
    assert git(addons, "ls-remote", "--tags", "origin") == ""
    assert "addons/Demo-2.0.0" not in git(website, "ls-remote", "--heads", "origin")
    assert any("push origin Demo-2.0.0" in step for step in result["next_steps"])


def test_the_website_gets_only_this_addon_from_its_tag(tmp_path):
    # FR-15.5: Other 1.5.0 on wow-addons main is unreleased; the website keeps its 1.4.0.
    addon, addons, website = setup(tmp_path)
    calls = []
    result = release.release(cfg(tmp_path, addons, website), addon, approve=True, session=Sessions(),
                             sync=website_sync(calls))
    assert result["status"] == "released", result
    tree = calls[0]
    assert sorted(tree) == ["Demo/Core.lua", "Demo/Demo.toc", "Demo/README.md",
                            "Other/Other.lua", "Other/Other.toc"]     # no tests/, forge/ or .forge-runs/
    assert b"1.4.0" in tree["Other/Other.toc"] and tree["Other/Other.lua"] == b"-- released\n"
    changed = git(website, "diff", "--name-only", "origin/main", "addons/Demo-2.0.0").split()
    assert changed == ["internal/addons/bundle/Demo/Core.lua", "internal/addons/bundle/Demo/Demo.toc"]


def test_an_addon_outside_wow_addons_is_refused(tmp_path):
    _, addons, _ = setup(tmp_path, with_website=False)
    outside = make_addon(tmp_path / "examples")
    with pytest.raises(ValueError, match="not in the wow-addons checkout"):
        release.release(cfg(tmp_path, addons), outside, approve=True, session=Sessions())


def test_uncommitted_changes_are_refused_before_any_run(tmp_path):
    addon, addons, _ = setup(tmp_path, with_website=False)
    sessions = Sessions()
    (addon / "Core.lua").write_text("-- not committed\n", encoding="utf-8")
    result = release.release(cfg(tmp_path, addons), addon, approve=True, session=sessions)
    assert result["status"] == "refused" and "Demo/Core.lua" in result["error"]
    git(addons, "checkout", "--", "Demo/Core.lua")
    # A new file the .toc loads but Git does not know.
    (addon / "Demo.toc").write_text(DEMO_TOC.format("2.0.0") + "New.lua\n", encoding="utf-8")
    (addon / "New.lua").write_text("-- new\n", encoding="utf-8")
    git(addons, "commit", "-q", "-am", "toc lists New.lua")
    result = release.release(cfg(tmp_path, addons), addon, approve=True, session=sessions)
    assert result["status"] == "refused" and "Demo/New.lua" in result["error"]
    assert sessions.ran == [] and tags(addons) == []


def test_an_already_released_version_is_refused_before_any_run(tmp_path):
    addon, addons, _ = setup(tmp_path, with_website=False)
    sessions = Sessions()
    git(addons, "tag", "Demo-2.0.0")                                     # tagged in the checkout
    result = release.release(cfg(tmp_path, addons), addon, approve=True, session=sessions)
    assert result["status"] == "refused" and "Demo-2.0.0" in result["error"]
    git(addons, "push", "-q", "origin", "Demo-2.0.0")
    git(addons, "tag", "-d", "Demo-2.0.0")                               # only on origin
    assert release.release(cfg(tmp_path, addons), addon)["already_tagged"] is False   # preview: last fetch
    result = release.release(cfg(tmp_path, addons), addon, approve=True, session=sessions)
    assert result["status"] == "refused" and "Demo-2.0.0" in result["error"]
    assert sessions.ran == []


def test_a_failing_plan_stops_the_release_and_is_named(tmp_path):
    addon, addons, website = setup(tmp_path)
    sessions = Sessions({"Demo-two-acceptance.json": "failed"})
    result = release.release(cfg(tmp_path, addons, website), addon, approve=True, session=sessions,
                             sync=website_sync([]))
    assert result["status"] == "failed"
    assert result["failed_plans"] == ["Demo-two-acceptance.json"]
    failed = result["plan_results"][1]
    assert failed["run_id"] == "run2"
    assert failed["failed_checks"] == [{"type": "chat_contains", "value": "x", "passed": False}]
    assert tags(addons) == []
    assert "addons/Demo-2.0.0" not in git(website, "branch", "-a")


def test_an_infrastructure_error_counts_as_not_passed(tmp_path):
    addon, addons, _ = setup(tmp_path, with_website=False)
    result = release.release(cfg(tmp_path, addons), addon, approve=True,
                             session=Sessions({"Demo-acceptance.json": "infrastructure_error"}))
    assert result["status"] == "failed"
    assert result["failed_plans"] == ["Demo-acceptance.json"]
    assert tags(addons) == []


def test_a_file_changed_during_the_runs_stops_the_release(tmp_path):
    addon, addons, _ = setup(tmp_path, with_website=False)
    def edit(run):
        if run == 2:
            (addon / "Core.lua").write_text("-- changed after the first run\n", encoding="utf-8")
    result = release.release(cfg(tmp_path, addons), addon, approve=True, session=Sessions(change=edit))
    assert result["status"] == "refused" and "changed" in result["error"]
    assert tags(addons) == []
    # The same files, but another commit: the tag would name a commit no plan ran on.
    git(addons, "checkout", "--", "Demo/Core.lua")
    def commit(run):
        if run == 2:
            (addons / "Other" / "Other.lua").write_text("-- moved on\n", encoding="utf-8")
            git(addons, "commit", "-q", "-am", "another addon moved on")
    result = release.release(cfg(tmp_path, addons), addon, approve=True, session=Sessions(change=commit))
    assert result["status"] == "refused" and "changed" in result["error"]
    assert tags(addons) == []


def test_old_result_files_are_never_a_pass(tmp_path):
    addon, addons, _ = setup(tmp_path, with_website=False)
    sessions = Sessions()
    release.release(cfg(tmp_path, addons), addon, approve=True, session=sessions)
    assert sessions.ran == ["Demo-acceptance.json", "Demo-two-acceptance.json"]   # .forge-runs/old.json ignored


def test_release_needs_the_addons_repository_and_a_valid_addon(tmp_path):
    addon, addons, _ = setup(tmp_path, with_website=False)
    with pytest.raises(ValueError, match="addons_repo"):
        release.release(cfg(tmp_path), addon, session=Sessions())
    (addon / "Core.lua").write_text("local x = = 1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="forge check"):
        release.release(cfg(tmp_path, addons), addon, session=Sessions())


def test_an_existing_website_branch_is_refused(tmp_path):
    addon, addons, website = setup(tmp_path)
    git(website, "branch", "addons/Demo-2.0.0")
    sessions = Sessions()
    result = release.release(cfg(tmp_path, addons, website), addon, approve=True, session=sessions,
                             sync=website_sync([]))
    assert result["status"] == "refused" and "addons/Demo-2.0.0" in result["error"]
    assert sessions.ran == []


def test_config_reads_the_release_section(tmp_path):
    from addon_forge.config import load_config
    toml = tmp_path / "forge.local.toml"
    toml.write_text('[client]\nwow_dir = "W"\n[release]\naddons_repo = "A"\nwebsite_repo = "B"\n', encoding="utf-8")
    loaded = load_config(toml)
    assert loaded.release_addons_repo.name == "A"
    assert loaded.release_website_repo.name == "B"


def test_cli_previews_a_release(tmp_path, capsys):
    from addon_forge.cli import main
    addon, addons, _ = setup(tmp_path, with_website=False)
    toml = tmp_path / "forge.toml"
    toml.write_text(f'[client]\nwow_dir = "{(tmp_path / "WoW").as_posix()}"\n'
                    f'[release]\naddons_repo = "{addons.as_posix()}"\n', encoding="utf-8")
    assert main(["--config", str(toml), "release", str(addon)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "plan_only" and out["tag"] == "Demo-2.0.0" and out["already_tagged"] is False


def test_the_website_sync_may_change_only_the_released_addon(tmp_path):
    addon, addons, website = setup(tmp_path)
    def sync(site, tree):
        (site / "internal" / "addons" / "bundle" / "Other" / "Other.lua").write_text("-- other\n", encoding="utf-8")
        return "synced"
    with pytest.raises(RuntimeError, match="Other"):
        release.release(cfg(tmp_path, addons, website), addon, approve=True, session=Sessions(), sync=sync)
    assert tags(addons) == []                                            # no half release
    assert "addons/Demo-2.0.0" not in git(website, "branch", "-a")


def stored(repo, rev_path):
    """The bytes Git stores for `rev:path`, without any line-ending conversion."""
    return subprocess.run(["git", "-C", str(repo), "cat-file", "-p", rev_path], check=True,
                          capture_output=True).stdout


def test_released_files_carry_no_carriage_return(tmp_path):
    # FR-15.5: F:/wow-addons has core.autocrlf=true, so its working copy is CRLF while Git stores
    # LF (the RaidWishlist 2.3.0 release of 2026-10-26 stopped on that); the website gets LF.
    addon, addons, website = setup(tmp_path)
    git(addons, "config", "core.autocrlf", "true")
    for name in ("Demo.toc", "Core.lua", "README.md"):
        (addon / name).unlink()
    git(addons, "checkout", "--", "Demo")                                # Git writes them with CRLF
    assert b"\r\n" in (addon / "Core.lua").read_bytes()
    assert git(addons, "status", "--porcelain") == ""                 # still exactly the commit
    calls = []
    result = release.release(cfg(tmp_path, addons, website), addon, approve=True, session=Sessions(),
                             sync=website_sync(calls))
    assert result["status"] == "released", result
    assert [name for name, data in calls[0].items() if b"\r" in data] == []
    assert b"\r" not in stored(website, "addons/Demo-2.0.0:internal/addons/bundle/Demo/Core.lua")
    changed = git(website, "diff", "--name-only", "origin/main", "addons/Demo-2.0.0").split()
    assert changed == ["internal/addons/bundle/Demo/Core.lua", "internal/addons/bundle/Demo/Demo.toc"]


def test_the_release_stops_at_the_first_infrastructure_error(tmp_path):
    """FR-15.2: a broken client or realm would fail every later plan; a failed plan does not stop it."""
    addon, addons, _ = setup(tmp_path, with_website=False)
    sessions = Sessions({"Demo-acceptance.json": "infrastructure_error"})
    result = release.release(cfg(tmp_path, addons), addon, approve=True, session=sessions)
    assert result["status"] == "failed" and sessions.ran == ["Demo-acceptance.json"]
    assert result["not_run"] == ["Demo-two-acceptance.json"]
    sessions = Sessions({"Demo-acceptance.json": "failed"})
    result = release.release(cfg(tmp_path, addons), addon, approve=True, session=sessions)
    assert sessions.ran == ["Demo-acceptance.json", "Demo-two-acceptance.json"] and "not_run" not in result


# FR-15.7: --only-new-since REF runs only the plans covering requirements new or changed since REF.
REQS = """# Demo requirements

### FR-DM-001 - One
- **Status:** Implemented
- **Statement:** The first thing.

### FR-DM-002 - Two
- **Status:** Implemented
- **Statement:** The second thing.
"""


def covering(ids):
    checks = [{"type": "no_lua_errors", "value": True, **({"covers": ids} if ids else {})}]
    return json.dumps({**PLAN, "addon": "Demo", "checks": checks})


def setup_requirements(tmp_path, *, file_at_base=True):
    files = {**WOW_ADDONS,
             "Demo/tests/demo.spec.lua": 'test("FR-DM-001 FR-DM-002 x", function() end)\n',
             "forge/Demo-acceptance.json": covering(["FR-DM-001"]),
             "forge/Demo-two-acceptance.json": covering(["FR-DM-002"]),
             "forge/Demo-three-acceptance.json": covering(None)}
    if file_at_base:
        files["forge/Demo-requirements.md"] = REQS
    addons = make_repo(tmp_path, "wow-addons", files)
    base = git(addons, "rev-parse", "HEAD")
    text = REQS.replace("The second thing.", "The second thing, changed.")
    (addons / "forge" / "Demo-requirements.md").write_text(text, encoding="utf-8", newline="\n")
    git(addons, "add", "-A")
    git(addons, "commit", "-q", "-m", "change FR-DM-002")
    return addons / "Demo", addons, base


def test_only_new_runs_the_plans_covering_new_or_changed_requirements(tmp_path):
    addon, addons, base = setup_requirements(tmp_path)
    preview = release.release(cfg(tmp_path, addons), addon, only_new_since=base[:7], session=Sessions())
    assert preview["status"] == "plan_only"
    assert preview["plans"] == ["Demo-two-acceptance.json"]
    assert preview["only_new"] == {"since": base, "requirements": ["FR-DM-002"],
                                   "left_out": ["Demo-acceptance.json", "Demo-three-acceptance.json"]}
    sessions = Sessions()
    result = release.release(cfg(tmp_path, addons), addon, approve=True, only_new_since=base[:7], session=sessions)
    assert result["status"] == "released", result
    assert sessions.ran == ["Demo-two-acceptance.json"]
    message = git(addons, "tag", "-l", "--format=%(contents)", "Demo-2.0.0")
    assert "Only the plans covering requirements new or changed since " + base[:12] in message
    assert "Demo-acceptance.json" in message and "Demo-three-acceptance.json" in message


def test_without_the_file_at_ref_every_covered_requirement_counts_as_new(tmp_path):
    addon, addons, base = setup_requirements(tmp_path, file_at_base=False)
    result = release.release(cfg(tmp_path, addons), addon, only_new_since=base, session=Sessions())
    assert result["plans"] == ["Demo-acceptance.json", "Demo-two-acceptance.json"]   # no covers: never run
    assert result["only_new"]["requirements"] == ["FR-DM-001", "FR-DM-002"]
    assert result["only_new"]["left_out"] == ["Demo-three-acceptance.json"]


def test_only_new_refuses_when_nothing_new_is_covered_and_rejects_unknown_refs(tmp_path):
    addon, addons, _ = setup_requirements(tmp_path)
    sessions = Sessions()
    result = release.release(cfg(tmp_path, addons), addon, approve=True, only_new_since="HEAD", session=sessions)
    assert result["status"] == "refused" and "no plan covers" in result["error"]
    assert sessions.ran == [] and tags(addons) == []
    with pytest.raises(ValueError, match="not a commit"):
        release.release(cfg(tmp_path, addons), addon, only_new_since="no-such-ref", session=Sessions())


def test_cli_passes_only_new_since(tmp_path, monkeypatch, capsys):
    from addon_forge import cli
    seen = {}

    def fake(config, addon, approve=False, only_new_since=None):
        seen.update(approve=approve, only_new_since=only_new_since)
        return {"status": "plan_only"}
    monkeypatch.setattr(release, "release", fake)
    addon = make_addon(tmp_path)
    toml = tmp_path / "forge.toml"   # CI has no forge.toml or forge.local.toml of its own
    toml.write_text(f'[client]\nwow_dir = "{(tmp_path / "WoW").as_posix()}"\n', encoding="utf-8")
    assert cli.main(["--config", str(toml), "release", str(addon), "--only-new-since", "abc123"]) == 0
    assert seen == {"approve": False, "only_new_since": "abc123"}
