"""FR-6.14 to FR-6.16: Forge's own account of a live run: progress, a summary and a local page."""
import io
import json
from pathlib import Path

from addon_forge import run_report
from addon_forge.browser_session import run_browser_session

from test_browser_backend import CREDS, FakeClient, _factory, _plan


def _result(tmp_path, **extra):
    shots = tmp_path / ".forge-runs"
    (shots / "abc123def456").mkdir(parents=True)
    (shots / "abc123def456" / "step-start.png").write_bytes(b"\x89PNG")
    (shots / "abc123def456.png").write_bytes(b"\x89PNG")
    base = {
        "status": "passed", "backend": "browser", "plan_file": "Demo-acceptance.json", "run_id": "abc123def456",
        "evidence_dir": str(shots), "client_commit": "c0ffee",
        "plan": {"addon": "Demo", "character": "Test", "steps": [{"type": "screenshot", "value": "start"},
                                                                 {"type": "slash", "value": "/demo go"}]},
        "steps": [{"type": "screenshot", "value": "start", "result": "ok", "seconds": 0.2,
                   "path": str(shots / "abc123def456" / "step-start.png")},
                  {"type": "slash", "value": "/demo go", "result": "ok", "seconds": 0.0}],
        "screenshots": [str(shots / "abc123def456.png")],
        "independent": {"status": "passed", "checks": [
            {"type": "frame_visible", "expected": "DemoFrame", "actual": True, "passed": True, "covers": ["FR-DE-001"]},
            {"type": "chat_contains", "expected": "won by Test", "actual": "|cff1eff00[Loot]|r won by Test (90)",
             "passed": True}]},
        "requirements": {"FR-DE-001": "passed"},
        "client_errors": {"main": []}, "timings": {"login": 12.0, "total": 41.5},
    }
    base.update(extra)
    return base


def test_a_passed_run_says_so_with_its_covered_requirements(tmp_path):
    text = run_report.summary(_result(tmp_path))
    first = text.splitlines()[0]
    assert first.startswith("PASSED") and "Demo-acceptance.json" in first
    assert "run abc123def456" in first and "2/2 checks" in first and "41.5 s" in first
    assert "requirements: FR-DE-001 passed" in text
    assert "FAILED" not in text and "stopped at" not in text


def test_a_failed_check_shows_what_was_expected_and_what_was_seen(tmp_path):
    result = _result(tmp_path, status="failed", independent={"status": "failed", "checks": [
        {"type": "chat_contains", "expected": "won by Test", "actual": "|cffff0000nobody rolled|r", "passed": False,
         "covers": ["FR-DE-001"]}]}, requirements={"FR-DE-001": "failed"})
    text = run_report.summary(result)
    assert text.startswith("FAILED")
    # Colour codes are gone in the summary, so the human reads what the client showed.
    assert "FAILED chat_contains: expected won by Test, seen nobody rolled" in text
    assert "FR-DE-001 failed" in text


def test_an_unfinished_run_names_its_stage_and_error(tmp_path):
    result = _result(tmp_path, status="infrastructure_error", stage="fixture",
                     error="master_loot fixture failed: no party invite", independent=None,
                     steps=[{"type": "slash", "value": "/demo go", "result": "hidden", "seconds": 1.0}])
    text = run_report.summary(result)
    assert text.startswith("INFRASTRUCTURE_ERROR")
    assert "stopped at fixture: master_loot fixture failed: no party invite" in text
    assert "step slash /demo go: hidden" in text


def test_requirements_no_plan_covers_are_named_offline_only(tmp_path):
    repo = tmp_path / "repo"
    (repo / "Demo").mkdir(parents=True)
    (repo / "forge").mkdir()
    (repo / "forge" / "Demo-requirements.md").write_text(
        "# Demo\n### FR-DE-001 - Shown\n- **Status:** Implemented\n"
        "### FR-DE-002 - Offline\n- **Status:** Implemented (offline)\n"
        "### FR-DE-003 - Later\n- **Status:** Not implemented\n", encoding="utf-8")
    (repo / "forge" / "Demo-acceptance.json").write_text(json.dumps(
        {"version": 1, "addon": "Demo", "checks": [{"type": "player_in_world", "value": True,
                                                    "covers": ["FR-DE-001"]}]}), encoding="utf-8")
    text = run_report.summary(_result(tmp_path, addon_dir=str(repo / "Demo")))
    # The plan in forge/ covers FR-DE-001; FR-DE-003 is not built, so only FR-DE-002 is offline only.
    assert "offline only (no live plan covers them): FR-DE-002" in text
    assert "FR-DE-003" not in text


