package main

import (
	"bytes"
	"compress/zlib"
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
	if b, ok := iccBosses["lord_marrowgar"]; !ok || b.entry != 36612 || b.tele != "" || len(iccBosses) != 3 {
		t.Fatalf("bosses: %v", iccBosses)
	}
	if got := iccBossTeleCommand("Test", iccBosses["festergut"]); got != ".tele name Test BossFestergut" {
		t.Fatalf("festergut tele: %q", got)
	}
	if iccBosses["rotface"].entry != 36627 || iccBossTeleCommand("Test", iccBosses["lord_marrowgar"]) != "" ||
		iccBossTeleCommand("Test .gm", iccBosses["rotface"]) != "" {
		t.Fatal("tele commands")
	}
	if !isQuestAction([]byte(`{"action":"quest_add","name":"shadowmourne_blood"}`)) || isQuestAction([]byte(`{"action":"boss_kill"}`)) {
		t.Fatal("only quest_add is shared with the instance")
	}
	if !isInstanceAction([]byte(`{"action":"instance_boss_kill","name":"lord_marrowgar"}`)) ||
		isInstanceAction([]byte(`{"action":"boss_kill","name":"lord_marrowgar"}`)) {
		t.Fatal("only instance_boss_kill is an instance action")
	}
}

// TestCreatureGUIDReadsTheBossFromAnUpdate: plain and compressed packets (FR-10.25).
func TestCreatureGUIDReadsTheBossFromAnUpdate(t *testing.T) {
	const festergut = uint64(0xF130008F120001A4)
	body := append([]byte{1, 0, 0, 0, 2}, 0xA4, 0x01, 0x00, 0x12, 0x8F, 0x00, 0x30, 0xF1, 9, 0, 0, 0)
	var packed bytes.Buffer
	packed.Write([]byte{byte(len(body)), 0, 0, 0})
	w := zlib.NewWriter(&packed)
	_, _ = w.Write(body)
	_ = w.Close()
	if creatureGUID(smsgUpdateObject, body, 36626) != festergut || creatureGUID(smsgCompressedUpdate, packed.Bytes(), 36626) != festergut {
		t.Fatal("the boss is not found")
	}
	if creatureGUID(smsgUpdateObject, body, 36627) != 0 || creatureGUID(0x123, body, 36626) != 0 ||
		creatureGUID(smsgCompressedUpdate, []byte{1, 2, 3, 4, 5, 6}, 36626) != 0 {
		t.Fatal("found in the wrong packet")
	}
	kill := append(make([]byte, 8), 0xA4, 0x01, 0x00, 0x12, 0x8F, 0x00, 0x30, 0xF1)
	if killedUnit(smsgPartyKillLog, kill) != festergut || killedUnit(smsgPartyKillLog, kill[:15]) != 0 || killedUnit(0x123, kill) != 0 {
		t.Fatal("kill message")
	}
}
