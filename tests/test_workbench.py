"""FR-17: the easy way in. `forge` alone explains Forge; `forge test` finds and tests an addon."""
import json
import shutil
from pathlib import Path

import pytest

from addon_forge import cli, workbench

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    """A checkout-like folder: examples/ForgeExample with its plan, run from there."""
    shutil.copytree(ROOT / "examples" / "ForgeExample", tmp_path / "examples" / "ForgeExample")
    shutil.copy(ROOT / "examples" / "forge-example-scenario.json", tmp_path / "examples")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_forge_alone_explains_what_it_does_and_what_is_set_up(workspace, capsys):
    """FR-17.1"""
    assert cli.main([]) == 0
    out = capsys.readouterr().out
    for command in ("forge test", "forge test ForgeExample --live --approve-fixtures", "forge new", "forge doctor"):
        assert command in out
    assert "Addons found: ForgeExample" in out and "not set up" in out and "getting-started" in out
    (workspace / "forge.local.toml").write_text("[client]\nwow_dir = 'x'\n", encoding="utf-8")
    cli.main([])
    assert "Live testing: ready" in capsys.readouterr().out


def test_the_local_config_is_the_default_when_it_exists(workspace):
    """FR-17.4: setup writes forge.local.toml, so nobody has to type --config."""
    assert workbench.default_config() == Path("forge.toml")
    (workspace / "forge.local.toml").write_text("", encoding="utf-8")
    assert workbench.default_config() == Path("forge.local.toml")


def test_forge_test_lists_addons_and_tests_one_by_name(workspace, capsys):
    """FR-17.2"""
    assert cli.main(["test"]) == 0
    listing = capsys.readouterr().out
    assert "ForgeExample" in listing and "examples/ForgeExample" in listing
    assert cli.main(["test", "ForgeExample"]) == 0
    out = capsys.readouterr().out
    assert "1. Static check   ok" in out and "2. Offline specs  ok" in out
    assert "forge-example-scenario.json" in out and "--approve-fixtures" in out
    with pytest.raises(ValueError, match="Known addons: ForgeExample"):
        workbench.resolve_addon("Nope")


def test_a_failing_addon_says_what_failed(workspace, capsys):
    lua = workspace / "examples" / "ForgeExample" / "ForgeExample.lua"
    lua.write_text(lua.read_text(encoding="utf-8") + "\nlocal x = C_Timer.After\n", encoding="utf-8")
    assert cli.main(["test", "ForgeExample"]) == 1
    out = capsys.readouterr().out
    assert "1. Static check   FAILED" in out and "C_Timer" in out and "skipped" in out


def test_live_plans_run_only_with_approval_as_batches_over_lanes(workspace, monkeypatch, capsys):
    """FR-17.3, FR-17.8: --live without --approve-fixtures runs nothing; with it every plan goes to
    run_browser_lanes at once, on two lanes when one is configured."""
    from types import SimpleNamespace
    monkeypatch.setattr("addon_forge.browser_session.run_browser_lanes",
                        lambda *a, **k: pytest.fail("ran without approval"))
    assert cli.main(["test", "ForgeExample", "--live"]) == 0   # offline passed; nothing live ran
    assert "need your approval" in capsys.readouterr().out
    plans = [{"plan": f"P{i}-acceptance.json", "path": f"P{i}-acceptance.json"} for i in range(3)]
    monkeypatch.setattr(workbench, "plans_of", lambda addon: plans)
    calls = []

    def runner(cfg, paths, *, lanes, approve):
        calls.append(([p.name for p in paths], lanes, approve))
        return [{"status": s, "run_id": f"r{i}", "lane": {"index": 1 + i % 2},
                 "independent": {"checks": [{"passed": True}]}}
                for i, s in enumerate(["passed", "infrastructure_error", "passed"][:len(paths)])]
    one_lane = SimpleNamespace(browser_lanes=())
    two_lanes = SimpleNamespace(browser_lanes=(("lane2", "Laneaa"),))
    results = workbench.run_live(two_lanes, Path("x"), runner=runner)
    assert calls == [(["P0-acceptance.json", "P1-acceptance.json", "P2-acceptance.json"], 2, True)]
    assert [r["status"] for r in results] == ["passed", "infrastructure_error", "passed"], "other lanes run on"
    assert [r["lane"] for r in results] == [1, 2, 1]
    workbench.run_live(one_lane, Path("x"), runner=runner)
    workbench.run_live(two_lanes, Path("x"), lanes=1, runner=runner)
    assert [c[1] for c in calls[1:]] == [1, 1]
    assert [r["plan"] for r in workbench.run_live(one_lane, Path("x"), plan_filter="p2",
                                                  runner=runner)] == ["P2-acceptance.json"]


def test_mcp_offers_the_same_one_step_test(workspace):
    """FR-17.5: agents get forge_test too."""
    from addon_forge import mcp_server
    assert "forge_test" in {t["name"] for t in mcp_server.TOOLS}
    forge = mcp_server.Forge(workspace / "examples", workspace / "forge.toml", allow_fixtures=False)
    result = forge.forge_test("ForgeExample")
    assert result["status"] == "passed" and result["plans"][0]["plan"] == "forge-example-scenario.json"
    json.dumps(result)   # MCP replies are JSON


def test_check_and_spec_take_an_addon_name_too(workspace, capsys):
    """FR-17.2: the name `forge test` shows works for every command."""
    assert cli.main(["check", "ForgeExample"]) == 0
    assert cli.main(["spec", "ForgeExample"]) == 0
    assert cli.main(["check", "examples/ForgeExample"]) == 0
    capsys.readouterr()
    assert cli.main(["check", "Nope"]) != 0
    captured = capsys.readouterr()
    assert "Known addons: ForgeExample" in captured.out + captured.err


def test_doctor_and_setup_work_on_a_fresh_checkout(workspace, capsys, monkeypatch):
    """NFR-1.11 (issue #53): no configuration yet. doctor reports instead of failing, and setup writes
    forge.local.toml, the file every later command reads first (FR-17.4)."""
    assert cli.main(["doctor"]) == 0
    out = capsys.readouterr().out
    assert "not configured" in out and "forge setup" in out
    seen = {}

    def setup(**kwargs):
        seen.update(kwargs)
        return {"status": "plan_only"}
    import addon_forge.forge_setup as forge_setup
    monkeypatch.setattr(forge_setup, "run", setup)
    assert cli.main(["setup"]) == 0
    assert seen["config"] == Path("forge.local.toml")
    assert cli.main(["--config", "mine.toml", "setup"]) == 0
    assert seen["config"] == Path("mine.toml")


def test_new_addon_points_to_forge_test(workspace, capsys):
    """The next steps `forge new` prints are commands that exist and work on the browser backend."""
    assert cli.main(["new", "MyAddon"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["next"] == ["forge test MyAddon", "forge test MyAddon --live --approve-fixtures"]
