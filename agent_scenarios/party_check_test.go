package main

import "testing"

func TestPartyPeerCountIsOneToFour(t *testing.T) {
	for _, good := range []string{"1", "4"} {
		if n, err := partyPeerCount(good); err != nil || n < 1 || n > 4 {
			t.Fatalf("partyPeerCount(%q) = %d, %v", good, n, err)
		}
	}
	for _, bad := range []string{"", "0", "5", "-1", "two"} {
		if _, err := partyPeerCount(bad); err == nil {
			t.Fatalf("partyPeerCount(%q) accepted", bad)
		}
	}
}
