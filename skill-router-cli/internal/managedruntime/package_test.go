package managedruntime

import (
	"os"
	"path/filepath"
	"testing"
)

func TestStandalonePublisherArchives(t *testing.T) {
	t.Setenv("SKILL_ROUTER_CONFIG_DIR", t.TempDir())
	t.Setenv("SKILL_ROUTER_REPO_DIR", t.TempDir())
	root, err := GSDRoot()
	if err != nil {
		t.Fatal(err)
	}
	if _, err = os.Stat(filepath.Join(root, "gsd-core", "bin", "gsd-tools.cjs")); err != nil {
		t.Fatal(err)
	}
	const name = "notebooklm_mcp_cli-0.16.10-py3-none-any.whl"
	wheel, err := packagePath(filepath.Join(t.TempDir(), name), name, "086eea37e2c36e54328275ae0b1ab785abfc9f7e615eeba13edea58069040f4c")
	if err != nil {
		t.Fatal(err)
	}
	if _, err = os.Stat(wheel); err != nil {
		t.Fatal(err)
	}
}
