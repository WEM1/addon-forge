"""The easy way in (REQUIREMENTS.md FR-17): `forge` alone explains what Forge does, and `forge test`
finds and tests an addon with one command. It only combines what the other modules do."""
from __future__ import annotations

import json
from pathlib import Path

# The current folder too: an addon repository's root holds its addon folders (FR-14.7).
ADDON_ROOTS = ("examples", "projects", ".")
CONFIG_FILES = ("forge.local.toml", "forge.toml")


def default_config() -> Path:
    """forge.local.toml (written by setup) when it exists, else forge.toml."""
    for name in CONFIG_FILES:
        if Path(name).is_file():
            return Path(name)
    return Path(CONFIG_FILES[-1])


def find_addons(roots=ADDON_ROOTS) -> list[Path]:
    """Addon folders (one top-level .toc) under examples/, projects/ and the current folder."""
    found = []
    for root in roots:
        base = Path(root)
        if base.is_dir():
            found += [p for p in sorted(base.iterdir()) if p.is_dir() and len(list(p.glob("*.toc"))) == 1]
    return found


def resolve_addon(name: str | Path) -> Path:
    """A path to an addon folder, or a bare addon name looked up in examples/, projects/ and here."""
    path = Path(name)
    if path.is_dir():
        return path
    for root in ADDON_ROOTS:
        candidate = Path(root) / str(name)
        if candidate.is_dir():
            return candidate
    known = ", ".join(p.name for p in find_addons()) or "none yet (forge new MyAddon)"
    raise ValueError(f"No addon {str(name)!r}. Known addons: {known}")


def plans_of(addon: Path) -> list[dict]:
    """The addon's live acceptance plans (FR-15.2) with what each one does."""
    from .release import addon_plans
    return [_plan_info(path, json.loads(path.read_text(encoding="utf-8"))) for path in addon_plans(addon)]


def _plan_info(path: Path, data: dict) -> dict:
    return {"plan": path.name, "path": str(path), "checks": len(data.get("checks", [])),
            "steps": len(data.get("steps", [])), "fixtures": data.get("fixtures", []),
            "two_players": bool(data.get("member"))}


def plans_using(addon: Path) -> list[dict]:
    """The plans in the addon's plan folders (FR-14.7) that name it as `addon` or as a companion (a member
    add-on is always one of those, FR-5.6)."""
    from .layout import plan_folders
    found = []
    for path in [p for folder in plan_folders(addon) for p in sorted(folder.glob("*.json"))]:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if (isinstance(data, dict) and data.get("version") == 1
                and addon.name in [data.get("addon"), *(data.get("companions") or [])]):
            found.append(_plan_info(path, data))
    return found


def affected_plans(addon: Path, since: str | None = None) -> dict:
    """FR-17.10: the addon's plans that a change since `since` touches (FR-16.18), each with its reasons,
    and the ones left out with why. Starts nothing."""
    import subprocess
    from .affected import affected, default_since

    def git(*args: str) -> str:
        return subprocess.run(["git", *args], cwd=addon, capture_output=True, text=True, check=True).stdout.strip()
    try:
        repo = Path(git("rev-parse", "--show-toplevel"))
    except (subprocess.CalledProcessError, OSError):
        raise ValueError(f"--affected needs {addon.name} in a git checkout") from None
    try:
        ref = git("rev-parse", "--verify", "--quiet", f"{since or default_since(repo)}^{{commit}}")
    except subprocess.CalledProcessError:
        raise ValueError(f"Unknown git ref {since!r} in {repo}") from None
    touched = {Path(p["plan"]).resolve(): p["reasons"]
               for p in affected(repo, since=ref, plans_dir=repo)["plans"]}
    run, left_out = [], []
    for plan in plans_using(addon):
        reasons = touched.get(Path(plan["path"]).resolve())
        if reasons:
            run.append({**plan, "reasons": reasons})
        else:
            left_out.append({"plan": plan["plan"],
                             "why": f"not affected since {ref[:12]}: its plan file, addons and companions are unchanged"})
    return {"since": ref, "run": run, "left_out": left_out}


