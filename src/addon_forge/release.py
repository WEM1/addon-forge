"""forge release (FR-15): tag an addon's wow-addons commit only after every live plan passed.

The addon lives in the owner's wow-addons checkout (FR-14.7), whose main is the development
state. The release runs each acceptance plan of the addon as a live session on exactly the
committed files, then tags that commit `<Addon>-<version>`; a wow-addons workflow turns the
pushed tag into a GitHub Release. When configured, it also syncs the raid-website's embedded
addon bundle with the website's own `cmd/sync-addons` on a new branch in a temporary git
worktree, so the user's checkouts stay as they are. Nothing is pushed (SECURITY.md SC-020).
Git runs only as fixed argument lists, never through a shell.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from .config import Config
from .validate import check_addon, is_valid, load_order, read_toc

PASSED = "passed"
WEBSITE_PAGES = "web/src"   # where the website names the addons in prose (pages, changelog)


def _git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                          encoding="utf-8", check=check)


def _tree_git(tree: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    """Git in a release worktree: never convert line endings, whatever the user's checkout
    sets (FR-15.1). Passed per call, as `git config` in a worktree would change the user's repo."""
    return _git(tree, "-c", "core.autocrlf=false", *args, check=check)


def _copy_lf(source: Path, target: Path) -> None:
    """Copy a released file with LF line endings; a file with NUL bytes is binary and copied as is."""
    data = source.read_bytes()
    if b"\0" not in data:
        data = data.replace(b"\r\n", b"\n")
    target.write_bytes(data)
    shutil.copystat(source, target)


def _version(toc_text: str) -> str | None:
    match = re.search(r"(?im)^##\s*Version\s*:\s*(\S+)\s*$", toc_text)
    return match.group(1) if match else None


def addon_plans(addon: Path) -> list[Path]:
    """The plan files beside the addon's folder or in forge/ there whose `addon` is this addon
    (FR-15.2, FR-14.7)."""
    from .layout import plan_folders
    plans = []
    for path in [p for folder in plan_folders(addon) for p in sorted(folder.glob("*.json"))]:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get("version") == 1 and data.get("addon") == addon.name:
            plans.append(path)
    return plans


def release_files(addon: Path) -> list[str]:
    """The .toc, the files it loads (XML includes too), README.md and LICENSE (FR-15.1, FR-15.3)."""
    addon = addon.resolve()
    toc = read_toc(addon)
    if toc is None:
        raise ValueError(f"{addon.name} has no single .toc")
    files = {toc.path, *toc.files, *load_order(addon)}
    # The license text must travel with a GPL addon.
    for extra in ("README.md", "LICENSE"):
        if (addon / extra).is_file():
            files.add(addon / extra)
    names = sorted(p.resolve().relative_to(addon).as_posix() for p in files)
    for name in names:
        if name.split("/")[0] in ("tests", ".forge-runs") or "ForgeTestBridge" in name:
            raise ValueError(f"{name} must not be released")
    return names


def content_hash(addon: Path, files: list[str]) -> str:
    digest = hashlib.sha256()
    for name in files:
        digest.update(name.encode() + b"\0" + (addon / name).read_bytes() + b"\0")
    return digest.hexdigest()


def _tag_exists(repo: Path, tag: str, *, remote: bool) -> bool:
    """The tag in the checkout, or (remote) on its origin; ls-remote changes no local ref."""
    if _git(repo, "rev-parse", "-q", "--verify", f"refs/tags/{tag}", check=False).returncode == 0:
        return True
    if remote:
        listed = _git(repo, "ls-remote", "--tags", "origin", f"refs/tags/{tag}")
        return bool(listed.stdout.strip())
    return False


def _branch_exists(repo: Path, branch: str) -> bool:
    return _git(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}", check=False).returncode == 0


def _not_committed(repo: Path, paths: list[str]) -> list[str]:
    """Released files that differ from HEAD: changed, untracked, ignored or not in Git at all."""
    status = _git(repo, "status", "--porcelain", "--untracked-files=all", "--ignored", "--", *paths).stdout
    dirty = {line[3:].strip().strip('"') for line in status.splitlines() if line.strip()}
    tracked = set(_git(repo, "ls-files", "--", *paths).stdout.splitlines())
    return sorted(dirty | (set(paths) - tracked))


