package main

import (
	"os"
	"path/filepath"
	"runtime"
	"testing"
	"time"
)

// TestStateFileSurvivesABrieflyHeldTarget needs no realm. On Windows a rename
// onto a file another process holds open fails with "Access is denied" (live
// run 5340b29bd823 lost its master_loot fixture that way). The handshake file
// must still be published once the other side lets go.
func TestStateFileSurvivesABrieflyHeldTarget(t *testing.T) {
	path := filepath.Join(t.TempDir(), "ready.json")
	if err := os.WriteFile(path, []byte("{}"), 0600); err != nil {
		t.Fatal(err)
	}
	held, err := os.Open(path) // Go opens files without delete sharing on Windows
	if err != nil {
		t.Fatal(err)
	}
	go func() {
		time.Sleep(300 * time.Millisecond)
		held.Close()
	}()
	if err := writeStateAtomic(path, map[string]any{"status": "master_loot_ready"}); err != nil {
		t.Fatalf("state not published: %v", err)
	}
	data, err := os.ReadFile(path)
	if err != nil || string(data) != `{"status":"master_loot_ready"}` {
		t.Fatalf("got %q, %v", data, err)
	}
	if runtime.GOOS != "windows" {
		t.Log("the held-file refusal only exists on Windows; elsewhere this checks the plain write")
	}
}