def print_affected(selection: dict) -> None:
    print(f"\nPlans affected since {selection['since'][:12]}:")
    for plan in selection["run"]:
        print(f"  {plan['plan']}: " + "; ".join(plan["reasons"]))
    if not selection["run"]:
        print("  none")
    if selection["left_out"]:
        print("Left out:")
        for plan in selection["left_out"]:
            print(f"  {plan['plan']}: {plan['why']}")


def addon_summary(addon: Path) -> dict:
    specs = sorted((addon / "tests").glob("*.spec.lua"))
    return {"addon": addon.name, "path": addon.as_posix(), "spec_files": len(specs), "plans": len(plans_of(addon))}


def test_addon(addon: Path, files=None, *, jobs: int | None = None) -> dict:
    """Static check and offline specs, plus the live plans that `--live` would run. With `files`, only
    those spec files run (FR-4.17)."""
    from .headless import run_specs
    from .validate import check_addon, is_valid
    diagnostics = check_addon(addon)
    check = {"passed": is_valid(diagnostics),
             "errors": [d.message for d in diagnostics if d.severity == "error"],
             "warnings": [d.message for d in diagnostics if d.severity == "warning"]}
    if files is not None:
        from .headless import select_spec_files
        select_spec_files(addon, files)   # an unknown name fails before anything runs
    specs = run_specs(addon, files, jobs=jobs) if check["passed"] else None
    failed = []
    if specs:
        for run in specs["runs"]:
            failed += [f"{run['spec']}: {e.splitlines()[0]}" for e in run["load_errors"] + run["errors"]]
            failed += [f"{run['spec']}: {t['name']}" for t in run["tests"] if t.get("status") != "passed"]
    status = "passed" if check["passed"] and specs and specs["status"] == "passed" else "failed"
    return {"status": status, "addon": addon.name, "check": check,
            "specs": None if specs is None else {"status": specs["status"], "passed": specs["passed"],
                                                  "tests": specs["tests"], "files": specs["specs"], "failed": failed,
                                                  "not_loaded": specs.get("not_loaded", []),
                                                  **({"subset": specs["subset"]} if "subset" in specs else {})},
            "plans": plans_of(addon)}


def default_lanes(cfg) -> int:
    """Two lanes when one is configured: the useful limit measured on the owner's PC (FR-17.8)."""
    return 2 if getattr(cfg, "browser_lanes", ()) else 1


def run_live(cfg, addon: Path, *, plan_filter: str | None = None, lanes: int | None = None,
             runner=None, plans: list[dict] | None = None) -> list[dict]:
    """Every live plan of the addon (or the given `plans`, FR-17.10), as batches over the lanes (FR-17.8,
    FR-16.19, FR-16.21)."""
    if runner is None:
        from .browser_session import run_browser_lanes as runner
    plans = [p for p in (plans_of(addon) if plans is None else plans)
             if not plan_filter or plan_filter.lower() in p["plan"].lower()]
    if not plans:
        raise ValueError(f"No live plan of {addon.name} matches {plan_filter!r}")
    outcomes = runner(cfg, [Path(p["path"]) for p in plans], lanes=lanes or default_lanes(cfg), approve=True)
    from .run_report import overview
    page = overview(outcomes, f"Forge live run: {addon.name}")   # FR-6.16
    results = []
    for plan, outcome in zip(plans, outcomes):
        checks = (outcome.get("independent") or {}).get("checks") or []
        results.append({"plan": plan["plan"], "status": outcome.get("status"), "run_id": outcome.get("run_id"),
                        "checks": f"{sum(bool(c.get('passed')) for c in checks)}/{len(checks)}",
                        "lane": (outcome.get("lane") or {}).get("index"),
                        "stage": outcome.get("stage"), "error": (outcome.get("error") or "")[:300],
                        "summary": outcome.get("summary"), "report": outcome.get("report"),
                        "overview": str(page) if page else None})
    return results


