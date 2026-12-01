package skillservice

import (
	"crypto/sha256"
	_ "embed"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/platform"
	"os"
	"path/filepath"
	"sort"
	"strings"
)

// CatalogEntry is also the public interface contract for publisher access and delivery.
//
//go:embed directory-sources.json
var directorySources []byte

type CatalogEntry struct {
	VerifiedSourceURL string         `json:"verified_source_url,omitempty"`
	UpdateStatus      string         `json:"update_status,omitempty"`
	SecurityReview    string         `json:"security_review,omitempty"`
	CheckedAt         string         `json:"checked_at,omitempty"`
	Name              string         `json:"name"`
	Description       string         `json:"description"`
	Aliases           []string       `json:"aliases,omitempty"`
	Interfaces        []string       `json:"interfaces"`
	Official          *OfficialSkill `json:"official,omitempty"`
	Integrity         string         `json:"integrity"`
	Providers         []string       `json:"providers,omitempty"`
}

func Catalog(includeLegacy bool) ([]CatalogEntry, error) {
	m, err := LoadManifest()
	if err != nil {
		return nil, err
	}
	var links map[string]string
	if includeLegacy {
		if err := json.Unmarshal(directorySources, &links); err != nil {
			return nil, err
		}
	}
	rows := []CatalogEntry{}
	for _, s := range append(m.CoreSkills, m.LibrarySkills...) {
		if s.Directory != "skills/"+s.Name || !filepath.IsLocal(s.Name) {
			return nil, fmt.Errorf("invalid manifest path for %s", s.Name)
		}
		dir := filepath.Join(platform.RepoDir(), filepath.FromSlash(s.Directory))
		root, err := os.OpenRoot(dir)
		if err != nil {
			return nil, err
		}
		src := bundleSource(root, dir)
		root.Close()
		if src.Official == nil && !includeLegacy {
			continue
		}
		e := CatalogEntry{Name: s.Name, Description: s.Description, Aliases: s.Aliases, Interfaces: []string{"skill", "cli"}, Official: src.Official, Integrity: "publisher-unverified"}
		if src.Official == nil {
			e.VerifiedSourceURL = links[s.Name]
			if e.VerifiedSourceURL == "" {
				e.Description = "Catalog entry. Publisher provenance and standalone runtime availability have not been verified."
			}
		}
		if o := src.Official; o != nil {
			e.Providers = ManagedProviders(s.Name, o)
			if len(e.Providers) > 0 {
				e.Interfaces = append(e.Interfaces, "mcp")
			}
			e.Integrity = "publisher-reference"
			digest := o.SHA256
			if o.LibrarySHA256 != "" {
				digest = o.LibrarySHA256
			}
			if o.Delivery == "bundled" || o.Delivery == "existing-library-bundle" {
				b, err := os.ReadFile(filepath.Join(dir, "SKILL.md"))
				if err != nil {
					return nil, err
				}
				sum := sha256.Sum256(b)
				if hex.EncodeToString(sum[:]) == digest {
					e.Integrity = "matched"
				} else {
					e.Integrity = "mismatch"
				}
			}
		}
		rows = append(rows, e)
	}
	if includeLegacy {
		index, err := releaseDirectory()
		if err != nil {
			return nil, err
		}
		seen := map[string]bool{}
		for _, s := range rows {
			seen[s.Name] = true
		}
		for _, s := range index {
			if seen[s.Name] {
				continue
			}
			seen[s.Name] = true
			s.Interfaces = []string{"skill"}
			s.Integrity = "publisher-unverified"
			s.VerifiedSourceURL = links[s.Name]
			s.Description = "Catalog entry. Standalone execution and account requirements are unverified."
			rows = append(rows, s)
		}
	}
	sort.Slice(rows, func(i, j int) bool { return rows[i].Name < rows[j].Name })
	return rows, nil
}

// The compact index accompanies the standalone package and contains no executable content.
func releaseDirectory() ([]CatalogEntry, error) {
	b, e := os.ReadFile(filepath.Join(platform.RepoDir(), "catalog-index.json"))
	if errors.Is(e, os.ErrNotExist) {
		return nil, nil
	}
	if e != nil {
		return nil, e
	}
	var fields []struct {
		Name    string
		Aliases []string
	}
	if e = json.Unmarshal(b, &fields); e != nil {
		return nil, e
	}
	entries := make([]CatalogEntry, 0, len(fields))
	for _, f := range fields {
		if !filepath.IsLocal(f.Name) || f.Name == "." || strings.ContainsAny(f.Name, "/\\") {
			return nil, fmt.Errorf("invalid directory skill name")
		}
		entries = append(entries, CatalogEntry{Name: f.Name, Aliases: f.Aliases})
	}
	return entries, nil
}
