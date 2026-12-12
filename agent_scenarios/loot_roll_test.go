package main

import (
	"encoding/binary"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"testing"
	"time"

	"github.com/azerothcore/AzerothGhost/client"
	"github.com/azerothcore/AzerothGhost/e2e/e2eharness"
)

// TestLootRollFixture designates the graphical character as master looter and
// leaves a real lootable corpse for the client to open.
func TestLootRollFixture(t *testing.T) {
	target, ready, release := os.Getenv("FORGE_TARGET_CHARACTER"), os.Getenv("FORGE_LOOT_READY"), os.Getenv("FORGE_LOOT_RELEASE")
	if !safeName.MatchString(target) || ready == "" || release == "" {
		t.Fatal("invalid loot fixture synchronization settings")
	}
	lane, _ := strconv.Atoi(os.Getenv("FORGE_LANE"))
	bots := e2eharness.NewScenario(t, e2eharness.ScenarioOpts{Prefix: lanePrefix(lane), Race: e2eharness.RaceHuman, Class: e2eharness.ClassWarrior, Level: 20, Count: 1})
	bot := bots[0]
	// A dead test character cannot loot (run of 2026-10-20: it had died to a
	// leftover fixture creature, and the plan failed at "loot did not open").
	// .revive leaves a living character as it is.
	revive := func() {
		bot.GM(t, ".revive "+target)
		if member := os.Getenv("FORGE_MEMBER_CHARACTER"); member != "" && safeName.MatchString(member) {
			bot.GM(t, ".revive "+member)
		}
	}
	revive()
	// FR-16.21: a lane other than the first kills its creature on its own spot, so the corpse its
	// client targets by name is never another lane's.
	{
		if x, y, moved := laneSpot(lane); moved {
			bot.GM(t, fmt.Sprintf(".go xyz %.1f %.1f", x, y))
			time.Sleep(2 * time.Second)
			t.Logf("lane %d: fixture spot %.1f %.1f", lane, x, y)
		}
	}
	// Start clean (FR-10.17): an earlier fixture may have left the character
	// in a raid or an instance (session 21c0ab606090: still in Icecrown
	// Citadel, and the party invite never arrived). Dissolve its group, then
	// bring it to the bot in the open world instead of going to it.
	bot.GM(t, ".group disband "+target)
	bot.GM(t, ".summon "+target)
	invite := func() {
		if err := bot.World.GroupInvite(target); err != nil {
			t.Fatalf("group invite: %v", err)
		}
	}
	invite()
	if err := writeStateAtomic(ready, map[string]any{"status": "invite_sent", "bot": bot.Name}); err != nil {
		t.Fatalf("could not publish invite readiness: %v", err)
	}
	// A summon across maps puts the client on a loading screen, which drops
	// the invite (session 9043864c3f2b): ask again until the character joins.
	for deadline, next := time.Now().Add(45*time.Second), time.Now().Add(8*time.Second); time.Now().Before(deadline); {
		if g := bot.GroupState(); g.InGroup && g.MemberCount >= 2 {
			break
		}
		if time.Now().After(next) {
			invite()
			next = time.Now().Add(8 * time.Second)
		}
		time.Sleep(200 * time.Millisecond)
	}
	group := bot.WaitGroupList(t, true, 2, 2*time.Second)
	if group.MemberCount < 2 {
		t.Fatal("graphical character did not join party")
	}
	// A two-player plan's second client: summoned next to the corpse-to-be (loot
	// is only distributed to members in range) and invited into the party.
	if member := os.Getenv("FORGE_MEMBER_CHARACTER"); member != "" {
		if !safeName.MatchString(member) || member == target {
			t.Fatal("invalid member character")
		}
		bot.GM(t, ".summon "+member)
		if err := bot.World.GroupInvite(member); err != nil {
			t.Fatalf("member group invite: %v", err)
		}
		if err := writeStateAtomic(ready, map[string]any{"status": "member_invite_sent", "bot": bot.Name}); err != nil {
			t.Fatalf("could not publish member invite readiness: %v", err)
		}
		group = bot.WaitGroupList(t, true, 3, 45*time.Second)
		if group.MemberCount < 3 {
			t.Fatal("member character did not join party")
		}
	}
	var master uint64
	for _, member := range group.Members {
		if member.Name == target {
			master = member.GUID
		}
	}
	if master == 0 {
		t.Fatal("graphical character GUID missing from group roster")
	}
	// FR-10.18: the items this fixture hands out are removed from the plan's
	// characters now (earlier runs' items) and again when it ends, so their bags
	// never fill up ("Inventar des Spielers ist voll", run 469df67414fe).
	characters := []uint64{master}
	if member := os.Getenv("FORGE_MEMBER_CHARACTER"); member != "" {
		for _, each := range group.Members {
			if each.Name == member {
				characters = append(characters, each.GUID)
			}
		}
	}
	sweepBags(t, bot, characters) // FR-10.20: earlier runs' loot, e.g. boss_loot's
	removeFixtureItems(t, bot, characters)
	t.Cleanup(func() { removeFixtureItems(t, bot, characters) })
	bot.SetLootMethod(t, client.LootMethodMasterLoot, master, e2eharness.LootThresholdUncommon)
	// The raid_group fixture (FR-10.24): the party becomes a raid. Characters below
	// level 10 cannot form one.
	if os.Getenv("FORGE_RAID_GROUP") == "1" {
		bot.GM(t, fmt.Sprintf(".character level %s %d", target, testLevel))
		if member := os.Getenv("FORGE_MEMBER_CHARACTER"); member != "" {
			bot.GM(t, fmt.Sprintf(".character level %s %d", member, testLevel))
		}
		if err := bot.World.SendPacketRaw(cmsgGroupRaidConvert, nil); err != nil {
			t.Fatalf("convert to raid: %v", err)
		}
		time.Sleep(time.Second)
	}
	// The raid_lead fixture: the graphical character leads the party, so it
	// can invite, convert to a raid and sort groups like a real raid lead.
	if os.Getenv("FORGE_LEAD_TO_TARGET") == "1" {
		// Characters below level 10 cannot form a raid. The test characters' level is
		// 80, as icc25_instance needs (owner decision 2026-12-08: more realistic).
		bot.GM(t, fmt.Sprintf(".character level %s %d", target, testLevel))
		if member := os.Getenv("FORGE_MEMBER_CHARACTER"); member != "" {
			bot.GM(t, fmt.Sprintf(".character level %s %d", member, testLevel))
		}
		if err := bot.World.GroupSetLeader(master); err != nil {
			t.Fatalf("hand party leadership: %v", err)
		}
		time.Sleep(time.Second)
	}
	// The boss_loot fixture (FR-10.19) kills nothing now: the plan's boss_kill,
	// boss_target and chest_open steps bring the loot one at a time.
	boss := os.Getenv("FORGE_LOOT_BOSS") == "1"
	// The boss_fight fixture (FR-10.8) starts its fight now; the plan's
	// forge_boss steps change the phases and kill the boss.
	var fight *bossFight
	if os.Getenv("FORGE_BOSS_FIGHT") == "1" {
		t.Cleanup(revive) // the boss may have hit the character, also when the plan fails
		fight = startBossFight(t, bot, target)
	}
	// The icc25_instance fixture (FR-10.23): a real Icecrown Citadel 25-player
	// instance; the plan's instance_boss_kill step kills its boss there.
	icc := os.Getenv("FORGE_ICC25") == "1"
	if icc {
		enterIcc25(t, bot, target, master, revive)
	}
	if boss || fight != nil || icc {
		if err := writeStateAtomic(ready, map[string]any{"status": "master_loot_ready", "item": 0, "corpse": 0, "names": []string{}}); err != nil {
			t.Fatalf("could not publish loot readiness: %v", err)
		}
		serveCommands(t, bot, release, revive, boss, fight, icc, master)
		return
	}
	creature, item := e2eharness.CreatureGroupLootFixture, e2eharness.ItemGroupLootFixture
	if os.Getenv("FORGE_LOOT_BOE") == "1" {
		creature, item = boeLootCreature, boeLootItem
		requireBoeLoot(t)
	}
	// FR-10.15: the plan's roll must land on the fixture item, so a corpse with
	// another uncommon or better drop (Crimson Templar also drops Essence of
	// Fire and cloth tokens) is removed and a new creature killed.
	var corpse uint64
	for attempt := 1; ; attempt++ {
		corpse = spawnKillOnOwnSpot(t, bot, creature, 45*time.Second)
		// Registered after spawnKillOnOwnSpot, so it runs before its spawn-row
		// cleanup (SQL delete, then an unconfirmed `.npc delete`).
		guid := corpse
		t.Cleanup(func() { removeLiveCorpse(t, bot, guid) })
		extra := corpseExtras(t, bot, corpse, item)
		if len(extra) == 0 {
			t.Logf("corpse 0x%X holds only item %d at or above the master-loot threshold (kill %d)", corpse, item, attempt)
			break
		}
		t.Logf("corpse 0x%X also holds %v at or above the master-loot threshold (kill %d)", corpse, extra, attempt)
		if attempt == maxFixtureKills {
			t.Fatalf("no corpse with only item %d after %d kills", item, maxFixtureKills)
		}
		removeLiveCorpse(t, bot, corpse)
	}
	// The creature spawns next to the level-10 test characters and can kill
	// one before .damage lands (RaidWishlist run 905688594b78, 2026-10-20).
	revive()
	names := corpseNames(t, creature, os.Getenv("FORGE_CLIENT_LOCALE"))
	if err := writeStateAtomic(ready, map[string]any{"status": "master_loot_ready", "item": item, "corpse": corpse, "names": names}); err != nil {
		t.Fatalf("could not publish loot readiness: %v", err)
	}
	serveCommands(t, bot, release, revive, false, nil, false, master)
}

