package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"regexp"
	"strconv"
	"testing"
	"time"

	"github.com/azerothcore/AzerothGhost/e2e/e2eharness"
)

// The boss_loot fixture (FR-10.19): Icecrown Citadel's bosses and chests in the
// open world, next to the plan's character. A plan names a boss or a chest;
// the IDs live only here (SC-014). AzerothCore's ICC scripts attach only
// inside the instance (GetIcecrownCitadelAI), so these creatures run plain AI.

// bossKills: the creatures a boss_kill spawns and kills, in order; the last one
// carries the boss's loot (the Blood Prince Council's loot is on Prince Valanar).
var bossKills = map[string][]uint32{
	"lord_marrowgar":       {36612},
	"lady_deathwhisper":    {36855},
	"festergut":            {36626},
	"rotface":              {36627},
	"professor_putricide":  {36678},
	"blood_prince_council": {37972, 37973, 37970},
	"blood_queen_lanathel": {37955},
	"sindragosa":           {36853},
	// The 25-player heroic bosses: the Acidic Bloods (100 %) and the Shadowfrost
	// Shard (68 %) drop only here, and only for a group member with their quest.
	"festergut_25h":      {37506},
	"rotface_25h":        {38550},
	"lord_marrowgar_25h": {37959},
}

// shadowmourneQuests: the quests a quest_add may give the plan's character, so its
// 25-player loot holds the Shadowfrost Shard and the Acidic Bloods (FR-10.19).
var shadowmourneQuests = map[string]uint32{
	"shadowmourne_shards": 24548, // The Splintered Throne (50 Shadowfrost Shards)
	"shadowmourne_blood":  24545, // The Sacred and the Corrupt (Festergut's and Rotface's Acidic Blood)
}

// questCommands are the GM commands that give and take back one fixed quest for
// the plan's own character (SC-014), or a reason why there are none.
func questCommands(name, character string) (string, string, string) {
	id, ok := shadowmourneQuests[name]
	if !ok {
		return "", "", "unknown_quest"
	}
	if !safeName.MatchString(character) {
		return "", "", "bad_character"
	}
	return fmt.Sprintf(".quest add %d %s", id, character), fmt.Sprintf(".quest remove %d %s", id, character), ""
}

// bossTargets: the living boss a boss_target spawns, for an Alliance and a Horde
// character (the gunship's leader is the character's own faction's).
var bossTargets = map[string][2]uint32{
	"gunship_battle":        {36948, 36939}, // Muradin Bronzebeard, High Overlord Saurfang
	"deathbringer_saurfang": {37813, 37813},
	"valithria_dreamwalker": {36789, 36789},
}

// bossChests: the 10-player normal chests (AzerothCore icecrown_citadel.h), for
// an Alliance and a Horde character.
var bossChests = map[string][2]uint32{
	"gunship_armory":      {201873, 202178},
	"deathbringers_cache": {202239, 202239},
	"dreamwalker_cache":   {201959, 201959},
}

type bossCommand struct {
	Action  string `json:"action"`
	Name    string `json:"name"`
	Faction string `json:"faction"`
}

// factionSlot picks the Alliance (0) or Horde (1) entry; anything else is refused.
func factionSlot(faction string) (int, bool) {
	switch faction {
	case "Alliance":
		return 0, true
	case "Horde":
		return 1, true
	}
	return 0, false
}

// bossEntries resolves a command to the fixed IDs it may spawn, or a reason.
func bossEntries(cmd bossCommand) ([]uint32, string) {
	switch cmd.Action {
	case "boss_kill":
		if ids, ok := bossKills[cmd.Name]; ok {
			return ids, ""
		}
		return nil, "unknown_boss"
	case "boss_spawn", "boss_remove":
		pair, ok := bossTargets[cmd.Name]
		if !ok {
			return nil, "unknown_boss"
		}
		slot, ok := factionSlot(cmd.Faction)
		if !ok {
			return nil, "bad_faction"
		}
		return []uint32{pair[slot]}, ""
	case "chest_spawn":
		pair, ok := bossChests[cmd.Name]
		if !ok {
			return nil, "unknown_chest"
		}
		slot, ok := factionSlot(cmd.Faction)
		if !ok {
			return nil, "bad_faction"
		}
		return []uint32{pair[slot]}, ""
	}
	return nil, "unknown_action"
}

// isBossAction tells the fixture's command loop which handler runs a command.
func isBossAction(data []byte) bool {
	var cmd bossCommand
	if json.Unmarshal(data, &cmd) != nil {
		return false
	}
	switch cmd.Action {
	case "boss_kill", "boss_spawn", "boss_remove", "chest_spawn", "quest_add":
		return true
	}
	return false
}

// isQuestAction: quest_add is the one boss_loot action icc25_instance takes too (FR-10.25).
func isQuestAction(data []byte) bool {
	var cmd bossCommand
	return json.Unmarshal(data, &cmd) == nil && cmd.Action == "quest_add"
}

// bossKill spawns a creature and kills it under GM; it waits for a lootable
// corpse only where the creature carries loot.
func bossKill(t *testing.T, bot *e2eharness.ScenarioBot, entry uint32, lootable bool) uint64 {
	if lootable {
		return bot.SpawnKillLootable(t, entry, 45*time.Second)
	}
	guid, _ := bot.SpawnPersistent(t, entry, 20*time.Second)
	for deadline := time.Now().Add(20 * time.Second); time.Now().Before(deadline); time.Sleep(50 * time.Millisecond) {
		if hp, max := bot.UnitHP(guid); max > 0 && hp == 0 {
			break
		}
		bot.Damage(t, guid, 10_000_000)
	}
	bot.WaitUnitDead(t, guid, 15*time.Second)
	return guid
}

