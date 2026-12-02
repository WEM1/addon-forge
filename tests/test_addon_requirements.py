"""FR-14.1-FR-14.4: an addon's requirements file, its spec coverage, plan `covers`, and results per requirement."""
import json
import re

import pytest

from addon_forge import requirements
from addon_forge.scenario_plan import validate_plan
from addon_forge.validate import check_addon

REQS = """# Probe Requirements

## Functional Requirements

### FR-PR-001 - Toggle the window
- **Status:** Verified Live
- **Statement:** /probe toggles the window.

### FR-PR-002 - Count clicks
- **Status:** Implemented (offline)
- **Statement:** The window counts clicks.

### FR-PR-003 - Sync with the group
- **Status:** Not implemented
- **Statement:** Later.

## Non-Functional Requirements

### NFR-PR-001 - Fits 1280x720
- **Status:** Verified Offline

## Open Questions

- **OQ-PR-1** Answered 2026-12-02: yes (FR-PR-001).
- **OQ-PR-2** Should the window remember its place?
"""


def addon(tmp_path, titles, reqs=REQS):
    root = tmp_path / "Probe"
    (root / "tests").mkdir(parents=True)
    (root / "Probe.toc").write_text("## Interface: 30300\n## Title: Probe\nCore.lua\n")
    (root / "Core.lua").write_text("local x = 1\n")
    body = "".join(f'test("{t}", function() end)\n' for t in titles)
    (root / "tests" / "probe.spec.lua").write_text(body)
    if reqs is not None:
        (tmp_path / "Probe-requirements.md").write_text(reqs)
    return root


def messages(root, severity):
    return [d.message for d in check_addon(root) if d.severity == severity]


def test_every_built_requirement_needs_a_spec_that_names_it(tmp_path):
    root = addon(tmp_path, ["FR-PR-001 /probe toggles", "the window counts clicks"])
    errors = messages(root, "error")
    assert any("FR-PR-002" in e and "no offline spec" in e for e in errors)
    assert any("NFR-PR-001" in e for e in errors)
    assert not any(re.search(r"(?<![N-])FR-PR-00[13]", e) for e in errors)
    info = " ".join(messages(root, "info"))
    assert "FR-PR-003" in info and "not built yet" in info
    assert "OQ-PR-2" in info and "OQ-PR-1" not in info


def test_a_fully_named_addon_passes_and_one_without_a_file_is_not_checked(tmp_path):
    root = addon(tmp_path, ["FR-PR-001 toggles", "FR-PR-002 counts", "NFR-PR-001 fits"])
    assert messages(root, "error") == []
    plain = addon(tmp_path / "x", ["anything"], reqs=None)
    assert messages(plain, "error") == []


def test_an_unknown_id_in_a_spec_or_a_plan_fails(tmp_path):
    root = addon(tmp_path, ["FR-PR-001 toggles", "FR-PR-002 counts", "NFR-PR-001 fits", "FR-PR-099 a typo"])
    plan = {"version": 1, "addon": "Probe", "character": "Test", "peers": 0,
            "checks": [{"type": "player_in_world", "value": True, "covers": ["FR-PR-001", "FR-PR-077"]}]}
    (tmp_path / "Probe-acceptance.json").write_text(json.dumps(plan))
    errors = messages(root, "error")
    assert any("FR-PR-099" in e and "probe.spec.lua" in e for e in errors)
    assert any("FR-PR-077" in e and "Probe-acceptance.json" in e for e in errors)
    assert not any("FR-PR-001" in e for e in errors)


def test_plan_checks_may_name_the_requirements_they_cover():
    base = {"version": 1, "addon": "Probe", "character": "Test", "peers": 0}
    ok = validate_plan({**base, "checks": [{"type": "frame_visible", "value": "ProbeFrame", "covers": ["FR-PR-001"]}]})
    assert ok["checks"][0]["covers"] == ["FR-PR-001"]
    for bad in ([], ["FR-1.2"], ["FR-PR-001; .gm on"], "FR-PR-001", ["FR-PR-001"] * 11, ["FR-PR-001", "FR-PR-001"]):
        with pytest.raises(ValueError, match="covers"):
            validate_plan({**base, "checks": [{"type": "frame_visible", "value": "ProbeFrame", "covers": bad}]})


def test_a_result_lists_each_covered_requirement():
    checks = [{"type": "frame_visible", "passed": True, "covers": ["FR-PR-001"]},
              {"type": "global_equals", "passed": False, "covers": ["FR-PR-001", "FR-PR-002"]},
              {"type": "no_lua_errors", "passed": True}]
    assert requirements.covered_results(checks) == {"FR-PR-001": "failed", "FR-PR-002": "failed"}
    assert requirements.covered_results(checks[:1]) == {"FR-PR-001": "passed"}


def test_forge_new_writes_a_requirements_file_beside_the_plan(tmp_path):
    from addon_forge.scaffold import new_addon
    new_addon("Probex", root=tmp_path, character="Test")
    text = (tmp_path / "Probex-requirements.md").read_text()
    assert "### FR-PR-001" in text and "- **Status:**" in text and "## Open Questions" in text
    assert not (tmp_path / "Probex" / "Probex-requirements.md").exists(), "never inside the addon folder"
    assert [d for d in check_addon(tmp_path / "Probex") if d.severity == "error"] == []


MESSAGES = REQS.replace("## Open Questions", """## Message Kinds and Import Formats

### MSG-PR-1 - S: a roll start
- **Status:** Implemented (offline)

### MSG-PR-2 - The import string
- **Status:** Implemented (offline)

## Open Questions""")


def test_each_message_kind_needs_a_malformed_and_an_unauthorized_spec(tmp_path):
    """FR-14.6, SC-019: one spec feeds a malformed input, one an input from an untrusted sender."""
    titles = ["FR-PR-001 a", "FR-PR-002 b", "NFR-PR-001 c",
              "MSG-PR-1 malformed roll starts are dropped", "MSG-PR-1 unauthorized roll starts are dropped",
              "MSG-PR-2 malformed imports change nothing"]
    root = addon(tmp_path, titles, reqs=MESSAGES)
    errors = messages(root, "error")
    assert errors == ["MSG-PR-2 (Probe-requirements.md) has no unauthorized spec: name it in a test title, "
                      "e.g. test(\"MSG-PR-2 unauthorized ...\")"], errors
    root = addon(tmp_path / "y", titles + ["MSG-PR-2 unauthorized import for another character", "MSG-PR-9 malformed x"],
                 reqs=MESSAGES)
    assert [e for e in messages(root, "error")] == [
        "tests/probe.spec.lua: test 'MSG-PR-9 malformed x' names MSG-PR-9, which Probe-requirements.md does not define"]
