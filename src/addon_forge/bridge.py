"""Asking ForgeTestBridge for its suite report, and judging the report (FR-6.5, FR-8).

The bridge runs a named suite inside the client and returns its report as JSON in
the same call, through the backend's Lua channel (`rpc`, SDK-shaped:
`rpc("lua.evaluate", {"code": ...}, expected_pid=...)`). The Lua is constant
apart from validated identifiers and dotted global paths (SECURITY.md SC-004).
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import re

WATCH_PATH = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}(?:\.[A-Za-z0-9_]{1,64}){0,5}")
BRIDGE_VERSION = 5   # v5: counts of watched tables (global_count, FR-5.2); v4: errorSources (FR-6.13)


def bridge_run(suite: str, run_id: str, paths: tuple[str, ...] = (), *, rpc, pid: int | None = None) -> dict:
    """Run a bridge suite and return its JSON report."""
    if not suite.isalnum() or not run_id.isalnum() or len(run_id) > 32:
        raise ValueError("Suite and run id must be alphanumeric")
    if len(paths) > 10 or any(not WATCH_PATH.fullmatch(p) for p in paths):
        raise ValueError("Watch up to 10 dotted global paths such as MyAddonDB.count")
    watched = "{" + ",".join(json.dumps(p) for p in paths) + "}"
    code = ("if type(ForgeTestBridge) ~= 'table' or type(ForgeTestBridge.RunJSON) ~= 'function' "
            "then return 'bridge_missing' end "
            f"return ForgeTestBridge:RunJSON({json.dumps(suite)}, {json.dumps(run_id)}, {watched})")
    reply = rpc("lua.evaluate", {"code": code}, expected_pid=pid)
    if not isinstance(reply, dict) or reply.get("ok") is not True:
        raise RuntimeError("The client could not run the ForgeTestBridge suite")
    raw = reply.get("result")
    if raw == "bridge_missing":
        raise RuntimeError(f"ForgeTestBridge v{BRIDGE_VERSION} is not loaded in the client")
    try:
        report = json.loads(raw) if isinstance(raw, str) else None
    except ValueError as exc:
        raise RuntimeError("ForgeTestBridge returned malformed JSON") from exc
    if not isinstance(report, dict):
        raise RuntimeError("ForgeTestBridge returned no report object")
    return report


@dataclass
class TestResult:
    __test__ = False  # Not a pytest test class.
    status: str  # passed | failed | infrastructure_error
    run_id: str
    details: dict


def judge(report: dict, run_id: str, required_tests: tuple[str, ...] = (),
          owner: str | tuple[str, ...] | None = None) -> TestResult:
    """Strict pass/fail from a correlated bridge report.

    With `owner`, Lua errors raised by *other* enabled addons are reported as
    foreign_errors instead of failing this addon's run.
    """
    from .scenario_plan import split_errors
    tests = report.get("tests", [])
    if isinstance(tests, dict) and not tests:
        tests = []  # Lua encodes an empty list as {}.
    if report.get("runId") != run_id:
        return TestResult("infrastructure_error", run_id, {"error": "Report run id does not match", "report": report})
    if not report.get("completed") or not isinstance(tests, list) or not tests:
        return TestResult("infrastructure_error", run_id, {"error": "Report contains no completed tests", "report": report})
    passed = all(isinstance(test, dict) and test.get("status") == "passed" for test in tests)
    errors, foreign = split_errors(report.get("errors") or [], owner, report.get("errorSources"))
    seen_names = {t.get("name") for t in tests if isinstance(t, dict)}
    missing = sorted(set(required_tests) - seen_names)
    status = "passed" if passed and not errors and not missing else "failed"
    details = {"report": report, "missing_required_tests": missing}
    if errors:
        details["errors"] = errors
    if foreign:
        details["foreign_errors"] = foreign
    return TestResult(status, run_id, details)
