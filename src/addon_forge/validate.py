"""Static checks, intentionally scoped to WoW 3.3.5a (Lua 5.1, Interface 30300)."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re
import xml.etree.ElementTree as ET

from . import wowapi
from .lua51 import global_accesses, syntax_error

# Folders that hold offline specs or evidence, never loaded by the client.
NON_CLIENT_DIRS = {"tests", ".forge-runs"}


@dataclass(frozen=True)
class Diagnostic:
    severity: str
    message: str


@dataclass
class Toc:
    path: Path
    interface: str | None
    files: list[Path]
    saved_variables: list[str] = field(default_factory=list)


def read_toc(directory: Path, diagnostics: list[Diagnostic] | None = None) -> Toc | None:
    diagnostics = diagnostics if diagnostics is not None else []
    directory = directory.resolve()
    toc_files = sorted(directory.glob("*.toc"))
    if len(toc_files) != 1:
        diagnostics.append(Diagnostic("error", f"Expected exactly one top-level .toc, found {len(toc_files)}"))
        return None
    toc = toc_files[0]
    body = toc.read_text(encoding="utf-8-sig")
    interface = re.search(r"(?im)^##\s*Interface\s*:\s*(\S+)\s*$", body)
    saved = []
    for match in re.finditer(r"(?im)^##\s*SavedVariables(?:PerCharacter)?\s*:\s*(.+)$", body):
        saved += [n.strip() for n in match.group(1).split(",") if n.strip()]
    files = []
    for line in body.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        ref = (directory / line.replace("\\", "/")).resolve()
        if not ref.is_relative_to(directory):
            diagnostics.append(Diagnostic("error", f"TOC path escapes addon directory: {line}"))
        elif not ref.is_file():
            diagnostics.append(Diagnostic("error", f"Missing TOC file: {line}"))
        else:
            files.append(ref)
    return Toc(toc, interface.group(1) if interface else None, files, saved)


def _xml_lua_files(xml: Path, directory: Path, diagnostics: list[Diagnostic]) -> list[Path]:
    """Validate an XML file's well-formedness and its <Script>/<Include> file references."""
    try:
        root = ET.parse(xml).getroot()
    except ET.ParseError as exc:
        diagnostics.append(Diagnostic("error", f"{xml.name}: malformed XML: {exc}"))
        return []
    found = []
    for node in root.iter():
        tag = node.tag.rsplit("}", 1)[-1]
        target = node.get("file")
        if tag not in ("Script", "Include") or not target:
            continue
        ref = (xml.parent / target.replace("\\", "/")).resolve()
        if not ref.is_relative_to(directory) or not ref.is_file():
            diagnostics.append(Diagnostic("error", f"{xml.name}: missing {tag} file {target}"))
        elif ref.suffix.lower() == ".lua":
            found.append(ref)
        elif ref.suffix.lower() == ".xml":
            found += _xml_lua_files(ref, directory, diagnostics)
    return found


def load_order(directory: Path, diagnostics: list[Diagnostic] | None = None) -> list[Path]:
    """Lua files in the order the client executes them (TOC order, XML scripts inlined)."""
    diagnostics = diagnostics if diagnostics is not None else []
    directory = directory.resolve()
    toc = read_toc(directory, diagnostics)
    if toc is None:
        return []
    order = []
    for ref in toc.files:
        if ref.suffix.lower() == ".lua":
            order.append(ref)
        elif ref.suffix.lower() == ".xml":
            order += _xml_lua_files(ref, directory, diagnostics)
    return order


