"""`forge setup`: everything live tests need, in one command (REQUIREMENTS.md FR-17.7, NFR-1.14).

It strings together the existing steps (local-realm setup, the test players, a lane player, browser
setup, the client's font sizes) and writes every line of forge.local.toml they need. Each step is
skipped when it is already done, so an interrupted setup resumes. Without approval it only says what
it would do (SECURITY.md SC-001); with it, the human also approves the one live plan at the end.
"""
from __future__ import annotations

import contextlib
import json
import re
import string
import struct
import subprocess
import sys
import time
import tomllib
from pathlib import Path

from .run_report import progress

VERSION = "3.3.5"        # any 3.3.5 build counts; the build number is not checked (FR-17.7)
TEST_MARKER = ".addon-forge-test-copy.json"
BROWSER_LOCALES = ("deDE", "enGB")
PLAYERS = (("main", "FORGETEST", "Test"), ("member", "FORGEMEMBER", "Raidmember"))
CHECK_PLAN = Path(__file__).resolve().parents[2] / "examples" / "forge-example-scenario.json"
REALM_WAIT = 900        # seconds the first start may import the databases
SEARCH_DIRS = ("", "Games", "Spiele", "Program Files", "Program Files (x86)")


# --- the client -------------------------------------------------------------------------------

def file_version(exe: Path) -> str | None:
    """The file version in a Windows executable's version resource (VS_FIXEDFILEINFO)."""
    try:
        data = exe.read_bytes()
    except OSError:
        return None
    at = data.find(b"\xbd\x04\xef\xfe")
    if at < 0 or len(data) < at + 16:
        return None
    _, _, ms, ls = struct.unpack_from("<4I", data, at)
    return f"{ms >> 16}.{ms & 0xFFFF}.{ls >> 16}.{ls & 0xFFFF}"


def _exe(folder: Path) -> Path | None:
    for name in ("Wow.exe", "WoW.exe", "wow.exe"):
        if (folder / name).is_file():
            return folder / name
    return None


def is_client(folder: Path) -> bool:
    """A 3.3.5 client that is not one of Forge's own test copies."""
    exe = _exe(folder)
    return exe is not None and not (folder / TEST_MARKER).exists()         and (file_version(exe) or "").startswith(VERSION + ".")


def search_roots() -> list[Path]:
    """Windows: every drive. Elsewhere: the home folder (and its Games folder) and /opt (FR-17.9)."""
    if sys.platform != "win32":
        return [root for root in (Path.home(), Path("/opt")) if root.is_dir()]
    return [Path(f"{letter}:/") for letter in string.ascii_uppercase if Path(f"{letter}:/").exists()]


def find_clients(roots: list[Path] | None = None) -> list[Path]:
    """3.3.5 clients in each root, its Games and Program Files folders, one folder deep (FR-17.7)."""
    found: list[Path] = []
    for root in roots if roots is not None else search_roots():
        for sub in SEARCH_DIRS:
            base = root / sub if sub else root
            try:
                children = [base, *sorted(p for p in base.iterdir() if p.is_dir())]
            except OSError:
                continue
            for folder in children:
                try:
                    if folder.resolve() not in found and is_client(folder):
                        found.append(folder.resolve())
                except OSError:
                    continue
    return found


def client_locale(wow: Path) -> str:
    """The locale the client's Data folder holds; wotlk-client runs deDE and enGB."""
    held = sorted(p.name for p in (wow / "Data").iterdir() if p.is_dir() and re.fullmatch(r"[a-z]{2}[A-Z]{2}", p.name)) \
        if (wow / "Data").is_dir() else []
    usable = [name for name in held if name in BROWSER_LOCALES]
    if not usable:
        raise ValueError(f"{wow} holds the locale(s) {held or 'none'}; live tests need a deDE or enGB client "
                         "(the locales wotlk-client runs)")
    return usable[0]


# --- forge.local.toml -------------------------------------------------------------------------

def set_toml(path: Path, section: str, key: str, literal: str) -> None:
    """Set `key = literal` in `[section]`, keeping every other line; the result must still parse."""
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    lines = text.splitlines()
    header = re.compile(r"^\s*\[([^\]]+)\]\s*$")
    start = next((i for i, line in enumerate(lines) if (m := header.match(line)) and m.group(1).strip() == section), None)
    line = f"{key} = {literal}"
    if start is None:
        if lines and lines[-1].strip():
            lines.append("")
        lines += [f"[{section}]", line]
    else:
        end = next((i for i in range(start + 1, len(lines)) if header.match(lines[i])), len(lines))
        own = next((i for i in range(start + 1, end) if re.match(rf"^\s*{re.escape(key)}\s*=", lines[i])), None)
        if own is not None:
            lines[own] = line
        else:
            last = max([i for i in range(start, end) if lines[i].strip()] or [start])
            lines.insert(last + 1, line)
    new = "\n".join(lines) + "\n"
    tomllib.loads(new)          # never leave a file Forge cannot read
    path.write_text(new, encoding="utf-8")


def _toml(path: Path) -> dict:
    if not path.is_file():
        return {}
    with path.open("rb") as stream:
        return tomllib.load(stream)


