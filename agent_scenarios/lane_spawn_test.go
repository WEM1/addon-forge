package main

import (
	"math"
	"os"
	"strings"
	"testing"
)

// FR-16.21: a lane's fixture clears, spawns and removes only creatures on its own spot. The
// harness's SpawnKillLootable and SpawnPersistent first delete every creature of the kind within
// 100 yards, which took lane 1's live corpse when lane 2 spawned (runs ebadf19d6be3, 35ebc11f10a1).
func TestLaneFixtureTouchesOnlyItsOwnSpot(t *testing.T) {
	type spot struct{ x, y float64 }
	spots := []spot{{laneStartX, laneStartY}}
	for lane := 2; lane <= 40; lane++ {
		x, y, _ := laneSpot(lane)
		spots = append(spots, spot{x, y})
	}
	closest := math.Inf(1)
	for i, a := range spots {
		for _, b := range spots[i+1:] {
			closest = math.Min(closest, math.Hypot(a.x-b.x, a.y-b.y))
		}
	}
	if 2*ownSpotRadius >= closest {
		t.Fatalf("own-spot radius %d reaches another lane's spot (closest spots %.1f yards apart)", ownSpotRadius, closest)
	}
	source, err := os.ReadFile("loot_roll_test.go")
	if err != nil {
		t.Fatal(err)
	}
	for _, call := range []string{"bot.SpawnKillLootable(", "bot.SpawnPersistent(", "DespawnNearbyEntry(t, creature, 100"} {
		if strings.Contains(string(source), call) {
			t.Errorf("the loot fixture calls %s, which clears 100 yards around the bot", call)
		}
	}
}
