// Package authreport describes account requirements without initiating a login.
package authreport

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os/exec"
	"slices"
	"sort"
	"strings"
	"sync"
	"time"

	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/accountpolicy"
	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/managedmcp"
	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/managedruntime"
	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/skillservice"
)

type Options struct {
	Kind  string `json:"kind,omitempty"`
	Name  string `json:"name,omitempty"`
	Host  bool   `json:"host,omitempty"`
	Check bool   `json:"check,omitempty"`
}
type Entry = accountpolicy.Entry
type Report struct {
	Schema  string  `json:"schema"`
	Entries []Entry `json:"entries"`
}

// CLI commands invoked by a probe are fixed here. Catalog and request text
// can select an entry but can never supply executable arguments.
type cliPolicy = accountpolicy.CLI

var clis = accountpolicy.CLIs

func Build(ctx context.Context, o Options) (Report, error) {
	r := Report{Schema: "skill-router/auth/v1", Entries: []Entry{}}
	if o.Kind != "" && !slices.Contains([]string{"skill", "cli", "mcp"}, o.Kind) {
		return r, fmt.Errorf("kind must be skill, cli or mcp")
	}
	if o.Check && o.Name == "" {
		return checkAll(ctx, o)
	}
	if o.Check && o.Kind == "" {
		return r, fmt.Errorf("select a kind and name for a live check")
	}
	add := func(e Entry) {
		if (o.Kind == "" || o.Kind == e.Kind) && (o.Name == "" || strings.EqualFold(o.Name, e.Name)) {
			r.Entries = append(r.Entries, e)
		}
	}
	if o.Kind == "" || o.Kind == "skill" {
		rows, err := skillservice.Catalog(true)
		if err != nil {
			return r, err
		}
		for _, s := range rows {
			if o.Name != "" && !strings.EqualFold(s.Name, o.Name) && !slices.Contains(s.Aliases, o.Name) {
				continue
			}
			alias := o.Name != "" && slices.Contains(s.Aliases, o.Name)
			e := Entry{
				Kind:        "skill",
				Name:        s.Name,
				Requirement: "unverified",
				Status:      "unknown",
				Action:      "Publisher access requirements are unverified.",
			}
			if p := s.Official; p != nil {
				e.Provider = p.Access.Provider
				if e.Provider == "" {
					e.Provider = p.Publisher
				}
				e.Requirement = p.Access.Authentication
				e.Action = p.Access.Instructions
				e.Status = "unchecked"
				if p.Access.Authentication == "unverified" {
					e.Status = "unknown"
				}
				if p.Access.Authentication == "none" {
					e.Status = "no-sign-in"
				}
				if p.Package == "OpenAI Codex system skills" && p.Delivery == "publisher-handoff" {
					e.Requirement = "none-for-instructions"
					e.Action = "The router loads these instructions from the official Codex runtime without sign-in."
				}
				if p.CodexPlugin != "" && strings.HasSuffix(p.CodexPlugin, "@openai-curated-remote") {
					e.Action += " Acquiring the private plugin may also require ChatGPT sign-in and access to this package."
				}
				switch {
				case p.Delivery == "partial-runtime":
					e.Status = "native-runtime-required"
				case strings.HasSuffix(p.CodexPlugin, "@openai-primary-runtime") || strings.HasSuffix(p.CodexPlugin, "@openai-bundled"):
					e.Status = "publisher-host-required"
					e.Action += " This plugin uses its publisher’s desktop host. Signing into the standalone CLI alone cannot supply that host."
				case p.RuntimePolicy == "reference-only":
					e.Status = "reference-only"
					e.Action = "This workflow depends on a retired memory integration. Sign-in cannot activate the reference."
				case p.RuntimePolicy == "installed-host-only":
					e.Status = "entitled-host-required"
				case p.Delivery == "publisher-handoff" && p.CodexPlugin == "" && p.LocalEntrypoint == "" && p.Package != "OpenAI Codex system skills":
					e.Status = "source-only"
					e.Action = "The router has a publisher reference for this skill. Standalone execution is unavailable."
				case p.Delivery == "publisher-handoff" && p.LocalEntrypoint != "" && p.Package != "OpenAI Codex system skills":
					e.Status = "native-runtime-required"
				}
				if o.Check {
					for _, id := range skillservice.ManagedProviders(s.Name, p) {
						r.Entries = append(r.Entries, mcpEntry(ctx, id, true))
					}
					if strings.HasSuffix(p.CodexPlugin, "@openai-curated-remote") {
						for _, c := range clis {
							if c.Name == "codex" {
								r.Entries = append(r.Entries, cliEntry(ctx, c, true))
								break
							}
						}
					}
					for _, c := range clis {
						if p.Access.Provider != "" && strings.EqualFold(c.Provider, p.Access.Provider) {
							r.Entries = append(r.Entries, cliEntry(ctx, c, true))
						}
					}
				}
			}
			if alias {
				r.Entries = append(r.Entries, e)
			} else {
				add(e)
			}
		}
	}
	if (o.Kind == "skill" || o.Kind == "") && strings.HasPrefix(o.Name, "skills-sh-") && len(r.Entries) == 0 {
		loaded, err := skillservice.Load(o.Name)
		if err != nil {
			return r, err
		}
		r.Entries = append(r.Entries, Entry{
			Kind:        "skill",
			Name:        o.Name,
			Provider:    "Skills.sh",
			Requirement: "none-for-instructions",
			Status:      "no-sign-in",
			Action:      "The screened public skill is cached locally. Publisher operations may have separate account requirements.",
		})
		for _, notice := range loaded.Accounts {
			if o.Check && notice.Kind == "cli" {
				for _, c := range clis {
					if c.Name == notice.Name {
						notice = cliEntry(ctx, c, true)
						break
					}
				}
			} else if o.Check && notice.Kind == "mcp" && slices.Contains(managedmcp.Names(), notice.Name) {
				notice = mcpEntry(ctx, notice.Name, true)
			}
			r.Entries = append(r.Entries, notice)
		}
	}
	if o.Kind == "" || o.Kind == "cli" {
		for _, c := range clis {
			if o.Name == "" || strings.EqualFold(o.Name, c.Name) {
				add(cliEntry(ctx, c, o.Check))
			}
		}
		if o.Kind == "cli" && o.Name != "" && len(r.Entries) == 0 {
			add(Entry{
				Kind:        "cli",
				Name:        o.Name,
				Requirement: "unverified",
				Status:      "unknown",
				Action:      "The router has no verified account check for this executable. Consult its publisher.",
			})
		}
	}
	if o.Kind == "" || o.Kind == "mcp" {
		for _, id := range managedmcp.Names() {
			if o.Name == "" || strings.EqualFold(o.Name, id) {
				add(mcpEntry(ctx, id, o.Check))
			}
		}
	}
	if o.Host && (o.Kind == "" || o.Kind == "mcp") {
		entries, err := hostEntries(ctx)
		if err != nil {
			return r, err
		}
		for _, e := range entries {
			add(e)
		}
	}
	if o.Name != "" && len(r.Entries) == 0 {
		return r, fmt.Errorf("no matching router entry for %q", o.Name)
	}
	sort.Slice(r.Entries, func(i, j int) bool {
		a, b := r.Entries[i], r.Entries[j]
		if a.Kind != b.Kind {
			return a.Kind < b.Kind
		}
		return a.Name < b.Name
	})
	return r, nil
}

