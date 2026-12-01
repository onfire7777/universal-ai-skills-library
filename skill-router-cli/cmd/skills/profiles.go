package skills

import (
	"encoding/json"
	"fmt"
	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/skillservice"
	"github.com/spf13/cobra"
)

func init() {
	cmd := &cobra.Command{Use: "profile", Short: "Save and load reusable sets of skills"}
	cmd.AddCommand(&cobra.Command{Use: "save <profile> <skill> [skills...]", Args: cobra.MinimumNArgs(2), RunE: func(c *cobra.Command, a []string) error { return skillservice.SaveProfile(a[0], a[1:]) }})
	cmd.AddCommand(&cobra.Command{Use: "list", Args: cobra.NoArgs, RunE: func(c *cobra.Command, _ []string) error {
		names, e := skillservice.Profiles()
		if e != nil {
			return e
		}
		return json.NewEncoder(c.OutOrStdout()).Encode(names)
	}})
	cmd.AddCommand(&cobra.Command{Use: "load <profile>", Args: cobra.ExactArgs(1), RunE: func(c *cobra.Command, a []string) error {
		r, e := skillservice.LoadProfile(a[0])
		if e != nil {
			return e
		}
		if e = json.NewEncoder(c.OutOrStdout()).Encode(r); e != nil {
			return e
		}
		for _, m := range r {
			if m.Error != "" {
				return fmt.Errorf("profile contains unavailable skills; see the individual results")
			}
		}
		return nil
	}})
	Cmd.AddCommand(cmd)
}
