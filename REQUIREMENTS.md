# Addon Forge Requirements

This file owns WHAT Addon Forge must do. It was written from the existing code,
tests and docs (step A1 of [docs/spec-driven.md](docs/spec-driven.md)).

Each requirement has a status and evidence:

- `IMPLEMENTED`: code and an automated test show the behaviour. "Live" adds a
  recorded real-client run.
- `PARTIAL`: some of the behaviour exists, or it exists without a test or a
  live run.
- `NOT IMPLEMENTED`: a stated goal or user decision with no code yet.
- `TO BE REMOVED`: code exists, but the user decided to drop it. The ID stays
  so references still resolve.
- `DEFERRED`: wanted, but not now.
- `REMOVED`: the code was removed; the entry keeps the ID and its history.

Test evidence is `file::test` under `tests/`. All tests on `main` passed on
2026-10-20 (293 passed, 2 skipped). Evidence marked "PR #14" was on
the branch `linux-rootless-realm` (Linux headless runs, verified live on NixOS
on 2026-10-20). PR #14 was closed unmerged on 2026-12-01, after the real-client
path was removed (OQ-13): its code and tests are not on `main`, and the branch
keeps them. Decisions marked "decided 2026-10-20" come
from the first question pass (step A9). Secure-coding controls (credential
handling, sandbox limits, loopback-only binding, input validation) are in
`SECURITY.md`. This file states only the behaviour that users can see.

## Required Requirement Inputs

- Project purpose: Give a human or an AI agent a short, verifiable loop to
  build World of Warcraft 3.3.5a (build 12340) addons: create, check
  statically, test offline, and accept in a real test client.
- Primary users / actors: Addon developer (human: the owner and a few friends
  who make addons, on their own PCs); AI coding agent (through the
  MCP server or the CLI); human operator who owns the test client, the test
  realm and every approval; the AzerothCore test realm; AzerothGhost peer and
  fixture bots; the WoW 3.3.5a test client with the WoWControlSDK.
- Core workflows: create addon -> static check -> offline specs -> plan
  preview -> approved live acceptance run (`agent session` or `run-plan`) ->
  repair; set up the local realm and the test client; look up 3.3.5a APIs.
- Business objects / data entities: addon folder (`.toc`, Lua, XML,
  SavedVariables); offline spec (`tests/*.spec.lua`); acceptance plan (JSON);
  diagnostics; offline spec result; bridge report (snapshot); run result and
  evidence (`.forge-runs/`); 3.3.5a API data (client dump, decompilation
  index, Codex reference); test credentials (in Windows Credential Manager);
  `forge.toml` / `forge.local.toml`.
- External integrations: WoW 3.3.5a test client (`Wow.exe`); WoWControlSDK
  (external; built from a pinned commit with a Forge patch); AzerothCore
  (Docker Compose, rootful on Windows, rootless on Linux); AzerothGhost e2e
  (Go); MCP clients (OpenCode, Claude Code); Wine, Xvfb and xdotool (Linux);
  Nix (dev shell and package only); GitHub (source hosting only).
- Authentication / roles: The human operator grants real-client and realm
  mutation (`--approve-fixtures`, `forge mcp --allow-fixtures`,
  `--approve-local-setup`, `--approve-build`). Over MCP an agent cannot
  grant itself approval; an agent with a shell can pass CLI flags (THREAT_MODEL.md
  T-001, SECURITY.md OD-008). Test realm accounts: `main` and `member` credential slots, kept in
  Windows Credential Manager or the Linux Secret Service.
- Regulatory or privacy constraints: Use only an authorized private test realm
  and a legitimately owned client. Rules: `SECURITY.md` SC-006, SC-018.

## Functional Requirements

### 1. Addon scaffold (`forge new`, `forge_new`)

- **FR-1.1** The system MUST create `<root>/<Name>/` with a `.toc`
  (`## Interface: 30300`, a SavedVariables table `<Name>DB`), `Core.lua`, an
  offline spec in `tests/`, and `<root>/<Name>-acceptance.json`.
  *IMPLEMENTED: `src/addon_forge/scaffold.py`;
  `test_suite_tools.py::test_scaffold_passes_static_offline_and_plan_validation`*
- **FR-1.2** The scaffold MUST pass `forge check`, `forge spec` and plan
  validation without edits.
  *IMPLEMENTED: same test*
- **FR-1.3** The system MUST reject an addon name that does not start with a
  capital letter and have 3-40 letters or digits, and a test character name
  that is not 2-12 letters.
  *IMPLEMENTED: `scaffold.py` (`NAME`); no dedicated test*
- **FR-1.4** The system MUST refuse to overwrite an existing addon folder or
  plan file.
  *IMPLEMENTED: `scaffold.py` (`FileExistsError`); no dedicated test*

### 2. Static checks (`forge check`, `forge_check`)

- **FR-2.1** The system MUST report an error when the addon folder does not
  have exactly one top-level `.toc`, when `## Interface` is not `30300`, when
  a TOC entry is missing, or when a TOC entry leaves the addon folder.
  *IMPLEMENTED: `validate.py`; `test_validate.py::test_bad_interface_and_missing_file`,
  `::test_reject_toc_traversal`*
- **FR-2.2** The system MUST follow XML `<Script file>` and `<Include file>`
  entries in TOC load order, and report malformed XML and missing referenced
  files.
  *IMPLEMENTED: `validate.py::_xml_lua_files`; no dedicated test*
- **FR-2.3** The system MUST compile every Lua file with Lua 5.1 and report
  Lua 5.2+ syntax as an error with file and line.
  *IMPLEMENTED: `lua51.py`; `test_offline.py::test_lua52_syntax_is_rejected`*
- **FR-2.4** The system MUST report, with file:line and a 3.3.5a replacement
  hint, each use of a known-absent global, widget method or Lua 5.2 library
  field.
  *IMPLEMENTED: `test_offline.py::test_static_check_flags_modern_and_lua52_apis`,
  `::test_bytecode_reports_globals_fields_and_methods_with_lines`*
- **FR-2.5** When a 3.3.5a client global dump exists, the system MUST warn
  about each global the addon reads that is neither in the dump, defined by
  the addon, nor a Lua 5.1 global. Without a dump it MUST say that coverage is
  limited.
  *IMPLEMENTED: `test_offline.py::test_unknown_global_needs_client_dump`*
- **FR-2.6** The system MUST warn about Lua files the TOC does not load (except
  under `tests/` and `.forge-runs/`) and about short lowercase global
  assignments that are probably a missing `local`.
  *IMPLEMENTED: `validate.py`; no dedicated test*
- **FR-2.7** The system MUST report symlinked Lua files as errors.
  *IMPLEMENTED: `validate.py`; no dedicated test*
- **FR-2.8** `forge check` MUST exit 0 when there are no errors and 1
  otherwise, and MUST say that passing does not prove in-client correctness.
  *IMPLEMENTED: `cli.py`; `test_offline.py::test_static_check_accepts_real_addons`*
- **FR-2.9** `forge check` MUST report a Lua file that holds precompiled Lua
  bytecode instead of source as an error, so deploy refuses it too.
  *IMPLEMENTED (2026-12-01): `validate.check_addon`; `test_offline.py::test_precompiled_bytecode_is_refused_by_check_and_spec`. THREAT_MODEL.md
  T-004 (a bytecode `Core.lua` passed on 2026-10-21)*
- **FR-2.10** `forge check` MUST report an error when addon code changes the
  test bridge other than by calling `RegisterFrame` or `RegisterTest` (and,
  inside its registered tests, the read-only `Assert` and `Read`), or
  replaces the Lua error handler (`seterrorhandler`). Checking that the
  bridge is there (`if ForgeTestBridge then`) is allowed; assigning it, a field
  of it, any other field, or keeping or passing it on (a copy cannot be
  checked) is an error. Forge's own bridge folder is exempt by its path.
  *IMPLEMENTED (2026-12-01): `validate._bridge_diagnostics`, read from the
  bytecode (`lua51._first_use`, which fails closed); `test_offline.py::test_addons_may_only_register_and_assert_with_the_bridge`, `::test_forge_own_bridge_is_exempt_by_path_not_by_name`. Decided
  2026-10-21 (SECURITY.md OD-009, THREAT_MODEL.md T-013)*
- **FR-2.11** `forge check` MUST fail when a named top-level window of the
  addon (a frame created with `UIParent` as its parent) has no offline spec
  that fills it with full data and calls `forge.layoutIssues` on it.
  *IMPLEMENTED (2026-12-01): `validate.top_level_windows` (`CreateFrame(type,
  "Name", UIParent)` in loaded Lua and `parent="UIParent"` in TOC-listed XML;
  `GameTooltip` scanners are not windows) and `_layout_diagnostics` (a
  `tests/*.spec.lua` must call `forge.layoutIssues` with that name);
  `test_offline.py::test_every_window_needs_an_offline_layout_spec`;
  `forge new` writes such a test, and ForgeClock and ForgeExample got one.
  "Full data" cannot be checked statically: the spec's author fills the
  window (DESIGN.md). Decided 2026-10-21 (second question pass)*

### 3. 3.3.5a API knowledge (`forge api`, `forge_api_lookup`)

- **FR-3.1** For a global, `Widget:Method` or event name, lookup MUST answer
  `exists` true, false or unknown, with its source (client dump, local 12340
  decompilation, built-in list, Codex) and a hint for absent APIs.
  *IMPLEMENTED: `wowapi.py::lookup`;
  `test_suite_tools.py::test_lookup_uses_local_decompiled_client_registrations`,
  `::test_local_12340_decompilation_answers_native_apis_without_a_client_dump`*
- **FR-3.2** When local Codex data is present, lookup MUST add signatures and
  event payloads, and Codex data MUST NOT overrule a known-absent API.
  *IMPLEMENTED: `test_suite_tools.py::test_lookup_attaches_codex_signatures_and_payloads`,
  `::test_codex_never_overrules_known_absent_apis`,
  `::test_lookup_without_codex_data_is_unchanged`*
- **FR-3.3** `forge api lookup` MUST exit 1 when any name is known to be absent.
  *IMPLEMENTED: `cli.py`; no dedicated test*
- **FR-3.4** `forge api dump` MUST record the in-world test client's `_G` keys
  and widget methods in `wow/api/`, and MUST refuse when the client is not in
  the world.
  *REMOVED 2026-12-01 (OQ-13: the real-client path is gone; live runs use the browser backend, FR-16.12). Before: IMPLEMENTED (live: 33,826 globals, 2,261 methods):
  `test_suite_tools.py::test_api_dump_reassembles_chunks_and_fits_the_pipe`,
  `::test_api_dump_refuses_outside_world`*
- **FR-3.5** The MCP lookup tool MUST accept at most 50 names per call.
  *IMPLEMENTED: `mcp_server.py`; no dedicated test*