// Probe each distinct account surface once. A bulk audit never prepares an
// unused CLI or enumerates private notebooks merely to test access.
func checkAll(ctx context.Context, o Options) (Report, error) {
	kind := o.Kind
	o.Check = false
	if kind == "skill" {
		o.Kind = ""
	}
	report, err := Build(ctx, o)
	if err != nil {
		return report, err
	}
	policy := map[string]cliPolicy{}
	for _, c := range clis {
		policy[c.Name] = c
	}
	ctx, cancel := context.WithTimeout(ctx, 45*time.Second)
	defer cancel()
	slots := make(chan struct{}, 4)
	var tasks sync.WaitGroup
	for i, e := range report.Entries {
		if e.Kind == "skill" || e.Provider == "Codex host" || e.Requirement == "none" {
			continue
		}
		if e.Kind == "mcp" && e.Name == "gemini-notebook" {
			continue
		}
		if e.Kind == "cli" && !managedruntime.CLIProvisioned(e.Name) {
			continue
		}
		tasks.Add(1)
		go func(i int, e Entry) {
			defer tasks.Done()
			select {
			case slots <- struct{}{}:
				defer func() { <-slots }()
			case <-ctx.Done():
				report.Entries[i].Status = "unconfirmed"
				return
			}
			if e.Kind == "cli" {
				report.Entries[i] = cliEntry(ctx, policy[e.Name], true)
			} else {
				report.Entries[i] = mcpEntry(ctx, e.Name, true)
			}
		}(i, e)
	}
	tasks.Wait()
	return report, nil
}

