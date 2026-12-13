"""Client driver for the browser backend (REQUIREMENTS.md FR-16, SECURITY.md SC-027).

The client is robinschweitz/wotlk-client: Blizzard's FrameXML from the user's
own client files, run in a headless Chromium, talking the 3.3.5a protocol to
Forge's realm through a small Node gateway. Forge copies none of its code; it
drives a checkout at the commit pinned here, only through the client's
automation commands (ARCHITECTURE.md DR-10):

    POST /v1/dev/agent/command {command, args, timeoutMs, page} -> {ok, result | error}

Everything runs on 127.0.0.1. The test passwords reach the gateway only
through its child environment (SC-011); Chromium gets a fresh profile in the
run folder; Forge ends exactly the processes it started (FR-16.9).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import threading
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from . import node_runtime

# The wotlk-client commit Forge drives (FR-16.1). Changing it is an explicit
# change, like the WoWControlSDK pin.
PINNED_COMMIT = "8f93c716d0569e80c0d82d08d56a8d82a5cc5b52"
# The automation commands Forge sends (SC-027); `lua` carries only fixed templates.
COMMANDS = frozenset({"state", "lua", "click", "wait", "errors", "events", "packets", "screenshot", "key", "camera",
                      "click-unit", "hover-unit", "walk-to"})
# The frame under the mouse: none (or WorldFrame) means the pointer is over the 3D world.
FOCUS_CODE = "local f = GetMouseFocus() return f and (f:GetName() or '?') or ''"
# On a covered click: the frame holding the mouse and its parents, each with + (visible) or - (not),
# so a failure names what really covered the object (live run 389e2a12d5e4).
FOCUS_CHAIN_CODE = ("local f, t = GetMouseFocus(), {} while f and #t < 6 do "
                    "t[#t + 1] = (f:GetName() or '?') .. (f:IsVisible() and '+' or '-') f = f:GetParent() end "
                    "return table.concat(t, '<')")
# Camera views that move an object out from under the interface: the turn (radians) and the zoom
# (yards, None: as it is). The object stands a few yards from the character (the boss_loot fixture);
# turning the camera around the character, or coming closer, moves it aside on the screen.
OBJECT_VIEWS = ((0.0, None), (0.5, None), (-0.5, None), (0.9, 2.0), (-0.9, 2.0), (1.4, 2.0), (-1.4, 2.0))
LOOPBACK = "127.0.0.1"
NOT_IMPLEMENTED = "is not implemented in wotlk-client"


class BrowserError(RuntimeError):
    """The browser client could not do what Forge asked (an infrastructure error)."""


def check_checkout(client_dir: Path, *, run=subprocess.run, pinned: str = PINNED_COMMIT) -> str:
    """The checkout's commit, when it is the pinned one with no local changes; else BrowserError."""
    if not (client_dir / "package.json").is_file() or not (client_dir / "src" / "gateway" / "main.ts").is_file():
        raise BrowserError(f"{client_dir} is not a wotlk-client checkout")
    head = run(["git", "-C", str(client_dir), "rev-parse", "HEAD"], capture_output=True, text=True)
    commit = head.stdout.strip()
    if head.returncode != 0 or not commit:
        raise BrowserError(f"Cannot read the commit of {client_dir}")
    if commit != pinned:
        raise BrowserError(f"wotlk-client is at {commit}, Forge pins {pinned}: check out the pinned commit")
    status = run(["git", "-C", str(client_dir), "status", "--porcelain", "--untracked-files=no"],
                 capture_output=True, text=True)
    if status.returncode != 0 or status.stdout.strip():
        raise BrowserError(f"wotlk-client at {client_dir} has local changes; Forge runs only the pinned commit")
    return commit


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind((LOOPBACK, 0))
        return probe.getsockname()[1]


# Where a Playwright Chromium build keeps its executable, newer layouts first
# (build 1248 uses chrome-win64; older builds chrome-win).
CHROMIUM_LAYOUTS = {
    "win32": ("chrome-win64/chrome.exe", "chrome-win/chrome.exe"),
    "darwin": ("chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing",
               "chrome-mac-x64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing",
               "chrome-mac/Chromium.app/Contents/MacOS/Chromium"),
    "linux": ("chrome-linux64/chrome", "chrome-linux/chrome"),
}


