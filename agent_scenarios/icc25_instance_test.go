package main

import (
	"bytes"
	"compress/zlib"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"io"
	"sync/atomic"
	"testing"
	"time"

	"github.com/azerothcore/AzerothGhost/e2e/e2eharness"
)

// The icc25_instance fixture (FR-10.23): the bot's party becomes a raid at the
// 25-player normal difficulty, the bot and the plan's character go into a real
// Icecrown Citadel instance, and an instance_boss_kill step kills a boss there,
// which binds every player in the instance (AzerothCore Unit::Kill:
// CREATURE_FLAG_EXTRA_INSTANCE_BIND -> InstanceMap::PermBindAllPlayers). Every
// map, spot, creature and command is fixed here (SC-014).

// testLevel: the test characters' level; raid_lead and icc25_instance set it.
const testLevel = 80

const (
	iccMap = 631
	// iccLevel: ICC's dungeon_access_template asks level 80 of every non-GM.
	iccLevel = 80
	// raidDifficulty25Normal is RAID_DIFFICULTY_25MAN_NORMAL.
	raidDifficulty25Normal  = 1
	cmsgGroupRaidConvert    = 0x28E // CMSG_GROUP_RAID_CONVERT
	msgSetRaidDifficulty    = 0x4EB // MSG_SET_RAID_DIFFICULTY
	smsgInstanceSaveCreated = 0x2CB // SMSG_INSTANCE_SAVE_CREATED
	smsgUpdateObject        = 0x0A9 // SMSG_UPDATE_OBJECT
	smsgCompressedUpdate    = 0x1F6 // SMSG_COMPRESSED_UPDATE_OBJECT
	smsgPartyKillLog        = 0x1F5 // SMSG_PARTYKILLLOG: killer, victim
)

// iccEntrance: the instance's entrance (areatrigger_teleport 5670).
var iccEntrance = [3]float32{76.86, 2211.37, 30.0}

type iccBoss struct {
	entry   uint32
	x, y, z float32
	// tele: the boss's fixed spot (game_tele) for the plan's character, whose client
	// opens this boss's loot (FR-10.25); empty for a boss that is only killed.
	tele string
}

// iccBosses: the bosses an instance_boss_kill may kill, at their spawns in the instance.
var iccBosses = map[string]iccBoss{
	"lord_marrowgar": {36612, -401.37, 2211.14, 42.08, ""},
	"festergut":      {36626, 4268.18, 3115.11, 360.386, "BossFestergut"}, // game_tele 1960, 20 yards in
	"rotface":        {36627, 4445.64, 3112.77, 360.386, "BossRotface"},   // game_tele 1961, 20 yards in
}

// raiseLevelCommand: the GM command that raises a character to `min`; none when
// it is there already. The character stays there (owner decision 2026-12-08: a
// level-80 test character is more realistic and harms no other plan).
func raiseLevelCommand(character string, level, min int) string {
	if !safeName.MatchString(character) || level <= 0 || level >= min {
		return ""
	}
	return fmt.Sprintf(".character level %s %d", character, min)
}

// iccEnterCommand teleports the character to the instance's entrance (game_tele
// 1952, "ICCInstance"), into the instance of its raid's leader, the bot.
func iccEnterCommand(character string) string {
	if !safeName.MatchString(character) {
		return ""
	}
	return ".tele name " + character + " ICCInstance"
}

// iccBossTeleCommand brings the character to a boss whose loot its client opens, "" for none.
func iccBossTeleCommand(character string, boss iccBoss) string {
	if !safeName.MatchString(character) || boss.tele == "" {
		return ""
	}
	return ".tele name " + character + " " + boss.tele
}

// iccUnbindCommand removes the selected player's 25-player normal Icecrown Citadel
// locks. It carries no name: AzerothCore at Forge's pin (ac4be30f) refuses the whole
// command when one follows, and later ones also take the selection. The server keeps
// the lock of the map the player is on.
func iccUnbindCommand() string {
	return fmt.Sprintf(".instance unbind %d %d", iccMap, raidDifficulty25Normal)
}

// readIccLocks reads the IDs of a character's 25-player normal Icecrown Citadel
// instances with a fixed read-only query.
func readIccLocks(character uint64) ([]uint32, error) {
	chars, err := e2eharness.OpenCharDB()
	if err != nil {
		return nil, err
	}
	defer chars.Close()
	rows, err := chars.Query("SELECT ci.instance FROM character_instance ci JOIN instance i ON i.id = ci.instance "+
		"WHERE ci.guid = ? AND i.map = ? AND i.difficulty = ?", character&0xFFFFFFFF, iccMap, raidDifficulty25Normal)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	locks := []uint32{}
	for rows.Next() {
		var id uint32
		if err := rows.Scan(&id); err != nil {
			return nil, err
		}
		locks = append(locks, id)
	}
	return locks, rows.Err()
}

