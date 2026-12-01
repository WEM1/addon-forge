"""`forge browser setup` (REQUIREMENTS.md FR-16.11): everything the browser backend needs, in one command.

Without --approve-local-setup it only reports what it would do. With it:
  1. a wotlk-client checkout at the pinned commit (cloned into .forge-tools/wotlk-client
     unless [browser] client_dir names one), never over local changes;
  2. Node >= 22.18 (installed with winget only with --install-prereqs);
  3. the checkout's npm dependencies from its lock file (npm ci);
  4. its generated tables: the protocol from the realm's own AzerothCore source and the game
     messages from the test copy's Wow.exe (both stay git-ignored there; they are GPL-derived or
     client-derived);
  5. the pinned Chromium build (Playwright's installer at a pinned version);
  6. checks: the marked test copy has the locale's MPQs, and the realm answers.
The realm and the WoW client stay the user's own; nothing is written into Forge's Git.
"""
from __future__ import annotations

import re
import shutil
import socket
import subprocess
import sys
from pathlib import Path

from .browser_client import PINNED_COMMIT
from .config import Config

REPOSITORY = "https://github.com/robinschweitz/wotlk-client.git"
# Playwright 1.64.1 installs Chromium build 1248 (Chromium 156.0.8078.4; its browsers.json).
PLAYWRIGHT_VERSION = "1.64.1"
CHROMIUM_REVISION = 1248
NODE_MINIMUM = (22, 18)
DEFAULT_CHECKOUT = Path(__file__).resolve().parents[2] / ".forge-tools" / "wotlk-client"


def _node_version(run) -> tuple[int, int] | None:
    try:
        out = run(["node", "--version"], capture_output=True, text=True)
    except OSError:
        return None
    match = re.match(r"v(\d+)\.(\d+)", out.stdout.strip()) if out.returncode == 0 else None
    return (int(match[1]), int(match[2])) if match else None


def _port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=2):
            return True
    except OSError:
        return False


def setup(cfg: Config, *, approve: bool = False, install_prereqs: bool = False, run=subprocess.run) -> dict:
    checkout = cfg.browser_client_dir or DEFAULT_CHECKOUT
    locale_dir = cfg.wow_dir / "Data" / cfg.browser_locale
    steps = [
        f"wotlk-client {PINNED_COMMIT[:12]} in {checkout}" + ("" if (checkout / ".git").exists() else f" (clone {REPOSITORY})"),
        f"Node >= {NODE_MINIMUM[0]}.{NODE_MINIMUM[1]}" + (" (winget OpenJS.NodeJS.LTS if missing)" if install_prereqs else ""),
        "npm ci in the checkout",
        f"generated tables from {cfg.realm_dir or '(no [realm] source_dir)'} and {cfg.wow_dir / 'Wow.exe'}",
        f"Chromium build {CHROMIUM_REVISION} (npx playwright@{PLAYWRIGHT_VERSION} install chromium)",
        f"check {locale_dir} and the realm on 127.0.0.1:{cfg.browser_auth_port}/{cfg.browser_world_port}",
    ]
    if not approve:
        return {"status": "plan_only", "steps": steps,
                "next": "rerun with --approve-local-setup; set [client] automation_backend = \"browser\" "
                        f"and [browser] client_dir = \"{checkout.as_posix()}\" in forge.local.toml"}
    done = []

    def step(argv, cwd=None, env=None, what=""):
        result = run(argv, cwd=str(cwd) if cwd else None, env=env, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"{what or argv[0]} failed: {(result.stderr or result.stdout).strip()[-800:]}")
        done.append(what or " ".join(argv[:3]))
        return result

    # 1. The checkout at the pin, never over local changes.
    if not (checkout / ".git").exists():
        checkout.parent.mkdir(parents=True, exist_ok=True)
        step(["git", "clone", "--quiet", REPOSITORY, str(checkout)], what="clone wotlk-client")
    status = run(["git", "-C", str(checkout), "status", "--porcelain", "--untracked-files=no"], capture_output=True, text=True)
    if status.stdout.strip():
        raise RuntimeError(f"{checkout} has local changes; Forge will not overwrite them")
    step(["git", "-C", str(checkout), "fetch", "--quiet", "origin"], what="fetch wotlk-client")
    step(["git", "-C", str(checkout), "checkout", "--quiet", "--detach", PINNED_COMMIT], what=f"check out {PINNED_COMMIT[:12]}")
    # 2. Node.
    version = _node_version(run)
    if version is None or version < NODE_MINIMUM:
        if not install_prereqs or sys.platform != "win32":
            raise RuntimeError(f"Node >= {NODE_MINIMUM[0]}.{NODE_MINIMUM[1]} is needed (found {version}); install it, "
                               "or on Windows rerun with --install-prereqs (winget)")
        step(["winget", "install", "--id", "OpenJS.NodeJS.LTS", "-e", "--accept-package-agreements"], what="winget Node")
    npm = shutil.which("npm") or "npm"
    npx = shutil.which("npx") or "npx"
    # 3. Dependencies from the lock file.
    step([npm, "ci", "--no-audit", "--no-fund"], cwd=checkout, what="npm ci")
    # 4. Generated tables, from the user's own realm source and client.
    if cfg.realm_dir is None or not (cfg.realm_dir / "src" / "server").is_dir():
        raise RuntimeError("Set [realm] source_dir to the realm's AzerothCore checkout (the protocol tables come from it)")
    import os
    step(["node", "tools/generate-protocol.ts"], cwd=checkout, env={**os.environ, "AZEROTHCORE_DIR": str(cfg.realm_dir)},
         what="generate the protocol tables")
    try:
        import pefile  # noqa: F401
    except ImportError:
        if not install_prereqs:
            raise RuntimeError("The game message table needs the Python package pefile; rerun with --install-prereqs")
        step([sys.executable, "-m", "pip", "install", "--quiet", "pefile"], what="pip install pefile")
    step([sys.executable, "-I", "tools/re/messages.py", str(cfg.wow_dir / "Wow.exe")], cwd=checkout,
         what="generate the game message table")
    # 5. The pinned Chromium.
    step([npx, "--yes", f"playwright@{PLAYWRIGHT_VERSION}", "install", "chromium"], cwd=checkout, what=f"Chromium {CHROMIUM_REVISION}")
    # 6. Checks.
    problems = []
    if not list(locale_dir.glob("*.MPQ")) and not list(locale_dir.glob("*.mpq")):
        problems.append(f"{locale_dir} holds no MPQ archives ([browser] locale must be one the test copy has)")
    if not _port_open(cfg.browser_auth_port) or not _port_open(cfg.browser_world_port):
        problems.append(f"The realm does not answer on 127.0.0.1:{cfg.browser_auth_port}/{cfg.browser_world_port} "
                        "(forge local-realm start)")
    return {"status": "ready" if not problems else "incomplete", "checkout": str(checkout), "commit": PINNED_COMMIT,
            "done": done, "problems": problems,
            "next": f"[client] automation_backend = \"browser\" and [browser] client_dir = \"{checkout.as_posix()}\""}
