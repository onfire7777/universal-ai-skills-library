// Package managedmcp connects to reviewed publisher services directly from the router.
package managedmcp

import (
	"fmt"
	"net/url"
	"os"
	"sort"
	"strings"
)

type Provider struct {
	Name         string
	Endpoint     string
	Public       bool
	HostOnlyAuth bool
	ClientIDEnv  string
}

var providers = map[string]Provider{
	"context-mode":     {Name: "context-mode", Public: true},
	"n8n":              {Name: "n8n"},
	"gemini-notebook":  {Name: "gemini-notebook"},
	"firecrawl-public": {Name: "firecrawl-public", Endpoint: "https://mcp.firecrawl.dev/v2/mcp", Public: true},
	"firecrawl":        {Name: "firecrawl", Endpoint: "https://mcp.firecrawl.dev/v2/mcp-oauth"},
	"exa":              {Name: "exa", Endpoint: "https://mcp.exa.ai/mcp", Public: true},
	"mapbox":           {Name: "mapbox", Endpoint: "https://mcp.mapbox.com/mcp"},
	"stripe":           {Name: "stripe", Endpoint: "https://mcp.stripe.com"},
	"openai-docs":      {Name: "openai-docs", Endpoint: "https://developers.openai.com/mcp", Public: true},
	"excalidraw":       {Name: "excalidraw", Endpoint: "https://mcp.excalidraw.com", Public: true},
	"cloudflare-docs":  {Name: "cloudflare-docs", Endpoint: "https://docs.mcp.cloudflare.com/mcp", Public: true},
	"cloudflare":       {Name: "cloudflare", Endpoint: "https://bindings.mcp.cloudflare.com/mcp"},
	"posthog":          {Name: "posthog", Endpoint: "https://mcp.posthog.com/mcp"},
	"vercel":           {Name: "vercel", Endpoint: "https://mcp.vercel.com", HostOnlyAuth: true},
	"google-drive":     {Name: "google-drive", Endpoint: "https://drivemcp.googleapis.com/mcp/v1", ClientIDEnv: "SKILL_ROUTER_GOOGLE_CLIENT_ID"},
	"supabase":         {Name: "supabase", Endpoint: "https://mcp.supabase.com/mcp"},
	"notion":           {Name: "notion", Endpoint: "https://mcp.notion.com/mcp"},
}

func Lookup(name string) (Provider, error) {
	p, ok := providers[name]
	if !ok {
		return Provider{}, fmt.Errorf("no router-managed publisher MCP named %q", name)
	}
	if name == "n8n" {
		origin := os.Getenv("SKILL_ROUTER_N8N_URL")
		if origin == "" {
			origin = os.Getenv("N8N_API_URL")
		}
		if origin == "" {
			return Provider{}, fmt.Errorf("select your n8n instance by setting SKILL_ROUTER_N8N_URL to its HTTPS server URL")
		}
		u, e := url.Parse(origin)
		if e != nil || u.Scheme != "https" || u.Hostname() == "" || u.User != nil || u.RawQuery != "" || u.Fragment != "" {
			return Provider{}, fmt.Errorf("n8n requires an HTTPS instance URL without embedded credentials")
		}
		if !strings.HasSuffix(u.Path, "/mcp-server/http") {
			u.Path = strings.TrimSuffix(u.Path, "/") + "/mcp-server/http"
		}
		p.Endpoint = u.String()
	}
	return p, nil
}

func Names() []string {
	names := make([]string, 0, len(providers))
	for name := range providers {
		names = append(names, name)
	}
	sort.Strings(names)
	return names
}

// Describe returns static properties without requiring instance configuration.
func Describe(name string) Provider { return providers[name] }
