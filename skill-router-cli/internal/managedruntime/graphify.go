package managedruntime

import (
	"context"
	"crypto/sha256"
	_ "embed"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
)

//go:embed graphify.lock
var graphifyLock []byte

// Graphify's CLI and language parsers remain in the router's private environment.
// The upstream client installer is a separate operation and isn't needed for GSD queries.
func graphifyCommand(ctx context.Context, args []string) (*exec.Cmd, error) {
	digest := sha256.Sum256(graphifyLock)
	key := fmt.Sprintf("graphify-0.9.124-%x-%s-%s", digest[:6], runtime.GOOS, runtime.GOARCH)
	root, e := provision(key, func(dst string) error {
		uv, e := ManagedUV(ctx)
		if e != nil {
			return e
		}
		env := filepath.Join(dst, "env")
		lock := filepath.Join(dst, "requirements.txt")
		if e = os.WriteFile(lock, graphifyLock, 0600); e != nil {
			return e
		}
		if e = exec.CommandContext(ctx, uv, "venv", "--relocatable", "--python", "3.13", env).Run(); e != nil {
			return fmt.Errorf("preparing Graphify's Python runtime: %w", e)
		}
		if e = exec.CommandContext(ctx, uv, "pip", "install", "--python", env, "--only-binary", ":all:", "--require-hashes", "--index-url", "https://pypi.org/simple", "-r", lock).Run(); e != nil {
			return fmt.Errorf("installing the verified Graphify language tools for %s/%s: %w", runtime.GOOS, runtime.GOARCH, e)
		}
		return nil
	})
	if e != nil {
		return nil, e
	}
	dir, name := "bin", "graphify"
	if runtime.GOOS == "windows" {
		dir, name = "Scripts", "graphify.exe"
	}
	return exec.CommandContext(ctx, filepath.Join(root, "env", dir, name), args...), nil
}
