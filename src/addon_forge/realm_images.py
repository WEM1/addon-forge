"""Build the realm server images at the pins, for GitHub's CI (REQUIREMENTS.md FR-11.14).

The CI fetches AzerothCore and mod-ale at their NFR-1.12 pins, applies Forge's Dockerfile patch
(mod-ale on Lua 5.1), builds each target and publishes it on ghcr.io, so no one compiles the
realm on their own PC (OQ-14). Nothing here reads client files (SC-018).

    python -m addon_forge.realm_images --dir DIR [--push] [--summary FILE]
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from . import local_realm
from .local_realm import AZEROTHCORE_COMMIT, LUA51_OPTION, MOD_ALE_COMMIT, MOD_ALE_REPO

REGISTRY = local_realm.REALM_IMAGE_REGISTRY
SOURCE = "https://github.com/robinschweitz/addon-forge"
AZEROTHCORE_SOURCE = local_realm.OFFICIAL_REPO
# The compose services the realm needs (ac-tools and ac-dev-server are not started by Forge).
TARGETS = ("worldserver", "authserver", "db-import", "client-data")


def tag() -> str:
    return f"ac-{AZEROTHCORE_COMMIT[:12]}-ale-{MOD_ALE_COMMIT[:12]}"


def reference(target: str) -> str:
    if target not in TARGETS:
        raise ValueError(f"No realm image {target!r}")
    return f"{REGISTRY}/forge-realm-{target}:{tag()}"


def prepare(realm: Path) -> None:
    """AzerothCore and mod-ale at their pins in an empty folder, with Forge's Dockerfile patch."""
    if realm.exists() and any(realm.iterdir()):
        raise RuntimeError(f"{realm} must be empty or absent; the images are built from fresh checkouts only")
    local_realm._fetch_pinned(realm, local_realm.OFFICIAL_REPO, AZEROTHCORE_COMMIT)
    local_realm._fetch_pinned(realm / "modules" / "mod-ale", MOD_ALE_REPO, MOD_ALE_COMMIT)
    local_realm.patch_dockerfile(realm)


def build_commands(realm: Path, *, push: bool, metadata: Path) -> list[list[str]]:
    labels = {
        "org.opencontainers.image.source": SOURCE,
        "org.opencontainers.image.description": "AzerothCore with mod-ale (Lua 5.1) for Addon Forge's test realm",
        "org.opencontainers.image.licenses": "GPL-2.0-only",
        "org.addon-forge.azerothcore": f"{AZEROTHCORE_SOURCE}@{AZEROTHCORE_COMMIT}",
        "org.addon-forge.mod-ale": f"{MOD_ALE_REPO}@{MOD_ALE_COMMIT}",
    }
    commands = []
    for target in TARGETS:
        command = ["docker", "buildx", "build", "--target", target,
                   "--build-arg", f"CMAKE_EXTRA_OPTIONS={LUA51_OPTION}",
                   "--file", str(realm / "apps" / "docker" / "Dockerfile"),
                   "--tag", reference(target), "--metadata-file", str(metadata / f"{target}.json")]
        for key, value in labels.items():
            command += ["--label", f"{key}={value}"]
        commands.append([*command, "--push" if push else "--load", str(realm)])
    return commands


def build(realm: Path, *, push: bool, run=subprocess.run) -> dict:
    """Build every target that is not published yet; returns the new digests and the skipped tags."""
    prepare(realm)
    metadata = realm.parent / (realm.name + "-metadata")
    metadata.mkdir(parents=True, exist_ok=True)
    result: dict = {"tag": tag(), "digests": {}, "skipped": []}
    for target, command in zip(TARGETS, build_commands(realm, push=push, metadata=metadata)):
        name = reference(target)
        if push and run(["docker", "buildx", "imagetools", "inspect", name], capture_output=True).returncode == 0:
            result["skipped"].append(name)
            continue
        if run(command).returncode != 0:
            raise RuntimeError(f"Building the {target} image failed")
        meta = json.loads((metadata / f"{target}.json").read_text(encoding="utf-8"))
        result["digests"][name] = meta.get("containerimage.digest")
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dir", type=Path, required=True, help="Empty folder for the fresh checkouts")
    parser.add_argument("--push", action="store_true", help="Publish on ghcr.io (CI only)")
    parser.add_argument("--summary", type=Path, help="Append a Markdown summary to this file")
    args = parser.parse_args(argv)
    result = build(args.dir, push=args.push)
    print(json.dumps(result, indent=2))
    if args.summary:
        lines = [f"Realm images `{result['tag']}`", ""]
        lines += [f"- built `{name}@{digest}`" for name, digest in result["digests"].items()]
        lines += [f"- already published `{name}`" for name in result["skipped"]]
        with args.summary.open("a", encoding="utf-8") as stream:
            stream.write("\n".join(lines) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
