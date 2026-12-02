package main

import (
	"strings"
	"testing"
)

// TestForgeBossSQLOnlyAddsRows needs no realm (FR-10.8, SC-013): the reviewed
// SQL file adds Forge's creature with INSERT IGNORE and changes nothing else.
func TestForgeBossSQLOnlyAddsRows(t *testing.T) {
	statements := sqlStatements(forgeBossSQL)
	if len(statements) != 3 || !onlyInsertIgnore(statements) {
		t.Fatalf("want 3 INSERT IGNORE statements, got %q", statements)
	}
	for _, s := range statements {
		if !strings.Contains(s, "9500001") {
			t.Fatalf("statement does not name Forge's entry: %q", s)
		}
	}
	for _, bad := range [][]string{
		{"DELETE FROM creature_template WHERE entry = 9500001"},
		{"INSERT IGNORE INTO creature_template VALUES (1)", "UPDATE creature_template SET name = 'x'"},
		{"REPLACE INTO creature_template VALUES (9500001)"},
		{},
	} {
		if onlyInsertIgnore(bad) {
			t.Fatalf("accepted %q", bad)
		}
	}
	if got := sqlStatements("-- note\nINSERT IGNORE INTO a\n  VALUES (1);\n\nINSERT IGNORE INTO b VALUES (2);\n"); len(got) != 2 ||
		got[0] != "INSERT IGNORE INTO a VALUES (1)" {
		t.Fatalf("split: %q", got)
	}
}

// TestForgeBossAnswersAreReadExactly: only the script's own answer for the
// asked action counts.
func TestForgeBossAnswersAreReadExactly(t *testing.T) {
	cases := []struct {
		text, action string
		want         int
	}{
		{"\x00[ForgeBoss] engage 1\x00", "engage", 1},
		{"[ForgeBoss] phase2 1", "phase2", 1},
		{"[ForgeBoss] phase2 0", "phase2", 0},
		{"[ForgeBoss] phase2 1", "phase3", -1},
		{"[ForgeChest] unlocked 1", "engage", -1},
		{"[ForgeBoss] unknown 0", "engage", -1},
	}
	for _, c := range cases {
		if got := forgeBossCount([]byte(c.text), c.action); got != c.want {
			t.Errorf("%q/%s: got %d, want %d", c.text, c.action, got, c.want)
		}
	}
}

// TestForgeBossStepsGoForwardOnly needs no realm: a phase step that does not
// move the fight forward, or a step after the kill, is refused before the bot acts.
func TestForgeBossStepsGoForwardOnly(t *testing.T) {
	fight := &bossFight{target: "Testchar", phase: 2}
	if got := runBossFightCommand(t, nil, []byte(`{"action":"forge_boss","value":"phase_2"}`), fight, func() {}); got != "phase_order" {
		t.Fatalf("repeated phase_2: %s", got)
	}
	if got := runBossFightCommand(t, nil, []byte(`{"action":"forge_boss","value":"heal"}`), fight, func() {}); got != "unknown_value" {
		t.Fatalf("unknown value: %s", got)
	}
	fight.dead = true
	if got := runBossFightCommand(t, nil, []byte(`{"action":"forge_boss","value":"phase_3"}`), fight, func() {}); got != "boss_dead" {
		t.Fatalf("after kill: %s", got)
	}
	if got := runBossFightCommand(t, nil, []byte(`{"action":"forge_boss","value":"kill"}`), nil, func() {}); got != "bad_command" {
		t.Fatalf("no fight: %s", got)
	}
	if !isBossFightAction([]byte(`{"action":"forge_boss","value":"kill"}`)) || isBossFightAction([]byte(`{"action":"boss_kill"}`)) {
		t.Fatal("isBossFightAction")
	}
}
