# Addon Forge

Build and test **World of Warcraft 3.3.5a** (build 12340, Lua 5.1) addons, by hand or with an AI agent.
Forge checks your code for APIs that 3.3.5a does not have, runs your addon in an offline emulation in
seconds, and tests it live in a headless browser copy of the game client against your own local realm.
Nothing opens on your desktop, and the official `Wow.exe` never starts.

## Start here (5 minutes, no game needed)

```powershell
py -3.11 -m venv .venv
.venv\Scripts\pip install -e ".[windows]"
.venv\Scripts\forge
.venv\Scripts\forge test RaidLedger
```

`forge` alone shows what you can do. `forge test` lists every addon and its tests; `forge test <Addon>`
runs the static check and all offline specs. On Linux or macOS: `pip install -e .` and `.venv/bin/forge`.

**New here? Read [docs/getting-started.md](docs/getting-started.md).** It walks you from a fresh
checkout to changing an addon, writing a spec, running it live and releasing it.

## What Forge can do

| You want to | Command | Needs |
|---|---|---|
| See your addons and their tests | `forge test` | nothing |
| Check and spec-test an addon | `forge test ForgeExample` | nothing (any OS) |
| Start a new addon | `forge new MyAddon` | nothing |
| Ask whether an API exists on 3.3.5a | `forge api lookup GetNumGroupMembers` | nothing |
| Run an addon's live tests | `forge test ForgeExample --live --approve-fixtures` | one-time live setup (`forge setup`) |
| Run one live plan | `forge agent session examples/forge-example-scenario.json --approve-fixtures` | one-time live setup |
| Release an addon (commit it to your addons repository) | `forge release MyAddon --approve-fixtures` | live setup + `[release]` |
| Let an AI agent do all this | `forge mcp` (already in `.mcp.json`, `opencode.json`) | nothing |
| See what is installed | `forge doctor` | nothing |

`--approve-fixtures` is your OK: live tests log in test characters and spawn creatures and bots on
your local test realm. Without it, Forge only shows what it would do.

## How testing works

1. **Static check** (`forge check`): compiles every file with a real Lua 5.1 and flags APIs that do not
   exist on 3.3.5a (`C_Timer`, `IsInGroup`, `:SetColorTexture`, ...) with file:line and the 3.3.5a
   replacement. It also refuses bytecode, test-bridge tampering and windows without a layout spec.
2. **Offline specs** (`forge spec`): `tests/*.spec.lua` in the addon folder run in an emulated 3.3.5a
   client: real load order, SavedVariables, events, time, slash commands, clicks, chat, groups, loot,
   `/reload`. Seconds, any OS, no game. [How to write specs](docs/getting-started.md#4-write-a-spec).
3. **Live plans** (`.json` plan files beside the addon folder): the addon runs in
   [wotlk-client](docs/browser-backend.md), a browser reimplementation of the 3.3.5a client that uses
   your installed client's files, on your local AzerothCore realm. Fixtures can kill a creature and open
   a master-loot window, bring a bot that rolls, trades or talks, or log in a second player. Forge judges
   the result from an independent in-game snapshot, never from the addon's own claims.

A live run ends `passed`, `failed` (the addon is wrong) or `infrastructure_error` (the test setup or the
browser client could not do it; this says nothing about the addon). Evidence (result JSON, screenshots,
logs) is in `.forge-runs/` beside the plan.

## More

- [docs/getting-started.md](docs/getting-started.md): the guide for new users.
- [docs/browser-backend.md](docs/browser-backend.md) and [docs/local-realm.md](docs/local-realm.md): live
  setup in detail.
- [docs/qa-workflow.md](docs/qa-workflow.md): plans, steps, checks and troubleshooting.
- [AGENTS.md](AGENTS.md) and [docs/agent-playbook.md](docs/agent-playbook.md): rules and lessons for AI
  agents.
- [REQUIREMENTS.md](REQUIREMENTS.md) (what Forge does, with the status of each feature),
  [ARCHITECTURE.md](ARCHITECTURE.md), [SECURITY.md](SECURITY.md), [DESIGN.md](DESIGN.md) (addon UI rules).
- Forge's own tests: `.venv\Scripts\python -m pytest -q`.

Use Forge only with a private test realm and a client you own. Review AI-written Lua before you take an
addon into a real raid; the test bridge never goes into a release.

## License

MIT. The WoW client and all AzerothCore game assets are **not included**.
