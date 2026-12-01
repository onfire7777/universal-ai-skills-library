package skills

import (
	_ "embed"
	"encoding/json"
	"fmt"
	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/discovery"
	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/skillservice"
	"github.com/spf13/cobra"
	"os"
	"strings"
)

//go:embed catalog.html
var catalogPage string

func init() {
	var html, reviewPath string
	var all bool
	command := &cobra.Command{Use: "catalog", Short: "Export the publisher catalog as JSON or a searchable standalone website", Args: cobra.NoArgs, RunE: func(cmd *cobra.Command, args []string) error {
		rows, err := skillservice.Catalog(all)
		if err != nil {
			return err
		}
		if reviewPath != "" {
			raw, e := os.ReadFile(reviewPath)
			if e != nil {
				return e
			}
			var report discovery.Report
			if e = json.Unmarshal(raw, &report); e != nil {
				return e
			}
			if report.Checked.IsZero() {
				return fmt.Errorf("discovery report has no check date")
			}
			discovery.AnnotateCatalog(rows, report)
		}
		out := map[string]any{"schema": "skill-router/catalog/v1", "skills": rows}
		if html == "" {
			return json.NewEncoder(cmd.OutOrStdout()).Encode(out)
		}
		// These two router-owned skills can be read offline even before their release is published.
		local := map[string]string{}
		for _, name := range []string{"universal-ai-skills", "check-auth"} {
			src, e := skillservice.Source(name)
			if e != nil || src.Official == nil || src.Official.Package != "onfire7777/universal-ai-skills-library" {
				continue
			}
			body, e := skillservice.ReadBundleText(name, "SKILL.md")
			if e != nil {
				return e
			}
			local[name] = body
		}
		out["router_sources"] = local
		data, err := json.Marshal(out)
		if err != nil {
			return err
		}
		// JSON's default HTML escaping prevents publisher text from ending the script tag.
		body := strings.Replace(catalogPage, "__ROUTER_RECORDS__", string(data), 1)
		return os.WriteFile(html, []byte(body), 0644)
	}}
	command.Flags().BoolVar(&all, "all", false, "Include legacy catalog entries with unknown publisher status")
	command.Flags().StringVar(&reviewPath, "review-report", "", "Include dated revision and security observations from this discovery report")
	command.Flags().StringVar(&html, "html", "", "Write a standalone catalog website to this path")
	Cmd.AddCommand(command)
}
