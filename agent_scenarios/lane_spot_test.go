package main

import (
	"math"
	"strings"
	"testing"
)

// FR-16.21: lane k > 1 kills its creature on its own spot, 30 yards from every other lane's.
func TestEveryLaneHasItsOwnSpot(t *testing.T) {
	if _, _, moved := laneSpot(1); moved {
		t.Fatal("lane 1 keeps the Northshire start spot")
	}
	if _, _, moved := laneSpot(41); moved {
		t.Fatal("lanes end at 40")
	}
	type spot struct{ x, y float64 }
	var spots []spot
	for lane := 2; lane <= 40; lane++ {
		x, y, moved := laneSpot(lane)
		if !moved {
			t.Fatalf("lane %d has no spot", lane)
		}
		spots = append(spots, spot{x, y})
	}
	start := spot{laneStartX, laneStartY}
	for i, a := range append(spots, start) {
		for _, b := range append(spots, start)[i+1:] {
			if d := math.Hypot(a.x-b.x, a.y-b.y); d < 29.9 {
				t.Fatalf("spots %v and %v are only %.1f yards apart", a, b, d)
			}
		}
	}
}

// FR-16.21: fixtures of two lanes start at the same moment; the harness names a bot after its
// prefix and the clock, so each lane needs a prefix whose first three letters differ (run 4edaeaadbe54).
func TestEveryLaneHasItsOwnBotPrefix(t *testing.T) {
	seen := map[string]int{}
	for lane := 1; lane <= 40; lane++ {
		prefix := lanePrefix(lane)
		if len(prefix) != 5 {
			t.Fatalf("lane %d prefix %q: accounts must stay within 16 characters", lane, prefix)
		}
		for _, c := range prefix {
			if !(c >= 'a' && c <= 'z' || c >= 'A' && c <= 'Z') {
				t.Fatalf("lane %d prefix %q: character names take letters only", lane, prefix)
			}
		}
		if other, ok := seen[prefix[:3]]; ok {
			t.Fatalf("lanes %d and %d share %q", other, lane, prefix[:3])
		}
		seen[prefix[:3]] = lane
	}
	if lanePrefix(1) != "FLoot" || lanePrefix(0) != "FLoot" {
		t.Fatal("lane 1 and plans without a lane keep FLoot")
	}
}

// FR-16.20: Forge fills {bot} with the first three letters of the lane's bot name; the same table
// is in tests/test_lanes.py (scenario_plan.bot_name_start).
func TestBotNameStartMatchesForge(t *testing.T) {
	want := map[int]string{0: "Flo", 1: "Flo", 2: "Faa", 3: "Fab", 27: "Faz", 28: "Fba", 40: "Fbm"}
	for lane, start := range want {
		p := lanePrefix(lane)
		got := strings.ToUpper(p[:1]) + strings.ToLower(p[1:3])
		if got != start {
			t.Fatalf("lane %d: bot names start %q, Forge expects %q", lane, got, start)
		}
	}
}
