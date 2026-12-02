package main

import "testing"

// TestBossActionsSpawnOnlyFixedEntries needs no realm (FR-10.19, SC-014): a
// plan's name maps to the fixture's own IDs, and nothing else is spawned.
func TestBossActionsSpawnOnlyFixedEntries(t *testing.T) {
	cases := []struct {
		cmd    bossCommand
		ids    []uint32
		reason string
	}{
		{bossCommand{Action: "boss_kill", Name: "blood_prince_council"}, []uint32{37972, 37973, 37970}, ""},
		{bossCommand{Action: "boss_kill", Name: "lord_marrowgar"}, []uint32{36612}, ""},
		{bossCommand{Action: "boss_kill", Name: "36612"}, nil, "unknown_boss"},
		{bossCommand{Action: "boss_spawn", Name: "gunship_battle", Faction: "Alliance"}, []uint32{36948}, ""},
		{bossCommand{Action: "boss_spawn", Name: "gunship_battle", Faction: "Horde"}, []uint32{36939}, ""},
		{bossCommand{Action: "boss_spawn", Name: "gunship_battle", Faction: ".npc add 1"}, nil, "bad_faction"},
		{bossCommand{Action: "chest_spawn", Name: "gunship_armory", Faction: "Alliance"}, []uint32{201873}, ""},
		{bossCommand{Action: "chest_spawn", Name: "gunship_armory", Faction: "Horde"}, []uint32{202178}, ""},
		{bossCommand{Action: "chest_spawn", Name: "deathbringers_cache", Faction: "Horde"}, []uint32{202239}, ""},
		{bossCommand{Action: "chest_spawn", Name: "dreamwalker_cache", Faction: "Alliance"}, []uint32{201959}, ""},
		{bossCommand{Action: "chest_spawn", Name: "201959", Faction: "Alliance"}, nil, "unknown_chest"},
		{bossCommand{Action: "gobject_add", Name: "dreamwalker_cache"}, nil, "unknown_action"},
	}
	for _, c := range cases {
		ids, reason := bossEntries(c.cmd)
		if reason != c.reason || len(ids) != len(c.ids) {
			t.Fatalf("%+v: got %v %q, want %v %q", c.cmd, ids, reason, c.ids, c.reason)
		}
		for i := range ids {
			if ids[i] != c.ids[i] {
				t.Fatalf("%+v: got %v, want %v", c.cmd, ids, c.ids)
			}
		}
	}
	if !isBossAction([]byte(`{"action":"chest_spawn","name":"gunship_armory"}`)) || isBossAction([]byte(`{"action":"roll"}`)) {
		t.Fatal("boss actions must be told apart from the peer actions")
	}
}

// TestTheChestStandsBesideTheCharacter needs no realm (FR-10.19, live run
// 47a5809c3f0b): a chest at the character's feet stays in the middle of the
// screen, under an addon's window, wherever the camera turns; it stands a few
// yards away, inside the opening spells' 5-yard range.
func TestTheChestStandsBesideTheCharacter(t *testing.T) {
	x, y := chestSpot(100, 200)
	if d := (x-100)*(x-100) + (y-200)*(y-200); d < 2.5*2.5 || d > 4.5*4.5 {
		t.Fatalf("chest at (%v, %v): %v yards squared from the character", x, y, d)
	}
}

// TestTheChestUnlockAnswerIsReadFromTheScriptsMessage needs no realm (FR-10.19):
// only the server script's own answer counts, and "unlocked 0" is no unlock.
func TestTheChestUnlockAnswerIsReadFromTheScriptsMessage(t *testing.T) {
	cases := map[string]int{
		"\x00\x00[ForgeChest] unlocked 1\x00": 1,
		"[ForgeChest] unlocked 0":             0,
		"[ForgeChest] loaded":                 -1,
		"Test says: unlocked 5":               -1,
	}
	for text, want := range cases {
		if got := unlockedCount([]byte(text)); got != want {
			t.Fatalf("%q: got %d, want %d", text, got, want)
		}
	}
}
