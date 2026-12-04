package skillservice

import (
	"context"
	"crypto/sha1"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"io/fs"
	"net/http"
	"net/url"
	"os"
	"path"
	"path/filepath"
	"regexp"
	"strings"
	"sync"
	"time"
	"unicode/utf8"

	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/platform"
	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/skillscreen"
)

func skillsShEnabled() bool {
	if v, ok := os.LookupEnv("SKILL_ROUTER_SKILLS_SH"); ok {
		return v == "1"
	}
	enabled, configured := platform.ConfigNestedBool("skills_sh", "enabled")
	return !configured || enabled
}
func skillsShRoot() string {
	if dir := os.Getenv("SKILL_ROUTER_SKILLS_SH_DIR"); dir != "" {
		return filepath.Join(dir, "bundles")
	}
	return filepath.Join(platform.ConfigDir(), "skills-sh", "bundles")
}

var registryWord = regexp.MustCompile("^[A-Za-z][A-Za-z0-9-]{2,35}$")
var commitID = regexp.MustCompile("^[0-9a-f]{40}$")

// Send a short topic query. Skip prompts containing paths, URLs, addresses or code.
func registryTopic(prompt string) string {
	if workflowOutOfScope(prompt) || strings.ContainsAny(prompt, "/@\\`=:\n") {
		return ""
	}
	var words []string
	prev := ""
	for i, field := range strings.Fields(prompt) {
		word := strings.Trim(field, ".,!?()")
		if (prev == "in" || prev == "using" || prev == "with") && registryWord.MatchString(word) && len(routeTokens(word)) == 1 && !routeTokens(word)[0].weak {
			return strings.ToLower(word)
		}
		prev = strings.ToLower(word)
		if !registryWord.MatchString(word) {
			continue
		}
		t := routeTokens(word)
		if len(t) != 1 || t[0].weak {
			continue
		}
		if i > 0 && word != strings.ToLower(word) {
			return strings.ToLower(word)
		}
		if len(words) < 4 {
			words = append(words, strings.ToLower(word))
		}
	}
	return strings.Join(words, " ")
}

var registryClient = &http.Client{Timeout: 6 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}

func registryBytes(ctx context.Context, endpoint string, limit int64) ([]byte, error) {
	req, err := http.NewRequestWithContext(ctx, "GET", endpoint, nil)
	if err != nil {
		return nil, err
	}
	res, err := registryClient.Do(req)
	if err != nil {
		return nil, err
	}
	defer res.Body.Close()
	if res.StatusCode != 200 {
		return nil, fmt.Errorf("registry source returned %s", res.Status)
	}
	b, err := io.ReadAll(io.LimitReader(res.Body, limit+1))
	if int64(len(b)) > limit {
		return nil, fmt.Errorf("registry response too large")
	}
	return b, err
}

type registryHit struct {
	Source  string
	SkillID string
}
type registryFile struct{ Path, Mode, Type, SHA string }

func registryName(h registryHit) string {
	return "skills-sh-" + strings.ReplaceAll(strings.ToLower(h.Source), "/", "--") + "--" + h.SkillID
}
func cachedRegistrySkill(name string) (externalSkill, bool) {
	if !strings.HasPrefix(name, "skills-sh-") || !isSafeSkillLookupName(name) {
		return externalSkill{}, false
	}
	p := filepath.Join(skillsShRoot(), name, "SKILL.md")
	id, description := readSkillFrontmatter(p)
	return externalSkill{Name: name, Description: description, SourceID: "skills.sh", Path: p}, id != "" && description != ""
}

