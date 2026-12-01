package skillservice

import (
	"fmt"
	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/accountpolicy"
	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/managedmcp"
	"regexp"
	"slices"
	"strings"
)

var skillCommand = regexp.MustCompile("(?m)(?:^\\s*(?:\\$\\s*)?|`|\\bskill-router cli )([a-z][a-z0-9-]*)\\s+(?:--\\s+)?[a-z][a-z0-9-]*")
var skillMCP = regexp.MustCompile(`(?:\bmcp__([a-z0-9_-]+)__|\bskill-router mcp (?:tools|call) ([a-z0-9_-]+))`)
var routedCLI = regexp.MustCompile(`\bskill-router cli ([a-z][a-z0-9-]*)`)
var authMention = regexp.MustCompile(`(?i)\b(sign[ -]?in|log[ -]?in|api[ -]?key|oauth|access token)\b`)

// Requirements describe the selected workflow, independently of the current
// session. State checks remain the responsibility of check-auth.
func skillAccounts(name string, source SkillSource, body string) []accountpolicy.Entry {
	var notices []accountpolicy.Entry
	if o := source.Official; o != nil && o.Access.Authentication != "" && o.Access.Authentication != "none" {
		notices = append(notices, accountpolicy.Entry{Kind: "skill", Name: name, Provider: o.Access.Provider, Requirement: o.Access.Authentication, Status: "unchecked", Action: o.Access.Instructions})
	}
	if o := source.Official; o != nil && strings.HasSuffix(o.CodexPlugin, "@openai-curated-remote") {
		notices = append(notices, accountpolicy.Entry{Kind: "skill", Name: name, Provider: "OpenAI", Requirement: "private-plugin-access", Status: "unchecked", Action: "If the publisher requests ChatGPT sign-in, run skill-router skills sign-in codex."})
	}
	providers := ManagedProviders(name, source.Official)
	for _, m := range skillMCP.FindAllStringSubmatch(body, -1) {
		id := strings.ReplaceAll(m[1]+m[2], "_", "-")
		if !slices.Contains(providers, id) {
			providers = append(providers, id)
		}
	}
	for _, id := range providers {
		if !slices.Contains(managedmcp.Names(), id) {
			notices = append(notices, accountpolicy.Entry{Kind: "mcp", Name: id, Requirement: "unverified", Status: "unknown", Action: "Check this MCP connection in its host before using account operations."})
			continue
		}
		e := accountpolicy.MCP(id)
		if e.Requirement != "none" {
			notices = append(notices, e)
		}
	}
	commands := map[string]bool{}
	for _, m := range skillCommand.FindAllStringSubmatch(body, -1) {
		commands[m[1]] = true
	}
	for _, cli := range accountpolicy.CLIs {
		if commands[cli.Name] && cli.Requirement != "none" {
			notices = append(notices, accountpolicy.Entry{Kind: "cli", Name: cli.Name, Provider: cli.Provider, Requirement: cli.Requirement, Status: "unchecked", Action: cli.Action})
		}
	}
	for _, m := range routedCLI.FindAllStringSubmatch(body, -1) {
		id := m[1]
		if !slices.ContainsFunc(accountpolicy.CLIs, func(c accountpolicy.CLI) bool { return c.Name == id }) && !slices.ContainsFunc(notices, func(e accountpolicy.Entry) bool { return e.Kind == "cli" && e.Name == id }) {
			notices = append(notices, accountpolicy.Entry{Kind: "cli", Name: id, Requirement: "unverified", Status: "unknown", Action: "Consult this executable's publisher for account requirements."})
		}
	}
	if strings.HasPrefix(name, "skills-sh-") && authMention.MatchString(body) && len(notices) == 0 {
		notices = append(notices, accountpolicy.Entry{Kind: "skill", Name: name, Requirement: "publisher-mentions-authentication", Status: "unknown", Action: "The publisher mentions account access. Check the selected operation's instructions before asking the user to sign in."})
	}
	return notices
}

func accountGuidance(notices []accountpolicy.Entry) string {
	var b strings.Builder
	for _, e := range notices {
		fmt.Fprintf(&b, "Account access (%s %s, %s): %s\n", e.Kind, e.Name, e.Requirement, e.Action)
	}
	if len(notices) > 0 {
		b.WriteString("Tell the user when the selected operation requires sign-in or consent. Use check-auth for session status.\n\n")
	}
	return b.String()
}