- **FR-3.6** `forge api fonts` MUST record the font file and size of every
  font object the client defines (`Interface\FrameXML\Fonts.xml` and
  `FontStyles.xml`, read from the marked test copy's MPQs through the pinned
  wotlk-client checkout's archive reader, sizes taken through `inherits`) in
  `wow/api/fonts.json`, and offline text sizes MUST use them when present.
  Without the file the emulator keeps its built-in sizes. The command only
  reads client files and writes nothing but that file (SC-018: not committed).
  *IMPLEMENTED (2026-12-02; run on the owner's test copy: 149 font objects):
  `client_fonts.record`, `parse_fonts`, `headless` (`FONTS_PATH`), `wow.lua`
  `fontSize`; `test_client_fonts.py`. Decided 2026-10-20 (DESIGN.md DQ-2); its
  source changed on 2026-12-02 from the removed `forge api dump` (FR-3.4) to
  the client's own font files. Read once on 2026-12-02 from the owner's test copy (deDE and enGB
  files identical): `GameFontNormal` 12, `GameFontNormalSmall` 10,
  `GameFontNormalLarge` 16, `ChatFontNormal` 14*

### 4. Offline specs (`forge spec`, `forge_spec`)

- **FR-4.1** The system MUST load the addon in a headless 3.3.5a emulation in
  real client order (TOC order, XML scripts inlined, SavedVariables after the
  files, `ADDON_LOADED`, `PLAYER_LOGIN`).
  *IMPLEMENTED: `test_offline.py::test_saved_variables_load_after_files_like_the_client`*
- **FR-4.2** The system MUST run a load-only smoke run plus each
  `tests/*.spec.lua`. Each spec file MUST get a fresh world; tests in one file
  share state in order.
  *IMPLEMENTED: `headless/__init__.py::run_specs`*
- **FR-4.3** Specs MUST be able to drive and observe the emulated client
  through the `forge` table (events, time, slash commands, clicks, hardware
  clicks, typing, units, party, raid, items, loot, rolls, combat, chat, addon
  messages, bags, guild, calendar, trade, tooltips, popups, SavedVariables,
  `/reload`, stubs, the addon's translations: `forge.L`, `forge.english`,
  `forge.ns`) and assert with `expect()` matchers.
  *IMPLEMENTED: `headless/wow.lua`; `README.md` (harness API);
  `test_offline.py::test_the_reference_addons_pass_all_specs` (RaidLedger and
  RaidWishlist from a pinned `wow-addons` commit in CI, FR-14.7)*
- **FR-4.4** The emulation MUST follow the audited 12340 client behaviour:
  OnUpdate only for visible frames, OnShow/OnHide on visibility changes,
  FontString text rules, FontString justification (`GetJustifyH`/`GetJustifyV`
  read back what was set, upper-case, defaulting to `CENTER`/`MIDDLE`; an
  unknown value is a usage error), events the client lacks never delivered, and
  `EditBox:SetText` running `OnTextChanged(self, false)` in the box's next
  frame update (after its OnUpdate, only while it is shown) and not at all for
  the text the box already holds (Wow.exe 0x975e80, 0x966580, 0x965460;
  wotlk-client `src/ui/methods.ts`; added 2026-12-01, the emulator ran it
  inside `SetText`).
  *IMPLEMENTED: `test_offline.py::test_emulation_matches_the_audited_client_behaviour`
  (the deferred text change: `tests/emulation/ClientFidelity/tests/text.spec.lua`),
  `::test_onupdate_runs_only_for_visible_frames`,
  `::test_events_the_client_lacks_are_ignored_and_reported`,
  `::test_decompiled_event_table_blocks_unlisted_events_in_offline_addon_specs`*
- **FR-4.5** The system MUST report each global, widget method, event and
  template that the emulation does not model: an error when it is known absent
  from 3.3.5a, a warning when it is missing from the client dump, and
  otherwise info that suggests `forge.stub`.
  *IMPLEMENTED: `headless/__init__.py::_classify`;
  `test_offline.py::test_client_method_dump_makes_missing_widget_methods_fail_like_the_client`,
  `::test_feature_detection_read_of_missing_method_is_not_an_error`*
- **FR-4.6** A load error, a runtime error, a failed test or an error
  diagnostic MUST fail the run; failures MUST NOT be hidden.
  *IMPLEMENTED: `test_offline.py::test_failures_are_reported_not_hidden`,
  `::test_load_error_and_modern_api_call_fail_the_run`*
- **FR-4.7** `forge.layoutIssues(frame)` MUST report overlapping and
  overflowing regions, using estimated text widths.
  *IMPLEMENTED (fix confirmed live by screenshot):
  `test_offline.py::test_layout_check_finds_overlap_overflow_and_respects_explicit_lines`*
- **FR-4.8** `forge.sketch(name, frame)` MUST save an SVG drawing of the frame
  to `.forge-runs/sketches/<Addon>-<name>.svg` beside the addon.
  *IMPLEMENTED: `test_offline.py::test_sketch_saves_an_svg_of_what_a_window_draws`*
- **FR-4.9** Spec files MUST NOT be loaded by the addon or deployed to the
  client.
  *IMPLEMENTED: `test_offline.py::test_spec_files_are_not_deployed_or_loaded`*
- **FR-4.10** `forge spec` MUST exit 0 only when every run passed, print a
  per-test summary, and print the full result with `--json`.
  *IMPLEMENTED: `cli.py`; no dedicated test*
- **FR-4.13** The emulation MUST model frame size and scale like the 12340
  client: `StartMoving`/`StartSizing` fail unless the frame is movable or
  resizable; `forge.drag(frame, dx, dy)` moves the frame that started moving,
  or sizes the one that started sizing within its `Min/MaxResize`;
  `OnSizeChanged` runs on the next frame, only when the size changed (also
  after `SetScale`; the scale reads back as a 32-bit float); a frame
  without its own size reports the size of its
  anchors; and `SetScale` scales a frame and its children on screen, so
  `forge.layoutIssues` sees a scaled window that leaves the screen.
  *IMPLEMENTED: `headless/wow.lua`;
  `tests/emulation/ClientFidelity/tests/size.spec.lua` (run by
  `test_offline.py::test_emulation_matches_the_audited_client_behaviour`)*
- **FR-4.14** The emulation MUST model the client's item cache: an item a
  spec declares with `forge.item(id, { cached = false })` gives no
  `GetItemInfo` answer, and asking again does not change that; showing it in
  a tooltip shows `RETRIEVING_ITEM_INFO` and caches it on a later frame; a
  looted item is cached. No event announces it (3.3.5a has none).
  *IMPLEMENTED: `headless/wow.lua`; `tests/emulation/ClientFidelity/tests/items.spec.lua`
  (live: RaidWishlist's hidden tooltip fetched never-seen item 20514,
  run `1e0dd41331cf`)*
- **FR-4.15** The emulation MUST let an addon with the Ace3 libraries load in
  the load-only smoke run, where no spec can stub anything: `IsLoggedIn` is true
  from `PLAYER_LOGIN` on, the `realmList` CVar is set, `GetSpellInfo` and
  `GetSpellLink` answer (`forge.spell(id, name)` names a spell, others read
  `Spell <id>`), and `ChatEdit_InsertLink` and `JumpOrAscendStart` exist.
  `geterrorhandler()` MUST give a handler that reports the error (FR-4.6), so
  errors the libraries catch with `xpcall` are not hidden.
  *IMPLEMENTED: `headless/wow.lua`; `tests/emulation/ClientFidelity/tests/ace.spec.lua`
  (run by `test_offline.py::test_emulation_matches_the_audited_client_behaviour`);
  found porting Comix-WotLK, 2026-10-30*
- **FR-4.12** `forge spec` MUST run every spec file once in a deDE and once in
  an enUS world, and a spec passes only when it passes in both. Specs MUST NOT
  assert exact locale-specific words; they compare against the addon's own
  text keys or the client's GlobalStrings. A spec file that pins its locale
  with `forge.locale("deDE")` (or `"enUS"`) tests that translation and runs
  once, in that world. The German world answers `GetLocale()` with `deDE` and
  gives the emulation's own client texts (roll results, group and trade
  errors, ...) as the deDE client's GlobalStrings. Specs compare through
  `forge.english(shown)` (what the addon showed, read back in English through
  its own `ns.L` table, also for parts of a message) and `forge.L(text)` (an
  English text in this world's language); `forge.findText`/`clickText` also
  find a text by its English wording.
  *IMPLEMENTED (2026-12-01): `headless.run_specs`, `spec_locales`,
  `CLIENT_STRINGS` (read once from the test copy's `locale-deDE.MPQ`;
  `CALENDAR_ERROR_PLAYER_NOT_FOUND` has no deDE entry there and stays
  English); `headless/wow.lua` `forge.L`, `forge.english`, `forge.ns`;
  `test_offline.py::test_every_spec_runs_in_english_and_german_and_compares_through_the_addons_texts`;
  `tests/emulation/ClientFidelity/tests/locale_deDE.spec.lua`. RaidLedger
  (678 runs) and RaidWishlist (195) pass in both worlds after rewriting their
  specs to compare in English; where one German word stands for two English
  ones ("SPIELER": TALLY and PLAYER; "zählt nicht"), a spec compares forward
  with `forge.L`. `boss_names.spec.lua` and RaidWishlist's
  `catalogue.spec.lua` pin enUS: their deDE twins test the German names.
  Decided 2026-10-21 (second question pass)*
- **FR-4.11** The offline emulator MUST refuse to load addon or spec files
  that hold precompiled Lua bytecode, and report a load error.
  *IMPLEMENTED (2026-12-01): `headless/wow.lua` (`loadSource` for addon and spec
  files), `lua51.compile_chunk`; `test_offline.py::test_precompiled_bytecode_is_refused_by_check_and_spec`. THREAT_MODEL.md T-004 (such a file loaded
  and ran on 2026-10-21)*
- **FR-4.16** `forge spec`, `forge test`, the MCP tools and the live offline
  gate MUST run the spec runs (load smoke and each spec file in each world,
  every one a fresh world, FR-4.2) in parallel worker processes: by default
  one per CPU core, never more, and set by `--jobs N` (`spec`, `test`) or the
  environment variable `FORGE_SPEC_JOBS`; 1 runs them one after another in
  Forge's own process. The result MUST be the same as a serial run's, in the
  same order. Workers MUST read the same API data and font sizes as Forge's
  process. A worker that dies MUST fail its run with the error, never pass it;
  a run over its instruction budget or memory cap fails only that run
  (SC-008).
  *IMPLEMENTED (2026-12-08, offline): `headless.spec_jobs`, `_run_jobs` (a
  process pool; workers get the parent's `wowapi` paths and `FONTS_PATH`),
  `cli.py` (`--jobs`); `test_parallel_specs.py` (7 tests; Forge's own tests
  run serially unless they ask for workers, `conftest.py`). Measured on the
  owner's PC (20 threads): `forge spec RaidLedger` (918 tests, 155 runs) took
  26.5 s with one worker and 4.6 s with 20, with an identical JSON result.
  Issue #167, planned 2026-12-07 (owner: "das Testen muss effizienter
  werden")*
- **FR-4.17** `forge spec <Addon> --file NAME ...`, `forge test <Addon> --file
  NAME ...` and the MCP tools `forge_spec` and `forge_test` (`files`) MUST run
  only the named spec files (`NAME` or `NAME.spec.lua` in `tests/`), each in
  every world it runs in (FR-4.12), plus the load smoke run. The result MUST
  name the files as `subset` and say that it is not a full offline pass. A name
  with no spec file MUST fail and list the addon's spec files. A subset result
  MUST NOT be stored as the offline gate's passing result (FR-16.16), and
  `forge test --file` MUST NOT run live plans.
  *IMPLEMENTED (2026-12-08, offline): `headless.select_spec_files`,
  `run_specs(files=...)`, `spec_cache.offline_gate` (never stores or reuses a
  subset), `cli.py` (`--file`), `workbench.test_addon`, `mcp_server.Forge`;
  `test_spec_subset.py` (5 tests). Issue #168, decided 2026-12-08 by the owner
  (all three entry points). While fixing one bug the whole suite ran after each
  edit (RaidLedger: about 85 s)*
- **FR-4.18** When a spec file fails while it loads, the summary line of
  `forge spec` and the offline line of `forge test` MUST say that the run
  failed and name the file (`forge test`: how many files, with their errors
  below), because the counts know only the tests that were registered. The
  result lists the files as `not_loaded`. A summary of any failed run starts
  with `FAILED`. A client global read or set at the top of a spec file (for
  example `time()`) MUST give an error with the global, the file and the line
  that says that the emulated client exists only inside `before_load` and
  tests.
  *IMPLEMENTED (2026-12-31, offline): `headless._not_loaded`,
  `headless/wow.lua` (`specWorld`), `cli._print_specs`,
  `workbench.print_result`; `test_spec_load_summary.py` (9 tests). Issue #201:
  a spec with `time()` at its top ended in "1306/1306 spec tests passed" where
  1308 tests should have run*

### 5. Acceptance plans (schema)

- **FR-5.1** The system MUST accept only version 1 plans with `addon`,
  `character`, `peers` (0-4) and 1-20 `checks`, plus the optional `observer`,
  `fixtures`, `steps`, `companions`, `member` and `member_addons`. It MUST
  reject unknown keys, duplicate checks and files over 20,000 bytes.
  *IMPLEMENTED: `scenario_plan.py::validate_plan`;
  `test_scenario_plan.py::test_validation_accepts_bounded_plan`,
  `::test_reject_unsafe_or_unjudgeable_plans`*
- **FR-5.2** The system MUST support exactly these check types, each with an
  exact key set: `frame_visible`, `frame_text_contains`, `global_equals`
  (dotted path, at most 10 per client), `chat_contains`, `event_fired`,
  `no_lua_errors`, `player_in_world`, `target_player` (needs a peer) and
  `party_count_at_least` (0-4).
  `frame_text_contains` passes only when the frame is visible (the bridge's
  `visible`, `IsVisible`) and its text contains the value; a hidden frame
  fails with `hidden` as what was seen, because a hidden row keeps its last
  text (added 2026-12-11, issue #175: in robinschweitz/wow-addons#23 a
  hidden row kept its old text and a plan passed on the old code).
  `global_count` (`path`, a dotted global path to a table, and `value`,
  0-1000) passes when that table has exactly `value` array entries (`#t`);
  a path that is not a table fails with what was seen. Its path counts
  toward the 10 watched globals per client (added 2026-12-11, issue #176:
  plans said "one award" with `history.2.itemID = null`).
  *IMPLEMENTED: `test_agent_workflow.py::test_new_checks_are_strict_about_keys_and_values`;
  `global_count` (offline): `test_scenario_plan.py::test_global_count_counts_a_tables_entries`,
  `::test_global_count_is_strictly_validated`, `wow/ForgeTestBridge/tests/bridge.spec.lua`
  (bridge v5 `counts`). Live 2026-12-13 (wotlk-client `3c9ab6b`, wow-addons
  `5bbc5f9`): wow-addons' `RaidLedger-new-raid-group-acceptance.json` with its
  two `history.2.itemID = null` checks replaced by `global_count
  RaidLedgerDB.history` (lead and member) passed with value 1 (run
  `c82ddbe7eed1`, 13/13) and failed only those two checks with value 2
  ("expected 2, seen 1", run `c82d08767a63`);
  hidden frames: `test_scenario_plan.py::test_frame_text_contains_fails_on_a_hidden_frame`;
  live 2026-12-13 (wotlk-client `8f93c71`, wow-addons `040d3de`, two lanes): of
  wow-addons' 50 plans, 37 passed and 13 failed only on checks of hidden frames
  (batch `b6d5da7281ba`); with those checks moved to where their frames are shown
  (robinschweitz/wow-addons#52) all 13 passed (batch `2b985e6cc710`)*
- **FR-5.3** The system MUST support at most 30 steps with at most 180 s of
  waiting in total: `slash`, `roll` and `peer_roll` (1 <= low <= high <= 10000),
  `wait` (0-60 s), `wait_until` (FR-16.17), `click`, `hardware_click`, `paste` (registered edit box,
  1-1000 printable ASCII characters without `|`), `screenshot`,
  `peer_trade` (item ID), `peer_trade_accept` (`["click", "<RegisteredFrame>"]` or
  `["bot"]`, FR-10.4) and `peer_say` (`[text]` or `[text, item ID]`; the
  text is 1-60 characters, starts with a letter and holds only letters,
  digits, spaces and `, . : ! ? ' -`), and with the `boss_loot` fixture
  `boss_kill`, `boss_target` and `chest_open`, each naming one of FR-10.19's
  fixed bosses or chests (added 2026-12-01), and with the `boss_fight` fixture
  `forge_boss` (`phase_2`, `phase_3`, `kill`; forward only, each at most once;
  FR-10.8, added 2026-12-02: `test_agent_workflow.py::test_forge_boss_steps_are_validated`), and
  with the `icc25_instance` fixture `instance_boss_kill` (`lord_marrowgar`;
  FR-10.23, added 2026-12-08: `test_icc25_instance.py`), `quest_add` and
  `instance_shard_kill` (`festergut`, `rotface`; FR-10.25, added 2026-12-12), and with `raid_lead`
  `master_looter` (`self`, `peer`, `member`; FR-10.24, added 2026-12-12).
  *IMPLEMENTED (`peer_say` live: session `d26c83592992`, bridge run `4b80e79fb9ad`, 2026-10-26):
  `test_scenario_plan.py::test_a_plan_may_have_up_to_30_steps_and_no_more`
  (raised from 20 by the owner on 2026-12-02: setting the 3 s roll timer
  needed a 21st step in two plans),
  `test_agent_workflow.py::test_steps_are_strictly_validated`,
  `::test_peer_say_steps_are_validated`,
  `::test_peer_and_screenshot_steps_are_validated`,
  `::test_companions_and_paste_steps_are_validated`,
  `::test_hardware_click_steps_are_validated`*
- **FR-5.4** The system MUST support the fixtures `master_loot`, `raid_lead`,
  `boe_loot`, `boss_loot`, `boss_fight` and `icc25_instance`. `raid_lead`, `boe_loot`,
  `boss_loot` and `boss_fight` MUST require `master_loot`; `boss_loot` MUST NOT
  be combined with `boe_loot`, `boss_fight` with neither of them, and
  `boss_kill`, `boss_target` and `chest_open` MUST require `boss_loot`, and
  `forge_boss` MUST require `boss_fight`. `icc25_instance` MUST require
  `master_loot` alone (no other loot fixture, no `raid_lead`; a `member` MAY join and stays in the open world, FR-10.23, added 2026-12-14), and
  `instance_boss_kill` MUST require it (FR-10.23, added 2026-12-08). `raid_group`
  MUST require `master_loot` and MUST NOT be combined with `icc25_instance`
  (FR-10.24, added 2026-12-12).
  Fixtures and steps MUST require the bridge observer, and fixtures MUST
  require `peers` = 0, except the `party` fixture (FR-10.11), which MUST have
  `peers` 1-4, MUST stand alone (no other fixture, no `member`). `peer_roll`, `peer_trade`, `peer_trade_accept` and `peer_say` MUST require
  `master_loot`.
  *IMPLEMENTED: `test_agent_workflow.py::test_raid_lead_fixture_extends_master_loot`,
  `::test_boe_loot_fixture_extends_master_loot`,
  `test_scenario_plan.py::test_party_fixture_needs_one_to_four_peers_and_stands_alone`*
- **FR-5.5** A plan MAY list up to 3 companion addons beside the plan; they
  are checked, tested offline and deployed with the addon, and their slash
  commands MAY be used in steps.
  *IMPLEMENTED: `test_agent_workflow.py::test_companion_slash_commands_may_be_used_in_steps`,
  `::test_companion_errors_count_for_the_plan`*
- **FR-5.6** A plan MAY name a second test character (`member`). Its steps and
  checks then take `"client": "member"`, `peer_*` steps MUST stay on the main
  client, and `member_addons` MAY limit the member's addons to 1-4 of the
  plan's addons.
  *IMPLEMENTED: `test_agent_workflow.py::test_two_player_plans_are_validated`,
  `::test_member_addons_are_validated`*
- **FR-5.7** An SDK-observer plan MUST allow only `player_in_world` checks with
  `peers` = 0, and MUST be rejected before any client is started.
  *REMOVED 2026-12-01 (OQ-13: the real-client path is gone; live runs use the browser backend, FR-16.12). Before: IMPLEMENTED: `test_scenario_plan.py::test_sdk_only_plan_accepts_world_observation`,
  `::test_sdk_only_rejects_frame_checks_before_starting_client`,
  `::test_sdk_only_rejects_peers`*

### 6. Plan execution and judging (`agent run-plan`, `forge_plan_preview`, `forge_run_plan`)

- **FR-6.1** Without approval, the system MUST return `plan_only` with the
  validated plan and the ordered list of operations a run would perform. It
  MUST NOT deploy, start a client or touch the realm.
  *IMPLEMENTED: `test_agent_workflow.py::test_preview_does_not_mutate_or_open_wow`*
- **FR-6.2** The system MUST reject `slash` steps that call a slash command
  that neither the addon nor its companions define.
  *IMPLEMENTED: `test_agent_workflow.py::test_steps_may_only_run_the_addons_own_slash_commands`*
- **FR-6.3** With approval, the system MUST run in this order: static checks
  (every addon) -> offline specs (every addon) -> deploy (with the bridge) ->
  fixtures -> steps -> bridge suite -> independent checks. A failing stage
  MUST stop the run and name the stage.
  *IMPLEMENTED: `agent_workflow.py::run_plan`;
  `test_agent_workflow.py::test_failing_offline_spec_stops_before_deploy`,
  `::test_failed_step_fails_the_plan_before_the_suite`*
- **FR-6.4** When a deploy changes files while a test client is running, the
  run MUST stop with `infrastructure_error` and tell the user to use
  `agent session` or restart the client.
  *REMOVED 2026-12-01 (OQ-13: the real-client path is gone; live runs use the browser backend, FR-16.12). Before: IMPLEMENTED: `test_agent_workflow.py::test_changed_files_on_a_running_client_are_not_tested`,
  `::test_differs_ignores_specs_and_detects_changes`*
- **FR-6.5** The system MUST judge each check only from the bridge's
  independent snapshot, never from the addon's own assertions alone. A
  missing snapshot MUST give `infrastructure_error`.
  *IMPLEMENTED (live): `test_agent_workflow.py::test_report_success_requires_independent_snapshot`,
  `::test_no_telemetry_never_passes`;
  `test_scenario_plan.py::test_check_frame_not_reported_is_not_a_false_pass`*
- **FR-6.6** A report from a bridge other than the current version (v5 since
  2026-12-11, FR-8.2; v4 since 2026-12-01, FR-6.13) MUST give
  `infrastructure_error` with restart instructions.
  *IMPLEMENTED: `test_agent_workflow.py::test_old_bridge_report_is_infrastructure_error`*
- **FR-6.7** `no_lua_errors` MUST count errors from the addon, its companions,
  the bridge and errors with no addon path. Errors from other addons MUST be
  reported as foreign and MUST NOT fail the plan.
  *IMPLEMENTED: `test_agent_workflow.py::test_other_addons_errors_do_not_fail_this_addon`*
- **FR-6.8** Steps MUST run as fixed Lua templates over the SDK, stop at the
  first failing step, and return a step log. `hardware_click` MUST bind a
  fixed unused key to the frame, press it with real input and restore the
  previous binding, even on failure. A `paste` step MUST end only after the
  client ran the edit box's `OnTextChanged` (its next frame, FR-4.4), as it has
  before a player's next click, and MUST fail with `no_text_changed` when that
  does not happen within 2 s; pasting the text the box already holds ends at
  once (added 2026-12-01: `RaidLedger-park-self` failed twice, runs
  `af8a30acabea` and `0ba1966e4667`, because the next step's click reached an
  Award button the pasted name had not enabled yet).
  *Paste wait (2026-12-01, live: `RaidLedger-park-self` passed, run
  `c4d4b5947fb0`, wotlk-client `52461f6`; the race it closes was intermittent,
  so one pass shows the wait works, not that the failure can no longer occur):
  `plan_steps._await_text_change`;
  `test_agent_workflow.py::test_paste_step_ends_after_the_client_ran_the_boxs_text_change`.
  Since 2026-12-01 (OQ-13) steps go through the browser client's automation (FR-16.6), and `hardware_click` is a real mouse click there; the key-binding press over the SDK was removed. Before: IMPLEMENTED (live): `test_agent_workflow.py::test_step_runner_sends_fixed_lua_and_stops_on_failure`,
  `::test_hardware_click_binds_presses_and_restores_the_key`,
  `::test_hardware_click_fails_without_a_click_and_still_restores`*
- **FR-6.9** In a two-player plan, the system MUST run the bridge suite on both
  clients and judge each check against its own client's report.
  *IMPLEMENTED (live, run `e79dce3d73c2`/`c92f8b278d93`):
  `test_agent_workflow.py::test_checks_are_judged_against_their_own_client_report`,
  `::test_member_steps_run_on_the_member_client`*
- **FR-6.10** Each result MUST be exactly one of: `plan_only` (preview;
  nothing tested or changed); `passed` (matching report, non-empty suite,
  every assertion and independent check passed, no owned Lua errors);
  `failed` (matching report with a failed assertion, check or owned Lua error,
  or a failed gate stage); `infrastructure_error` (no reliable correlated
  evidence, for example an unreachable client, an old bridge or no report; no
  conclusion about the addon). The CLI MUST exit 0 only for `plan_only` and
  `passed`.
  *IMPLEMENTED: `cli.py`; `docs/qa-workflow.md` (Interpreting test outcomes)*
- **FR-6.11** The system MUST store evidence (result JSON, end screenshot,
  `screenshot` step images, fixture logs) in `.forge-runs/` beside the plan.
  *IMPLEMENTED (live): `test_agent_workflow.py::test_screenshot_step_saves_under_its_name`*
- **FR-6.12** Every approved live run (`run-plan`, `session`, `forge_run_plan`,
  `forge_session`, `release`) MUST append one entry to a run log: time, entry
  point (CLI, MCP or release), plan, content hash of the plan's addons, run IDs
  and outcome. The log is `.forge-runs/run-log.jsonl` beside the plan (not in
  Git). A run that fails before it reaches the client is logged too; a preview
  is not.
  *IMPLEMENTED (2026-12-01): `browser_session.run_browser_session` (`_log_run`,
  `addons_hash`: the files staged into the client, without specs); `test_browser_backend.py::test_every_approved_live_run_is_logged_with_its_entry_point_and_addon_hash`, `::test_mcp_and_release_runs_name_their_entry_point`.
  Decided 2026-10-21 (SECURITY.md OD-008, THREAT_MODEL.md T-001)*
- **FR-6.13** The judge MUST attribute captured Lua errors to an addon by
  where they were raised (the bridge records the error's source location), not
  by file names in the message text. The bridge's error handler reads the
  stack (`debugstack`), which the client shows while the failing code is still
  on it (Wow.exe installs `FrameScript_HandleError`, 0x819730, as the
  `lua_pcall` error function at 0x819BB0). The source is the first
  `Interface\AddOns\<Name>\` frame that is not the bridge, an addon before
  a `Blizzard_*` one. An error with no addon behind it stays owned (fail
  closed). Bridge report v4 carries it as `errorSources`.
  *IMPLEMENTED (live, 2026-12-02, run `ee4e65b9f826` on wotlk-client
  `9f64ae3`: a test addon ForgeDisguise raised
  `Interface\AddOns\RaidLedger\Core.lua:12: disguised failure` from its own
  `Core.lua:9`; the bridge's `errorSources` named ForgeDisguise and
  `no_lua_errors` failed the plan as expected. The run before, `0278b0191f63`,
  found that the browser client lacked `getglobal`, which the default error
  frame needs; wotlk-client `9f64ae3` adds it. A foreign addon's error passing
  as foreign is checked offline only): bridge `errorSource`, report v4,
  `scenario_plan.split_errors`; wotlk-client `d706513` runs the handler before
  the stack unwinds, and the offline emulator does too; `test_agent_workflow.py::test_errors_are_attributed_by_where_they_were_raised`, `test_offline.py::test_an_addons_error_handler_runs_before_the_stack_unwinds`, `test_reports.py::test_the_bridge_passes_its_own_offline_spec` (runs `wow/ForgeTestBridge/tests/bridge.spec.lua`). Decided
  2026-10-21 (SECURITY.md OD-009, THREAT_MODEL.md T-013)*
- **FR-6.14** While a live run goes on, Forge itself MUST print one progress
  line per stage (deploy, login, fixture, steps, suite, logout) and per plan
  step, with the plan's name and the step's number, to standard error, so the
  JSON result on standard output stays parseable.
  *IMPLEMENTED (offline): `browser_session._live` (`progress`),
  `plan_steps.run_steps` (`progress`);
  `test_run_report.py::test_progress_names_the_plan_its_stages_and_each_step`.
  User feedback 2026-12-02: "es wäre schön wenn man richtiges feedback bei oder nach den tests
  bekommen könnte. gerade dann wenn man ai nutzt. es ist manchmal schwer nachzuvollziehen was
  gemacht wurde und ob es funktioniert." The user chose Forge-written progress, a short summary and
  a page ("Ja, so bauen").*
- **FR-6.15** Every live result MUST carry a short `summary` that Forge writes
  from the result alone (never an agent): the plan, the outcome, the run ID,
  each failed check with what it expected and what the client showed, the
  stage and error of an unfinished run, the covered requirements with pass or
  fail (FR-14.4), the addon's requirements that no live plan covers (they are
  offline only), and the path of the report page (FR-6.16). The CLI prints it
  to standard error; `forge test --live` prints it per plan. Over MCP the
  result carries it, and the server's instructions tell the agent to show it
  to the human unchanged.
  *IMPLEMENTED (offline): `run_report.summary`;
  `test_run_report.py::test_a_passed_run_says_so_with_its_covered_requirements`,
  `::test_a_failed_check_shows_what_was_expected_and_what_was_seen`,
  `::test_an_unfinished_run_names_its_stage_and_error`,
  `::test_requirements_no_plan_covers_are_named_offline_only`,
  `test_suite_tools.py::test_mcp_instructions_ask_to_show_the_summary_unchanged`*
- **FR-6.16** Every live run MUST also write a page `<run_id>.html` beside its
  result JSON in `.forge-runs/`: the summary, every step in order with its
  result and time, every check with expected and seen values, the step,
  fixture and end screenshots, the client's Lua errors, the timings, and what
  the run does not cover. The page is plain HTML with no script and no
  network access, shows client text escaped, and links screenshots by
  relative path. A run of several plans (a batch, lanes, `forge test --live`,
  `forge release`) MUST also write an overview page that links each plan's
  page. The pages hold screenshots of the user's client: they stay local and
  MUST NOT be published (SECURITY.md SC-018).
  *IMPLEMENTED (offline): `run_report.write_page`, `run_report.write_overview`;
  `test_run_report.py::test_the_page_shows_steps_checks_screenshots_and_errors`,
  `::test_client_text_on_the_page_is_escaped`,
  `::test_an_overview_links_each_plans_page`. No live run has written one yet*
- **FR-6.17** `forge agent session PLAN --against REF --approve-fixtures`
  MUST counter-check a plan: run it live on the current files, then, when
  that run passed, a second time with the same plan file on the plan's
  addons and companions as committed at REF (a commit of the git checkout
  that holds the addons), and report `counter_check`: `failed_as_expected`
  only when the REF run is `failed`, `vacuous` when it is `passed` (the plan
  does not catch the change), and `inconclusive` for an
  `infrastructure_error` on REF or when the current run did not pass (then
  REF does not run). The REF run takes the addons from `git archive` into
  a folder under `.forge-runs/against/` beside the addons, where its
  evidence stays; the offline specs (FR-6.3) MUST NOT block it (the old
  code fails the new specs), the static checks still run (SC-025, SC-026).
  The checkout's files, index and `HEAD` MUST NOT change. An unknown REF, a
  REF without one of the addons, or `--against` with more than one plan or
  with `--lanes` MUST fail before anything starts. Without approval it only
  previews, naming the commit. Both runs are logged (FR-6.12) and the result
  names both run IDs. The CLI exits 0 only for `failed_as_expected`.
  *IMPLEMENTED (live 2026-12-13, wotlk-client `3c9ab6b`, wow-addons `5bbc5f9`:
  `RaidLedger-new-raid-group-acceptance.json --against 5efc750` passed on the
  current files (run `fd954ac4893b`, 13/13) and failed on 5efc750 (run
  `871bb3761d06`, 7/13): `failed_as_expected`; `RaidLedger-window-acceptance.json
  --against 5efc750` passed on both (runs `82a9691a4180`, `fb0b95c19462`):
  `vacuous`, exit 1; `--against nosuchref` failed before anything started; the
  checkout's `git status` was the same afterwards): `counter_check.counter_check`,
  `browser_session._prepare(offline_gate=False)`, `cli.py` (`--against`);
  `test_counter_check.py`. Issue #174,
  from the brainstorm of 2026-12-07 (owner: "top"): done by hand twice in
  robinschweitz/wow-addons#23*
- **FR-6.18** A command whose standard output is a JSON result (`agent
  session`, `run-plan`, `test --live`, the MCP tools) MUST NOT write anything
  else to standard output: the realm checks of a fixture preflight
  (`agent_realm._preflight`, `local_realm.check_compose`) write their lines to
  standard error. The `local-realm` commands, whose output these lines are,
  keep printing them to standard output.
  *IMPLEMENTED (offline): `local_realm.check_compose(out=...)`,
  `agent_realm._preflight` (`sys.stderr`);
  `test_local_realm.py::test_the_fixture_preflight_writes_nothing_to_stdout`,
  `::test_local_realm_commands_still_print_the_compose_check`. Issue #194.
  Found live 2026-12-13: `agent session --approve-fixtures` with a realm
  fixture printed "Verified Docker Compose binds ..." before the JSON*
- **FR-7.1** `agent session PLAN --approve-fixtures` MUST check the plan's
  addons, deploy them before starting the client, start the marked test
  client, log in through the SDK with vault credentials, enter the plan's
  character, and then run the plan.
  *REMOVED 2026-12-01 (OQ-13: the real-client path is gone; live runs use the browser backend, FR-16.12). Before: IMPLEMENTED (live): `agent_session.py`;
  `test_agent_prepare.py::test_session_preview_no_client_or_credentials`*
- **FR-7.6** When the marked test client is already running, the session MUST
  close it before deploying, and MUST NOT close any other WoW process (the
  process path decides).
  *REMOVED 2026-12-01 (OQ-13: the real-client path is gone; live runs use the browser backend, FR-16.12). Before: IMPLEMENTED (live: a second session closed the first one's client, run
  `eb2de9a7d59b`): `windows_client.close_test_clients` (WM_CLOSE, then end the
  process after re-checking its executable), called by `agent_session.run_session`;
  `test_agent_prepare.py::test_close_test_clients_closes_only_the_marked_copy`,
  `::test_close_test_clients_terminates_a_client_that_ignores_close`,
  `::test_close_test_clients_never_terminates_a_process_that_changed_executable`,
  `::test_session_closes_a_running_test_client_before_deploying`*
- **FR-7.7** A session MUST stop after 10 minutes with `infrastructure_error`
  and release the desktop.
  *REMOVED 2026-12-01 (OQ-13: the real-client path is gone; live runs use the browser backend, FR-16.12). Before: NOT IMPLEMENTED: decided 2026-10-20*
- **FR-7.2** For a two-player plan the session MUST start a second client with
  the `member` credentials, write the member's addon selection when
  `member_addons` is set, and fail as `infrastructure_error` when the member
  does not enter the world.
  *REMOVED 2026-12-01 (OQ-13: the real-client path is gone; live runs use the browser backend, FR-16.12). Before: IMPLEMENTED (live, run `a70a09025c67`):
  `test_agent_prepare.py::test_member_client_starts_next_to_main_with_member_credentials`,
  `test_agent_workflow.py::test_member_character_loads_only_the_chosen_addons`*
- **FR-7.8** The session MUST enter the world with one real Enter key press
  on the verified test-client window at character select, instead of the
  SDK's Lua `EnterWorld()`, and only when the SDK reports the character
  select screen and the account lists exactly one character, the plan's (or
  the member's). It then MUST verify the world identity as before (FR-7.4);
  a client still at character select after 35 s MUST end the session as
  `infrastructure_error`. No other key is pressed at character select.
  *REMOVED 2026-12-01 (OQ-13: the real-client path is gone; live runs use the browser backend, FR-16.12). Before: IMPLEMENTED (live: session `c7407a8ae589`, 2026-11-24 16:12, one login
  answer in `connection.log` and the character verified in the world;
  decided 2026-11-24):
  `wowcontrol.enter_world_with_key`, `WindowsClientController.press_enter_key`;
  `test_agent_prepare.py::test_enter_key_is_pressed_only_at_character_select_with_the_plan_character_alone`,
  `::test_enter_key_is_a_single_return_press_on_the_verified_window`,
  `::test_sdk_login_pins_rpc_to_test_pid_and_never_uses_secret_in_argv`. Found
  2026-11-24: since about 15:46 every SDK world entry (four sessions from
  15:49 to 16:03, and three bare SDK logins)
  got two login answers from the realm (`Logs/connection.log`: two
  `COP_LOGIN_CHARACTER code=77`) and fell back to character select; a
  manual click on "Enter World" in the same injected client got one answer
  and stayed in the world. Neither a clean realm restart, nor selecting like
  the button, nor silence during loading changed it.*
- **FR-7.3** After login, the session MUST prevent the client's idle logout
  with one press of an unbound key, and MUST refuse when that key is bound.
  *REMOVED 2026-12-01 (OQ-13: the real-client path is gone; live runs use the browser backend, FR-16.12). Before: IMPLEMENTED (live): `test_agent_prepare.py::test_idle_reset_presses_only_an_unbound_key_and_cancels_camp`,
  `::test_idle_reset_refuses_a_bound_key`*
- **FR-7.4** The session MUST verify that the world identity matches the
  plan's character (two stable matches) before it runs the plan.
  *REMOVED 2026-12-01 (OQ-13: the real-client path is gone; live runs use the browser backend, FR-16.12). Before: IMPLEMENTED: `test_agent_prepare.py::test_world_identity_requires_two_unit_matches_without_lua`
  and related tests*
- **FR-7.5** Sessions MUST run on native Windows with the `wowcontrol`
  backend, and on Linux with the headless `xdotool` backend (FR-11.9).
  *REMOVED 2026-12-01 (OQ-13: the real-client path is gone; live runs use the browser backend, FR-16.12). Before: PARTIAL: Windows IMPLEMENTED (`agent_session.py`). On Linux, PR #14 runs
  `client headless`, `client login enter` and `run-plan` as separate commands;
  `agent session` there is NOT IMPLEMENTED*

### 8. In-client test bridge (`wow/ForgeTestBridge`)

- **FR-8.1** The bridge MUST let addons register test functions
  (`RegisterTest`) and observable frames (`RegisterFrame`, names up to 32
  word characters), and MUST run a named suite on request.
  *IMPLEMENTED (live): `wow/ForgeTestBridge/Core.lua`;
  `wow/ForgeTestBridge/tests/bridge.spec.lua`*
- **FR-8.2** The bridge report MUST contain the run ID, the bridge and schema
  version, test results, captured Lua errors (each distinct message once, with
  a count, at most 50) and a snapshot: player, target, party or raid,
  registered frames (shown, size, text), recent chat (each line up to 400
  characters: a full 255-character message with its links), event counts and watched
  globals. Since v4 it also maps each captured error to the addon it was
  raised in (`errorSources`, FR-6.13). Since v5 (2026-12-11) it also gives,
  for each watched path that names a table, its number of array entries
  (`counts`, capped at 1001), for `global_count` (FR-5.2).
  *IMPLEMENTED (live): `test_reports.py::test_parse_versioned_bridge_snapshot`,
  `::test_bridge_source_contains_telemetry_contract`*
- **FR-8.3** The bridge MUST return its report as JSON in the same SDK call
  (Windows) or through SavedVariables after `/reload` (Linux). On Linux,
  `/forge watch PATH` MUST tell the bridge which globals to report.
  *Since 2026-12-01 (OQ-13) the JSON comes back through the browser client's automation command; the SDK pipe and the Linux SavedVariables round trip were removed. Before: IMPLEMENTED (live on both; Linux in PR #14):
  `test_suite_tools.py::test_bridge_run_sends_constant_lua_with_validated_paths`,
  `test_reports.py::test_parse_savedvariables`*
- **FR-8.4** The bridge report MUST stay below about 28 KB, dropping chat, then
  error counts, then events.
  *IMPLEMENTED: `docs/agent-playbook.md` (Test-environment facts); no dedicated test*

### 9. Deploy (`forge deploy`)

- **FR-9.1** The system MUST deploy only a valid addon into
  `<wow_dir>/Interface/AddOns/<Name>`, excluding `tests/`, `.forge-runs/`,
  `.git` and caches, replace the old copy, and roll back on failure.
  *REMOVED 2026-12-01 (OQ-13: the real-client path is gone; live runs use the browser backend, FR-16.12). Before: IMPLEMENTED: `deploy.py`; `test_deploy.py::test_deploy_and_replace`*
- **FR-9.2** The system MUST refuse to deploy when the addon contains symlinks
  or the target folder has no `Wow.exe`.
  *REMOVED 2026-12-01 (OQ-13: the real-client path is gone; live runs use the browser backend, FR-16.12). Before: IMPLEMENTED: `deploy.py`; no dedicated test*

### 10. Realm fixtures and peers

- **FR-10.1** `master_loot` MUST spawn a creature near the graphical character,
  kill it (since 2026-12-07 Forge's own loot boss, FR-10.22), form a party with a bot under master loot, open the real loot
  window on the client, and hold it open for the plan. Afterwards it MUST
  remove the creature and the party. The handshake files between Forge and
  the fixture MUST survive Windows briefly refusing a rename (another process
  holding the file): both sides retry for up to 5 s.
  A read Windows refuses for the same reason MUST be tried again until the
  step's own timeout (2026-12-12, it had ended a whole batch:
  `test_loot_scenario.py::test_a_briefly_held_answer_is_read_again`). The client MUST keep
  trying to target the corpse for up to 10 s, because a slow client learns of
  it later than the bot kills it.
  *IMPLEMENTED (live): `loot_scenario.py`, `agent_scenarios/loot_roll_test.go`;
  `test_loot_scenario.py` (21 tests, retry:
  `::test_command_files_survive_a_briefly_held_target`),
  `agent_scenarios/rename_test.go::TestStateFileSurvivesABrieflyHeldTarget`.
  Found 2026-12-01: run `5340b29bd823` ended as `infrastructure_error` with
  "rename ... ready.json: Access is denied."; with the retry the same plan passed
  live (run `494725f3f8a6`, 13 of 13 checks, 2026-12-01). Found 2026-12-02:
  in the container measurement (OQ-15) one targeting try failed twice (runs
  `689e079a4f93`, `67aa4cf2dbf2`); retry offline:
  `test_loot_scenario.py::test_a_slow_client_gets_time_to_see_the_corpse`*
- **FR-10.22** `master_loot` and `boe_loot` MUST kill a boss, not trash, so
  addons that track only boss loot can be tested (RaidLedger FR-RL-074,
  decided 2026-12-07 by the owner of `wow-addons`). The bosses are Forge's own
  creatures, written once from the reviewed `agent_scenarios/sql/forge_loot_bosses.sql`
  (`INSERT IGNORE` only, as FR-10.8): "Forge Loot Boss" (entry 9500002, deDE
  "Forge-Beuteboss") drops the Abyssal Crest (20513) and "Forge BoE Boss"
  (9500003, deDE "Forge-BoE-Boss") the Lionfur Armor (17922), each at 100 %
  and nothing else. Both are rank 3 (`UnitClassification` "worldboss"), level
  80, with almost no melee damage, no AI script and no script name. Because
  their loot is fixed, the first kill is always good (FR-10.15 then never
  re-kills). A realm that does not know them yet ends the fixture as
  `infrastructure_error` that asks for one worldserver restart.
  *IMPLEMENTED (live 2026-12-07, wotlk-client `3c9ab6b`, the owner's realm after
  one restart: every `master_loot` plan of wow-addons' RaidLedger targeted and
  looted "Forge-Beuteboss", for example `RaidLedger-acceptance.json` run
  `0eb3b8bac44c` (20/20), and `RaidLedger-boe-popup-acceptance.json` passed on
  the BoE boss, run `5d2ff5ab9b07`; all 34 RaidLedger plans passed, the last
  three after reruns `193b25d4ab20`, `327ec1f5dc3c`, `259f9529e183`):
  `agent_scenarios/sql/forge_loot_bosses.sql`, `loot_boss_test.go`
  (`ensureLootBoss`), `loot_roll_test.go`, `loot_scenario.py`;
  `agent_scenarios/loot_boss_check_test.go::TestLootBossesAreFixedBossesWithOneItemEach`,
  `test_loot_scenario.py`. The restart request on a realm without the rows is
  checked offline only*
- **FR-10.26** Before the `party` and `master_loot` fixtures (and those built
  on them) start, after Forge submits `LeaveParty()` for the graphical test
  character, Forge MUST poll `GetNumPartyMembers()` every 0.25 s for up to
  5 s and go on as soon as it is 0. When it is still not 0 after 5 s, or the
  client cannot answer, the fixture MUST fail closed as before ("Graphical
  test character is still in a party before fixture start").
  *IMPLEMENTED (live 2026-12-13, wotlk-client `3c9ab6b`, wow-addons `5bbc5f9`:
  `RaidLedger-acceptance.json` passed 20/20 with the new wait, fixture 9.7 s, run
  `d543588fe5c6`; the try before, run `63e881ee5539`, hit the session time limit
  in the fixture before its log began, with a slow client start (16.2 s) and no
  screenshot, while another program loaded the PC; the stale-party case itself
  is checked offline only): `loot_scenario.wait_party_empty`, used
  by `master_loot_fixture` and `party_scenario.party_fixture`;
  `test_loot_scenario.py::test_a_party_that_empties_within_five_seconds_is_waited_for`,
  `::test_a_party_that_never_empties_still_fails_closed`,
  `::test_a_client_that_cannot_count_its_party_fails_closed`,
  `::test_master_loot_waits_for_a_stale_party_before_it_starts`,
  `test_party_scenario.py::test_party_fixture_waits_for_a_stale_party_to_empty`.
  Issue #195. Found live 2026-12-13 (lane 2, Laneaa): after one
  plan failed a step, the fixed 1 s wait was too short and the next 13 plans
  of the batch ended as `infrastructure_error`; a fresh run of the same plans
  passed the check. ASSUMPTION: leaving takes the client more than 1 s but
  well under 5 s*
- **FR-10.15** The corpse that `master_loot` (and `boe_loot`) hands to the plan
  MUST hold no item at or above the master-loot threshold (uncommon) other
  than the fixture's item, so a plan's roll always lands on that item. The
  fixture's bot opens the corpse's loot before the client does; a corpse with
  another such drop is removed and a new creature killed, at most 8 times,
  after which the fixture fails as an infrastructure error.
  *IMPLEMENTED (live: session `8e4b34c58371`, bridge run `09d7022e406c`,
  2026-10-26; the bot checked the corpse and logged "holds only item 20513",
  so the re-kill branch is unit-tested only):
  `agent_scenarios/loot_check_test.go::TestOnlyTheFixtureItemReachesTheThreshold`,
  `test_loot_scenario.py::test_fixture_plan_says_the_corpse_holds_only_the_fixture_item`.
  Decided 2026-10-26 after the RaidWishlist 2.3.0 release refused: Crimson
  Templar also dropped Essence of Fire (7078) and RaidLedger rolled that.*
- **FR-10.18** `master_loot` (and the fixtures built on it) MUST remove the
  items it hands out (the Abyssal Crest 20513 and the Lionfur Armor 17922)
  from the plan's characters, once right after the party forms and again
  when it ends, so their bags never fill up from test runs. It removes only
  these item IDs, with the server's own `.additem <item> -<count>` on the
  selected character, and touches nothing else the characters own.
  *IMPLEMENTED (live: browser session run `0480c30b93f3`, 2026-12-01, the fixture
  log shows both removals and `RaidLedger-boe-popup-acceptance.json` passed
  15/15): `agent_scenarios/loot_roll_test.go`
  (`removeFixtureItems`);
  `agent_scenarios/loot_check_test.go::TestItemCleanupSendsOnlyFixedRemovals`.
  Decided 2026-12-01 after `RaidLedger-boe-popup-acceptance.json`
  failed in the browser with "Inventar des Spielers ist voll" (run
  `469df67414fe`): the test character's bags had filled up from the day's
  fixture runs*
- **FR-10.20** `master_loot` (and the fixtures built on it) MUST also empty
  the plan's characters' bags of loot from earlier runs, right after the
  party forms and before the FR-10.18 cleanup: every item of uncommon or
  better quality in the backpack and in the equipped bags. It MUST keep
  containers, quest items, grey and white items, items of unknown quality,
  every item the character wears (also a copy of it in the bags, because the
  server's removal may take the worn copy), and everything in the bank and the
  keyring. The bot reads the bags with fixed read-only queries of the
  characters and world databases (as the server saved them at the last
  logout) and removes each item ID with the server's own
  `.additem <item> -<count>` on the selected character, the count being the
  copies found in the bags. It runs before every loot plan, so boss loot can
  never fill the bags.
  *IMPLEMENTED (live: before the boss_loot sessions `64e410aa63fd`,
  `37a65e8d1459` and `94e4ac512b37` on 2026-12-02, all of which passed; the
  fixture log of the last shows `bag sweep: removed 3 item IDs from the bags
  of 0x2`, the previous plan's boss loot): `agent_scenarios/loot_roll_test.go`
  (`bagSweepCommands`, `readBags`, `sweepBags`);
  `agent_scenarios/loot_check_test.go::TestBagSweepRemovesOnlyLootFromTheBags`.
  A read-only dry run against the owner's realm on 2026-12-02 found 21
  inventory rows for Test and would remove 12 item IDs (14 items, Icecrown
  loot and one Essence of Fire), nothing worn, no bag, nothing in the bank.
  Decided 2026-12-02 by the owner ("Fixture empties bags") after the three boss_loot plans lost 5 of 9 hand-outs to full bags
  (sessions `28a3a071c2bd`, `6e450e0020cb`, `e6e7d36ea303`)*
- **FR-10.19** The `boss_loot` fixture (with `master_loot`) MUST form the
  party under master loot with the plan's character as master looter, kill no
  creature at the start, and run Icecrown Citadel's real bosses and chests
  next to the character in the open world, one plan step at a time, so an
  addon can be tested on boss and chest loot (RaidLedger FR-RL-040):
  `boss_kill` (`lord_marrowgar` 36612, `lady_deathwhisper` 36855,
  `festergut` 36626, `rotface` 36627, `professor_putricide` 36678,
  `blood_prince_council` 37972, 37973 and 37970, `blood_queen_lanathel`
  37955, `sindragosa` 36853): the bot spawns and kills the boss's creatures
  (the council's three princes, Prince Valanar last; only he carries loot),
  revives the character, and the client targets the looting corpse by its
  localized name and opens its loot as master looter. `boss_target`
  (`gunship_battle`, `deathbringer_saurfang` 37813, `valithria_dreamwalker`
  36789): the bot spawns the living boss (for the gunship the leader of the
  character's own faction: Muradin Bronzebeard 36948 or High Overlord
  Saurfang 36939), the client targets it for 2 s, the bot removes it and
  revives the character. `chest_open` (`gunship_armory`: 201873 for an
  Alliance character, 202178 for a Horde one; `deathbringers_cache` 202239;
  `dreamwalker_cache` 201959; the 10-player normal chests, AzerothCore
  `icecrown_citadel.h`): the bot spawns the chest 3.5 yards from the
  character and unlocks it with Forge's server script `forge_boss_chests.lua`
  (FR-10.13), which clears the chest's `GO_FLAG_NOT_SELECTABLE` (0x10) as the
  instance script does when the boss dies; every boss chest carries that flag
  in `gameobject_template_addon`, so no client can use one spawned outside the
  instance (live run `b92960fcf828`). The client then right-clicks it through
  the real input path, at a point of it no window covers (wotlk-client casts
  the lock's opening spell), until the master-loot window opens. The client itself notes
  each loot window as it opens (`LOOT_OPENED`), so one that an addon empties and closes at once
  still counts as opened (runs `9a3e791607cd`, `f05558e8620a`, 2026-12-13: RaidLedger's collector
  did it in 130 ms;
  `test_loot_scenario.py::test_a_loot_window_an_addon_empties_at_once_still_counts_as_open`;
  live 2026-12-13: that plan failed in 2 of 3 runs before and passed all 8 it completed since, for example
  `d683bb1aef07`).
  Loot is the realm's own 10-player
  normal loot. Names and IDs are fixed in the fixture; the plan names only
  the step's value. Every creature and chest the fixture spawns is removed
  when the fixture ends, and a `chest_open` first removes the chest the step
  before it spawned: all chests stand on the same spot, and the client's click
  opened the old one again (run `c559221ac8e0`, 2026-12-07; fix not run live yet). AzerothCore's Icecrown Citadel scripts attach only
  inside the instance (`GetIcecrownCitadelAI`), so the spawned bosses run plain
  AI and no script can act on them in the open world. Not covered: the
  chest's location in the instance (the open world has none) and a real
  boss fight (targeting is what RaidLedger reads).
  **Shadowmourne loot (added 2026-12-07, owner of `wow-addons`):** the
  Shadowfrost Shard (50274) and Festergut's and Rotface's Acidic Blood (50226,
  50231) drop only from the 25-player bosses, and only for a group member who
  has their quest (`QuestRequired`); they follow master-loot rules
  (`flagsCustom` 4), so the master looter sees them only with the quest too.
  So `boss_kill` also takes `festergut_25h` (37506), `rotface_25h` (38550) and
  `lord_marrowgar_25h` (37959), the 25-player heroic bosses (Acidic Blood 100 %,
  Shadowfrost Shard 68 %); a step `quest_add` (`shadowmourne_shards`: quest
  24548 "The Splintered Throne"; `shadowmourne_blood`: quest 24545 "The Sacred
  and the Corrupt") makes the fixture bot give the plan's character that quest
  with the server's `.quest add <id> <character>`, and the fixture removes
  every quest it gave (`.quest remove`) when it ends; and a step `shard_kill`
  (one of the 25h bosses) kills that boss and opens its corpse like `boss_kill`,
  again until the client saw a Shadowfrost Shard in the loot window when it
  opened, at most 5 times (proposed by WEM1, "Nachkillen bis Splitter", and
  accepted by the owner on 2026-12-07), else the step fails as `no_shard`. Neither quest checks the
  character's level or class there (`Player::CanAddQuest`); both quests are for
  warriors, paladins and death knights. Evidence (2026-12-07, wotlk-client
  `9f64ae3`, the owner's realm): `agent_scenarios/boss_loot_test.go`
  (`questCommands`, 25h entries), `loot_scenario.FixturePeer.quest_add`,
  `.shard_kill` (`SHARD_WATCH_CODE`, `SHARD_SEEN_CODE`, `SHARD_KILLS` 5);
  `agent_scenarios/boss_check_test.go::TestShadowmourneLootUsesFixedBossesAndQuests`,
  `test_loot_scenario.py::test_shadowmourne_steps_give_fixed_quests_and_kill_until_a_shard`,
  `::test_shard_kill_gives_up_after_five_kills_without_a_shard`,
  `test_agent_workflow.py::test_shadowmourne_steps_are_validated`,
  `test_browser_backend.py::test_session_time_limit_follows_the_plan`. Live:
  wow-addons `RaidLedger-shard-blood-acceptance.json` passed 11/11 (run
  `5673d0dcb78e`; the run before, `2904dc7848c5`, passed the fixture and failed
  only its own chat check): the bot gave and took back both quests, Festergut
  25H dropped Festergut's Acidic Blood and a Shadowfrost Shard on the first
  kill, and RaidLedger's rules handed both to the character. A second kill for
  a missing shard is checked offline only.
  *PARTIAL (live: session `bb3589938035`, 2026-12-02, wotlk-client `0c568a0`:
  `RaidLedger-boss-loot-acceptance.json` passed 7/7: `boss_kill
  blood_prince_council` opened Prince Valanar's loot, `boss_target
  gunship_battle` targeted Muradin, `chest_open gunship_armory` opened the
  unlocked chest as master looter, and RaidLedger saved the awards under
  "Blutprinzenrat" and "Kanonenschiffsschlacht"): `agent_scenarios/boss_loot_test.go`,
  `loot_scenario.FixturePeer`, `realm/lua_scripts/forge_boss_chests.lua`;
  `test_loot_scenario.py`, `test_realm_scripts.py`,
  `agent_scenarios/boss_check_test.go`. The other bosses and chests
  (Deathbringer's Cache, Cache of the Dreamwalker) and a Horde character are
  not run live; plans for every other boss and both chests exist, three bosses
  each (20 steps, 180 s of waits): `RaidLedger-boss-loot-lower-spire-`,
  `-plague-blood-` and `-chests-acceptance.json`. Their first live runs
  (2026-12-02, sessions `28a3a071c2bd`, `6e450e0020cb`, `e6e7d36ea303`) lost
  5 of 9 hand-outs to the Test character's full bags; after the bag sweep
  (FR-10.20) all three passed on 2026-12-02 (sessions `64e410aa63fd`,
  `37a65e8d1459`, `94e4ac512b37`, 9/9, 9/9 and 8/8 checks): every other boss
  and both other chests were killed or opened and looted as master looter.
  Still not run live: a Horde character. Decided 2026-12-01 (the owner: "the chests also need to
  work")*
- **FR-10.2** `master_loot` MUST revive the graphical and member characters
  before and after the kill, and confirm that the corpse is gone from the
  world.
  *IMPLEMENTED (live): `docs/agent-playbook.md` (Test-environment facts);
  no dedicated test*
- **FR-10.17** `master_loot` (and the fixtures built on it) MUST start from a
  clean plan character: it dissolves any group the character is still in and
  brings the character to the fixture bot in the open world (`.summon`),
  instead of sending the bot to wherever the character stands. An earlier
  fixture, such as `lord_marrowgar`, MUST NOT leave it stuck in a raid or an
  instance. Because a summon across maps shows a loading screen that drops a
  party invite, the bot repeats the invite every 8 s for up to 45 s, and the
  client waits that long for the invite popup.
  *IMPLEMENTED (live: session `dcd15b9bda26`, 2026-11-24, brought the
  character from Icecrown Citadel to Northshire and formed the party; no unit
  test): `agent_scenarios/loot_roll_test.go`, `loot_scenario.py`. Session `9043864c3f2b` showed the lost invite (loading
  screen in `loot-invite.png`).
  Found 2026-11-24: session `21c0ab606090` failed as `infrastructure_error`
  because the character was still in Icecrown Citadel (map 631) from the
  Marrowgar sessions and never got the party invite.*
- **FR-10.3** `raid_lead` MUST make the plan's character the party leader.
  `boe_loot` MUST use a creature that always drops a bind-on-equip item
  (since 2026-12-07 Forge's own BoE boss, FR-10.22).
  *IMPLEMENTED (live, runs `81bb5148cbe4`, `88000397b237`):
  `test_loot_scenario.py::test_boe_variant_describes_its_own_corpse_and_item`*
- **FR-10.4** `peer_roll` MUST make the fixture bot roll in the given range,
  and `peer_trade` MUST trade the item from the graphical character to the
  bot, with the bot listening before the trade starts.
  Before it starts the trade, the client MUST close a loot window that is
  still open and refuse with `too_far` when the bot is out of trade range;
  when the bot sees no trade, the step MUST report what the client shows
  (trade window, loot window, distance).
  **Trading what the addon puts in (`peer_trade_accept`, added 2026-12-07):**
  an addon that fills the trade window itself (RaidLedger FR-RL-066) is tested
  with `peer_trade_accept`. With `["click", "<RegisteredFrame>"]` the bot
  listens first, the client closes a loot window that is still open and
  clicks that registered frame (the addon opens the trade); with `["bot"]`
  the bot opens the trade with the plan's character (`start_trade`; the
  3.3.5a client begins a trade it is asked for at once, Wow.exe 0x5873e0).
  Either way the step waits for the client's trade window, gives the addon
  1.5 s to fill it, reads the item IDs in the client's six trade slots into
  the step log (`traded`), and then the bot and the client accept, as a
  player who checked the window would. A window the addon left empty fails
  the step as `empty_window` and the trade is cancelled. The step puts
  nothing into the window itself. Decided 2026-12-07 by the owner of
  `wow-addons` (live plan for RaidLedger's HANDELN: several items, and the
  other player opening the trade).
  *IMPLEMENTED (live 2026-12-07, wotlk-client `3c9ab6b`: `["bot"]` passed
  wow-addons `RaidLedger-trade-bot-opens-acceptance.json`, run `ee930de55b00`:
  the bot opened the trade, RaidLedger put the crest in, both accepted and
  RaidLedger logged it. `["click", ...]` opened the trade live, run
  `447904227e22`, and failed as `empty_window` because wotlk-client refuses
  every soulbound item in a trade slot, also raid loot the server marked
  tradeable (`ITEM_FIELD_FLAG_BOP_TRADEABLE`); a click-opened trade that
  finishes is checked offline only): `plan_steps._trade_from_window`,
  `loot_scenario.FixturePeer` (`start_trade`), `agent_scenarios/loot_roll_test.go`
  (`start_trade`); `test_agent_workflow.py::test_peer_trade_accept_steps_are_validated`,
  `::test_peer_trade_accept_clicks_then_both_sides_accept_what_the_addon_put_in`,
  `::test_peer_trade_accept_lets_the_bot_open_the_trade`,
  `::test_peer_trade_accept_cancels_an_empty_window`*
  *IMPLEMENTED (live, runs `b2b299f6e36e`, `b1b2079d8755`, and session
  `5d344d8b877e` on 2026-11-24; in the browser client: session `01e9eca72adc`, 2026-12-07,
  wotlk-client `3c9ab6b`, the trade finished and RaidLedger logged it). The failures of 2026-11-24 came from the
  test character, which was in GM mode (`extra_flags` 0x1; the realm keeps it
  across logins, `GM.LoginState = 2`): its neutral GM faction made the client
  refuse the trade ("Ziel ist feindlich gesonnen."). The step now also closes
  a loot window, refuses when out of range, and reports the client's view
  (trade window, loot window, distance, the bot's faction group, attackable,
  the client's error text) and the bot's last trade status:
  `test_agent_workflow.py::test_peer_trade_runs_the_trade_handshake_in_order`,
  `::test_peer_trade_checks_distance_and_closes_the_loot_window_first`,
  `::test_peer_trade_reports_the_client_side_when_the_bot_sees_no_trade`,
  `test_loot_scenario.py::test_fixture_peer_waits_until_the_bot_listens`*
- **FR-10.14** `peer_say` MUST make the fixture bot say the step's text in
  party chat, followed by a link to the item when the step names one. The bot
  builds the link from the realm's item data (fixed read-only query) and
  reports `unknown_item` for an item the realm lacks. The text never reaches
  the server as a command (SECURITY.md SC-014), so addons can be tested
  against roll announcements in chat (RaidWishlist FR-RW-002).
  *IMPLEMENTED (live, session `d26c83592992`, bridge run `4b80e79fb9ad`, 2026-10-26: the bot's party line arrived as
  `roll |cffa335ee|Hitem:40347:...` and opened RaidWishlist's prompt):
  `test_agent_workflow.py::test_peer_say_makes_the_fixture_bot_speak`,
  `test_loot_scenario.py::test_fixture_peer_says_only_safe_text`,
  `agent_scenarios/say_test.go::TestSayTextIsNeverACommand`*
- **FR-10.5** A plan with `peers` = 1-4 MUST run that many AzerothGhost
  protocol peers only while the client suite runs. `agent party-lifecycle`
  MUST check the client before and after the peers leave.
  *NOT IMPLEMENTED on the browser backend: peers ran next to the real client, removed on 2026-12-01 (OQ-13); the browser refuses peer plans before a run (FR-16.6), except with the `party` fixture (FR-10.11), whose bots are the peers. Before: IMPLEMENTED (live for 1 and 3 peers): `test_peer_scenario.py`*
- **FR-10.6** `agent realm-fixture` MUST run only the upstream smoke tests
  `create-character`, `login-world` and `teleport`.
  *IMPLEMENTED: `test_agent_realm.py::test_unrecognized_scenarios_refused`,
  `::test_unapproved_realm_scenario_never_invokes_docker`*
- **FR-10.7** `local-realm create-player --slot main|member` MUST create a test
  account and character and save the credentials in that vault slot without
  showing the password; `create-member` is `--slot member` (since 2026-12-01
  the main player too, so a new user needs no game client for the setup,
  `test_vault.py::test_the_main_test_player_is_created_the_same_way`).
  *IMPLEMENTED (live): `test_win_login.py::test_member_account_fixture_gets_the_password_only_by_environment`,
  `::test_failed_member_fixture_saves_nothing_and_redacts`*
- **FR-10.8** The first combat fixture MUST be a general boss fight
  (`boss_fight`): a boss with 3 phases, changing at 66% and 33% health, a
  different spell in each phase and a yell at each phase change, so that an
  addon can observe the casts and phase changes. It is not tied to one addon.
  How (decided 2026-12-02, issue #35):
  - **The boss:** Forge's own creature "Forge Test Boss" (deDE
    "Forge-Testboss"), entry 9500001, display 31119 (Lord Marrowgar's model),
    level 80, rank boss, faction 14, mage class (mana for its casts),
    DamageModifier 0.01, no health regeneration, no loot, no AI script and no
    ScriptName, so only Forge's server script `forge_boss_fight.lua`
    (FR-10.13) steers it. The fixture writes this one creature row, its model
    row and its deDE name once to the realm's world database from the reviewed
    `agent_scenarios/sql/forge_boss_fight.sql` (`INSERT IGNORE` only; the
    fixture refuses any other statement and a row that names an AI or a
    script); nothing else in the database changes (SC-013, SC-014). The
    worldserver learns a new creature row only when it starts: on the first
    run after the row was written, the fixture fails as `infrastructure_error`
    and asks for one worldserver restart.
  - **Start:** `boss_fight` extends `master_loot` like `boss_loot` (the bot's
    party, no corpse at the start). The bot spawns the boss beside the plan's
    character and asks the script (`.forgeboss engage NAME`): the boss attacks
    that character, yells and casts its phase-1 spell, then again every 6 s.
  - **Phases by plan steps, not by real damage:** a step `forge_boss` with
    `phase_2` or `phase_3` makes the bot ask the script, which sets the boss's
    health to 65% or 32% of its maximum, yells and switches to that phase's
    spell. So every run has the same order and pace. Spells (rank 1, three
    schools): Frostbolt 116, Fireball 133, Shadow Bolt 686.
  - **Yells in the client's language:** mod-ale cannot send a creature-text
    group in each listener's locale, so the script picks the text by the
    character's client language (`GetDbLocaleIndex`: deDE, otherwise English;
    `GetDbcLocale` is the server's DBC language, enUS on this realm, and gave
    English yells to a deDE client in run `7870d824e4aa`).
    One fight has one yell language, the plan character's. Texts: "Phase
    eins! Frost!", "Phase zwei! Feuer!", "Phase drei! Schatten!" and "Phase
    one! Frost!", "Phase two! Fire!", "Phase three! Shadow!".
  - **End:** a step `forge_boss` with `kill` kills the boss with the bot's
    `.damage`: addons see the death and the end of combat. It drops no loot
    (`boss_loot`, FR-10.19, covers loot). Afterwards the fixture removes the
    boss and revives the character, also when the plan fails.
  - **Rules:** `boss_fight` needs the bridge observer and `peers` = 0; the
    `forge_boss` step needs `boss_fight` and goes forward only (FR-5.3,
    FR-5.4). The spells do little or no harm to the test character.
  *PARTIAL (live in the browser client, 2026-12-02: run `60031aa5efc0` of
  `examples/forge-boss-fight-scenario.json` with the observer addon
  `examples/ForgeBossWatch`: combat started and ended, all three phase steps
  and the kill answered `ok`, the addon saw SPELL_CAST_START for 116, 133 and
  686 in the combat log and three German yells, and the boss was removed. The
  browser client then lacked the client's own combat-log `UNIT_DIED`; with
  wotlk-client `85ba517` (Wow.exe 0x7561e0 -> 0x752ed0) run `7e6e4f4fbaea`
  passed all 10 checks, the death included. It still does not draw display
  31119 (the boss is invisible in the screenshots). `UNIT_SPELLCAST_START` does not fire for the boss in 3.3.5a either,
  because the boss is not the player's target; addons read its casts from the
  combat log. Run `f273735fcc62` wrote the creature row and asked for the
  restart, as designed. Offline: `agent_scenarios/boss_fight_test.go`,
  `realm/lua_scripts/forge_boss_fight.lua`, `loot_scenario.FixturePeer.forge_boss`,
  `examples/forge-boss-fight-scenario.json`;
  `test_realm_scripts.py::test_the_fight_script_runs_the_three_phases_in_the_characters_language`
  (the script run against fake mod-ale objects),
  `::test_the_fight_script_answers_only_gms_and_known_actions`,
  `::test_the_fight_script_and_the_sql_name_the_same_creature`,
  `test_loot_scenario.py::test_forge_boss_steps_ask_the_bot_with_fixed_values_only`,
  `::test_boss_fight_fixture_plan_names_its_changes`,
  `test_agent_workflow.py::test_forge_boss_steps_drive_the_fixture_bot`,
  `agent_scenarios/boss_fight_check_test.go`. No live run yet. Decided
  2026-10-20; shape decided 2026-10-21 (second question pass); start, phases
  by steps, own creature, deDE/enUS yells and the kill decided 2026-12-02
  (issue #35)*
- **FR-10.9** New server-side fixtures MUST be prototyped as server Lua
  (mod-ale) and then promoted to named, typed plan fixtures. Plans MUST NOT
  carry raw server Lua.
  *NOT IMPLEMENTED: user decision of 2026-10-20 (mod-ale is on the local
  realm, outside this repository)*
- **FR-10.10** `agent capabilities` MUST be removed; `AGENTS.md` and the MCP
  tool list describe what an agent can do.
  *IMPLEMENTED (removed 2026-12-01): `test_agent_realm.py::test_agent_capabilities_is_gone`.
  Decided 2026-10-20 (the command listed working features as "in progress")*
- **FR-10.11** A plan MUST be able to put the graphical test character into
  one party with 1-4 peers with `"fixtures": ["party"]` and `"peers": 1-4` (the
  one fixture allowed with peers), so that party frames and party addons can
  be tested. The fixture's first bot dissolves the character's old group,
  summons the character, and invites it until it joins (45 s, FR-10.17); the
  client accepts the invite popup found by name, never by slot. The other bots
  join next. The fixture MUST fail as `infrastructure_error` unless the
  client then counts exactly `peers` party members. When the plan ends, the
  bots dissolve the group and log out, the client leaves any party, and the
  result records the client's party count after the cleanup.
  *IMPLEMENTED (live, 2026-12-02, run `f8c960fbe823` on wotlk-client `9f64ae3`:
  four bots, the client counted 4 party members and drew 4 party frames,
  and 0 after the cleanup): `party_scenario.py`,
  `agent_scenarios/party_test.go`, browser backend (`browser_session`);
  `test_party_scenario.py`, `test_browser_backend.py::test_party_fixture_runs_peers_on_the_browser`,
  `agent_scenarios/party_check_test.go`. Decided 2026-10-20 (OQ-11)*
- **FR-10.12** The system SHOULD provide a quest fixture.
  *DEFERRED: decided 2026-10-20 (combat comes first)*
- **FR-10.13** Server Lua scripts of named fixtures MUST live in this
  repository and be reviewed there. Forge MUST copy them into the realm's
  `lua_scripts` folder; that folder holds only these, plus scratch files while
  a new fixture is being written. The scripts are `realm/lua_scripts/forge_*.lua`.
  An approved fixture run that needs one copies them into
  `<[realm] source_dir>/env/dist/lua_scripts` (the folder the realm's
  `docker-compose.override.yml` mounts with `AC_ALE_ENABLED` and
  `AC_ALE_AUTO_RELOAD`), replacing only Forge's own files there and never
  touching another; it refuses symlinks, and it fails the fixture as
  `infrastructure_error` when mod-ale is not set up that way. Another
  project's script in the folder (today raid-guide's `raidguide_szenen.lua`)
  stays as it is.
  *IMPLEMENTED (live: session `bb3589938035`, 2026-12-02: `forge_boss_chests.lua`
  installed into the owner's realm and answered the bot's unlock):
  `realm_scripts.install`; `test_realm_scripts.py`. Decided 2026-10-21
  (SECURITY.md OD-010, THREAT_MODEL.md T-018); the first script is
  `forge_boss_chests.lua` (FR-10.19, decided 2026-12-02); the second is
  `forge_boss_fight.lua` (FR-10.8)*

- **FR-10.21** Forge MUST run its Go fixtures (`master_loot` and the fixtures
  built on it, and the account fixture of `create-player` and `create-lanes`)
  in the `golang` image pinned by digest, so a PC needs no Go (OQ-15). The
  container shares the worldserver container's network (`--network
  container:ac-worldserver`), so the bots reach the world at the address the
  realm hands out (127.0.0.1:8085), and the database and authserver by their
  service names; it publishes no port. It mounts the fixture sources read-only
  and only the run's handshake folder writable; Go's module and build caches
  live in named volumes. Passwords reach it only as environment variables
  named on the command line, never as values (SC-011). Each container has its
  own name and is removed when the fixture ends or fails. `[realm] fixtures =
  "host"` keeps the host's Go. The realm check before a fixture
  (`agent_realm._preflight`) MUST ask for Go on the PC only with the `host`
  runner (added 2026-12-06).
  *PARTIAL: decided 2026-12-02 (OQ-15). `go_runner.py`; `test_go_runner.py` (5 tests),
  `test_vault.py::test_member_account_fixture_gets_the_password_only_by_environment`
  (both runners). On 2026-12-02 the Go unit tests ran in the pinned image through
  `go_runner.command` (modules downloaded, caches in volumes, container removed),
  and 127.0.0.1:8085, ac-authserver:3724 and ac-database:3306 were open from the
  worldserver's network. Found 2026-12-06 on a PC without Go: `master_loot`
  ended as `infrastructure_error` ("Go 1.21+ is required to use the automatic
  Go 1.26+ toolchain", runs `3e2b17168605`, `2e418fddfab8`), because
  `_preflight` still checked the PC's Go for every runner. With the fix
  (`_preflight(realm, runner=...)`; `test_go_toolchain.py::test_fixtures_in_the_go_container_need_no_go_on_the_pc`,
  `::test_fixtures_on_the_host_still_need_go`) the first realm fixtures ran in
  the container (2026-12-06, wotlk-client `9f64ae3`): `master_loot` with
  `raid_lead` and a member client passed `RaidLedger-raid-setup-acceptance.json`
  (run `e5b0148cb9ba`, 13/13), and `master_loot` reached the plan's steps in
  `RaidWishlist-two-player-acceptance.json` (run `ced5e5b7ad1b`, which then failed
  on the plan, not the fixture). `party`, `create-player` and `create-lanes`
  in the container are not run live yet*

- **FR-10.23** A plan MUST be able to put its character into a real
  Icecrown Citadel 25-player instance and have it saved there, so an addon
  can read the instance's ID and lock (`GetInstanceInfo`, `RequestRaidInfo`,
  `GetSavedInstanceInfo`, `UPDATE_INSTANCE_INFO`, the system line
  `INSTANCE_SAVED`; RaidLedger FR-RL-075). The fixture `icc25_instance`
  (with `master_loot`; not with `raid_lead`, `boe_loot`, `boss_loot` or
  `boss_fight`; with `raid_lead` the bot no longer leads the group, and only the
  leader can make the raid) turns the bot's party into a raid, sets the 25-player normal raid
  difficulty as its leader, and brings the bot and the character into the
  instance (map 631) at a fixed spot: the bot with `.go xyz`, the character
  with `.tele name <character> ICCInstance` (game_tele 1952), because
  `.summon` into an instance needs a permission the bot lacks (live run
  `d8f0d63dc6db`). The character is raised to level 80 (ICC's
  `dungeon_access_template`) and stays at 80 (owner decision 2026-12-08: more
  realistic: 80 is the test characters' level now, and `raid_lead` sets 80
  instead of 10). Before any step runs, the plan's client MUST report a
  25-player raid instance (`GetInstanceInfo`; the 3.3.5a client has no map ID
  for addons, and the character came from the open world), else the fixture
  ends as `infrastructure_error`. A step `instance_boss_kill`
  (`lord_marrowgar`, Lord Marrowgar 36612, the instance's first boss) makes
  the bot kill the boss with `.damage`: a kill by a player of a creature
  with `CREATURE_FLAG_EXTRA_INSTANCE_BIND` binds every player in the instance
  (AzerothCore `Unit::Kill`, `InstanceMap::PermBindAllPlayers`), and the
  server tells the client with `SMSG_INSTANCE_SAVE_CREATED`. When the
  fixture ends, also on failure, it MUST bring the character and the bot back
  to the open world and then remove their Icecrown Citadel locks with
  `.instance unbind 631 1` (which keeps the lock of the map a character is on,
  so the teleport comes first), so no later plan starts in the instance or
  with its lock (FR-10.17). The bot selects each character first and sends the
  command without a name: AzerothCore at Forge's pin `ac4be30f` refuses it with
  one. The fixture MUST do the same before it enters, because a killed run never
  reaches its cleanup, and MUST check with a fixed read-only query of the
  characters database that no lock is left; a lock left at the start ends it as
  `infrastructure_error`. Every command, map, spot and creature is fixed in
  the fixture; a plan names only the fixture and the step's value (SC-014).
  Festergut and Rotface can be looted there too (FR-10.25). A plan MAY have a
  `member` (added 2026-12-14): the member joins the raid at level 80 and stays in
  the open world, where its addons still talk to the raid (a raid's addon messages
  reach every member in any zone); it is not taken into the instance, gets no lock
  and no unbind, and its client is not asked about the instance. So a second
  ledger can set what the plan's character's ledger does with the instance's loot
  (RaidLedger FR-RL-082, robinschweitz's request of 2026-12-14; live 2026-12-14,
  wotlk-client `8f93c71`: wow-addons' `RaidLedger-shared-rules-shard-acceptance.json` passed 9/9,
  runs `0a67cb03dd74` and `4a563ca13073`, the member in Elwynn Forest; one try, `44599f9ed898`,
  ended as `infrastructure_error` because the character was not in the instance in time, and its
  end left a lock that the next run's start removed; offline:
  `test_icc25_instance.py::test_a_member_may_join_and_stays_in_the_open_world`). Heroic difficulty
  and other bosses are `TO BE DECIDED`. Issue #183, from robinschweitz/wow-addons#33; decided by the owner on
  2026-12-08 ("Ja, Fixture bauen"). (FR-10.22 is taken by #165.)
  *IMPLEMENTED (live on the pinned AzerothCore `ac4be30f`, 2026-12-13, wotlk-client `8f93c71`:
  runs `e4d5ca3e49fb` and `7337dadaaa37` passed 9/9 one after the other; each
  entered a fresh instance (locks 1 and 2), and the realm held no ICC lock for
  the character after either run. Before (live 2026-12-08, wotlk-client `3c9ab6b`:
  `examples/forge-icc25-instance-scenario.json` with the observer addon
  `examples/ForgeInstanceWatch` passed 10/10 twice in a row (one check, the deDE
  text of `INSTANCE_SAVED`, was a diagnostic and removed afterwards), runs
  `ee9016d1db3f` and `965068efd64d`: the client was in "Eiskronenzitadelle
  (25 Spieler)", `GetInstanceInfo` gave raid, difficulty 2 and 25 players, the
  bot's kill showed `INSTANCE_SAVED` and `GetSavedInstanceInfo` listed the
  lock at difficulty 2; the second run got a new `INSTANCE_SAVED`, so the
  first run's unbind had worked, and the log shows the level put back (since changed: the character stays at 80). The
  instance's difficulty reaches addons only after `PLAYER_ENTERING_WORLD`
  (run `bd9f8e684264` read 1 and 10 players there): read it again on
  `UPDATE_INSTANCE_INFO` or `PLAYER_DIFFICULTY_CHANGED`, as the minimap does.
  wotlk-client raises `SMSG_CALENDAR_RAID_LOCKOUT_ADDED is not handled` at the
  bind (a client error, not the addon's). Offline:
  `agent_scenarios/icc25_instance_test.go`,
  `icc25_check_test.go::TestIcc25InstanceSendsOnlyFixedCommands`,
  `tests/test_icc25_instance.py` (7 tests), and the emulator's open-world
  `GetInstanceInfo` (`tests/emulation/ClientFidelity/tests/world.spec.lua`).
  Unbind corrected 2026-12-13 after the review of PR #184: the named command
  worked only on the owner's newer AzerothCore (`69a66b8c`). Live there with
  wotlk-client `8f93c71`: runs `c5b49c442a4f` and `9bc55416b8a8` passed 9/9, each
  in its own instance (1, 2) with no lock left; after run `5781fb5404d9`, whose
  fixture was killed after the boss kill, run `8e1fedce0eee` removed the left lock
  (3) and entered a fresh instance (4). With the check that the character is inside
  (2026-12-13): run `11bf856203f6` passed 9/9 on the same realm)*

- **FR-10.24** A plan MUST be able to run its loot fixture in a raid group, and
  to choose who the master looter is, so that rules that hold only in a raid
  (RaidLedger FR-RL-055: the raid leader is always an editor) can be tested.
  The fixture `raid_group` (with `master_loot`) raises the plan's characters to
  level 80 and turns the bot's party into a raid before anything is killed; the
  fixture fails as `infrastructure_error` unless the client then sees a raid.
  The bot stays raid leader, or hands the raid to the plan's character with
  `raid_lead`. It MAY be combined with every fixture that extends
  `master_loot`, except `icc25_instance`, which makes its own raid. The step
  `master_looter` (`self`, `peer` or `member`) makes the main client, which
  must lead the group (`raid_lead`), give the master looter role to itself, the
  fixture bot or the plan's `member`, through the client's own `SetLootMethod`
  with a fixed template; names come from the fixture and the plan, never from
  the step.
  *IMPLEMENTED (live 2026-12-13, wotlk-client `8f93c71`: 39 plans of
  `wow-addons` with `raid_group` passed, for example `RaidLedger-acceptance`
  (`90b22ceb0f17`), with `boe_loot` `RaidLedger-boe-popup` (`b7f42afda55f`),
  with `boss_loot` `RaidLedger-boss-loot` (`a8a851995d2f`), with a member
  `RaidWishlist-two-player` (`a0f1fa671c3d`), and with `raid_lead` and
  `master_looter` `member` `RaidLedger-editor-rights` (`f89fcdbbe675`).
  `master_looter` `self` and `peer`, and `raid_group` with `boss_fight`, are
  checked offline only. The step answers `ok` once it called `SetLootMethod`,
  so a plan needs a check that shows the new master looter): `scenario_plan`,
  `plan_steps._master_looter_code`,
  `loot_scenario.master_loot_fixture`, `agent_scenarios/loot_roll_test.go`;
  `tests/test_raid_group.py`. Decided 2026-12-12 while testing
  wow-addons#44 live: since then nobody in a plain party may edit a ledger
  unless listed, so the loot plans need a raid*

- **FR-10.25** A plan MUST be able to loot the Shadowmourne quest items in the
  real Icecrown Citadel as master looter. AzerothCore hands a raid quest's item
  to a raid group only inside a raid of that size (`Player::HasQuestForItem`),
  so `boss_loot`'s open-world 25-player bosses (FR-10.19) cannot give them to a
  raid, and since wow-addons#44 a ledger needs a raid. With `icc25_instance`
  (25-player normal) a plan may use `quest_add` (FR-10.19's two quests) and the
  step `instance_shard_kill` (`festergut`, `rotface`): the bot brings the
  character to the boss in the instance (`.tele name <character> BossFestergut`
  or `BossRotface`), kills the instance's own boss with `.damage` and revives the
  character, which walks to the corpse in the client (the server summons no
  player inside an instance) and opens it as master looter. While the client
  saw no Shadowfrost Shard in the loot window, the bot respawns that boss
  (`.respawn`) and kills it again, at most 10 times (38 % per kill: all ten miss
  in under 1 % of runs), else the step fails as `no_shard`. The boss's Acidic
  Blood always drops. Heroic stays out: it asks the character for the
  achievement 4597.
  The instance's crowded Plagueworks make the bot library lose the bosses, so the
  fixture reads their GUIDs and deaths from the raw packets; a respawned boss is a
  new creature with a new GUID.
  *IMPLEMENTED (live 2026-12-12, wotlk-client `8f93c71`, with wow-addons' plans:
  `RaidLedger-shard-blood` 11/11 (runs `5afdc1db7b29`, `40dcd7b263e2` after three
  respawns, `d6ccba01b76a`, `d73088b68d5d`), `RaidLedger-tokens-materials` 7/7
  (runs `085faa804077`, `22ef2809ac67`, `3cc1ef6f6c30`), Rotface 11/11 (a copy of
  the shard-blood plan, run `333e94be2b04`); Lord Marrowgar still 9/9 (run
  `eed756b76ea3`)): `agent_scenarios/icc25_instance_test.go`,
  `loot_scenario.FixturePeer.instance_shard_kill`, `BrowserClient.walk_to_unit`;
  `test_icc25_instance.py`, `icc25_check_test.go`,
  `test_browser_backend.py::test_walk_to_unit_sends_only_a_unit_entry`. A boss
  without a shard in ten kills is checked offline only. Decided 2026-12-12*

### 11. Local realm and test client setup

- **FR-11.1** `local-realm setup` MUST preview its changes unless
  `--approve-local-setup` is given. With approval it MUST clone official
  AzerothCore, write a loopback-only configuration, make or adopt a separate
  WoW test copy, write `forge.local.toml` and start the realm.
  *IMPLEMENTED: `test_local_realm.py` (24 tests). Full live integration:
  `UNKNOWN` (`README.md` says it is still needed)*
- **FR-11.2** `local-realm start|status|logs|console|stop` MUST manage the
  existing containers; `start` MUST NOT rebuild images or remove volumes.
  `start --approve-local-setup` MAY first add the no-SOAP port override
  (SECURITY.md SC-024); every command refuses a realm that publishes SOAP.
  *IMPLEMENTED: `test_local_realm.py::test_resume_uses_no_build_and_preserves_volumes`,
  `::test_start_adds_the_override_only_with_approval`*
- **FR-11.3** `client login save` MUST store test credentials for the `main`
  or `member` slot, and only for the marked test copy.
  *Since 2026-12-01 the browser backend logs in with these credentials (FR-16.4). Before: IMPLEMENTED: `test_win_login.py::test_password_saved_only_to_vault`,
  `::test_refuses_unmarked_wow`, `::test_member_slot_has_its_own_vault_entry`*
- **FR-11.4** `client windowed` MUST set the test client's resolution while
  the game is closed, and keep a backup of the previous configuration.
  *REMOVED 2026-12-01 (OQ-13: the real-client path is gone; live runs use the browser backend, FR-16.12). Before: IMPLEMENTED: `test_client_settings.py`*
- **FR-11.5** `agent wowcontrol-setup` MUST only preview without
  `--approve-build`. With approval it MUST build the pinned WoWControlSDK
  commit outside the WoW folder and Git, and enable the SDK backend only when
  a realm name is given.
  *REMOVED 2026-12-01 (OQ-13: the real-client path is gone; live runs use the browser backend, FR-16.12). Before: IMPLEMENTED (live): `test_wowcontrol_build.py`*
- **FR-11.6** `agent wowcontrol-status` MUST read the client screen state
  without login or game input.
  *REMOVED 2026-12-01 (OQ-13: the real-client path is gone; live runs use the browser backend, FR-16.12). Before: IMPLEMENTED: `test_agent_prepare.py::test_sdk_client_status_read_only_and_pid_bound`*
- **FR-11.7** `realmlist` and `tunnel` (reach a realm over SSH).
  *IMPLEMENTED (removed 2026-12-01: the commands, `realm_connect.py`,
  `test_realm_connect.py` and the cloud guide `docs/end-to-end.md`;
  `local_realm.configure_realmlist` still points the test copy at
  127.0.0.1, `test_local_realm.py::test_realmlist_backup_and_idempotence`).
  Decided 2026-10-20; they existed only for the cloud realm*
- **FR-11.8** `forge doctor` MUST report the tools, embedded Lua, the API dump
  state and the configured WoW and realm folders.
  *IMPLEMENTED: `cli.py`; no dedicated test*
- **FR-11.9** On Linux, `client headless` MUST start a private Xvfb display
  with GLX (`xvfb = "nix"` takes Xvfb and Mesa from one nixpkgs) and the Wine
  client on it, so nothing appears on the desktop. `client login enter` MUST
  log in with the vault credentials and enter the world.
  *REMOVED 2026-12-01 (OQ-13: the real-client path is gone; live runs use the browser backend, FR-16.12). Before: IMPLEMENTED (live, PR #14):
  `test_xvfb_display.py::test_xvfb_from_nix_uses_matching_mesa_drivers`,
  `::test_headless_display_must_be_configured`,
  PR #14 `test_typed_steps.py::test_login_types_the_vault_password_through_stdin_only`*
- **FR-11.10** On Linux, plan steps MUST be typed as `/run` lines from the
  same templates as on Windows, split under the 255-character chat limit. Each
  step's result MUST become an extra plan check, and `hardware_click` MUST be
  a plain click (a typed line is already a hardware event).
  *REMOVED 2026-12-01 (OQ-13: the real-client path is gone; live runs use the browser backend, FR-16.12). Before: IMPLEMENTED (live, PR #14):
  `test_typed_steps.py::test_short_step_is_one_line_and_long_step_is_chunked_within_the_chat_limit`,
  `::test_typed_run_steps_numbers_steps_and_turns_hardware_click_into_a_click`*
- **FR-11.11** On Linux, `local-realm setup` MUST accept the user's rootless
  Docker socket as local, MAY use the upstream prebuilt images
  (`--pull-images`), and MAY turn off Warden for fixtures only with
  `--disable-warden-for-fixtures`. Test credentials MUST go to the Secret
  Service, and plaintext keyrings MUST be refused.
  *SUPERSEDED (2026-12-02): rootless Docker and the vault are FR-17.9, prebuilt
  images are FR-11.14; the Warden opt-in was not carried over (TO BE DECIDED
  if the Linux run needs it). Before: NOT IMPLEMENTED on `main`: the rootless Docker realm, prebuilt images, the Warden opt-in and the Secret Service vault were built in PR #14, closed unmerged on 2026-12-01 (OQ-13; the branch `linux-rootless-realm` keeps the code). Before: IMPLEMENTED (live, PR #14):
  `test_local_realm.py::test_rootless_socket_of_this_user_counts_as_local`,
  `::test_setup_can_pull_prebuilt_images_instead_of_building`,
  `::test_compose_override_for_rootless_docker_and_opt_in_warden`,
  `test_win_login.py::test_vault_refuses_plaintext_backends_on_linux`*
- **FR-11.12** Linux MUST support the same plans as Windows: `member` (two
  clients), `peers` and the `master_loot`, `raid_lead` and `boe_loot`
  fixtures.
  *REMOVED 2026-12-01 (OQ-13: the real-client path is gone; live runs use the browser backend, FR-16.12). Before: NOT IMPLEMENTED: decided 2026-10-20. PR #14 refuses these on the Linux
  backend*
- **FR-11.13** On Linux, the WoWControlSDK MUST run inside the Wine test
  client, so Linux runs use the same SDK channel as Windows (per-process pipe,
  JSON reports, fixed Lua).
  *REMOVED 2026-12-01 (OQ-13: the real-client path is gone; live runs use the browser backend, FR-16.12). Before: NOT IMPLEMENTED: decided 2026-10-21 (ARCHITECTURE.md AQ-1); unknown whether
  the SDK works under Wine*

- **FR-11.14** Addon Forge's GitHub CI MUST build the realm server images
  (`worldserver`, `authserver`, `db-import`, `client-data`) from AzerothCore
  and mod-ale at their NFR-1.12 pins, with mod-ale on Lua 5.1 and Forge's
  Dockerfile patch, and publish them as
  `ghcr.io/robinschweitz/forge-realm-<target>:ac-<commit>-ale-<commit>`
  (12-character commits). Each image MUST name its sources and both commits
  in its labels (the AzerothCore licence asks for the source). The workflow
  runs on `main` only, by hand or when the pins or the build change, and
  skips a tag that is already published. An image MUST NOT hold client files
  or anything made from them (SC-018). `local-realm setup` (and so
  `forge setup`, FR-17.7) MUST pull these images by the digests recorded
  beside the pins in `local_realm.py`, write them into the realm's compose
  override, and MUST NOT build them; `--build-realm` builds them locally
  instead. A compose file that names one of these images by another digest
  is refused (SC-023). Recorded digests belong to the pins' tag; changing a
  pin without new digests fails the tests.
  *PARTIAL: decided 2026-12-02 (OQ-14). `realm_images.py`,
  `.github/workflows/realm-images.yml`; `test_realm_images.py`. Live
  2026-12-02: workflow run 46925835614 built and published all four images
  in 24 minutes; the packages are public (anonymous manifest fetch: HTTP
  200). `local_realm.use_prebuilt_images`, `setup`;
  `test_local_realm.py::test_setup_pulls_the_prebuilt_images_by_digest_and_builds_nothing`,
  `::test_compose_refuses_a_realm_image_with_another_digest`. A fresh setup
  that pulls them has not run yet*

### 12. MCP server (`forge mcp`)

- **FR-12.1** The system MUST serve `forge_new`, `forge_check`, `forge_spec`,
  `forge_api_lookup`, `forge_plan_preview` and `forge_run_plan` over stdio
  MCP, with usage instructions in the `initialize` reply.
  *IMPLEMENTED: `test_suite_tools.py::test_mcp_handshake_lists_tools_and_ignores_notifications`*
- **FR-12.2** Every MCP path argument MUST stay inside the projects folder.
  *IMPLEMENTED: `test_suite_tools.py::test_mcp_tools_create_check_and_spec_inside_projects`*
- **FR-12.3** `forge_run_plan` MUST return `not_authorized` unless the human
  started the server with `--allow-fixtures`.
  *IMPLEMENTED: `test_suite_tools.py::test_mcp_run_plan_requires_human_flag`*
- **FR-12.4** A tool failure MUST return `isError` with the message, and tools
  MUST NOT write to the protocol stream.
  *IMPLEMENTED: `mcp_server.py::handle`; no dedicated test*
- **FR-12.5** The MCP server MUST offer `forge_session`, which runs
  `agent session` (FR-7.1) for a plan under the projects folder, and only when
  the human started the server with `--allow-fixtures`.
  *IMPLEMENTED (2026-12-01): `mcp_server.Forge.forge_session`; `test_suite_tools.py::test_mcp_session_requires_human_flag_and_stays_in_projects`, `::test_mcp_session_runs_the_session_and_names_mcp_in_the_run_log`. Not
  run live over MCP (it calls the same `run_session` as the CLI). Decided
  2026-10-20*

### 13. Nix

- **FR-13.1** Hetzner cloud realm (`cloud/`, `scripts/cloud/`, `nix/disko/`,
  `nix/hosts/forge-cloud*.nix`).
  *IMPLEMENTED (removed 2026-12-01: `cloud/`, `scripts/cloud/`,
  `nix/disko/`, `nix/hosts/forge-cloud*.nix`, their tests and the `disko`
  flake input). Decided 2026-10-20; never verified live*
- **FR-13.2** NixOS all-in-one test VM (`nix/hosts/forge-vm.nix`,
  `docs/nixos-vm.md`, `scripts/setup_wizard.py`, `scripts/client_fetch.py`
  and their tests) and the NixOS workstation module (`nix/modules/`).
  *IMPLEMENTED (removed 2026-12-01: `nix/hosts/forge-vm.nix`,
  `nix/modules/`, `docs/nixos-vm.md`, `scripts/setup_wizard.py`,
  `scripts/client_fetch.py`, their tests, the flake's `setup` app, NixOS
  modules and configurations, the VM-boot and compose checks, and the
  opt-in realm-integration workflow). Decided 2026-10-20*
- **FR-13.3** The flake MUST provide a dev shell (`nix develop`) and the
  `forge` package, and MUST build with lupa.
  *PARTIAL: `flake.nix`; lupa was added to the flake without a Nix build
  (`docs/agent-playbook.md`)*

### 14. Spec-driven addons (Track B)

- **FR-14.1** `forge new` MUST also create `<root>/<Name>-requirements.md`
  beside the acceptance plan (never inside the addon folder, so it is never
  deployed), with `FR-`, `NFR-` and `OQ-` sections and a status for each
  requirement. The format is the one RaidLedger's and RaidWishlist's files
  use: a `### FR-<ADDON>-NNN - title` or `### NFR-<ADDON>-NNN - title` heading
  with a `- **Status:**` line, and open questions as `- **OQ-<ADDON>-N**`
  lines (an answered one says "Answered").
  *IMPLEMENTED (2026-12-02): `scaffold.REQUIREMENTS_FILE`, `requirement_prefix`;
  `test_addon_requirements.py::test_forge_new_writes_a_requirements_file_beside_the_plan`.
  Location decided 2026-10-20*
- **FR-14.2** Plan checks MUST be able to name the addon requirements they
  cover (`"covers": ["FR-1.2"]`), and spec tests MUST be able to name them in
  their titles. `covers` is optional on every check type and lists 1-10
  addon requirement IDs (`FR-`/`NFR-<ADDON>-NNN`).
  *IMPLEMENTED (2026-12-02): `scenario_plan._check` (`covers`), `requirements.spec_titles`;
  `test_addon_requirements.py::test_plan_checks_may_name_the_requirements_they_cover`*
- **FR-14.3** `forge check` MUST fail when an addon requirement has no offline
  spec, or when a spec or plan names an ID that does not exist. It MUST list
  open `OQ-` items. A plan check per requirement is optional (some behaviour,
  such as ties, cannot be forced live). Addons without a requirements file
  are not checked; `forge new` creates one, so new addons are. The file is
  `<Name>-requirements.md` beside the addon folder. A requirement whose status
  says it is not built yet (Not implemented, Removed, Deferred, To be decided)
  needs no spec and is listed as open instead, since no spec of unbuilt
  behaviour can pass (decided 2026-12-02 while building it).
  *IMPLEMENTED (2026-12-02): `requirements.diagnostics`, called by `validate.check_addon`;
  `test_addon_requirements.py::test_every_built_requirement_needs_a_spec_that_names_it`,
  `::test_a_fully_named_addon_passes_and_one_without_a_file_is_not_checked`,
  `::test_an_unknown_id_in_a_spec_or_a_plan_fails`. Decided 2026-10-20;
  exemption decided 2026-10-21 (second question pass)*
- **FR-14.4** A run-plan result MUST list pass or fail for each covered addon
  requirement: a requirement passes when every check that covers it passed.
  *IMPLEMENTED (2026-12-02, offline; no plan names `covers` yet, so not seen
  live): `requirements.covered_results`, `browser_session._judge`
  (`result["requirements"]`); `test_addon_requirements.py::test_a_result_lists_each_covered_requirement`*
- **FR-14.5** RaidLedger and RaidWishlist MUST be the first addons with
  requirements files, holding every loot rule the user chose, each covered by
  an offline spec.
  *IMPLEMENTED (2026-12-02): both files pass `forge check` (FR-14.3). The core
  loot rules of 2026-10-15 to 2026-10-19 were added to RaidLedger's file as
  FR-RL-044 to FR-RL-058 from the recorded decisions and named in 48 spec
  titles; RaidWishlist's specs now name FR-RW-001 to FR-RW-008 and NFR-RW-001
  (32 titles). The owner has not yet read the wording of FR-RL-044 to
  FR-RL-058. Decided 2026-10-20. Since 2026-12-02 both addons, their specs,
  requirements files and plans live in `robinschweitz/wow-addons`
  (robinschweitz/wow-addons#14), no longer in `examples/`*
- **FR-14.6** An addon's requirements file MUST list each addon message kind
  and import format the addon accepts. `forge check` MUST fail when one of
  them lacks an offline spec for a malformed input or one for an unauthorized
  sender. Message kinds use their own `MSG-` IDs (`MSG-1`, `MSG-2`, ...), and
  spec titles name them (`MSG-3 malformed ...`, `MSG-3 unauthorized ...`).
  The IDs carry the addon's prefix like its requirements (`MSG-RL-1`), each
  a `### MSG-<ADDON>-N - title` heading.
  *IMPLEMENTED (2026-12-02): `requirements.messages`, `diagnostics`;
  `test_addon_requirements.py::test_each_message_kind_needs_a_malformed_and_an_unauthorized_spec`.
  RaidLedger lists 12 (MSG-RL-1 to 12) and RaidWishlist 7 (MSG-RW-1 to 7),
  each with both specs (`tests/messages.spec.lua`, and RaidLedger's invite
  list in `raid_setup.spec.lua`). Writing them found malformed award, tally,
  roll-start and open-item lines, hello and request lines that both addons
  kept or answered; both now drop them (the new specs fail on the old code).
  Decided 2026-10-21 (SECURITY.md SC-019, OD-007)*
- **FR-14.7** Forge MUST support an addon repository laid out for players:
  the addon folders at its top (with their specs in `<Addon>/tests/`, which
  the client and the website's zips never load), and the acceptance plans,
  requirements files and run evidence in a folder named `forge` beside them.
  A plan in a folder named `forge` names its addons relative to that folder's
  parent; any other plan names them in its own folder as before. An addon's
  plans and requirements file are found beside its folder or in `forge/`
  there. `forge test <Name>` also finds an addon folder in the current
  folder, so it runs from the addon repository's root.
  *IMPLEMENTED (offline): `layout.py`; `test_layout.py`. Decided 2026-12-02
  by the owner: RaidLedger and RaidWishlist move from `examples/` into
  `robinschweitz/wow-addons`, which keeps its folders and gets `forge/`
  ("Ordner bleiben + forge/")*

### 15. Release gate

- **FR-15.1** `forge release <Addon>` MUST release an addon that lives in the
  `wow-addons` checkout named by `[release] addons_repo` in
  `forge.local.toml` (FR-14.7), and MUST refuse an addon outside it and an
  addon whose released files differ from that checkout's `HEAD` (uncommitted
  or untracked changes), so the release is exactly a commit. When every plan
  passed (FR-15.2) it MUST create the annotated tag `<Addon>-<version>` at
  that commit, with the plans and their run IDs in the tag message, and MUST
  NOT push. The human pushes the tag; the `wow-addons` workflow then makes a
  GitHub Release with a zip of the `.toc`, the files it lists, `README.md` and
  `LICENSE` (license text travels with a GPL addon; added 2026-10-26). The
  user's checkout, its branch and its files stay as they are.
  *IMPLEMENTED (offline): `release.py::release`;
  `test_release.py::test_every_plan_passes_then_the_commit_gets_a_tag`,
  `::test_an_addon_outside_wow_addons_is_refused`,
  `::test_uncommitted_changes_are_refused_before_any_run`. Changed 2026-12-02
  when the owner moved RaidLedger and RaidWishlist into `wow-addons`, whose
  `main` became the development state ("main = Entwicklung"): before, the
  release copied the addon from `examples/` onto a release branch there
  (live: RaidWishlist 2.1.0, 2026-10-24, five plans passed, robinschweitz/wow-addons#7 and robinschweitz/raid-website#153). No release has run in the new form yet*
- **FR-15.2** `forge release` MUST run every acceptance plan of the addon
  itself, as live sessions on the browser backend (FR-16.12, since
  2026-12-01) on exactly the files being released (it needs
  `--approve-fixtures`), and MUST refuse unless all pass. It MUST NOT rely on
  earlier result files, and MUST name the plans that failed. The plans of an
  addon are the plan files beside its folder or in `forge/` there (FR-14.7)
  whose `addon` is that addon.
  It MUST stop at the first `infrastructure_error` and name the plans it did
  not run (a broken client or realm would fail them all); `failed` plans do
  not stop it, so every failing check is shown (decided 2026-12-01).
  *IMPLEMENTED (live: RaidWishlist 2.1.0, 2026-10-24, five plans passed, robinschweitz/wow-addons#7 and robinschweitz/raid-website#153): `test_release.py::test_a_failing_plan_stops_the_release_and_is_named`, `::test_an_infrastructure_error_counts_as_not_passed`, `::test_the_release_stops_at_the_first_infrastructure_error`, `::test_old_result_files_are_never_a_pass`, `::test_plans_of_an_addon_are_the_plan_files_beside_it_that_name_it`*
- **FR-15.3** What players get MUST NOT contain `tests/`, `forge/`,
  `.forge-runs/` or the test bridge: the release zip and the website bundle
  hold only the `.toc`, the files it lists, `README.md` and `LICENSE`.
  *IMPLEMENTED: `release.py::release_files` (the website bundle);
  `test_release.py::test_released_files_are_the_toc_its_files_and_the_readme`;
  the zip: `wow-addons/.github/scripts/zip_addon.py` (tried locally on
  2026-12-02: RaidLedger 2.11.0, 16 files)*
- **FR-15.4** `forge release` MUST refuse when any released file of the
  addon or the checkout's `HEAD` changed between the first live run and the
  tag, and, before any run, when the tag `<Addon>-<version>` already exists
  in the checkout or on its `origin`.
  *IMPLEMENTED (offline): `test_release.py::test_a_file_changed_during_the_runs_stops_the_release`,
  `::test_an_already_released_version_is_refused_before_any_run`*
- **FR-15.5** When `[release] website_repo` names a `raid-website` checkout,
  `forge release` MUST, after the tag, run the website's own
  `go run ./cmd/sync-addons <tree>` on a new branch `addons/<Addon>-<version>`
  cut from `origin/main` (separate worktree), commit the synced bundle, and
  MUST NOT push. The tree it syncs from holds the website's current bundle
  of every other addon and this addon's released files, so an unreleased
  state of another addon on `wow-addons` main never reaches the website. It
  MUST list the website files outside the bundle that name the addon (pages,
  changelog), which still need a human or agent update in the same change.
  The worktree is checked out and committed with `core.autocrlf=false`, and
  released files are written with LF line endings, so line endings never
  count as a change (added 2026-10-26: the RaidWishlist 2.3.0 release
  stopped at the website sync because `F:/wow-addons` has
  `core.autocrlf=true`).
  *IMPLEMENTED (offline since 2026-12-02; the copy-based form was live: RaidWishlist 2.1.0, 2026-10-24, five plans passed, robinschweitz/wow-addons#7 and robinschweitz/raid-website#153):
  `test_release.py::test_every_plan_passes_then_the_commit_gets_a_tag`,
  `::test_the_website_gets_only_this_addon_from_its_tag`,
  `::test_the_website_sync_may_change_only_the_released_addon`,
  `::test_released_files_carry_no_carriage_return`*
- **FR-15.6** Without `--approve-fixtures`, `forge release` MUST only preview:
  the plans it would run, the version, the files it would release, the tag
  and the website branch, and whether the tag exists already (as of the last
  fetch). It MUST NOT start a client or write to either repository.
  *IMPLEMENTED: `test_release.py::test_preview_changes_nothing_and_starts_no_client`, `::test_cli_previews_a_release`*
- **FR-15.7** `forge release <Addon> --only-new-since REF` MUST run only the
  plans with a check that covers (FR-14.2) a requirement of the addon that is
  new or changed since `REF`, a commit of the `wow-addons` checkout: a
  requirement whose block in the requirements file (from its `###` heading to
  the next heading) differs from that file at `REF`, or that the file at `REF`
  lacks; when the file is missing at `REF`, every requirement counts as new.
  Plans without `covers` never run in this mode. Without the option every plan
  runs (FR-15.2). The preview and the result MUST name `REF` (as a full
  commit), the new or changed requirements, the plans that run and the plans
  left out, and the tag message MUST say that only those plans ran and name
  the ones left out. When no plan covers a new or changed requirement, the
  release MUST refuse; an unknown `REF` is an error. Everything else of
  FR-15.1 to FR-15.6 holds as before (one commit, every selected plan live
  on exactly its files, nothing pushed).
  *IMPLEMENTED (offline): `release.new_requirements`, `release._scope_note`,
  `forge release --only-new-since`; `test_release.py::test_only_new_runs_the_plans_covering_new_or_changed_requirements`,
  `::test_without_the_file_at_ref_every_covered_requirement_counts_as_new`,
  `::test_only_new_refuses_when_nothing_new_is_covered_and_rejects_unknown_refs`,
  `::test_cli_passes_only_new_since`. Decided 2026-12-07 by the owner ("sollte beides möglich sein. je nachdem
  was man in dem moment für angebracht hält"), after the RaidLedger 2.12.0
  release failed on old plans unrelated to the new features
  (`raid-feedback-2026-11-17`, `walkthrough`). Risk: a regression in an old
  feature that a change causes goes unseen when its plan is left out.*

### 16. Browser backend (`automation_backend = "browser"`)

Decided 2026-12-01: a second live backend on the browser client
`robinschweitz/wotlk-client` (MIT; started from raid-guide's `full-client`
branch). It reimplements the 3.3.5a client: Blizzard's own FrameXML from the
user's installed client, run on Lua 5.1, against AzerothCore through a small
Node gateway. It needs no `Wow.exe` and no desktop. Decided 2026-12-01 (a
second decision the same day): it is the only live acceptance, the release gate
included; Forge no longer starts the official client for tests, because a
real-client session takes over the user's desktop. Phase 2 (a server-less
`forge spec` on the same client core) is DEFERRED; Phase 1 must not make it
harder (ARCHITECTURE.md DR-10).

- **FR-16.1** Forge MUST use the browser client only from a checkout of
  `wotlk-client` at the commit Forge pins, and MUST refuse a checkout at
  another commit or with local changes, naming both commits. Forge copies no
  code of it.
  *PARTIAL (pinned: wotlk-client `8f93c71` since 2026-12-08, for calendar raid lockouts: run `46aea64cb323` of `examples/forge-icc25-instance-scenario.json` passed 9/9 without the client's `SMSG_CALENDAR_RAID_LOCKOUT_ADDED is not handled` error; before, `3c9ab6b` since 2026-12-07, for player trading; live: session `1870879b8c96`, 2026-12-01, wotlk-client `4e603e9`, `examples/RaidLedger-window-acceptance.json` passed headless): `browser_client.check_checkout`; `tests/test_browser_backend.py::test_an_unpinned_or_changed_checkout_is_refused`. A refused checkout not seen live (decided 2026-12-01)*
- **FR-16.2** The browser client MUST load third-party add-ons from a folder
  that Forge names, as the 12340 client does: the TOC fields of 3.3.5a
  (`Interface`, `Title`, `Notes`, `Author`, `Version`, `Dependencies` and
  `RequiredDeps`, `OptionalDeps`, `LoadOnDemand`, `DefaultState`,
  `SavedVariables`, `SavedVariablesPerCharacter`, `X-` fields), the load order
  and dependency order, out-of-date and missing-dependency refusals,
  `ADDON_LOADED` per add-on, and the add-on list API (`GetNumAddOns`,
  `GetAddOnInfo`, `GetAddOnMetadata`, `IsAddOnLoaded`, `IsAddOnLoadOnDemand`,
  `LoadAddOn`, `EnableAddOn`, `DisableAddOn`, `EnableAllAddOns`,
  `DisableAllAddOns`, `GetAddOnDependencies`). Each rule MUST cite the
  Wow.exe address it follows.
  *PARTIAL (live 2026-12-01, wotlk-client `d12b931` on branch `forge-addons`: a
  disk add-on loaded at login with its `-deDE` title and `ADDON_LOADED`; no run
  ID, a manual check): `src/world/AddOns.ts`, `src/gateway/DiskAddOns.ts`;
  `tests/addons.test.ts`. Each file gets `local name, ns = ...` (wotlk-client
  `4e603e9`, found live: RaidLedger needs it). An add-on's `Bindings.xml`
  loads after its files and before its SavedVariables through the client's one
  bindings loader (wotlk-client `5fd0189`, Wow.exe 0x5F80B0, 0x564760;
  `tests/addons.test.ts`); no example add-on has one, so add-on bindings are
  not seen live (run `8fddc705b4dc` passed with the new loader)*
- **FR-16.3** The browser client MUST read an add-on's SavedVariables after
  its files run and before `ADDON_LOADED` (FR-4.1 order), and MUST write them
  on `/reload` and on logout, per account (`SavedVariables`) and per character
  (`SavedVariablesPerCharacter`), in the client's own `WTF` layout under a
  folder Forge names.
  *PARTIAL (live 2026-12-01, wotlk-client `d12b931`: written at logout after
  `PLAYER_LOGOUT`, read back at the next login; Forge session `1870879b8c96`
  logged out and RaidLedger's file holds the scale it set): `src/world/SavedVariables.ts`,
  `src/gateway/WtfFolder.ts`; `tests/addons.test.ts`. `/reload` live 2026-12-01 (wotlk-client `1684585`,
  manual check): `ReloadUI()` wrote the add-on's in-memory value, kept the
  character in the world, and the new interface read it back. Since 2026-12-08
  a Forge session no longer logs out at its end (FR-16.23), so only `/reload`
  writes them during Forge runs (FR-16.19); the client's logout write stays as
  built*
- **FR-16.4** With `automation_backend = "browser"`, `agent session` MUST
  start the gateway and the web server bound to `127.0.0.1` only, start a
  headless Chromium with its own fresh profile, log in the plan's test
  account with vault credentials, enter the plan's character, and verify the
  world identity (FR-7.4), without starting `Wow.exe` or touching the
  desktop.
  *IMPLEMENTED (live: session `1870879b8c96`, 2026-12-01, wotlk-client `4e603e9`, `examples/RaidLedger-window-acceptance.json` passed headless: gateway and web server on 127.0.0.1, Chromium 1248 headless, vault login, world as Test): `browser_client.BrowserClient`, `browser_session.run_browser_session`; `tests/test_browser_backend.py::test_a_full_run_judges_the_bridge_report_and_logs_out`, `::test_processes_get_loopback_and_passwords_only_in_the_gateway_environment` (decided 2026-12-01)*
- **FR-16.5** The session MUST deploy the plan's addons and the test bridge
  into the add-on folder of FR-16.2 with the same validation as FR-9.1 and
  never into the real client. After a change to an addon's Lua or XML content
  it MUST reload the interface; it MUST restart the page only when a TOC or
  the list of files changed.
  *PARTIAL (live: session `1870879b8c96` staged RaidLedger and the bridge): `browser_client.stage_addon`; each session starts fresh, so the reload after a change is not used yet (wotlk-client's `ReloadUI` is built, not verified live) (decided 2026-12-01)*
- **FR-16.6** The browser backend MUST run the same plans as the real client
  and judge them the same way (FR-6.3, FR-6.5, FR-6.10): steps as the fixed
  Lua templates of FR-6.8 through the client's automation interface,
  `hardware_click` as a real mouse click on the frame through the client's
  input path, the bridge suite and its versioned report, and the same checks. A
  plan element the backend cannot perform yet MUST be refused before the run
  with `infrastructure_error` naming it, never skipped.
  *PARTIAL (live: session `1870879b8c96`, 2026-12-01, wotlk-client `4e603e9`, `examples/RaidLedger-window-acceptance.json` passed headless: slash, paste, click, wait and screenshot steps, bridge v3 report, 8 independent checks): `browser_session.unsupported` (refuses peers and the SDK observer), `browser_hardware_click`; the `master_loot`, `raid_lead` and `boe_loot` fixtures and the `peer_*` steps run through a browser `loot_scenario.FixtureClient` (Lua via the page, the corpse opened by Lua `InteractUnit` or a real right click); live: session `14760d04920b` (2026-12-01, wotlk-client `dcd76e0`) passed `RaidLedger-acceptance.json` with `master_loot`, 20 of 20 checks; `::test_master_loot_runs_on_the_browser_with_its_own_client_and_bot`; `tests/test_browser_backend.py::test_unsupported_plan_parts_are_refused_before_any_process`. `hardware_click` live in session `4ec97d9f0f60` (a real click, OnClick counted); since wotlk-client `87bc42b` the client enforces Wow.exe's protected actions for `CalendarAddEvent`, `SetRaidSubgroup` and `SwapRaidSubgroup` (add-on code only in a real click or key press, or out of combat; taint approximated by the Lua call stack), and `RaidLedger-calendar-acceptance.json` passed with it (run `6cec7774860b`, 16 of 16); wotlk-client `52461f6` extends the check to the other `CanPerformAction` functions it implements (macros, bindings, action bar, pet and spell targeting, auto-equip, autorun and jump), except `AttackTarget`, `StartAttack` and `EquipCursorItem`; spell casting is protected by Wow.exe's Lua VM and is not checked; with `52461f6` all 31 example plans ran live one after another on 2026-12-01: 30 passed, and `RaidWishlist-won-again-acceptance.json` (run `5340b29bd823`) ended as `infrastructure_error` before the client acted (the fixture's handshake rename, FR-10.1); `roll` live in run `6dfbd238c8bd` (`RaidLedger-acceptance.json`, 20 of 20; 14 plans use it) (decided 2026-12-01)*
- **FR-16.7** The session MUST save as evidence in `.forge-runs/` the result
  JSON, an end screenshot, the `screenshot` step images and the client's Lua
  errors, and the result MUST name the backend (`browser`) and the
  `wotlk-client` commit. The client's Lua errors, UI messages and loot
  packets in a result MUST be only those of that plan: in a batch
  (FR-16.19) the client's logs keep running across `ReloadUI`, so what they
  held before the plan's reload is left out, and an earlier plan's error
  never judges a later one (FR-16.8).
  *IMPLEMENTED (live: session `1870879b8c96`, 2026-12-01, wotlk-client `4e603e9`, `examples/RaidLedger-window-acceptance.json` passed headless: result JSON, end screenshot, three step screenshots, client errors): `browser_session._evidence` (decided 2026-12-01).
  Per-plan logs (live: batch `329c78bcb99b`/`eaa85cf0f376`, 2026-12-02, RaidLedger and RaidLedger-peer passed; 9 loot packets each, seq 322-600 and 769-1037, no overlap): `test_browser_batch.py::test_each_plan_sees_only_its_own_client_logs` (found 2026-12-02: a batch's loot packets were cumulative)*
- **FR-16.8** A call to an API that the browser client lacks MUST raise a Lua
  error naming the function (`<name> is not implemented in wotlk-client`), not
  do nothing. A run whose owned errors include such an error MUST end as
  `infrastructure_error` naming the functions, because it says nothing about
  the addon.
  *PARTIAL (live 2026-12-01, wotlk-client `1684585`, manual check: `CalendarNewEvent` and `Frame:IsDragging` raised the named error; the calendar has been built since wotlk-client `ff0624f`, live in run `585eddf22fb6`: `RaidLedger-calendar-acceptance.json` with PR #89's date passed 16/16. Holidays, raid lockouts and resets, guild events and editing events are not built and still raise the named error): wotlk-client `src/client/ClientApi.ts` (functions and widget methods; its 124 placeholder functions raise for a third-party add-on's own calls since wotlk-client `519d816` (live: session `612d3c45d4c1` passed with the guard in place, no client errors); calls through XML script handlers or Blizzard functions still reach the quiet placeholder); `tests/test_browser_backend.py::test_a_missing_client_api_is_an_infrastructure_error`. A plan run ending on such an error not seen live yet*
- **FR-16.9** The session MUST end the Chromium, web server and gateway
  processes it started, also on failure and on Ctrl+C, and MUST NOT end any
  process it did not start.
  *PARTIAL (live: session `1870879b8c96`, 2026-12-01, wotlk-client `4e603e9`, `examples/RaidLedger-window-acceptance.json` passed headless; also after three failed starts, each ended only its own processes): `BrowserClient.close`. Ctrl+C not tried (decided 2026-12-01)*
- **FR-16.10** A two-player plan (`member`) MUST run its second client as a
  second page with the `member` vault credentials, and its own SavedVariables.
  Sessions run one at a time (decided 2026-12-01): all plans share the vault's
  `main` and `member` accounts, and a realm lets an account log in only once.
  Each session still gets its own ports, profile and folders.
  *IMPLEMENTED (live: session `4ec97d9f0f60`, 2026-12-01, `RaidLedger-calendar-acceptance.json`: Test and Raidmember on two pages, the member limited to RaidWishlist, each judged against its own report): second page per member; `tests/test_browser_backend.py::test_member_plans_use_a_second_page_and_its_addon_list`. Running sessions in parallel would need a pool of test accounts; not wanted (decided 2026-12-01)*
- **FR-16.11** `forge browser setup` MUST, without `--approve-local-setup`,
  only report what it would do. With approval it MUST check Node (and
  install it only with `--install-prereqs`), install the `wotlk-client`
  dependencies from its lock file, install the pinned Chromium build, check
  that `CLIENT_DIR` holds a 3.3.5a client with the plan locales, and check
  that the realm answers. It MUST NOT write client files, passwords or the
  gateway `.env` into Git.
  *IMPLEMENTED (live 2026-12-01: cloned, npm ci, tables from the realm source and the test copy, Chromium 1248, checks): `browser_setup.setup`; `tests/test_browser_backend.py::test_setup_only_previews_without_approval`, `::test_setup_refuses_a_checkout_with_local_changes` (decided 2026-12-01)*
- **FR-16.12** The browser backend MUST be the only live acceptance: `agent
  session`, `agent run-plan`, `forge_run_plan` and `forge release` (FR-15.2)
  run plans on it, and Forge MUST NOT start the official client for a test.
  A plan that hits a wotlk-client gap ends as `infrastructure_error` and so
  blocks a release until the gap is filled in wotlk-client.
  *PARTIAL (decided 2026-12-01, replacing the same day's "a browser pass does
  not count"): `release.release` refuses another backend; `agent_workflow.run_plan`
  hands a browser config to `browser_session`; `tests/test_browser_backend.py::test_release_runs_only_on_the_browser_backend`,
  `::test_run_plan_uses_the_browser_backend`. No release run on it yet*
- **FR-16.13** The browser backend MUST log into Forge's own local realm
  (`[realm]` in `forge.local.toml`, FR-11.1), with the same test accounts and
  fixtures as the real client, and MUST read the client files of the marked
  test copy (`[client] wow_dir`, SECURITY.md SC-006).
  *IMPLEMENTED (live: session `1870879b8c96`, 2026-12-01, wotlk-client `4e603e9`, `examples/RaidLedger-window-acceptance.json` passed headless, Forge's realm on 3724/8085, the marked test copy's files) (decided 2026-12-01)*
- **FR-16.14** A live session MUST end within its time limit, counted from the
  start of the browser client: 240 s plus the plan's total `wait` seconds (at
  most 420 s, FR-5.3), plus 45 s for each `boss_kill`, `boss_target` and
  `chest_open` step and each `quest_add` (FR-10.19; ASSUMPTION until measured
  live), and 225 s for each `shard_kill`, which may kill its boss five times.
  The `boss_fight` fixture (FR-10.8) adds 60 s and each `forge_boss` step 30 s;
  the `icc25_instance` fixture adds 120 s, each `instance_boss_kill` step 60 s
  (FR-10.23) and each `instance_shard_kill` step 240 s (FR-10.25; ASSUMPTION:
  ten kills without a shard may reach the time limit before the step ends as
  `no_shard`). A plan with the `lord_marrowgar` fixture gets 600 s;
  its own allowance is `TO BE DECIDED` after one measured browser run. A
  watchdog MUST then end every process the session started (FR-16.9) and the
  session MUST return `infrastructure_error` with the stage that was running
  and `session time limit (N s) exceeded`, never `passed` or `failed` and
  never the follow-on error of a killed process (NFR-1.5). The waits that
  have their own timeouts keep them; the watchdog is the backstop.
  *IMPLEMENTED (2026-12-01): `browser_session.session_limit`, `_Watchdog`;
  `test_browser_backend.py::test_session_time_limit_follows_the_plan`, `::test_a_hung_session_ends_at_its_time_limit_with_the_running_stage`. Not triggered live. Decided 2026-12-01 by the owner, after a
  debate between Claude Opus and Fable; replaces the removed FR-7.7*
- **FR-16.15** An approved session's result MUST hold `timings`: the seconds
  each stage took (`static`, `offline`, `client`, `deploy`, `login`,
  `fixture`, `steps`, `suite`, `logout`, as far as the session got) and
  `total`, and every step in the step log MUST carry its own `seconds`, so a
  slow live run shows where its time went. Timings are evidence; they never
  decide the outcome.
  *IMPLEMENTED (live: sessions `4585d964245f`, `574e0909d36c`, `0540970fded8`,
  `76d33088410b`, 2026-12-02): `browser_session._Watchdog.timings`,
  `plan_steps.run_steps` (`seconds`);
  `test_browser_backend.py::test_a_session_reports_how_long_each_stage_and_step_took`.
  Decided 2026-12-02 by the owner ("can we fasten up the
  live tests?"): the results had no timings, so the cost of client start,
  login and fixtures was unknown*
- **FR-16.16** Before a live session, the offline gate (FR-6.3) MAY reuse
  an earlier passing `forge spec` result instead of running the specs again,
  but only when a SHA-256 fingerprint of everything that can change the
  result is the same: every file of the addon including its specs (not
  `.forge-runs/`), Forge's own package sources, the `wow/api` data, and the
  file list (path, size, change time) of the local 12340 decompilation. A
  failed result is never reused, and `forge spec` itself always runs. The
  session result names the addons whose gate was reused (`offline_cached`).
  The record is `.forge-runs/spec-cache/<Addon>.json` beside the addon.
  *IMPLEMENTED (live: the first session `4585d964245f` ran the specs in 30.4 s;
  the next three, `574e0909d36c`, `0540970fded8` and `76d33088410b`, reused
  them in 0.0 s, 2026-12-02): `spec_cache.py`,
  `agent_workflow._offline`;
  `test_spec_cache.py::test_a_passing_run_is_reused_only_for_identical_inputs`,
  `::test_a_failed_run_is_never_reused`, `::test_a_tampered_or_broken_record_is_ignored`.
  Decided 2026-12-02 by the owner (speed-ups for live tests): the gate ran
  RaidLedger's specs, about 25 s, before every session even when nothing had
  changed*
- **FR-16.17** A plan MAY wait for what the client shows instead of a fixed
  time: `wait_until` with `["frame", "<RegisteredFrame>", "<text>", seconds]`
  ends as soon as that registered frame is visible and its text contains the
  text, and `["chat", "<text>", seconds]` ends as soon as a chat line that
  arrived after the step started contains it. The client is asked about every
  0.25 s. When the text is not seen within the seconds (0-60), the step MUST
  fail as `not_seen`, never pass quietly. Its seconds count toward the 180 s
  step budget (FR-5.3). The text follows the check rules (one line, up to 120
  characters). The bridge counts every chat line it records (`chatTotal`), so
  a line that was already in its buffer before the step never ends it.
  *IMPLEMENTED (live 2026-12-02 on the browser backend: 13 roll plans,
  each roll seen after 2-4 s instead of a fixed 12 s, for example runs
  `fa98ae74286a`, `cece15ff332d`, `0dafd7ae9431`, tally `f0d59594ddc1`,
  chests `c71b519a55e9`): `scenario_plan._step`,
  `plan_steps._wait_until`, bridge `chatTotal`;
  `test_wait_until.py` (4 tests, the step's Lua run in Lua 5.1),
  `wow/ForgeTestBridge/tests/bridge.spec.lua` (chat count),
  `test_browser_backend.py::test_wait_until_runs_on_the_browser_backend`
  (found 2026-12-02: the browser backend's step list lacked `wait_until`,
  so the first live batch refused every plan before any client started).
  Decided 2026-12-02 by the owner (speed-ups for live tests): the plans'
  fixed waits add up to 1235 s, mostly waiting for roll
  timers and loot lines that often arrive much sooner*
- **FR-16.18** `forge agent affected [--since REF] [--covers ID ...]
  [--plans DIR]` MUST list the acceptance plans a change affects, each with
  its reasons, without starting anything. A plan is affected when, since
  `REF` (default: the nearest merge base with the local `main` or any
  remote's `main`), the plan file itself changed, a file of its addon or a
  companion changed (not its specs under `tests/`, its `README.md` or
  `LICENSE`, which never change what the client does), or anything on the
  live path changed
  (`src/addon_forge/`, `wow/ForgeTestBridge/`, `agent_scenarios/`), which
  affects every plan. `--covers` keeps only plans with a check that covers
  one of the named requirement IDs (FR-14.2). The list is advice for choosing
  live runs; it never marks a plan passed.
  *IMPLEMENTED (offline): `affected.py`, `forge agent affected`;
  `test_affected.py` (4 tests). Decided 2026-12-02 by the owner ("do all of
  them"): nothing said which plans a change touches*
- **FR-16.19** `forge agent session PLAN [PLAN ...]` MUST run several plans
  in one login: plans with the same character, the same `member`, and the
  same set of addons and companions (in any order) share one browser
  client, also when their
  `member_addons` differ (since 2026-12-11, issue #169). The first plan
  runs right after login; before each further plan
  the session stages its addons, sets the SavedVariables of the plan's
  addons and of the bridge to `nil` (so the reload saves them empty and
  each plan starts with no saved data, like a new client), on the member's
  page sets the plan's add-on selection with the client's own
  `EnableAddOn`/`DisableAddOn` (the plan's `member_addons`, or all its
  addons, and always the bridge; the reload saves it in the character's
  `AddOns.txt` and loads by it, Wow.exe 0x5F76A0, 0x5F91E0), calls
  `ReloadUI` on every page, and
  waits until the world interface is back and the new bridge has counted
  `PLAYER_LOGIN` (60 s, else
  `infrastructure_error` for that plan and the rest). After the reload the
  session asks the member's page `IsAddOnLoaded` for each of the plan's
  addons and records them (`member_loaded`); a member that loads another
  selection than the plan's ends that plan and the rest as
  `infrastructure_error`, so a plan is never judged on the wrong add-ons.
  So every plan starts
  with a fresh Lua state, a fresh bridge and its own fixture, steps, suite
  and judgement. Each plan keeps its own run ID, result file, run-log entry
  and timings (a `reload` stage instead of `client`, `deploy` and `login`).
  A failed plan does not stop the next; a dead client ends the rest as
  `infrastructure_error`. The batch's time limit is the sum of its plans'
  limits (FR-16.14). Static checks and offline specs still run for every
  plan before the client starts. One plan behaves exactly as before.
  *Different `member_addons` in one batch: IMPLEMENTED (live 2026-12-13,
  wotlk-client `3c9ab6b`, wow-addons `5bbc5f9`: `RaidWishlist-raider-beute`
  (member: RaidWishlist and RaidLedger) and `RaidLedger-calendar` (member:
  RaidWishlist) ran in one login, the second after a reload, and the member
  then had only RaidWishlist loaded; runs `0d54ec9ee030` (7/7) and
  `d3cec5cc4c7d` (16/16)): `browser_session._live`, `BrowserClient.select_addons`,
  `loaded_addons`; `test_browser_batch.py::test_two_player_plans_with_different_member_addons_share_one_login`,
  `::test_a_member_that_loads_the_wrong_addons_ends_the_batch`,
  `::test_plans_with_the_same_addons_in_another_order_share_one_login`*
  *IMPLEMENTED (live 2026-12-02: 13 plans in three batches, all passed,
  9 min 5 s; each reload took 2.1-3.0 s instead of a 5-6 s login, runs
  `46ae8bbd6ba6` to `d52e22726c92` and `0dafd7ae9431` to `604b197627a3`):
  `browser_session.run_browser_batch`,
  `BrowserClient.reload_ui`, `forge agent session PLAN PLAN ...`;
  `test_browser_batch.py` (8 tests). The first live batch (2026-12-02, runs
  `9caa5b7b0523`, `f936f8eca8d8`) timed out after `ReloadUI`: the wait asked
  `IsLoggedIn`, which the browser client lacks. The second (runs
  `0a6f487a78a7`, `355c386bbd33`, `d493ee22186a`, `e4c79b51b0ad`) reloaded
  in 2.2-2.6 s, but plans 5-8 failed on RaidLedger history the earlier
  plans had saved: a reload keeps SavedVariables, a new client has none.
  Decided 2026-12-02 by the owner ("do
  all of them"): client start, login and logout cost about 9 s per plan*
- **FR-16.20** A plan's step and check strings MAY name its characters as
  `{character}` and `{member}`; Forge fills them in from the plan's
  `character` and `member` before it validates the plan, so the filled-in
  text obeys every limit. `{member}` in a plan without `member` is refused.
  Forge MAY run a plan as another character (a lane, FR-16.21); then
  `{character}` names that character. A plan whose steps or checks still
  write its character's name literally never runs as another character.
  `{bot}` names the first three letters of the fixture bot's name in the
  plan's lane: `Flo` in lane 1, `Faa`, `Fab`, ... in lanes 2 and up (the
  lane's bot prefix, FR-16.21); only a plan with `master_loot` may use it.
  Found 2026-12-02 (run `5e058a420ae6`): plans that wrote `Flo` failed in
  lane 2, where the bot is `Faa...`.
  *IMPLEMENTED (offline; the example plans write `{character}` and
  `{member}` since 2026-12-02, and each converted plan loads exactly as
  before): `scenario_plan._fill`, `load_plan(character=...)`,
  `literal_character`; `test_lanes.py::test_placeholders_name_the_plans_characters_and_obey_every_limit`.
  Decided 2026-12-02 by the owner ("do all of them"): the plans wrote
  "Test" 104 times, which tied every plan to one character*
- **FR-16.21** `forge agent session --lanes N PLAN ...` MUST run the plans
  on up to N browser clients at once, one per lane. Lane 1 is the plans'
  own character with the `main` credentials; lane k > 1 is the k-1st entry
  of `[browser] lanes` in `forge.local.toml` (`"slot:Character"`: a vault
  slot with its own test account, whose only character is that one). Only
  plans that can move (no `member`, no literal character name, FR-16.20)
  go to other lanes; the rest stay in lane 1. Since 2026-12-11 (issue #170)
  an entry MAY also name the lane's second player,
  `"slot:Character+slot:Member"` (the member slot is `lane<k>m`): a
  two-player plan then moves to such a lane too, as that lane's character
  and member, with that lane's member credentials, unless its steps or
  checks write its member's name literally instead of `{member}`. Plans are spread so the
  lanes' summed time limits stay even; each lane runs as one batch
  (FR-16.19). Each result names its lane; the results keep the order of
  the plans given. `--lanes` greater than the configured lanes plus one is
  refused before anything starts. The run log, the spec cache and the
  server-script install are safe for lanes running at once. Each run keeps
  its fixture log and its fixture and step screenshots in its own folder
  `.forge-runs/<run id>/`. In the open world, lane k > 1's fixture bot first
  moves to its own spot, 30 yards apart on a grid of six per row south of
  the Northshire start (`.go xyz`, ground height from the map), so the
  corpse a lane's client targets by name is never another lane's. Lane 1
  keeps the start spot. A lane's fixture clears, spawns and removes only
  creatures on its own spot (within 10 yards of its bot), never another
  lane's: the harness's `SpawnKillLootable` first deletes every creature of
  that kind within 100 yards, which took lane 1's live corpse when lane 2
  spawned its own (found 2026-12-02, runs `ebadf19d6be3` and
  `35ebc11f10a1`: the master-loot award got no answer from the server;
  fixed and verified live the same day: `pass-award` in lane 1 and `pass`
  in lane 2 at once both passed, runs `9a9d54bfdb32` and `9653c1d42b02`,
  each deleting only its own spawn; `lane_spawn_test.go`).
  Lane k > 1's fixture bots are named from their own
  prefix (`F` and two letters: `Faaot`, `Fabot`, ...; lane 1 keeps
  `FLoot`), because the harness names a bot from its prefix and the clock,
  which two lanes share when they start together (run `4edaeaadbe54`:
  duplicate account).
  *IMPLEMENTED (live 2026-12-02: 13 plans on two lanes, Test and Laneaa,
  all passed in 4 min 58 s instead of 9 min 5 s in one lane, runs
  `14587ac5661b` to `6d452658cb52`; four lanes on the owner's PC, 32 GB
  and 12 threads, took 4 min 21 s but two logins timed out after 45 s and
  fixtures took 54-80 s instead of 13-23 s, so 9 of 13 passed, runs
  `385243a688d6` to `6aa4a2272612`: two lanes is the useful limit there):
  `browser_session.run_browser_lanes`,
  `config._lanes`, vault slots `lane2`-`lane40` (FR-16.22); `test_lanes.py`
  (5 more tests). The first live run on two lanes (2026-12-02, 5 min 21 s
  for 13 plans instead of 9 min 5 s) passed 11 plans; two failed in the
  fixture (runs `71d498015e64`, `bed0b0854796`): both lanes wrote one
  `loot-fixture.log`, and both killed their creature at the same spot. Decided 2026-12-02 by the owner ("do all of them"):
  plans ran one after another although the realm and the machine can run
  two clients*
- **FR-16.22** `forge local-realm create-lanes --count N` MUST give lanes 2
  to N+1 each its own test account and character, so every plan that can
  move could run as its own player (up to 39 extra lanes, slots `lane2` to
  `lane40`). Lane k gets account `FORGELANE<k>` and a character whose name
  follows from k (`Lane` and two letters: lane 2 is `Laneaa`, lane 3
  `Laneab`). It MUST create only the lanes whose vault slot is empty, in
  the same way as `create-player` (FR-10.7: a new account, a generated
  password kept only in the vault, never an existing account changed), and
  MUST print the `[browser] lanes` line for `forge.local.toml`. How many
  lanes run at once is still `--lanes` (FR-16.21); a lane runs its plans
  one after another. With `--members` (since 2026-12-11, issue #170) each
  lane also gets a second player for two-player plans: account
  `FORGELANE<k>M` in vault slot `lane<k>m`, character `Lanem` and the same
  two letters (lane 2 `Lanemaa`), created the same way, and the printed
  line names it (`"lane2:Laneaa+lane2m:Lanemaa"`).
  *Members: IMPLEMENTED (live 2026-12-13, wotlk-client `3c9ab6b`, wow-addons
  `5bbc5f9`: `create-lanes --count 1 --members` created FORGELANE2M with
  Lanemaa and printed `"lane2:Laneaa+lane2m:Lanemaa"`; with that line,
  `--lanes 2` ran `RaidWishlist-raider-beute` in lane 2 as Laneaa with Lanemaa
  and `RaidLedger-calendar` in lane 1 as Test with Raidmember at the same time,
  both passed (runs `b2df913204fe` 7/7, `58529f735b10` 16/16); the try before,
  lane 2 passed (run `4963c2b0f1ed`) and lane 1 ended as `infrastructure_error`
  "the page did not answer in time" (run `23139d576ef3`), with four pages
  open at once): `local_account.create_lanes(members=True)`,
  `lane_member_character`, `config._lanes`, `browser_session.run_browser_lanes`;
  `test_lanes.py::test_two_player_plans_move_to_lanes_with_a_member_and_literal_ones_stay`,
  `::test_lane_entries_may_name_a_member`, `::test_create_lanes_with_members_adds_a_second_player_per_lane`*
  *IMPLEMENTED (live: lane 2, FORGELANE2 with Laneaa, created 2026-12-02
  and used in the two-lane runs of FR-16.21): `local_account.create_lanes`, `lane_character`,
  vault `LANE_SLOTS`; `test_lanes.py::test_there_are_slots_for_39_extra_lanes_with_names_that_follow_from_the_lane`,
  `::test_create_lanes_creates_only_the_missing_lanes_and_names_the_config_line`,
  `::test_the_cli_creates_lanes_and_prints_the_config_line`. Decided 2026-12-02 by the owner ("leg den zweiten
  Test-Account an ... so, dass jeder Test als eigener User laufen
  könnte")*
- **FR-16.23** After the last plan of a session or batch has been judged and
  its evidence taken, the session MUST end its clients without `Logout()` and
  without waiting for the client's 20 s logout timer: it closes the browser
  client's processes (FR-16.9), which drops the realm connections. The next
  session logs the same accounts in over the old session. A login the realm
  refuses MUST end that session as `infrastructure_error` naming the client's
  login message (for example `LOGIN_ALREADYONLINE`), never `passed`. Nothing
  later reads the SavedVariables a logout would write: each session has its
  own WTF folder (FR-16.3, FR-16.5).
  *IMPLEMENTED (live 2026-12-08, wotlk-client `3c9ab6b`, with PR #165's loot
  bosses merged locally: `RaidWishlist-two-player` and right after it, with the
  same accounts, `RaidWishlist-raider-beute` passed, runs `b0cfb1ba95fa`
  (19/19) and `14d06a554011` (7/7); the second logged in over the first in
  8.0 s, and `logout` took 1.2 and 1.1 s instead of 21.8 and 21.1 s (runs
  `071cf616dc55`, `fc2373aa0406`); the second plan's total fell from 52.9 to
  32.1 s): `browser_session._live`, `BrowserClient._login_message`;
  `test_browser_backend.py::test_a_full_run_judges_the_bridge_report_and_ends_without_logout`,
  `::test_a_refused_login_names_the_clients_message`,
  `test_browser_batch.py::test_plans_with_the_same_login_share_one_client_and_reload_between_them`.
  A refused login is checked offline only. Issue #166, decided 2026-12-08 by
  the owner ("it should work to just log over the active session")*


### 17. Easy start (`forge`, `forge test`)

Decided 2026-12-01: the owner's friend changed RaidLedger in PR #87 without
knowing what Forge can do or which tests to run. A new user must find the
commands and test an addon without reading the specs.

- **FR-17.1** `forge` without a command MUST print, on one screen, the main
  commands, the addons it finds and whether live testing is set up, and point
  to `docs/getting-started.md`.
  *IMPLEMENTED (2026-12-01): `workbench.overview`;
  `test_workbench.py::test_forge_alone_explains_what_it_does_and_what_is_set_up`*
- **FR-17.2** `forge test` MUST list the addons under `examples/` and
  `projects/` with their spec files and live plans. `forge test <Addon>` MUST
  run the static check and, when it passes, the offline specs, print a short
  summary that names each failure, and list the addon's live plans. Every
  command that takes an addon (`test`, `check`, `spec`, `release`) MUST accept
  its name as well as its folder, and an unknown name MUST list the known ones.
  *IMPLEMENTED (2026-12-01): `workbench.test_addon`, `resolve_addon`;
  `test_workbench.py::test_forge_test_lists_addons_and_tests_one_by_name`,
  `::test_a_failing_addon_says_what_failed`, `::test_check_and_spec_take_an_addon_name_too`*
- **FR-17.3** `forge test <Addon> --live` MUST run the addon's live plans
  (FR-15.2) only with `--approve-fixtures`, and otherwise say that the plans
  need that approval; `--plan` picks plans by name, `--affected` the plans a
  change touches (FR-17.10). How they run: FR-17.8
  (until 2026-12-02 one at a time, stopping at the first
  `infrastructure_error`).
  *IMPLEMENTED (2026-12-01): `workbench.run_live`;
  `test_workbench.py::test_live_plans_run_only_with_approval_one_at_a_time`.
  Not run live yet; it calls the same `run_session` as `agent session`*
- **FR-17.4** Every command MUST use `forge.local.toml` (written by
  `local-realm setup`) when it exists and no `--config` is given, else
  `forge.toml`.
  *IMPLEMENTED (2026-12-01): `workbench.default_config`;
  `test_workbench.py::test_the_local_config_is_the_default_when_it_exists`*
- **FR-17.5** The MCP server MUST offer `forge_test`, the same one-step test
  as FR-17.2 without the live part.
  *IMPLEMENTED (2026-12-01): `mcp_server.Forge.forge_test`;
  `test_workbench.py::test_mcp_offers_the_same_one_step_test`*
- **FR-17.6** `docs/getting-started.md` MUST take a new user from a fresh
  checkout through installing, testing an addon, writing a spec, the one-time
  live setup, live tests and a release, and the README MUST start with it.
  *IMPLEMENTED (2026-12-01): `docs/getting-started.md` (its spec example ran
  offline); the live-setup steps were not walked on a fresh machine*
- **FR-17.7** One command, `forge setup`, MUST set up everything live tests
  need, with no further manual step: the realm, the test copy of the client,
  the `main` and `member` test players, the lane players (FR-16.22), the
  browser client (FR-16) and every line of `forge.local.toml`. The only input
  is the folder of the user's 3.3.5a client, which it finds itself when it
  can. It previews without `--approve-local-setup` (SC-001), resumes after an
  interruption without redoing finished steps, and ends with the `forge doctor`
  check and one live plan.
  How (2026-12-02):
  - **Finding the client:** `--wow` names the client; without it, setup looks
    in each drive's root, `Games` and `Program Files` folders for a folder whose
    `Wow.exe` carries a file version starting with 3.3.5 (read from its
    version resource; the build number is not checked, decided 2026-12-02),
    and refuses when it finds none or more than one (it lists them).
    A Forge test copy (marked) is never a source.
    When `forge.local.toml` already names a marked test copy, setup uses it
    and needs no source client (an adopted copy has none); the locale is the
    configured `[browser] locale` when set (found live 2026-12-02).
  - **Defaults:** the test copy goes to `<client>-Forge-Test` beside the
    client, the realm to `azerothcore-wotlk` beside the Forge checkout, and the
    locale is the one the client's `Data` folder holds (deDE or enGB, the
    locales wotlk-client runs).
  - **Steps, each skipped when already done:** realm and test copy
    (`local-realm setup`, the ready-built images); waiting until the realm
    answers on 127.0.0.1; the `main` (`FORGETEST`/`Test`) and `member`
    (`FORGEMEMBER`/`Raidmember`) players; one lane player (FR-16.22); the
    browser client (`browser setup`); the client's font sizes (FR-3.6, a
    failure there only warns); and the lines `[client] automation_backend`,
    `[browser] client_dir`, `locale` and `lanes` written into
    `forge.local.toml`.
  - **Node:** when Node is missing, setup asks once whether winget may install
    it (`--install-prereqs` answers yes ahead).
  - **Check:** the `forge doctor` checks and the live plan
    `examples/forge-example-scenario.json`. With `--approve-local-setup` the
    human approves that one plan too (SC-001).
  - **Timing:** setup prints the time of each step and the total, the
    measure for NFR-1.14.
  *PARTIAL (live on the owner's already set-up PC, 2026-12-02: every step
  found done, font sizes recorded, check plan passed, run `c3c703c41223`, 14 s;
  a fresh PC not run yet): `forge_setup.run`, `forge_setup.find_clients`,
  `forge_setup.set_toml`; `test_forge_setup.py`. Not yet run on a fresh PC:
  FR-17.6 and NFR-1.14 stay open until it is. Decided 2026-12-02 ("die
  Einrichtung fuer die Live-Tests sollte innerhalb von Minuten gehen ohne
  manuellen Aufwand"); decisions OQ-14 to OQ-16*
- **FR-17.8** `forge test <Addon> --live` MUST run the plans as batches over
  the configured lanes (FR-16.19, FR-16.21), like `agent session --lanes`.
  `--lanes N` picks the number; without it Forge uses two lanes when
  `[browser] lanes` names one, else one (two is the useful limit measured on
  the owner's PC, playbook). A failed shared client ends only its own batch;
  the other lanes run on.
  *IMPLEMENTED (offline, 2026-12-02): `workbench.run_live`;
  `test_workbench.py::test_live_plans_run_only_with_approval_as_batches_over_lanes`.
  Not run live through `forge test` yet; it calls the same `run_browser_lanes`
  as `agent session --lanes` (FR-16.21, live)*
- **FR-17.10** `forge test <Addon> --live --affected [--since REF]
  --approve-fixtures` MUST run exactly the addon's plans that `forge agent
  affected` (FR-16.18) lists for the change since `REF` (default as there): of
  the plans in the addon's plan folders (FR-14.7) that name the addon as
  `addon` or as a companion (a member add-on is always one of those), the ones
  whose plan file, addon or companion files changed, or Forge's live path when
  the addon lives in Forge's repository. They run as batches over lanes
  (FR-17.8). The output MUST name each plan that runs with its reasons, and
  each plan left out and why. When no plan is affected, nothing starts and it
  says so. Without approval it names the plans that would run. An unknown
  `REF`, an addon outside a git checkout, and `--since` without `--affected`
  or `--affected` without `--live` MUST fail. `forge release` still runs
  every plan (FR-15.2).
  *IMPLEMENTED (2026-12-08, offline): `workbench.plans_using`,
  `affected_plans`, `print_affected`, `run_live(plans=...)`, `cli.py`
  (`--affected`, `--since`); `test_live_affected.py` (6 tests). Tried without
  approval in `wow-addons` (nothing started): since the last commit, which
  changed `RaidLedger.lua`, all 37 plans that load RaidLedger were listed,
  because the check works per file. Issue #177, from the brainstorm of
  2026-12-07 (owner: "genau"): after a fix the related plans were picked by
  hand*
- **FR-17.9** `forge setup` (FR-17.7) and live tests on the browser backend
  MUST work on Linux (any distribution with glibc; Nix not required), as on
  Windows:
  - **Vault:** test passwords go to the Secret Service (or KWallet);
    plaintext keyrings are refused (SC-011, as FR-11.11 decided).
    *IMPLEMENTED (offline, 2026-12-02): `vault._vault`;
    `test_vault.py::test_vault_refuses_plaintext_backends_on_linux`; not run
    on a Linux desktop yet*
  - **Docker:** the user's own rootless Docker socket counts as local; every
    port stays bound to 127.0.0.1 (SC-012). Under rootless Docker the realm's
    services run as container root, written to Forge's marked compose
    override blocks. The code for both points came from the branch
    `linux-rootless-realm` (PR #14).
    *IMPLEMENTED (offline, 2026-12-02): `local_realm.local_rootless_socket`,
    `local_realm.run_as_container_root`;
    `test_local_realm.py::test_rootless_socket_of_this_user_counts_as_local`,
    `::test_rootless_docker_runs_the_realm_services_as_container_root`; not run
    on Linux yet*
  - **Node:** a system Node >= 22.18 is used as it is. Otherwise setup
    downloads the official Node tarball of a version pinned in Forge's code
    (`linux-x64` or `linux-arm64`) from nodejs.org into `.forge-tools/node`,
    checks it against a SHA-256 recorded in Forge's code and refuses on a
    mismatch, and puts it first on the path only for wotlk-client's commands.
    It downloads only with `--install-prereqs` or after asking once (SC-017).
    No sudo, nothing installed system-wide. Where the tarball cannot run
    (musl, NixOS), setup says so and asks the user to install Node >= 22.18
    themselves. Changing the pinned version is an explicit commit.
    *IMPLEMENTED (offline, 2026-12-02): `node_runtime.install` (Node 22.23.5;
    the real linux-x64 tarball matched the recorded hash and passed the
    archive checks); `test_node_runtime.py`; not run on Linux yet*
  - **Chromium libraries:** setup never runs `playwright install-deps`
    (sudo). After installing Chromium it checks its system libraries with
    `ldd`; when some are missing it stops, names them and prints the one
    command for the distribution (`/etc/os-release`: Debian/Ubuntu, Fedora,
    Arch; others get the list) for the user to run. This is the one manual
    step on Linux that FR-17.7 allows.
    *IMPLEMENTED (offline, 2026-12-02): `browser_setup.missing_libraries`,
    `browser_setup.install_hint`; `test_browser_backend.py::test_missing_chromium_libraries_stop_setup_with_the_distro_command`;
    not run on Linux yet*
  - **Finding the client:** without `--wow`, setup looks in the home folder,
    its `Games` folder and `/opt`.
    *IMPLEMENTED (offline, 2026-12-02): `forge_setup.search_roots`;
    `test_forge_setup.py::test_on_linux_setup_searches_home_games_and_opt`*
  Windows keeps winget for Node for now; the pinned download is meant to
  become the single path on every system once macOS follows (NFR-1.13).
  *PARTIAL (offline, 2026-12-02: all five points built, PRs #145 to #149; not run
  on Linux yet). Decided 2026-12-02 (issue #142; user: plan Linux support; Node path
  worked out with Fable, "wir koennen nicht davon ausgehen das jeder nix
  nutzt"). Risk: the pinned Node gets no security updates by itself; a
  version bump is needed for each relevant Node release*

## Non-Functional Requirements

- **NFR-1.1** Addons MUST target WoW 3.3.5a build 12340: Lua 5.1 and
  `## Interface: 30300`. *IMPLEMENTED: FR-2.1, FR-2.3*
- **NFR-1.2** Static checks and offline specs MUST run on any OS with
  Python >= 3.11 and no system Lua (Lua 5.1 is embedded through lupa).
  *IMPLEMENTED: `pyproject.toml`; `.github/workflows/python.yml` (Ubuntu and
  Windows)*
- **NFR-1.3** Live acceptance MUST run on the browser backend (FR-16,
  NFR-1.13), without the official client and without the user's desktop.
  *PARTIAL: decided 2026-12-01, replacing "native Windows with the
  WoWControlSDK, and Linux with a headless Wine client"; Windows live, Linux
  and macOS not run (NFR-1.13)*
- **NFR-1.4** An offline run that exceeds its instruction budget or memory
  cap (limits: SECURITY.md SC-008) MUST fail instead of hanging. *IMPLEMENTED: `test_offline.py::test_sandbox_blocks_host_access_and_infinite_loops`*
- **NFR-1.5** Every unclear live outcome MUST fail closed as `failed` or
  `infrastructure_error`, never `passed`. *IMPLEMENTED: FR-6.5, FR-6.6*
- **NFR-1.6** A live session MUST end within its time limit (FR-16.14).
  Steps MAY wait at most 180 s in total (FR-5.3).
  *IMPLEMENTED (2026-12-01): FR-5.3, FR-16.14. Before: "MUST NOT use the
  human's desktop for more than 10 minutes", written for the removed real
  client (FR-7.7)*
- **NFR-1.7** No speed target. The README's "milliseconds" and "sub-second"
  claims MUST be removed.
  *IMPLEMENTED: decided 2026-10-20; claims removed from `README.md` in
  `10e85c3`*
- **NFR-1.8** The full test suite MUST pass on every commit to `main`.
  *IMPLEMENTED: `tests/`; user's git habit (verified in a clean worktree)*
- **NFR-1.9** Forge's checks and specs MUST keep addons working in German
  (deDE) and English (enUS) clients (FR-4.12).
  *IMPLEMENTED offline (2026-12-01): every spec runs in both worlds (FR-4.12).
  Live: deDE is the browser backend's locale on the owner's machine; enUS was
  verified live only on the removed Linux client (PR #14)*
- **NFR-1.10** Each addon MAY choose its own look. Forge enforces only
  readability: no overlapping or overflowing UI, full 25-raider data, and long
  German names that fit.
  *PARTIAL: decided 2026-10-20; FR-4.7, FR-4.8, FR-2.11. Rules: `DESIGN.md`
  (Do's and Don'ts)*
- **NFR-1.11** Setup MUST work for a few friends on their own PCs, not only
  the owner's machines: no hard-coded paths, and guides that start from a
  fresh checkout. The guides (`README.md` and `docs/*.md`; the agent
  playbook's run history may name the owner's folders when it says so) name
  no folder of the owner's machines; example paths are neutral
  (`C:\Games\WoW`). Each step of `docs/getting-started.md` says what it needs
  before it starts. On a fresh checkout without any configuration, `forge`,
  `forge test`, `forge new`, `forge doctor` and the `forge setup` preview
  work, and `forge setup` writes `forge.local.toml`. Commands the guide shows
  name only addons a fresh checkout has (`ForgeExample`, or `MyAddon` after
  `forge new`).
  *PARTIAL: decided 2026-10-20; issue #53. Walked on 2026-12-03 in a fresh
  clone on the owner's PC (steps 1-4 and the setup preview, no live setup):
  `tests/test_docs.py`, `test_workbench.py::test_doctor_and_setup_work_on_a_fresh_checkout`.
  Not yet walked on a friend's machine or a clean Windows user account*
- **NFR-1.12** The local realm MUST be built from pinned AzerothCore image
  versions and a pinned mod-ale build, so every user gets the same server.
  Updating a pin MUST be an explicit change. The pins are the versions of the
  owner's working realm (2026-12-02): AzerothCore commit `ac4be30f`, mod-ale
  commit `84b85cc5` built on Lua 5.1, and the `mysql:8.4` image by digest.
  `local-realm setup` clones both at those commits (and refuses a checkout at
  another one), and writes them into the realm's compose override;
  `local-realm start --approve-local-setup` adds the override to an existing
  realm.
  *IMPLEMENTED (offline; a fresh setup was not run live): `local_realm.py`
  (`AZEROTHCORE_COMMIT`, `MOD_ALE_COMMIT`, `DATABASE_IMAGE`);
  `test_local_realm.py::test_setup_clones_both_repositories_at_their_pins`,
  `::test_a_checkout_at_another_commit_is_refused_not_moved`,
  `::test_pin_override_adds_database_digest_lua51_and_ale`,
  `::test_compose_refuses_a_registry_image_without_a_digest`; decided
  2026-10-21 (ARCHITECTURE.md AQ-2)*

- **NFR-1.13** The browser backend (FR-16) MUST run headless on Windows,
  Linux and macOS with no `Wow.exe`, using only the user's installed 3.3.5a
  client files, Node and a pinned Chromium.
  *PARTIAL: decided 2026-12-01; Windows live (session `1870879b8c96`);
  Linux and macOS never run*

- **NFR-1.14** On a PC that already has the 3.3.5a client, `forge setup`
  (FR-17.7) MUST finish within 15 minutes, when Docker Desktop and Python
  are installed; downloads count.
  *NOT IMPLEMENTED: decided 2026-12-02. ASSUMPTION: compiling AzerothCore with
  mod-ale (`local_realm.setup`, `docker compose build`) takes most of today's
  setup time; not measured. Limit decided 2026-12-02 (OQ-16)*

## Open Questions

Answered on 2026-12-02 (FR-17.7, NFR-1.14):

- **OQ-14** Answered 2026-12-02: GitHub builds it. Addon Forge's CI builds
  the realm server at the NFR-1.12 pins and publishes it on GitHub's image
  registry (ghcr.io); `forge setup` only downloads it, pinned by digest.
  No AzerothCore fork: the CI fetches upstream AzerothCore and mod-ale at
  their pins and applies Forge's build-argument patch (answered 2026-12-02).
- **OQ-15** Answered 2026-12-02: the realm (ready-built, OQ-14) and the Go
  fixtures run in Docker, so no one installs Go; the browser client stays on
  the PC, where it is fast enough for two lanes, and `forge setup` installs a
  missing Node with winget after one question. A PC needs only Docker
  Desktop, Python and the user's 3.3.5a client. Measured the same day with wotlk-client
  in a local Playwright 1.64.1 container on the realm's Docker network
  (Chromium without a GPU, so WebGL runs on the CPU; Chromium's own sandbox
  off, the container is the boundary): `RaidLedger-window` passed in 52.7 s
  against 22.6 s on the host (runs `9e1045508f60`, `7ddaa7c0a8ad`; login 14.3
  against 8.8 s, steps 20.5 against 8.2 s). `RaidLedger` (`master_loot`)
  failed twice in the container at the fixture's one-shot corpse targeting
  (runs `689e079a4f93`, `67aa4cf2dbf2`) and passed on the host in 69.7 s
  (`e979ce4c68ad`). The client files and the tables generated from
  `Wow.exe` stay local; no image with them may be published (SC-018).
- **OQ-16** Answered 2026-12-02: at most 15 minutes (NFR-1.14).

OQ-12 and OQ-13 were answered on 2026-12-01:

- **OQ-13** Answered: remove the real-client path (WoWControlSDK sessions,
  section 7, the SDK parts of sections 3, 6, 8, 9 and 11, and the Linux Wine
  client).

- **OQ-12** Answered: the browser backend logs into Forge's own realm
  (FR-16.13), not raid-guide's.

The first question pass (2026-10-20) answered OQ-1 to OQ-11:

- **OQ-1** Answered: statuses backed by recorded run IDs win.
  `docs/qa-workflow.md` is current; the README was fixed in step A7.
- **OQ-2** Answered: remove `agent capabilities` (FR-10.10).
- **OQ-3** Answered: keep Linux, now headless (FR-11.9 to FR-11.12, PR #14).
- **OQ-4** Answered: remove the cloud realm, the VM and the NixOS module; keep
  the dev shell and the package (FR-13.1 to FR-13.3, FR-11.7).
- **OQ-5** Answered: `<Name>-requirements.md` beside the plan (FR-14.1).
- **OQ-6** Answered: no speed target (NFR-1.7).
- **OQ-7** Answered: 10 minutes (FR-7.7, NFR-1.6).
- **OQ-8** Answered: fail when a requirement has no offline spec (FR-14.3).
- **OQ-9** Answered: a general boss fight with phases first; quests deferred
  (FR-10.8, FR-10.12).
- **OQ-10** Answered: add `forge_session`, and let sessions close the test
  client (FR-12.5, FR-7.6).
- **OQ-11** Answered: yes (FR-10.11).
