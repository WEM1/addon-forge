"""The client's font objects and their sizes, for offline layout (REQUIREMENTS.md FR-3.6, DESIGN.md DQ-2).

``Interface\\FrameXML\\Fonts.xml`` defines the base fonts (a font file and a height) and ``FontStyles.xml``
the styles addons use (``GameFontNormal`` …), each inheriting a base font. They are read from the marked
test copy's MPQs through the pinned wotlk-client checkout's archive reader (Forge copies none of its
code), and only the resulting sizes are written, to ``wow/api/fonts.json`` (git-ignored, SC-018).
"""
from __future__ import annotations

import base64
import json
import re
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

FONT_FILES = ("Interface/FrameXML/Fonts.xml", "Interface/FrameXML/FontStyles.xml")
FONTS_PATH = Path(__file__).resolve().parents[2] / "wow" / "api" / "fonts.json"
LOCALE = re.compile(r"[a-z]{2}[A-Z]{2}\Z")
# StormLib (WebAssembly) prints its own lines to stdout; the answer follows this marker.
MARKER = "@@forge-client-files@@"

# Read the files with wotlk-client's ClientArchives (node strips the TypeScript of the imported module).
_READER = """
import { pathToFileURL } from "node:url";
const [clientDir, wowDir, locale, ...files] = process.argv.slice(1);
const { ClientArchives } = await import(pathToFileURL(clientDir + "/src/gateway/ClientArchives.ts").href);
const archives = await ClientArchives.open(wowDir, locale);
const out = {};
for (const file of files) { const data = archives.read(file); if (data) out[file] = Buffer.from(data).toString("base64"); }
process.stdout.write("\\n@@forge-client-files@@" + JSON.stringify(out));
"""


def parse_fonts(texts: list[str]) -> dict[str, dict]:
    """Every named Font with a size it or its templates give: {name: {"size", "font"}}."""
    defined: dict[str, dict] = {}
    for text in texts:
        root = ET.fromstring(text)
        for element in root.iter():
            if element.tag.rsplit("}", 1)[-1] != "Font" or not element.get("name"):
                continue
            height = None
            for child in element.iter():
                if child.tag.rsplit("}", 1)[-1] == "AbsValue" and child.get("val"):
                    height = float(child.get("val"))
            defined[element.get("name")] = {"inherits": element.get("inherits"), "font": element.get("font"),
                                            "size": height}

    def resolve(name: str, seen: frozenset = frozenset()) -> tuple[float | None, str | None]:
        own = defined.get(name)
        if own is None or name in seen:
            return None, None
        size, font = own["size"], own["font"]
        if (size is None or font is None) and own["inherits"]:
            parent_size, parent_font = resolve(own["inherits"], seen | {name})
            size = size if size is not None else parent_size
            font = font if font is not None else parent_font
        return size, font

    fonts = {}
    for name in defined:
        size, font = resolve(name)
        if size is not None:
            fonts[name] = {"size": size, "font": font}
    return fonts


def record(client_dir: Path, wow_dir: Path, locale: str, out: Path = FONTS_PATH, *, run=subprocess.run,
           checkout=None) -> dict[str, dict]:
    """Read the font files from the test copy, write their sizes to `out`, and return them."""
    if not LOCALE.fullmatch(locale):
        raise ValueError(f"Bad client locale {locale!r}")
    if checkout is None:
        from .browser_client import check_checkout as checkout
    checkout(client_dir)
    from . import node_runtime
    reply = run([node_runtime.node_command(), "--experimental-strip-types", "--input-type=module", "-e", _READER,
                 str(client_dir), str(wow_dir), locale, *FONT_FILES],
                cwd=client_dir, env=node_runtime.with_path(), capture_output=True, text=True, timeout=120)
    if reply.returncode != 0:
        raise RuntimeError(f"Could not read the client's font files: {reply.stderr.strip()[-400:]}")
    if MARKER not in reply.stdout:
        raise RuntimeError("The client file reader gave no answer")
    files = json.loads(reply.stdout.rsplit(MARKER, 1)[1])
    missing = [f for f in FONT_FILES if f not in files]
    if missing:
        raise RuntimeError(f"The test copy has no {', '.join(missing)} for {locale}")
    fonts = parse_fonts([base64.b64decode(files[f]).decode("utf-8", "replace") for f in FONT_FILES])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"locale": locale, "fonts": fonts}, indent=1, sort_keys=True), encoding="utf-8")
    return fonts


def load(path: Path = FONTS_PATH) -> dict[str, float]:
    """The recorded sizes by font object name, or {} without a recording."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    fonts = data.get("fonts") if isinstance(data, dict) else None
    if not isinstance(fonts, dict):
        return {}
    return {name: float(v["size"]) for name, v in fonts.items()
            if isinstance(name, str) and isinstance(v, dict) and isinstance(v.get("size"), (int, float))}