// serveCommands runs the plan's bot actions while the plan runs: steps (rolls,
// waits, peer and boss actions) arrive as numbered command files, and each is
// answered with its result (and what the client needs) until the release.
func serveCommands(t *testing.T, bot *e2eharness.ScenarioBot, release string, revive func(), boss bool, fight *bossFight, icc bool, master uint64) {
	commands := os.Getenv("FORGE_LOOT_COMMANDS")
	// Boss steps spawn and kill (FR-10.19): the session's own limit (FR-16.14) ends it first.
	deadline := time.Now().Add(240 * time.Second)
	if boss || fight != nil || icc {
		deadline = time.Now().Add(560 * time.Second)
	}
	state := &bossState{living: map[uint32]uint64{}, target: os.Getenv("FORGE_TARGET_CHARACTER")}
	next := 1
	for time.Now().Before(deadline) {
		if _, err := os.Stat(release); err == nil {
			return
		}
		if commands != "" {
			path := filepath.Join(commands, fmt.Sprintf("cmd-%03d.json", next))
			if data, err := os.ReadFile(path); err == nil {
				armed := filepath.Join(commands, fmt.Sprintf("cmd-%03d.armed", next))
				answer := map[string]any{}
				var result string
				if icc && isInstanceAction(data) {
					result = runInstanceCommand(t, bot, data, revive)
				} else if fight != nil && isBossFightAction(data) {
					result = runBossFightCommand(t, bot, data, fight, revive)
				} else if boss && isBossAction(data) {
					var extra map[string]any
					result, extra = runBossCommand(t, bot, data, state, revive, os.Getenv("FORGE_CLIENT_LOCALE"))
					for key, value := range extra {
						answer[key] = value
					}
				} else {
					result = runPeerCommand(bot, data, master, func() { _ = writeStateAtomic(armed, map[string]any{"armed": true}) })
				}
				answer["result"] = result
				t.Logf("peer command %d: %s -> %s", next, data, result)
				done := filepath.Join(commands, fmt.Sprintf("cmd-%03d.done.json", next))
				if err := writeStateAtomic(done, answer); err != nil {
					t.Fatalf("could not publish peer command result: %v", err)
				}
				next++
				continue
			}
		}
		time.Sleep(100 * time.Millisecond)
	}
	t.Fatal("loot fixture was not released after client capture")
}