// removeIccLocks unbinds the character and the bot, both outside the instance, and
// checks in the realm's database that the character has no lock left.
func removeIccLocks(t *testing.T, bot *e2eharness.ScenarioBot, character uint64) error {
	t.Helper()
	before, err := readIccLocks(character)
	if err != nil {
		return err
	}
	for _, selected := range []uint64{character, 0} { // no selection: the bot itself
		if err := bot.World.SetTarget(selected); err != nil {
			return err
		}
		time.Sleep(300 * time.Millisecond)
		bot.GM(t, iccUnbindCommand())
	}
	var left []uint32
	for deadline := time.Now().Add(5 * time.Second); ; time.Sleep(250 * time.Millisecond) { // the server saves it a little later
		if left, err = readIccLocks(character); err != nil {
			return err
		}
		if len(left) == 0 {
			t.Logf("icc25: character locks before the unbind: %v, after: none", before)
			return nil
		}
		if time.Now().After(deadline) {
			return fmt.Errorf("the character is still saved to Icecrown Citadel instances %v", left)
		}
	}
}

// readLevel reads a character's saved level with a fixed read-only query.
func readLevel(character uint64) (int, error) {
	chars, err := e2eharness.OpenCharDB()
	if err != nil {
		return 0, err
	}
	defer chars.Close()
	var level int
	err = chars.QueryRow("SELECT level FROM characters WHERE guid = ?", character&0xFFFFFFFF).Scan(&level)
	return level, err
}

type iccCommand struct {
	Action string `json:"action"`
	Name   string `json:"name"`
}

func isInstanceAction(data []byte) bool {
	var cmd iccCommand
	return json.Unmarshal(data, &cmd) == nil && cmd.Action == "instance_boss_kill"
}

// enterIcc25 takes the bot and the character into an ICC 25-player instance and
// registers the way back out (the cleanup runs also when the plan fails).
func enterIcc25(t *testing.T, bot *e2eharness.ScenarioBot, target string, master uint64, revive func()) {
	t.Helper()
	homeX, homeY, homeZ, homeMap := bot.Pos()
	level, err := readLevel(master)
	if err != nil {
		t.Fatalf("read the character's level: %v", err)
	}
	if up := raiseLevelCommand(target, level, iccLevel); up != "" {
		bot.GM(t, up)
		t.Logf("icc25: %s raised from level %d to %d", target, level, iccLevel)
	}
	// Leave the instance first, then unbind.
	t.Cleanup(func() {
		bot.Teleport(t, homeX, homeY, homeZ, homeMap)
		bot.GM(t, ".summon "+target)
		time.Sleep(3 * time.Second)
		revive()
		if err := removeIccLocks(t, bot, master); err != nil {
			t.Errorf("icc25: remove the locks at the end: %v", err)
		}
	})
	// A run that was killed never reached its cleanup: its lock would take the raid into
	// that old instance, where the boss is already dead.
	if err := removeIccLocks(t, bot, master); err != nil {
		t.Fatalf("icc25: remove an earlier run's locks: %v", err)
	}
	if err := bot.World.SendPacketRaw(cmsgGroupRaidConvert, nil); err != nil {
		t.Fatalf("convert to raid: %v", err)
	}
	time.Sleep(time.Second)
	mode := make([]byte, 4)
	binary.LittleEndian.PutUint32(mode, raidDifficulty25Normal)
	if err := bot.World.SendPacketRaw(msgSetRaidDifficulty, mode); err != nil {
		t.Fatalf("set the raid difficulty: %v", err)
	}
	time.Sleep(time.Second)
	bot.GM(t, ".gm on") // a boss and its trash never attack the bot
	bot.Teleport(t, iccEntrance[0], iccEntrance[1], iccEntrance[2], iccMap)
	if _, _, _, m := bot.Pos(); m != iccMap {
		t.Fatalf("the bot is on map %d, not in Icecrown Citadel", m)
	}
	// .summon into an instance needs a permission the bot's account lacks (live run
	// d8f0d63dc6db: the character stayed in Elwynn); .tele name takes the character in
	// through the client's normal entry checks (a raid, level 80) to the same spot.
	bot.GM(t, iccEnterCommand(target))
	time.Sleep(8 * time.Second)
	t.Log("icc25: bot and character in Icecrown Citadel (25-player normal)")
}