def go_sync(website_tree: Path, addons_tree: Path) -> str:
    """The website's own bundle sync (raid-website ADR 085)."""
    done = subprocess.run(["go", "run", "./cmd/sync-addons", str(addons_tree)], cwd=website_tree,
                          capture_output=True, text=True, encoding="utf-8")
    if done.returncode != 0:
        raise RuntimeError(f"cmd/sync-addons failed: {done.stderr.strip() or done.stdout.strip()}")
    return done.stdout.strip()


BUNDLE = "internal/addons/bundle"


class _Worktree:
    """A new branch from origin/main in a temporary worktree, removed again on exit."""

    def __init__(self, repo: Path, branch: str):
        self.repo, self.branch = repo, branch
        self.path = Path(tempfile.mkdtemp(prefix="forge-release-")) / repo.name

    def __enter__(self) -> Path:
        # Checked out as stored in Git (LF): CRLF bytes would reach the commit and the website sync.
        _tree_git(self.repo, "worktree", "add", "-q", "-b", self.branch, str(self.path), "origin/main")
        return self.path

    def __exit__(self, *exc):
        _git(self.repo, "worktree", "remove", "--force", str(self.path), check=False)
        shutil.rmtree(self.path.parent, ignore_errors=True)


def _commit(tree: Path, paths: list[str], message: str) -> str:
    _tree_git(tree, "add", "-A", "--", *paths)
    if _tree_git(tree, "diff", "--cached", "--quiet", check=False).returncode == 0:
        raise RuntimeError(f"Nothing to commit in {tree.name}")
    _tree_git(tree, "commit", "-q", "-m", message)
    return _git(tree, "rev-parse", "HEAD").stdout.strip()


def _sync_tree(site: Path, addon: Path, files: list[str], folder: Path) -> Path:
    """What the website syncs from (FR-15.5): its own bundle of every other addon, and this
    addon's released files, so an unreleased state on wow-addons main never reaches the site."""
    tree = folder / "addons"
    bundle = site / BUNDLE
    for other in sorted(bundle.iterdir()) if bundle.is_dir() else []:
        if other.is_dir() and other.name != addon.name:
            shutil.copytree(other, tree / other.name)
    for rel in files:
        target = tree / addon.name / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        _copy_lf(addon / rel, target)   # the working copy may be CRLF (FR-15.5)
    return tree


def _summary(outcome: dict) -> dict:
    """Run ID and, for a failure, where and why: what to look at next."""
    result = outcome.get("plan_result") or {}
    test = result.get("test") or {}
    summary = {"run_id": test.get("run_id")}
    if test.get("member_run_id"):
        summary["member_run_id"] = test["member_run_id"]
    if outcome.get("status") != PASSED:
        for key in ("stage", "error"):
            value = result.get(key) or outcome.get(key)
            if value:
                summary[key] = value
        if outcome.get("preparation") and outcome.get("status") == "infrastructure_error" and not result:
            summary["preparation"] = outcome["preparation"].get("status")
        checks = (result.get("independent") or {}).get("checks") or []
        failing = [check for check in checks if not check.get("passed")]
        if failing:
            summary["failed_checks"] = failing
    return summary


def _blocks(text: str) -> dict[str, str]:
    """Each requirement's block: its ### heading up to the next heading (FR-15.7)."""
    from .requirements import HEADING
    blocks, current = {}, None
    for line in text.replace("\r\n", "\n").splitlines():
        heading = HEADING.match(line)
        if heading:
            current = heading.group(1)
            blocks[current] = ""
        elif line.startswith("#"):
            current = None
        if current:
            blocks[current] += line.rstrip() + "\n"
    return blocks


