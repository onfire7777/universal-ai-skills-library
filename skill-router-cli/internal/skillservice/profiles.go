package skillservice

import (
	"encoding/json"
	"fmt"
	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/platform"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"sync"
)

var profileID = regexp.MustCompile("^[a-z0-9][a-z0-9-]{0,63}$")

func profilePath(id string) (string, error) {
	if !profileID.MatchString(id) {
		return "", fmt.Errorf("profile name must use lowercase letters, digits or hyphens")
	}
	return filepath.Join(platform.ConfigDir(), "profiles", id+".json"), nil
}
func profileSource(name string) error {
	src, err := Source(name)
	if err != nil {
		return err
	}
	if src.Official == nil || src.Official.RuntimePolicy == "reference-only" {
		return fmt.Errorf("%s has no reviewed runnable publisher route", name)
	}
	return nil
}
func SaveProfile(id string, names []string) error {
	path, err := profilePath(id)
	if err != nil {
		return err
	}
	if len(names) < 1 || len(names) > 32 {
		return fmt.Errorf("select between 1 and 32 skills")
	}
	canonical := make([]string, 0, len(names))
	seen := map[string]bool{}
	for _, n := range names {
		dir, err := BundleDirectory(n)
		if err != nil {
			return err
		}
		if filepath.Dir(dir) != RepoSkillsDir() {
			return fmt.Errorf("%s is not a catalog skill", n)
		}
		name := filepath.Base(dir)
		if e := profileSource(name); e != nil {
			return e
		}
		if !seen[name] {
			canonical = append(canonical, name)
			seen[name] = true
		}
	}
	b, err := json.Marshal(canonical)
	if err != nil {
		return err
	}
	base := filepath.Dir(path)
	if err = os.MkdirAll(base, 0700); err != nil {
		return err
	}
	f, err := os.CreateTemp(base, ".profile-")
	if err != nil {
		return err
	}
	defer os.Remove(f.Name())
	if _, err = f.Write(b); err != nil {
		f.Close()
		return err
	}
	if err = f.Close(); err != nil {
		return err
	}
	return os.Rename(f.Name(), path)
}
func Profiles() ([]string, error) {
	dir := filepath.Join(platform.ConfigDir(), "profiles")
	entries, err := os.ReadDir(dir)
	if os.IsNotExist(err) {
		return []string{}, nil
	}
	if err != nil {
		return nil, err
	}
	names := []string{}
	for _, e := range entries {
		n, ok := strings.CutSuffix(e.Name(), ".json")
		if ok && profileID.MatchString(n) && e.Type().IsRegular() {
			names = append(names, n)
		}
	}
	sort.Strings(names)
	return names, nil
}

type ProfileMember struct {
	Name  string      `json:"name"`
	Skill *LoadResult `json:"skill,omitempty"`
	Error string      `json:"error,omitempty"`
}

func LoadProfile(id string) ([]ProfileMember, error) {
	path, err := profilePath(id)
	if err != nil {
		return nil, err
	}
	b, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	var names []string
	if json.Unmarshal(b, &names) != nil || len(names) == 0 || len(names) > 32 {
		return nil, fmt.Errorf("invalid stored profile %q", id)
	}
	results := make([]ProfileMember, len(names))
	jobs := make(chan int)
	var wg sync.WaitGroup
	for range min(4, len(names)) {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for i := range jobs {
				n := names[i]
				var s LoadResult
				e := profileSource(n)
				if e == nil {
					s, e = Load(n)
				}
				results[i].Name = n
				if e != nil {
					results[i].Error = e.Error()
				} else {
					results[i].Skill = &s
				}
			}
		}()
	}
	for i := range names {
		jobs <- i
	}
	close(jobs)
	wg.Wait()
	return results, nil
}
