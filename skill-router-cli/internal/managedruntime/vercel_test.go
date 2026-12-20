package managedruntime

import (
	"encoding/json"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
)

func TestVercelNativePins(t *testing.T) {
	b, err := cliFiles.ReadFile("npm/vercel/package-lock.json")
	if err != nil {
		t.Fatal(err)
	}
	var lock struct {
		Packages map[string]struct {
			Version, Integrity   string
			OptionalDependencies map[string]string
		}
	}
	if err := json.Unmarshal(b, &lock); err != nil {
		t.Fatal(err)
	}
	targets := []string{
		"darwin-arm64", "darwin-x64", "win32-arm64", "win32-x64",
		"linux-arm64", "linux-x64", "linux-arm64-musl", "linux-x64-musl",
	}
	if len(lock.Packages) != len(targets)+1 {
		t.Fatal("expected only native Vercel packages and the root manifest")
	}
	for _, target := range targets {
		name := "@vercel/vc-native-" + target
		pkg := lock.Packages["node_modules/"+name]
		if pkg.Version == "" || pkg.Version != lock.Packages[""].OptionalDependencies[name] || !strings.HasPrefix(pkg.Integrity, "sha512-") {
			t.Errorf("missing or inconsistent pin for %s", name)
		}
	}
}

func TestVercelEntryRequiresOneBinary(t *testing.T) {
	p := npmCommands["vercel"]
	root := t.TempDir()
	if _, err := p.entryPath(root); err == nil {
		t.Fatal("accepted missing native package")
	}
	add := func(target string) string {
		path := filepath.Join(root, "node_modules", "@vercel", "vc-native-"+target, "bin", "vercel")
		if runtime.GOOS == "windows" {
			path += ".exe"
		}
		if err := os.MkdirAll(filepath.Dir(path), 0700); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(path, nil, 0700); err != nil {
			t.Fatal(err)
		}
		return path
	}
	want := add("linux-x64-musl")
	if got, err := p.entryPath(root); err != nil || got != want {
		t.Fatalf("entryPath = %q, %v, want %q", got, err, want)
	}
	add("linux-x64")
	if _, err := p.entryPath(root); err == nil {
		t.Fatal("accepted ambiguous native packages")
	}
}