# --- the steps --------------------------------------------------------------------------------

def _port_open(port: int) -> bool:
    from .browser_setup import _port_open as open_
    return open_(port)


def _has_slot(cfg, slot: str) -> bool:
    from .vault import _credentials
    try:
        _credentials(cfg.wow_dir, slot)
        return True
    except RuntimeError:
        return False


def _node_ok() -> bool:
    from .browser_setup import NODE_MINIMUM, _node_version
    version = _node_version(subprocess.run)
    return version is not None and version >= NODE_MINIMUM


def _browser_current(cfg) -> bool:
    from .browser_client import PINNED_COMMIT
    checkout = cfg.browser_client_dir
    if checkout is None or not (checkout / "node_modules").is_dir():
        return False
    head = subprocess.run(["git", "-C", str(checkout), "rev-parse", "HEAD"], capture_output=True, text=True)
    return head.returncode == 0 and head.stdout.strip() == PINNED_COMMIT


def _ask(question: str) -> bool:
    if not sys.stdin or not sys.stdin.isatty():
        return False
    return input(f"{question} [y/N] ").strip().lower() in ("y", "yes", "j", "ja")


def _live_check(cfg, plan: Path) -> dict:
    from .browser_session import run_browser_session
    return run_browser_session(cfg, plan, approve=True, entry="cli")


def _ops() -> dict:
    from . import local_account, local_realm
    from .browser_setup import setup as browser_setup
    from .client_fonts import FONTS_PATH, record
    return {
        "realm_setup": lambda source, test, realm, locale, config: local_realm.setup(
            source, test, realm, locale, config, approve=True, adopt_existing=False),
        "create_player": lambda cfg, account, character, slot: local_account.create_member_account(
            cfg, account, character, slot=slot),
        "create_lanes": lambda cfg: local_account.create_lanes(cfg, 1),
        "browser_setup": lambda cfg, install: browser_setup(cfg, approve=True, install_prereqs=install),
        "fonts": lambda cfg: record(cfg.browser_client_dir, cfg.wow_dir, cfg.browser_locale),
        "fonts_done": lambda: FONTS_PATH.is_file(),
        "port_open": _port_open, "has_slot": _has_slot, "node_ok": _node_ok, "browser_current": _browser_current,
        "live_check": _live_check, "ask": _ask, "sleep": time.sleep, "clock": time.monotonic,
    }


def _quote(path: Path) -> str:
    return json.dumps(Path(path).as_posix())