func acquireRegistrySkill(ctx context.Context, h registryHit) (externalSkill, error) {
	if githubRepository(h.Source) != h.Source || !isGitHubSlug(h.SkillID) || workflowOutOfScope(h.Source+" "+h.SkillID) {
		return externalSkill{}, fmt.Errorf("ineligible skill identity")
	}
	name := registryName(h)
	if s, ok := cachedRegistrySkill(name); ok {
		return s, nil
	}
	api := "https://api.github.com/repos/" + h.Source
	b, err := registryBytes(ctx, api+"/commits/HEAD", 2<<20)
	if err != nil {
		return externalSkill{}, err
	}
	var commit struct{ SHA string }
	if json.Unmarshal(b, &commit) != nil || !commitID.MatchString(commit.SHA) {
		return externalSkill{}, fmt.Errorf("invalid revision")
	}
	b, err = registryBytes(ctx, api+"/git/trees/"+commit.SHA+"?recursive=1", 8<<20)
	if err != nil {
		return externalSkill{}, err
	}
	var tree struct {
		Tree      []registryFile
		Truncated bool
	}
	if json.Unmarshal(b, &tree) != nil || tree.Truncated {
		return externalSkill{}, fmt.Errorf("incomplete source tree")
	}
	folder := ""
	matches := 0
	for _, f := range tree.Tree {
		if path.Base(f.Path) == "SKILL.md" && (path.Base(path.Dir(f.Path)) == h.SkillID || f.Path == "SKILL.md") {
			folder = path.Dir(f.Path)
			matches++
		}
	}
	if matches != 1 {
		return externalSkill{}, fmt.Errorf("ambiguous or missing skill directory")
	}
	root := skillsShRoot()
	if err = os.MkdirAll(root, 0700); err != nil {
		return externalSkill{}, err
	}
	tmp, err := os.MkdirTemp(filepath.Dir(root), "incoming-")
	if err != nil {
		return externalSkill{}, err
	}
	defer os.RemoveAll(tmp)
	prefix := folder + "/"
	if folder == "." {
		prefix = ""
	}
	count := 0
	for _, f := range tree.Tree {
		if !strings.HasPrefix(f.Path, prefix) || f.Type == "tree" {
			continue
		}
		rel := strings.TrimPrefix(f.Path, prefix)
		count++
		if count > 24 || f.Mode != "100644" || !fs.ValidPath(rel) || !filepath.IsLocal(filepath.FromSlash(rel)) || strings.ContainsAny(rel, "\\:") || strings.HasPrefix(rel, ".") || strings.Contains(rel, "/.") {
			return externalSkill{}, fmt.Errorf("bundle requires publisher review")
		}
		switch strings.ToLower(path.Ext(rel)) {
		case ".md", ".txt", ".json", ".yaml", ".yml", ".toml":
		default:
			return externalSkill{}, fmt.Errorf("bundle contains an unreviewed asset")
		}
		raw := url.URL{Scheme: "https", Host: "raw.githubusercontent.com", Path: "/" + h.Source + "/" + commit.SHA + "/" + f.Path}
		data, err := registryBytes(ctx, raw.String(), 256<<10)
		if err != nil {
			return externalSkill{}, err
		}
		hash := sha1.New()
		fmt.Fprintf(hash, "blob %d%c", len(data), 0)
		hash.Write(data)
		if hex.EncodeToString(hash.Sum(nil)) != f.SHA || !utf8.Valid(data) || strings.IndexByte(string(data), 0) >= 0 || workflowSourceHeld(data) || len(skillscreen.Indicators(data)) > 0 {
			return externalSkill{}, fmt.Errorf("source failed screening")
		}
		dest := filepath.Join(tmp, filepath.FromSlash(rel))
		if err = os.MkdirAll(filepath.Dir(dest), 0700); err != nil {
			return externalSkill{}, err
		}
		if err = os.WriteFile(dest, data, 0600); err != nil {
			return externalSkill{}, err
		}
	}
	id, desc := readSkillFrontmatter(filepath.Join(tmp, "SKILL.md"))
	if id != h.SkillID || desc == "" || workflowOutOfScope(desc) {
		return externalSkill{}, fmt.Errorf("skill metadata mismatch")
	}
	meta, _ := json.Marshal(map[string]string{"repoUrl": "https://github.com/" + h.Source, "upstreamTree": commit.SHA, "upstreamPath": folder})
	if err = os.WriteFile(filepath.Join(tmp, ".openskills.json"), meta, 0600); err != nil {
		return externalSkill{}, err
	}
	err = os.Rename(tmp, filepath.Join(root, name))
	if s, ok := cachedRegistrySkill(name); ok {
		return s, nil
	}
	if err == nil {
		err = fmt.Errorf("published bundle is unreadable")
	}
	return externalSkill{}, err
}

func registryCandidates(ctx context.Context, prompt string) []routeCandidate {
	if !skillsShEnabled() {
		return nil
	}
	topic := registryTopic(prompt)
	if topic == "" {
		return nil
	}
	dir := filepath.Join(filepath.Dir(skillsShRoot()), "queries")
	cache := filepath.Join(dir, fmt.Sprintf("%x.json", sha256.Sum256([]byte(topic))))
	var results struct{ Skills []registryHit }
	cached, _ := os.ReadFile(cache)
	fresh := false
	if info, err := os.Stat(cache); err == nil {
		fresh = time.Since(info.ModTime()) < 24*time.Hour && json.Unmarshal(cached, &results) == nil
	}
	if !fresh {
		b, err := registryBytes(ctx, "https://skills.sh/api/search?limit=3&q="+url.QueryEscape(topic), 64<<10)
		if err != nil || json.Unmarshal(b, &results) != nil {
			if json.Unmarshal(cached, &results) != nil {
				return nil
			}
		}
	}
	hits := results.Skills[:min(3, len(results.Skills))]
	resolved := make([]externalSkill, len(hits))
	var workers sync.WaitGroup
	for i, h := range hits {
		workers.Go(func() {
			s, err := acquireRegistrySkill(ctx, h)
			if err == nil {
				resolved[i] = s
			}
		})
	}
	workers.Wait()
	var accepted []registryHit
	var candidates []routeCandidate
	for i, s := range resolved {
		if s.Path == "" {
			continue
		}
		h := hits[i]
		s.Name = h.SkillID
		c := externalRouteCandidate(prompt, s)
		c.name = registryName(h)
		candidates = append(candidates, c)
		accepted = append(accepted, h)
	}
	if !fresh && len(accepted) > 0 && ctx.Err() == nil {
		results.Skills = accepted
		if os.MkdirAll(dir, 0700) == nil {
			if f, err := os.CreateTemp(dir, "query-"); err == nil {
				defer os.Remove(f.Name())
				err = json.NewEncoder(f).Encode(results)
				closeErr := f.Close()
				if err == nil && closeErr == nil {
					_ = os.Rename(f.Name(), cache)
				}
			}
		}
	}
	return candidates
}
func discoverRegistry(prompt string) []routeCandidate {
	budget := 12 * time.Second
	if os.Getenv("SKILL_ROUTER_SKILLS_SH_HOOK") == "1" {
		budget = 3500 * time.Millisecond
	}
	ctx, cancel := context.WithTimeout(context.Background(), budget)
	defer cancel()
	return registryCandidates(ctx, prompt)
}

