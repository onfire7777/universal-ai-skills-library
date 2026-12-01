package skills

import (
	"encoding/json"
	"fmt"

	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/skillservice"
	"github.com/spf13/cobra"
)

var prepareCmd = &cobra.Command{
	Use: "prepare <skill>", Short: "Resolve the official publisher package and any eligible native host dependency", Args: cobra.ExactArgs(1),
	RunE: func(cmd *cobra.Command, args []string) error {
		info, err := skillservice.PreparePublisher(cmd.Context(), args[0], cmd.ErrOrStderr())
		if err != nil {
			return err
		}
		return json.NewEncoder(cmd.OutOrStdout()).Encode(info)
	},
}

func init() {
	Cmd.AddCommand(&cobra.Command{Use: "sign-in codex", Short: "Open the publisher login for account-bound native skills", Args: cobra.ExactArgs(1), RunE: func(c *cobra.Command, a []string) error {
		if a[0] != "codex" {
			return fmt.Errorf("unsupported publisher login %q", a[0])
		}
		return skillservice.SignInCodex(c.Context(), c.InOrStdin(), c.ErrOrStderr())
	}})
}
