"""Safe local AzerothCore Docker bootstrap for an isolated WoW test copy.

Never touches the user's existing WoW installation or Hetzner Cloud.
All mutations require the explicit 'setup --approve-local-setup' command.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tomllib
from typing import TextIO
import uuid


OFFICIAL_REPO = "https://github.com/azerothcore/azerothcore-wotlk.git"
LOCAL_PORTS = {
    "DOCKER_DB_EXTERNAL_PORT": 3306,
    "DOCKER_AUTH_EXTERNAL_PORT": 3724,
    "DOCKER_WORLD_EXTERNAL_PORT": 8085,
    "DOCKER_SOAP_EXTERNAL_PORT": 7878,
}
EXPECTED_PORTS = {
    ("ac-database", 3306),
    ("ac-authserver", 3724),
    ("ac-worldserver", 8085),
}
# The worldserver's SOAP console (SECURITY.md SC-024). AzerothCore's compose file always publishes it,
# so Forge replaces the worldserver's port list in the realm's docker-compose.override.yml. The .env
# keeps DOCKER_SOAP_EXTERNAL_PORT on 127.0.0.1, so a lost override still binds it to loopback only.
SOAP_PORT = 7878
OVERRIDE = "docker-compose.override.yml"
NO_SOAP_MARK = "# Addon Forge: no SOAP port (SECURITY.md SC-024)"
NO_SOAP_LINES = (
    f"    {NO_SOAP_MARK}\n"
    "    ports: !override\n"
    "      - ${DOCKER_WORLD_EXTERNAL_PORT:-8085}:8085\n"
)


# The versions every Forge realm is built from (REQUIREMENTS.md NFR-1.12, SECURITY.md SC-023): those of
# the owner's working realm on 2026-12-02. Changing one is a deliberate commit to this file.
AZEROTHCORE_COMMIT = "ac4be30faa98d6370a9d4131decc596f55e65abd"
MOD_ALE_REPO = "https://github.com/azerothcore/mod-ale.git"
MOD_ALE_COMMIT = "84b85cc55980dbf67d596f3d5cb34ded10c59102"
# mod-ale falls back to Lua 5.2 without this; fixtures are written for server Lua 5.1.
LUA51_OPTION = "-DLUA_VERSION=lua51"
DATABASE_IMAGE = "mysql@sha256:d2c60b1b225c6d7845f0abdb596fc35c2d4122bcad6ec219588035a118f75d93"
# The realm images GitHub's CI built from the pins above (FR-11.14, run 46925835614 on 2026-12-02).
# New pins need new digests: test_realm_images checks that this tag is the pins' tag.
REALM_IMAGE_REGISTRY = "ghcr.io/robinschweitz"
REALM_IMAGE_TAG = "ac-ac4be30faa98-ale-84b85cc55980"
REALM_IMAGE_DIGESTS = {
    "worldserver": "sha256:25476ee7327205a4a0d8b49c269f1d885fd1209418c797644c02b95ffddd7eeb",
    "authserver": "sha256:6f44d9d98d8af56e77d609edfa37704045b7c308cd9f1f8009eac1e80ef5de94",
    "db-import": "sha256:da55f8e2961912f8c3e2ce010890239b2e7b78ffd5b2b50eb18fc7ca4534e2bd",
    "client-data": "sha256:170ddaba6d83cb25d6afc8e8de8744ea79f506930d66474dd857f6f60a06586b",
}
# The compose services that run these images (ac-tools and ac-dev-server are not started by Forge).
REALM_SERVICES = {"ac-worldserver": "worldserver", "ac-authserver": "authserver",
                  "ac-db-import": "db-import", "ac-client-data-init": "client-data"}


def realm_image(target: str) -> str:
    """A prebuilt realm image by its recorded digest."""
    return f"{REALM_IMAGE_REGISTRY}/forge-realm-{target}@{REALM_IMAGE_DIGESTS[target]}"


LUA51_MARK = "# Addon Forge: mod-ale on Lua 5.1 (REQUIREMENTS.md NFR-1.12)"
DATABASE_MARK = "# Addon Forge: database image pinned by digest (SECURITY.md SC-023)"
ALE_MARK = "# Addon Forge: mod-ale (server Lua) for named fixtures (FR-10.13)"
# (service, text that shows the block is there, the block, keys the service must not set already, what)
SOAP_BLOCK = ("ac-worldserver", NO_SOAP_MARK, NO_SOAP_LINES, ("ports:",),
              f"port override (remove port {SOAP_PORT}, SECURITY.md SC-024)")
PIN_BLOCKS = (
    SOAP_BLOCK,
    ("ac-worldserver", LUA51_MARK,
     f"    {LUA51_MARK}\n    build:\n      args:\n        CMAKE_EXTRA_OPTIONS: \"{LUA51_OPTION}\"\n",
     ("build:",), f"build argument CMAKE_EXTRA_OPTIONS={LUA51_OPTION}"),
    ("ac-worldserver", "AC_ALE_ENABLED",
     f"    {ALE_MARK}\n"
     "    environment:\n"
     "      AC_ALE_ENABLED: \"1\"\n"
     "      AC_ALE_SCRIPT_PATH: \"/azerothcore/env/dist/lua_scripts\"\n"
     "      AC_ALE_AUTO_RELOAD: \"1\"\n"
     "      AC_ALE_TRACE_BACK: \"1\"\n"
     "    volumes:\n"
     "      - ./env/dist/lua_scripts:/azerothcore/env/dist/lua_scripts\n",
     ("environment:", "volumes:"), "mod-ale settings (AC_ALE_* and the lua_scripts volume)"),
    ("ac-database", DATABASE_MARK, f"    {DATABASE_MARK}\n    image: {DATABASE_IMAGE}\n",
     ("image:",), f"image {DATABASE_IMAGE}"),
)
PREBUILT_MARK = "# Addon Forge: prebuilt realm image pinned by digest (FR-11.14)"
PREBUILT_BLOCKS = tuple(
    (service, PREBUILT_MARK, f"    {PREBUILT_MARK}\n    image: {realm_image(target)}\n", ("image:",),
     f"{service} image {realm_image(target)}")
    for service, target in REALM_SERVICES.items())
# Rootless Docker (FR-17.9) maps container root to the host user who owns the checkout, while the
# images' "acore" user maps to an unrelated sub-UID that cannot write env/dist (db-import failed with
# "Permission denied" on 2026-10-20, PR #14), so these services run as container root there.
ROOTLESS_MARK = "# Addon Forge: container root under rootless Docker (REQUIREMENTS.md FR-17.9)"
ROOTLESS_BLOCKS = tuple(
    (service, ROOTLESS_MARK, f"    {ROOTLESS_MARK}\n    user: \"0:0\"\n", ("user:",),
     f"{service} as container root (rootless Docker)")
    for service in ("ac-db-import", "ac-client-data-init", "ac-authserver", "ac-worldserver"))


def local_rootless_socket(host: str) -> bool:
    """True only for this user's own rootless Docker socket (/run/user/<uid>/docker.sock, owned by
    this user); any other DOCKER_HOST may be a remote daemon (SECURITY.md SC-012)."""
    if not hasattr(os, "getuid"):
        return False
    path = Path(f"/run/user/{os.getuid()}/docker.sock")
    if host != f"unix://{path}":
        return False
    try:
        info = path.lstat()
    except OSError:
        return False
    return stat.S_ISSOCK(info.st_mode) and info.st_uid == os.getuid()


def run_as_container_root(realm: Path) -> None:
    """Under rootless Docker, the realm's services run as container root (ROOTLESS_BLOCKS)."""
    if local_rootless_socket(os.environ.get("DOCKER_HOST", "")):
        for what in _apply(realm, ROOTLESS_BLOCKS):
            print(f"Added to {OVERRIDE}: {what}")


