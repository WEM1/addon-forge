"""Which acceptance plans a change affects (FR-16.18): advice for choosing live runs, never a pass."""
from __future__ import annotations

import subprocess
from pathlib import Path

from .layout import addon_root
from .scenario_plan import load_plan

# Anything here changes how every plan runs live.
LIVE_PATH = ("src/addon_forge/", "wow/ForgeTestBridge/", "agent_scenarios/")
SKIP_DIRS = {".forge-runs", "node_modules", ".git", "tests"}


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True).stdout


def default_since(repo: Path) -> str:
    """Where this branch left `main`: the nearest merge base with the local `main` or any remote's `main`
    (a stale remote must not count everything since then), or HEAD when there is none."""
    refs = ["main"] + [f"{remote}/main" for remote in _git(repo, "remote").split()]
    best, distance = "HEAD", None
    for ref in refs:
        try:
            base = _git(repo, "merge-base", "HEAD", ref).strip()
            count = int(_git(repo, "rev-list", "--count", f"{base}..HEAD").strip())
        except (subprocess.CalledProcessError, ValueError):
            continue
        if distance is None or count < distance:
            best, distance = base, count
    return best


def changed_files(repo: Path, since: str) -> list[str]:
    """Files changed since `since`: commits, the working tree and untracked files (repo-relative, `/`)."""
    names = set(_git(repo, "diff", "--name-only", since).split())
    names |= set(_git(repo, "ls-files", "--others", "--exclude-standard").split())
    return sorted(names)


def _reaches_client(inside: str) -> bool:
    """A file inside an addon folder that can change what the client does: not its specs, not its docs."""
    parts = inside.split("/")
    name = parts[-1].lower()
    return "tests" not in parts[:-1] and not name.endswith(".md") and not name.startswith("license")


def _plans(plans_dir: Path):
    for path in sorted(plans_dir.rglob("*.json")):
        if SKIP_DIRS.intersection(path.relative_to(plans_dir).parts[:-1]):
            continue
        try:
            yield path, load_plan(path)
        except (ValueError, OSError):
            continue   # not a plan


def affected(repo: Path, *, since: str | None = None, plans_dir: Path | None = None,
             covers: list[str] | None = None) -> dict:
    repo = repo.resolve()
    since = since or default_since(repo)
    plans_dir = (plans_dir or repo).resolve()
    changed = changed_files(repo, since)
    live = [name for name in changed if name.startswith(LIVE_PATH)]
    found = []
    for path, plan in _plans(plans_dir):
        rel = path.relative_to(repo).as_posix()
        if covers and not any(set(covers) & set(check.get("covers", [])) for check in plan["checks"]):
            continue
        reasons = []
        if rel in changed:
            reasons.append("plan changed")
        for kind, name in [("addon", plan["addon"]), *(("companion", c) for c in plan.get("companions", []))]:
            folder = (addon_root(path) / name).relative_to(repo).as_posix() + "/"
            hits = [f for f in changed if f.startswith(folder) and _reaches_client(f[len(folder):])]
            if hits:
                reasons.append(f"{kind} {name} changed: " + ", ".join(hits[:3]) + (" ..." if len(hits) > 3 else ""))
        reasons += [f"live path changed: {name}" for name in live[:3]]
        if reasons:
            found.append({"plan": str(path), "reasons": reasons})
    return {"since": since, "changed": len(changed), "plans": found}
