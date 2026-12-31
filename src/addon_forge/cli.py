"""Addon Forge CLI: create, check, spec and accept WoW 3.3.5a addons."""
import argparse
import json
from pathlib import Path
import shutil
import sys

from . import __version__
from .config import load_config
from .validate import check_addon, is_valid
from .vault import SLOTS


def make_parser():
    parser = argparse.ArgumentParser(prog="forge", description="WotLK 3.3.5a addon workbench")
    parser.add_argument("--config", type=Path, default=None,
                        help="Default: forge.local.toml when it exists, else forge.toml")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command")
    test = sub.add_parser("test", help="Test an addon: static check + offline specs; --live adds its live plans")
    test.add_argument("addon", nargs="?", help="Addon name (examples/, projects/) or folder; none lists them")
    test.add_argument("--live", action="store_true", help="Also run the addon's live plans in the browser client")
    test.add_argument("--approve-fixtures", action="store_true", help="Human approval: live plans change the test realm")
    test.add_argument("--plan", help="Only the live plans whose file name contains this")
    test.add_argument("--affected", action="store_true",
                      help="With --live: only the plans a change touches (FR-17.10); see forge agent affected")
    test.add_argument("--since", metavar="REF", help="With --affected: compare with this git ref "
                      "(default: where the branch left main)")
    test.add_argument("--lanes", type=int, default=None,
                      help="Browser clients at once (default: 2 when [browser] lanes names one, else 1)")
    test.add_argument("--file", action="append", dest="files", metavar="NAME",
                      help="Only this spec file (tests/NAME.spec.lua); repeat for more. Not with --live")
    test.add_argument("--jobs", type=int, default=None, metavar="N",
                      help="Spec worker processes (default: FORGE_SPEC_JOBS, else one per CPU core)")
    test.add_argument("--json", action="store_true", help="Print the full JSON result")
    sub.add_parser("doctor", help="What is installed and configured")
    check = sub.add_parser("check", help="Static checks: TOC, Lua 5.1 syntax, 3.3.5a API use")
    check.add_argument("addon", type=Path, help="Addon name (examples/, projects/) or folder")
    spec = sub.add_parser("spec", help="Run offline headless specs (addon/tests/*.spec.lua)")
    spec.add_argument("addon", type=Path, help="Addon name (examples/, projects/) or folder")
    spec.add_argument("--file", action="append", dest="files", metavar="NAME",
                      help="Only this spec file (tests/NAME.spec.lua); repeat for more")
    spec.add_argument("--jobs", type=int, default=None, metavar="N",
                      help="Spec worker processes (default: FORGE_SPEC_JOBS, else one per CPU core)")
    spec.add_argument("--json", action="store_true", help="Print the full JSON result")
    new = sub.add_parser("new", help="Create an addon skeleton, offline spec and acceptance plan")
    new.add_argument("name")
    new.add_argument("--notes", default="Created with Addon Forge")
    new.add_argument("--character", default="Test")
    new.add_argument("--root", type=Path, default=Path("projects"))
    api = sub.add_parser("api", help="WoW 3.3.5a API knowledge")
    api_sub = api.add_subparsers(dest="action", required=True)
    lookup = api_sub.add_parser("lookup", help="Does a global or Widget:Method exist on 3.3.5a?")
    lookup.add_argument("names", nargs="+")
    api_sub.add_parser("fonts", help="Record the client's font object sizes for offline layout (wow/api/fonts.json)")
    rel = sub.add_parser("release", help="Run every live plan of an addon, then tag its wow-addons commit and sync the website bundle (no push)")
    rel.add_argument("addon", type=Path, help="Addon folder in your wow-addons checkout, e.g. RaidLedger")
    rel.add_argument("--approve-fixtures", action="store_true", help="Run the live plans, then write the tag and the website branch")
    rel.add_argument("--only-new-since", metavar="REF",
                     help="Run only the plans covering requirements new or changed since this wow-addons commit (FR-15.7)")
    mcp = sub.add_parser("mcp", help="Serve Forge tools to an agent over MCP (stdio)")
    mcp.add_argument("--projects", type=Path, default=Path("projects"))
    mcp.add_argument("--allow-fixtures", action="store_true",
                     help="Human approval for live plan runs on the disposable realm")
    client = sub.add_parser("client", help="The test accounts the browser backend logs in with")
    client_sub = client.add_subparsers(dest="action", required=True)
    login = client_sub.add_parser("login", help="Store a test account in the OS vault (Windows Credential Manager, Secret Service)")
    login.add_argument("mode", choices=["save"])
    login.add_argument("--account", help="Test-only realm account name")
    login.add_argument("--slot", choices=list(SLOTS), default="main",
                       help="Credential slot: main test character, or the second player (member)")
    browser = sub.add_parser("browser", help="The browser backend: wotlk-client in a headless Chromium (FR-16)")
    browser.add_argument("action", choices=["setup"])
    browser.add_argument("--approve-local-setup", action="store_true", help="Clone, install and generate; without it only preview")
    browser.add_argument("--install-prereqs", action="store_true", help="Opt in to winget installing Node when missing")
    setup = sub.add_parser("setup", help="Everything live tests need, in one command (FR-17.7)")
    setup.add_argument("--wow", type=Path, default=None, help="Your 3.3.5a client folder (default: search the drives)")
    setup.add_argument("--test-wow", type=Path, default=None, help="Forge's test copy (default: <client>-Forge-Test)")
    setup.add_argument("--realm-dir", type=Path, default=None, help="AzerothCore checkout (default: beside Forge)")
    setup.add_argument("--approve-local-setup", action="store_true",
                       help="Do it, including one live check plan; without it only preview")
    setup.add_argument("--install-prereqs", action="store_true", help="Let winget install Node when missing")
    local = sub.add_parser("local-realm", help="Set up a separate local AzerothCore test realm")
    local.add_argument("action", choices=["setup", "start", "status", "logs", "console", "stop", "create-account",
                                          "create-player", "create-member", "create-lanes"])
    local.add_argument("--count", type=int, default=1, help="create-lanes: how many extra lanes (FR-16.22)")
    local.add_argument("--members", action="store_true",
                       help="create-lanes: also a second player per lane, for two-player plans")
    local.add_argument("--account-name", help="Local realm account name (password prompted securely)")
    local.add_argument("--character", help="create-player: the character name (the plans use it)")
    local.add_argument("--slot", choices=list(SLOTS), default="main",
                       help="create-player: the plans' own character (main), the second player (member) "
                            "or a lane (lane2-lane40)")
    local.add_argument("--source-wow", type=Path, help="Original WoW client directory (read-only)")
    local.add_argument("--test-wow", type=Path, help="New isolated WoW test copy")
    local.add_argument("--realm-dir", type=Path, help="AzerothCore checkout directory")
    local.add_argument("--locale", default=None, help="WoW locale (enUS, deDE, ...)")
    local.add_argument("--approve-local-setup", action="store_true")
    local.add_argument("--db-port", type=int, help="Host-side MySQL port, e.g. 13306")
    local.add_argument("--approve-port-change", action="store_true")
    local.add_argument("--adopt-existing-test-wow", action="store_true",
                       help="Explicitly reuse an existing separate WoW copy")
    local.add_argument("--build-realm", action="store_true",
                       help="setup: build the realm images here instead of pulling the CI-built ones (FR-11.14)")
    agent = sub.add_parser("agent", help="Live acceptance runs and realm fixtures for agents")
    agent_sub = agent.add_subparsers(dest="action", required=True)
    session = agent_sub.add_parser("session", help="Run bounded addon plans live in the browser client; "
                                   "plans that share a login run in one client (FR-16.19)")
    session.add_argument("plan", type=Path, nargs="+")
    session.add_argument("--approve-fixtures", action="store_true")
    session.add_argument("--lanes", type=int, default=1,
                         help="Run on up to N browser clients at once; lanes 2+ come from [browser] lanes (FR-16.21)")
    session.add_argument("--against", metavar="REF",
                         help="Counter-check: run the plan again on its addons as committed at REF (FR-6.17)")
    affected_cmd = agent_sub.add_parser("affected", help="List the plans a change affects (FR-16.18); starts nothing")
    affected_cmd.add_argument("--since", help="Git ref to compare with (default: where the branch left origin/main)")
    affected_cmd.add_argument("--covers", nargs="+", default=None, help="Keep plans covering these requirement IDs")
    affected_cmd.add_argument("--plans", type=Path, default=None, help="Folder to search for plans (default: the repo)")
    workflow = agent_sub.add_parser("run-plan", help="Review or execute a bounded addon acceptance plan")
    workflow.add_argument("plan", type=Path)
    workflow.add_argument("--approve-fixtures", action="store_true")
    fixture = agent_sub.add_parser("realm-fixture", help="Run an approved official AzerothGhost fixture")
    fixture.add_argument("scenario", choices=["create-character", "login-world", "teleport"])
    fixture.add_argument("--realm-dir", type=Path)
    fixture.add_argument("--approve-fixtures", action="store_true")
    realm = sub.add_parser("realm")
    realm.add_argument("action", choices=["up", "down", "status"])
    return parser