def _read_override(realm: Path) -> tuple[str, str, list[str]]:
    path = realm / OVERRIDE
    if path.is_symlink():
        raise RuntimeError(f"{OVERRIDE} is a symlink; refusing to edit it")
    if not path.exists():
        return "", "\n", ["services:\n"]
    raw = path.read_bytes().decode("utf-8")        # keeps \r\n, which read_text would translate
    bom, text = ("\ufeff", raw[1:]) if raw.startswith("\ufeff") else ("", raw)
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.replace("\r\n", "\n").splitlines(keepends=True)
    if "services:\n" not in lines:
        raise RuntimeError(f"{OVERRIDE} has no top-level 'services:'; add Forge's overrides by hand")
    return bom, newline, lines


def _service(lines: list[str], service: str) -> tuple[int, int] | None:
    """The body of a service in the override: (first line, end), or None when it is absent."""
    head = f"  {service}:\n"
    if head not in lines:
        return None
    start = lines.index(head) + 1
    end = start
    while end < len(lines) and (not lines[end].strip() or lines[end].startswith("    ")):
        end += 1
    return start, end


def _missing(lines: list[str], blocks) -> list:
    out = []
    for block in blocks:
        found = _service(lines, block[0])
        if not found or block[1] not in "".join(lines[found[0]:found[1]]):
            out.append(block)
    return out


def _apply(realm: Path, blocks) -> list[str]:
    """Add Forge's marked blocks to the realm's compose override; keeps everything else in it.

    Refuses a file whose layout it does not understand, or a service that already sets a key a block
    needs, instead of guessing. Writes nothing unless every block fits."""
    bom, newline, lines = _read_override(realm)
    missing = _missing(lines, blocks)
    for service, _, block, conflicts, what in missing:
        found = _service(lines, service)
        if not found:
            if not lines[-1].endswith("\n"):
                lines[-1] += "\n"
            lines.append(f"  {service}:\n")
            found = (len(lines), len(lines))
        for line in lines[found[0]:found[1]]:
            for key in conflicts:
                if line.startswith(f"    {key}"):
                    raise RuntimeError(f"{OVERRIDE} already sets {service}'s {key.rstrip(':')}; add "
                                       f"Forge's {what} there by hand")
        lines.insert(found[0], block)
    if not missing:
        return []
    path = realm / OVERRIDE
    temp = path.with_name(f".{OVERRIDE}.forge-{secrets.token_hex(8)}")
    try:
        with temp.open("x", encoding="utf-8", newline="") as stream:
            stream.write(bom + "".join(lines).replace("\n", newline))
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    return [what for *_, what in missing]


