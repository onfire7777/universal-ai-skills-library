package managedmcp

import (
	"context"
	"encoding/json"
	"fmt"
	"github.com/modelcontextprotocol/go-sdk/mcp"
	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/managedruntime"
	"io"
	"strings"
	"time"
)

// Run opens a short-lived publisher session for the requested operation. Skill
// loads and preflight searches never open a connection or initiate sign-in.
func Run(ctx context.Context, provider, tool string, args map[string]any, interactive bool, diagnostics io.Writer) (json.RawMessage, error) {
	p, err := Lookup(provider)
	if err != nil {
		return nil, err
	}
	return run(ctx, p, tool, args, interactive, diagnostics)
}

// Excalidraw reserves export and checkpoint tools for its interactive app.
// Apply the same boundary to discovery and direct calls from CLI and MCP clients.
func toolAvailable(provider, tool string) bool {
	switch provider {
	case "excalidraw":
		return tool == "read_me" || tool == "create_view"
	case "context-mode":
		return tool == "ctx_doctor" || tool == "ctx_stats"
	}
	return true
}

func run(ctx context.Context, p Provider, tool string, args map[string]any, interactive bool, diagnostics io.Writer) (json.RawMessage, error) {
	ctx, cancel := context.WithTimeout(ctx, 5*time.Minute)
	defer cancel()
	var transport mcp.Transport
	if tool != "" && !toolAvailable(p.Name, tool) {
		if p.Name == "context-mode" {
			return nil, fmt.Errorf("context-mode exposes the reviewed doctor and stats operations")
		}
		return nil, fmt.Errorf("%s does not expose %q through the router", p.Name, tool)
	}
	if p.Name == "context-mode" {
		cmd, err := managedruntime.ContextModeCommand(ctx)
		if err != nil {
			return nil, err
		}
		cmd.Stderr = diagnostics
		transport = &mcp.CommandTransport{Command: cmd}
	} else if p.Name == "gemini-notebook" {
		cmd, err := managedruntime.NotebookCommand(ctx, "notebooklm-mcp")
		if err != nil {
			return nil, err
		}
		cmd.Stderr = diagnostics
		transport = &mcp.CommandTransport{Command: cmd}
	} else {
		remote := &mcp.StreamableClientTransport{Endpoint: p.Endpoint, DisableStandaloneSSE: true, MaxRetries: -1}
		if !p.Public {
			remote.OAuthHandler = &authorization{provider: p, interactive: interactive, diagnostics: diagnostics}
		}
		transport = remote
	}
	client := mcp.NewClient(&mcp.Implementation{Name: "universal-ai-skills-router", Version: "1"}, nil)
	session, err := client.Connect(ctx, transport, nil)
	if err != nil {
		return nil, fmt.Errorf("%s connection: %w", p.Name, err)
	}
	defer session.Close()
	if tool == "" {
		result := []*mcp.Tool{}
		for t, err := range session.Tools(ctx, nil) {
			if err != nil {
				return nil, err
			}
			if toolAvailable(p.Name, t.Name) {
				result = append(result, t)
			}
		}
		return json.Marshal(result)
	}
	result, err := session.CallTool(ctx, &mcp.CallToolParams{Name: tool, Arguments: args})
	if err != nil {
		return nil, err
	}
	data, err := json.Marshal(result)
	if err != nil {
		return nil, err
	}
	if p.Name == "gemini-notebook" {
		fields, ok := result.StructuredContent.(map[string]any)
		if ok && fields["status"] == "error" {
			message, _ := fields["error"].(string)
			if strings.HasPrefix(message, "No authentication found.") {
				if !interactive {
					return nil, fmt.Errorf("sign-in required by Gemini Notebook for this operation")
				}
				fmt.Fprintln(diagnostics, "Sign in to your notebook account in the publisher browser window.")
				login, e := managedruntime.NotebookCommand(ctx, "nlm", "login")
				if e != nil {
					return nil, e
				}
				if e = login.Run(); e != nil {
					return nil, fmt.Errorf("the publisher notebook sign-in did not complete: %w", e)
				}
				// The preceding response explicitly rejected the request before authentication.
				return run(ctx, p, tool, args, false, diagnostics)
			}
			return data, fmt.Errorf("Gemini Notebook reported an error for tool %q", tool)
		}
	}
	if result.IsError {
		return data, fmt.Errorf("%s rejected tool %q", p.Name, tool)
	}
	return data, nil
}
