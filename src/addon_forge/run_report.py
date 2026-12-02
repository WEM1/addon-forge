"""What a live run did, written by Forge from its result (REQUIREMENTS.md FR-6.14 to FR-6.16).

An agent's own account of a run is hard to check. The summary and the page here come from the
result JSON and the evidence files only, so the human reads what Forge saw. The page is plain HTML
with no script and no network access; client text on it is escaped. It holds screenshots of the
user's client, so it stays local (SECURITY.md SC-018).
"""
from __future__ import annotations

import html
import re
import sys
from pathlib import Path

ESCAPES = re.compile(r"\|c[0-9a-fA-F]{8}|\|r|\|H[^|]*\|h|\|h|\|T[^|]*\|t")
OFFLINE_SHOWN = 12          # requirement IDs named in the summary before "and N more"
NOT_BUILT = ("not implemented", "removed", "deferred", "to be removed")


def plain(value, limit: int = 160) -> str:
    """Client text without its colour, link and texture codes, cut to `limit` characters."""
    text = ESCAPES.sub("", value) if isinstance(value, str) else repr(value)
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def checks_of(result: dict) -> list[dict]:
    return list((result.get("independent") or {}).get("checks") or [])


def offline_only(result: dict) -> list[str]:
    """The addon's built requirements that no live plan covers (FR-6.15): they are checked offline only."""
    addon = result.get("addon_dir")
    if not addon:
        return []
    from .requirements import file_of, parse, plan_covers
    path = file_of(Path(addon))
    if not path.is_file():
        return []
    requirements, _ = parse(path.read_text(encoding="utf-8"))
    covered = set().union(*plan_covers(Path(addon)).values()) if plan_covers(Path(addon)) else set()
    return [rid for rid, status in requirements.items()
            if rid not in covered and not any(word in status.lower() for word in NOT_BUILT)]


def _name(result: dict) -> str:
    return result.get("plan_file") or (result.get("plan") or {}).get("addon") or "plan"


def summary(result: dict) -> str:
    """A few lines of what happened, from the result alone (FR-6.15)."""
    status = str(result.get("status") or "unknown")
    checks = checks_of(result)
    head = f"{status.upper():20} {_name(result)}"
    facts = []
    if result.get("run_id"):
        facts.append(f"run {result['run_id']}")
    if checks:
        facts.append(f"{sum(bool(c.get('passed')) for c in checks)}/{len(checks)} checks")
    total = (result.get("timings") or {}).get("total")
    if total is not None:
        facts.append(f"{total:g} s")
    lines = [head + (f"  ({', '.join(facts)})" if facts else "")]
    if result.get("stage") or (status != "passed" and result.get("error")):
        lines.append(f"  stopped at {result.get('stage') or '?'}: {plain(result.get('error') or '', 300)}")
    for check in checks:
        if not check.get("passed"):
            where = f" [{check['client']}]" if check.get("client") else ""
            lines.append(f"  FAILED {check.get('type')}{where}: expected {plain(check.get('expected'))!s}, "
                         f"seen {plain(check.get('actual'))!s}")
    for step in result.get("steps") or []:
        if step.get("result") not in (None, "ok"):
            lines.append(f"  step {step.get('type')} {plain(step.get('value'), 60)}: {plain(step.get('result'), 120)}")
    errors = [e for entries in (result.get("client_errors") or {}).values() for e in entries or []]
    if errors:
        lines.append(f"  {len(errors)} Lua error(s) in the client: {plain(errors[0], 200)}")
    covered = result.get("requirements") or {}
    if covered:
        lines.append("  requirements: " + ", ".join(f"{rid} {state}" for rid, state in sorted(covered.items())))
    offline = offline_only(result)
    if offline:
        shown = ", ".join(offline[:OFFLINE_SHOWN])
        more = f" and {len(offline) - OFFLINE_SHOWN} more" if len(offline) > OFFLINE_SHOWN else ""
        lines.append(f"  offline only (no live plan covers them): {shown}{more}")
    if result.get("report"):
        lines.append(f"  report: {result['report']}")
    return "\n".join(lines)


# --- the page (FR-6.16) ------------------------------------------------------------------------

