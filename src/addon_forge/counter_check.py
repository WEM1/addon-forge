"""Counter-check a plan against an older commit (REQUIREMENTS.md FR-6.17, issue #174).

A plan that also passes on the code before a fix proves nothing. `agent session PLAN --against REF` runs the
plan on the current files and then, with the same plan file, on the plan's addons as committed at REF. The
old addons come from `git archive` into a folder under `.forge-runs/against/` beside the addons (git-ignored
evidence, SECURITY.md SC-018), so the checkout's files, index and HEAD never change. Git runs only as fixed
argument lists (SC-020).
"""
from __future__ import annotations

import io
import shutil
import subprocess
import tarfile
import uuid
from pathlib import Path

from .config import Config
from .layout import addon_root
from .scenario_plan import load_plan

OUTCOMES = {"failed": "failed_as_expected", "passed": "vacuous"}


def _git(repo: Path, *args: str, binary: bool = False):
    done = subprocess.run(["git", *args], cwd=repo, capture_output=True, check=False)
    if done.returncode:
        raise ValueError(done.stderr.decode(errors="replace").strip() or f"git {args[0]} failed")
    return done.stdout if binary else done.stdout.decode().strip()


def resolve(plan_path: Path, ref: str) -> dict:
    """The commit REF names and where the plan's addons are in its checkout; fails before anything runs."""
    if not isinstance(ref, str) or not ref or ref.startswith("-"):
        raise ValueError(f"--against needs a commit, not {ref!r}")
    plan = load_plan(plan_path)
    root = addon_root(plan_path)
    try:
        repo = Path(_git(root, "rev-parse", "--show-toplevel")).resolve()
    except (ValueError, OSError) as exc:
        raise ValueError(f"--against needs the plan's addons in a git checkout ({root}): {exc}") from exc
    try:
        commit = _git(repo, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{ref}^{{commit}}")
    except ValueError:
        commit = ""
    if not commit:
        raise ValueError(f"--against {ref}: no such commit in {repo}")
    prefix = root.resolve().relative_to(repo).as_posix()
    names = [plan["addon"], *plan.get("companions", [])]
    for name in names:
        inside = f"{prefix}/{name}" if prefix != "." else name
        try:
            kind = _git(repo, "cat-file", "-t", f"{commit}:{inside}")
        except ValueError:
            kind = ""
        if kind != "tree":
            raise ValueError(f"--against {ref}: commit {commit[:12]} has no addon folder {name}")
    return {"ref": ref, "commit": commit, "repo": repo, "prefix": prefix, "addons": names, "root": root}


def _extract(tar: tarfile.TarFile, target: Path) -> None:
    """Only folders and regular files, only inside `target`: no links, devices or absolute paths."""
    for member in tar.getmembers():
        if member.name == "pax_global_header" or member.type == tarfile.XGLTYPE:
            continue
        path = (target / member.name).resolve()
        if not path.is_relative_to(target.resolve()):
            raise ValueError(f"git archive gave a path outside the folder: {member.name}")
        if member.isdir():
            path.mkdir(parents=True, exist_ok=True)
        elif member.isfile():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(tar.extractfile(member).read())
        else:
            raise ValueError(f"--against: the addon holds a link or special file, which Forge never stages: {member.name}")


def _tree(found: dict, plan_path: Path) -> tuple[Path, Path]:
    """The plan's addons at the commit, and a copy of the current plan file, in the same layout."""
    tree = found["root"] / ".forge-runs" / "against" / f"{found['commit'][:12]}-{uuid.uuid4().hex[:6]}"
    tree.mkdir(parents=True)
    prefix = found["prefix"]
    paths = [f"{prefix}/{name}" if prefix != "." else name for name in found["addons"]]
    archive = _git(found["repo"], "archive", "--format=tar", found["commit"], "--", *paths, binary=True)
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        _extract(tar, tree / "_archive")
    for name, inside in zip(found["addons"], paths):
        shutil.move(str(tree / "_archive" / inside), str(tree / name))
    shutil.rmtree(tree / "_archive")
    plan_dir = plan_path.resolve().parent
    target = (tree / plan_dir.name) if plan_dir != found["root"].resolve() else tree
    target.mkdir(exist_ok=True)
    copy = target / plan_path.name
    shutil.copyfile(plan_path, copy)
    return tree, copy


def _merge_log(tree: Path, plan_path: Path) -> None:
    """The REF run's run-log line (FR-6.12) also goes into the run log beside the real plan."""
    logged = next(tree.rglob("run-log.jsonl"), None)
    if logged is None:
        return
    real = addon_root(plan_path) / ".forge-runs" / "run-log.jsonl"
    real.parent.mkdir(parents=True, exist_ok=True)
    with real.open("a", encoding="utf-8") as out:
        out.write(logged.read_text(encoding="utf-8"))


def counter_check(cfg: Config, plan_path: Path, ref: str, *, approve: bool = False, entry: str = "cli",
                  run=None) -> dict:
    """Run the plan, then against REF; `counter_check` says whether the plan catches the change."""
    if run is None:
        from .browser_session import run_browser_session as run
    found = resolve(plan_path, ref)
    against = {"ref": ref, "commit": found["commit"]}
    current = run(cfg, plan_path, approve=approve, entry=entry)
    if not approve:
        current["operations"] = [*current.get("operations", []),
                                 f"Counter-check: run the plan again on {', '.join(found['addons'])} as committed at "
                                 f"{found['commit'][:12]}, without the offline gate"]
        return {**current, "against": against}
    if current.get("status") != "passed":
        return {**current, "counter_check": "inconclusive",
                "against": {**against, "reason": f"the plan did not pass on the current code ({current.get('status')}), "
                                                  "so the old code was not run"}}
    tree, copy = _tree(found, plan_path)
    try:
        old = run(cfg, copy, approve=True, entry=entry, offline_gate=False)
    finally:
        for name in found["addons"]:
            shutil.rmtree(tree / name, ignore_errors=True)
        _merge_log(tree, plan_path)
    return {**current, "counter_check": OUTCOMES.get(old.get("status"), "inconclusive"),
            "against": {**against, "tree": str(tree), "result": old}}
