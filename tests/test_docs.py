"""The guides work for a friend from a fresh checkout (REQUIREMENTS.md NFR-1.11, issue #53)."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GUIDES = [ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md"))]
GETTING_STARTED = ROOT / "docs" / "getting-started.md"

# Folders and names of the owner's machines (AC-01). The playbook's run history may name them only on a
# line that says it is the owner's.
OWNER = re.compile(r"[EF]:[\\/]+(addon-forge|wow-addons|raid-website|wotlk-client|wow-azeroth-core|azerothcore-wotlk"
                   r"|WoW-RisingGods|WoW-Forge-Test|Wow[\\/]+wow_second|wow_gear_client)|wow_second|\bRobin\b",
                   re.IGNORECASE)


def test_the_guides_name_no_folder_of_the_owners_machines():
    """AC-01"""
    found = [f"{guide.name}:{n}: {line.strip()}" for guide in GUIDES
             for n, line in enumerate(guide.read_text(encoding="utf-8").splitlines(), 1)
             if OWNER.search(line) and "owner's" not in line]
    assert found == []


def test_the_guides_hold_no_control_characters():
    """A form feed had replaced the `\\f` of `.venv\\Scripts\\forge setup` (2026-12-03)."""
    found = [f"{guide.name}:{n}" for guide in GUIDES
             for n, line in enumerate(guide.read_text(encoding="utf-8").split("\n"), 1)   # splitlines() splits at \f
             if any(ord(c) < 32 and c not in "\t\r" for c in line)]
    assert found == []


def test_every_step_of_the_getting_started_guide_says_what_it_needs():
    """AC-03: each numbered step names its prerequisite before its commands."""
    sections = re.split(r"^## (?=\d\.)", GETTING_STARTED.read_text(encoding="utf-8"), flags=re.MULTILINE)[1:]
    assert len(sections) == 7
    missing = [s.splitlines()[0] for s in sections if "**Needs:**" not in s.split("```")[0]]
    assert missing == []


def test_the_guide_tests_only_addons_a_fresh_checkout_has():
    """AC-02: a friend can run every `forge test` and `forge release` the guide shows on a fresh checkout."""
    text = GETTING_STARTED.read_text(encoding="utf-8")
    known = {p.name for p in (ROOT / "examples").iterdir() if p.is_dir() and list(p.glob("*.toc"))} | {"MyAddon"}
    named = re.findall(r"forge (?:test|spec|check) ([A-Za-z]\w+)", text)
    named += [Path(p).name for p in re.findall(r"forge release (\S+)", text)]
    assert named and set(named) <= known, set(named) - known
    assert "forge test ForgeExample" in text
    for plan in re.findall(r"examples/([\w*-]+\.json)", text):
        assert list((ROOT / "examples").glob(plan)), plan


def test_the_guide_does_not_ask_for_go():
    """Fixtures run in the pinned golang image (FR-10.21): a PC needs no Go."""
    step5 = GETTING_STARTED.read_text(encoding="utf-8").split("## 5.")[1].split("## 6.")[0]
    assert "Go 1.26" not in step5
