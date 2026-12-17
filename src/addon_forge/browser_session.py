"""`agent session` on the browser backend (REQUIREMENTS.md FR-16).

The plan's gates and judgement (FR-6.3, FR-6.5, FR-6.10): static checks -> offline specs -> deploy into the browser
client's add-on folder -> enter the world -> steps -> bridge suite ->
independent checks. What the backend cannot do yet is refused before any
process starts (FR-16.6). It is the only live acceptance, the release gate
included (FR-16.12).
"""
from __future__ import annotations

import json
import re
import threading
import time
from contextlib import ExitStack
import uuid
from dataclasses import asdict
from pathlib import Path

from .browser_client import NOT_IMPLEMENTED, BrowserClient, BrowserError, check_checkout, stage_addon
from .config import Config
from .loot_scenario import SHARD_KILLS
from .run_report import progress, summary, write_page
from .scenario_plan import evaluate, load_plan, slash_commands, watch_paths
from .validate import check_addon, is_valid

# Steps and fixtures the browser backend performs; peers only as the party fixture's bots (FR-10.11),
# and not the SDK observer.
STEPS = {"slash", "roll", "wait", "wait_until", "click", "hardware_click", "paste", "screenshot", "peer_roll", "peer_trade", "peer_trade_accept", "peer_say",
         "boss_kill", "boss_target", "chest_open", "quest_add", "shard_kill", "forge_boss", "instance_boss_kill", "instance_shard_kill", "master_looter"}
FIXTURES = {"master_loot", "raid_lead", "raid_group", "boe_loot", "boss_loot", "boss_fight", "icc25_instance", "party"}
PAGES = {"main": "1", "member": "2"}


def unsupported(plan: dict) -> list[str]:
    """Plan elements the browser backend cannot perform yet (FR-16.6)."""
    found = []
    if plan.get("observer", "bridge") != "bridge":
        found.append(f"observer {plan['observer']}")
    found += [f"fixture {name}" for name in plan.get("fixtures", []) if name not in FIXTURES]
    if plan.get("peers") and "party" not in plan.get("fixtures", []):
        found.append(f"{plan['peers']} peer(s)")
    found += sorted({f"step {step['type']}" for step in plan.get("steps", []) if step["type"] not in STEPS})
    return found


def _hardware_click_code(name: str) -> str:
    n = json.dumps(name)
    return ("local name = " + n + " local b = ForgeTestBridge local f = b and b.frames and b.frames[name] "
            "if not f then return 'missing' end if not f:IsVisible() then return 'hidden' end "
            "if type(f.Click) ~= 'function' then return 'not_clickable' end "
            "if f:GetName() ~= name or _G[name] ~= f then return 'no_global_name' end "
            "b.hardwareClicks = b.hardwareClicks or {} "
            "if not b.hardwareClicks[name] then b.hardwareClicks[name] = 0 "
            "f:HookScript('OnClick', function() b.hardwareClicks[name] = b.hardwareClicks[name] + 1 end) end "
            "return 'ready:' .. b.hardwareClicks[name]")


def browser_hardware_click(client: BrowserClient, sleep=time.sleep):
    """A real mouse click on the registered frame through the client's input path, proven by OnClick."""
    def click(name: str, lua, which: str) -> str:
        ready = lua(_hardware_click_code(name))
        if not isinstance(ready, str) or not ready.startswith("ready:"):
            return ready if isinstance(ready, str) else "client_error"
        before = float(ready.split(":", 1)[1])
        try:
            client.command("click", {"target": name}, page=PAGES[which])
        except BrowserError as exc:
            return f"click_refused:{exc}"
        for _ in range(12):
            now = lua("return ForgeTestBridge.hardwareClicks[" + json.dumps(name) + "]")
            if isinstance(now, (int, float)) and not isinstance(now, bool) and now > before:
                return "ok"
            sleep(0.25)
        return "not_clicked"
    return click


def _addons(plan: dict, plan_path: Path) -> list[Path]:
    from .layout import PLAN_FOLDER, addon_root
    root = addon_root(plan_path)
    addons = [(root / name).resolve() for name in (plan["addon"], *plan.get("companions", []))]
    for addon in addons:
        if not addon.is_relative_to(root) or addon == root or addon.name == PLAN_FOLDER or not addon.is_dir():
            raise ValueError(f"Addon folder {addon} not found alongside the plan")
    return addons


_GAP = re.compile(r"([A-Za-z_]\w*(?::[A-Za-z_]\w*)?) " + re.escape(NOT_IMPLEMENTED))