// removeLiveCorpse deletes the fixture creature from the running world and
// waits until the bot sees it vanish. The harness deletes only the DB row for
// sure: its `.npc delete` is unconfirmed, and a corpse it missed stayed in the
// world, respawned alive and killed the Northshire guards.
func removeLiveCorpse(t *testing.T, bot *e2eharness.ScenarioBot, guid uint64) {
	if guid == 0 || bot.World == nil || bot.World.IsStopped() {
		t.Errorf("fixture creature 0x%X may still be in the world: bot session gone before cleanup", guid)
		return
	}
	for attempt := 1; attempt <= 3; attempt++ {
		if bot.World.GetObject(guid) == nil {
			t.Logf("fixture creature 0x%X removed from the world", guid)
			return
		}
		_ = bot.World.SendGMCommand(".gm on")
		_ = bot.World.SetTarget(guid)
		time.Sleep(100 * time.Millisecond)
		_ = bot.World.SendGMCommand(".npc delete")
		for end := time.Now().Add(3 * time.Second); time.Now().Before(end); time.Sleep(100 * time.Millisecond) {
			if bot.World.GetObject(guid) == nil {
				t.Logf("fixture creature 0x%X removed from the world (attempt %d)", guid, attempt)
				return
			}
		}
	}
	t.Errorf("fixture creature 0x%X is still in the world after 3 .npc delete attempts; restart the worldserver", guid)
}

// maxFixtureKills bounds the re-kills for a corpse with extra drops: Crimson
// Templar's group-1 loot (one drop per kill, about 37%, nearly all uncommon)
// plus world-loot references give an extra drop in roughly 40% of kills, so
// eight kills fail about once in 1,500 runs.
const maxFixtureKills = 8

