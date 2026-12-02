package main

import (
	"testing"

	"github.com/azerothcore/AzerothGhost/client"
)

// TestOnlyTheFixtureItemReachesTheThreshold needs no realm (FR-10.15): a
// corpse with another uncommon or better drop must be killed again, because a
// plan's roll could land on that drop instead (release of 2026-10-26).
func TestOnlyTheFixtureItemReachesTheThreshold(t *testing.T) {
	quality := map[uint32]int{20513: 2, 7078: 2, 22527: 1, 20656: 3}
	clean := []client.LootItem{{Index: 0, ItemID: 20513}, {Index: 1, ItemID: 22527}}
	if extra := extraDrops(clean, 20513, quality, 2); len(extra) != 0 {
		t.Errorf("a grey or white extra must not count: %v", extra)
	}
	dirty := []client.LootItem{{Index: 0, ItemID: 7078}, {Index: 1, ItemID: 20513}, {Index: 2, ItemID: 20656}}
	if extra := extraDrops(dirty, 20513, quality, 2); len(extra) != 2 || extra[0] != 7078 || extra[1] != 20656 {
		t.Errorf("uncommon and rare extras must count: %v", extra)
	}
	unknown := []client.LootItem{{Index: 0, ItemID: 20513}, {Index: 1, ItemID: 99999}}
	if extra := extraDrops(unknown, 20513, quality, 2); len(extra) != 1 {
		t.Errorf("an item of unknown quality must count, so the corpse is never trusted blindly: %v", extra)
	}
	if extra := extraDrops([]client.LootItem{{ItemID: 22527}}, 20513, quality, 2); len(extra) != 1 || extra[0] != 20513 {
		t.Errorf("a corpse without the fixture item must be rejected: %v", extra)
	}
}

// TestItemCleanupSendsOnlyFixedRemovals needs no realm (FR-10.18, SC-014): the
// cleanup removes only the fixture's own items, with fixed commands.
func TestItemCleanupSendsOnlyFixedRemovals(t *testing.T) {
	got := fixtureItemCleanupCommands(fixtureItems, fixtureItemRemoveCount)
	want := []string{".additem 20513 -200", ".additem 17922 -200"}
	if len(got) != len(want) {
		t.Fatalf("commands = %v, want %v", got, want)
	}
	for i := range want {
		if got[i] != want[i] {
			t.Fatalf("command %d = %q, want %q", i, got[i], want[i])
		}
	}
}

// TestBagSweepRemovesOnlyLootFromTheBags needs no realm (FR-10.20, SC-014):
// loot of uncommon or better quality leaves the backpack and the equipped bags;
// worn items, containers, quest items, grey and white items, unknown items, the
// bank and the keyring stay.
func TestBagSweepRemovesOnlyLootFromTheBags(t *testing.T) {
	const bagGUID, bankBagGUID = 9001, 9002
	items := []bagItem{
		{GUID: 1, Entry: 50000, Count: 1, Bag: 0, Slot: 5},            // worn: helm
		{GUID: 2, Entry: 4500, Count: 1, Bag: 0, Slot: 19},            // an equipped bag
		{GUID: bagGUID, Entry: 4501, Count: 1, Bag: 0, Slot: 20},      // another equipped bag
		{GUID: 3, Entry: 50415, Count: 1, Bag: 0, Slot: 23},           // epic in the backpack
		{GUID: 4, Entry: 50415, Count: 1, Bag: bagGUID, Slot: 0},      // a second copy in a bag
		{GUID: 5, Entry: 20513, Count: 3, Bag: bagGUID, Slot: 4},      // uncommon stack in a bag
		{GUID: 6, Entry: 50000, Count: 1, Bag: 0, Slot: 24},           // a copy of the worn helm
		{GUID: 7, Entry: 6948, Count: 1, Bag: 0, Slot: 25},            // Hearthstone (white)
		{GUID: 8, Entry: 4502, Count: 1, Bag: 0, Slot: 26},            // a spare container (uncommon)
		{GUID: 9, Entry: 50274, Count: 1, Bag: 0, Slot: 27},           // a quest item
		{GUID: 10, Entry: 77777, Count: 1, Bag: 0, Slot: 28},          // unknown quality
		{GUID: 11, Entry: 50363, Count: 1, Bag: 0, Slot: 40},          // bank slot
		{GUID: bankBagGUID, Entry: 4503, Count: 1, Bag: 0, Slot: 67}, // a bank bag
		{GUID: 12, Entry: 50365, Count: 1, Bag: bankBagGUID, Slot: 0}, // inside the bank bag
		{GUID: 13, Entry: 50366, Count: 1, Bag: 0, Slot: 86},          // keyring
	}
	kinds := map[uint32]itemKind{
		50000: {Quality: 4, Class: 4}, 4500: {Quality: 1, Class: 1}, 4501: {Quality: 2, Class: 1},
		50415: {Quality: 4, Class: 2}, 20513: {Quality: 2, Class: 15}, 6948: {Quality: 1, Class: 15},
		4502: {Quality: 2, Class: 1}, 50274: {Quality: 4, Class: 12}, 50363: {Quality: 4, Class: 4},
		4503: {Quality: 2, Class: 1}, 50365: {Quality: 4, Class: 4}, 50366: {Quality: 4, Class: 13},
	}
	got := bagSweepCommands(items, kinds)
	want := []string{".additem 20513 -3", ".additem 50415 -2"}
	if len(got) != len(want) {
		t.Fatalf("commands = %v, want %v", got, want)
	}
	for i := range want {
		if got[i] != want[i] {
			t.Fatalf("command %d = %q, want %q", i, got[i], want[i])
		}
	}
	if extra := bagSweepCommands(nil, kinds); len(extra) != 0 {
		t.Errorf("empty bags send nothing: %v", extra)
	}
}
