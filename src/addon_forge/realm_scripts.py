"""Forge's server Lua scripts for the realm's mod-ale (REQUIREMENTS.md FR-10.13, SECURITY.md SC-014).

The scripts live in this repository (``realm/lua_scripts/forge_*.lua``) and are reviewed here. An
approved fixture run that needs one copies them into the realm's ``env/dist/lua_scripts``, the folder
its ``docker-compose.override.yml`` mounts for mod-ale with auto-reload; Forge replaces only its own
files there and never touches another.
"""
from pathlib import Path
import re

SOURCE = Path(__file__).resolve().parents[2] / "realm" / "lua_scripts"
SCRIPT = re.compile(r"forge_[a-z0-9_]{1,40}\.lua\Z")
TARGET = Path("env") / "dist" / "lua_scripts"


def scripts(source: Path = SOURCE) -> list[Path]:
    """Forge's reviewed scripts, by their fixed name pattern."""
    found = []
    for path in sorted(source.glob("forge_*.lua")):
        if path.is_symlink() or not path.is_file() or not SCRIPT.fullmatch(path.name):
            raise RuntimeError(f"Refusing server script {path.name}: not a plain forge_*.lua file")
        found.append(path)
    return found


def ale_folder(realm: Path) -> Path:
    """The realm's mod-ale script folder, or why it is not set up for Forge's scripts."""
    override = realm / "docker-compose.override.yml"
    try:
        text = override.read_text(encoding="utf-8")
    except OSError:
        raise RuntimeError(f"mod-ale is not set up: no {override}") from None
    for needed in ("AC_ALE_ENABLED", "AC_ALE_AUTO_RELOAD", "./env/dist/lua_scripts:"):
        if needed not in text:
            raise RuntimeError(f"mod-ale is not set up for Forge's scripts: {override.name} lacks {needed}")
    folder = realm / TARGET
    if folder.is_symlink() or not folder.is_dir():
        raise RuntimeError(f"mod-ale script folder {folder} is missing or a link")
    return folder


_INSTALL_LOCK = __import__("threading").Lock()   # lanes install at once (FR-16.21)


def install(realm: Path, *, source: Path = SOURCE) -> list[str]:
    """Copy Forge's scripts into the realm; return the names it wrote (unchanged ones are left alone)."""
    with _INSTALL_LOCK:
        return _install(realm, source)


def _install(realm: Path, source: Path) -> list[str]:
    folder = ale_folder(realm)
    written = []
    for script in scripts(source):
        target = folder / script.name
        if target.is_symlink():
            raise RuntimeError(f"Refusing to write through the link {target}")
        data = script.read_bytes()
        if target.is_file() and target.read_bytes() == data:
            continue
        temp = target.with_suffix(".lua.tmp")
        temp.write_bytes(data)
        temp.replace(target)
        written.append(script.name)
    return written