// extraDrops lists the drops other than want at or above threshold. An item of
// unknown quality counts, and a corpse without want reports want itself, so
// the fixture never trusts a corpse it could not check.
func extraDrops(items []client.LootItem, want uint32, quality map[uint32]int, threshold int) []uint32 {
	extra, found := []uint32{}, false
	for _, item := range items {
		if item.ItemID == want {
			found = true
			continue
		}
		if q, ok := quality[item.ItemID]; !ok || q >= threshold {
			extra = append(extra, item.ItemID)
		}
	}
	if !found {
		return []uint32{want}
	}
	return extra
}

// corpseExtras opens the corpse's loot as the bot (a group member may look
// under master loot), releases it again and checks every drop's quality with
// a fixed read-only query.
func corpseExtras(t *testing.T, bot *e2eharness.ScenarioBot, corpse uint64, want uint32) []uint32 {
	items, ok := bot.TryOpenLoot(t, corpse, 10*time.Second)
	_ = bot.World.LootRelease(corpse)
	if !ok {
		t.Logf("bot could not open corpse 0x%X to check its loot", corpse)
		return []uint32{want}
	}
	quality := map[uint32]int{}
	if db, err := e2eharness.OpenWorldDB(); err == nil {
		defer db.Close()
		for _, it := range items {
			var q int
			if db.QueryRow("SELECT Quality FROM item_template WHERE entry = ?", it.ItemID).Scan(&q) == nil {
				quality[it.ItemID] = q
			}
		}
	}
	return extraDrops(items, want, quality, int(e2eharness.LootThresholdUncommon))
}

// The boe_loot variant: The Rake (5807), a stock level-10 rare whose loot
// table drops Lionfur Armor (17922, uncommon, binds when equipped) at 100%.
// Stock world data, so no realm change is needed; its other fixed drops are
// grey and stay below the master-loot threshold.
const (
	boeLootCreature uint32 = 5807
	boeLootItem     uint32 = 17922
)

// requireBoeLoot confirms with fixed read-only queries that the realm's world
// data still guarantees the bind-on-equip drop, so a changed loot table fails
// the fixture instead of silently dropping something else.
func requireBoeLoot(t *testing.T) {
	db, err := e2eharness.OpenWorldDB()
	if err != nil {
		t.Fatalf("world DB unavailable to confirm the BoE drop: %v", err)
	}
	defer db.Close()
	var chance float64
	var quality, bonding int
	err = db.QueryRow("SELECT l.Chance, i.Quality, i.bonding FROM creature_loot_template l "+
		"JOIN creature_template c ON c.lootid = l.Entry JOIN item_template i ON i.entry = l.Item "+
		"WHERE c.entry = ? AND l.Item = ? AND l.Reference = 0 AND l.GroupId = 0 AND l.QuestRequired = 0",
		boeLootCreature, boeLootItem).Scan(&chance, &quality, &bonding)
	if err != nil || chance < 100 || quality < int(e2eharness.LootThresholdUncommon) || bonding != 2 {
		t.Fatalf("creature %d no longer drops BoE item %d at 100%% (chance=%v quality=%d bonding=%d err=%v)",
			boeLootCreature, boeLootItem, chance, quality, bonding, err)
	}
}

// msgRandomRoll is MSG_RANDOM_ROLL (AzerothCore Opcodes.h, 0x1FB): the client
// sends uint32 min, uint32 max and the server broadcasts the result to the group.
const msgRandomRoll = 0x1FB

type peerCommand struct {
	Action string `json:"action"`
	Min    uint32 `json:"min"`
	Max    uint32 `json:"max"`
	Text   string `json:"text"`
	Item   uint32 `json:"item"`
}

// sayText is the only text the GM bot may speak for peer_say (SC-014, T-026):
// it starts with a letter, so it is never a GM (. !) or slash command, and it
// holds no '|' escape. Forge checks the same rule before it writes the command.
var sayText = regexp.MustCompile(`^[A-Za-z][A-Za-z0-9 ,.:!?'-]{0,59}$`)

// qualityColors are the 3.3.5a item quality colors (ITEM_QUALITY_COLORS).
var qualityColors = []string{"9d9d9d", "ffffff", "1eff00", "0070dd", "a335ee", "ff8000", "e6cc80", "e6cc80"}

// itemLink builds a client item link from realm item data, or "" when the
// data could break the link.
func itemLink(entry uint32, name string, quality int) string {
	if entry == 0 || name == "" || strings.ContainsAny(name, "|[]") || quality < 0 || quality >= len(qualityColors) {
		return ""
	}
	return fmt.Sprintf("|cff%s|Hitem:%d:0:0:0:0:0:0:0:0|h[%s]|h|r", qualityColors[quality], entry, name)
}