def _api_diagnostics(lua: Path, rel: str, accesses, defined: set[str],
                     dump: frozenset[str] | None) -> list[Diagnostic]:
    out = []
    reported = set()
    for access in accesses:
        where = f"{rel}:{access.line}"
        if access.kind == "method":
            hint = wowapi.MODERN_METHODS.get(access.method)
            key = ("m", access.method)
            if hint and key not in reported:
                reported.add(key)
                out.append(Diagnostic("error", f"{where}: :{access.method}() is not in 3.3.5a. {hint}"))
            continue
        name = access.name
        if access.kind == "get":
            hint = wowapi.LUA52_FIELDS.get((name, access.field))
            if hint and (name, access.field) not in reported:
                reported.add((name, access.field))
                out.append(Diagnostic("error", f"{where}: {hint}"))
                continue
        if name in defined and not wowapi.modern_global(name):
            continue
        hint = wowapi.modern_global(name)
        if hint and name not in reported:
            reported.add(name)
            out.append(Diagnostic("error", f"{where}: {name} is not available on 3.3.5a. {hint}"))
        elif access.kind == "get" and dump is not None and name not in dump \
                and name not in wowapi.LUA51_GLOBALS and name not in reported:
            reported.add(name)
            out.append(Diagnostic("warning", f"{where}: unknown global {name!r} (not defined by this "
                                             "addon and not in the 3.3.5a client dump)"))
    return out


# What addon code may do with the test bridge (FR-2.10, SECURITY.md SC-026): see that it is there and
# use its registration and assertion API. The bridge shares the client's Lua state with the addon, so
# anything else could change the report it judges (THREAT_MODEL.md T-013).
BRIDGE = "ForgeTestBridge"
# Forge's own bridge (the copy every plan installs), exempt by path, not by name.
FORGE_BRIDGE = Path(__file__).resolve().parents[2] / "wow" / "ForgeTestBridge"
BRIDGE_API = frozenset({"RegisterFrame", "RegisterTest", "Assert", "Read"})


def _bridge_diagnostics(rel: str, accesses) -> list[Diagnostic]:
    found = []
    for access in accesses:
        where = f"{rel}:{access.line}"
        if access.name == "seterrorhandler":
            found.append(Diagnostic("error", f"{where}: seterrorhandler replaces the client's error handler, "
                                             "which would hide Lua errors from the test bridge"))
        if access.name != BRIDGE:
            continue
        if access.kind == "set":
            found.append(Diagnostic("error", f"{where}: assigns {BRIDGE}; addons may only use its "
                                             "RegisterFrame, RegisterTest, Assert and Read"))
        elif access.use == "store":
            found.append(Diagnostic("error", f"{where}: changes {BRIDGE}.{access.field or '[...]'}; addons may "
                                             "only use its RegisterFrame, RegisterTest, Assert and Read"))
        elif access.use == "field" and access.field not in BRIDGE_API:
            found.append(Diagnostic("error", f"{where}: uses {BRIDGE}.{access.field or '[...]'}; addons may "
                                             "only use its RegisterFrame, RegisterTest, Assert and Read"))
        elif access.use not in ("field", "test"):
            found.append(Diagnostic("error", f"{where}: passes {BRIDGE} on (a copy is not checked); use "
                                             f"{BRIDGE}:RegisterFrame and the other calls directly"))
    return found


# Top-level windows (FR-2.11, DESIGN.md): named frames whose parent is UIParent. Hidden scanners such as
# a GameTooltip used to read item data are not windows.
_LUA_WINDOW = re.compile(r"""CreateFrame\(\s*["'](\w+)["']\s*,\s*["'](\w+)["']\s*,\s*UIParent\b""")
_XML_WINDOW = re.compile(r"""<(\w+)\b[^>]*?\bname\s*=\s*["'](\w+)["'][^>]*?\bparent\s*=\s*["']UIParent["']""")
_NOT_WINDOWS = {"GameTooltip", "Cooldown", "Model", "PlayerModel", "MessageFrame"}


def top_level_windows(directory: Path, files: list[Path]) -> dict[str, str]:
    """Named windows the client-loaded files create on UIParent: name -> 'file:line'."""
    found: dict[str, str] = {}
    for path in files:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        pattern = _LUA_WINDOW if path.suffix.lower() == ".lua" else _XML_WINDOW
        for match in pattern.finditer(text):
            kind, name = match.group(1), match.group(2)
            if kind not in _NOT_WINDOWS:
                line = text.count("\n", 0, match.start()) + 1
                found.setdefault(name, f"{path.relative_to(directory).as_posix()}:{line}")
    return found