def new_requirements(addons_repo: Path, addon: Path, since: str) -> tuple[str, list[str]]:
    """The full commit of `since`, and the addon's requirements new or changed in HEAD since then:
    a block that differs or that the file at `since` lacks; without the file there, all (FR-15.7)."""
    from .requirements import file_of
    resolved = _git(addons_repo, "rev-parse", "-q", "--verify", f"{since}^{{commit}}", check=False)
    if resolved.returncode != 0:
        raise ValueError(f"{since} is not a commit of {addons_repo}")
    commit = resolved.stdout.strip()
    path = file_of(addon).resolve()
    if not path.is_relative_to(addons_repo):
        raise ValueError(f"{addon.name} has no requirements file in {addons_repo}")
    rel = path.relative_to(addons_repo).as_posix()
    now = _git(addons_repo, "show", f"HEAD:{rel}", check=False)
    if now.returncode != 0:
        raise ValueError(f"{rel} is not committed; --only-new-since needs the addon's requirements file")
    then = _git(addons_repo, "show", f"{commit}:{rel}", check=False)
    before = _blocks(then.stdout) if then.returncode == 0 else {}
    return commit, sorted(i for i, block in _blocks(now.stdout).items() if before.get(i) != block)


def _scope_note(only_new: dict | None) -> str:
    """The tag message says when only part of the plans ran (FR-15.7)."""
    if not only_new:
        return ""
    left = "\n".join(f"- {plan}" for plan in only_new["left_out"]) or "- none"
    return (f"\nOnly the plans covering requirements new or changed since {only_new['since'][:12]} ran "
            f"({', '.join(only_new['requirements'])}). Not run:\n{left}\n")