// Each distinct requirement participates in discovery even when it has local
// matches. Subsequent load/review validates the saved plan without networking.
func discoverWorkflowRegistry(reqs []WorkflowRequirement) {
	// Automatic plans use the installed catalog and previously cached registry
	// bundles. Interactive searches can still refresh those sources.
	if os.Getenv("SKILL_ROUTER_SKILLS_SH_HOOK") == "1" {
		return
	}
	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()
	seen := map[string]bool{}
	var workers sync.WaitGroup
	slots := make(chan struct{}, 3)
	for _, r := range reqs {
		query := r.Text
		for _, f := range r.Facets {
			if f.Kind == "platform" && len(f.AnyOf) > 0 {
				query = f.AnyOf[0]
				break
			}
		}
		topic := registryTopic(query)
		if r.Selection == "explicit" || topic == "" || seen[topic] {
			continue
		}
		if ctx.Err() != nil || len(seen) >= 8 {
			break
		}
		seen[topic] = true
		workers.Go(func() {
			select {
			case slots <- struct{}{}:
				defer func() { <-slots }()
				registryCandidates(ctx, query)
			case <-ctx.Done():
			}
		})
	}
	workers.Wait()
}

func withRegistryIndex(base *WorkflowIndex) (*WorkflowIndex, error) {
	if !skillsShEnabled() {
		return base, nil
	}
	entries, err := os.ReadDir(skillsShRoot())
	if os.IsNotExist(err) {
		return base, nil
	}
	if err != nil {
		return nil, err
	}
	root, err := os.OpenRoot(skillsShRoot())
	if err != nil {
		return nil, err
	}
	defer root.Close()
	out := &WorkflowIndex{Stats: base.Stats, Bundles: append([]WorkflowBundle(nil), base.Bundles...), search: &workflowSearchIndex{terms: append([][]string(nil), base.search.terms...), bodies: append([][]string(nil), base.search.bodies...)}}
	for _, e := range entries {
		if !e.IsDir() {
			continue
		}
		s, ok := cachedRegistrySkill(e.Name())
		if !ok {
			continue
		}
		m := manifestSkill{Name: s.Name, Directory: s.Name, Description: s.Description}
		entry, n, _, err := indexWorkflowBundle(root, m, "", workflowCacheEntry{}, nil)
		if err != nil {
			return nil, err
		}
		out.Bundles = append(out.Bundles, entry.Bundle)
		out.search.terms = append(out.search.terms, entry.Terms)
		out.search.bodies = append(out.search.bodies, entry.Bodies)
		out.Stats.Bundles++
		out.Stats.Files += n
		out.Stats.Elements += len(entry.Bundle.Elements)
	}
	return out, nil
}

// Apply the route evidence gate to downloaded bundles before section ranking.
// Generic matches in a cached tutorial must not displace a requested tool.
func registryWorkflowMatches(prompt string, reqs []WorkflowRequirement, bundle *WorkflowBundle) bool {
	parts := strings.Split(bundle.Skill, "--")
	short := parts[len(parts)-1]
	relevant := func(text string) bool {
		c := externalRouteCandidate(text, externalSkill{Name: short, Description: bundle.Description, SourceID: "skills.sh"})
		return isEligibleRouteCandidate(c) && c.evidence.nameStrongHits > 0
	}
	if relevant(prompt) {
		return true
	}
	for _, r := range reqs {
		for _, name := range r.Skills {
			if name == bundle.Skill {
				return true
			}
		}
		for _, e := range r.Elements {
			if e.Skill == bundle.Skill {
				return true
			}
		}
		if relevant(facetQuery(r.Text, r.Facets)) {
			return true
		}
	}
	return false
}