def soap_override_needed(realm: Path) -> bool:
    path = realm / OVERRIDE
    return not (path.is_file() and NO_SOAP_MARK in path.read_text(encoding="utf-8-sig"))


def close_soap_port(realm: Path) -> None:
    """Add Forge's worldserver port override (only the world port) to the realm's compose override."""
    if _apply(realm, (SOAP_BLOCK,)):
        print(f"Closed the worldserver SOAP port {SOAP_PORT} in {OVERRIDE} (SECURITY.md SC-024)")


def pin_override_needed(realm: Path) -> bool:
    path = realm / OVERRIDE
    return not path.is_file() or bool(_missing(_read_override(realm)[2], PIN_BLOCKS))


def pin_realm(realm: Path) -> None:
    """Write Forge's pins into the realm's compose override: no SOAP port, the database image by digest,
    and the worldserver with mod-ale on Lua 5.1 (NFR-1.12, SC-023, SC-024)."""
    for what in _apply(realm, PIN_BLOCKS):
        print(f"Added to {OVERRIDE}: {what}")


def use_prebuilt_images(realm: Path) -> None:
    """Point the realm's services at the CI-built images by digest, so setup pulls instead of building."""
    for what in _apply(realm, PREBUILT_BLOCKS):
        print(f"Added to {OVERRIDE}: {what}")


def _head(path: Path) -> str:
    return _run(["git", "-C", str(path), "rev-parse", "HEAD"], capture=True).stdout.strip()


def _require_pin(path: Path, commit: str, name: str) -> None:
    head = _head(path)
    if head != commit:
        raise RuntimeError(
            f"The {name} checkout {path} is at {head[:12] or 'no commit'}; Forge pins {commit} "
            f"(REQUIREMENTS.md NFR-1.12). Check that commit out yourself (git -C \"{path}\" checkout "
            f"{commit}), or change the pin in local_realm.py on purpose. Forge does not move your checkout.")


def _fetch_pinned(path: Path, url: str, commit: str) -> None:
    """Get exactly one commit of a repository, never a moving branch."""
    _run(["git", "init", str(path)])
    _run(["git", "-C", str(path), "remote", "add", "origin", url])
    _run(["git", "-C", str(path), "fetch", "--depth", "1", "origin", commit])
    _run(["git", "-C", str(path), "checkout", "--detach", "FETCH_HEAD"])
    _require_pin(path, commit, url)
SKIP_WOW_ROOT = {"wtf", "cache", "screenshots", "logs", "errors"}
MARKER = ".addon-forge-test-copy.json"


def _run(argv: list[str], *, cwd: Path | None = None, capture: bool = False):
    try:
        return subprocess.run(argv, cwd=cwd, check=True, text=True,
                              capture_output=capture)
    except subprocess.CalledProcessError as exc:
        # Compose errors often contain useful detail on stderr already; do not
        # print resolved config or .env values, which can contain passwords.
        raise RuntimeError(
            f"{' '.join(argv)} exited with status {exc.returncode}. "
            "Use 'forge local-realm status' and 'forge local-realm logs' "
            "to diagnose the containers."
        ) from None


def _same_or_inside(path: Path, root: Path) -> bool:
    return path == root or path.is_relative_to(root)


def paths(source: Path | None, target: Path, realm: Path
          ) -> tuple[Path | None, Path, Path]:
    # Source is only necessary if Forge must create the test client.
    supplied = [p.expanduser() for p in (source, target, realm) if p is not None]
    if any(p.is_symlink() or (hasattr(p, "is_junction") and p.is_junction())
           for p in supplied):
        raise ValueError("Linked directories cannot be used for local realm setup")
    source = source.expanduser().resolve() if source is not None else None
    target, realm = target.expanduser().resolve(), realm.expanduser().resolve()
    if source is not None and not any(
            (source / exe).is_file() for exe in ("Wow.exe", "WoW.exe")):
        raise FileNotFoundError(f"No Wow.exe/ WoW.exe in source folder {source}")
    if source is None:
        if not target.is_dir() or not any(
                (target / exe).is_file() for exe in ("Wow.exe", "WoW.exe")):
            raise ValueError(
                "--source-wow is required to create a new test client. "
                "Without it, --test-wow must already contain Wow.exe."
            )
    pairs = [(target, realm), (realm, target)]
    if source is not None:
        pairs += [(source, target), (target, source),
                  (source, realm), (realm, source)]
    if any(_same_or_inside(left, right) for left, right in pairs):
        raise ValueError("The source, test client and AzerothCore paths must be separate")
    return source, target, realm