// sayMessage checks the plan's text and appends the bot-built link.
func sayMessage(text, link string) (string, error) {
	if !sayText.MatchString(text) {
		return "", fmt.Errorf("text not allowed")
	}
	if link == "" {
		return text, nil
	}
	return text + " " + link, nil
}

// linkForItem reads the item's name and quality with a fixed read-only query.
func linkForItem(entry uint32) string {
	db, err := e2eharness.OpenWorldDB()
	if err != nil {
		return ""
	}
	defer db.Close()
	var name string
	var quality int
	if err := db.QueryRow("SELECT name, Quality FROM item_template WHERE entry = ?", entry).Scan(&name, &quality); err != nil {
		return ""
	}
	return itemLink(entry, name, quality)
}

// runPeerCommand performs one fixed bot action and returns "ok" or a short
// reason. Failures are reported to the plan, never fatal for the fixture.
// armed is called once the bot listens for trade statuses: the graphical client
// must not initiate a trade before that, or BEGIN_TRADE arrives unobserved.
// character is the plan's own character (from the party), the only one start_trade asks.
func runPeerCommand(bot *e2eharness.ScenarioBot, data []byte, character uint64, armed func()) string {
	var cmd peerCommand
	if err := json.Unmarshal(data, &cmd); err != nil {
		return "bad_command"
	}
	switch cmd.Action {
	case "roll":
		if cmd.Min < 1 || cmd.Min > cmd.Max || cmd.Max > 10000 {
			return "bad_range"
		}
		payload := make([]byte, 8)
		binary.LittleEndian.PutUint32(payload[0:], cmd.Min)
		binary.LittleEndian.PutUint32(payload[4:], cmd.Max)
		if err := bot.World.SendPacketRaw(msgRandomRoll, payload); err != nil {
			return "send_failed"
		}
		return "ok"
	case "open_trade":
		// The graphical client initiates; the bot answers BEGIN_TRADE. A bot
		// still in GM mode has a neutral faction, and the client refuses to
		// trade with it ("Ziel ist feindlich gesonnen.", session fc78aed4ee8b).
		_ = bot.World.SendGMCommand(".gm off")
		time.Sleep(500 * time.Millisecond)
		statuses, cancel := watchTrade(bot.World)
		defer cancel()
		armed()
		if !waitStatus(statuses, client.TradeStatusBeginTrade, 15*time.Second) {
			// Say what the server sent instead (session f1527376db53: nothing to go on).
			if !bot.World.TradeStatusSeen() {
				return "no_begin_trade:none"
			}
			return "no_begin_trade:" + client.TradeStatusName(bot.World.LastTradeStatus().Status)
		}
		if err := bot.World.BeginTrade(); err != nil {
			return "begin_failed"
		}
		if !waitStatus(statuses, client.TradeStatusOpenWindow, 5*time.Second) {
			return "no_open_window"
		}
		return "ok"
	case "say":
		link := ""
		if cmd.Item != 0 {
			if link = linkForItem(cmd.Item); link == "" {
				return "unknown_item"
			}
		}
		message, err := sayMessage(cmd.Text, link)
		if err != nil {
			return "bad_text"
		}
		// The fixture's bot is a Human (RaceHuman above), so it speaks Common;
		// party chat only, never say, yell or a channel.
		if err := bot.World.SendChatMessage(client.ChatMsgParty, client.LangCommon, message); err != nil {
			return "send_failed"
		}
		return "ok"
	case "start_trade":
		// FR-10.4 peer_trade_accept ["bot"]: the bot opens the trade with the plan's character,
		// which the 3.3.5a client begins at once (Wow.exe 0x5873e0, case 1). Never another
		// player: the GUID is the fixture's own, from its party (SC-014).
		if character == 0 {
			return "no_character"
		}
		_ = bot.World.SendGMCommand(".gm off")
		time.Sleep(500 * time.Millisecond)
		statuses, cancel := watchTrade(bot.World)
		defer cancel()
		if err := bot.World.InitiateTrade(character); err != nil {
			return "initiate_failed"
		}
		if !waitStatus(statuses, client.TradeStatusOpenWindow, 15*time.Second) {
			if !bot.World.TradeStatusSeen() {
				return "no_open_window:none"
			}
			return "no_open_window:" + client.TradeStatusName(bot.World.LastTradeStatus().Status)
		}
		return "ok"
	case "accept_trade":
		statuses, cancel := watchTrade(bot.World)
		defer cancel()
		if err := bot.World.AcceptTrade(); err != nil {
			return "accept_failed"
		}
		if !waitStatus(statuses, client.TradeStatusTradeComplete, 20*time.Second) {
			return "trade_not_completed:" + client.TradeStatusName(bot.World.LastTradeStatus().Status)
		}
		return "ok"
	}
	return "unknown_action"
}