def _print_specs(result: dict) -> None:
    for run in result["runs"]:
        label = (run["spec"] or "load smoke") + (f" [{run['locale']}]" if run.get("locale") else "")
        print(f"{run['status'].upper():7} {label}")
        for error in run["load_errors"] + run["errors"]:
            print("        " + error.replace("\n", "\n        "))
        for test in run["tests"]:
            mark = "ok  " if test.get("status") == "passed" else "FAIL"
            print(f"  {mark} {test['name']}")
            if test.get("status") != "passed":
                for line in [test.get("error") or ""] + test.get("errors", []):
                    if line:
                        print("        " + line.replace("\n", "\n        "))
        for d in run["diagnostics"]:
            if d["severity"] != "info" or run["status"] != "passed":
                print(f"  {d['severity'].upper()}: {d['where']}: {d['message']}")
    failed = "" if result["status"] == "passed" else "FAILED: "
    if result.get("not_loaded"):   # the counts below know only the tests that were registered (FR-4.18)
        failed += f"{', '.join(result['not_loaded'])} did not load, so some tests never ran. "
    print(f"{failed}{result['passed']}/{result['tests']} spec tests passed in {result['specs']} spec file(s). {result['note']}")
    if result.get("subset"):
        print("SUBSET run: run without --file before calling the addon done.")


