package skills

import (
	"encoding/json"
	"fmt"
	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/discovery"
	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/platform"
	"github.com/spf13/cobra"
	"os"
	"path/filepath"
	"strings"
	"time"
)

func init() {
	var reviewLimit int
	var repos []string
	var broad, refresh bool
	var output string
	cmd := &cobra.Command{Use: "discover", Short: "Compare publisher revisions and discover new GitHub skill candidates for review", Args: cobra.NoArgs, RunE: func(c *cobra.Command, _ []string) error {
		cache := filepath.Join(platform.ConfigDir(), "github-discovery.json")
		if reviewLimit < 0 || reviewLimit > 100 {
			return fmt.Errorf("review-limit must be between 0 and 100")
		}
		standard := len(repos) == 0 && broad && reviewLimit == 8
		var r discovery.Report
		fresh := false
		if standard && !refresh {
			if b, e := os.ReadFile(cache); e == nil && json.Unmarshal(b, &r) == nil && r.Complete {
				age := time.Since(r.Checked)
				fresh = age >= 0 && age < 24*time.Hour
			}
		}
		if !fresh {
			var e error
			for i := range repos {
				repos[i] = strings.ToLower(repos[i])
			}
			r, e = discovery.Scan(c.Context(), repos, broad, reviewLimit)
			if e != nil {
				return e
			}
		}
		b, e := json.MarshalIndent(r, "", "  ")
		if e != nil {
			return e
		}
		b = append(b, '\n')
		if standard && !fresh && r.Complete {
			if e = os.MkdirAll(filepath.Dir(cache), 0700); e != nil {
				return e
			}
			f, e := os.CreateTemp(filepath.Dir(cache), ".discovery-")
			if e != nil {
				return e
			}
			defer os.Remove(f.Name())
			if _, e = f.Write(b); e != nil {
				f.Close()
				return e
			}
			if e = f.Close(); e != nil {
				return e
			}
			if e = os.Rename(f.Name(), cache); e != nil {
				return e
			}
		}
		if output != "" {
			if e = os.WriteFile(output, b, 0644); e != nil {
				return e
			}
		} else {
			if _, e = c.OutOrStdout().Write(b); e != nil {
				return e
			}
		}
		if !r.Complete {
			return fmt.Errorf("discovery is partial; consult the per-repository errors")
		}
		return nil
	}}
	cmd.Flags().StringSliceVar(&repos, "repo", nil, "Scan specific owner/repository entries (default: catalog publishers)")
	cmd.Flags().BoolVar(&broad, "github-search", true, "Also discover recently updated public repositories tagged agent-skills")
	cmd.Flags().BoolVar(&refresh, "refresh", false, "Refresh the completed daily scan")
	cmd.Flags().StringVar(&output, "output", "", "Write the review report to this file")
	cmd.Flags().IntVar(&reviewLimit, "review-limit", 8, "Number of changed or new packages to inspect at their pinned commit (0 to 100)")
	Cmd.AddCommand(cmd)
}