// watchTrade delivers every SMSG_TRADE_STATUS from now on, so short-lived
// statuses are not missed between polls.
func watchTrade(w *client.WorldClient) (<-chan uint32, func()) {
	statuses := make(chan uint32, 32)
	cancel := w.AddTradeStatusHook(func(info client.TradeStatusInfo) {
		select {
		case statuses <- info.Status:
		default:
		}
	})
	return statuses, cancel
}

func waitStatus(statuses <-chan uint32, want uint32, timeout time.Duration) bool {
	timer := time.NewTimer(timeout)
	defer timer.Stop()
	for {
		select {
		case status := <-statuses:
			if status == want {
				return true
			}
		case <-timer.C:
			return false
		}
	}
}

// writeStateAtomic replaces the handshake file in one rename so the polling
// Python side never reads a partially written JSON document.
func writeStateAtomic(path string, state map[string]any) error {
	data, err := json.Marshal(state)
	if err != nil {
		return err
	}
	tmp := path + ".tmp"
	if err := os.WriteFile(tmp, data, 0600); err != nil {
		return err
	}
	// On Windows the rename fails with "Access is denied" while another process
	// (the polling Python side, a virus scanner) holds either file for a moment.
	deadline := time.Now().Add(5 * time.Second)
	for {
		err := os.Rename(tmp, path)
		if err == nil || time.Now().After(deadline) {
			return err
		}
		time.Sleep(50 * time.Millisecond)
	}
}

var clientLocale = regexp.MustCompile(`^[a-z]{2}[A-Z]{2}$`)

// corpseNames returns the names the graphical client can target the corpse by:
// the server sends creature names in the client's locale, so look that up
// first, then fall back to the default name. Fixed read-only queries only.
func corpseNames(t *testing.T, entry any, locale string) []string {
	names := []string{}
	db, err := e2eharness.OpenWorldDB()
	if err != nil {
		t.Logf("world DB unavailable for corpse names: %v", err)
		return names
	}
	defer db.Close()
	var name string
	if clientLocale.MatchString(locale) && locale != "enUS" && locale != "enGB" {
		err := db.QueryRow("SELECT Name FROM creature_template_locale WHERE entry = ? AND locale = ?", entry, locale).Scan(&name)
		if err == nil && name != "" {
			names = append(names, name)
		} else {
			t.Logf("no %s name for creature %v: %v", locale, entry, err)
		}
	}
	if err := db.QueryRow("SELECT name FROM creature_template WHERE entry = ?", entry).Scan(&name); err == nil && name != "" {
		names = append(names, name)
	}
	return names
}

// fixtureItems are the items master_loot hands out: the Crimson Templar's
// Abyssal Crest and The Rake's Lionfur Armor (FR-10.18).
var fixtureItems = []uint32{e2eharness.ItemGroupLootFixture, boeLootItem}

// fixtureItemRemoveCount is more than a character's bags can hold of one item.
const fixtureItemRemoveCount = 200

// fixtureItemCleanupCommands are the only GM commands the item cleanup sends:
// ".additem <id> -<count>" removes up to count copies from the selected
// character (AzerothCore's HandleAddItemCommand destroys a negative count).
func fixtureItemCleanupCommands(items []uint32, count int) []string {
	commands := make([]string, 0, len(items))
	for _, id := range items {
		commands = append(commands, fmt.Sprintf(".additem %d -%d", id, count))
	}
	return commands
}

// removeFixtureItems selects each character by GUID and removes the fixture
// items from it; a failure is logged, never fatal (it is cleanup).
func removeFixtureItems(t *testing.T, bot *e2eharness.ScenarioBot, characters []uint64) {
	t.Helper()
	for _, guid := range characters {
		if err := bot.World.SetTarget(guid); err != nil {
			t.Logf("item cleanup: could not select 0x%X: %v", guid, err)
			continue
		}
		time.Sleep(300 * time.Millisecond)
		for _, command := range fixtureItemCleanupCommands(fixtureItems, fixtureItemRemoveCount) {
			if err := bot.World.SendGMCommand(command); err != nil {
				t.Logf("item cleanup: %s for 0x%X: %v", command, guid, err)
			}
		}
		t.Logf("item cleanup: fixture items %v removed from 0x%X", fixtureItems, guid)
	}
	_ = bot.World.SetTarget(0)
}

// bagItem is one row of a character's inventory as the server saved it:
// Bag 0 holds the worn items (slots 0-18), the equipped bags (19-22), the
// backpack (23-38), the bank (39-73) and the keyring (86-117); any other Bag
// is the item GUID of the container the item lies in.
type bagItem struct {
	GUID  uint64
	Entry uint32
	Count int
	Bag   uint64
	Slot  int
}

