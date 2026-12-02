package main

import (
	"fmt"
	"os"
	"strconv"
	"testing"
	"time"

	"github.com/azerothcore/AzerothGhost/e2e/e2eharness"
)

// partyPeerCount reads FORGE_PEER_COUNT: the party fixture takes 1-4 bots (FR-10.11).
func partyPeerCount(value string) (int, error) {
	count, err := strconv.Atoi(value)
	if err != nil || count < 1 || count > 4 {
		return 0, fmt.Errorf("FORGE_PEER_COUNT must be 1-4, got %q", value)
	}
	return count, nil
}

// TestPartyFixture puts the graphical character into one party with 1-4 bots
// (REQUIREMENTS.md FR-10.11) and holds it until Forge releases the fixture.
// The first bot leads: it dissolves the character's old group, summons it and
// invites it, as master_loot does (FR-10.17); the other bots join after it.
func TestPartyFixture(t *testing.T) {
	target, ready, release := os.Getenv("FORGE_TARGET_CHARACTER"), os.Getenv("FORGE_PEER_READY"), os.Getenv("FORGE_PEER_RELEASE")
	if !safeName.MatchString(target) || ready == "" || release == "" {
		t.Fatal("invalid party fixture settings")
	}
	count, err := partyPeerCount(os.Getenv("FORGE_PEER_COUNT"))
	if err != nil {
		t.Fatal(err)
	}
	lane, _ := strconv.Atoi(os.Getenv("FORGE_LANE"))
	bots := e2eharness.NewScenario(t, e2eharness.ScenarioOpts{Prefix: lanePrefix(lane), Race: e2eharness.RaceHuman,
		Class: e2eharness.ClassWarrior, Level: 20, Count: count})
	if len(bots) != count {
		t.Fatalf("harness created %d bots, requested %d", len(bots), count)
	}
	leader := bots[0]
	names := make([]string, 0, count)
	for _, bot := range bots {
		if !safeName.MatchString(bot.Name) {
			t.Fatal("harness returned an invalid bot name")
		}
		names = append(names, bot.Name)
	}
	// AC-02: the group is gone when the plan ends. Registered after NewScenario,
	// so it runs before the harness logs the bots out.
	t.Cleanup(func() {
		for _, bot := range bots {
			_ = bot.World.GroupLeave()
		}
		leader.GM(t, ".group disband "+target)
	})
	leader.GM(t, ".group disband "+target)
	leader.GM(t, ".revive "+target)
	leader.GM(t, ".summon "+target)
	for _, bot := range bots[1:] {
		bot.GM(t, ".appear "+leader.Name)
		bot.FlushWorld(t)
	}
	invite := func() {
		if err := leader.World.GroupInvite(target); err != nil {
			t.Fatalf("group invite: %v", err)
		}
	}
	invite()
	if err := writeStateAtomic(ready, map[string]any{"status": "invite_sent", "bot": leader.Name}); err != nil {
		t.Fatalf("could not publish invite readiness: %v", err)
	}
	// A summon across maps shows a loading screen, which drops the invite: ask again.
	for deadline, next := time.Now().Add(45*time.Second), time.Now().Add(8*time.Second); time.Now().Before(deadline); {
		if g := leader.GroupState(); g.InGroup && g.MemberCount >= 2 {
			break
		}
		if time.Now().After(next) {
			invite()
			next = time.Now().Add(8 * time.Second)
		}
		time.Sleep(200 * time.Millisecond)
	}
	if g := leader.WaitGroupList(t, true, 2, 2*time.Second); g.MemberCount < 2 {
		t.Fatal("graphical character did not join the party")
	}
	if count > 1 {
		e2eharness.FormParty(t, leader, bots[1:]...)
	}
	group := leader.WaitGroupList(t, true, count+1, 15*time.Second)
	if group.MemberCount < count+1 {
		t.Fatalf("party has %d members, expected %d", group.MemberCount, count+1)
	}
	if err := writeStateAtomic(ready, map[string]any{"status": "party_ready", "names": names, "count": count}); err != nil {
		t.Fatalf("could not publish party readiness: %v", err)
	}
	// The session's own limit (FR-16.14) ends a plan first.
	for deadline := time.Now().Add(400 * time.Second); time.Now().Before(deadline); {
		if _, err := os.Stat(release); err == nil {
			return
		}
		time.Sleep(200 * time.Millisecond)
	}
	t.Fatal("party fixture was not released")
}
