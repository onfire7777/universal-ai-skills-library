package skills

import (
	"encoding/json"
	"fmt"
	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/authreport"
	"github.com/spf13/cobra"
	"strings"
)

func init() {
	var options authreport.Options
	var unknown, jsonOutput, details bool
	report := &cobra.Command{Use: "check-auth", Short: "List sign-ins and account requirements across skills, CLIs and MCP providers", Args: cobra.NoArgs, RunE: func(cmd *cobra.Command, _ []string) error {
		r, err := authreport.Build(cmd.Context(), options)
		if err != nil {
			return err
		}
		if !unknown {
			filtered := r.Entries[:0]
			for _, row := range r.Entries {
				if row.Requirement != "unverified" {
					filtered = append(filtered, row)
				}
			}
			r.Entries = filtered
		}
		if jsonOutput {
			return json.NewEncoder(cmd.OutOrStdout()).Encode(r)
		}
		if details || options.Name != "" {
			for _, e := range r.Entries {
				if _, err = fmt.Fprintf(cmd.OutOrStdout(), "%s\t%s\t%s\t%s\t%s\t%s\n", e.Kind, e.Name, e.Provider, e.Requirement, e.Status, e.Action); err != nil {
					return err
				}
			}
			return nil
		}
		if options.Check {
			var required []string
			for _, e := range r.Entries {
				if e.Status == "sign-in-required" || e.Status == "host-reports-sign-in-required" || e.Status == "additional-consent-required" {
					required = append(required, e.Kind+" "+e.Name+" ("+e.Status+")")
				}
			}
			if len(required) > 0 {
				fmt.Fprintln(cmd.OutOrStdout(), "Account action confirmed for", strings.Join(required, ", "))
			}
		}
		for _, g := range authreport.Groups(r, unknown) {
			label := g.Name
			if g.Kind == "skill" {
				label = fmt.Sprintf("%s (%d skills)", g.Provider, g.Count)
				if g.Provider == "" {
					label = fmt.Sprintf("Unverified publisher (%d skills)", g.Count)
				}
			}
			if _, err = fmt.Fprintf(cmd.OutOrStdout(), "%s\t%s\t%s\t%s\t%s\n", g.Kind, label, g.Requirement, g.Status, g.Action); err != nil {
				return err
			}
		}
		return nil
	}}
	flags := report.Flags()
	flags.StringVar(&options.Kind, "kind", "", "Limit the report to skill, cli or mcp")
	flags.StringVar(&options.Name, "name", "", "Select a skill, executable or MCP provider")
	flags.BoolVar(&options.Check, "check", false, "Check available CLI sessions and managed MCP access without opening a login")
	flags.BoolVar(&options.Host, "host", false, "Also report connections registered with this Codex host")
	flags.BoolVar(&unknown, "include-unknown", true, "Include unverified account requirements")
	flags.BoolVar(&details, "details", false, "List individual skills instead of grouping by account and operation")
	flags.BoolVar(&jsonOutput, "json", false, "Return individual entries as JSON")
	Cmd.AddCommand(report)
}
