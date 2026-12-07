package main

import (
	"strconv"
	"strings"
	"testing"
)

// FR-10.22: the loot bosses' SQL only adds rows, names both bosses as rank 3
// without AI or script, and gives each exactly its own item.
func TestLootBossesAreFixedBossesWithOneItemEach(t *testing.T) {
	statements := sqlStatements(lootBossSQL)
	if !onlyInsertIgnore(statements) {
		t.Fatalf("only INSERT IGNORE allowed, got %q", statements)
	}
	loot := 0
	for _, s := range statements {
		if strings.Contains(s, "creature_template (") && !strings.Contains(s, ", 3, 6, 1, 0.01, 1, 0, ") {
			t.Errorf("a loot boss must be rank 3 with almost no damage: %s", s)
		}
		if strings.Contains(s, "creature_loot_template") {
			loot++
		}
	}
	if loot != 2 {
		t.Fatalf("want one loot row per boss, got %d", loot)
	}
	for entry, boss := range lootBosses {
		found := false
		for _, s := range statements {
			if strings.Contains(s, "creature_loot_template") && strings.Contains(s, "VALUES ("+itoa(entry)+", "+itoa(boss.item)+", 0, 100,") {
				found = true
			}
		}
		if !found {
			t.Errorf("boss %d must drop item %d at 100 %%", entry, boss.item)
		}
	}
}

func itoa(n uint32) string { return strconv.FormatUint(uint64(n), 10) }
