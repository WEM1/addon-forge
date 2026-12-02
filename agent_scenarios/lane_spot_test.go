package main

import (
	"math"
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
