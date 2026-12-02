"""Run Forge's Go fixtures without Go on the PC (REQUIREMENTS.md FR-10.21).

The fixtures are `go test` runs against the loopback realm. In the pinned golang image they share
the worldserver container's network, so the world address the realm hands out (127.0.0.1:8085)
still reaches the worldserver, and the database and authserver are reached by service name.
Passwords travel only in the child's environment (SECURITY.md SC-011): the docker command line
names the variables, never their values.
"""
from __future__ import annotations

import re
import subprocess
import uuid
from pathlib import Path

# golang:1.26-bookworm (Go 1.26.11) on 2026-12-02; changing it is a deliberate commit (NFR-1.12).
GO_IMAGE = "golang@sha256:ea47ee45f1284d60f9cc09cb2c3bb4f508c256b640bd8bb30342ff13d1adcb52"
WORLD_CONTAINER = "ac-worldserver"
AUTH_ADDR = "ac-authserver:3724"
DATABASE = "ac-database:3306"
NAME = re.compile(r"forge-fixture-[0-9a-f]{8}\Z")
RUNNERS = ("docker", "host")
# Only Forge's own settings cross into the container, never the PC's environment.
FORWARDED = re.compile(r"(E2E|FORGE)_[A-Z0-9_]+\Z")


def command(args: list[str], env: dict[str, str], *, module: Path, folder: Path,
            runner: str = "docker") -> tuple[list[str], dict[str, str], str | None, Path | None]:
    """(argv, child environment, container name or None, working directory or None) for `go <args>`."""
    if runner not in RUNNERS:
        raise ValueError(f"No fixture runner {runner!r}; use one of {RUNNERS}")
    if runner == "host":
        return ["go", *args], env, None, module
    folder_text = str(folder)
    inner: dict[str, str] = {}
    for key, value in env.items():
        if not FORWARDED.match(key):
            continue
        if re.match(r"[A-Za-z]:[\\/]|/", value):          # a path: only inside the run's own folder
            path = Path(value)
            if path != folder and folder not in path.parents:
                raise ValueError(f"{key} points outside the fixture's folder; refusing to mount it")
            value = "/forge" + ("/" + path.relative_to(folder).as_posix() if path != folder else "")
        value = value.replace("127.0.0.1:3724", AUTH_ADDR)
        value = re.sub(r"tcp\(127\.0\.0\.1:\d+\)", f"tcp({DATABASE})", value)
        inner[key] = value
    inner["GOTOOLCHAIN"] = "local"
    inner["GOFLAGS"] = "-buildvcs=false"
    name = f"forge-fixture-{uuid.uuid4().hex[:8]}"
    argv = ["docker", "run", "--rm", "--name", name, "--network", f"container:{WORLD_CONTAINER}",
            "-v", f"{module.as_posix()}:/src:ro", "-v", f"{Path(folder_text).as_posix()}:/forge",
            "-v", "forge-go-mod:/go/pkg/mod", "-v", "forge-go-build:/root/.cache/go-build", "-w", "/src"]
    for key in sorted(inner):
        argv += ["-e", key]
    child = {k: v for k, v in env.items() if not FORWARDED.match(k)}
    child.update(inner)
    return [*argv, GO_IMAGE, "go", *args], child, name, None


def remove(name: str | None, *, run=subprocess.run) -> None:
    """Remove a fixture container this module named (the docker CLI dying does not stop it)."""
    if name is None:
        return
    if not NAME.fullmatch(name):
        raise ValueError(f"Not a Forge fixture container: {name!r}")
    run(["docker", "rm", "-f", name], capture_output=True)
