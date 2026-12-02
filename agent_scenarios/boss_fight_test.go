package main

import (
	"bytes"
	_ "embed"
	"encoding/json"
	"fmt"
	"regexp"
	"strconv"
	"strings"
	"testing"
	"time"

	"github.com/azerothcore/AzerothGhost/e2e/e2eharness"
)

// The boss_fight fixture (FR-10.8): Forge's own creature "Forge Test Boss"
// fights the plan's character in three phases. Forge's server script
// forge_boss_fight.lua (realm/lua_scripts) steers it; the plan's forge_boss
// steps move it to phase 2 and 3 and kill it.

// forgeBossEntry is the creature that sql/forge_boss_fight.sql writes.
const forgeBossEntry = 9500001

//go:embed sql/forge_boss_fight.sql
var forgeBossSQL string

// sqlStatements splits the reviewed SQL file into its statements (comments dropped).
func sqlStatements(text string) []string {
	var lines []string
	for _, line := range strings.Split(text, "\n") {
		if trimmed := strings.TrimSpace(line); trimmed != "" && !strings.HasPrefix(trimmed, "--") {
			lines = append(lines, trimmed)
		}
	}
	var out []string
	for _, part := range strings.Split(strings.Join(lines, " "), ";") {
		if part = strings.TrimSpace(part); part != "" {
			out = append(out, part)
		}
	}
	return out
}

// onlyInsertIgnore: the file may add rows, never change or remove one (SC-013).
func onlyInsertIgnore(statements []string) bool {
	if len(statements) == 0 {
		return false
	}
	for _, s := range statements {
		if !strings.HasPrefix(strings.ToUpper(s), "INSERT IGNORE INTO ") {
			return false
		}
	}
	return true
}

// ensureForgeBoss writes Forge's creature rows once and checks that nothing
// else steers it (no AI, no script name).
func ensureForgeBoss(t *testing.T) {
	statements := sqlStatements(forgeBossSQL)
	if !onlyInsertIgnore(statements) {
		t.Fatal("sql/forge_boss_fight.sql may hold only INSERT IGNORE statements")
	}
	db, err := e2eharness.OpenWorldDB()
	if err != nil {
		t.Fatalf("world database: %v", err)
	}
	defer db.Close()
	for _, s := range statements {
		if _, err := db.Exec(s); err != nil {
			t.Fatalf("forge boss row: %v", err)
		}
	}
	var ai, script string
	if err := db.QueryRow("SELECT AIName, ScriptName FROM creature_template WHERE entry = ?", forgeBossEntry).Scan(&ai, &script); err != nil {
		t.Fatalf("forge boss row: %v", err)
	}
	if ai != "" || script != "" {
		t.Fatalf("creature %d has AIName %q / ScriptName %q; only forge_boss_fight.lua may steer it", forgeBossEntry, ai, script)
	}
}

// smsgMessageChat (0x096) carries both the script's answers and .lookup lines.
var forgeBossAnswer = regexp.MustCompile(`\[ForgeBoss\] ([a-z0-9]{1,10}) ([0-9]{1,3})`)

// forgeBossCount reads "[ForgeBoss] <action> <n>" for the wanted action, or -1.
func forgeBossCount(data []byte, action string) int {
	if !bytes.Contains(data, []byte("[ForgeBoss]")) {
		return -1
	}
	m := forgeBossAnswer.FindSubmatch(data)
	if m == nil || string(m[1]) != action {
		return -1
	}
	n, err := strconv.Atoi(string(m[2]))
	if err != nil {
		return -1
	}
	return n
}

// askChat sends a GM command and waits for the first chat packet that match accepts.
func askChat(bot *e2eharness.ScenarioBot, command string, match func([]byte) bool, timeout time.Duration) bool {
	found := make(chan struct{}, 1)
	cancel := bot.World.AddPacketHook(func(opcode uint16, data []byte) {
		if opcode == smsgMessageChat && match(data) {
			select {
			case found <- struct{}{}:
			default:
			}
		}
	})
	defer cancel()
	_ = bot.World.SendGMCommand(command)
	select {
	case <-found:
		return true
	case <-time.After(timeout):
		return false
	}
}