def verify_test_copy(target: Path, source: Path | None) -> bool:
    if not target.exists():
        return False
    marker = target / MARKER
    if not marker.is_file() or marker.is_symlink():
        raise RuntimeError(f"Refusing to modify existing unmarked folder: {target}")
    try:
        identity = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"Invalid test-client marker: {marker}") from exc
    if source is not None and identity.get("source") != str(source):
        raise RuntimeError("Existing test copy was made from a different source")
    if not any((target / exe).is_file() for exe in ("Wow.exe", "WoW.exe")):
        raise RuntimeError(f"Existing test copy is incomplete: {target}")
    return True



def adopt_existing_test_copy(source: Path | None, target: Path) -> None:
    """Explicitly register an already-copied WoW directory as Forge-only.

    Never remove copied account data. Move the copied WTF directory aside so
    the new test client does not reuse existing Rising Gods credentials.
    """
    if (target / MARKER).is_file():
        verify_test_copy(target, source)
        print(f"Reusing previously registered Forge test client: {target}")
        return
    if not target.is_dir() or target.is_symlink() or (
            hasattr(target, "is_junction") and target.is_junction()):
        raise RuntimeError("Adoption requires a real existing WoW test directory")
    if not any((target / exe).is_file() for exe in ("Wow.exe", "WoW.exe")):
        raise RuntimeError(f"Adoption requires Wow.exe/ WoW.exe inside {target}")
    # Refuse paths that could escape the chosen test directory when used later.
    _check_symlinks(target)
    wtf = target / "WTF"
    saved = target / ".forge-original-WTF-backup"
    if wtf.exists() and saved.exists():
        raise RuntimeError(
            "Found both WTF and .forge-original-WTF-backup in test copy. "
            "Resolve this manually before adoption; no files were changed."
        )
    if wtf.exists():
        if not wtf.is_dir():
            raise RuntimeError("Existing WTF is not a directory")
        wtf.rename(saved)
        print(f"Set aside copied game accounts/settings (not deleted): {saved}")
    (target / MARKER).write_text(json.dumps({"source": str(source) if source is not None else None,
                                             "adopted": True}),
                                encoding="utf-8")
    print(f"Registered existing WoW folder for Forge testing: {target}")


def _check_symlinks(source: Path):
    # Refuse Windows junctions/symlinks too: copytree must not leave the WoW tree.
    for directory, folders, files in os.walk(source, followlinks=False):
        relative = Path(directory).relative_to(source)
        if not relative.parts:
            folders[:] = [f for f in folders if f.casefold() not in SKIP_WOW_ROOT]
        for name in [*folders, *files]:
            item = Path(directory) / name
            if item.is_symlink() or (hasattr(item, "is_junction") and item.is_junction()):
                raise ValueError(f"WoW source contains a link; refusing to copy: {item}")


def make_test_copy(source: Path, target: Path) -> None:
    if verify_test_copy(target, source):
        return
    if not target.parent.is_dir():
        raise RuntimeError(f"Create the test client's parent directory first: {target.parent}")
    _check_symlinks(source)
    stage = target.with_name(f".{target.name}-forge-stage-{uuid.uuid4().hex[:10]}")
    try:
        def ignore(directory, names):
            if Path(directory) == source:
                return {n for n in names if n.casefold() in SKIP_WOW_ROOT}
            return set()

        shutil.copytree(source, stage, ignore=ignore, symlinks=False)
        (stage / MARKER).write_text(json.dumps({"source": str(source)}),
                                    encoding="utf-8")
        stage.rename(target)
    finally:
        if stage.exists():
            shutil.rmtree(stage)
    print(f"Created isolated WoW test copy: {target}")


def verify_azerothcore_checkout(realm: Path) -> bool:
    if not realm.exists():
        return False
    if not realm.is_dir() or realm.is_symlink() or not (realm / "docker-compose.yml").is_file():
        raise RuntimeError(f"Refusing to reuse non-AzerothCore directory: {realm}")
    remote = _run(["git", "-C", str(realm), "remote", "get-url", "origin"],
                  capture=True).stdout.strip()
    if remote.rstrip("/").removesuffix(".git") not in {
        OFFICIAL_REPO.removesuffix(".git"),
        "git@github.com:azerothcore/azerothcore-wotlk",
    }:
        raise RuntimeError("Existing realm directory is not the official AzerothCore checkout")
    return True


def clone_azerothcore(realm: Path) -> None:
    """Get AzerothCore at the pinned commit, or reuse a checkout that is at it (NFR-1.12)."""
    if verify_azerothcore_checkout(realm):
        _require_pin(realm, AZEROTHCORE_COMMIT, "AzerothCore")
        print(f"Reusing AzerothCore checkout at the pinned commit: {realm}")
        return
    if not realm.parent.is_dir():
        raise RuntimeError(f"Create the AzerothCore parent directory first: {realm.parent}")
    _fetch_pinned(realm, OFFICIAL_REPO, AZEROTHCORE_COMMIT)
    if not (realm / "docker-compose.yml").is_file():
        raise RuntimeError("Downloaded repository lacks docker-compose.yml")


CMAKE_ANCHOR = '-DBoost_USE_STATIC_LIBS="ON"'


