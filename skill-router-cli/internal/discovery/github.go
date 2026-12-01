// Package discovery inspects GitHub metadata and never executes discovered code.
package discovery

import (
	"context"
	"crypto/sha1"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/platform"
	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/skillservice"
	"io"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"sort"
	"strings"
	"sync"
	"time"
)

type Candidate struct {
	Flags            []string `json:"security_indicators,omitempty"`
	CheckedFiles     int      `json:"checked_files,omitempty"`
	Repository       string   `json:"repository"`
	Path             string   `json:"path"`
	Revision         string   `json:"revision"`
	Blob             string   `json:"blob"`
	State            string   `json:"state"`
	Review           string   `json:"review"`
	ExecutableAssets bool     `json:"executable_assets"`
}
type Report struct {
	Checked      time.Time   `json:"checked_at"`
	Complete     bool        `json:"complete"`
	Candidates   []Candidate `json:"candidates"`
	Errors       []string    `json:"errors,omitempty"`
	Repositories []string    `json:"repositories"`
}
type item struct {
	Path string `json:"path"`
	Type string `json:"type"`
	Mode string `json:"mode"`
	SHA  string `json:"sha"`
}

var repoRE = regexp.MustCompile(`^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$`)
var hexRE = regexp.MustCompile(`^[0-9a-f]{40}$`)
var excluded = regexp.MustCompile(`(?i)(pentest|exploit|shellcode|ransomware|weaponiz|gbrain|mempalace|red.team|offensive.security|malware|payload.evasion|bioweapon|reverse-skill|attack.path|attack.surface|vulnerability.reproduction)`)

