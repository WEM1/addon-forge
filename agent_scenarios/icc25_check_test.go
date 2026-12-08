package main

import (
	"reflect"
	"testing"
)

// TestIcc25InstanceSendsOnlyFixedCommands needs no realm (FR-10.23, SC-014): the
// level change, the unbind and the boss all come from the fixture itself.
func TestIcc25InstanceSendsOnlyFixedCommands(t *testing.T) {
	if up := raiseLevelCommand("Test", 20, 80); up != ".character level Test 80" {
		t.Fatalf("level command: %q", up)
	}
	if raiseLevelCommand("Test", 80, 80) != "" {
		t.Fatal("a level-80 character is left as it is")
	}
	if up := raiseLevelCommand("Test; .server shutdown", 20, 80); up != "" {
		t.Fatal("a name that is not a character name gets no command")
	}
	if iccEnterCommand("Test") != ".tele name Test ICCInstance" || iccEnterCommand("Test ICC") != "" {
		t.Fatal("enter command")
	}
	want := []string{".instance unbind 631 1 Test", ".instance unbind 631 1"}
	if got := iccUnbindCommands("Test"); !reflect.DeepEqual(got, want) {
		t.Fatalf("unbind commands: %q", got)
	}
	if iccUnbindCommands(".gm on") != nil {
		t.Fatal("a bad name gets no unbind")
	}
	if b, ok := iccBosses["lord_marrowgar"]; !ok || b.entry != 36612 || len(iccBosses) != 1 {
		t.Fatalf("bosses: %v", iccBosses)
	}
	if !isInstanceAction([]byte(`{"action":"instance_boss_kill","name":"lord_marrowgar"}`)) ||
		isInstanceAction([]byte(`{"action":"boss_kill","name":"lord_marrowgar"}`)) {
		t.Fatal("only instance_boss_kill is an instance action")
	}
}