def _not_implemented(errors: list) -> list[str]:
    """The client functions and methods (`Type:name`) named by wotlk-client's gap errors (FR-16.8)."""
    names = set()
    for error in errors or []:
        names.update(_GAP.findall(error if isinstance(error, str) else json.dumps(error)))
    return sorted(names)


ENTRY_POINTS = ("cli", "mcp", "release")


def addons_hash(addons: list[Path]) -> str:
    """SHA-256 over the plan's addons as they go into the client: names, relative paths and bytes."""
    import hashlib
    from .browser_client import SKIP
    digest = hashlib.sha256()
    for addon in addons:
        for path in sorted(p for p in addon.rglob("*") if p.is_file()):
            relative = path.relative_to(addon)
            if SKIP & set(relative.parts):
                continue
            digest.update(f"{addon.name}/{relative.as_posix()}\0".encode())
            digest.update(path.read_bytes())
            digest.update(b"\0")
    return digest.hexdigest()


_LOG_LOCK = threading.Lock()


def _log_run(plan_path: Path, entry: str, addons: list[Path], result: dict, started: str) -> None:
    """FR-6.12 (SECURITY.md OD-008): one line per approved live run in `.forge-runs/run-log.jsonl`
    beside the plan: time, entry point, plan, the addons' content hash, run IDs and outcome."""
    run_ids = [result["run_id"]] if result.get("run_id") else []
    for test in (result.get("test") or {}).values() if isinstance(result.get("test"), dict) else []:
        if isinstance(test, dict) and test.get("run_id") and test["run_id"] not in run_ids:
            run_ids.append(test["run_id"])
    line = {"time": started, "entry": entry, "plan": plan_path.name, "plan_dir": str(plan_path.resolve().parent),
            "addons": [a.name for a in addons], "addons_sha256": addons_hash(addons), "run_ids": run_ids,
            "status": result.get("status"), "stage": result.get("stage"), "client_commit": result.get("client_commit")}
    log = plan_path.resolve().parent / ".forge-runs" / "run-log.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    with _LOG_LOCK, log.open("a", encoding="utf-8") as stream:   # lanes log at once (FR-16.21)
        stream.write(json.dumps(line) + "\n")


# FR-16.14: a session's time limit, counted from the start of the browser client.
SESSION_BASE_SECONDS = 240
MARROWGAR_SECONDS = 600
BOSS_STEP_SECONDS = 45   # TO BE DECIDED after one measured browser run of a lord_marrowgar plan
FIGHT_START_SECONDS, FIGHT_STEP_SECONDS = 60, 30   # boss_fight (FR-10.8): ASSUMPTION until measured live
# icc25_instance (FR-10.23): entering the instance, and leaving and unbinding at the end; each
# instance_boss_kill step. ASSUMPTION until measured live.
INSTANCE_START_SECONDS, INSTANCE_STEP_SECONDS = 120, 60
INSTANCE_SHARD_SECONDS = 240   # instance_shard_kill (FR-10.25): up to ten kills. ASSUMPTION until measured live.


def session_limit(plan: dict) -> float:
    if "lord_marrowgar" in plan.get("fixtures", []):
        return MARROWGAR_SECONDS
    steps = plan.get("steps", [])
    # A boss_loot step spawns and kills or opens (FR-10.19): 45 s each (ASSUMPTION until measured live).
    boss = sum(BOSS_STEP_SECONDS for s in steps if s["type"] in ("boss_kill", "boss_target", "chest_open", "quest_add"))
    # A shard_kill may kill its boss up to SHARD_KILLS times (2026-12-07).
    boss += sum(BOSS_STEP_SECONDS * SHARD_KILLS for s in steps if s["type"] == "shard_kill")
    fight = (FIGHT_START_SECONDS if "boss_fight" in plan.get("fixtures", []) else 0) + sum(
        FIGHT_STEP_SECONDS for s in steps if s["type"] == "forge_boss")
    instance = (INSTANCE_START_SECONDS if "icc25_instance" in plan.get("fixtures", []) else 0) + sum(
        INSTANCE_STEP_SECONDS for s in steps if s["type"] == "instance_boss_kill") + sum(
        INSTANCE_SHARD_SECONDS for s in steps if s["type"] == "instance_shard_kill")
    return SESSION_BASE_SECONDS + sum(s["value"] for s in steps if s["type"] == "wait") + boss + fight + instance


