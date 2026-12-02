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