def _layout_diagnostics(directory: Path, files: list[Path]) -> list[Diagnostic]:
    windows = top_level_windows(directory, files)
    if not windows:
        return []
    specs = "\n".join(p.read_text(encoding="utf-8-sig", errors="replace")
                      for p in sorted((directory / "tests").glob("*.spec.lua")))
    out = []
    for name, where in sorted(windows.items()):
        if not re.search(rf"""layoutIssues\(\s*(["']?){name}\1\s*[,)]""", specs):
            out.append(Diagnostic("error", f"{where}: window {name} has no offline layout spec; add a test "
                                           f"that fills it with full data and expects "
                                           f"forge.layoutIssues(\"{name}\") to be empty (DESIGN.md, FR-2.11)"))
    return out


def check_addon(directory: Path) -> list[Diagnostic]:
    directory = directory.resolve()
    diagnostics: list[Diagnostic] = []
    toc = read_toc(directory, diagnostics)
    if toc is None:
        return diagnostics
    if toc.interface != "30300":
        diagnostics.append(Diagnostic("error", "WoW 3.3.5a requires '## Interface: 30300'"))
    order = load_order(directory, diagnostics)
    lua_files = [p for p in directory.rglob("*.lua")
                 if not NON_CLIENT_DIRS & set(p.relative_to(directory).parts[:-1])]
    for unlisted in sorted(set(lua_files) - set(order)):
        diagnostics.append(Diagnostic("warning", f"{unlisted.relative_to(directory)} is not loaded by the .toc"))
    parsed = {}
    for lua in lua_files:
        rel = lua.relative_to(directory).as_posix()
        if lua.is_symlink():
            diagnostics.append(Diagnostic("error", f"Symlink not allowed: {rel}"))
            continue
        source = lua.read_bytes().removeprefix(b"\xef\xbb\xbf")
        if source.startswith(b"\x1bLua"):
            # Bytecode skips the parser and the offline sandbox (FR-2.9, SECURITY.md SC-025).
            diagnostics.append(Diagnostic("error", f"{rel} is precompiled Lua bytecode, not source"))
            continue
        error = syntax_error(source, rel)
        if error:
            diagnostics.append(Diagnostic("error", f"Lua 5.1 syntax: {error}"))
            continue
        parsed[lua] = (rel, global_accesses(source, rel))
    # Globals any file of this addon assigns count as defined for all files.
    defined = set(toc.saved_variables)
    for rel, accesses in parsed.values():
        defined |= {a.name for a in accesses if a.kind == "set"}
    dump = wowapi.known_globals()
    for lua, (rel, accesses) in parsed.items():
        diagnostics += _api_diagnostics(lua, rel, accesses, defined, dump)
        for access in accesses:
            if (access.kind == "set" and re.fullmatch(r"[a-z][a-z0-9]{0,5}", access.name)
                    and access.name not in toc.saved_variables):
                diagnostics.append(Diagnostic("warning", f"{rel}:{access.line}: assigns global "
                                                         f"{access.name!r}; missing 'local'?"))
    if directory != FORGE_BRIDGE:   # the bridge itself defines what it checks for
        for lua, (rel, accesses) in parsed.items():
            diagnostics += _bridge_diagnostics(rel, accesses)
    xml_files = [p for p in toc.files if p.suffix.lower() == ".xml"]
    diagnostics += _layout_diagnostics(directory, [p for p in order if p in parsed] + xml_files)
    if not lua_files:
        diagnostics.append(Diagnostic("warning", "No Lua files found"))
    if dump is None:
        diagnostics.append(Diagnostic("info", "No 3.3.5a client global dump; only known-modern APIs are "
                                              "checked (a recorded client dump in wow/api/ would add unknown-global warnings)."))
    # FR-14.3: the addon's own requirements, each covered by an offline spec.
    from .requirements import diagnostics as requirement_diagnostics
    diagnostics.extend(Diagnostic(severity, message) for severity, message in requirement_diagnostics(directory))
    return diagnostics


def is_valid(diagnostics: list[Diagnostic]) -> bool:
    return all(d.severity != "error" for d in diagnostics)