func sourceKey(s skillservice.CatalogEntry) (string, string) {
	if s.Official == nil {
		return "", ""
	}
	u, e := url.Parse(s.Official.URL)
	if e != nil || u.Host != "github.com" || u.Scheme != "https" {
		return "", ""
	}
	parts := strings.Split(strings.Trim(u.Path, "/"), "/")
	if len(parts) < 5 || parts[2] != "blob" {
		return "", ""
	}
	return strings.ToLower(parts[0] + "/" + parts[1]), strings.Join(parts[4:], "/")
}
func get(ctx context.Context, path string, v any) error {
	req, err := http.NewRequestWithContext(ctx, "GET", "https://api.github.com"+path, nil)
	if err != nil {
		return err
	}
	req.Header.Set("Accept", "application/vnd.github+json")
	req.Header.Set("User-Agent", "Universal-AI-Skills-Router")
	if token := os.Getenv("GITHUB_TOKEN"); token != "" {
		req.Header.Set("Authorization", "Bearer "+token)
	}
	client := http.Client{Timeout: 20 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	res, err := client.Do(req)
	if err != nil {
		return err
	}
	defer res.Body.Close()
	if res.StatusCode != 200 {
		return fmt.Errorf("GitHub returned %s (remaining quota: %s)", res.Status, res.Header.Get("X-RateLimit-Remaining"))
	}
	return json.NewDecoder(io.LimitReader(res.Body, 32<<20)).Decode(v)
}
func Tree(repo, commit string, entries []item, known map[string]string) []Candidate {
	scripts := map[string]bool{}
	for _, e := range entries {
		if e.Mode == "100755" || slices.Contains([]string{".js", ".cjs", ".sh", ".py", ".ps1", ".exe", ".whl", ".tgz"}, strings.ToLower(filepath.Ext(e.Path))) {
			dir := filepath.ToSlash(filepath.Dir(e.Path))
			for dir != "." && dir != "/" {
				scripts[dir] = true
				dir = filepath.ToSlash(filepath.Dir(dir))
			}
		}
	}
	out := []Candidate{}
	for _, e := range entries {
		if e.Type != "blob" || e.Mode != "100644" || !hexRE.MatchString(e.SHA) || filepath.Base(e.Path) != "SKILL.md" || !filepath.IsLocal(e.Path) || excluded.MatchString(repo+"/"+e.Path) {
			continue
		}
		state := "new"
		if blob, ok := known[repo+"/"+e.Path]; ok {
			switch {
			case blob == "":
				state = "version-unverified"
			case blob == e.SHA:
				state = "instruction-current"
			default:
				state = "instruction-changed"
			}
		}
		status := "manual-review-required"
		if state == "instruction-current" {
			status = "instruction-digest-matched"
		}
		out = append(out, Candidate{Repository: repo, Path: e.Path, Revision: commit, Blob: e.SHA, State: state, Review: status, ExecutableAssets: scripts[filepath.ToSlash(filepath.Dir(e.Path))]})
	}
	return out
}
func Scan(ctx context.Context, projects []string, includeSearch bool, reviewLimit int) (Report, error) {
	report := Report{Checked: time.Now().UTC(), Complete: true, Candidates: []Candidate{}}
	catalog, err := skillservice.Catalog(false)
	if err != nil {
		return report, err
	}
	known := map[string]string{}
	expected := map[string]string{}
	all := map[string]bool{}
	for _, s := range catalog {
		repo, path := sourceKey(s)
		if repo == "" || excluded.MatchString(repo) {
			continue
		}
		all[repo] = true
		key := repo + "/" + path
		known[key] = ""
		expected[key] = s.Official.SHA256
		if s.Integrity == "matched" && s.Official.LibrarySHA256 == "" {
			b, e := os.ReadFile(filepath.Join(platform.RepoDir(), "skills", s.Name, "SKILL.md"))
			if e != nil {
				return report, e
			}
			h := sha1.New()
			fmt.Fprintf(h, "blob %d%c", len(b), byte(0))
			h.Write(b)
			known[key] = hex.EncodeToString(h.Sum(nil))
		}
	}
	if len(projects) == 0 {
		for repo := range all {
			projects = append(projects, repo)
		}
	}
	if includeSearch {
		var found struct {
			Items []struct {
				FullName string `json:"full_name"`
			} `json:"items"`
		}
		err := get(ctx, "/search/repositories?q=topic%3Aagent-skills+archived%3Afalse&sort=updated&per_page=8", &found)
		if err != nil {
			report.Errors = append(report.Errors, "repository discovery: "+err.Error())
		} else {
			for _, v := range found.Items {
				if !excluded.MatchString(v.FullName) {
					projects = append(projects, strings.ToLower(v.FullName))
				}
			}
		}
	}
	sort.Strings(projects)
	projects = slices.Compact(projects)
	for _, repo := range projects {
		if !repoRE.MatchString(repo) || strings.Contains(repo, "..") || excluded.MatchString(repo) {
			continue
		}
		report.Repositories = append(report.Repositories, repo)
		var commit struct {
			SHA string `json:"sha"`
		}
		if e := get(ctx, "/repos/"+repo+"/commits/HEAD", &commit); e != nil {
			report.Errors = append(report.Errors, repo+": "+e.Error())
			continue
		}
		if !hexRE.MatchString(commit.SHA) {
			report.Errors = append(report.Errors, "invalid revision for "+repo)
			continue
		}
		var tree struct {
			Tree      []item `json:"tree"`
			Truncated bool   `json:"truncated"`
		}
		if e := get(ctx, "/repos/"+repo+"/git/trees/"+commit.SHA+"?recursive=1", &tree); e != nil {
			report.Errors = append(report.Errors, repo+": "+e.Error())
			continue
		}
		if tree.Truncated {
			report.Errors = append(report.Errors, repo+": partial GitHub tree")
		}
		rows := Tree(repo, commit.SHA, tree.Tree, known)
		var wg sync.WaitGroup
		sem := make(chan struct{}, 6)
		seen := map[string]bool{}
		for i := range rows {
			key := repo + "/" + rows[i].Path
			seen[key] = true
			if rows[i].State != "version-unverified" || len(expected[key]) != 64 {
				continue
			}
			sem <- struct{}{}
			wg.Add(1)
			go func(i int, digest string) {
				defer wg.Done()
				defer func() { <-sem }()
				compareOriginal(ctx, &rows[i], digest)
			}(i, expected[key])
		}
		wg.Wait()
		if !tree.Truncated {
			for key := range known {
				path, ok := strings.CutPrefix(key, repo+"/")
				if ok && !seen[key] && !excluded.MatchString(key) {
					rows = append(rows, Candidate{Repository: repo, Revision: commit.SHA, Path: path, State: "publisher-instruction-absent", Review: "publisher-review-required"})
				}
			}
		}
		sort.Slice(rows, func(i, j int) bool { return rows[i].Path < rows[j].Path })
		for i := range rows {
			if reviewLimit > 0 && (rows[i].State == "new" || rows[i].State == "instruction-changed") {
				review(ctx, &rows[i], tree.Tree)
				reviewLimit--
			}
		}
		report.Candidates = append(report.Candidates, rows...)
	}
	report.Complete = len(report.Errors) == 0
	return report, nil
}

// AnnotateCatalog attaches only observations for the same publisher repository and instruction.
func AnnotateCatalog(entries []skillservice.CatalogEntry, report Report) {
	observed := map[string]Candidate{}
	for _, c := range report.Candidates {
		observed[c.Repository+"/"+c.Path] = c
	}
	for i := range entries {
		repo, path := sourceKey(entries[i])
		if c, ok := observed[repo+"/"+path]; ok {
			entries[i].UpdateStatus = c.State
			entries[i].SecurityReview = c.Review
			entries[i].CheckedAt = report.Checked.Format(time.RFC3339)
		}
	}
}
