package main

import (
	"reflect"
	"testing"
)

// TestIcc25InstanceSendsOnlyFixedCommands needs no realm (FR-10.23, SC-014): the
// level change, the unbind and the boss all come from the fixture itself.
func TestIcc25InstanceSendsOnlyFixedCommands(t *testing.T) {
	up, down := iccLevelCommands("Test", 20)
	if up != ".character level Test 80" || down != ".character level Test 20" {
		t.Fatalf("level commands: %q %q", up, down)
	}
	if up, down := iccLevelCommands("Test", 80); up != "" || down != "" {
		t.Fatal("a level-80 character is left as it is")
	}
	if up, _ := iccLevelCommands("Test; .server shutdown", 20); up != "" {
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
