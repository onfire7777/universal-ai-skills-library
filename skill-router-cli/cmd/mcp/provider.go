package mcp

import (
	"encoding/json"
	"fmt"
	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/managedmcp"
	"github.com/spf13/cobra"
	"io"
	"os"
)

func providerCommand(use, description string, call bool) *cobra.Command {
	n := 1
	if call {
		n = 2
	}
	cmd := &cobra.Command{Use: use, Short: description, Args: cobra.ExactArgs(n)}
	var nonInteractive bool
	cmd.Flags().BoolVar(&nonInteractive, "no-browser", false, "Report a required sign-in without starting OAuth")
	var input string
	if call {
		cmd.Flags().StringVar(&input, "input", "", "JSON arguments from a file or - for stdin")
	}
	cmd.RunE = func(cmd *cobra.Command, args []string) error {
		tool := ""
		payload := map[string]any{}
		if call {
			tool = args[1]
		}
		if input != "" {
			var reader io.Reader = cmd.InOrStdin()
			if input != "-" {
				f, err := os.Open(input)
				if err != nil {
					return err
				}
				defer f.Close()
				reader = f
			}
			data, err := io.ReadAll(io.LimitReader(reader, (4<<20)+1))
			if err != nil {
				return err
			}
			if len(data) > 4<<20 {
				return fmt.Errorf("tool arguments exceed 4 MiB")
			}
			if err = json.Unmarshal(data, &payload); err != nil || payload == nil {
				return fmt.Errorf("tool arguments must be a JSON object")
			}
		}
		data, err := managedmcp.Run(cmd.Context(), args[0], tool, payload, !nonInteractive, cmd.ErrOrStderr())
		if len(data) > 0 {
			if _, e := fmt.Fprintln(cmd.OutOrStdout(), string(data)); e != nil {
				return e
			}
		}
		return err
	}
	return cmd
}
func init() {
	Cmd.AddCommand(providerCommand("tools <provider>", "Discover official tools directly through the router", false), providerCommand("call <provider> <tool>", "Call an official provider tool through the router", true))
}
