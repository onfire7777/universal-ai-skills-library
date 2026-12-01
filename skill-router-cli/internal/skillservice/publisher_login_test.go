package skillservice

import (
	"context"
	"io"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
)

func TestPublisherLoginReusesChatGPTSession(t *testing.T) {
	if runtime.GOOS == "windows" {
		t.Skip("POSIX fixture")
	}
	dir := t.TempDir()
	t.Setenv("PATH", dir)
	marker := filepath.Join(dir, "login-called")
	t.Setenv("LOGIN_MARKER", marker)
	script := "#!/bin/sh\nif [ \"$1 $2\" = 'login status' ];then echo \"$LOGIN_STATUS\" >&2;exit 0;fi\nif [ \"$1\" = 'login' ];then echo login >> \"$LOGIN_MARKER\";exit 0;fi\nexit 99\n"
	if err := os.WriteFile(filepath.Join(dir, "codex"), []byte(script), 0700); err != nil {
		t.Fatal(err)
	}
	t.Setenv("LOGIN_STATUS", "Logged in using ChatGPT")
	if err := SignInCodex(context.Background(), nil, io.Discard); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(marker); !os.IsNotExist(err) {
		t.Fatal("existing ChatGPT session triggered login")
	}
	t.Setenv("LOGIN_STATUS", "Logged in using an API key")
	if err := SignInCodex(context.Background(), nil, io.Discard); err != nil {
		t.Fatal(err)
	}
	b, err := os.ReadFile(marker)
	if err != nil || strings.TrimSpace(string(b)) != "login" {
		t.Fatal("ChatGPT login was not initiated")
	}
}
