package managedruntime

import (
	"encoding/json"
	"testing"
)

func TestExcalidrawCLIPin(t *testing.T) {
	p := npmCommands["excalidraw"]
	data, err := cliFiles.ReadFile("npm/" + p.pkg + "/package-lock.json")
	if err != nil {
		t.Fatal(err)
	}
	var lock struct {
		Packages map[string]struct {
			Name, Version, Integrity string
			Bin                      map[string]string
		}
	}
	if err := json.Unmarshal(data, &lock); err != nil {
		t.Fatal(err)
	}
	exe := lock.Packages["node_modules/"+p.pkg]
	if exe.Name != "@excalidraw/cli" || exe.Bin["excalidraw"] != p.entry || exe.Version == "" || exe.Integrity == "" {
		t.Fatalf("missing or inconsistent publisher CLI pin: %+v", exe)
	}
}