def playwright_root(platform: str = sys.platform) -> Path:
    if platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", "")) / "ms-playwright"
    if platform == "darwin":
        return Path.home() / "Library" / "Caches" / "ms-playwright"
    return Path.home() / ".cache" / "ms-playwright"


def find_chromium(configured: Path | None = None, *, root: Path | None = None, platform: str = sys.platform) -> Path:
    """The configured Chromium, else the pinned Playwright build (forge browser setup installs it)."""
    if configured:
        if not configured.is_file():
            raise BrowserError(f"Chromium not found at {configured}")
        return configured
    from .browser_setup import CHROMIUM_REVISION
    build = (root or playwright_root(platform)) / f"chromium-{CHROMIUM_REVISION}"
    for relative in CHROMIUM_LAYOUTS.get(platform, CHROMIUM_LAYOUTS["linux"]):
        if (build / relative).is_file():
            return build / relative
    raise BrowserError(f"Chromium build {CHROMIUM_REVISION} is not installed; run 'forge browser setup --approve-local-setup' "
                       "or set [browser] chromium")


@dataclass
class _Started:
    name: str
    process: subprocess.Popen


@dataclass
class BrowserClient:
    """One gateway and web server with one headless page per client ("1" main, "2" member)."""

    client_dir: Path
    client_files: Path          # the marked test copy's folder (its Data MPQs are read)
    run_dir: Path               # .forge-runs/browser/<run id>: add-ons, WTF, profiles, logs
    realm: tuple[int, int]      # authserver and worldserver ports on 127.0.0.1
    logins: dict[str, tuple[str, str]]  # page -> (account, password)
    locale: str = "deDE"
    chromium: Path | None = None
    node: str = field(default_factory=node_runtime.node_command)   # FR-17.9: Forge's own Node when installed
    popen: object = subprocess.Popen
    started: list[_Started] = field(default_factory=list)

    @property
    def addons_dir(self) -> Path:
        return self.run_dir / "addons"

    @property
    def wtf_dir(self) -> Path:
        return self.run_dir / "wtf"

    def _env(self, with_logins: bool) -> dict[str, str]:
        env = node_runtime.with_path({k: v for k, v in os.environ.items() if not k.startswith("TEST_")})
        env.update(CLIENT_DIR=str(self.client_files), AUTH_HOST=LOOPBACK, AUTH_PORT=str(self.realm[0]),
                   WORLD_HOST=LOOPBACK, WORLD_PORT=str(self.realm[1]), GATEWAY_HOST=LOOPBACK,
                   GATEWAY_PORT=str(self.gateway_port), ALLOWED_ORIGINS=self.origin,
                   VITE_GATEWAY_ORIGIN=f"http://{LOOPBACK}:{self.gateway_port}",
                   ADDONS_DIR=str(self.addons_dir), WTF_DIR=str(self.wtf_dir))
        if with_logins:
            for page, (account, password) in self.logins.items():
                suffix = "" if page == "1" else f"_{page}"
                env[f"TEST_ACCOUNT{suffix}"] = account
                env[f"TEST_PASSWORD{suffix}"] = password
        return env

    def _spawn(self, name: str, argv: list[str], env: dict[str, str] | None, cwd: Path | None) -> None:
        log = open(self.run_dir / f"{name}.log", "wb")
        flags = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if sys.platform == "win32" else {"start_new_session": True}
        process = self.popen(argv, cwd=str(cwd) if cwd else None, env=env, stdout=log, stderr=subprocess.STDOUT, **flags)
        self.started.append(_Started(name, process))

    def start(self, timeout: float = 90) -> None:
        for folder in (self.addons_dir, self.wtf_dir):
            folder.mkdir(parents=True, exist_ok=True)
        self.gateway_port, self.web_port = free_port(), free_port()
        self.origin = f"http://{LOOPBACK}:{self.web_port}"
        self._spawn("gateway", [self.node, "src/gateway/main.ts", "--test-login", "--agent"], self._env(True), self.client_dir)
        self._spawn("web", [self.node, "node_modules/vite/bin/vite.js", "--host", LOOPBACK, "--port", str(self.web_port),
                            "--strictPort"], self._env(False), self.client_dir)
        self._wait_http(f"http://{LOOPBACK}:{self.gateway_port}/health", timeout)
        self._wait_http(self.origin + "/", timeout)
        # A fresh checkout compiles its modules on the first request: do it before the page waits on it.
        self._wait_http(self.origin + "/src/browser/main.ts", max(timeout, 180))
        chromium = str(find_chromium(self.chromium))
        for page in self.logins:
            query = "autologin" if page == "1" else f"autologin={page}"
            # One browser per page: a background tab would be throttled while it logs in.
            self._spawn(f"chromium-{page}", [chromium, "--headless=new", f"--user-data-dir={self.run_dir / f'profile-{page}'}",
                                             "--no-first-run", "--no-default-browser-check", "--window-size=1600,900",
                                             # Chromium 1248's sandboxed network service cannot read chrome.exe on
                                             # Windows, crashes and leaves the first page load hanging; it runs
                                             # outside the sandbox, the pages stay sandboxed (SECURITY.md OD-012).
                                             "--disable-features=NetworkServiceSandbox", "--disable-extensions",
                                             # The page's console goes to chromium-<page>.log (evidence).
                                             "--enable-logging=stderr", "--v=0",
                                             "--ignore-gpu-blocklist", f"{self.origin}/?locale={self.locale}&{query}"], None, None)

    def _wait_http(self, url: str, timeout: float) -> None:
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            self._check_alive()
            try:
                with urllib.request.urlopen(url, timeout=timeout):
                    return
            except (urllib.error.URLError, OSError):
                time.sleep(0.5)
        raise BrowserError(f"{url} did not answer within {timeout:.0f} s")

    def _check_alive(self) -> None:
        for started in self.started:
            if started.process.poll() is not None:
                raise BrowserError(f"The {started.name} process ended (exit {started.process.returncode}); "
                                   f"see {self.run_dir / (started.name + '.log')}")

    def command(self, name: str, args: dict | None = None, *, page: str = "1", timeout: float = 30) -> object:
        if name not in COMMANDS:
            raise ValueError(f"Forge does not send the automation command {name!r}")
        body = json.dumps({"command": name, "args": args or {}, "timeoutMs": int(timeout * 1000), "page": page}).encode()
        request = urllib.request.Request(f"http://{LOOPBACK}:{self.gateway_port}/v1/dev/agent/command", data=body,
                                         headers={"content-type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=timeout + 10) as response:
                reply = json.loads(response.read())
        except urllib.error.HTTPError as exc:
            try:
                reply = json.loads(exc.read())
            except ValueError:
                raise BrowserError(f"The gateway answered {exc.code} to {name}") from exc
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise BrowserError(f"The gateway did not answer {name}: {exc}") from exc
        if not isinstance(reply, dict) or reply.get("ok") is not True:
            raise BrowserError(str(reply.get("error") if isinstance(reply, dict) else reply))
        return reply.get("result")

    def lua(self, code: str, *, page: str = "1") -> object:
        """The first value of a fixed Lua chunk; a Lua error raises BrowserError."""
        result = self.command("lua", {"code": code}, page=page)
        if not isinstance(result, dict):
            raise BrowserError("Malformed lua answer")
        if result.get("ok") is not True:
            raise BrowserError(f"Lua error: {result.get('error')}")
        values = result.get("values") or []
        return values[0] if values else None

    def rpc(self, page: str = "1"):
        """An SDK-shaped `lua.evaluate` for plan_steps and the bridge call (both send fixed Lua)."""
        def call(method: str, params: dict, expected_pid=None) -> dict:
            if method != "lua.evaluate":
                raise ValueError(f"The browser backend has no SDK method {method}")
            try:
                return {"ok": True, "result": self.lua(params["code"], page=page)}
            except BrowserError as exc:
                return {"ok": False, "error": str(exc)}
        return call

    def wait_lua(self, condition: str, *, page: str = "1", timeout: float = 60) -> bool:
        result = self.command("wait", {"lua": condition, "timeoutMs": int(timeout * 1000)}, page=page, timeout=timeout)
        return isinstance(result, dict) and result.get("ok") is True

    def wait_page(self, page: str, timeout: float = 240) -> None:
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            self._check_alive()
            try:
                self.command("state", page=page, timeout=5)
                return
            except BrowserError:
                time.sleep(1)
        raise BrowserError(f"Browser page {page} did not connect within {timeout:.0f} s")

    def enter_world(self, character: str, *, page: str = "1", timeout: float = 90) -> None:
        """From the login (autologin) into the world as `character`, the account's only character."""
        if not self.wait_lua("CURRENT_GLUE_SCREEN == 'charselect' and CharSelectEnterWorldButton:IsShown() "
                             "or (PlayerFrame and PlayerFrame:IsShown())", page=page, timeout=timeout):
            raise BrowserError(f"Page {page} reached neither character select nor the world"
                               + self._login_message(page))
        state = self.command("state", page=page)
        if not (isinstance(state, dict) and state.get("screen") == "world"):
            # Character select can show before the server's character list arrives (run da0297c3367e
            # read an empty list): give the list a moment; an empty account still fails below.
            self.wait_lua("GetNumCharacters() > 0", page=page, timeout=15)
            names = self.lua("local t = {} for i = 1, GetNumCharacters() do t[i] = (GetCharacterInfo(i)) end "
                             "return table.concat(t, ',')", page=page)
            if names != character:
                raise BrowserError(f"The account must hold exactly the character {character}, not {names!r}")
            self.command("click", {"target": "CharSelectEnterWorldButton"}, page=page)
            if not self.wait_lua("PlayerFrame and PlayerFrame:IsShown()", page=page, timeout=timeout):
                raise BrowserError(f"Page {page} did not enter the world")
        name = self.lua("return UnitName('player')", page=page)
        if name != character:
            raise BrowserError(f"In the world as {name!r}, the plan wants {character}")

    # While the interface reloads, the old Lua state (and this marker in it) is gone.
    # The fresh Lua state (the flag is gone), the world interface, and the new bridge has seen
    # PLAYER_LOGIN. Not IsLoggedIn: the browser client lacks it (runs 9caa5b7b0523, f936f8eca8d8).
    RELOADED = ("FORGE_RELOAD_PENDING == nil and PlayerFrame and PlayerFrame:IsShown() "
                "and ForgeTestBridge ~= nil and ForgeTestBridge.eventCounts "
                "and (ForgeTestBridge.eventCounts.PLAYER_LOGIN or 0) >= 1")

    def reload_ui(self, character: str, *, page: str = "1", forget=(), timeout: float = 60,
                  sleep=time.sleep) -> None:
        """ReloadUI on a page in the world (FR-16.19): a fresh Lua state and add-ons without a new login.
        The SavedVariables named in `forget` are set to nil first, so the reload saves them empty.
        Returns once the world interface, the bridge and PLAYER_LOGIN are back as `character`."""
        names = list(forget)
        if any(not isinstance(n, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", n) for n in names):
            raise ValueError("SavedVariables names must be Lua identifiers")
        clear = ("for _, n in ipairs({" + ", ".join(json.dumps(n) for n in names) + "}) do _G[n] = nil end "
                 if names else "")
        self.lua(clear + "FORGE_RELOAD_PENDING = true ReloadUI() return 'ok'", page=page)
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            self._check_alive()
            try:
                if self.wait_lua(self.RELOADED, page=page, timeout=5):
                    name = self.lua("return UnitName('player')", page=page)
                    if name != character:
                        raise BrowserError(f"After ReloadUI in the world as {name!r}, the plan wants {character}")
                    return
            except BrowserError as exc:
                if "the plan wants" in str(exc):
                    raise
            sleep(0.5)
        raise BrowserError(f"Page {page} did not come back from ReloadUI within {timeout:g} s")

    ADDON = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}")

    def _addon_names(self, names) -> list[str]:
        names = list(names)
        if any(not isinstance(n, str) or not self.ADDON.fullmatch(n) for n in names):
            raise ValueError("Add-on names must be folder names of letters, digits and _")
        return names

    def select_addons(self, enabled, disabled, *, page: str = "1") -> None:
        """The client's own EnableAddOn/DisableAddOn for the page's character; the next ReloadUI saves the
        selection in its AddOns.txt and loads by it (Wow.exe 0x5F76A0, 0x5F91E0; FR-16.19)."""
        on, off = self._addon_names(enabled), self._addon_names(disabled)
        self.lua("for _, n in ipairs({" + ", ".join(json.dumps(n) for n in on) + "}) do EnableAddOn(n) end "
                 "for _, n in ipairs({" + ", ".join(json.dumps(n) for n in off) + "}) do DisableAddOn(n) end "
                 "return 'ok'", page=page)

    def loaded_addons(self, names, *, page: str = "1") -> dict[str, bool]:
        """IsAddOnLoaded for each add-on on the page."""
        names = self._addon_names(names)
        answer = self.lua("local t = {} for i, n in ipairs({" + ", ".join(json.dumps(n) for n in names) + "}) do "
                          "t[i] = IsAddOnLoaded(n) and '1' or '0' end return table.concat(t, ',')", page=page)
        flags = answer.split(",") if isinstance(answer, str) and answer else []
        if len(flags) != len(names):
            raise BrowserError(f"IsAddOnLoaded gave {answer!r} for {names}")
        return {name: flag == "1" for name, flag in zip(names, flags)}

    def screenshot(self, path: Path, *, page: str = "1") -> Path:
        import base64
        shot = self.command("screenshot", page=page)
        data = shot.get("png", "") if isinstance(shot, dict) else ""
        if not data.startswith("data:image/png;base64,"):
            raise BrowserError("No screenshot")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(base64.b64decode(data.split(",", 1)[1]))
        return path

    def interact_target(self, *, page: str = "1") -> None:
        """A real right click on the player's target in the 3D world (the camera turns to it first)."""
        guid = self.lua("return UnitGUID('target')", page=page)
        if not isinstance(guid, str) or not re.fullmatch(r"0x[0-9A-Fa-f]{1,16}", guid):
            raise BrowserError("No target to click")
        unit = format(int(guid, 16), "x")
        self.command("camera", {"at": unit, "face": True}, page=page)
        self.command("click-unit", {"target": unit, "button": "RightButton"}, page=page)

    def select_unit(self, entry: int, *, page: str = "1") -> None:
        """A real left click on the nearest unit with this entry: the player targets it (FR-10.19)."""
        self._click_entry(entry, "LeftButton", page=page)

    def walk_to_unit(self, entry: int, *, page: str = "1") -> None:
        """The character walks to the nearest unit with this entry, as a player would (FR-10.25)."""
        if type(entry) is not int or not 1 <= entry <= 999999:
            raise BrowserError("Bad unit entry")
        walked = self.command("walk-to", {"target": str(entry), "within": 3}, page=page, timeout=45)
        if not isinstance(walked, dict) or walked.get("arrived") is not True:
            raise BrowserError(f"The character did not reach unit {entry}: {walked}")

    def use_object(self, entry: int, *, page: str = "1") -> None:
        """A real right click on the nearest game object with this entry (a chest, FR-10.19): the camera
        turns to it, then the click goes through the client's input path (wotlk-client opens it)."""
        self._click_entry(entry, "RightButton", page=page)

    def _click_entry(self, entry: int, button: str, *, page: str = "1") -> None:
        if type(entry) is not int or not 1 <= entry <= 999999:
            raise BrowserError("Bad game object entry")
        # A press on a frame (an addon's window over the object) never reaches the world, as in the
        # native client (live run 3bd0bea5f371): put the pointer on the object first, and while a frame
        # holds the mouse there, turn the camera so the object stands beside the interface.
        target = str(entry)
        aimed = self.command("camera", {"at": target, "face": True}, page=page)
        yaw = aimed.get("yaw") if isinstance(aimed, dict) else None
        seen = []
        for offset, distance in OBJECT_VIEWS:
            if offset or distance:
                if not isinstance(yaw, (int, float)):
                    break
                view = {"yaw": yaw + offset}
                if distance:
                    view["distance"] = distance
                self.command("camera", view, page=page)
            try:
                self.command("hover-unit", {"target": target}, page=page)
            except BrowserError:
                seen.append("off-screen")
                continue
            focus = self.lua(FOCUS_CODE, page=page)
            if focus in ("", "WorldFrame"):
                self.command("click-unit", {"target": target, "button": button}, page=page)
                return
            seen.append(str(self.lua(FOCUS_CHAIN_CODE, page=page))[:160])
        raise BrowserError(f"Game object {entry} is covered by the interface: {', '.join(dict.fromkeys(seen))}")

    def log_marks(self, *, page: str = "1") -> dict:
        """Where the client's error, event and packet logs stand now; they run on across ReloadUI, so a
        plan's evidence starts here (FR-16.7). A client that does not say gives {} (the whole log)."""
        state = self.command("state", page=page)
        logs = state.get("logs") if isinstance(state, dict) else None
        if not isinstance(logs, dict):
            return {}
        return {kind: int(logs[kind]) for kind in ("errors", "events", "packets")
                if isinstance(logs.get(kind), int) and logs[kind] >= 0}

    def log(self, kind: str, match: str, *, page: str = "1", since: int = 0) -> list:
        """The client's own event or packet log entries whose name matches (read-only evidence)."""
        if kind not in ("events", "packets"):
            raise ValueError(f"No client log {kind!r}")
        result = self.command(kind, {"match": match, "limit": 200, "since": int(since)}, page=page)
        return list(result.get("entries", [])) if isinstance(result, dict) else []

    def errors(self, *, page: str = "1", since: int = 0) -> list:
        result = self.command("errors", {"since": int(since)}, page=page)
        return list(result.get("entries", [])) if isinstance(result, dict) else []

    # The glue dialog the client shows a refused login in (GlueXML GlueDialog; the text of LOGIN_* strings).
    LOGIN_MESSAGE = ("return GlueDialog and GlueDialog:IsShown() and GlueDialogText "
                     "and GlueDialogText:GetText() or nil")

    def _login_message(self, page: str) -> str:
        """FR-16.23: what the client shows when the realm refuses a login (for example the account is
        still online), for the error; empty when it shows nothing or cannot be asked."""
        try:
            text = self.lua(self.LOGIN_MESSAGE, page=page)
        except BrowserError:
            return ""
        return f": login refused: {' '.join(text.split())[:200]}" if isinstance(text, str) and text.strip() else ""

    def close(self) -> None:
        """Ends the processes this client started, newest first; never any other process. Safe to call
        from the session watchdog's thread too (FR-16.14)."""
        lock = self.__dict__.setdefault("_close_lock", threading.Lock())
        with lock:
            self._close_started()

    def _close_started(self) -> None:
        for started in reversed(list(self.started)):
            process = started.process
            if process.poll() is not None:
                continue
            if sys.platform == "win32":
                subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True)
            else:
                import signal
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
        self.started.clear()

    def __enter__(self) -> "BrowserClient":
        try:
            self.start()
        except BaseException:
            self.close()
            raise
        return self

    def __exit__(self, *exc) -> None:
        self.close()


# What never goes into the client: specs, evidence, version control and caches (FR-4.9).
SKIP = {".git", "__pycache__", ".pytest_cache", "tests", ".forge-runs"}


def stage_addon(addon: Path, addons_dir: Path) -> Path:
    """Copies a valid addon into the browser client's add-on folder (FR-16.5): invalid addons
    and symlinks are refused, and specs and evidence stay behind."""
    from .validate import check_addon, is_valid
    addon = addon.expanduser().resolve()
    issues = check_addon(addon)
    if not is_valid(issues):
        raise ValueError("Cannot deploy invalid addon: " + "; ".join(d.message for d in issues if d.severity == "error"))
    if any(p.is_symlink() for p in addon.rglob("*")):
        raise ValueError("Addon source contains symlinks")
    target = (addons_dir / addon.name).resolve()
    if not target.is_relative_to(addons_dir.resolve()):
        raise ValueError("Unsafe destination")
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(addon, target, ignore=lambda _dir, names: [n for n in names if n in SKIP])
    return target