// chestOffset is how far the chest stands from the character: a chest at its
// feet stays in the middle of the screen, under an addon's window, wherever the
// camera turns (live run 47a5809c3f0b); the opening spells reach 5 yards.
const chestOffset = 3.5

// chestSpot is where the chest goes: chestOffset yards east of (x, y).
func chestSpot(x, y float32) (float32, float32) {
	return x + chestOffset, y
}

// smsgMessageChat is SMSG_MESSAGECHAT (3.3.5a 0x096): the server script's answer
// arrives as a system message to the bot.
const smsgMessageChat = 0x096

// chestUnlockAnswer is the reply of Forge's server script forge_boss_chests.lua
// (realm/lua_scripts, FR-10.13) to ".forgechest unlock".
var chestUnlockAnswer = regexp.MustCompile(`\[ForgeChest\] unlocked ([0-9]{1,3})`)

// unlockedCount reads how many chests the script unlocked from a chat packet,
// or -1 when the packet is not its answer.
func unlockedCount(data []byte) int {
	if !bytes.Contains(data, []byte("[ForgeChest]")) {
		return -1
	}
	m := chestUnlockAnswer.FindSubmatch(data)
	if m == nil {
		return -1
	}
	n, err := strconv.Atoi(string(m[1]))
	if err != nil {
		return -1
	}
	return n
}

// unlockChest asks the server script to clear the spawned chest's
// GO_FLAG_NOT_SELECTABLE (the instance script does that when the boss dies) and
// waits for its answer; false when no script answered or it unlocked nothing.
func unlockChest(bot *e2eharness.ScenarioBot) bool {
	answers := make(chan int, 4)
	cancel := bot.World.AddPacketHook(func(opcode uint16, data []byte) {
		if opcode != smsgMessageChat {
			return
		}
		if n := unlockedCount(data); n >= 0 {
			select {
			case answers <- n:
			default:
			}
		}
	})
	defer cancel()
	_ = bot.World.SendGMCommand(".forgechest unlock")
	select {
	case n := <-answers:
		return n >= 1
	case <-time.After(5 * time.Second):
		return false
	}
}

// bossState keeps what boss_spawn placed, so boss_remove takes it away again.
type bossState struct {
	living map[uint32]uint64
	target string // the plan's character: quest_add gives its quests to it
	chest  uint32 // the last chest's spawn: the next chest_spawn removes it first
}

// runBossCommand performs one boss_loot action: "ok" plus what the client needs
// (the corpse's names, the chest's entry), or a short reason.
func runBossCommand(t *testing.T, bot *e2eharness.ScenarioBot, data []byte, state *bossState, revive func(), locale string) (string, map[string]any) {
	var cmd bossCommand
	if err := json.Unmarshal(data, &cmd); err != nil {
		return "bad_command", nil
	}
	if cmd.Action == "quest_add" {
		add, remove, reason := questCommands(cmd.Name, state.target)
		if reason != "" {
			return reason, nil
		}
		_ = bot.World.SendGMCommand(add)
		t.Cleanup(func() { _ = bot.World.SendGMCommand(remove) })
		time.Sleep(500 * time.Millisecond)
		return "ok", nil
	}
	ids, reason := bossEntries(cmd)
	if reason != "" {
		return reason, nil
	}
	switch cmd.Action {
	case "boss_kill":
		for i, id := range ids {
			last := i == len(ids)-1
			guid := bossKill(t, bot, id, last)
			corpse := guid
			t.Cleanup(func() { removeLiveCorpse(t, bot, corpse) })
		}
		// A level-83 boss can hit the level-20 character before it dies.
		revive()
		return "ok", map[string]any{"names": corpseNames(t, ids[len(ids)-1], locale)}
	case "boss_spawn":
		guid, _ := bot.SpawnPersistent(t, ids[0], 20*time.Second)
		state.living[ids[0]] = guid
		living := guid
		t.Cleanup(func() { removeLiveCorpse(t, bot, living) })
		return "ok", map[string]any{"names": corpseNames(t, ids[0], locale), "entry": ids[0]}
	case "boss_remove":
		guid, ok := state.living[ids[0]]
		if !ok {
			return "not_spawned", nil
		}
		removeLiveCorpse(t, bot, guid)
		delete(state.living, ids[0])
		revive()
		return "ok", nil
	case "chest_spawn":
		// The bot stands beside the character (the summon put them together): it steps
		// a few yards aside, places the chest where it stands, and comes back.
		x, y, _, _ := bot.Pos()
		cx, cy := chestSpot(x, y)
		_ = bot.World.SendGMCommand(".gm on")
		// Every chest stands on the same spot: the one before must go, or the client's click
		// opens it again instead of the new one (live run c559221ac8e0).
		if state.chest != 0 {
			bot.DespawnGameObjectSpawn(t, state.chest)
			state.chest = 0
		}
		_ = bot.World.SendGMCommand(fmt.Sprintf(".go xyz %.2f %.2f", cx, cy))
		time.Sleep(1500 * time.Millisecond)
		spawned := bot.SpawnGameObject(t, ids[0])
		_ = bot.World.SendGMCommand(fmt.Sprintf(".go xyz %.2f %.2f", x, y))
		time.Sleep(1000 * time.Millisecond)
		if spawned == 0 {
			return "chest_not_spawned", nil
		}
		state.chest = spawned
		// Every boss chest is spawned not selectable (FR-10.19); Forge's server script clears that.
		if !unlockChest(bot) {
			return "chest_locked", nil
		}
		// The bot steps out of GM mode so the chest is the client's to open.
		_ = bot.World.SendGMCommand(".gm off")
		return "ok", map[string]any{"entry": ids[0]}
	}
	return "unknown_action", nil
}
