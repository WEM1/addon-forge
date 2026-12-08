package main

import (
	"bytes"
	_ "embed"
	"fmt"
	"testing"
	"time"

	"github.com/azerothcore/AzerothGhost/e2e/e2eharness"
)

// The loot bosses (FR-10.22): master_loot and boe_loot kill a boss, not trash,
// so addons that track only boss loot (RaidLedger FR-RL-074) can be tested.

//go:embed sql/forge_loot_bosses.sql
var lootBossSQL string

// lootBosses maps each loot boss to its English name and the one item it drops.
var lootBosses = map[uint32]struct {
	name string
	item uint32
}{
	9500002: {"Forge Loot Boss", e2eharness.ItemGroupLootFixture},
	9500003: {"Forge BoE Boss", boeLootItem},
}

const (
	lootBossEntry uint32 = 9500002
	boeBossEntry  uint32 = 9500003
)

// ensureLootBoss writes Forge's loot bosses once, checks that nothing steers
// them and that each drops only its own item, and that the worldserver has
// loaded the boss (a new creature row needs one restart).
func ensureLootBoss(t *testing.T, bot *e2eharness.ScenarioBot, entry uint32) {
	statements := sqlStatements(lootBossSQL)
	if !onlyInsertIgnore(statements) {
		t.Fatal("sql/forge_loot_bosses.sql may hold only INSERT IGNORE statements")
	}
	db, err := e2eharness.OpenWorldDB()
	if err != nil {
		t.Fatalf("world database: %v", err)
	}
	defer db.Close()
	for _, s := range statements {
		if _, err := db.Exec(s); err != nil {
			t.Fatalf("loot boss row: %v", err)
		}
	}
	boss := lootBosses[entry]
	var ai, script string
	var lootID uint32
	if err := db.QueryRow("SELECT AIName, ScriptName, lootid FROM creature_template WHERE entry = ?", entry).Scan(&ai, &script, &lootID); err != nil {
		t.Fatalf("loot boss row: %v", err)
	}
	if ai != "" || script != "" || lootID != entry {
		t.Fatalf("creature %d has AIName %q, ScriptName %q, lootid %d; Forge's loot boss must have none and its own loot", entry, ai, script, lootID)
	}
	var rows int
	var item uint32
	var chance float64
	if err := db.QueryRow("SELECT COUNT(*), MAX(Item), MAX(Chance) FROM creature_loot_template WHERE Entry = ?", entry).Scan(&rows, &item, &chance); err != nil || rows != 1 || item != boss.item || chance < 100 {
		t.Fatalf("creature %d must drop only item %d at 100 %% (rows %d, item %d, chance %.0f, %v)", entry, boss.item, rows, item, chance, err)
	}
	marker := []byte(fmt.Sprintf("creature_entry:%d", entry))
	if !askChat(bot, ".lookup creature "+boss.name, func(data []byte) bool { return bytes.Contains(data, marker) }, 5*time.Second) {
		t.Fatalf("%s (creature %d) is new to the realm: restart the worldserver once "+
			"(docker restart ac-worldserver), then run the plan again", boss.name, entry)
	}
}