def run(*, wow: Path | None = None, config: Path = Path("forge.local.toml"), test_wow: Path | None = None,
        realm: Path | None = None, approve: bool = False, install_prereqs: bool = False,
        ops: dict | None = None, roots: list[Path] | None = None) -> dict:
    """Preview, or with approval do, every step live tests need (FR-17.7)."""
    from .config import load_config
    ops = {**_ops(), **(ops or {})}
    config = config.expanduser().resolve()
    existing = _toml(config)
    have_wow = (existing.get("client") or {}).get("wow_dir")
    copy = Path(have_wow).expanduser().resolve() if have_wow else None
    if copy is not None and not (copy / TEST_MARKER).is_file():
        copy = None
    if wow is None and copy is not None:   # a marked test copy needs no source client (FR-17.7)
        source = json.loads((copy / TEST_MARKER).read_text(encoding="utf-8")).get("source")
        wow = Path(source) if source and is_client(Path(source)) else None
    elif wow is None:
        clients = find_clients(roots)
        if not clients:
            raise ValueError("No 3.3.5 client found; name its folder with --wow")
        if len(clients) > 1:
            raise ValueError("Several 3.3.5 clients found; pick one with --wow: "
                             + ", ".join(str(c) for c in clients))
        wow = clients[0]
    if wow is not None:
        wow = wow.expanduser().resolve()
        if not is_client(wow):
            raise ValueError(f"{wow} holds no 3.3.5 client (Wow.exe with file version {VERSION}.x)")
    test_wow = (test_wow or copy or wow.with_name(wow.name + "-Forge-Test")).expanduser().resolve()
    configured = (existing.get("browser") or {}).get("locale")
    locale = configured if configured in BROWSER_LOCALES else client_locale(wow or test_wow)
    realm = (realm or Path((existing.get("realm") or {}).get("source_dir") or
                           Path(__file__).resolve().parents[3] / "azerothcore-wotlk")).expanduser().resolve()

    def cfg():
        return load_config(config)

    def realm_done() -> bool:
        return bool(have_wow) and config.is_file() and (test_wow / TEST_MARKER).is_file() \
            and ops["port_open"](3724) and ops["port_open"](8085)

    def players_done() -> bool:
        return config.is_file() and all(ops["has_slot"](cfg(), slot) for slot, _, _ in PLAYERS)

    def lanes_done() -> bool:
        return config.is_file() and bool(cfg().browser_lanes) and all(
            ops["has_slot"](cfg(), slot) for slot, _ in cfg().browser_lanes)

    def browser_done() -> bool:
        return config.is_file() and ops["browser_current"](cfg())

    def do_realm():
        with contextlib.redirect_stdout(sys.stderr):   # standard output stays the JSON result
            ops["realm_setup"](wow, test_wow, realm, locale, config)
        set_toml(config, "client", "automation_backend", '"browser"')
        set_toml(config, "browser", "locale", json.dumps(locale))
        deadline = ops["clock"]() + REALM_WAIT
        while not (ops["port_open"](3724) and ops["port_open"](8085)):
            if ops["clock"]() > deadline:
                raise RuntimeError(f"The realm did not answer on 127.0.0.1:3724/8085 within {REALM_WAIT // 60} "
                                   "minutes (forge local-realm logs)")
            ops["sleep"](10)

    def do_players():
        for slot, account, character in PLAYERS:
            if not ops["has_slot"](cfg(), slot):
                ops["create_player"](cfg(), account, character, slot)

    def do_lanes():
        lanes = ops["create_lanes"](cfg())
        set_toml(config, "browser", "lanes", "[" + ", ".join(json.dumps(f"{s}:{c}") for s, c in lanes) + "]")

    def do_browser():
        install = install_prereqs
        if not ops["node_ok"]() and not install:
            install = ops["ask"]("Node is missing or too old. May winget install Node LTS?")
            if not install:
                raise RuntimeError("Live tests need Node; install it, or rerun with --install-prereqs")
        from .browser_setup import DEFAULT_CHECKOUT
        checkout = cfg().browser_client_dir or DEFAULT_CHECKOUT
        set_toml(config, "browser", "client_dir", _quote(checkout))
        result = ops["browser_setup"](cfg(), install)
        if result.get("status") != "ready":
            raise RuntimeError("browser setup: " + "; ".join(result.get("problems") or [str(result)]))

    def do_fonts():
        try:
            ops["fonts"](cfg())
        except Exception as exc:   # FR-3.6 is optional: offline specs fall back to the standard sizes
            progress(f"setup: font sizes not recorded ({exc}); offline specs use the standard sizes")

    steps = [
        ("realm", f"realm in {realm} and test copy {test_wow} of {wow or 'its source'} ({locale})", realm_done, do_realm),
        ("players", "test players FORGETEST/Test (main) and FORGEMEMBER/Raidmember (member)", players_done, do_players),
        ("lanes", "one lane player (FORGELANE2/Laneaa) for two browser clients at once", lanes_done, do_lanes),
        ("browser", "browser client (wotlk-client, Node packages, Chromium)", browser_done, do_browser),
        ("fonts", "the client's font sizes for offline layout", ops["fonts_done"], do_fonts),
    ]
    plan = [{"step": name, "what": what, "done": bool(done())} for name, what, done, _ in steps]
    if not approve:
        return {"status": "plan_only", "client": str(wow) if wow else None, "test_copy": str(test_wow), "realm": str(realm),
                "locale": locale, "config": str(config), "steps": plan,
                "check": f"forge doctor checks and the live plan {CHECK_PLAN.name}",
                "next": "rerun with --approve-local-setup (it also approves that one live plan)"}

    started = ops["clock"]()
    timings: dict[str, float] = {}
    for name, what, done, do in steps:
        if done():
            progress(f"setup: {name} already done")
            timings[name] = 0.0
            continue
        progress(f"setup: {what}")
        began = ops["clock"]()
        do()
        timings[name] = round(ops["clock"]() - began, 1)
    progress("setup: checking (doctor and one live plan)")
    began = ops["clock"]()
    problems = doctor_problems(cfg(), ops)
    check = None
    if not problems:
        check = ops["live_check"](cfg(), CHECK_PLAN)
        if check.get("status") != "passed":
            problems.append(f"the check plan {CHECK_PLAN.name} ended {check.get('status')}: "
                            f"{check.get('error') or ''}".strip())
    timings["check"] = round(ops["clock"]() - began, 1)
    total = round(ops["clock"]() - started, 1)
    return {"status": "ready" if not problems else "incomplete", "config": str(config), "timings": timings,
            "total_seconds": total, "problems": problems,
            "check": {k: check.get(k) for k in ("status", "run_id", "summary", "report") if check and check.get(k)}}


def doctor_problems(cfg, ops: dict | None = None) -> list[str]:
    """What still keeps live tests from running (the `forge doctor` checks, FR-17.7)."""
    ops = {**_ops(), **(ops or {})}
    problems = []
    if not (cfg.wow_dir / TEST_MARKER).is_file():
        problems.append(f"{cfg.wow_dir} is not a marked Forge test copy")
    for port in (cfg.browser_auth_port, cfg.browser_world_port):
        if not ops["port_open"](port):
            problems.append(f"the realm does not answer on 127.0.0.1:{port}")
    slots = [slot for slot, _, _ in PLAYERS] + [slot for slot, _ in cfg.browser_lanes]
    problems += [f"no credentials in the {slot} slot" for slot in slots if not ops["has_slot"](cfg, slot)]
    if cfg.browser_client_dir is None or not ops["browser_current"](cfg):
        problems.append("the browser client is not set up at Forge's pin")
    return problems
