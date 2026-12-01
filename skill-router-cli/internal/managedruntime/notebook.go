package managedruntime

import (
	"context"
	"fmt"
	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/platform"
	"os"
	"os/exec"
	"path/filepath"
)

// NotebookCommand uses the same managed Python launcher as the local memory backend.
func NotebookCommand(ctx context.Context, name string, args ...string) (*exec.Cmd, error) {
	if name != "nlm" && name != "notebooklm-mcp" {
		return nil, fmt.Errorf("unknown notebook command")
	}
	const nameWheel = "notebooklm_mcp_cli-0.16.10-py3-none-any.whl"
	const checksum = "086eea37e2c36e54328275ae0b1ab785abfc9f7e615eeba13edea58069040f4c"
	wheel, err := packagePath(filepath.Join(platform.RepoDir(), "skills", "nlm-skill", "runtime", nameWheel), nameWheel, checksum)
	if err != nil {
		return nil, err
	}
	file, err := os.Open(wheel)
	if err != nil {
		return nil, err
	}
	defer file.Close()
	if err = verified(file, checksum); err != nil {
		return nil, err
	}
	uv, err := ManagedUV(ctx)
	if err != nil {
		return nil, err
	}
	return exec.CommandContext(ctx, uv, append([]string{"tool", "run", "--python", "3.13", "--from", wheel, name}, args...)...), nil
}