def patch_dockerfile(realm: Path) -> None:
    """Pass the CMAKE_EXTRA_OPTIONS build argument to cmake (upstream declares it but never uses it)."""
    path = realm / "apps" / "docker" / "Dockerfile"
    if not path.is_file() or path.is_symlink():
        raise RuntimeError(f"No regular {path}; pass $CMAKE_EXTRA_OPTIONS to cmake by hand (NFR-1.12)")
    lines = path.read_bytes().decode("utf-8").splitlines(keepends=True)
    if any("$CMAKE_EXTRA_OPTIONS" in line and not line.lstrip().startswith("ARG") for line in lines):
        return
    anchors = [i for i, line in enumerate(lines) if CMAKE_ANCHOR in line]
    if (len(anchors) != 1 or not lines[anchors[0]].rstrip().endswith("\\")
            or not any(line.startswith("ARG CMAKE_EXTRA_OPTIONS") for line in lines)):
        raise RuntimeError(f"{path} has another layout than Forge expects; pass $CMAKE_EXTRA_OPTIONS "
                           "to cmake there by hand (NFR-1.12)")
    newline = "\r\n" if lines[anchors[0]].endswith("\r\n") else "\n"
    lines.insert(anchors[0] + 1, "       $CMAKE_EXTRA_OPTIONS                            \\" + newline)
    temp = path.with_name(f".Dockerfile.forge-{secrets.token_hex(8)}")
    try:
        with temp.open("x", encoding="utf-8", newline="") as stream:
            stream.write("".join(lines))
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    print(f"Passed $CMAKE_EXTRA_OPTIONS to cmake in {path} (mod-ale on Lua 5.1)")


def install_mod_ale(realm: Path) -> None:
    """Put mod-ale at its pinned commit into the realm's modules, and prepare its build and scripts."""
    ale = realm / "modules" / "mod-ale"
    if ale.exists():
        if not ale.is_dir() or ale.is_symlink():
            raise RuntimeError(f"Refusing to reuse {ale}: not a regular directory")
        remote = _run(["git", "-C", str(ale), "remote", "get-url", "origin"], capture=True).stdout.strip()
        if remote.rstrip("/").removesuffix(".git") != MOD_ALE_REPO.removesuffix(".git"):
            raise RuntimeError(f"{ale} is not the official mod-ale checkout")
        _require_pin(ale, MOD_ALE_COMMIT, "mod-ale")
        print(f"Reusing mod-ale at the pinned commit: {ale}")
    else:
        _fetch_pinned(ale, MOD_ALE_REPO, MOD_ALE_COMMIT)
    patch_dockerfile(realm)
    (realm / "env" / "dist" / "lua_scripts").mkdir(parents=True, exist_ok=True)


def _read_private_env(realm: Path) -> tuple[str, dict[str, str], int]:
    path = realm / ".env"
    if not path.is_file() or path.is_symlink():
        raise RuntimeError(f"Expected regular local AzerothCore .env: {path}")
    content = path.read_text(encoding="utf-8")
    values: dict[str, str] = {}
    for line in content.splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            key = key.strip()
            if key in values:
                raise RuntimeError(f"Duplicate setting {key} in .env; refusing to edit")
            values[key] = value.strip()
    if not values.get("DOCKER_DB_ROOT_PASSWORD"):
        raise RuntimeError("Missing local database password in .env")
    for name, internal_port in LOCAL_PORTS.items():
        value = values.get(name, "")
        if not value.startswith("127.0.0.1:"):
            raise RuntimeError(f"{name} must publish only on 127.0.0.1")
        try:
            external = int(value.rsplit(":", 1)[1])
        except ValueError as exc:
            raise RuntimeError(f"Invalid external port for {name}") from exc
        if not 1 <= external <= 65535:
            raise RuntimeError(f"Out-of-range external port for {name}")
        if name != "DOCKER_DB_EXTERNAL_PORT" and external != internal_port:
            raise RuntimeError(f"Unexpected external port in {name}")
    db_port = int(values["DOCKER_DB_EXTERNAL_PORT"].rsplit(":", 1)[1])
    if db_port in (3724, 8085, 7878):
        raise RuntimeError("Database host port collides with a realm service")
    return content, values, db_port


