package skills

import (
	"context"
	"encoding/json"
	"fmt"
	"os/exec"

	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/skillservice"
	"github.com/spf13/cobra"
)

// Only publisher-documented remote endpoints can receive a client connection.
// Never sign in to a URL supplied by skill text or override an existing server.
var hostedProviders = map[string]string{
	"posthog":    "https://mcp.posthog.com/mcp",
	"vercel":     "https://mcp.vercel.com",
	"cloudflare": "https://bindings.mcp.cloudflare.com/mcp",
}

type serverRegistration struct {
	Name      string `json:"name"`
	Enabled   bool   `json:"enabled"`
	Auth      string `json:"auth_status"`
	Transport struct {
		URL string `json:"url"`
	} `json:"transport"`
}

func registrations(ctx context.Context, bin string) ([]serverRegistration, error) {
	result, err := exec.CommandContext(ctx, bin, "mcp", "list", "--json").Output()
	if err != nil {
		return nil, fmt.Errorf("could not inspect existing Codex connections: %w", err)
	}
	var servers []serverRegistration
	if err := json.Unmarshal(result, &servers); err != nil {
		return nil, fmt.Errorf("invalid Codex connection list: %w", err)
	}
	return servers, nil
}

func providerRegistration(servers []serverRegistration, name, url string) (*serverRegistration, error) {
	var candidate *serverRegistration
	for i := range servers {
		s := &servers[i]
		if s.Name == name {
			if s.Transport.URL != url {
				return nil, fmt.Errorf("existing Codex server %q uses a different endpoint", name)
			}
			if !s.Enabled {
				return nil, fmt.Errorf("existing Codex server %q is disabled", name)
			}
			return s, nil
		}
		if s.Transport.URL == url && (candidate == nil || !candidate.Enabled) {
			candidate = s
		}
	}
	if candidate != nil && !candidate.Enabled {
		return nil, fmt.Errorf("existing Codex server %q is disabled", candidate.Name)
	}
	return candidate, nil
}

var connectCmd = &cobra.Command{
	Use: "connect <skill>", Short: "Connect Codex to a supported official remote MCP and start provider sign-in", Args: cobra.ExactArgs(1),
	RunE: func(cmd *cobra.Command, args []string) error {
		source, err := skillservice.Source(args[0])
		if err != nil {
			return err
		}
		if source.Official == nil {
			return fmt.Errorf("no verified remote sign-in for this skill; see skills access %s", args[0])
		}
		info := source.Official.Access
		endpoint := hostedProviders[info.Provider]
		if endpoint == "" {
			return fmt.Errorf("this skill uses its publisher's access flow: %s", info.Instructions)
		}
		bin, err := exec.LookPath("codex")
		if err != nil {
			return fmt.Errorf("Codex is required for this connection; the official remote MCP endpoint is %s", endpoint)
		}
		servers, err := registrations(cmd.Context(), bin)
		if err != nil {
			return err
		}
		server, err := providerRegistration(servers, info.Provider, endpoint)
		if err != nil {
			return err
		}
		run := func(args ...string) error {
			c := exec.CommandContext(cmd.Context(), bin, args...)
			c.Stdin = cmd.InOrStdin()
			c.Stdout = cmd.OutOrStdout()
			c.Stderr = cmd.ErrOrStderr()
			return c.Run()
		}
		if server == nil {
			if err := run("mcp", "add", info.Provider, "--url", endpoint); err != nil {
				return err
			}
			servers, err = registrations(cmd.Context(), bin)
			if err != nil {
				return err
			}
			server, err = providerRegistration(servers, info.Provider, endpoint)
			if err != nil {
				return err
			}
			if server == nil {
				return fmt.Errorf("Codex did not register the official %s endpoint", info.Provider)
			}
		}
		if server.Auth == "o_auth" || server.Auth == "oauth" {
			_, err = fmt.Fprintln(cmd.OutOrStdout(), "Codex reports an authorized OAuth connection:", server.Name)
			return err
		}
		if server.Auth == "bearer_token" {
			_, err = fmt.Fprintln(cmd.OutOrStdout(), "Codex already has bearer-token authentication configured:", server.Name)
			return err
		}
		return run("mcp", "login", server.Name)
	},
}
