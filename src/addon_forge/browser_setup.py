"""`forge browser setup` (REQUIREMENTS.md FR-16.11): everything the browser backend needs, in one command.

Without --approve-local-setup it only reports what it would do. With it:
  1. a wotlk-client checkout at the pinned commit (cloned into .forge-tools/wotlk-client
     unless [browser] client_dir names one), never over local changes;
  2. Node >= 22.18 (with --install-prereqs: winget on Windows, the pinned official build into
     .forge-tools/node on Linux, FR-17.9);
  3. the checkout's npm dependencies from its lock file (npm ci);
  4. its generated tables: the protocol from the realm's own AzerothCore source and the game
     messages from the test copy's Wow.exe (both stay git-ignored there; they are GPL-derived or
     client-derived);
  5. the pinned Chromium build (Playwright's installer at a pinned version); on Linux its system
     libraries are checked with ldd, never installed (FR-17.9);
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

from . import node_runtime
from .browser_client import PINNED_COMMIT
from .config import Config
from .node_runtime import NODE_MINIMUM

REPOSITORY = "https://github.com/robinschweitz/wotlk-client.git"
# Playwright 1.64.1 installs Chromium build 1248 (Chromium 156.0.8078.4; its browsers.json).
PLAYWRIGHT_VERSION = "1.64.1"
CHROMIUM_REVISION = 1248
DEFAULT_CHECKOUT = Path(__file__).resolve().parents[2] / ".forge-tools" / "wotlk-client"


def _node_version(run) -> tuple[int, int] | None:
    return node_runtime.version(run)


# FR-17.9: the one manual step on Linux; Forge never runs these itself (they need sudo).
DISTRO_HINTS = {
    "debian": f"sudo npx playwright@{PLAYWRIGHT_VERSION} install-deps chromium",
    "fedora": "sudo dnf install nss atk at-spi2-atk cups-libs libdrm libxkbcommon libXcomposite libXdamage "
              "libXrandr mesa-libgbm pango alsa-lib",
    "arch": "sudo pacman -S --needed nss atk at-spi2-core libcups libdrm libxkbcommon libxcomposite libxdamage "
            "libxrandr mesa pango alsa-lib",
}


def missing_libraries(chrome: Path, run=subprocess.run) -> list[str]:
    """The shared libraries Chromium needs that this Linux system lacks (from `ldd`)."""
    out = run(["ldd", str(chrome)], capture_output=True, text=True)
    return sorted({line.split("=>")[0].strip() for line in out.stdout.splitlines() if "not found" in line})


def install_hint(os_release: str) -> str | None:
    """The command for the distribution named in /etc/os-release, or None for one Forge does not know."""
    fields = dict(line.split("=", 1) for line in os_release.splitlines() if "=" in line)
    names = " ".join(fields.get(key, "").strip('"').lower() for key in ("ID", "ID_LIKE")).split()
    for name in names:
        for family, hint in DISTRO_HINTS.items():
            if name == family or (family == "debian" and name == "ubuntu"):
                return hint
    return None


def _port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=2):
            return True
    except OSError:
        return False


def setup(cfg: Config, *, approve: bool = False, install_prereqs: bool = False, run=subprocess.run,
          install_node=node_runtime.install) -> dict:
    checkout = cfg.browser_client_dir or DEFAULT_CHECKOUT
    locale_dir = cfg.wow_dir / "Data" / cfg.browser_locale
    steps = [
        f"wotlk-client {PINNED_COMMIT[:12]} in {checkout}" + ("" if (checkout / ".git").exists() else f" (clone {REPOSITORY})"),
        f"Node >= {NODE_MINIMUM[0]}.{NODE_MINIMUM[1]}" + ((" (winget OpenJS.NodeJS.LTS if missing)" if sys.platform == "win32"
                                                            else f" (Node {node_runtime.NODE_VERSION} into {node_runtime.LOCAL_NODE} if missing)")
                                                           if install_prereqs else ""),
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
        result = run(argv, cwd=str(cwd) if cwd else None, env=node_runtime.with_path(env), capture_output=True, text=True,
                     encoding="utf-8", errors="replace")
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
        if not install_prereqs or (sys.platform != "win32" and node_runtime.target() is None):
            raise RuntimeError(f"Node >= {NODE_MINIMUM[0]}.{NODE_MINIMUM[1]} is needed (found {version}); install it, "
                               "or rerun with --install-prereqs (winget on Windows, the official build on Linux)")
        if sys.platform == "win32":
            step(["winget", "install", "--id", "OpenJS.NodeJS.LTS", "-e", "--accept-package-agreements"], what="winget Node")
        else:
            install_node()
            done.append(f"Node {node_runtime.NODE_VERSION} into {node_runtime.LOCAL_NODE}")
    path = node_runtime.with_path()["PATH"]
    npm = shutil.which("npm", path=path) or "npm"
    npx = shutil.which("npx", path=path) or "npx"
    # 3. Dependencies from the lock file.
    step([npm, "ci", "--no-audit", "--no-fund"], cwd=checkout, what="npm ci")
    # 4. Generated tables, from the user's own realm source and client.
    if cfg.realm_dir is None or not (cfg.realm_dir / "src" / "server").is_dir():
        raise RuntimeError("Set [realm] source_dir to the realm's AzerothCore checkout (the protocol tables come from it)")
    import os
    step([node_runtime.node_command(), "tools/generate-protocol.ts"], cwd=checkout, env={**os.environ, "AZEROTHCORE_DIR": str(cfg.realm_dir)},
         what="generate the protocol tables")
    step([sys.executable, "-I", "tools/re/messages.py", str(cfg.wow_dir / "Wow.exe")], cwd=checkout,
         what="generate the game message table")
    # 5. The pinned Chromium.
    step([npx, "--yes", f"playwright@{PLAYWRIGHT_VERSION}", "install", "chromium"], cwd=checkout, what=f"Chromium {CHROMIUM_REVISION}")
    if sys.platform.startswith("linux"):
        from .browser_client import find_chromium
        lacking = missing_libraries(find_chromium(cfg.browser_chromium), run)
        if lacking:
            release = Path("/etc/os-release")
            hint = install_hint(release.read_text(encoding="utf-8", errors="replace") if release.is_file() else "")
            raise RuntimeError("Chromium needs system libraries this PC lacks: " + ", ".join(lacking) + ". "
                               + (f"Install them with: {hint}" if hint else "Install them with your package manager")
                               + "; then rerun setup (Forge never runs sudo).")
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
