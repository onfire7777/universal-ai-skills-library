package skills

import (
	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/managedruntime"
	"github.com/spf13/cobra"
)

func init() {
	Cmd.AddCommand(&cobra.Command{Use: "notebook -- <nlm arguments>", Short: "Run the official Gemini Notebook CLI in the router-managed environment", DisableFlagParsing: true, RunE: func(c *cobra.Command, args []string) error {
		if len(args) > 0 && args[0] == "--" {
			args = args[1:]
		}
		p, err := managedruntime.NotebookCommand(c.Context(), "nlm", args...)
		if err != nil {
			return err
		}
		p.Stdin = c.InOrStdin()
		p.Stdout = c.OutOrStdout()
		p.Stderr = c.ErrOrStderr()
		return p.Run()
	}})
}
