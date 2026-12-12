"""FR-17.10 (issue #177): `forge test <Addon> --live --affected` runs only the plans a change touches."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from addon_forge import cli, workbench

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "ForgeExample"
GIT = ("-c", "user.email=t@t", "-c", "user.name=t")


def _git(repo, *args):
    subprocess.run(["git", *GIT, *args], cwd=repo, check=True, capture_output=True)


def _plan(folder, name, addon, companions=(), member_addons=None):
    body = {"version": 1, "addon": addon, "character": "Forgechar", "peers": 0,
            "checks": [{"type": "player_in_world", "value": True}],
            **({"companions": list(companions)} if companions else {}),
            **({"member": "Raidmember", "member_addons": member_addons} if member_addons else {})}
    (folder / name).write_text(json.dumps(body, indent=2))


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """An addon repository laid out for players (FR-14.7): two addons on top, the plans in forge/."""
    repo = tmp_path / "wow-addons"
    forge = repo / "forge"
    forge.mkdir(parents=True)
    for addon in ("RaidWishlist", "RaidLedger"):
        shutil.copytree(EXAMPLE, repo / addon)
        (repo / addon / "ForgeExample.toc").rename(repo / addon / f"{addon}.toc")
    _plan(forge, "RaidWishlist-acceptance.json", "RaidWishlist")
    _plan(forge, "RaidWishlist-two-player-acceptance.json", "RaidWishlist", companions=["RaidLedger"],
          member_addons=["RaidWishlist"])
    _plan(forge, "RaidLedger-acceptance.json", "RaidLedger")
    _plan(forge, "RaidLedger-wishes-acceptance.json", "RaidLedger", companions=["RaidWishlist"],
          member_addons=["RaidWishlist"])
    (repo / ".gitignore").write_text("forge.toml\n")
    # The CLI loads a config before a live run; CI has none of its own.
    (repo / "forge.toml").write_text(f'[client]\nwow_dir = "{(tmp_path / "WoW").as_posix()}"\n')
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    monkeypatch.chdir(repo)
    monkeypatch.setattr(workbench, "test_addon", lambda addon, files=None, jobs=None: {
        "status": "passed", "addon": addon.name, "check": {"passed": True, "errors": [], "warnings": []},
        "specs": {"status": "passed", "passed": 1, "tests": 1, "files": 1, "failed": []},
        "plans": workbench.plans_of(addon)})
    return repo


def _runner(calls):
    def run(cfg, paths, *, lanes, approve):
        calls.append(sorted(p.name for p in paths))
        return [{"status": "passed", "run_id": f"r{i}", "independent": {"checks": [{"passed": True}]}}
                for i, _ in enumerate(paths)]
    return run


def test_only_plans_with_the_changed_addon_as_addon_companion_or_member_addon_run(repo, monkeypatch, capsys):
    """AC-01, AC-02"""
    (repo / "RaidWishlist" / "ForgeExample.lua").write_text("-- a fix\n")
    calls = []
    monkeypatch.setattr("addon_forge.browser_session.run_browser_lanes", _runner(calls))
    assert cli.main(["test", "RaidWishlist", "--live", "--affected", "--approve-fixtures"]) == 0
    # Its own plans, and RaidLedger's plan that uses it as companion and member add-on (AC-01).
    assert calls == [["RaidLedger-wishes-acceptance.json", "RaidWishlist-acceptance.json",
                      "RaidWishlist-two-player-acceptance.json"]]
    out = capsys.readouterr().out
    assert "RaidWishlist/ForgeExample.lua" in out
    # Testing RaidLedger: its plans that use RaidWishlist, and RaidWishlist's plan that uses RaidLedger.
    calls.clear()
    assert cli.main(["test", "RaidLedger", "--live", "--affected", "--approve-fixtures"]) == 0
    assert calls == [["RaidLedger-wishes-acceptance.json", "RaidWishlist-two-player-acceptance.json"]]
    out = capsys.readouterr().out
    assert "Left out" in out and "RaidLedger-acceptance.json" in out and "not affected" in out


def test_a_changed_plan_or_spec_only_change(repo, monkeypatch, capsys):
    (repo / "RaidWishlist" / "tests" / "layout.spec.lua").write_text("-- only a spec\n")
    _plan(repo / "forge", "RaidLedger-acceptance.json", "RaidLedger", companions=["RaidWishlist"])
    calls = []
    monkeypatch.setattr("addon_forge.browser_session.run_browser_lanes", _runner(calls))
    assert cli.main(["test", "RaidLedger", "--live", "--affected", "--approve-fixtures"]) == 0
    assert calls == [["RaidLedger-acceptance.json"]]
    assert "plan changed" in capsys.readouterr().out


def test_nothing_affected_starts_nothing_and_says_so(repo, monkeypatch, capsys):
    """AC-03"""
    monkeypatch.setattr("addon_forge.browser_session.run_browser_lanes",
                        lambda *a, **k: pytest.fail("started a client with nothing affected"))
    assert cli.main(["test", "RaidWishlist", "--live", "--affected", "--approve-fixtures"]) == 0
    out = capsys.readouterr().out
    assert "No live plan of RaidWishlist is affected" in out


def test_without_approval_it_names_the_plans_that_would_run(repo, monkeypatch, capsys):
    (repo / "RaidWishlist" / "ForgeExample.lua").write_text("-- a fix\n")
    monkeypatch.setattr("addon_forge.browser_session.run_browser_lanes",
                        lambda *a, **k: pytest.fail("ran without approval"))
    assert cli.main(["test", "RaidWishlist", "--live", "--affected"]) == 0
    out = capsys.readouterr().out
    assert "need your approval" in out and "RaidWishlist-two-player-acceptance.json" in out


def test_since_a_ref_and_bad_input_fail(repo, monkeypatch, capsys):
    _git(repo, "checkout", "-q", "-b", "fix")
    (repo / "RaidLedger" / "ForgeExample.lua").write_text("-- committed fix\n")
    _git(repo, "commit", "-qam", "fix")
    calls = []
    monkeypatch.setattr("addon_forge.browser_session.run_browser_lanes", _runner(calls))
    assert cli.main(["test", "RaidLedger", "--live", "--affected", "--since", "main", "--approve-fixtures"]) == 0
    assert calls == [["RaidLedger-acceptance.json", "RaidLedger-wishes-acceptance.json",
                      "RaidWishlist-two-player-acceptance.json"]]
    assert cli.main(["test", "RaidLedger", "--live", "--affected", "--since", "nope", "--approve-fixtures"]) != 0
    assert "nope" in capsys.readouterr().err
    assert cli.main(["test", "RaidLedger", "--live", "--since", "main"]) != 0
    assert cli.main(["test", "RaidLedger", "--affected"]) != 0
    assert len(calls) == 1


def test_an_addon_outside_git_fails(tmp_path, monkeypatch):
    shutil.copytree(EXAMPLE, tmp_path / "ForgeExample")
    with pytest.raises(ValueError, match="git"):
        workbench.affected_plans(tmp_path / "ForgeExample")
