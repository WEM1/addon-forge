"""An addon's own requirements file and its coverage (REQUIREMENTS.md FR-14.1-FR-14.4).

``<Name>-requirements.md`` lives beside the addon folder (never inside it, so it is never deployed).
Requirements are ``### FR-<ADDON>-NNN - title`` / ``### NFR-<ADDON>-NNN - title`` headings with a
``- **Status:**`` line; open questions are ``- **OQ-<ADDON>-N**`` lines. Specs name a requirement in a
test title; plan checks may name the ones they cover (``"covers": [...]``).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

REQUIREMENT_ID = re.compile(r"\b(?:FR|NFR)-[A-Z]{1,6}-\d{3}\b")
HEADING = re.compile(r"^###\s+((?:FR|NFR)-[A-Z]{1,6}-\d{3})\b")
# FR-14.6: a message kind or import format the addon accepts, and the specs that must feed it bad input.
MESSAGE_ID = re.compile(r"\bMSG-[A-Z]{1,6}-\d{1,3}\b")
MESSAGE_HEADING = re.compile(r"^###\s+(MSG-[A-Z]{1,6}-\d{1,3})\b")
MESSAGE_CASES = ("malformed", "unauthorized")
STATUS = re.compile(r"^-\s+\*\*Status:\*\*\s*(.+)$")
QUESTION = re.compile(r"^-\s+\*\*(OQ-[A-Z]{1,6}-\d+)\*\*\s*(.*)$")
TEST_TITLE = re.compile(r"""\btest\(\s*(["'])(.*?)\1""")
# A status that says the requirement is not built: no spec of it can pass yet (FR-14.3).
NOT_BUILT = re.compile(r"^(not implemented|removed|deferred|to be decided)", re.I)


def file_of(addon_dir: Path) -> Path:
    """The addon's requirements file: beside its folder or in forge/ there (FR-14.7); a new one
    goes where the addon's Forge files go."""
    from .layout import home, plan_folders
    name = f"{addon_dir.name}-requirements.md"
    for folder in plan_folders(addon_dir):
        if (folder / name).is_file():
            return folder / name
    return home(addon_dir) / name


def messages(text: str) -> list[str]:
    """The message kinds and import formats the file lists (FR-14.6)."""
    return [m.group(1) for m in map(MESSAGE_HEADING.match, text.splitlines()) if m]


def parse(text: str) -> tuple[dict[str, str], list[str]]:
    """The requirements with their status, and the open (unanswered) questions."""
    requirements: dict[str, str] = {}
    questions: list[str] = []
    current = None
    for line in text.splitlines():
        heading = HEADING.match(line)
        if heading:
            current = heading.group(1)
            requirements[current] = ""
            continue
        if line.startswith("#"):
            current = None
        status = STATUS.match(line)
        if status and current and not requirements[current]:
            requirements[current] = status.group(1).strip()
        question = QUESTION.match(line)
        if question and not question.group(2).lower().startswith("answered"):
            questions.append(question.group(1))
    return requirements, questions


def spec_titles(addon_dir: Path) -> dict[str, list[str]]:
    """Each spec file's test titles (relative path -> titles)."""
    found = {}
    for spec in sorted((addon_dir / "tests").glob("*.spec.lua")):
        found[f"tests/{spec.name}"] = [m.group(2) for m in TEST_TITLE.finditer(spec.read_text(encoding="utf-8"))]
    return found


def plan_covers(addon_dir: Path) -> dict[str, set[str]]:
    """The requirement IDs each plan beside the addon or in forge/ there (FR-14.7) names in its
    checks' `covers`."""
    from .layout import plan_folders
    found = {}
    for plan in [p for folder in plan_folders(addon_dir) for p in sorted(folder.glob("*.json"))]:
        try:
            data = json.loads(plan.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeError):
            continue
        if not isinstance(data, dict) or data.get("addon") != addon_dir.name:
            continue
        ids = {i for check in data.get("checks", []) if isinstance(check, dict)
               for i in (check.get("covers") or []) if isinstance(i, str)}
        if ids:
            found[plan.name] = ids
    return found


def diagnostics(addon_dir: Path) -> list[tuple[str, str]]:
    """(severity, message) pairs for FR-14.3; nothing for an addon without a requirements file."""
    path = file_of(addon_dir)
    if not path.is_file():
        return []
    text = path.read_text(encoding="utf-8")
    requirements, questions = parse(text)
    kinds = messages(text)
    out = []
    named: set[str] = set()
    cases: set[tuple[str, str]] = set()
    for spec, titles in spec_titles(addon_dir).items():
        for title in titles:
            for found in REQUIREMENT_ID.findall(title):
                named.add(found)
                if found not in requirements:
                    out.append(("error", f"{spec}: test {title!r} names {found}, which {path.name} does not define"))
            for found in MESSAGE_ID.findall(title):
                if found not in kinds:
                    out.append(("error", f"{spec}: test {title!r} names {found}, which {path.name} does not define"))
                for case in MESSAGE_CASES:
                    if re.search(rf"\b{re.escape(found)}\s+{case}\b", title, re.I):
                        cases.add((found, case))
    for plan, ids in plan_covers(addon_dir).items():
        for found in sorted(ids - set(requirements)):
            out.append(("error", f"{plan}: a check covers {found}, which {path.name} does not define"))
    for rid, status in requirements.items():
        if NOT_BUILT.match(status):
            out.append(("info", f"{rid} is not built yet ({status}); it needs a spec once it is"))
        elif rid not in named:
            out.append(("error", f"{rid} ({path.name}) has no offline spec: name it in a test title "
                                 f"in tests/*.spec.lua, e.g. test(\"{rid} ...\")"))
    for kind in kinds:
        for case in MESSAGE_CASES:
            if (kind, case) not in cases:
                out.append(("error", f"{kind} ({path.name}) has no {case} spec: name it in a test title, "
                                     f"e.g. test(\"{kind} {case} ...\")"))
    for question in questions:
        out.append(("info", f"open question {question} in {path.name}"))
    return out


def covered_results(checks: list[dict]) -> dict[str, str]:
    """FR-14.4: each requirement the checks cover passes when every check that covers it passed."""
    results: dict[str, str] = {}
    for check in checks:
        for rid in check.get("covers") or []:
            if not check.get("passed"):
                results[rid] = "failed"
            else:
                results.setdefault(rid, "passed")
    return results
