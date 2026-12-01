package authreport

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
)

func TestReportNeverExecutesUnknownCLI(t *testing.T) {
	r, err := Build(context.Background(), Options{Kind: "cli", Name: "arbitrary-executable", Check: true})
	if err != nil || len(r.Entries) != 1 || r.Entries[0].Status != "unknown" {
		t.Fatalf("unexpected result %v, %v", r, err)
	}
	if _, err := Build(context.Background(), Options{Name: "a-provider", Check: true}); err == nil {
		t.Fatal("a targeted live check requires an interface kind")
	}
}
func TestNativeAuthProbesRedactOutputAndDistinguishFailures(t *testing.T) {
	if runtime.GOOS == "windows" {
		t.Skip("POSIX fixture")
	}
	dir := t.TempDir()
	t.Setenv("PATH", dir)
	for _, tc := range []struct {
		output string
		code   string
		status string
	}{
		{"Logged in using ChatGPT fixture-private", "0", "authenticated"},
		{"Logged in using an API key fixture-private", "0", "api-key-session"},
		{"Not logged in fixture-private", "1", "sign-in-required"},
		{"Connection timed out fixture-private", "1", "unconfirmed"},
	} {
		script := "#!/bin/sh\n[ \"$1 $2\" = 'login status' ] || exit 9\necho '" + tc.output + "' >&2\nexit " + tc.code + "\n"
		if err := os.WriteFile(filepath.Join(dir, "codex"), []byte(script), 0700); err != nil {
			t.Fatal(err)
		}
		r, err := Build(context.Background(), Options{Kind: "cli", Name: "codex", Check: true})
		if err != nil || len(r.Entries) != 1 {
			t.Fatal(r, err)
		}
		if r.Entries[0].Status != tc.status {
			t.Fatal(r.Entries[0])
		}
		b, _ := json.Marshal(r)
		if strings.Contains(string(b), "fixture-private") {
			t.Fatal("probe disclosed publisher output")
		}
	}
}
func TestHostInventoryDisclosesOnlyConnectionState(t *testing.T) {
	if runtime.GOOS == "windows" {
		t.Skip("POSIX fixture")
	}
	dir := t.TempDir()
	t.Setenv("PATH", dir)
	script := "#!/bin/sh\n[ \"$1 $2 $3\" = 'mcp list --json' ] || exit 9\necho '[{\"name\":\"private-example\",\"enabled\":true,\"auth_status\":\"o_auth\",\"transport\":{\"url\":\"fixture-secret\"}}]'\n"
	if err := os.WriteFile(filepath.Join(dir, "codex"), []byte(script), 0700); err != nil {
		t.Fatal(err)
	}
	r, err := Build(context.Background(), Options{Kind: "mcp", Name: "private-example", Host: true})
	if err != nil || len(r.Entries) != 1 || r.Entries[0].Status != "host-reports-oauth" {
		t.Fatal(r, err)
	}
	b, _ := json.Marshal(r)
	if strings.Contains(string(b), "fixture-secret") {
		t.Fatal("exposed host transport")
	}
}
