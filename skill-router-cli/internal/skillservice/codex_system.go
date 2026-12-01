package skillservice

import (
	"bufio"
	"context"
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"

	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/managedruntime"
)

// Ask the owning host to materialize its official system skills. Use exactly
// the system-scoped entrypoint returned by the host, including custom CODEX_HOME.
func codexSystem(ctx context.Context, o *OfficialSkill) (map[string]any, error) {
	client, err := managedruntime.CodexHost(ctx)
	if err != nil {
		return nil, err
	}
	cmd := exec.CommandContext(ctx, client, "app-server")
	in, err := cmd.StdinPipe()
	if err != nil {
		return nil, err
	}
	out, err := cmd.StdoutPipe()
	if err != nil {
		return nil, err
	}
	if err = cmd.Start(); err != nil {
		return nil, err
	}
	defer func() { in.Close(); cmd.Process.Kill(); cmd.Wait() }()
	enc := json.NewEncoder(in)
	scanner := bufio.NewScanner(out)
	scanner.Buffer(make([]byte, 65536), 8<<20)
	rpc := func(id int, method string, params any, target any) error {
		if err := enc.Encode(map[string]any{"id": id, "method": method, "params": params}); err != nil {
			return err
		}
		for scanner.Scan() {
			var v struct {
				ID     int
				Result json.RawMessage
				Error  json.RawMessage
			}
			if json.Unmarshal(scanner.Bytes(), &v) != nil || v.ID != id {
				continue
			}
			if len(v.Error) > 0 {
				return fmt.Errorf("Codex could not complete %s", method)
			}
			if target != nil {
				return json.Unmarshal(v.Result, target)
			}
			return nil
		}
		if err := scanner.Err(); err != nil {
			return err
		}
		return fmt.Errorf("Codex closed the system skill catalog")
	}
	if err = rpc(1, "initialize", map[string]any{"clientInfo": map[string]string{"name": "universal-ai-skills-router", "version": "1"}}, nil); err != nil {
		return nil, err
	}
	if err = enc.Encode(map[string]any{"method": "initialized", "params": map[string]any{}}); err != nil {
		return nil, err
	}
	cwd, err := os.Getwd()
	if err != nil {
		return nil, err
	}
	var catalog struct {
		Data []struct {
			Skills []struct{ Name, Path, Scope string }
		}
	}
	if err = rpc(2, "skills/list", map[string]any{"cwds": []string{cwd}}, &catalog); err != nil {
		return nil, err
	}
	for _, d := range catalog.Data {
		for _, s := range d.Skills {
			if s.Name != o.Name || s.Scope != "system" || !filepath.IsAbs(s.Path) || filepath.Base(s.Path) != "SKILL.md" {
				continue
			}
			info, e := os.Stat(s.Path)
			if e != nil || !info.Mode().IsRegular() {
				continue
			}
			return map[string]any{"host": "codex", "source": s.Path, "skill": o.Name, "plugin": "Codex system skills", "access": o.Access}, nil
		}
	}
	return nil, fmt.Errorf("this Codex release does not provide the system skill %s", o.Name)
}
