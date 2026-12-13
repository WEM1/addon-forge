# Autonomous addon QA on a local test realm

> **Updated 2026-12-01.** Live acceptance runs in the headless browser client
> only ([browser-backend.md](browser-backend.md)); the real-client path was
> removed (REQUIREMENTS.md OQ-13). Sections below that still mention the
> real client describe history; see [Verification status](#verification-status).

## What belongs where?

- **OpenCode (or another agent):** reads [AGENTS.md](../AGENTS.md) and
  creates/revises addon code, offline specs and independent acceptance plans,
  calling Forge through the `addon-forge` MCP server (`opencode.json`).
  The former `forge ai` OpenAI-compatible backend was removed.
- **Python Forge CLI:** stages addons into the browser client, guards the
  Docker realm, launches approved fixtures, correlates reports, evaluates
  checks, archives evidence. It never executes model-generated shell/SQL commands.
- **Offline harness:** `forge check` (embedded Lua 5.1, bytecode API checks)
  and `forge spec` (headless 3.3.5a emulation) run in under a second without
  a client and gate every live run.
- **ForgeTestBridge (v5):** a development-only, Lua 5.1 / Interface 30300 addon
  staged into the browser client for each run; captures live UI state, chat,
  event counts, watched SavedVariables paths and Lua errors using 3.3.5a APIs,
  and returns the report as JSON through the client's automation command.
- **AzerothGhost:** real protocol clients connected to the disposable local
  AzerothCore server. They are not copies of the graphical WoW executable.
- **Original WoW installation:** out of scope. Never patch `Wow.exe`, alter
  your normal Rising Gods client, or copy account credentials into git.

## One-time setup

Follow [Local realm setup](local-realm.md) for an isolated client copy (the
browser client reads its files), AzerothCore and `forge.local.toml`, and
[browser-backend.md](browser-backend.md) for `forge browser setup`. Save the
test accounts in Windows Credential Manager with `client login save`.

Minimum requirements for **server fixtures**: running, loopback-only local
AzerothCore Docker Compose with Forge-generated `.env`; Go's module-selected
toolchain 1.26+ (`go1.25.5` with `GOTOOLCHAIN=auto` is fine);
`AC_WARDEN_ENABLED=0` **only for the test worldserver**.

To configure the optional local-only Warden setting, use an existing
`docker-compose.override.yml` if present (preserve its current contents),
or create one with:

```yaml
services:
  ac-worldserver:
    environment:
      AC_WARDEN_ENABLED: "0"
```

Check `docker compose config` before restarting **only** the worldserver:

```powershell
docker compose up -d --no-deps --no-build --force-recreate ac-worldserver
docker compose logs --tail 40 ac-worldserver
```

**Never use `docker compose down -v` or delete MySQL volumes to fix a test.**

## The offline loop (no client needed)

Every addon change should pass these before any real-client run; `agent
run-plan` re-runs both and stops early if either fails.

```powershell
.\.venv\Scripts\forge.exe new RaidTimer                 # addon + tests/RaidTimer.spec.lua + RaidTimer-acceptance.json
.\.venv\Scripts\forge.exe check projects\RaidTimer      # Lua 5.1 syntax, 3.3.5a API use, accidental globals
.\.venv\Scripts\forge.exe spec projects\RaidTimer       # headless 3.3.5a emulation + offline specs
.\.venv\Scripts\forge.exe api lookup IsInGroup Button:SetTextColor
```

`forge check` knows a built-in list of APIs that are definitely absent from
3.3.5a. A dump of the real client's globals and widget methods in
`wow/api/globals-30300.txt` (git-ignored, local data) gives complete coverage:
unknown globals are flagged by `check`, and the offline harness makes calls to
widget methods the real widget lacks fail like the client does. `forge api
dump`, which recorded it from the real client, was removed on 2026-12-01 with
the real-client path (OQ-13); an existing dump keeps working.

Offline results are **fast feedback, not acceptance**: the emulation reports
what it does not model (`not emulated offline` notes), and only the bridge
snapshot from the live client can pass a plan.

## Daily workflow

Live runs happen in the headless browser client only (REQUIREMENTS.md FR-16.12;
setup in [browser-backend.md](browser-backend.md)). Nothing opens on your
desktop. Preview a plan, then run it with your approval:

```powershell
.\.venv\Scripts\forge.exe --config forge.local.toml agent session projects\RaidTimer-acceptance.json
.\.venv\Scripts\forge.exe --config forge.local.toml agent session projects\RaidTimer-acceptance.json --approve-fixtures
```

The session checks and spec-tests the addons, starts the gateway and a
headless Chromium on 127.0.0.1, stages the addons and the bridge, logs in with
the vault credentials, enters the plan's character, runs the plan and logs out.
The real-client path (WoWControlSDK sessions, `agent prepare`) was removed on
2026-12-01 (OQ-13).

## Quick regression: real UI assertions with no new server players

Edit `examples/forge-example-scenario.json` and set `character` to the
local **character name** (e.g. `Test`, not the account login).
The bundled plan has `peers: 0` and checks:

```json
{
  "version": 1,
  "addon": "ForgeExample",
  "character": "Test",
  "peers": 0,
  "checks": [
    {"type": "player_in_world", "value": true},
    {"type": "frame_visible", "value": "ForgeExampleFrame"}
  ]
}
```

The session stages `examples/ForgeExample` and the bridge into the browser
client itself:

```powershell
.\.venv\Scripts\forge.exe --config forge.local.toml agent run-plan examples\forge-example-scenario.json
.\.venv\Scripts\forge.exe --config forge.local.toml agent run-plan examples\forge-example-scenario.json --approve-fixtures
```

The first command is a **read-only preview**. The approved command checks
sources, runs the offline specs, deploys the addon and bridge, runs a
correlated in-game smoke suite, receives the bridge v5 report, and evaluates
the independent JSON checks. The approval flag also authorizes server fixture
mutations when `peers > 0`. It doesn't automatically turn on a disabled
addon or restart an already-running WoW process.

Reports/screenshot evidence go into `examples\.forge-runs`.

### Plan check reference

| Check | Keys | Passes when the bridge snapshot shows |
| --- | --- | --- |
| `player_in_world` | `value: true` | the player unit exists |
| `frame_visible` | `value: "FrameName"` | the registered frame is shown |
| `frame_text_contains` | `frame`, `value` | the registered frame/FontString text contains `value` |
| `global_equals` | `path`, `value` | a dotted global path (e.g. `MyDB.history.1.item`) equals a string/number/boolean/null |
| `global_count` | `path`, `value: 0-1000` | the table at a dotted global path (e.g. `MyDB.history`) has exactly `value` array entries (`#t`) |
| `chat_contains` | `value` | a recent default-chat line contains `value` |
| `event_fired` | `value: "EVENT_NAME"` | the event fired at least once since the bridge loaded |
| `no_lua_errors` | `value: true` | the bridge captured no Lua errors |
| `party_count_at_least` | `value: 0-4` | the GUI player's party size |
| `target_player` | `value: true` (needs `peers`) | the target is a player |

`"steps"` act in the real client after fixtures and before the bridge suite
(bridge observer only; at most 30 steps and 180 s of waits). Each type maps to
one fixed SDK action:

| Step | Value | Action |
| --- | --- | --- |
| `slash` | `"/myaddon start"` | Runs one of **the addon's own** slash commands (checked against its `SLASH_*` definitions) |
| `roll` | `[low, high]` | `RandomRoll(low, high)` as the test character (a real server `/rnd`) |
| `wait` | seconds (≤ 60) | Lets timers and server messages arrive |
| `wait_until` | `["frame", "RegisteredFrame", "text", seconds]` or `["chat", "text", seconds]` | Ends as soon as the visible frame, or a chat line newer than the step, shows the text; fails as `not_seen` after the seconds (FR-16.17). Prefer it to a long `wait` |
| `click` | `"FrameName"` | Clicks a visible frame the addon registered with `ForgeTestBridge:RegisterFrame` |
| `hardware_click` | `"FrameName"` | Clicks a visible registered frame with a **real key press**: binds the fixed chord `CTRL-SHIFT-F10` to `CLICK FrameName:LeftButton`, presses it with `SendInput` in the WoW window, waits for the frame's `OnClick`, then restores the binding. For functions that refuse Lua calls (`ADDON_ACTION_BLOCKED`, e.g. `CalendarAddEvent`). The frame needs that global name (`CreateFrame("Button", "FrameName", ...)`); nobody may type while it runs |
| `paste` | `["EditBoxName", "text"]` | Pastes text (printable ASCII and newlines, no `\|`, up to 1000 characters) into a visible EditBox the addon registered, as a user pressing Ctrl+V would |
| `screenshot` | `"name"` | Saves the client window as `.forge-runs/<run id>/step-name.png` at that moment |
| `peer_roll` | `[low, high]` | The `master_loot` fixture's bot sends a real `/rnd` (`MSG_RANDOM_ROLL`), seen by the whole party |
| `peer_trade` | item ID | Trades that item from the test character's bags to the fixture's bot; both sides accept |
| `peer_say` | `[text]` or `[text, item ID]` | The fixture's bot says the text in party chat, followed by a link to the item that it builds from the realm's data. The text is 1-60 characters, starts with a letter and holds only letters, digits, spaces and `, . : ! ? ' -`, so it is never a command (SC-014) |

`"companions": ["OtherAddon"]` (up to 3, folders beside the plan) adds addons the
scenario needs as well, such as the raid lead's RaidLedger for the members'
RaidWishlist: they pass the same static and offline gates, are deployed
with the addon, steps may run their slash commands, and their Lua errors fail
the plan like the addon's own.

`"member": "Raidmember"` makes a **two-player plan**: after the main client,
the session starts a second test client and logs in that character with the
"member" credentials (create them once with `forge local-realm create-member
--account-name FORGEMEMBER --character Raidmember`). Steps and checks take an
optional `"client": "member"` to act on and observe that client; each
client's checks are judged against its own bridge snapshot, and screenshots
of it are saved as `step-NAME-member.png`. The `master_loot` fixture summons
the member next to the corpse and invites them too. `"member_addons":
["RaidWishlist"]` (some of the plan's addon and companions) makes the
member's character load only those addons, plus the test bridge, as a real
raid member would: the session writes that character's
`AddOns.txt` before it logs in. The second client is a second page of the
same browser session.

Adding `"raid_lead"` (`"fixtures": ["master_loot", "raid_lead"]`) makes the
bot raise the GUI character (and the member) to level 10, which a raid needs,
and hand party leadership to the GUI character after setting master loot, so
a plan can test inviting, converting to a raid and sorting groups
(`RaidLedger-raid-setup-acceptance.json`).

Adding `"boe_loot"` (`"fixtures": ["master_loot", "boe_loot"]`) kills The
Rake (creature 5807) instead of the Crimson Templar. Its stock loot table drops
Lionfur Armor (item 17922, uncommon, binds when equipped) at 100%, so plans can
test what an addon does with a bind-on-equip drop
(`RaidLedger-boe-popup-acceptance.json`). No world data is changed: the fixture
confirms the drop with a fixed read-only query and fails if the realm's loot
table no longer guarantees it. The Rake's stock world-loot reference may add a
random extra item.

Adding `"boss_fight"` (`"fixtures": ["master_loot", "boss_fight"]`) starts a
three-phase fight with Forge's own creature, Forge Test Boss (deDE
Forge-Testboss, entry 9500001), beside the GUI character (REQUIREMENTS.md
FR-10.8). Forge's server script `realm/lua_scripts/forge_boss_fight.lua` steers
it: the boss attacks, yells in the character's language and casts Frostbolt;
`{"type": "forge_boss", "value": "phase_2"}` and `"phase_3"` set its health to
65% or 32%, and it yells and switches to Fireball or Shadow Bolt; `"kill"`
kills it without loot. The steps go forward only. The fixture writes the
creature row once from `agent_scenarios/sql/forge_boss_fight.sql`
(`INSERT IGNORE`); the worldserver must then be restarted once
(`docker restart ac-worldserver`), and the first run says so. Example:
`examples/forge-boss-fight-scenario.json` with the observer addon
`examples/ForgeBossWatch`, which records the boss's casts from the combat log
(`UNIT_SPELLCAST_START` does not fire for a boss that is not the player's
target). The plan passed live in the browser client (run `7e6e4f4fbaea`,
wotlk-client `85ba517`).

`peer_roll`, `peer_trade` and `peer_say` need `"fixtures": ["master_loot"]`. A step the
client or bot does not perform (missing command, hidden button, trade not
completed) fails the plan with `stage: "steps"` and a log of the steps run.
The bridge suite also saves a final `RUN_ID.png` after the steps.

`"fixtures": ["master_loot"]` (bridge observer, `peers: 0`) keeps a real
master-loot window open on the GUI character while the suite runs: a
temporary AzerothGhost bot invites the character, sets master loot, and kills
the fixed Crimson Templar. It targets the corpse by its client-locale name
(looked up in the world DB) with SDK `TargetUnit`, then opens it with
`InteractUnit` or one press of a temporarily bound CTRL-SHIFT-F12 interact key
(previous binding restored). **Verified live** on the deDE test client.

## Protocol peers

Plans with `"peers": 1-4` ran AzerothGhost peers next to the real client. That
runner was removed on 2026-12-01 (OQ-13); the browser backend refuses peer
plans before a run (REQUIREMENTS.md FR-10.5, FR-16.6), except with the `party`
fixture. Two-player plans use the `member` second page instead.

`"fixtures": ["party"]` with `"peers": 1-4` (REQUIREMENTS.md FR-10.11) puts
the GUI character into one party with that many bots, for party frames and
party addons. The first bot dissolves the character's old group, summons it
and invites it; the client accepts the `PARTY_INVITE` popup found by name; the
other bots join. The fixture fails as `infrastructure_error` unless the client
counts exactly `peers` party members. It stands alone (no other fixture, no
`member`); when the plan ends the bots dissolve the group and log out, and the
result records the client's party count after that
(`fixtures.party.cleanup.party_count_after`). Example:
`examples/forge-party-scenario.json`.

## Have OpenCode build and test an addon

Run `opencode` from the Forge checkout. `AGENTS.md` gives it the
repository's addon/test contract and `opencode.json` registers the
`addon-forge` MCP server (`forge_new`, `forge_check`, `forge_spec`,
`forge_api_lookup`, `forge_plan_preview`, `forge_run_plan`, `forge_session`). Example
instruction:

> Build a WotLK 3.3.5a party addon under projects/MyParty with offline specs,
> register observed frames with ForgeTestBridge, write a measurable
> acceptance plan beside the addon folder, and get check and spec green.
> Preview the plan. Don't weaken failing tests. Report coverage gaps.

`forge_run_plan` and `forge_session` refuse to touch the client unless **you** started the
server with `forge mcp --allow-fixtures`; an agent cannot grant itself that
approval. Combat/quest scenarios are **not yet implemented**.

## Interpreting test outcomes

The four outcomes (`plan_only`, `passed`, `failed`, `infrastructure_error`)
are defined in [REQUIREMENTS.md](../REQUIREMENTS.md) FR-6.10. A `passed`
covers only **that specific scenario**.

On Windows the bridge report arrives as JSON from `ForgeTestBridge:RunJSON`
over the SDK; on Wine it is read from
`WTF/Account/*/SavedVariables/ForgeTestBridge.lua` after `/reload`. Python
correlates it with a random run ID and stores a JSON report and (when
available) PNG screenshot. Each snapshot can include player/target unit
data, party/raid counts, registered frame visibility/size/text, recent chat,
event counts, watched global values and captured Lua errors.

**Fail closed:** a missing/mismatched snapshot, outdated `bridgeVersion`,
stale report, wrong character, or unexpected client window must not be
silently interpreted as an addon success. Treat screenshots as supporting
evidence, not a substitute for independent assertions.

## Troubleshooting

| Symptom | Check / action |
| --- | --- |
| `ForgeTestBridge v5 is not loaded` | Check that the session staged the bridge (`.forge-runs/browser/<run>/addons`) and the client log |
| Offline stage fails in `run-plan` | Run `forge spec projects\Addon`; fix the addon (or stub an un-emulated API in the spec), never delete the check |
| Warden preflight error | Check the local-only Docker override and actual worldserver logs |
| Wrong Go version | Run `go version` **inside** AzerothCore's `e2e` folder with `GOTOOLCHAIN=auto` |
| Peer count mismatch | Update Forge; Go and Python readiness formats must agree |
| Login fails in the browser | `forge client login save` for the slot; see [browser-backend.md](browser-backend.md) |

## Verification status

These are **user-observed local results**, not a guarantee on other machines.
The rows below were measured on the real client, which was removed on
2026-12-01 (OQ-13); the browser backend's results are in
[browser-backend.md](browser-backend.md):

| Scenario | Status | Evidence |
| --- | --- | --- |
| Real-client smoke `bridge_loaded` and addon assertion | **Verified** | Correlated in-game SavedVariables round trip |
| `ForgeExample` independent frame/player checks | **Verified** | User-provided v2 report, all checks passed; run `4d29d6d11e33` |
| One AzerothGhost peer appears and is targeted | **Verified** | User-provided peer test passed; run `60bb9bfee84b` |
| Three-peer bot party / peer departure lifecycle | **Verified live** | v2 target assertions passed at stages `61f0feae27df` and `e88eaee835cd`; bot-only group, GUI player `party.count: 0` |
| Four-peer party, GUI player membership and party frames (`party` fixture) | **Verified live** | Run `f8c960fbe823` (2026-12-02): `party_count_at_least` 4 passed, four party frames on the screenshot, party count 0 after cleanup |
| Static checks, offline harness, plan schema, MCP server | **Unit-tested** | Test suite; RaidLedger loot flow passes offline |
| Bridge v3 SDK JSON transport, new plan checks | **Verified live** | `ForgeExample` and `RaidLedger` plans passed (runs `e7d96f13fde3`, `448b3ba9387b`) |
| `master_loot` fixture + `agent session` | **Verified live** | deDE corpse name from the world DB, SDK `TargetUnit`, temporarily bound interact key; `LOOT_OPENED` observed, no Lua errors |
| Offline layout check (`forge.layoutIssues`) | **Unit-tested; fix confirmed live by screenshot** | Reproduced the real overlaps; text widths are estimates |
| Plan `steps` + RaidLedger roll flow | **Verified live** | Real `/rnd` 61, re-roll 3 and 1-1000 roll 600: only 61 counted, `won by Test (61)` in party chat, award saved (run `cce23000b73e`) |
| SDK idle-logout loop fix | **Verified live** | One unbound key press after login: `PLAYER_CAMPING` dropped from ~13 to 1 per session |
| `forge api dump` | **Verified live** | 33,826 globals and 2,261 widget methods; found real `Button:SetTextColor` bug offline |
| Combat, quests, buffs, items and full autonomous QA | **Not implemented** | Future capability work |

Even verified smoke tests cover only their stated conditions. Preserve
screenshots/reports locally and do not commit any private realm credentials,
full client files, or login screens.
