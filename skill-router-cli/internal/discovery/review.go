package discovery

import (
	"context"
	"crypto/sha1"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/skillscreen"
	"io"
	"net/http"
	"net/url"
	"path"
	"slices"
	"strings"
	"time"
	"unicode/utf8"
)

func review(ctx context.Context, c *Candidate, entries []item) {
	dir := path.Dir(c.Path)
	prefix := dir + "/"
	if dir == "." {
		prefix = ""
	}
	considered := 0
	flags := map[string]bool{}
	for _, e := range entries {
		if !strings.HasPrefix(e.Path, prefix) || e.Type != "blob" {
			continue
		}
		if e.Mode == "120000" {
			flags["symlink-needs-review"] = true
			continue
		}
		ext := strings.ToLower(path.Ext(e.Path))
		switch ext {
		case ".md", ".sh", ".ps1", ".py", ".cjs", ".js", ".yaml", ".yml", ".json", ".toml":
		default:
			flags["other-asset-needs-review"] = true
			continue
		}
		if considered >= 24 {
			flags["asset-review-incomplete"] = true
			break
		}
		considered++
		parts := strings.Split(e.Path, "/")
		for i, s := range parts {
			parts[i] = url.PathEscape(s)
		}
		u := "https://raw.githubusercontent.com/" + c.Repository + "/" + c.Revision + "/" + strings.Join(parts, "/")
		req, err := http.NewRequestWithContext(ctx, "GET", u, nil)
		if err != nil {
			flags["asset-unavailable"] = true
			continue
		}
		res, err := (&http.Client{Timeout: 10 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}).Do(req)
		if err != nil {
			flags["asset-unavailable"] = true
			continue
		}
		b, err := io.ReadAll(io.LimitReader(res.Body, (256<<10)+1))
		res.Body.Close()
		if err != nil || res.StatusCode != 200 || len(b) > 256<<10 || !utf8.Valid(b) {
			flags["asset-review-incomplete"] = true
			continue
		}
		h := sha1.New()
		fmt.Fprintf(h, "blob %d%c", len(b), byte(0))
		h.Write(b)
		if hex.EncodeToString(h.Sum(nil)) != e.SHA {
			flags["digest-mismatch"] = true
			continue
		}
		c.CheckedFiles++
		for _, label := range skillscreen.Indicators(b) {
			flags[label] = true
		}
	}
	for key := range flags {
		c.Flags = append(c.Flags, key)
	}
	slices.Sort(c.Flags)
	if len(c.Flags) > 0 {
		c.Review = "flagged-for-review"
	} else if c.CheckedFiles > 0 {
		c.Review = "static-screen-complete; publisher-review-required"
	}
}

// A native handoff carries the publisher's SHA-256, while the Git tree contains
// Git blob IDs. Hash the immutable publisher bytes without retaining the body.
func compareOriginal(ctx context.Context, c *Candidate, expected string) {
	parts := strings.Split(c.Path, "/")
	for i, s := range parts {
		parts[i] = url.PathEscape(s)
	}
	raw := "https://raw.githubusercontent.com/" + c.Repository + "/" + c.Revision + "/" + strings.Join(parts, "/")
	req, e := http.NewRequestWithContext(ctx, "GET", raw, nil)
	if e != nil {
		return
	}
	cl := http.Client{Timeout: 10 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	resp, e := cl.Do(req)
	if e != nil {
		return
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return
	}
	h := sha256.New()
	n, e := io.Copy(h, io.LimitReader(resp.Body, (4<<20)+1))
	if e != nil || n > 4<<20 {
		return
	}
	if hex.EncodeToString(h.Sum(nil)) == expected {
		c.State = "instruction-current"
		c.Review = "instruction-digest-matched"
	} else {
		c.State = "instruction-changed"
		c.Review = "manual-review-required"
	}
}