def test_the_page_shows_steps_checks_screenshots_and_errors(tmp_path):
    result = _result(tmp_path, client_errors={"main": ["Interface\\AddOns\\Demo\\Core.lua:3: boom"]})
    path = run_report.write_page(result)
    assert path == tmp_path / ".forge-runs" / "abc123def456.html"
    page = path.read_text(encoding="utf-8")
    assert "<script" not in page.lower() and "http" not in page.replace('lang="en"', "")
    assert "/demo go" in page and "frame_visible" in page and "DemoFrame" in page
    assert 'src="abc123def456/step-start.png"' in page and 'src="abc123def456.png"' in page
    assert "Core.lua:3: boom" in page
    assert "not by an agent" in page and "keep it local" in page


def test_client_text_on_the_page_is_escaped(tmp_path):
    result = _result(tmp_path, independent={"status": "failed", "checks": [
        {"type": "chat_contains", "expected": "x", "actual": "<img src=x onerror=alert(1)>", "passed": False}]})
    page = run_report.page(result, tmp_path / ".forge-runs")
    assert "<img src=x" not in page and "&lt;img src=x onerror=alert(1)&gt;" in page


def test_an_overview_links_each_plans_page(tmp_path):
    first = _result(tmp_path)
    first["report"] = str(run_report.write_page(first))
    second = {"status": "failed", "plan_file": "Demo-two-acceptance.json", "stage": "offline",
              "error": "Offline specs failed"}
    page = run_report.overview([first, second], "Forge live run: Demo")
    text = page.read_text(encoding="utf-8")
    assert page.parent == tmp_path / ".forge-runs"
    assert '<a href="abc123def456.html">Demo-acceptance.json</a>' in text
    assert "Demo-two-acceptance.json" in text and "1 of 2 plans passed" in text
    assert run_report.overview([first], "one plan") is None


def test_progress_names_the_plan_its_stages_and_each_step(tmp_path, capsys):
    cfg, plan = _plan(tmp_path, steps=[{"type": "screenshot", "value": "start"}, {"type": "screenshot", "value": "end"}])
    FakeClient.instances.clear()
    result = run_browser_session(cfg, plan, approve=True, client_factory=_factory(),
                                 credentials=CREDS.get, checkout=lambda _: "c0ffee")
    assert result["status"] == "passed", result
    err = capsys.readouterr().err.splitlines()
    name = Path(plan).name
    for expected in (f"[forge] {name}: deploy", f"[forge] {name}: login", f"[forge] {name}: steps",
                     f"[forge] {name}: step 1/2 screenshot start", f"[forge] {name}: step 2/2 screenshot end",
                     f"[forge] {name}: suite", f"[forge] {name}: passed", f"[forge] {name}: logout"):
        assert expected in err, (expected, err)
    # The summary and the page come with the result, and the result file holds both.
    assert result["summary"].startswith("PASSED") and result["report"].endswith(f"{result['run_id']}.html")
    assert Path(result["report"]).is_file()
    saved = json.loads((tmp_path / ".forge-runs" / f"{result['run_id']}.json").read_text(encoding="utf-8"))
    assert saved["summary"] == result["summary"] and saved["report"] == result["report"]


def test_progress_survives_a_console_that_cannot_print_the_text():
    class Narrow(io.StringIO):
        def write(self, text):
            text.encode("ascii")
            return super().write(text)
    stream = Narrow()
    run_report.progress("step 1/1 slash /würfeln", stream=stream)
    assert stream.getvalue() == "[forge] step 1/1 slash /w?rfeln\n"