def overview(config: Path) -> str:
    """What `forge` alone prints: what Forge does, the setup state and the next step."""
    addons = find_addons()
    setup = "ready" if config.is_file() else "not set up (run forge setup: docs/getting-started.md, step 5)"
    names = ", ".join(a.name for a in addons) or "none yet"
    return f"""Addon Forge: build and test WoW 3.3.5a addons (Lua 5.1, Interface 30300).

  forge test                       list the addons and their tests
  forge test ForgeExample          check + offline specs (seconds, any OS, no game)
  forge test ForgeExample --live --approve-fixtures
                                   + every live plan in the headless browser client
  forge new MyAddon                start a new addon with a spec and a live plan
  forge api lookup GetNumGroupMembers   does this API exist on 3.3.5a?
  forge doctor                     what is installed and configured

Addons found: {names}
Live testing: {setup}
Guide: docs/getting-started.md    Everything Forge does: REQUIREMENTS.md"""


def print_list(addons: list[Path]) -> None:
    if not addons:
        print("No addons yet. Start one with: forge new MyAddon")
        return
    print(f"{'Addon':22} {'Spec files':>10} {'Live plans':>10}  Folder")
    for addon in addons:
        s = addon_summary(addon)
        print(f"{s['addon']:22} {s['spec_files']:>10} {s['plans']:>10}  {s['path']}")
    print("\nTest one: forge test <Addon>    (add --live --approve-fixtures for the live plans)")


def print_result(result: dict) -> None:
    check, specs = result["check"], result["specs"]
    print(f"{result['addon']}")
    note = f" ({len(check['warnings'])} warning(s))" if check["warnings"] else ""
    print(f"  1. Static check   {'ok' if check['passed'] else 'FAILED'}{note}")
    for error in check["errors"][:10]:
        print(f"       {error}")
    if specs is None:
        print("  2. Offline specs  skipped (fix the static check first)")
    else:
        lost = f"; {len(specs['not_loaded'])} file(s) did not load" if specs.get("not_loaded") else ""
        print(f"  2. Offline specs  {'ok' if specs['status'] == 'passed' else 'FAILED'} "
              f"({specs['passed']}/{specs['tests']} tests in {specs['files']} file(s){lost})")
        for line in specs["failed"][:15]:
            print(f"       {line}")
        if specs["failed"]:
            print(f"       details: forge spec {result['addon']}")
        if specs.get("subset"):
            print(f"       subset: only {', '.join(specs['subset'])}; not a full offline pass")
    plans = result["plans"]
    if not plans:
        print("  3. Live plans     none (copy examples/forge-example-scenario.json beside the addon)")
        return
    print(f"  3. Live plans     {len(plans)}, not run (add --live --approve-fixtures; they change the test realm)")
    for plan in plans:
        extra = ", ".join(filter(None, [", ".join(plan["fixtures"]), "two players" if plan["two_players"] else ""]))
        print(f"       {plan['plan']}: {plan['checks']} checks, {plan['steps']} steps{' (' + extra + ')' if extra else ''}")


def print_live(results: list[dict]) -> None:
    print("\nLive plans (headless browser client):")
    for r in results:
        if r.get("summary"):   # FR-6.15: Forge's own account of the run
            print("\n".join("  " + line for line in r["summary"].splitlines()))
            continue
        line = f"  {r['status'].upper():20} {r['plan']}"
        if r.get("run_id"):
            line += f"  {r['checks']} checks, run {r['run_id']}" + (f", lane {r['lane']}" if r.get("lane") else "")
        if r.get("error"):
            line += f"\n                       {r.get('stage') or ''}: {r['error']}"
        print(line)
    page = next((r["overview"] for r in results if r.get("overview")), None)
    if page:
        print(f"\n  Overview of all plans: {page}")
