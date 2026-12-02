"""Node for the browser client (REQUIREMENTS.md FR-17.9).

A system Node >= 22.18 is used as it is. On Linux without one, `install` puts the official Node
tarball of the version pinned here into .forge-tools/node: downloaded from nodejs.org, checked
against the SHA-256 recorded below (refused on a mismatch), unpacked without sudo and without
touching the system. Only wotlk-client's commands see it (first on their PATH). Changing the
version is an explicit commit with the new hashes (SECURITY.md SC-017).
"""
from __future__ import annotations

import hashlib
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

NODE_MINIMUM = (22, 18)
NODE_VERSION = "22.23.5"
# From https://nodejs.org/dist/v22.23.5/SHASUMS256.txt (2026-12-02).
NODE_SHA256 = {
    "linux-x64": "cdeb8670a0c81f51b4dc4ac61919f9b1ad917b304bf8221eb939570663d240f8",
    "linux-arm64": "2babb9eb5264860d540849f4b064a6fbdebcdc323657d9d382ce23d313fd5e09",
}
LOCAL_NODE = Path(__file__).resolve().parents[2] / ".forge-tools" / "node"
DOWNLOAD_LIMIT = 80 * 1024 * 1024


def target() -> str | None:
    """The tarball this machine can run, or None (not Linux, or an unknown CPU)."""
    if not sys.platform.startswith("linux"):
        return None
    machine = platform.machine().lower()
    arch = {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64", "arm64": "arm64"}.get(machine)
    return f"linux-{arch}" if arch else None


def local_bin(root: Path = LOCAL_NODE) -> Path | None:
    """The bin folder of Forge's own Node, when one is installed."""
    folder = root / "bin"
    return folder if (folder / "node").is_file() else None


def node_command(root: Path = LOCAL_NODE) -> str:
    """The node to run: Forge's own when installed, else the system's."""
    folder = local_bin(root)
    return str(folder / "node") if folder else "node"


def with_path(env: dict[str, str] | None = None, root: Path = LOCAL_NODE) -> dict[str, str]:
    """An environment whose PATH starts with Forge's own Node (npm and npx run `env node`)."""
    env = dict(os.environ if env is None else env)
    folder = local_bin(root)
    if folder:
        env["PATH"] = str(folder) + os.pathsep + env.get("PATH", "")
    return env


def version(run=subprocess.run, root: Path = LOCAL_NODE) -> tuple[int, int] | None:
    try:
        out = run([node_command(root), "--version"], capture_output=True, text=True)
    except OSError:
        return None
    match = re.match(r"v(\d+)\.(\d+)", out.stdout.strip()) if out.returncode == 0 else None
    return (int(match[1]), int(match[2])) if match else None


def ok(run=subprocess.run, root: Path = LOCAL_NODE) -> bool:
    found = version(run, root)
    return found is not None and found >= NODE_MINIMUM


def _download(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=60) as reply:   # nodejs.org over HTTPS only
        data = reply.read(DOWNLOAD_LIMIT + 1)
    if len(data) > DOWNLOAD_LIMIT:
        raise RuntimeError(f"{url} is larger than expected; refusing it")
    return data


def _safe_extract(tar: tarfile.TarFile, into: Path) -> None:
    """Unpack only files, folders and symlinks (npm, npx) that stay inside `into`."""
    base = into.resolve()
    for member in tar.getmembers():
        where = (base / member.name).resolve()
        if base not in where.parents and where != base:
            raise RuntimeError(f"Archive entry {member.name!r} leaves the folder; refusing the archive")
        if member.issym():
            pointed = (where.parent / member.linkname).resolve()
            if Path(member.linkname).is_absolute() or base not in pointed.parents:
                raise RuntimeError(f"Archive link {member.name!r} points outside; refusing the archive")
        elif not (member.isfile() or member.isdir()):
            raise RuntimeError(f"Archive entry {member.name!r} is not a file, folder or link; refusing the archive")
    tar.extractall(into)   # every entry checked above


def install(*, root: Path = LOCAL_NODE, download=_download, run=subprocess.run) -> Path:
    """Put the pinned Node into `root` and return its bin folder (FR-17.9)."""
    name = target()
    if name is None:
        raise RuntimeError("Forge installs Node only on Linux (x64, arm64); install Node >= "
                           f"{NODE_MINIMUM[0]}.{NODE_MINIMUM[1]} yourself")
    libc, _ = platform.libc_ver()
    if libc != "glibc":
        raise RuntimeError("The official Node build needs glibc (this system has none, e.g. musl); install Node "
                           f">= {NODE_MINIMUM[0]}.{NODE_MINIMUM[1]} with your package manager")
    archive = f"node-v{NODE_VERSION}-{name}.tar.xz"
    data = download(f"https://nodejs.org/dist/v{NODE_VERSION}/{archive}")
    digest = hashlib.sha256(data).hexdigest()
    if digest != NODE_SHA256[name]:
        raise RuntimeError(f"{archive} has SHA-256 {digest}, not the one Forge records; refusing it")
    root.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root.parent) as temp:
        path = Path(temp) / archive
        path.write_bytes(data)
        with tarfile.open(path, "r:xz") as tar:
            _safe_extract(tar, Path(temp))
        unpacked = Path(temp) / archive.removesuffix(".tar.xz")
        if not (unpacked / "bin" / "node").is_file():
            raise RuntimeError(f"{archive} holds no bin/node")
        if root.exists():
            shutil.rmtree(root)
        unpacked.replace(root)
    if not ok(run, root):
        shutil.rmtree(root, ignore_errors=True)
        raise RuntimeError("The official Node build does not run here (e.g. NixOS); install Node >= "
                           f"{NODE_MINIMUM[0]}.{NODE_MINIMUM[1]} yourself")
    return root / "bin"