def ensure_local_env(realm: Path, *, db_port: int | None = None,
                     approve_port_change: bool = False) -> None:
    if db_port is not None and (
            not isinstance(db_port, int) or not 1 <= db_port <= 65535
            or db_port in (3724, 8085, 7878)):
        raise ValueError("Choose a valid database host port, e.g. 13306")
    path = realm / ".env"
    if path.exists():
        content, _, previous_port = _read_private_env(realm)
        if db_port is not None and db_port != previous_port:
            if not approve_port_change:
                raise ValueError(
                    "Changing the existing database port requires --approve-port-change"
                )
            # Never change someone else's hand-maintained .env file.
            if not content.startswith("# Local Addon Forge realm only. Keep private."):
                raise RuntimeError(
                    "Existing .env was not created by Addon Forge; refusing automatic edits"
                )
            old = f"DOCKER_DB_EXTERNAL_PORT=127.0.0.1:{previous_port}"
            new = f"DOCKER_DB_EXTERNAL_PORT=127.0.0.1:{db_port}"
            lines = content.splitlines(keepends=True)
            matches = [i for i, line in enumerate(lines) if line.strip() == old]
            if len(matches) != 1:
                raise RuntimeError("Ambiguous DB port setting; refusing automatic edits")
            lines[matches[0]] = lines[matches[0]].replace(old, new, 1)
            temp = path.with_name(f".env.forge-{secrets.token_hex(8)}")
            try:
                with temp.open("x", encoding="utf-8", newline="") as stream:
                    stream.writelines(lines)
                temp.chmod(0o600)
                temp.replace(path)
            finally:
                temp.unlink(missing_ok=True)
            _read_private_env(realm)
            print(f"Changed only the host-side MySQL port {previous_port} -> {db_port}.")
            print("Database password and internal Docker port 3306 are unchanged.")
        else:
            print("Reusing existing loopback-only AzerothCore .env")
        return
    if db_port is not None and not approve_port_change:
        raise ValueError("Using --db-port needs --approve-port-change")
    external_db = db_port if db_port is not None else LOCAL_PORTS["DOCKER_DB_EXTERNAL_PORT"]
    from .db_guard import block_unknown_database_volume
    block_unknown_database_volume(realm)
    password = secrets.token_hex(32)
    content = "# Local Addon Forge realm only. Keep private.\n"
    content += f"DOCKER_DB_ROOT_PASSWORD={password}\n"
    content += "".join(
        f"{name}=127.0.0.1:{external_db if name == 'DOCKER_DB_EXTERNAL_PORT' else port}\n"
        for name, port in LOCAL_PORTS.items()
    )
    with path.open("x", encoding="utf-8") as stream:
        stream.write(content)
    try:
        path.chmod(0o600)
    except OSError:
        pass  # Windows access rules are controlled by the user's ACLs.
    print("Created private Docker configuration with random DB password")


def check_compose(realm: Path, *, out: TextIO | None = None) -> None:
    """Refuse an unsafe Compose setup. `out` gets the check lines: standard output for the
    `local-realm` commands, standard error where standard output is a JSON result (FR-6.18)."""
    # Capture output: Compose config includes resolved DATABASE PASSWORD!
    # Never print the JSON or captured stderr to logs.
    _, values, db_port = _read_private_env(realm)
    result = _run(["docker", "compose", "config", "--format", "json"],
                  cwd=realm, capture=True)
    config = json.loads(result.stdout)
    services = config.get("services", {})
    expected_published = {
        ("ac-database", 3306): db_port,
        ("ac-authserver", 3724): 3724,
        ("ac-worldserver", 8085): 8085,
    }
    found = set()
    for name, service in services.items():
        for item in service.get("ports", []):
            port = int(item.get("target", -1))
            key = (name, port)
            if port == SOAP_PORT:
                raise RuntimeError(
                    f"{name} publishes the SOAP port {SOAP_PORT}. Run 'forge local-realm start "
                    "--approve-local-setup' once to add Forge's port override (SECURITY.md SC-024)."
                )
            if key not in expected_published or item.get("host_ip") != "127.0.0.1":
                raise RuntimeError(
                    f"Unsafe Docker host binding: {name}:{port}. "
                    "Only known loopback ports are permitted."
                )
            if str(item.get("published", "")) != str(expected_published[key]):
                raise RuntimeError(f"Unexpected published host port: {name}:{port}")
            found.add(key)
    if found != EXPECTED_PORTS:
        raise RuntimeError(f"Compose ports incomplete: {sorted(EXPECTED_PORTS - found)}")
    actual = services.get("ac-database", {}).get("environment", {}).get("MYSQL_ROOT_PASSWORD")
    if actual != values["DOCKER_DB_ROOT_PASSWORD"]:
        raise RuntimeError("Docker environment overrides configured database password")
    for name, service in services.items():
        image = str(service.get("image", ""))
        target = REALM_SERVICES.get(name)
        if target and image.startswith(f"{REALM_IMAGE_REGISTRY}/forge-realm-") and image != realm_image(target):
            raise RuntimeError(
                f"{name} uses {image}, not the realm image Forge pins ({realm_image(target)}). Fix "
                f"{OVERRIDE} by hand (SECURITY.md SC-023).")
        if image and "build" not in service and "@sha256:" not in image:
            raise RuntimeError(
                f"{name} uses the registry image {image}, which is not pinned by digest. Run 'forge "
                "local-realm start --approve-local-setup' once to add Forge's pins (SECURITY.md SC-023).")
    build = services.get("ac-worldserver", {}).get("build")
    if isinstance(build, dict) and LUA51_OPTION not in str((build.get("args") or {}).get("CMAKE_EXTRA_OPTIONS", "")):
        raise RuntimeError(
            f"The worldserver is not built with mod-ale on Lua 5.1 (CMAKE_EXTRA_OPTIONS={LUA51_OPTION}). "
            "Run 'forge local-realm start --approve-local-setup' once to add Forge's pins (NFR-1.12).")
    print("Verified Docker Compose binds DB, auth and world only to 127.0.0.1, publishes no SOAP port "
          "and pulls only images pinned by digest", file=out or sys.stdout)
    print(f"Local MySQL uses 127.0.0.1:{db_port} -> container 3306", file=out or sys.stdout)