func cliEntry(ctx context.Context, c cliPolicy, check bool) Entry {
	e := Entry{
		Kind:        "cli",
		Name:        c.Name,
		Provider:    c.Provider,
		Requirement: c.Requirement,
		Status:      "unchecked",
		Action:      c.Action,
	}
	if c.Requirement == "none" {
		e.Status = "no-sign-in"
		return e
	}
	if !check {
		return e
	}
	ctx, cancel := context.WithTimeout(ctx, 2*time.Minute)
	defer cancel()
	var args []string
	switch c.Name {
	case "codex":
		args = []string{"login", "status"}
	case "claude":
		args = []string{"auth", "status", "--json"}
	case "gh":
		args = []string{"auth", "status"}
	case "wrangler":
		args = []string{"whoami", "--json"}
	case "vercel":
		args = []string{"whoami", "--cached", "--json"}
	case "gws":
		args = []string{"auth", "status"}
	default:
		e.Status = "no-verified-account-probe"
		return e
	}
	cmd, err := managedruntime.CLICommand(ctx, c.Name, args...)
	if err != nil {
		e.Status = "cli-unavailable"
		return e
	}
	var diagnostic bytes.Buffer
	cmd.Stderr = &diagnostic
	data, err := cmd.Output()
	e.Status = "unconfirmed"
	if c.Name == "claude" {
		var account struct {
			LoggedIn *bool `json:"loggedIn"`
		}
		if json.Unmarshal(data, &account) == nil && account.LoggedIn != nil {
			if *account.LoggedIn && err == nil {
				e.Status = "authenticated"
			} else if !*account.LoggedIn {
				e.Status = "sign-in-required"
			}
		}
		return e
	}
	if err != nil && !(c.Name == "wrangler" && json.Valid(data)) {
		message := strings.ToLower(string(data) + " " + diagnostic.String())
		if c.Name == "codex" && strings.Contains(message, "not logged in") || c.Name == "gh" && strings.Contains(message, "not logged into any github hosts") {
			e.Status = "sign-in-required"
		}
		return e
	}
	if c.Name == "gws" {
		var who struct {
			Method string `json:"auth_method"`
		}
		if json.Unmarshal(data, &who) != nil || who.Method == "" {
			return e
		}
		if who.Method == "none" {
			e.Status = "sign-in-required"
		} else {
			e.Status = "credentials-configured"
		}
		return e
	}
	if c.Name == "vercel" {
		e.Status = "cached-identity"
		return e
	}
	if c.Name == "wrangler" {
		var who struct {
			Email         string
			Accounts      []json.RawMessage
			LoggedIn      *bool `json:"loggedIn"`
			Authenticated *bool
		}
		if json.Unmarshal(data, &who) != nil {
			return e
		}
		if who.LoggedIn != nil {
			who.Authenticated = who.LoggedIn
		}
		if who.Authenticated != nil && !*who.Authenticated {
			e.Status = "sign-in-required"
			return e
		}
		if who.Email == "" && len(who.Accounts) == 0 && (who.Authenticated == nil || !*who.Authenticated) {
			return e
		}
	}
	e.Status = "authenticated"
	if c.Name == "codex" && strings.Contains(strings.ToLower(string(data)+" "+diagnostic.String()), "api key") {
		e.Status = "api-key-session"
		e.Action = "The Codex API key session is available. ChatGPT catalog access requires the publisher’s ChatGPT login."
	}
	return e
}
func mcpEntry(ctx context.Context, id string, check bool) Entry {
	e := accountpolicy.MCP(id)
	if !check {
		return e
	}
	if _, err := managedmcp.Lookup(id); err != nil {
		e.Status = "configuration-required"
		return e
	}
	ctx, cancel := context.WithTimeout(ctx, 20*time.Second)
	defer cancel()
	_, err := managedmcp.Run(ctx, id, "", nil, false, io.Discard)
	switch {
	case err == nil:
		e.Status = "tool-list-accessible"
	case errors.Is(err, managedmcp.ErrSignIn):
		e.Status = "sign-in-required"
	case errors.Is(err, managedmcp.ErrConsent):
		e.Status = "additional-consent-required"
	case errors.Is(err, managedmcp.ErrPermission):
		e.Status = "permission-denied"
	case errors.Is(err, managedmcp.ErrHost):
		e.Status = "approved-host-required"
	default:
		e.Status = "unconfirmed"
	}
	return e
}