// itemKind is an item's quality and class from item_template.
type itemKind struct {
	Quality int
	Class   int
}

const (
	itemClassContainer = 1
	itemClassQuest     = 12
	bagSweepQuality    = 2 // uncommon and better: what master loot hands out
)

// bagSweepCommands (FR-10.20, SC-014) removes earlier runs' loot from the
// backpack and the equipped bags: uncommon or better, no container, no quest
// item, nothing the character wears (the server may take the worn copy), and
// never the bank or the keyring. One ".additem <id> -<count>" per item ID.
func bagSweepCommands(items []bagItem, kinds map[uint32]itemKind) []string {
	worn, bags := map[uint32]bool{}, map[uint64]bool{}
	for _, it := range items {
		if it.Bag == 0 && it.Slot >= 0 && it.Slot <= 18 {
			worn[it.Entry] = true
		}
		if it.Bag == 0 && it.Slot >= 19 && it.Slot <= 22 {
			bags[it.GUID] = true
		}
	}
	counts := map[uint32]int{}
	for _, it := range items {
		inBags := (it.Bag == 0 && it.Slot >= 23 && it.Slot <= 38) || (it.Bag != 0 && bags[it.Bag])
		kind, known := kinds[it.Entry]
		if !inBags || !known || worn[it.Entry] || it.Count < 1 || kind.Quality < bagSweepQuality ||
			kind.Class == itemClassContainer || kind.Class == itemClassQuest {
			continue
		}
		counts[it.Entry] += it.Count
	}
	entries := make([]uint32, 0, len(counts))
	for entry := range counts {
		entries = append(entries, entry)
	}
	sort.Slice(entries, func(i, j int) bool { return entries[i] < entries[j] })
	commands := make([]string, 0, len(entries))
	for _, entry := range entries {
		commands = append(commands, fmt.Sprintf(".additem %d -%d", entry, counts[entry]))
	}
	return commands
}

// readBags reads a character's saved inventory and the kinds of its items with
// fixed read-only queries (FR-10.20).
func readBags(character uint64) ([]bagItem, map[uint32]itemKind, error) {
	chars, err := e2eharness.OpenCharDB()
	if err != nil {
		return nil, nil, err
	}
	defer chars.Close()
	rows, err := chars.Query("SELECT ci.item, ii.itemEntry, ii.count, ci.bag, ci.slot FROM character_inventory ci "+
		"JOIN item_instance ii ON ii.guid = ci.item WHERE ci.guid = ?", character&0xFFFFFFFF)
	if err != nil {
		return nil, nil, err
	}
	defer rows.Close()
	var items []bagItem
	for rows.Next() {
		var it bagItem
		if err := rows.Scan(&it.GUID, &it.Entry, &it.Count, &it.Bag, &it.Slot); err != nil {
			return nil, nil, err
		}
		items = append(items, it)
	}
	if err := rows.Err(); err != nil {
		return nil, nil, err
	}
	world, err := e2eharness.OpenWorldDB()
	if err != nil {
		return nil, nil, err
	}
	defer world.Close()
	kinds := map[uint32]itemKind{}
	for _, it := range items {
		if _, seen := kinds[it.Entry]; seen {
			continue
		}
		var kind itemKind
		if world.QueryRow("SELECT Quality, class FROM item_template WHERE entry = ?", it.Entry).Scan(&kind.Quality, &kind.Class) == nil {
			kinds[it.Entry] = kind
		}
	}
	return items, kinds, nil
}

// sweepBags selects each character and removes earlier runs' loot from its
// bags; a failure is logged, never fatal (it is cleanup).
func sweepBags(t *testing.T, bot *e2eharness.ScenarioBot, characters []uint64) {
	t.Helper()
	for _, guid := range characters {
		items, kinds, err := readBags(guid)
		if err != nil {
			t.Logf("bag sweep: could not read the bags of 0x%X: %v", guid, err)
			continue
		}
		commands := bagSweepCommands(items, kinds)
		if len(commands) == 0 {
			t.Logf("bag sweep: no earlier loot in the bags of 0x%X", guid)
			continue
		}
		if err := bot.World.SetTarget(guid); err != nil {
			t.Logf("bag sweep: could not select 0x%X: %v", guid, err)
			continue
		}
		time.Sleep(300 * time.Millisecond)
		for _, command := range commands {
			if err := bot.World.SendGMCommand(command); err != nil {
				t.Logf("bag sweep: %s for 0x%X: %v", command, guid, err)
			}
		}
		t.Logf("bag sweep: removed %d item IDs from the bags of 0x%X: %v", len(commands), guid, commands)
	}
	_ = bot.World.SetTarget(0)
}