def start_existing(realm: Path, *, db_port: int | None = None,
                   approve_port_change: bool = False, approve: bool = False) -> int:
    """Resume previously built local containers without rebuilding images.

    With `approve` (--approve-local-setup) it first adds Forge's overrides when missing: no SOAP port,
    the database image by digest, mod-ale on Lua 5.1 (they take effect for a rebuilt worldserver)."""
    realm = realm.expanduser().resolve()
    if not verify_azerothcore_checkout(realm):
        raise RuntimeError(f"No official AzerothCore checkout in {realm}")
    check_tools()
    ensure_local_env(realm, db_port=db_port,
                     approve_port_change=approve_port_change)
    if approve:
        pin_realm(realm)
        run_as_container_root(realm)
    check_compose(realm)
    print("Resuming existing images and volumes; no rebuild or data deletion.")
    from .db_guard import verify_database_healthy
    verify_database_healthy(realm)
    _run(["docker", "compose", "up", "-d", "--no-build"], cwd=realm)
    _run(["docker", "compose", "ps"], cwd=realm)
    print("Realm containers requested; check logs if worldserver is not running.")
    return 0


def configure_realmlist(wow_dir: Path, *, locale: str | None = None) -> tuple[Path, Path]:
    """Point the test copy's login address at the loopback realm, keeping a backup."""
    wow_dir = wow_dir.expanduser().resolve()
    if not any((wow_dir / exe).is_file() for exe in ("Wow.exe", "WoW.exe")):
        raise FileNotFoundError(f"No WoW executable under {wow_dir}")
    data = wow_dir / "Data"
    if locale is not None and not re.fullmatch(r"[A-Za-z]{2}[A-Za-z]{2}", locale):
        raise ValueError("Locale must look like enUS or deDE")
    if locale:
        candidates = [data / locale / "realmlist.wtf"]
    else:
        candidates = sorted(data.glob("????/realmlist.wtf"))
    # Never silently create an unknown localization or edit multiple installs.
    candidates = [p for p in candidates if p.is_file() and not p.is_symlink()]
    if len(candidates) != 1:
        raise RuntimeError(
            "Expected exactly one Data/<locale>/realmlist.wtf. "
            "Choose one with --locale enUS (or deDE, enGB, etc.)."
        )
    target = candidates[0]
    if not target.resolve().is_relative_to(wow_dir):
        raise RuntimeError("WoW realmlist path escapes the selected client directory")
    backup = target.with_name("realmlist.wtf.forge-backup")
    # Refuse to overwrite an existing backup, unless the client is already
    # correctly configured. The original can always be restored manually.
    original = target.read_bytes()
    try:
        content = original.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise RuntimeError("Realmlist is not UTF-8; edit it manually") from exc
    changed, count = re.subn(
        r"(?im)^\s*set\s+realmlist\s+[^\r\n]*",
        "set realmlist 127.0.0.1",
        content,
    )
    if count > 1:
        raise RuntimeError("Several realmlist directives found; edit manually")
    if count == 0:
        changed = "set realmlist 127.0.0.1\n" + content
    if changed == content:
        return target, backup
    if backup.exists():
        raise RuntimeError(
            f"Existing backup {backup}; restore or move it before making another change"
        )
    with backup.open("xb") as out:
        out.write(original)
    target.write_bytes(changed.encode("utf-8"))
    return target, backup


def check_tools() -> None:
    for binary in ("docker", "git"):
        if not shutil.which(binary):
            raise RuntimeError(f"Missing {binary}. Install Git and Docker Desktop first.")
    host = os.environ.get("DOCKER_HOST")
    if host and not local_rootless_socket(host):
        raise RuntimeError("DOCKER_HOST is set: refusing possibly remote Docker daemon "
                           "(only this user's own rootless socket counts as local).")
    context = _run(["docker", "context", "show"], capture=True).stdout.strip()
    if context not in ("default", "desktop-linux"):
        raise RuntimeError(f"Unexpected Docker context {context!r}; use local Docker Desktop.")
    ostype = _run(["docker", "info", "--format", "{{.OSType}}"],
                  capture=True).stdout.strip()
    if ostype != "linux":
        raise RuntimeError("Docker must be running with Linux containers")
    _run(["docker", "compose", "version"], capture=True)


def _toml_path(path: Path) -> str:
    return json.dumps(path.as_posix())


def local_config_file(config_path: Path, target: Path, realm: Path) -> None:
    if config_path.exists():
        with config_path.open("rb") as stream:
            config = tomllib.load(stream)
        if (Path(config.get("client", {}).get("wow_dir", "")).resolve() != target
                or Path(config.get("realm", {}).get("source_dir", "")).resolve() != realm):
            raise RuntimeError(f"Existing config {config_path} points elsewhere; won't overwrite")
        return
    config = (
        "# Generated for the isolated local realm, not Rising Gods.\n"
        "[client]\n"
        f"wow_dir = {_toml_path(target)}\n\n"
        "[realm]\n"
        f"source_dir = {_toml_path(realm)}\n"
    )
    with config_path.open("x", encoding="utf-8") as stream:
        stream.write(config)
    print(f"Wrote isolated test configuration: {config_path}")


