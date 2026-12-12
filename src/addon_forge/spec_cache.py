"""Reuse a passing offline spec run before a live session when nothing changed (FR-16.16).

The fingerprint covers everything that can change a spec result: every file of the addon
(its specs too, not its `.forge-runs/` evidence), Forge's own package sources (the emulator),
the `wow/api` data, and the file list of the large local reference data. A failed result is
never stored, and a record whose fingerprint differs is ignored, so the gate stays as strict.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Callable, Iterable

PACKAGE = Path(__file__).resolve().parent
REPO = PACKAGE.parents[1]
ROOTS = (PACKAGE, REPO / "wow" / "api")
LISTED = (REPO / ".forge-tools" / "wowdecomp", REPO / ".forge-tools" / "milkyway-codex")
SKIP = {".forge-runs", "__pycache__", ".git"}


def _files(root: Path) -> list[Path]:
    if not root.is_dir():
        return []
    return sorted(p for p in root.rglob("*")
                  if p.is_file() and not SKIP.intersection(p.relative_to(root).parts))


def fingerprint(addon: Path, roots: Iterable[Path] = ROOTS, listed: Iterable[Path] = LISTED) -> str:
    digest = hashlib.sha256()

    def add(*parts: object) -> None:
        for part in parts:
            data = part if isinstance(part, bytes) else str(part).encode()
            digest.update(len(data).to_bytes(8, "big") + data)

    for label, root in [("addon", addon), *((f"root{i}", r) for i, r in enumerate(roots))]:
        for path in _files(root):
            add(label, path.relative_to(root).as_posix(), path.read_bytes())
    for i, root in enumerate(listed):
        for path in _files(root):
            stat = path.stat()
            add(f"listed{i}", path.relative_to(root).as_posix(), stat.st_size, stat.st_mtime_ns)
    return digest.hexdigest()


def record_path(addon: Path) -> Path:
    return addon.parent / ".forge-runs" / "spec-cache" / f"{addon.name}.json"


def offline_gate(addon: Path, *, run: Callable[[Path], dict], roots: Iterable[Path] = ROOTS,
                 listed: Iterable[Path] = LISTED) -> dict:
    """Return the earlier passing result for identical inputs (`cached: True`), else run the specs."""
    roots, listed = tuple(roots), tuple(listed)
    key = fingerprint(addon, roots, listed)
    record = record_path(addon)
    try:
        saved = json.loads(record.read_text(encoding="utf-8"))
        if (saved.get("fingerprint") == key and saved.get("result", {}).get("status") == "passed"
                and "subset" not in saved["result"]):   # FR-4.17: a quick round is never the gate's pass
            return {**saved["result"], "cached": True}
    except (OSError, ValueError, AttributeError):
        pass
    result = run(addon)
    if (result.get("status") == "passed" and "subset" not in result
            and fingerprint(addon, roots, listed) == key):
        record.parent.mkdir(parents=True, exist_ok=True)
        # Lanes may write at once (FR-16.21): a whole file or none.
        import os
        import threading
        temp = record.with_name(f"{record.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        temp.write_text(json.dumps({"fingerprint": key, "result": result}), encoding="utf-8")
        os.replace(temp, record)
    return result
