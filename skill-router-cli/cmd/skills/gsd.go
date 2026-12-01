package skills

import (
	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/managedruntime"
	"github.com/spf13/cobra"
)

func init() {
	Cmd.AddCommand(&cobra.Command{Use: "gsd-run -- <arguments>", Short: "Run pinned publisher GSD project utilities in the working directory", Args: cobra.MinimumNArgs(1), RunE: func(c *cobra.Command, args []string) error {
		return managedruntime.RunGSD(c.Context(), args, c.InOrStdin(), c.OutOrStdout(), c.ErrOrStderr())
	}})
}
