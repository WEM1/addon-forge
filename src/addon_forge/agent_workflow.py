"""Run a bounded addon acceptance plan (FR-6).

Order: static checks -> offline headless specs -> the live run on the browser
backend (FR-16.12), which stages the addons, holds fixtures, runs the steps and
the in-client bridge suite, and judges the independent snapshot checks. Any
earlier stage failing stops the run before it spends live time.
"""
from __future__ import annotations
from pathlib import Path

from .config import Config

# The bridge has a versioned reporting contract; plans always install this copy.
from .bridge import BRIDGE_VERSION  # noqa: F401  (re-exported for the browser session)
BRIDGE_SRC = Path(__file__).resolve().parents[2] / "wow" / "ForgeTestBridge"


def _offline(addon: Path) -> dict:
    """The live run's offline gate; reuses a passing run for byte-identical inputs (FR-16.16)."""
    from .spec_cache import offline_gate
    return offline_gate(addon, run=_run_offline)


def _run_offline(addon: Path) -> dict:
    from .headless import run_specs
    result = run_specs(addon)
    # Keep the agent-facing summary small; full runs are available via 'forge spec'.
    failures = [{"spec": r["spec"], "load_errors": r["load_errors"], "errors": r["errors"],
                 "failed_tests": [t for t in r["tests"] if t.get("status") != "passed"],
                 "diagnostics": [d for d in r["diagnostics"] if d["severity"] == "error"]}
                for r in result["runs"] if r["status"] != "passed"]
    return {"status": result["status"], "specs": result["specs"], "tests": result["tests"],
            "passed": result["passed"], "failures": failures}


def run_plan(cfg: Config, plan_file: Path, *, approve: bool = False, entry: str = "cli") -> dict:
    """Preview (`plan_only`) or, with approval, run the plan on the browser backend; `entry` names
    the caller in the run log (FR-6.12)."""
    from .browser_session import run_browser_session
    return run_browser_session(cfg, plan_file, approve=approve, entry=entry)