def main(argv=None) -> int:
    from .workbench import default_config
    args = make_parser().parse_args(argv)
    explicit_config = args.config
    args.config = args.config or default_config()
    try:
        if args.command in ("check", "spec", "release"):
            from .workbench import resolve_addon
            args.addon = resolve_addon(args.addon)   # a folder, or a name under examples/ or projects/
        if args.command is None:
            from .workbench import overview
            print(overview(args.config))
            return 0
        if args.command == "test":
            from . import workbench
            if not args.addon:
                workbench.print_list(workbench.find_addons())
                return 0
            addon = workbench.resolve_addon(args.addon)
            if args.files and args.live:   # FR-4.17: live plans need the full offline suite
                print("--file runs a subset of the specs; live plans need them all: leave out --file",
                      file=sys.stderr)
                return 2
            if args.since and not args.affected or args.affected and not args.live:
                print("--since needs --affected, and --affected needs --live", file=sys.stderr)
                return 2
            # FR-17.10: an unknown ref fails before anything runs.
            selection = workbench.affected_plans(addon, args.since) if args.affected else None
            result = workbench.test_addon(addon, args.files, jobs=args.jobs)
            if selection is not None:
                result["affected"] = selection
            if args.live and args.approve_fixtures and result["status"] == "passed":
                if selection is None or selection["run"]:
                    result["live"] = workbench.run_live(
                        load_config(args.config), addon, plan_filter=args.plan, lanes=args.lanes,
                        plans=None if selection is None else selection["run"])
                    if any(r["status"] != "passed" for r in result["live"]):
                        result["status"] = "failed"
            if args.json:
                print(json.dumps(result, indent=2))
            else:
                workbench.print_result(result)
                if selection is not None:
                    workbench.print_affected(selection)
                    if not selection["run"]:
                        print(f"\nNo live plan of {addon.name} is affected by the change: nothing started")
                if result.get("live"):
                    workbench.print_live(result["live"])
                elif args.live and not args.approve_fixtures:
                    print("\nLive plans need your approval, because they change the test realm: "
                          "add --approve-fixtures")
                elif args.live and (selection is None or selection["run"]):
                    print("\nLive plans not run: fix the check and specs first")
            return 0 if result["status"] == "passed" else 1
        if args.command == "check":
            diagnostics = check_addon(args.addon)
            for d in diagnostics:
                print(f"{d.severity.upper()}: {d.message}")
            if is_valid(diagnostics):
                print("Static checks passed (this does not prove in-client correctness)")
                return 0
            return 1
        if args.command == "spec":
            from .headless import run_specs
            result = run_specs(args.addon, args.files, jobs=args.jobs)
            if args.json:
                print(json.dumps(result, indent=2))
            else:
                _print_specs(result)
            return 0 if result["status"] == "passed" else 1
        if args.command == "new":
            from .scaffold import new_addon
            print(json.dumps(new_addon(args.name, root=args.root, character=args.character,
                                       notes=args.notes), indent=2))
            return 0
        if args.command == "api" and args.action == "lookup":
            from .wowapi import lookup
            results = [lookup(name) for name in args.names]
            print(json.dumps(results, indent=2))
            return 0 if all(r["exists"] is not False for r in results) else 1
        if args.command == "api" and args.action == "fonts":
            from .client_fonts import FONTS_PATH, record
            cfg = load_config(args.config)
            if cfg.browser_client_dir is None:
                raise ValueError("Set [browser] client_dir in forge.local.toml (the wotlk-client checkout reads the client files)")
            fonts = record(cfg.browser_client_dir, cfg.wow_dir, cfg.browser_locale)
            print(json.dumps({"fonts": len(fonts), "written": str(FONTS_PATH),
                              "sizes": {n: fonts[n]["size"] for n in ("GameFontNormal", "GameFontNormalSmall",
                                        "GameFontNormalLarge", "ChatFontNormal") if n in fonts}}, indent=2))
            return 0
        if args.command == "release":
            from .release import release
            result = release(load_config(args.config), args.addon, approve=args.approve_fixtures,
                             only_new_since=args.only_new_since)
            print(json.dumps(result, indent=2))
            return 0 if result["status"] in ("plan_only", "released") else 1
        if args.command == "mcp":
            from .mcp_server import serve
            return serve(args.projects, args.config, allow_fixtures=args.allow_fixtures)
        if args.command == "agent":
            from .agent_realm import run_realm_smoke
            if args.action == "session":
                if args.against is not None:
                    if len(args.plan) != 1 or args.lanes != 1:
                        print("forge: --against counter-checks one plan, without --lanes", file=sys.stderr)
                        return 1
                    from .counter_check import counter_check
                    result = counter_check(load_config(args.config), args.plan[0], args.against,
                                           approve=args.approve_fixtures)
                    print(json.dumps(result, indent=2, default=str))
                    old = (result.get("against") or {}).get("result") or {}
                    lines = [x for x in (result.get("summary"), old.get("summary")) if x]
                    if "counter_check" in result:
                        lines.append(f"counter-check against {result['against']['commit'][:12]}: {result['counter_check']}")
                    if lines:   # FR-6.15
                        print("\n" + "\n".join(lines), file=sys.stderr)
                    return 0 if result.get("counter_check") == "failed_as_expected" or result["status"] == "plan_only" else 1
                if len(args.plan) == 1 and args.lanes == 1:
                    from .agent_session import run_session
                    result = run_session(load_config(args.config), args.plan[0],
                                         approve=args.approve_fixtures)
                    print(json.dumps(result, indent=2))
                    if result.get("summary"):   # FR-6.15: on standard error, so standard output stays JSON
                        print("\n" + result["summary"], file=sys.stderr)
                    return 0 if result["status"] in ("plan_only", "passed") else 1
                from .browser_session import run_browser_batch, run_browser_lanes
                if args.lanes == 1:
                    results = run_browser_batch(load_config(args.config), args.plan, approve=args.approve_fixtures)
                else:
                    results = run_browser_lanes(load_config(args.config), args.plan, lanes=args.lanes,
                                                approve=args.approve_fixtures)
                summary = [{"plan": str(path), "status": r.get("status"), "run_id": r.get("run_id"),
                            "lane": (r.get("lane") or {}).get("index"),
                            "stage": r.get("stage"), "error": r.get("error"),
                            "total": (r.get("timings") or {}).get("total")} for path, r in zip(args.plan, results)]
                from .run_report import overview
                page = overview(results, "Forge live run: " + ", ".join(p.name for p in args.plan[:3])
                                + (f" and {len(args.plan) - 3} more" if len(args.plan) > 3 else ""))
                print(json.dumps({"plans": summary, "overview": str(page) if page else None, "results": results},
                                 indent=2, default=str))
                lines = [r["summary"] for r in results if r.get("summary")]   # FR-6.15
                if page:
                    lines.append(f"overview: {page}")
                if lines:
                    print("\n" + "\n".join(lines), file=sys.stderr)
                return 0 if all(r["status"] in ("plan_only", "passed") for r in results) else 1
            if args.action == "affected":
                import subprocess
                from .affected import affected
                from .scenario_plan import REQUIREMENT_ID
                bad = [c for c in args.covers or [] if not REQUIREMENT_ID.fullmatch(c)]
                if bad:
                    raise ValueError(f"--covers takes requirement IDs such as FR-RL-038, not {bad}")
                base = (args.plans or Path.cwd()).resolve()
                repo = Path(subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=base, check=True,
                                           capture_output=True, text=True).stdout.strip())
                print(json.dumps(affected(repo, since=args.since, plans_dir=args.plans, covers=args.covers), indent=2))
                return 0
            if args.action == "run-plan":
                from .agent_workflow import run_plan
                result = run_plan(load_config(args.config), args.plan,
                                  approve=args.approve_fixtures)
                print(json.dumps(result, indent=2))
                return 0 if result["status"] in ("plan_only", "passed") else 1
            root = args.realm_dir or (Path.cwd().parent / "azerothcore-wotlk")
            result = run_realm_smoke(root, scenario=args.scenario, approve=args.approve_fixtures)
            print(json.dumps(result, indent=2))
            return 0 if result["status"] in ("plan_only", "passed") else 1
        if args.command == "browser":
            from .browser_setup import setup as browser_setup
            result = browser_setup(load_config(args.config), approve=args.approve_local_setup,
                                   install_prereqs=args.install_prereqs)
            print(json.dumps(result, indent=2))
            return 0 if result["status"] in ("plan_only", "ready") else 1
        if args.command == "setup":
            from .forge_setup import run as forge_setup
            result = forge_setup(wow=args.wow, config=explicit_config or Path("forge.local.toml"), test_wow=args.test_wow,
                                 realm=args.realm_dir, approve=args.approve_local_setup,
                                 install_prereqs=args.install_prereqs)
            print(json.dumps(result, indent=2, default=str))
            if result.get("total_seconds") is not None:
                print(f"\nforge setup: {result['status']} in {result['total_seconds'] / 60:.1f} minutes "
                      + ", ".join(f"{k} {v:.0f}s" for k, v in result["timings"].items()), file=sys.stderr)
            return 0 if result["status"] in ("plan_only", "ready") else 1
        if args.command == "local-realm":
            from .local_realm import setup, operate, start_existing
            realm = args.realm_dir or (Path.cwd().parent / "azerothcore-wotlk")
            if args.action == "create-lanes":
                from . import local_account
                lanes = (local_account.create_lanes(load_config(args.config), args.count, members=True)
                         if args.members else local_account.create_lanes(load_config(args.config), args.count))
                print("Lanes ready (passwords only in the vault). Put this under [browser] in forge.local.toml:")
                print("lanes = [" + ", ".join(f'"{local_account.lane_entry(lane)}"' for lane in lanes) + "]")
                return 0
            if args.action in ("create-player", "create-member"):
                from .local_account import create_member_account
                slot = "member" if args.action == "create-member" else args.slot
                if not args.account_name or not args.character:
                    raise ValueError("Supply --account-name and --character (the password is generated "
                                     "and stored in the OS vault, never shown)")
                name = create_member_account(load_config(args.config), args.account_name, args.character,
                                             slot=slot)
                print(f"Created {args.account_name.upper()} with character {name}; credentials saved in the "
                      f"{slot} slot.")
                return 0
            if args.action == "create-account":
                from .local_account import create_test_account
                if not args.account_name:
                    raise ValueError("Supply --account-name (password is prompted privately)")
                from .local_realm import verify_azerothcore_checkout, check_tools, check_compose
                if not verify_azerothcore_checkout(realm):
                    raise RuntimeError("No official AzerothCore checkout found")
                check_tools()
                check_compose(realm)
                create_test_account(args.account_name)
                return 0
            if args.action == "setup":
                if not args.test_wow:
                    raise ValueError("Supply --test-wow for local-realm setup")
                setup(args.source_wow, args.test_wow, realm, args.locale,
                      Path("forge.local.toml"), approve=args.approve_local_setup,
                      adopt_existing=args.adopt_existing_test_wow, build_realm=args.build_realm)
                return 0
            if args.action == "start":
                return start_existing(realm, db_port=args.db_port,
                                      approve_port_change=args.approve_port_change,
                                      approve=args.approve_local_setup)
            return operate(args.action, realm)
        if args.command == "doctor" and not args.config.is_file():   # a fresh checkout (NFR-1.11)
            cfg = None
        else:
            cfg = load_config(args.config)
        if args.command == "doctor":
            requirements = [("Python", "python" if sys.platform == "win32" else "python3"), ("Node", "node"),
                            ("Docker", "docker"), ("Go (optional)", "go")]   # fixtures run Go in Docker (FR-10.21)
            for key, binary in requirements:
                print(f"{key:20} {shutil.which(binary) or 'NOT FOUND'}")
            try:
                from .lua51 import runtime
                print(f"{'Embedded Lua':20} {runtime(encoding='utf-8').eval('_VERSION')} (lupa)")
            except (ImportError, RuntimeError):
                print(f"{'Embedded Lua':20} NOT FOUND (pip install -e .)")
            from .wowapi import DUMP_PATH, known_globals
            dump = known_globals()
            print(f"{'3.3.5a API dump':20} {f'{len(dump)} globals' if dump else 'none in wow/api/'}")
            if cfg is None:
                print("Live testing: not configured (no forge.local.toml): run forge setup "
                      "(docs/getting-started.md, step 5)")
                return 0
            print(f"WoW directory: {cfg.wow_dir} | exists: {cfg.wow_dir.is_dir()}")
            print(f"Browser client: {cfg.browser_client_dir or 'not configured (forge browser setup)'}")
            print(f"Realm source: {cfg.realm_dir or 'not configured'}")
            return 0
        if args.command == "client" and args.action == "login":
            from .vault import save_credentials
            if not args.account:
                raise ValueError("Supply --account for client login save")
            save_credentials(cfg.wow_dir, args.account, slot=args.slot)
            return 0
        if args.command == "realm":
            import subprocess
            if not cfg.realm_dir or not (cfg.realm_dir / "docker-compose.yml").exists() and not (cfg.realm_dir / "compose.yml").exists() and not (cfg.realm_dir / "compose.yaml").exists():
                raise ValueError("[realm] source_dir must point to an existing AzerothCore Docker Compose checkout")
            command = {"up": ["up", "-d", "--build"], "down": ["down"], "status": ["ps"]}[args.action]
            return subprocess.run(["docker", "compose", *command], cwd=cfg.realm_dir, check=False).returncode
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"forge: {exc}", file=sys.stderr)
        return 2
    return 1


if __name__ == "__main__":
    sys.exit(main())