class _Watchdog:
    """Ends the session's processes once its time limit passes (FR-16.14). Every blocked call on those
    processes then fails; the session reports the time limit, not that follow-on error."""

    def __init__(self, seconds: float, kill):
        self.seconds, self._kill = seconds, kill
        self.stage, self.fired = "client", False
        self.marks: list[tuple[str, float]] = []   # FR-16.15: when each stage began
        self._timer = threading.Timer(seconds, self._expire)
        self._timer.daemon = True

    def mark(self, stage: str) -> None:
        if not self.fired:
            self.stage = stage
            self.marks.append((stage, time.monotonic()))

    def timings(self, end: float, first: int = 0, last: int | None = None) -> dict[str, float]:
        """Seconds per stage from the marks (FR-16.15); a stage marked twice adds up. `first` and `last`
        pick one plan's marks in a batch (FR-16.19)."""
        out: dict[str, float] = {}
        marks = self.marks[first:last]
        ends = [at for _, at in marks[1:]] + [end]
        for (stage, at), until in zip(marks, ends):
            out[stage] = out.get(stage, 0.0) + max(0.0, until - at)
        return {stage: round(seconds, 1) for stage, seconds in out.items()}

    def _expire(self) -> None:
        self.fired = True
        self._kill()

    def __enter__(self):
        self.marks.append(("client", time.monotonic()))
        self._timer.start()
        return self

    def __exit__(self, *exc) -> None:
        self._timer.cancel()

    def result(self) -> dict:
        return {"status": "infrastructure_error", "stage": self.stage,
                "error": f"session time limit ({self.seconds:g} s) exceeded"}


def run_browser_session(cfg: Config, plan_path: Path, *, approve: bool = False, client_factory=None,
                        credentials=None, checkout=check_checkout, entry: str = "cli",
                        time_limit: float | None = None, offline_gate: bool = True) -> dict:
    """Preview, or with approval run, the plan live; an approved run is logged (FR-6.12).
    `offline_gate=False` skips the offline specs, only for a counter-check on old code (FR-6.17)."""
    return run_browser_batch(cfg, [plan_path], approve=approve, client_factory=client_factory,
                             credentials=credentials, checkout=checkout, entry=entry, time_limit=time_limit,
                             offline_gate=offline_gate)[0]


def run_browser_batch(cfg: Config, plan_paths: list[Path], *, approve: bool = False, client_factory=None,
                      credentials=None, checkout=check_checkout, entry: str = "cli",
                      time_limit: float | None = None, character: str | None = None,
                      lane: int = 1, member: str | None = None, offline_gate: bool = True) -> list[dict]:
    """FR-16.19: preview or run several plans; plans that can share a login share one browser client.
    Every approved plan gets its own result file and run-log entry (FR-6.12)."""
    if entry not in ENTRY_POINTS:
        raise ValueError(f"Unknown entry point {entry!r}")
    from datetime import datetime, timezone
    results: list[dict] = [{} for _ in plan_paths]
    logs, ready = {}, []

    def log(index: int, result: dict) -> None:
        if approve:
            path, addons, started = logs[index]
            _log_run(path, entry, addons, result, started)
    for index, path in enumerate(plan_paths):
        started = datetime.now(timezone.utc).isoformat(timespec="seconds")
        logs[index] = (path, _addons(load_plan(path, character=character, lane=lane, member=member), path)
                       if approve else None, started)
        try:
            done, prepared = _prepare(cfg, path, approve=approve, credentials=credentials, checkout=checkout,
                                      character=character, lane=lane, member=member,
                                      offline_gate=offline_gate)
        except Exception as exc:
            log(index, {"status": "infrastructure_error", "error": str(exc)})
            raise
        if done is not None:
            if done.get("status") != "plan_only":
                done["summary"] = summary(done)
            results[index] = done
            log(index, done)
        else:
            ready.append((index, prepared))
    for group in _groups(ready):
        try:
            outcomes = _live(cfg, [prepared for _, prepared in group], client_factory=client_factory,
                             time_limit=time_limit, lane=lane)
        except Exception as exc:
            for index, _ in group:
                log(index, {"status": "infrastructure_error", "error": str(exc)})
            raise
        for (index, _), outcome in zip(group, outcomes):
            results[index] = outcome
            log(index, outcome)
    return results