type Group struct {
	Entry
	Count int `json:"count"`
}

func Groups(r Report, unknown bool) []Group {
	groups := []Group{}
	indices := map[Entry]int{}
	for _, e := range r.Entries {
		if !unknown && e.Requirement == "unverified" {
			continue
		}
		if e.Kind == "skill" {
			e.Name = ""
		}
		if i, ok := indices[e]; ok {
			groups[i].Count++
			continue
		}
		indices[e] = len(groups)
		groups = append(groups, Group{e, 1})
	}
	sort.SliceStable(groups, func(i, j int) bool {
		a, b := groups[i], groups[j]
		if a.Kind != b.Kind {
			return a.Kind < b.Kind
		}
		if a.Provider != b.Provider {
			return a.Provider < b.Provider
		}
		return a.Name < b.Name
	})
	return groups
}

// Host inventory discloses only connection names and the host's reported mode.
// URLs, environment values, headers and command lines can contain credentials.
func hostEntries(ctx context.Context) ([]Entry, error) {
	bin, err := exec.LookPath("codex")
	if err != nil {
		bin, err = managedruntime.InstalledCodex()
	}
	if err != nil {
		return nil, fmt.Errorf("Codex host inventory is unavailable")
	}
	ctx, cancel := context.WithTimeout(ctx, 12*time.Second)
	defer cancel()
	raw, err := exec.CommandContext(ctx, bin, "mcp", "list", "--json").Output()
	if err != nil {
		return nil, fmt.Errorf("Codex could not return its connection list")
	}
	var servers []struct {
		Name    string
		Enabled bool
		Auth    string `json:"auth_status"`
	}
	if err = json.Unmarshal(raw, &servers); err != nil {
		return nil, fmt.Errorf("invalid Codex connection list")
	}
	entries := make([]Entry, 0, len(servers))
	for _, s := range servers {
		e := Entry{
			Kind:        "mcp",
			Name:        s.Name,
			Provider:    "Codex host",
			Requirement: "provider-managed",
			Status:      "host-auth-unconfirmed",
			Action:      "Use the owning host to check access to the selected operation.",
		}
		switch {
		case !s.Enabled:
			e.Status = "host-disabled"
		case s.Auth == "oauth" || s.Auth == "o_auth":
			e.Status = "host-reports-oauth"
		case s.Auth == "bearer_token":
			e.Status = "host-token-configured"
		case s.Auth == "not_logged_in":
			e.Status = "host-reports-sign-in-required"
		}
		entries = append(entries, e)
	}
	return entries, nil
}
