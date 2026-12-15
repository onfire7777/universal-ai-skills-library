package accountpolicy

import "github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/managedmcp"

type Entry struct {
	Kind        string `json:"kind"`
	Name        string `json:"name"`
	Provider    string `json:"provider,omitempty"`
	Requirement string `json:"requirement"`
	Status      string `json:"status"`
	Action      string `json:"action"`
}
type CLI struct{ Name, Provider, Requirement, Action string }

var CLIs = []CLI{
	{"jq", "jqlang", "none", "Local JSON processing requires no account."},
	{"rg", "ripgrep", "none", "Local text search requires no account."},
	{"bun", "Bun", "none", "The local JavaScript runtime requires no account."},
	{"claude", "Anthropic", "operation-dependent", "Use skill-router cli claude -- auth login if Anthropic requests sign-in."},
	{"printing-press-library", "Printing Press", "operation-dependent", "Catalog searches require no login. The selected downstream CLI can require its own provider account."},
	{"excalidraw", "Excalidraw", "operation-dependent", "Local diagrams and exports need no account. Workspace operations require Excalidraw+ authorization."},
	{"gstack-diagram", "GStack", "none", "The local offline diagram renderer requires no account."},
	{"graphify", "Graphify", "operation-dependent", "Local source graph operations require no login. Hosted analysis uses the selected publisher account."},
	{"go", "Go", "operation-dependent", "Go toolchain operations run locally. Private modules may use the source host’s credentials."},
	{"node", "Node.js", "none", "The router provisions Node for local JavaScript execution."},
	{"stripe", "Stripe", "required-for-account-operations", "Use skill-router cli stripe -- login for the intended Stripe account."},
	{"supabase", "Supabase", "operation-dependent", "Local project work needs no account. Use skill-router cli supabase -- login for hosted projects."},
	{"cli-printing-press", "Printing Press", "operation-dependent", "Local CLI workflows need no account. Remote publishing uses the selected repository’s GitHub access."},
	{"skill-router", "router", "none", "Local routing, inventory and search need no account."},
	{"gsd-run", "OpenGSD", "none", "Local project queries need no account."},
	{"codex", "OpenAI", "operation-dependent", "Use skill-router skills sign-in codex for ChatGPT catalog access if challenged."},
	{"gh", "GitHub", "required-for-account-operations", "Use skill-router cli gh -- auth login for private repositories or authenticated changes."},
	{"wrangler", "Cloudflare", "required-for-account-operations", "Use skill-router cli wrangler -- login or a scoped Cloudflare API token for account operations."},
	{"vercel", "Vercel", "required-for-account-operations", "Use skill-router cli vercel -- login for the intended team."},
	{"nlm", "Gemini Notebook", "required-for-account-operations", "Use skill-router skills notebook -- login for private notebook operations."},
	{"gws", "Google Workspace", "required-for-account-operations", "Authorize the intended Google account with skill-router cli gws -- auth login."},
	{"firecrawl", "Firecrawl", "required-for-account-operations", "Use skill-router cli firecrawl -- login for hosted API operations."},
	{"coderabbit", "CodeRabbit", "required-for-account-operations", "Use coderabbit auth login --agent for live code review."},
	{"hf", "Hugging Face", "operation-dependent", "Public searches need no account. Use hf auth login for private resources."},
	{"git", "Git", "operation-dependent", "Local Git needs no account. A private remote uses that host’s credentials."},
	{"crwl", "Crawl4AI", "operation-dependent", "Local crawling needs no account. A private site or hosted model uses its own credentials."},
	{"pp", "Printing Press", "operation-dependent", "Inspect the selected integration using skill-router print auth doctor."},
	{"instagram-cli", "Instagram", "operation-dependent", "Account operations use the publisher CLI’s Instagram session."},
	{"x", "X", "operation-dependent", "Account operations use the publisher CLI’s X session."},
}

func MCP(id string) Entry {
	p := managedmcp.Describe(id)
	e := Entry{"mcp", id, id, "required-for-account-operations", "unchecked", "The router opens the publisher’s authorization flow when the selected operation requires it."}
	if p.Public {
		e.Requirement = "none"
		e.Status = "no-sign-in"
		e.Action = "The publisher offers this endpoint without a login."
	}
	if id == "n8n" {
		e.Action = "Select the intended HTTPS n8n instance, then authorize its MCP connection if challenged."
	}
	if p.HostOnlyAuth {
		e.Action = "Authorize private operations through the publisher-approved host."
	}
	if id == "gemini-notebook" {
		e.Action = "Tool discovery is local. Private notebook operations use your Google account. Run skill-router skills notebook -- login when challenged."
	}
	return e
}