def run_browser_lanes(cfg: Config, plan_paths: list[Path], *, lanes: int = 1, approve: bool = False,
                      client_factory=None, credentials=None, checkout=check_checkout, entry: str = "cli") -> list[dict]:
    """FR-16.21: the plans on up to `lanes` browser clients at once. Lane 1 is the plans' own character;
    lane k is `[browser] lanes[k-2]`. Plans with a literal character name never move; two-player plans
    move only to lanes with a member of their own, and only without a literal member name (#170)."""
    from .scenario_plan import literal_character
    if not 1 <= lanes <= 1 + len(cfg.browser_lanes):
        raise ValueError(f"--lanes {lanes} needs {lanes - 1} entries in [browser] lanes; "
                         f"forge.local.toml has {len(cfg.browser_lanes)}")
    if credentials is None:
        from .vault import _credentials
        credentials = lambda slot: _credentials(cfg.wow_dir, slot)  # noqa: E731
    raw = [json.loads(path.read_text(encoding="utf-8")) for path in plan_paths]
    load = [0.0] * lanes
    assigned: list[list[int]] = [[] for _ in range(lanes)]
    order = sorted(range(len(plan_paths)), key=lambda i: -session_limit(load_plan(plan_paths[i])))
    members = list(cfg.browser_lane_members) + [None] * (len(cfg.browser_lanes) - len(cfg.browser_lane_members))
    lane_members = [None, *members]
    for index in order:
        two_player = bool(raw[index].get("member"))
        if literal_character(raw[index]) or two_player and literal_character(raw[index], "member"):
            eligible = [0]
        else:
            eligible = [k for k in range(lanes) if k == 0 or not two_player or lane_members[k]]
        lane = min(eligible, key=lambda k: (load[k], k))
        assigned[lane].append(index)
        load[lane] += session_limit(load_plan(plan_paths[index]))
    lane_names = [None, *(character for _, character in cfg.browser_lanes)]
    lane_slots = [None, *(slot for slot, _ in cfg.browser_lanes)]
    results: list[dict] = [{} for _ in plan_paths]
    if approve and lanes > 1:
        # One offline run per addon before the lanes start, so they all reuse it (FR-16.16).
        from .agent_workflow import _offline
        for addon in {a for path in plan_paths for a in _addons(load_plan(path), path)}:
            _offline(addon)

    def run(lane: int) -> None:
        indices = sorted(assigned[lane])
        if not indices:
            return
        slot, second = lane_slots[lane], lane_members[lane]
        # A lane's member slot only for the plans that have a member; the others never ask for it.
        has_member = any(raw[i].get("member") for i in indices)
        lane_credentials = credentials if slot is None else (
            lambda which, slot=slot, second=second: credentials(slot) if which == "main"
            else credentials(second[0]) if which == "member" and second else credentials(which))
        try:
            outcomes = run_browser_batch(cfg, [plan_paths[i] for i in indices], approve=approve,
                                         client_factory=client_factory, credentials=lane_credentials,
                                         checkout=checkout, entry=entry, character=lane_names[lane],
                                         lane=lane + 1, member=second[1] if second and has_member else None)
        except Exception as exc:   # logged by the batch; the other lanes go on
            outcomes = [{"status": "infrastructure_error", "error": f"{type(exc).__name__}: {exc}"} for _ in indices]
        for index, outcome in zip(indices, outcomes):
            outcome["lane"] = {"index": lane + 1, "character": lane_names[lane] or raw[index]["character"]}
            if raw[index].get("member"):
                outcome["lane"]["member"] = (second[1] if second else raw[index]["member"])
            results[index] = outcome
    threads = [threading.Thread(target=run, args=(lane,), name=f"forge-lane-{lane + 1}") for lane in range(lanes)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return results


def _saved_variables(addons) -> tuple[str, ...]:
    """The SavedVariables and SavedVariablesPerCharacter the addons' .toc files declare (FR-16.19)."""
    from .validate import read_toc
    names: list[str] = []
    for addon in addons:
        toc = read_toc(Path(addon))
        for name in (toc.saved_variables if toc else []):
            if name not in names:
                names.append(name)
    return tuple(names)


def _groups(ready: list[tuple[int, dict]]) -> list[list[tuple[int, dict]]]:
    """Plans share a login when they log in the same characters and stage the same add-ons (FR-16.19)."""
    groups: dict[tuple, list] = {}
    for index, prepared in ready:
        plan = prepared["plan"]
        # Not member_addons: a reload switches the member's add-on selection (#169). The staged set, not
        # which of them is the plan's addon (RaidLedger with RaidWishlist, or RaidWishlist with RaidLedger).
        key = (plan["character"], plan.get("member"), tuple(sorted(str(a) for a in prepared["addons"])))
        groups.setdefault(key, []).append((index, prepared))
    return list(groups.values())


def _prepare(cfg: Config, plan_path: Path, *, approve: bool, credentials, checkout,
             character: str | None = None, lane: int = 1,
             member: str | None = None, offline_gate: bool = True) -> tuple[dict | None, dict | None]:
    """Everything before the client starts: validation, preview, static checks, offline specs and the
    logins. Returns (final result, None) when the plan ends here, else (None, what the live run needs)."""
    plan = load_plan(plan_path, character=character, lane=lane, member=member)
    addons = _addons(plan, plan_path)
    owners = tuple(a.name for a in addons)
    from .plan_steps import addon_slash_commands
    if plan.get("steps"):
        unknown = slash_commands(plan) - set().union(*(addon_slash_commands(a) for a in addons))
        if unknown:
            raise ValueError(f"Steps may only run the addon's own slash commands; {sorted(unknown)} are not defined")
    missing = unsupported(plan)
    operations = ["Validate addon sources",
                  "Run offline headless specs" if offline_gate else "Skip the offline specs (counter-check, FR-6.17)",
                  "Start the browser client (wotlk-client, headless Chromium, gateway on 127.0.0.1)",
                  "Deploy into the browser client's add-on folder", f"Enter the world as {plan['character']}"]
    if plan.get("member"):
        operations.append(f"Second player: {plan['member']} on a second browser page (member credentials)")
    if plan.get("fixtures"):
        operations.append("Run fixtures: " + ", ".join(plan["fixtures"]))
    if plan.get("steps"):
        operations.append("Run steps: " + ", ".join(f"{s['type']} {s['value']}" for s in plan["steps"]))
    operations += ["Run in-game bridge suite", "Check independent snapshot assertions", "Log out and stop the browser client"]
    preview = {"backend": "browser", "plan": plan, "plan_file": plan_path.name, "addon_dir": str(addons[0]),
               "operations": operations}
    if missing:
        preview["unsupported"] = missing
    if not approve:
        return {"status": "plan_only", **preview}, None
    if missing:
        return {"status": "infrastructure_error", "stage": "plan", **preview,
                "error": "The browser backend cannot run " + ", ".join(missing) + " yet"}, None
    started = time.monotonic()
    timings: dict[str, float] = {}     # FR-16.15

    def took(since: float) -> float:
        return round(time.monotonic() - since, 1)
    for checked in addons:
        errors = check_addon(checked)
        if not is_valid(errors):
            return {"status": "failed", "stage": "static", **preview, "error": f"Static validation failed for {checked.name}",
                    "diagnostics": [asdict(x) for x in errors], "timings": {"static": took(started), "total": took(started)}}, None
    timings["static"] = took(started)
    from .agent_workflow import BRIDGE_SRC, BRIDGE_VERSION, _offline
    offline_started = time.monotonic()
    for checked in addons if offline_gate else ():
        offline = _offline(checked)
        if offline["status"] != "passed":
            return {"status": "failed", "stage": "offline", **preview, "offline": {**offline, "addon": checked.name},
                    "error": "Offline specs failed; fix them before spending a live run",
                    "timings": {**timings, "offline": took(offline_started), "total": took(started)}}, None
        if offline.get("cached"):
            preview.setdefault("offline_cached", []).append(checked.name)
    timings["offline"] = took(offline_started)
    if not offline_gate:
        preview["offline_skipped"] = True
    if cfg.browser_client_dir is None:
        raise ValueError("Set [browser] client_dir in forge.toml to a wotlk-client checkout (forge browser setup)")
    try:
        commit = checkout(cfg.browser_client_dir)
    except BrowserError as exc:
        return {"status": "infrastructure_error", "stage": "client", **preview, "error": str(exc)}, None
    preview["client_commit"] = commit
    if credentials is None:
        from .vault import _credentials
        credentials = lambda slot: _credentials(cfg.wow_dir, slot)  # noqa: E731
    pages = {"main": "1", **({"member": "2"} if plan.get("member") else {})}
    logins = {PAGES[slot]: credentials(slot) for slot in pages}
    return None, {"plan": plan, "plan_path": plan_path, "addons": addons, "owners": owners, "preview": preview,
                  "timings": timings, "prepared": took(started), "pages": pages, "logins": logins}


def _live(cfg: Config, batch: list[dict], *, client_factory, time_limit: float | None,
          lane: int = 1) -> list[dict]:
    """One browser client for one or more prepared plans (FR-16.19): the first right after login, every
    further one after ReloadUI. Each gets its own run ID, evidence, result file and timings."""
    from .agent_workflow import BRIDGE_SRC, BRIDGE_VERSION
    first = batch[0]
    pages, logins = first["pages"], first["logins"]
    run_ids = [uuid.uuid4().hex[:12] for _ in batch]
    evidence = [p["addons"][0].parent / ".forge-runs" for p in batch]
    run_dir = evidence[0] / "browser" / run_ids[0]
    run_dir.mkdir(parents=True, exist_ok=True)
    factory = client_factory or BrowserClient
    client = factory(client_dir=cfg.browser_client_dir, client_files=cfg.wow_dir, run_dir=run_dir,
                     realm=(cfg.browser_auth_port, cfg.browser_world_port), logins=logins,
                     locale=cfg.browser_locale, chromium=cfg.browser_chromium)
    results = [{"status": "infrastructure_error", **p["preview"], "run_id": run_id, "evidence_dir": str(found)}
               for p, run_id, found in zip(batch, run_ids, evidence)]
    if len(batch) > 1:
        for n, result in enumerate(results):
            result["batch"] = {"index": n + 1, "of": len(batch), "first_run_id": run_ids[0]}
    limit = time_limit or sum(session_limit(p["plan"]) for p in batch)
    watchdog = _Watchdog(limit, getattr(client, "close", lambda: None))
    starts: list[int] = []      # the first watchdog mark of each plan
    current = 0
    prefix = f"lane {lane}: " if lane > 1 else ""

    def say(line: str) -> None:   # FR-6.14
        progress(f"{prefix}{batch[current]['plan_path'].name}: {line}")

    def mark(stage: str) -> None:
        watchdog.mark(stage)
        say(stage)
    try:
        with watchdog, client:
            for n, prepared in enumerate(batch):
                current, plan = n, prepared["plan"]
                since: dict = {}     # the first plan sees its client's logs from the login on
                if n == 0:
                    starts.append(0)
                    mark("deploy")
                    for addon in (*prepared["addons"], BRIDGE_SRC):
                        stage_addon(addon, client.addons_dir)
                    if plan.get("member_addons"):
                        # The member's account loads only these (and the bridge): its AddOns.txt, as the client reads it.
                        account = logins["2"][0].upper()
                        off = [a.name for a in prepared["addons"] if a.name not in plan["member_addons"]]
                        if off:
                            target = client.wtf_dir / "Account" / account / "AddOns.txt"
                            target.parent.mkdir(parents=True, exist_ok=True)
                            target.write_text("".join(f"{name}: disabled\r\n" for name in off), encoding="utf-8",
                                              newline="")
                    mark("login")
                    for slot, page in pages.items():
                        client.wait_page(page)
                        client.enter_world(plan["character"] if slot == "main" else plan["member"], page=page)
                else:
                    # A fresh Lua state, bridge and add-on files without a new login (FR-16.19).
                    starts.append(len(watchdog.marks))
                    mark("reload")
                    for addon in (*prepared["addons"], BRIDGE_SRC):
                        stage_addon(addon, client.addons_dir)
                    # Each plan starts without the saved data of the one before, like a new client.
                    forget = _saved_variables((*prepared["addons"], BRIDGE_SRC))
                    # The client's logs run on across ReloadUI: this plan's evidence starts here (FR-16.7).
                    since = {slot: client.log_marks(page=page) for slot, page in pages.items()}
                    names = [a.name for a in prepared["addons"]]
                    wanted = list(plan.get("member_addons") or names)
                    try:
                        if "member" in pages:   # this plan's member add-ons, loaded by the reload (#169)
                            client.select_addons([*[n for n in names if n in wanted], BRIDGE_SRC.name],
                                                 [n for n in names if n not in wanted], page=pages["member"])
                        for slot, page in pages.items():
                            client.reload_ui(plan["character"] if slot == "main" else plan["member"], page=page,
                                             forget=forget)
                        if "member" in pages:
                            loaded = client.loaded_addons(names, page=pages["member"])
                            results[n]["member_loaded"] = [name for name in names if loaded[name]]
                            if results[n]["member_loaded"] != [name for name in names if name in wanted]:
                                raise BrowserError(f"After ReloadUI the member loads {results[n]['member_loaded']}, "
                                                   f"the plan wants {[x for x in names if x in wanted]}")
                    except BrowserError as exc:
                        results[n].update(stage="reload", error=str(exc))
                        try:   # what the page showed when the reload did not come back
                            results[n]["screenshot"] = str(client.screenshot(evidence[n] / f"{run_ids[n]}-reload.png"))
                        except (BrowserError, OSError):
                            pass
                        raise
                results[n].update(_run(client, cfg, plan, prepared["owners"], run_ids[n], evidence[n], pages,
                                       BRIDGE_VERSION, mark=mark, lane=lane, since=since, say=say))
                say(results[n].get("status", "?"))
            # FR-16.23: no Logout() and its 20 s timer. Leaving the `with client` closes the processes,
            # which drops the realm connections; the next session logs in over the old one.
            mark("logout")
    except BrowserError as exc:
        results[current].update(status="infrastructure_error", error=str(exc))
        for later in results[current + 1:]:
            later.update(status="infrastructure_error", stage="batch",
                         error=f"not run: the shared browser client failed in an earlier plan ({exc})")
    except Exception:
        if not watchdog.fired:
            raise   # a killed process's follow-on error is replaced below
    finally:
        if watchdog.fired:   # FR-16.14, NFR-1.5: never passed or failed after the limit
            for result in results[current:]:
                for key in ("test", "independent", "steps", "fixtures"):
                    result.pop(key, None)
                result.update(watchdog.result())
        end = time.monotonic()
        for n, (prepared, result, run_id, found) in enumerate(zip(batch, results, run_ids, evidence)):
            if n < len(starts):
                last = starts[n + 1] if n + 1 < len(starts) else None
                until = watchdog.marks[last][1] if last is not None else end
                live = watchdog.timings(until, first=starts[n], last=last)
            else:
                live = {}
            result["timings"] = {**prepared["timings"], **live,
                                 "total": round(prepared["prepared"] + sum(live.values()), 1)}
            found.mkdir(parents=True, exist_ok=True)
            result["report"] = str(found / f"{run_id}.html")
            try:
                write_page(result)
            except OSError as exc:   # the run's outcome stands; the page is only a view of it
                result["report_error"] = str(exc)
                result.pop("report")
            result["summary"] = summary(result)
            (found / f"{run_id}.json").write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    return results


def _run(client: BrowserClient, cfg: Config, plan: dict, owners: tuple[str, ...], run_id: str,
         evidence_dir: Path, pages: dict[str, str], bridge_version: int, mark=lambda stage: None,
         lane: int = 1, since: dict | None = None, say=lambda line: None) -> dict:
    pids = {slot: int(page) for slot, page in pages.items()}
    # This run's fixture log and fixture and step screenshots (lanes run at once, FR-16.21).
    own = evidence_dir / run_id
    own.mkdir(parents=True, exist_ok=True)

    def rpc(method, params, expected_pid=None):
        return client.rpc(str(expected_pid or 1))(method, params)

    out: dict = {}
    with ExitStack() as stack:
        peer = None
        if "master_loot" in plan.get("fixtures", []):
            mark("fixture")
            from .loot_scenario import FixtureClient, master_loot_fixture
            fixture_client = FixtureClient(
                rpc=rpc, pid=pids["main"], member_pid=pids.get("member"),
                screenshot=lambda path, role="main": client.screenshot(path, page=pages[role]),
                interact=lambda: client.interact_target(page=pages["main"]),
                use_object=lambda entry: client.use_object(entry, page=pages["main"]),
                select_unit=lambda entry: client.select_unit(entry, page=pages["main"]),
                walk_to_unit=lambda entry: client.walk_to_unit(entry, page=pages["main"]))
            try:
                fixture = stack.enter_context(master_loot_fixture(
                    cfg, character=plan["character"], output=own, member=plan.get("member"), lane=lane,
                    lead="raid_lead" in plan["fixtures"], boe="boe_loot" in plan["fixtures"],
                    boss="boss_loot" in plan["fixtures"], fight="boss_fight" in plan["fixtures"],
                    instance="icc25_instance" in plan["fixtures"], raid="raid_group" in plan["fixtures"],
                    client=fixture_client))
            except RuntimeError as exc:
                return {"status": "infrastructure_error", "stage": "fixture", "error": f"master_loot fixture failed: {exc}",
                        **_evidence(client, evidence_dir, run_id, pages, since)}
            peer = fixture.pop("peer", None)
            out["fixtures"] = {"master_loot": fixture}
        if "party" in plan.get("fixtures", []):
            mark("fixture")
            from .loot_scenario import FixtureClient
            from .party_scenario import party_fixture
            fixture_client = FixtureClient(rpc=rpc, pid=pids["main"], member_pid=None,
                                           screenshot=lambda path, role="main": client.screenshot(path, page=pages[role]))
            try:
                out["fixtures"] = {"party": stack.enter_context(party_fixture(
                    cfg, character=plan["character"], peers=plan["peers"], output=own, client=fixture_client,
                    lane=lane))}
            except RuntimeError as exc:
                return {"status": "infrastructure_error", "stage": "fixture", "error": f"party fixture failed: {exc}",
                        **_evidence(client, evidence_dir, run_id, pages, since)}
        return _judge(client, cfg, plan, owners, run_id, evidence_dir, pages, bridge_version, rpc, pids, peer, out,
                      mark, since, say)


def _judge(client: BrowserClient, cfg: Config, plan: dict, owners: tuple[str, ...], run_id: str, evidence_dir: Path,
           pages: dict[str, str], bridge_version: int, rpc, pids: dict, peer, out: dict,
           mark=lambda stage: None, since: dict | None = None, say=lambda line: None) -> dict:
    """Steps, the bridge suite on every page and the independent checks (fixtures held open by the caller)."""
    from .bridge import bridge_run, judge
    from .plan_steps import StepFailed, run_steps
    if plan.get("steps"):
        mark("steps")

        def screenshot(name, which="main"):
            suffix = "" if which == "main" else "-" + which
            return client.screenshot(evidence_dir / run_id / f"step-{name}{suffix}.png", page=pages[which])
        try:
            out["steps"] = run_steps(plan["steps"], pids["main"], rpc=rpc, member=plan.get("member"), pids={k: v for k, v in pids.items() if k != "main"},
                                     screenshot=screenshot, hardware_click=browser_hardware_click(client), peer=peer,
                                     progress=lambda i, count, step: say(
                                         f"step {i}/{count} {step['type']} {str(step['value'])[:60]}"))
        except StepFailed as exc:
            return {**out, "status": "failed", "stage": "steps", "steps": getattr(exc, "log", []), "error": str(exc),
                    **_evidence(client, evidence_dir, run_id, pages, since)}
    reports = {}
    mark("suite")
    for slot, page in pages.items():
        suite_id = run_id if slot == "main" else uuid.uuid4().hex[:12]
        try:
            report = bridge_run("smoke", suite_id, watch_paths(plan, slot), rpc=rpc, pid=int(page))
        except RuntimeError as exc:
            return {**out, "status": "infrastructure_error", "stage": "suite", "error": f"{slot}: {exc}",
                    **_evidence(client, evidence_dir, run_id, pages, since)}
        reports[slot] = (suite_id, report)
    out.update(_evidence(client, evidence_dir, run_id, pages, since))
    tests, checks, status = {}, [], "passed"
    for slot, (suite_id, report) in reports.items():
        if report.get("bridgeVersion") != bridge_version or report.get("schemaVersion") != bridge_version:
            return {**out, "status": "infrastructure_error", "error": f"{slot}: the bridge is not v{bridge_version}"}
        test = asdict(judge(report, suite_id, ("bridge_loaded",), owners))
        tests[slot] = test
        # The bridge's captured errors, and as a fail-closed backstop the client's own error log, for
        # errors raised in the plan's addons: a client gap there says nothing about the addon.
        owned_log = [entry for entry in (out.get("client_errors") or {}).get(slot, [])
                     if any(f"Interface\\AddOns\\{owner}\\".lower() in json.dumps(entry).replace("\\\\", "\\").lower()
                            for owner in owners)]
        gaps = _not_implemented([*(test.get("details", {}).get("errors") or []), *owned_log])
        if gaps:
            return {**out, "status": "infrastructure_error", "test": tests,
                    "error": "The browser client lacks " + ", ".join(gaps) + " (FR-16.8); this says nothing about the addon"}
        if test["status"] != "passed":
            status = test["status"] if status == "passed" else status
        judged = evaluate(plan, report, slot)
        checks += judged["checks"]
        if judged["status"] != "passed":
            status = "failed" if status == "passed" else status
    from .requirements import covered_results
    result = {**out, "status": status, "test": tests, "independent": {"status": status, "checks": checks}}
    covered = covered_results(checks)
    if covered:
        result["requirements"] = covered     # FR-14.4
    return result


def _evidence(client: BrowserClient, evidence_dir: Path, run_id: str, pages: dict[str, str],
              since: dict | None = None) -> dict:
    """End screenshots, the client's Lua errors, its UI messages and its loot packets (FR-16.7), each log
    only from `since` on (per slot: where it stood before this plan's ReloadUI)."""
    found: dict = {"screenshots": [], "client_errors": {}, "client_messages": {}, "loot_packets": {}}
    for slot, page in pages.items():
        suffix = "" if slot == "main" else "-" + slot
        try:
            found["screenshots"].append(str(client.screenshot(evidence_dir / f"{run_id}{suffix}.png", page=page)))
        except BrowserError:
            pass
        marks = (since or {}).get(slot, {})
        try:
            found["client_errors"][slot] = client.errors(page=page, since=marks.get("errors", 0))
        except BrowserError:
            pass
        try:
            # The client's log filter matches plain text: one call per message kind.
            events = marks.get("events", 0)
            found["client_messages"][slot] = [*client.log("events", "UI_ERROR_MESSAGE", page=page, since=events),
                                              *client.log("events", "UI_INFO_MESSAGE", page=page, since=events)]
            found["loot_packets"][slot] = client.log("packets", "LOOT", page=page, since=marks.get("packets", 0))
        except (BrowserError, AttributeError):
            pass
    return found
