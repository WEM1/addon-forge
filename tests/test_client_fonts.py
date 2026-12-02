"""FR-3.6: the client's font objects and their sizes (Fonts.xml, FontStyles.xml), for offline layout."""
import base64
import json
from pathlib import Path

import pytest

from addon_forge import client_fonts, headless

# A made-up pair of files in the client's format: base fonts with a height, styles inheriting them.
FONTS = """<Ui xmlns="http://www.blizzard.com/wow/ui/">
  <Font name="BaseSmall" font="Fonts\\FRIZQT__.TTF" virtual="true">
    <FontHeight><AbsValue val="10"/></FontHeight>
  </Font>
  <Font name="BaseHuge" font="Fonts\\MORPHEUS.TTF" virtual="true">
    <FontHeight><AbsValue val="22"/></FontHeight>
  </Font>
</Ui>"""
STYLES = """<Ui xmlns="http://www.blizzard.com/wow/ui/">
  <Font name="ProbeFontSmall" inherits="BaseSmall" virtual="true"><Color r="1" g="0.82" b="0"/></Font>
  <Font name="ProbeFontSmallLeft" inherits="ProbeFontSmall" justifyH="LEFT" virtual="true"/>
  <Font name="ProbeFontHuge" inherits="BaseHuge" virtual="true"/>
  <Font name="ProbeOwnHeight" inherits="BaseSmall" virtual="true"><FontHeight><AbsValue val="13"/></FontHeight></Font>
  <Font name="ProbeLost" inherits="NoSuchFont" virtual="true"/>
</Ui>"""


def test_sizes_and_files_come_through_inherits():
    fonts = client_fonts.parse_fonts([FONTS, STYLES])
    assert fonts["ProbeFontSmallLeft"] == {"size": 10.0, "font": "Fonts\\FRIZQT__.TTF"}
    assert fonts["ProbeFontHuge"] == {"size": 22.0, "font": "Fonts\\MORPHEUS.TTF"}
    assert fonts["ProbeOwnHeight"]["size"] == 13.0, "a font's own height wins over its template's"
    assert "ProbeLost" not in fonts, "a font without a resolvable height is left out, never guessed"


def test_the_files_are_read_through_the_pinned_checkout(tmp_path):
    calls = []

    def run(cmd, **kw):
        calls.append((cmd, kw))
        files = {"Interface/FrameXML/Fonts.xml": base64.b64encode(FONTS.encode()).decode(),
                 "Interface/FrameXML/FontStyles.xml": base64.b64encode(STYLES.encode()).decode()}
        noise = "Initialized StormLib in debug mode\nHeap resize call ... Success: true\n"
        return type("R", (), {"returncode": 0, "stdout": noise + client_fonts.MARKER + json.dumps(files), "stderr": ""})()
    checked = []
    out = tmp_path / "fonts.json"
    fonts = client_fonts.record(tmp_path / "client", tmp_path / "wow", "deDE", out, run=run,
                                checkout=lambda d: checked.append(d) or "c0ffee")
    assert checked == [tmp_path / "client"]
    cmd, kw = calls[0]
    assert cmd[0] == "node" and "--experimental-strip-types" in cmd and kw["cwd"] == tmp_path / "client"
    assert str(tmp_path / "wow") in cmd and "deDE" in cmd
    assert json.loads(out.read_text())["fonts"]["ProbeFontHuge"]["size"] == 22.0
    assert fonts["ProbeFontSmall"]["size"] == 10.0
    with pytest.raises(ValueError):
        client_fonts.record(tmp_path / "client", tmp_path / "wow", "deDE; rm", out, run=run, checkout=lambda d: "x")


def test_offline_layout_uses_the_recorded_size(tmp_path, monkeypatch):
    fonts = tmp_path / "fonts.json"
    fonts.write_text(json.dumps({"fonts": {"GameFontNormalHuge": {"size": 20, "font": "Fonts\\X.TTF"}}}))
    monkeypatch.setattr(headless, "FONTS_PATH", fonts)
    addon = tmp_path / "Probe"
    (addon / "tests").mkdir(parents=True)
    (addon / "Probe.toc").write_text("## Interface: 30300\n## Title: Probe\nCore.lua\n")
    (addon / "Core.lua").write_text("ProbeLoaded = true\n")
    (addon / "tests" / "font.spec.lua").write_text(
        'test("a recorded font size sets the text width", function()\n'
        '    local f = CreateFrame("Frame", nil, UIParent)\n'
        '    local fs = f:CreateFontString(nil, "OVERLAY", "GameFontNormalHuge")\n'
        '    fs:SetText("abcd")\n'
        '    expect(fs:GetStringWidth()).toBe(4 * 20 * 0.6)\n'
        'end)\n')
    result = headless.run_specs(addon)
    assert result["status"] == "passed", result