STYLE = """
:root { color-scheme: light dark; --ok: #1a7f37; --bad: #cf222e; --muted: #6e7781; --line: #d0d7de; }
body { font: 14px/1.45 system-ui, sans-serif; margin: 24px auto; max-width: 1100px; padding: 0 16px; }
h1 { font-size: 20px; } h2 { font-size: 16px; margin-top: 28px; }
.passed { color: var(--ok); } .failed, .infrastructure_error { color: var(--bad); }
.muted { color: var(--muted); }
table { border-collapse: collapse; width: 100%; }
th, td { border-bottom: 1px solid var(--line); padding: 4px 8px; text-align: left; vertical-align: top; }
td.v { font-family: ui-monospace, monospace; word-break: break-word; }
pre { white-space: pre-wrap; background: rgba(127,127,127,.1); padding: 10px; }
figure { display: inline-block; margin: 0 12px 12px 0; } figure img { max-width: 520px; border: 1px solid var(--line); }
figcaption { font-size: 12px; color: var(--muted); }
"""


def _e(value) -> str:
    return html.escape(value if isinstance(value, str) else repr(value))


def _mark(ok) -> str:
    return '<span class="passed">ok</span>' if ok else '<span class="failed">FAILED</span>'


def _relative(path: str, folder: Path) -> str | None:
    try:
        return Path(path).resolve().relative_to(folder.resolve()).as_posix()
    except (ValueError, OSError):
        return None


def _screenshots(result: dict, folder: Path) -> list[tuple[str, str]]:
    found: list[str] = []
    for step in result.get("steps") or []:
        if step.get("path"):
            found.append(step["path"])
    for fixture in (result.get("fixtures") or {}).values():
        if isinstance(fixture, dict):
            found += [v for k, v in fixture.items() if isinstance(v, str) and k.endswith("screenshot")]
    found += result.get("screenshots") or []
    if result.get("screenshot"):
        found.append(result["screenshot"])
    shots, seen = [], set()
    for path in found:
        rel = _relative(path, folder)
        if rel and rel not in seen and (folder / rel).is_file():
            seen.add(rel)
            shots.append((rel, Path(path).name))
    return shots


def page(result: dict, folder: Path) -> str:
    status = str(result.get("status") or "unknown")
    rows = []
    add = rows.append
    add(f"<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        f"<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        f"<title>Forge run {_e(result.get('run_id') or '')}</title><style>{STYLE}</style></head><body>")
    add(f"<h1><span class=\"{_e(status)}\">{_e(status.upper())}</span> {_e(_name(result))}</h1>")
    facts = [("Addon", (result.get("plan") or {}).get("addon")), ("Character", (result.get("plan") or {}).get("character")),
             ("Run ID", result.get("run_id")), ("Client commit", result.get("client_commit")),
             ("Lane", (result.get("lane") or {}).get("index"))]
    add("<p class=\"muted\">" + " · ".join(f"{k}: {_e(str(v))}" for k, v in facts if v) + "</p>")
    add("<h2>Summary</h2><pre>" + _e(summary({**result, "report": None})) + "</pre>")
    add("<p class=\"muted\">Written by Addon Forge from the run's result and evidence, not by an agent.</p>")

    steps = result.get("steps") or []
    if steps:
        add("<h2>Steps</h2><table><tr><th>#</th><th>Step</th><th>Value</th><th>Result</th><th>s</th></tr>")
        for n, step in enumerate(steps, 1):
            ok = step.get("result") == "ok"
            add(f"<tr><td>{n}</td><td>{_e(step.get('type'))}{' [' + _e(step['client']) + ']' if step.get('client') else ''}"
                f"</td><td class=\"v\">{_e(step.get('value'))}</td>"
                f"<td>{_mark(ok)}{'' if ok else ' ' + _e(step.get('result'))}</td><td>{_e(step.get('seconds', ''))}</td></tr>")
        add("</table>")
    planned = len((result.get("plan") or {}).get("steps") or [])
    if planned > len(steps):
        add(f"<p class=\"failed\">{planned - len(steps)} of {planned} steps did not run.</p>")

    checks = checks_of(result)
    if checks:
        add("<h2>Checks (judged from the bridge's independent snapshot)</h2><table>"
            "<tr><th></th><th>Check</th><th>Expected</th><th>Seen</th><th>Covers</th></tr>")
        for check in checks:
            add(f"<tr><td>{_mark(check.get('passed'))}</td><td>{_e(check.get('type'))}"
                f"{' [' + _e(check['client']) + ']' if check.get('client') else ''}</td>"
                f"<td class=\"v\">{_e(check.get('expected'))}</td><td class=\"v\">{_e(check.get('actual'))}</td>"
                f"<td>{_e(', '.join(check.get('covers') or []))}</td></tr>")
        add("</table>")

    covered = result.get("requirements") or {}
    offline = offline_only(result)
    if covered or offline:
        add("<h2>Requirements</h2>")
        if covered:
            add("<p>Covered by this run: " + ", ".join(
                f"{_e(rid)} <span class=\"{_e(state)}\">{_e(state)}</span>" for rid, state in sorted(covered.items())) + "</p>")
        if offline:
            add("<p>Not covered by any live plan (offline specs only): " + _e(", ".join(offline)) + "</p>")

    errors = {slot: entries for slot, entries in (result.get("client_errors") or {}).items() if entries}
    owned = ((result.get("test") or {}).get("main") or {}).get("details", {}).get("errors") if isinstance(
        (result.get("test") or {}).get("main"), dict) else None
    if errors or owned:
        add("<h2>Lua errors</h2>")
        for slot, entries in errors.items():
            for entry in entries:
                add(f"<pre>[{_e(slot)}] {_e(entry if isinstance(entry, str) else repr(entry))}</pre>")
        for entry in owned or []:
            add(f"<pre>[bridge] {_e(entry)}</pre>")

    shots = _screenshots(result, folder)
    if shots:
        add("<h2>Screenshots</h2>")
        for rel, name in shots:
            add(f"<figure><a href=\"{_e(rel)}\"><img src=\"{_e(rel)}\" alt=\"{_e(name)}\" loading=\"lazy\"></a>"
                f"<figcaption>{_e(name)}</figcaption></figure>")

    timings = result.get("timings") or {}
    if timings:
        add("<h2>Timings (s)</h2><p>" + " · ".join(f"{_e(k)} {_e(str(v))}" for k, v in timings.items()) + "</p>")
    add("<h2>Not covered by this run</h2><ul>"
        "<li>Only what the checks above name was judged; anything else the addon does was not observed.</li>"
        "<li>The page holds screenshots of your client: keep it local, do not publish it.</li>")
    for fixture in (result.get("fixtures") or {}).values():
        for limit in (fixture.get("limitations") or []) if isinstance(fixture, dict) else []:
            add(f"<li>Fixture: {_e(limit)}</li>")
    add("</ul></body></html>")
    return "\n".join(rows)