// runInstanceCommand kills the named boss in the instance and waits until the
// server binds the bot to it ("ok"), or returns a short reason.
// A looted boss brings the character along and may be killed again: it respawns first.
func runInstanceCommand(t *testing.T, bot *e2eharness.ScenarioBot, data []byte, target, locale string, revive func()) (string, map[string]any) {
	var cmd iccCommand
	if json.Unmarshal(data, &cmd) != nil {
		return "bad_command", nil
	}
	boss, ok := iccBosses[cmd.Name]
	if !ok {
		return "unknown_boss", nil
	}
	if boss.tele == "" {
		bot.Teleport(t, boss.x+10, boss.y, boss.z, iccMap)
		guid := bot.FindUnit(boss.entry, 60)
		if guid == 0 {
			return "boss_not_found", nil
		}
		return killInstanceBoss(t, bot, guid, revive), nil
	}
	corpse := iccKilled[boss.entry]
	var seen atomic.Uint64
	cancel := bot.World.AddPacketHook(func(opcode uint16, data []byte) {
		if found := creatureGUID(opcode, data, boss.entry); found != 0 && found != corpse {
			seen.Store(found)
		}
	})
	defer cancel()
	if corpse == 0 {
		bot.Teleport(t, boss.x, boss.y, boss.z, iccMap)
	}
	bot.GM(t, iccBossTeleCommand(target, boss))
	if corpse == 0 {
		time.Sleep(6 * time.Second) // the character's client loads the place
	} else {
		// The same boss once more, for another draw of its loot, with the character back on its
		// spot, out of the boss's reach. The server respawns it as a new creature with a new GUID.
		time.Sleep(3 * time.Second)
		_ = bot.World.SetTarget(corpse)
		time.Sleep(200 * time.Millisecond)
		_ = bot.World.SendGMCommand(".respawn")
	}
	for deadline := time.Now().Add(10 * time.Second); seen.Load() == 0 && time.Now().Before(deadline); {
		time.Sleep(100 * time.Millisecond)
	}
	guid := seen.Load()
	if guid == 0 {
		return "boss_not_found", nil
	}
	if result := killInstanceBoss(t, bot, guid, revive); result != "ok" {
		return result, nil
	}
	iccKilled[boss.entry] = guid
	return "ok", map[string]any{"names": corpseNames(t, boss.entry, locale), "entry": boss.entry}
}

func killInstanceBoss(t *testing.T, bot *e2eharness.ScenarioBot, guid uint64, revive func()) string {
	saved := make(chan struct{}, 1)
	var killed atomic.Bool
	cancel := bot.World.AddPacketHook(func(opcode uint16, data []byte) {
		if killedUnit(opcode, data) == guid {
			killed.Store(true)
		}
		if opcode == smsgInstanceSaveCreated {
			select {
			case saved <- struct{}{}:
			default:
			}
		}
	})
	defer cancel()
	// One blow kills, so the boss never reaches a player. Only the server's kill message counts,
	// because the harness can lose or keep an old health (creatureGUID).
	for deadline := time.Now().Add(30 * time.Second); !killed.Load() && time.Now().Before(deadline); time.Sleep(500 * time.Millisecond) {
		bot.Damage(t, guid, 1_000_000_000)
	}
	if !killed.Load() {
		return "boss_alive"
	}
	revive()
	if iccSaved {
		return "ok" // the raid is saved once, by its first kill
	}
	select {
	case <-saved:
		iccSaved = true
		return "ok"
	case <-time.After(15 * time.Second):
		return "not_saved"
	}
}

// iccKilled: the GUIDs of the looted bosses this fixture killed; iccSaved: a kill saved the raid.
var (
	iccKilled = map[uint32]uint64{}
	iccSaved  bool
)

// creatureGUID finds a creature of `entry` in an object update, 0 for none. The harness
// loses its place in the crowded Plagueworks updates and drops the bosses (live run
// 612fc640fe94), so this reads OBJECT_FIELD_GUID from the raw bytes: 3 bytes counter,
// 3 bytes entry, 0xF130, little-endian.
func creatureGUID(opcode uint16, data []byte, entry uint32) uint64 {
	if opcode == smsgCompressedUpdate && len(data) > 4 {
		r, err := zlib.NewReader(bytes.NewReader(data[4:]))
		if err != nil {
			return 0
		}
		defer r.Close()
		if data, err = io.ReadAll(io.LimitReader(r, 4<<20)); err != nil {
			return 0
		}
	} else if opcode != smsgUpdateObject {
		return 0
	}
	mark := []byte{byte(entry), byte(entry >> 8), byte(entry >> 16), 0x30, 0xF1}
	if i := bytes.Index(data, mark); i >= 3 {
		return binary.LittleEndian.Uint64(data[i-3:])
	}
	return 0
}

// killedUnit is the victim of a kill by the bot's raid, 0 for another packet.
func killedUnit(opcode uint16, data []byte) uint64 {
	if opcode != smsgPartyKillLog || len(data) != 16 {
		return 0
	}
	return binary.LittleEndian.Uint64(data[8:])
}
