package managedruntime

import (
	"context"
	"os"
	"os/exec"
	"path/filepath"
)

// Run the publisher's local MCP server for diagnostics. Its host installer and
// continuity hooks are separate entrypoints and are never started here.
func ContextModeCommand(ctx context.Context) (*exec.Cmd, error) {
	root, err := provision("context-mode-2.2.4", func(dst string) error {
		a := releaseAsset{"https://registry.npmjs.org/context-mode/-/context-mode-2.2.4.tgz", "462366b21d631ad5a0da41b7af224c83164a1d87273f2a485f55807b3ecd79b5"}
		return withArchive(ctx, dst, a, 8<<20, func(f *os.File) error { return unpack(f, dst, false) })
	})
	if err != nil {
		return nil, err
	}
	bin, err := nodeAtLeast(ctx, 24, 15)
	if err != nil {
		return nil, err
	}
	return exec.CommandContext(ctx, bin, filepath.Join(root, "package", "server.mjs"), "--agent", "codex"), nil
}