// worldserverKnowsForgeBoss: a creature row added while the worldserver runs
// is unknown to it until a restart (`.reload creature_template` reloads only
// known entries); `.lookup creature` searches what the worldserver has loaded.
func worldserverKnowsForgeBoss(bot *e2eharness.ScenarioBot) bool {
	marker := []byte(fmt.Sprintf("creature_entry:%d", forgeBossEntry))
	return askChat(bot, ".lookup creature Forge Test Boss", func(data []byte) bool {
		return bytes.Contains(data, marker)
	}, 5*time.Second)
}

// forgeBossCommand asks forge_boss_fight.lua for one action on the character.
func forgeBossCommand(bot *e2eharness.ScenarioBot, action, target string) bool {
	return askChat(bot, fmt.Sprintf(".forgeboss %s %s", action, target), func(data []byte) bool {
		return forgeBossCount(data, action) >= 1
	}, 5*time.Second)
}

// bossFight is the fight the fixture holds open for the plan.
type bossFight struct {
	guid   uint64
	target string
	phase  int
	dead   bool
}

// startBossFight spawns the boss beside the character (the summon put the bot
// there) and makes it attack the character in phase 1.
func startBossFight(t *testing.T, bot *e2eharness.ScenarioBot, target string) *bossFight {
	ensureForgeBoss(t)
	if !worldserverKnowsForgeBoss(bot) {
		t.Fatalf("Forge Test Boss (creature %d) is new to the realm: restart the worldserver once "+
			"(docker restart ac-worldserver), then run the plan again", forgeBossEntry)
	}
	guid, _ := bot.SpawnPersistent(t, forgeBossEntry, 20*time.Second)
	t.Cleanup(func() { removeLiveCorpse(t, bot, guid) })
	if !forgeBossCommand(bot, "engage", target) {
		t.Fatal("forge_boss_fight.lua did not engage the boss (is the script installed and mod-ale on?)")
	}
	return &bossFight{guid: guid, target: target, phase: 1}
}

type forgeBossStep struct {
	Action string `json:"action"`
	Value  string `json:"value"`
}

// isBossFightAction tells the command loop which commands are the fight's.
func isBossFightAction(data []byte) bool {
	var cmd forgeBossStep
	return json.Unmarshal(data, &cmd) == nil && cmd.Action == "forge_boss"
}

// runBossFightCommand performs one forge_boss step: "ok" or a short reason.
// The phases go forward only: phase_2, then phase_3, then kill.
func runBossFightCommand(t *testing.T, bot *e2eharness.ScenarioBot, data []byte, fight *bossFight, revive func()) string {
	var cmd forgeBossStep
	if fight == nil || json.Unmarshal(data, &cmd) != nil {
		return "bad_command"
	}
	if fight.dead {
		return "boss_dead"
	}
	switch cmd.Value {
	case "phase_2", "phase_3":
		phase := 2
		if cmd.Value == "phase_3" {
			phase = 3
		}
		if phase <= fight.phase {
			return "phase_order"
		}
		if !forgeBossCommand(bot, fmt.Sprintf("phase%d", phase), fight.target) {
			return "no_script_answer"
		}
		fight.phase = phase
		return "ok"
	case "kill":
		for deadline := time.Now().Add(20 * time.Second); time.Now().Before(deadline); time.Sleep(50 * time.Millisecond) {
			if hp, max := bot.UnitHP(fight.guid); max > 0 && hp == 0 {
				break
			}
			bot.Damage(t, fight.guid, 10_000_000)
		}
		bot.WaitUnitDead(t, fight.guid, 15*time.Second)
		fight.dead = true
		revive()
		return "ok"
	}
	return "unknown_value"
}
