# Getting started

From a fresh checkout to a tested addon change. Steps 1-4 need no game, no realm and no Docker; they
work on any OS. Steps 5-7 are the live tests, which need a one-time setup on Windows.

Commands are for Windows PowerShell in the checkout folder. On Linux or macOS use `.venv/bin/forge`.

## 1. Install

You need Python 3.11 or newer and Git.

```powershell
py -3.11 -m venv .venv
.venv\Scripts\pip install -e ".[windows]"
.venv\Scripts\forge
```

`forge` alone prints the most useful commands, the addons it found and whether live testing is set up.

## 2. Look around

```powershell
.venv\Scripts\forge test
```

This lists every addon in `examples/` (and `projects/`, where `forge new` puts yours), with its number
of offline spec files and live plans:

- an **addon** is a folder with a `.toc` (for example `examples/ForgeExample/`, or `RaidLedger/` in a
  [wow-addons](https://github.com/robinschweitz/wow-addons) checkout, where you run `forge` from the
  checkout's root);
- its **offline specs** are `tests/*.spec.lua` inside that folder; they never ship with the addon;
- its **live plans** are the `*-acceptance.json` files beside the folder, or in `forge/` there, that
  name it (for example `forge/RaidLedger-acceptance.json` in wow-addons).

## 3. Test an addon

```powershell
.venv\Scripts\forge test RaidLedger
```

Three parts:

1. **Static check**: real Lua 5.1 compile, and every API the addon uses that 3.3.5a lacks, with the
   file, the line and the 3.3.5a replacement. Ask about one API with `forge api lookup IsInGroup`.
2. **Offline specs**: every spec file in an emulated 3.3.5a client. If one fails, `forge spec RaidLedger`
   prints every test with its error and stack.
3. **Live plans**: listed, not run (step 6).

Do this after every change; it takes seconds. A new addon: `forge new MyAddon` writes
`projects/MyAddon/` with a window, a slash command, SavedVariables, a spec and a live plan that all pass.

## 4. Write a spec

Reproduce a bug as a failing spec first, then fix the addon. A spec file in `tests/`:

```lua
before_load(function()
    forge.setSaved("MyAddonDB", { logins = 2 })   -- SavedVariables as the client hands them over
end)

test("/myaddon toggles the window", function()
    expect("MyAddonFrame").toBeShown()
    forge.slash("/myaddon")
    expect("MyAddonFrame").toBeHidden()
end)

test("the window fits 25 raiders with long German names", function()
    forge.slash("/myaddon")                                    -- open it again (the last test hid it)
    local names = {}
    for i = 1, 25 do names[i] = "Großmütterchen" .. i end
    forge.raid(names)
    expect(forge.layoutIssues("MyAddonFrame")).toEqual({})   -- no overlap, nothing sticks out
    forge.sketch("full-raid", "MyAddonFrame")                 -- .forge-runs/sketches/*.svg to look at
end)
```

Each spec file starts in a fresh world; tests in one file share it, in order. Every spec file runs twice,
in an English (enUS) and a German (deDE) world, and passes only when it passes in both. So never
compare against words of one language: compare through your addon's own texts (`ns.L`) with
`forge.english(text)` (the English wording of a shown text) or `forge.L(key)` (a key in the world's
language); `forge.findText` finds a text by either. A spec that tests one language on purpose pins it
with `forge.locale("deDE")` in `before_load`. What the `forge` table can drive and observe:

| Area | Calls |
|---|---|
| Events and time | `forge.fire(event, ...)`, `forge.advance(seconds)` |
| Input | `forge.slash(text)`, `forge.click(frame)`, `forge.hardwareClick(frame)`, `forge.clickText(text)`, `forge.drag(frame, dx, dy)`, `forge.type(editbox, text)`, `forge.press(editbox, "ENTER")` |
| Players and groups | `forge.unit(token, fields)`, `forge.party{...}`, `forge.raid{...}`, `forge.guild{...}`, `forge.combat(true)` |
| Items and loot | `forge.item(id, fields)` (`cached = false`: unknown until a tooltip asks), `forge.bag(bag, slots, links)`, `forge.openLoot{...}`, `forge.roll(name, value)` |
| Chat and messages | `forge.chatEvent(event, text, sender)`, `forge.chat()`, `forge.lastChat()`, `forge.sent()`, `forge.addonMessages()` |
| Calendar | `forge.calendarPlayers{...}`, `forge.calendarEvents()`, `forge.invites()` |
| State | `forge.saved(name)`, `forge.setSaved(name, value)`, `forge.reload()`, `forge.text(name)`, `forge.findText(text)` |
| Languages | `forge.english(text)`, `forge.L(key)`, `forge.ns()`, `forge.locale("deDE")` (in `before_load`) |
| Protected and missing APIs | `forge.blocked()`, `forge.protectedCalls()`, `forge.stub(name, value)` |
| Layout | `forge.layoutIssues(frame)`, `forge.sketch(name, frame)` |

Matchers: `toBe`, `toEqual`, `toContain`, `toMatch`, `toBeNil`, `toBeTruthy`, `toBeFalsy`,
`toBeGreaterThan`, `toBeShown`, `toBeHidden`. The RaidLedger spec files in `RaidLedger/tests/`
of [wow-addons](https://github.com/robinschweitz/wow-addons) show nearly every call in use.

Three rules `forge check` enforces: every named window on `UIParent` needs a spec that calls
`forge.layoutIssues` on it; addon code may use the test bridge only through `RegisterFrame`,
`RegisterTest`, `Assert` and `Read`; and no precompiled bytecode. When the emulation lacks an API your
addon calls, the spec says so: stub it with `forge.stub(...)` and let the live plan prove the real one.

## 5. One-time live setup (Windows)

Live tests run your addon in [wotlk-client](browser-backend.md), a headless browser copy of the 3.3.5a
client, on a local AzerothCore realm in Docker. You need: Docker Desktop, Git, Go 1.26, Node (Forge can
install it), and a legally owned 3.3.5a client (German or English).

1. **Realm and a separate test copy of your client** ([details](local-realm.md)). First without
   `--approve-local-setup` to see what it would do:

   ```powershell
   .venv\Scripts\forge local-realm setup --source-wow "D:\WoW" --test-wow "D:\WoW-Forge-Test" --locale deDE --approve-local-setup
   ```

   It fetches AzerothCore and mod-ale at Forge's pinned commits, binds every port to 127.0.0.1, copies your client without your own settings,
   writes `forge.local.toml` and starts the realm (the first build takes a while).

2. **The test players** (passwords are generated and kept in Windows Credential Manager, never shown):

   ```powershell
   .venv\Scripts\forge local-realm create-player --slot main --account-name FORGETEST --character Test
   .venv\Scripts\forge local-realm create-player --slot member --account-name FORGEMEMBER --character Raidmember
   ```

   The example plans play `Test`; two-player plans add `Raidmember`.

   A second player lets live tests run on two browser clients at once (about half the time):

   ```powershell
   .venv\Scripts\forge local-realm create-lanes --count 1
   ```

   and add the `lanes = [...]` line it prints under `[browser]` in `forge.local.toml`.

3. **The browser client** ([details](browser-backend.md)):

   ```powershell
   .venv\Scripts\forge browser setup --approve-local-setup --install-prereqs
   ```

   Then add the `[browser]` lines it prints to `forge.local.toml`.

4. **Real font sizes for offline layout** (optional, reads only your client files):

   ```powershell
   .venv\Scripts\forge api fonts
   ```

   It writes `wow/api/fonts.json` (never committed), and offline specs then size every font object as
   the client does; without it they use the standard sizes.

5. **Check it**: `forge doctor`, and `forge` should say "Live testing: ready".

## 6. Run live tests

```powershell
.venv\Scripts\forge test RaidLedger --live --approve-fixtures
.venv\Scripts\forge test RaidLedger --live --approve-fixtures --plan calendar
```

`--approve-fixtures` is your OK to change the test realm: plans log in the test players and may spawn and
kill a creature, open a master-loot window, bring a bot that rolls, trades or talks, or form a raid.
Plans that play the same character share one login and reload the interface between them; with a
second player configured they run on two browser clients at once (`--lanes N` changes that). A plan
takes about half a minute to a minute; a session that hangs ends after at most 7 minutes.

Each plan ends as:

- `passed`: every check held in the game;
- `failed`: the addon did something wrong; read the failed checks, the step log and the screenshots;
- `infrastructure_error`: the setup or the browser client could not do it (realm down, a fixture failed,
  or wotlk-client lacks an API: `X is not implemented in wotlk-client`). This says nothing about your
  addon, and the rest of the plans are skipped.

Evidence is in `examples/.forge-runs/` (`<run id>.json`, `<run id>.png`, and `<run id>/` with `step-*.png` and the fixture log), and
every approved run is listed in `examples/.forge-runs/run-log.jsonl`.

A new plan: copy one from `examples/*-acceptance.json` and change `addon`, `steps` and `checks`. The
step and check types are in [qa-workflow.md](qa-workflow.md). Checks observe the game, never the addon's
own report, and a plan must never be weakened to make an addon pass.

## 7. Release

```powershell
.venv\Scripts\forge release examples\RaidLedger
```

shows the version, the plans and the files. With `--approve-fixtures` it runs every live plan of the
addon on exactly these files and, only if all pass, commits the addon to a new branch of your
`wow-addons` checkout (and the website bundle, if configured). Nothing is pushed. Set it up in
`forge.local.toml`:

```toml
[release]
addons_repo = "D:/wow-addons"
website_repo = "D:/raid-website"   # optional
```

## Working with an AI agent

Claude Code and OpenCode find Forge's MCP server through `.mcp.json` and `opencode.json`, and read
[AGENTS.md](../AGENTS.md). The agent tests with `forge_test`, and runs live plans with `forge_session`
only when you started the server with `forge mcp --allow-fixtures`. Tell it what the addon should do;
ask it to write the spec first.

## When something goes wrong

| You see | Do |
|---|---|
| `Live testing: not set up` | step 5; `forge.local.toml` must be in the checkout folder |
| `unknown global 'X'` in the check | probably an API from a newer client: `forge api lookup X` |
| `X is not emulated offline` in a spec | stub it with `forge.stub("X", ...)` and test it live |
| `window X has no offline layout spec` | add a spec that fills X and calls `forge.layoutIssues("X")` |
| `infrastructure_error` in a live run | read `error` and `stage`; `forge local-realm status`; the fixture log in `.forge-runs/` |
| `X is not implemented in wotlk-client` | a gap in the browser client, not in your addon: report it |
| `session time limit (N s) exceeded` | something hung; the `stage` says where |