def write_page(result: dict) -> Path | None:
    """`<run_id>.html` beside the result JSON (FR-6.16); None for a run that never reached the client."""
    folder, run_id = result.get("evidence_dir"), result.get("run_id")
    if not folder or not run_id:
        return None
    path = Path(folder) / f"{run_id}.html"
    path.write_text(page(result, Path(folder)), encoding="utf-8")
    return path


def write_overview(results: list[dict], folder: Path, title: str) -> Path:
    """One page that links each plan's page (FR-6.16), named after the first run."""
    folder.mkdir(parents=True, exist_ok=True)
    first = next((r.get("run_id") for r in results if r.get("run_id")), "batch")
    path = folder / f"overview-{first}.html"
    rows = [f"<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            f"<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
            f"<title>{_e(title)}</title><style>{STYLE}</style></head><body><h1>{_e(title)}</h1>",
            "<table><tr><th>Outcome</th><th>Plan</th><th>Checks</th><th>Run</th><th>Stopped at</th></tr>"]
    passed = 0
    for result in results:
        status = str(result.get("status") or "unknown")
        passed += status == "passed"
        checks = checks_of(result)
        link = _relative(result["report"], folder) if result.get("report") else None
        name = _e(_name(result))
        cell = '<a href="' + _e(link) + '">' + name + "</a>" if link else name
        rows.append(f"<tr><td class=\"{_e(status)}\">{_e(status.upper())}</td>"
                    f"<td>{cell}</td>"
                    f"<td>{sum(bool(c.get('passed')) for c in checks)}/{len(checks)}</td>"
                    f"<td>{_e(result.get('run_id') or '')}</td>"
                    f"<td>{_e(result.get('stage') or '')} {_e(plain(result.get('error') or '', 200))}</td></tr>")
    rows.append(f"</table><p>{passed} of {len(results)} plans passed.</p>"
                "<p class=\"muted\">Written by Addon Forge from the runs' results. Keep it local: "
                "it links screenshots of your client.</p></body></html>")
    path.write_text("\n".join(rows), encoding="utf-8")
    return path


def progress(line: str, stream=None) -> None:
    """One progress line on standard error (FR-6.14), so standard output stays JSON."""
    stream = stream or sys.stderr
    try:
        print(f"[forge] {line}", file=stream, flush=True)
    except (UnicodeEncodeError, ValueError):
        print(f"[forge] {line}".encode("ascii", "replace").decode(), file=stream, flush=True)


def overview(results: list[dict], title: str) -> Path | None:
    """The overview page of a run of several plans (FR-6.16), beside the first plan's evidence."""
    folder = next((r.get("evidence_dir") for r in results if r.get("evidence_dir")), None)
    if not folder or len(results) < 2:
        return None
    try:
        return write_overview(results, Path(folder), title)
    except OSError:
        return None
