package skills

import (
	"context"
	"encoding/json"
	"fmt"
	"os/exec"
	"time"

	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/skillservice"
	"github.com/spf13/cobra"
)

var accessCmd = &cobra.Command{
	Use: "access <skill>", Short: "Show provider sign-in requirements and optionally check a local CLI session", Args: cobra.ExactArgs(1),
	RunE: func(cmd *cobra.Command, args []string) error {
		source, err := skillservice.Source(args[0])
		if err != nil {
			return err
		}
		access := skillservice.SkillAccess{Authentication: "unverified", Instructions: "Consult the original skill for its provider and sign-in requirements."}
		if source.Official != nil {
			access = source.Official.Access
		}
		result := map[string]any{"skill": args[0], "access": access, "connection": "unchecked"}
		if ids := skillservice.ManagedProviders(args[0], source.Official); len(ids) > 0 {
			result["managed_providers"] = ids
			result["managed_tools_command"] = "skill-router mcp tools " + ids[0]
		}
		if source.Official != nil && skillservice.HasCodexPlugin(source.Official.CodexPlugin) {
			result["codex_prepare"] = "skill-router skills prepare " + args[0]
		}
		if endpoint := hostedProviders[access.Provider]; endpoint != "" {
			result["official_remote_mcp"] = endpoint
			result["codex_connect"] = "skill-router skills connect " + args[0]
		}
		check, _ := cmd.Flags().GetBool("check")
		if check {
			result["connection"] = checkProvider(cmd.Context(), access)
		}
		enc := json.NewEncoder(cmd.OutOrStdout())
		enc.SetIndent("", "  ")
		return enc.Encode(result)
	},
}

func init() {
	accessCmd.Flags().Bool("check", false, "Test a supported provider CLI session without printing credentials")
}

func checkProvider(ctx context.Context, access skillservice.SkillAccess) string {
	ctx, cancel := context.WithTimeout(ctx, 10*time.Second)
	defer cancel()
	if endpoint := hostedProviders[access.Provider]; endpoint != "" {
		if bin, err := exec.LookPath("codex"); err == nil {
			if servers, err := registrations(ctx, bin); err == nil {
				server, err := providerRegistration(servers, access.Provider, endpoint)
				if err != nil {
					return "client-configuration-conflict"
				}
				if server != nil {
					switch server.Auth {
					case "oauth", "o_auth":
						return "client-reports-oauth"
					case "bearer_token":
						return "client-has-bearer-token-configured"
					default:
						return "client-connected-auth-unconfirmed"
					}
				}
			}
		}
	}
	if access.Authentication == "none" {
		return "not-required"
	}
	// These are fixed, read-only identity commands. Metadata never supplies executable arguments.
	probes := map[string][]string{"github": {"gh", "auth", "status"}, "cloudflare": {"wrangler", "whoami", "--json"}, "vercel": {"vercel", "whoami"}}
	args := probes[access.Provider]
	if len(args) == 0 {
		return "check-in-provider"
	}
	bin, err := exec.LookPath(args[0])
	if err != nil {
		return "provider-cli-unavailable"
	}
	c := exec.CommandContext(ctx, bin, args[1:]...)
	if access.Provider == "cloudflare" {
		data, err := c.Output()
		if err != nil {
			return "unconfirmed"
		}
		var identity struct {
			Email    string            `json:"email"`
			Accounts []json.RawMessage `json:"accounts"`
		}
		if json.Unmarshal(data, &identity) != nil || (identity.Email == "" && len(identity.Accounts) == 0) {
			return "unconfirmed"
		}
	} else if err := c.Run(); err != nil {
		return "unconfirmed"
	}
	return fmt.Sprintf("authenticated-via-%s", args[0])
}