def release(cfg: Config, addon: Path, *, approve: bool = False, session=None, sync=None,
            only_new_since: str | None = None) -> dict:
    """Preview (default) or run a release of `addon`; see the module docstring."""
    addon = addon.resolve()
    name = addon.name
    if cfg.release_addons_repo is None:
        raise ValueError("Set [release] addons_repo (your wow-addons checkout) in forge.local.toml")
    addons_repo = Path(cfg.release_addons_repo).resolve()
    if not addon.is_relative_to(addons_repo) or addon == addons_repo:
        raise ValueError(f"{name} is not in the wow-addons checkout {addons_repo}; "
                         "addons are released from there (FR-15.1)")
    if not is_valid(check_addon(addon)):
        raise ValueError(f"{name} does not pass forge check")
    files = release_files(addon)
    version = _version((addon / f"{name}.toc").read_text(encoding="utf-8-sig"))
    if not version:
        raise ValueError(f"{name}.toc has no ## Version")
    plans = addon_plans(addon)
    if not plans:
        raise ValueError(f"{name} has no acceptance plans beside its folder or in forge/")
    only_new = None
    if only_new_since is not None:
        # FR-15.7: only the plans that cover a requirement new or changed since the given commit.
        from .requirements import plan_covers
        commit, changed = new_requirements(addons_repo, addon, only_new_since)
        covers = plan_covers(addon)
        chosen = [p for p in plans if covers.get(p.name, set()) & set(changed)]
        only_new = {"since": commit, "requirements": changed,
                    "left_out": [p.name for p in plans if p not in chosen]}
        plans = chosen
    website_repo = cfg.release_website_repo
    tag = f"{name}-{version}"
    in_repo = [f"{addon.relative_to(addons_repo).as_posix()}/{rel}" for rel in files]
    result = {"addon": name, "version": version, "plans": [p.name for p in plans], "files": files, "tag": tag}
    if only_new is not None:
        result["only_new"] = only_new
        if not plans:
            return {"status": "refused", **result,
                    "error": f"no plan covers a requirement new or changed since {only_new['since'][:12]}"}
    if website_repo:
        result["branches"] = {"raid-website": f"addons/{name}-{version}"}
    if not approve:
        return {"status": "plan_only", **result,
                "already_tagged": _tag_exists(addons_repo, tag, remote=False)}   # as of the last fetch

    # Refuse before spending live time (FR-15.1, FR-15.4).
    loose = _not_committed(addons_repo, in_repo)
    if loose:
        return {"status": "refused", **result,
                "error": "Commit these files first, a release is exactly a commit: " + ", ".join(loose)}
    if _tag_exists(addons_repo, tag, remote=True):
        return {"status": "refused", **result,
                "error": f"{tag} is already tagged in wow-addons; raise the version in {name}.toc"}
    if website_repo:
        _git(website_repo, "fetch", "-q", "origin", "main")
        if _branch_exists(website_repo, result["branches"]["raid-website"]):
            return {"status": "refused", **result,
                    "error": f"Branch {result['branches']['raid-website']} already exists in raid-website"}
        if sync is None:
            if shutil.which("go") is None:
                raise RuntimeError("The website sync needs Go (go run ./cmd/sync-addons)")
            sync = go_sync
    if session is None:
        from functools import partial
        from .agent_session import run_session
        session = partial(run_session, entry="release")   # logged as the release's runs (FR-6.12)

    # Every plan, live, on these files (FR-15.2); old result files are never read.
    head = _git(addons_repo, "rev-parse", "HEAD").stdout.strip()
    before = content_hash(addon, files)
    plan_results, failed = [], []
    for plan in plans:
        try:
            outcome = session(cfg, plan, approve=True)
        except Exception as exc:   # a session that cannot even start is not a pass
            outcome = {"status": "infrastructure_error", "error": str(exc)}
        plan_results.append({"plan": plan.name, "status": outcome.get("status"), **_summary(outcome),
                             **{k: outcome[k] for k in ("summary", "report") if outcome.get(k)}})
        if outcome.get("status") != PASSED:
            failed.append(plan.name)
        if outcome.get("status") == "infrastructure_error":
            # A broken client or realm would fail every later plan the same way (FR-15.2).
            result["not_run"] = [p.name for p in plans[plans.index(plan) + 1:]]
            break
    result["plan_results"] = plan_results
    from .run_report import overview
    page = overview([{**p, "plan_file": p["plan"], "evidence_dir": str(plans[0].parent / ".forge-runs")}
                     for p in plan_results], f"forge release {name} {version}")   # FR-6.16
    if page:
        result["overview"] = str(page)
    if failed:
        return {"status": "failed", **result, "failed_plans": failed}
    if (content_hash(addon, files) != before or _not_committed(addons_repo, in_repo)
            or _git(addons_repo, "rev-parse", "HEAD").stdout.strip() != head):
        return {"status": "refused", **result,
                "error": f"{name} or the wow-addons commit changed during the live runs; release again"}

    runs = "\n".join(f"- {p['plan']}: {p['run_id']}" for p in plan_results)
    branch = (result.get("branches") or {}).get("raid-website")
    try:
        _git(addons_repo, "tag", "-a", tag, "-m",
             f"{name} {version}\n\nReleased with forge release after every live plan passed on this commit:\n"
             f"{runs}\n{_scope_note(only_new)}", head)
        result["commit"] = head
        if website_repo:
            with _Worktree(website_repo, branch) as site, tempfile.TemporaryDirectory(prefix="forge-sync-") as tmp:
                synced = sync(site, _sync_tree(site, addon, files, Path(tmp)))
                result["website_sync"] = synced
                # The sync tree holds the bundle's own copy of every other addon; only this one may change.
                _tree_git(site, "add", "-A", "--", BUNDLE)
                changed = _tree_git(site, "diff", "--cached", "--name-only").stdout.split()
                others = [path for path in changed if not path.startswith(f"{BUNDLE}/{name}/")]
                if others:
                    raise RuntimeError("The website sync would also change " + ", ".join(others))
                result["website_commit"] = _commit(site, [BUNDLE], (
                    f"feat: ship {name} {version}\n\nSynced from wow-addons tag {tag} ({head[:12]})"
                    f" with cmd/sync-addons (forge release).\n\n{synced}\n"))
                listed = _git(site, "grep", "-l", "-F", name, "--", WEBSITE_PAGES, check=False).stdout
                result["website_files_to_review"] = sorted(line for line in listed.splitlines() if line)
    except Exception:
        # No half release: drop the tag and the branch this run made, then report the error.
        _git(addons_repo, "tag", "-d", tag, check=False)
        if branch and _branch_exists(website_repo, branch):
            _git(website_repo, "branch", "-D", branch, check=False)
        raise

    steps = [f"git -C {addons_repo} push origin {tag}   (the wow-addons workflow makes the GitHub Release)"]
    if website_repo:
        steps.append(f"git -C {website_repo} push -u origin {branch}")
        steps.append("Before the website PR: update the addon pages and the changelog (web/src/release.ts) "
                     "in the files listed under website_files_to_review")
    return {"status": "released", **result, "next_steps": steps}