// The Northshire start, where every fixture bot logs in; lane 1 keeps it.
const laneStartX, laneStartY = -8949.95, -132.49

// laneSpot is lane k's fixture spot (FR-16.21): six per row, 30 yards apart, rows 30 yards
// south of the start. Lane 1 and lanes outside 2-40 do not move.
func laneSpot(lane int) (x, y float64, moved bool) {
	if lane < 2 || lane > 40 {
		return 0, 0, false
	}
	i := lane - 2
	return laneStartX - 30*float64(i/6+1), laneStartY + 30*float64(i%6) - 75, true
}

// ownSpotRadius bounds what a lane's fixture clears, captures and keeps (FR-16.21): less than
// half the distance between two lanes' spots, so it never reaches another lane's creature.
const ownSpotRadius = 10

// spawnKillOnOwnSpot is the harness's SpawnKillLootable limited to the lane's own spot. The
// harness first deletes every creature of the kind within 100 yards, which took another lane's
// live corpse (runs ebadf19d6be3, 35ebc11f10a1). This one clears only leftovers within
// ownSpotRadius, takes the new spawn row on the bot's own position, and refuses a creature that
// did not appear next to the bot.
func spawnKillOnOwnSpot(t *testing.T, bot *e2eharness.ScenarioBot, entry uint32, timeout time.Duration) uint64 {
	t.Helper()
	deadline := time.Now().Add(timeout)
	bot.DespawnNearbyEntry(t, entry, ownSpotRadius)
	known := map[uint64]struct{}{}
	for _, u := range bot.UnitsByEntry(100, entry) {
		known[u.GUID] = struct{}{}
	}
	e2eharness.MustGM(t, bot.World, ".gm on")
	e2eharness.MustGM(t, bot.World, fmt.Sprintf(".npc add %d", entry))
	px, py, pz, mapID := bot.Pos()
	var spawnID uint32
	if bot.WorldDB == nil {
		if db, err := e2eharness.OpenWorldDB(); err == nil {
			bot.WorldDB = db
			t.Cleanup(func() { _ = db.Close() })
		} else {
			t.Fatalf("own-spot spawn: world database: %v", err)
		}
	}
	for end := time.Now().Add(3 * time.Second); time.Now().Before(end); time.Sleep(150 * time.Millisecond) {
		id, ok, err := e2eharness.LatestCreatureSpawnNear(bot.WorldDB, entry, mapID, px, py, 3)
		if err != nil {
			t.Fatalf("own-spot spawn: %v", err)
		}
		if ok {
			spawnID = id
			break
		}
	}
	if spawnID == 0 {
		t.Fatalf("own-spot spawn: no creature %d row on the bot's spot after .npc add", entry)
	}
	sid := spawnID
	t.Cleanup(func() { bot.DespawnCreatureSpawn(t, sid) })
	var guid uint64
	best := float32(ownSpotRadius)
	for _, u := range bot.WaitNewUnits(t, known, []uint32{entry}, time.Until(deadline)) {
		obj := bot.World.GetObject(u.GUID)
		if obj == nil || !obj.HasKnownPosition() {
			continue
		}
		ox, oy, oz := obj.InterpolatedPosition()
		if d := e2eharness.Distance3D(px, py, pz, ox, oy, oz); d <= best {
			best, guid = d, u.GUID
		}
	}
	if guid == 0 {
		t.Fatalf("own-spot spawn: no new creature %d within %d yards of the bot", entry, ownSpotRadius)
	}
	t.Logf("own-spot spawn: entry=%d live=0x%X dbSpawn=%d dist=%.1f", entry, guid, spawnID, best)
	for time.Now().Before(deadline) {
		if hp, max := bot.UnitHP(guid); max > 0 && hp == 0 {
			break
		}
		bot.Damage(t, guid, 10_000_000)
		time.Sleep(50 * time.Millisecond)
	}
	bot.WaitUnitDead(t, guid, 15*time.Second)
	bot.CombatReady(t)
	bot.WaitUnitLootable(t, guid, 15*time.Second)
	return guid
}

// lanePrefix names lane k's fixture bots (FR-16.21). The harness builds a bot's account and
// character from the prefix and the clock, which two lanes can share when they start together,
// so lanes 2-40 differ in the first three letters: F and two letters (Faaot, Fabot, ...).
func lanePrefix(lane int) string {
	if lane < 2 || lane > 40 {
		return "FLoot"
	}
	i := lane - 2
	return "F" + string(rune('a'+i/26)) + string(rune('a'+i%26)) + "ot"
}
