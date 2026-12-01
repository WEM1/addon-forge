"""`agent session`: a plan's live run, on the browser backend (FR-16.4, FR-16.12)."""
from pathlib import Path

from .config import Config


def run_session(cfg: Config, plan_path: Path, *, approve: bool = False, entry: str = "cli"):
    from .browser_session import run_browser_session
    return run_browser_session(cfg, plan_path, approve=approve, entry=entry)