def setup(source: Path | None, target: Path, realm: Path, locale: str | None,
          config_path: Path, *, approve: bool = False,
          adopt_existing: bool = False, build_realm: bool = False) -> None:
    source, target, realm = paths(source, target, realm)
    config_path = config_path.expanduser().resolve()
    print(f"Original WoW (untouched): {source if source else 'not supplied'}")
    print(f"Separate Forge WoW copy:  {target}")
    print(f"AzerothCore checkout:    {realm}")
    print(f"Forge test configuration: {config_path}")
    if config_path.name == "forge.toml":
        raise ValueError("Use forge.local.toml; refusing to overwrite your existing forge.toml")
    if source is None:
        print("No original source supplied: only the existing test WoW folder "
              "will be used. Verify this is NOT your Rising Gods installation.")
    if target.exists() and not (target / MARKER).is_file():
        if not adopt_existing:
            print("Existing test WoW folder has no Forge marker; will refuse to "
                  "modify it unless --adopt-existing-test-wow is provided.")
        else:
            print("Existing test WoW copy will be explicitly adopted, not copied. "
                  "Copied WTF settings will be moved aside without deletion.")
    elif target.exists():
        print("Previously registered Forge WoW test copy will be reused.")
    else:
        print("A new isolated WoW test copy will be created.")
    if realm.exists():
        print("Existing AzerothCore checkout will be verified and reused.")
    else:
        print(f"Official AzerothCore will be fetched at commit {AZEROTHCORE_COMMIT}, with mod-ale at "
              f"{MOD_ALE_COMMIT} on Lua 5.1 (REQUIREMENTS.md NFR-1.12).")
    if build_realm:
        print("The realm images will be built on this PC (--build-realm; this takes an hour or more).")
    else:
        print(f"The realm images built by Addon Forge's CI will be pulled by digest from "
              f"{REALM_IMAGE_REGISTRY} (tag {REALM_IMAGE_TAG}); nothing is compiled here.")
    if not approve:
        print("Plan only. Run 'forge local-realm setup ... --approve-local-setup' "
              "to clone/copy files, download/build Docker images and start local containers.")
        return
    check_tools()
    if target.exists() and not (target / MARKER).is_file():
        if not adopt_existing:
            raise RuntimeError(
                "Refusing to modify an existing unregistered WoW directory. "
                "Use --adopt-existing-test-wow only after verifying this is "
                "a separate COPY, not your Rising Gods original."
            )
        # Do this before modifying the AzerothCore checkout or Docker.
        adopt_existing_test_copy(source, target)
    else:
        verify_test_copy(target, source)
    clone_azerothcore(realm)
    install_mod_ale(realm)
    ensure_local_env(realm)
    pin_realm(realm)
    run_as_container_root(realm)
    if not build_realm:
        use_prebuilt_images(realm)
    check_compose(realm)
    if not target.exists():
        if source is None:
            raise RuntimeError("Cannot create a test WoW folder without --source-wow")
        make_test_copy(source, target)
    client_realmlist, backup = configure_realmlist(target, locale=locale)
    print(f"Test realmlist: {client_realmlist} (backup: {backup})")
    local_config_file(config_path, target, realm)
    print("Building and starting the local AzerothCore containers...")
    # Build the images without starting dependent services. Validate the
    # persisted database credentials before allowing importer/worldserver startup.
    if build_realm:
        _run(["docker", "compose", "build"], cwd=realm)
    else:
        _run(["docker", "compose", "pull", "ac-database", *REALM_SERVICES], cwd=realm)
    from .db_guard import verify_database_healthy
    verify_database_healthy(realm)
    _run(["docker", "compose", "up", "-d", "--no-build"], cwd=realm)
    print("Docker Compose started. Database/client-data imports may still be running.")
    _run(["docker", "compose", "ps"], cwd=realm)
    print("Next: forge local-realm status (ac-worldserver must be running); forge setup creates the "
          "test players and the browser client (docs/getting-started.md, step 5).")


def operate(action: str, realm: Path) -> int:
    realm = realm.expanduser().resolve()
    if not verify_azerothcore_checkout(realm):
        raise RuntimeError(f"AzerothCore not yet cloned into {realm}")
    check_tools()
    if not (realm / ".env").is_file():
        raise RuntimeError("No local realm .env found; run setup first")
    check_compose(realm)
    commands = {
        "status": ["docker", "compose", "ps", "--all"],
        "logs": ["docker", "compose", "logs", "--tail", "80", "ac-worldserver", "ac-authserver", "ac-db-import"],
        "stop": ["docker", "compose", "down"],  # Never remove volumes.
        "console": ["docker", "attach", "ac-worldserver"],
    }
    if action == "console":
        print("Worldserver console: account create FORGETEST YOUR_PASSWORD")
        print("Detach with Ctrl+P, Ctrl+Q. Ctrl+C can stop the worldserver!")
    return subprocess.run(commands[action], cwd=realm, check=False).returncode
