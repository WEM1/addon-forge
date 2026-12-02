"""Where an addon's Forge files live (REQUIREMENTS.md FR-14.7).

Forge's own examples keep a plan beside the addon folders it names. An addon repository for
players (robinschweitz/wow-addons) keeps the addon folders on top and puts the plans, requirements
files and run evidence in a folder named `forge`; a plan there names its addons relative to the
repository, never further up (SECURITY.md SC-002).
"""
from __future__ import annotations

from pathlib import Path

PLAN_FOLDER = "forge"


def addon_root(plan_path: Path) -> Path:
    """The folder a plan's `addon` and `companions` are names in."""
    folder = plan_path.resolve().parent
    return folder.parent if folder.name == PLAN_FOLDER else folder


def plan_folders(addon: Path) -> list[Path]:
    """Where an addon's plans and requirements file may be: beside its folder, or in forge/ there."""
    return [addon.parent, addon.parent / PLAN_FOLDER]


def home(addon: Path) -> Path:
    """The folder for an addon's new Forge files: forge/ when the repository has one."""
    folders = plan_folders(addon)
    return folders[1] if folders[1].is_dir() else folders[0]
