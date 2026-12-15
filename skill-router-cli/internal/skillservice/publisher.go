package skillservice

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/managedruntime"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
)

// These publisher selectors were reviewed for on-demand acquisition through Codex.
var permittedPlugin = map[string]bool{
	"agent-consent-patterns@openai-curated-remote":               true,
	"impeccable@openai-curated-remote":                           true,
	"cloud-environment@openai-curated-remote":                    true,
	"context-mode@context-mode":                                  true,
	"plan@openai-bundled":                                        true,
	"app-69c28d6aedac81919502a88c2179e20c@openai-curated-remote": true,
	"app-69dd11f3e50c8191b1ca48d03cf7e2ad@openai-curated-remote": true,
	"app-69ea4ed2cf7c8191b742ef3622479ddd@openai-curated-remote": true,
	"app-6a314a73f8ac819195b0d55e36b9c609@openai-curated-remote": true,
	"app-6a58503580c08191b78cc5bdaf4eba6e@openai-curated-remote": true,
	"app-6a8359df23ac8191b557db3e6296b892@openai-curated-remote": true,
	"app-6ab242dbeb5c8191ba5277534ef0c570@openai-curated-remote": true,
	"canva@openai-curated-remote":                                true,
	"computer-history@openai-bundled":                            true,
	"creative-production@openai-curated-remote":                  true,
	"data-analytics@openai-curated-remote":                       true,
	"documents@openai-primary-runtime":                           true,
	"google-drive@openai-curated-remote":                         true,
	"jam@openai-curated-remote":                                  true,
	"openai-developers@openai-curated-remote":                    true,
	"openai-templates@openai-curated-remote":                     true,
	"pages@openai-curated-remote":                                true,
	"pdf@openai-primary-runtime":                                 true,
	"plugin-management@openai-curated-remote":                    true,
	"presentations@openai-primary-runtime":                       true,
	"product-design@openai-curated-remote":                       true,
	"sites@openai-curated-remote":                                true,
	"spreadsheets@openai-primary-runtime":                        true,
	"template-creator@openai-primary-runtime":                    true,
	"uiuxdesigner@openai-curated-remote":                         true,
	"visualize@openai-bundled":                                   true,
	"work-pets@openai-curated-remote":                            true,
}

// Only these reviewed entries may be opened from an already entitled package.
var installedOnlyEntries = map[string]bool{
	"codex-security@openai-curated-remote/skills/define-security-policy/SKILL.md":            true,
	"codex-security@openai-curated-remote/skills/publish-findings/SKILL.md":                  true,
	"codex-security@openai-curated-remote/skills/propose-security-hardening/SKILL.md":        true,
	"life-science-research@openai-curated-remote/skills/biorxiv-skill/SKILL.md":              true,
	"life-science-research@openai-curated-remote/skills/civic-skill/SKILL.md":                true,
	"life-science-research@openai-curated-remote/skills/pharmgkb-skill/SKILL.md":             true,
	"life-science-research@openai-curated-remote/skills/ncbi-clinicaltables-skill/SKILL.md":  true,
	"life-science-research@openai-curated-remote/skills/genebass-gene-burden-skill/SKILL.md": true,
	"life-science-research@openai-curated-remote/skills/epigraphdb-skill/SKILL.md":           true,
	"codex-security@openai-curated-remote/skills/assess-patch-risk/SKILL.md":                 true,
	"codex-security@openai-curated-remote/skills/resolve-dependency-alert/SKILL.md":          true,
	"codex-security@openai-curated-remote/skills/threat-model-visualize/SKILL.md":            true,
	"codex-security@openai-curated-remote/skills/track-findings/SKILL.md":                    true,
	"life-science-research@openai-curated-remote/skills/biobankjapan-phewas-skill/SKILL.md":  true,
	"life-science-research@openai-curated-remote/skills/cbioportal-skill/SKILL.md":           true,
	"life-science-research@openai-curated-remote/skills/clinicaltrials-skill/SKILL.md":       true,
	"life-science-research@openai-curated-remote/skills/efo-ontology-skill/SKILL.md":         true,
	"life-science-research@openai-curated-remote/skills/finngen-phewas-skill/SKILL.md":       true,
	"life-science-research@openai-curated-remote/skills/gwas-catalog-skill/SKILL.md":         true,
	"life-science-research@openai-curated-remote/skills/ncbi-pmc-skill/SKILL.md":             true,
	"life-science-research@openai-curated-remote/skills/ukb-topmed-phewas-skill/SKILL.md":    true,
}

var nativeAcquisition sync.Mutex

type nativePlugin struct {
	ID         string `json:"pluginId"`
	Enabled    bool   `json:"enabled"`
	Version    string `json:"version"`
	AuthPolicy string `json:"authPolicy"`
	Source     struct {
		Path string `json:"path"`
		Kind string `json:"source"`
	} `json:"source"`
}

func installedPlugin(ctx context.Context, client, selector string) (*nativePlugin, error) {
	bytes, err := exec.CommandContext(ctx, client, "plugin", "list", "--json").Output()
	if err != nil {
		return nil, fmt.Errorf("Codex could not list installed publisher packages: %w", err)
	}
	var state struct {
		Installed []nativePlugin `json:"installed"`
	}
	if err = json.Unmarshal(bytes, &state); err != nil {
		return nil, err
	}
	for i := range state.Installed {
		if state.Installed[i].ID == selector {
			return &state.Installed[i], nil
		}
	}
	return nil, nil
}

var ErrCodexSignIn = errors.New("ChatGPT sign-in required")

// SignInCodex uses the publisher's browser flow and keeps credentials with Codex.
func SignInCodex(ctx context.Context, in io.Reader, out io.Writer) error {
	host, err := managedruntime.CodexHost(ctx)
	if err != nil {
		return err
	}
	status, err := exec.CommandContext(ctx, host, "login", "status").CombinedOutput()
	if err == nil && strings.Contains(strings.ToLower(string(status)), "chatgpt") {
		fmt.Fprintln(out, "Codex reports an active ChatGPT session.")
		return nil
	}
	login := exec.CommandContext(ctx, host, "login")
	login.Stdin = in
	login.Stdout = out
	login.Stderr = out
	return login.Run()
}

// PreparePublisher selects the reviewed official package. Native installations remain
// owned by their host. Diagnostics never share the router MCP protocol stream.
func PreparePublisher(ctx context.Context, name string, diagnostics io.Writer) (map[string]any, error) {
	src, err := Source(name)
	if err != nil {
		return nil, err
	}
	o := src.Official
	if o == nil {
		return nil, fmt.Errorf("no verified publisher setup recorded for %s", name)
	}
	if o.RuntimePolicy == "reference-only" {
		return nil, fmt.Errorf("%s uses a native workflow with a retired memory adapter; use skills source for its publisher reference", name)
	}
	if o.Package == "OpenAI Codex system skills" && o.Delivery == "publisher-handoff" {
		return codexSystem(ctx, o)
	}
	if o.LocalEntrypoint != "" {
		valid := false
		for _, base := range []string{".agents/skills/", ".codex/skills/"} {
			if strings.HasPrefix(o.LocalEntrypoint, base) {
				valid = true
			}
		}
		path := filepath.FromSlash(o.LocalEntrypoint)
		if !valid || !filepath.IsLocal(path) || filepath.Base(path) != "SKILL.md" {
			return nil, fmt.Errorf("invalid native skill location")
		}
		home, err := os.UserHomeDir()
		if err != nil {
			return nil, err
		}
		// Native installers can use symlinks into their own package directory.
		// Verify the original artifact before handing its location to the host.
		path = filepath.Join(home, path)
		f, err := os.Open(path)
		if err != nil {
			return nil, fmt.Errorf("publisher runtime %s is unavailable for %s", o.Package, name)
		}
		defer f.Close()
		h := sha256.New()
		if _, err = io.Copy(h, f); err != nil {
			return nil, err
		}
		if hex.EncodeToString(h.Sum(nil)) != o.SHA256 {
			return nil, fmt.Errorf("installed original for %s differs from the reviewed publisher version", name)
		}
		return map[string]any{"skill": o.Name, "host": "native-publisher-runtime", "source": path, "access": o.Access}, nil
	}
	installedOnly := installedOnlyEntries[o.CodexPlugin+"/"+o.CodexEntrypoint]
	if !permittedPlugin[o.CodexPlugin] && !installedOnly {
		if o.Delivery == "publisher-handoff" {
			return nil, fmt.Errorf("publisher runtime required for %s: %s (%s)", name, o.Package, o.Entrypoint)
		}
		dir, err := BundleDirectory(name)
		if err != nil {
			return nil, err
		}
		return map[string]any{"skill": name, "source": filepath.Join(dir, "SKILL.md"), "delivery": o.Delivery, "access": o.Access}, nil
	}
	rel := filepath.FromSlash(o.CodexEntrypoint)
	if !filepath.IsLocal(rel) || filepath.Base(rel) != "SKILL.md" {
		return nil, fmt.Errorf("invalid native skill entrypoint")
	}
	client, err := managedruntime.CodexHost(ctx)
	if err != nil {
		return nil, fmt.Errorf("preparing official host for %s: %w", name, err)
	}
	nativeAcquisition.Lock()
	defer nativeAcquisition.Unlock()
	plugin, err := installedPlugin(ctx, client, o.CodexPlugin)
	if err != nil {
		return nil, err
	}
	if plugin == nil && installedOnly {
		return nil, fmt.Errorf("%s requires an existing entitled publisher host", name)
	}
	if plugin == nil {
		acquire := exec.CommandContext(ctx, client, "plugin", "add", o.CodexPlugin)
		acquire.Stdin = nil
		acquire.Stdout = diagnostics
		var publisherError bytes.Buffer
		acquire.Stderr = io.MultiWriter(diagnostics, &publisherError)
		if err = acquire.Run(); err != nil {
			detail := strings.ToLower(publisherError.String())
			if strings.Contains(detail, "authentication required") || strings.Contains(detail, "not logged in") {
				return nil, fmt.Errorf("%w for %s. Use skill-router skills sign-in codex, then load the skill again", ErrCodexSignIn, name)
			}
			if strings.Contains(detail, "was not found") || strings.Contains(detail, "not available") {
				return nil, fmt.Errorf("Codex does not offer %s in this host or account (%s)", name, o.CodexPlugin)
			}
			return nil, fmt.Errorf("Codex could not acquire %s for this account: %w", o.CodexPlugin, err)
		}
		plugin, err = installedPlugin(ctx, client, o.CodexPlugin)
		if err != nil {
			return nil, err
		}
	}
	if plugin == nil {
		return nil, fmt.Errorf("Codex has not reported %s as installed", o.CodexPlugin)
	}
	if !plugin.Enabled {
		return nil, fmt.Errorf("publisher plugin %s is disabled in Codex", o.CodexPlugin)
	}
	// Remote marketplace records identify the package by ID rather than by
	// filesystem path. Codex caches the enabled installed version under its home.
	if plugin.Source.Path == "" && plugin.Source.Kind == "remote" {
		base := os.Getenv("CODEX_HOME")
		if base == "" {
			home, e := os.UserHomeDir()
			if e != nil {
				return nil, e
			}
			base = filepath.Join(home, ".codex")
		}
		id, market, ok := strings.Cut(plugin.ID, "@")
		for _, component := range []string{id, market, plugin.Version} {
			if !filepath.IsLocal(component) || component == "." || strings.ContainsAny(component, "/\\") {
				return nil, fmt.Errorf("invalid installed publisher package identity")
			}
		}
		if !ok || !filepath.IsAbs(base) {
			return nil, fmt.Errorf("invalid installed publisher package location")
		}
		plugin.Source.Path = filepath.Join(base, "plugins", "cache", market, id, plugin.Version)
	}
	if !filepath.IsAbs(plugin.Source.Path) {
		return nil, fmt.Errorf("Codex did not return a local package path for %s", o.CodexPlugin)
	}
	root, err := os.OpenRoot(plugin.Source.Path)
	if err != nil {
		return nil, err
	}
	defer root.Close()
	fi, err := root.Stat(rel)
	if err != nil {
		return nil, fmt.Errorf("publisher skill entrypoint unavailable: %w", err)
	}
	if !fi.Mode().IsRegular() {
		return nil, fmt.Errorf("publisher entrypoint is not a file")
	}
	if installedOnly {
		f, e := root.Open(rel)
		if e != nil {
			return nil, e
		}
		defer f.Close()
		h := sha256.New()
		if _, e = io.Copy(h, f); e != nil {
			return nil, e
		}
		if hex.EncodeToString(h.Sum(nil)) != o.SHA256 {
			return nil, fmt.Errorf("publisher skill for %s has changed since review", name)
		}
	}
	return map[string]any{"skill": o.Name, "plugin": o.CodexPlugin, "version": plugin.Version, "source": filepath.Join(plugin.Source.Path, rel), "host": "codex", "provider_auth_policy": plugin.AuthPolicy, "access": o.Access}, nil
}

func HasCodexPlugin(selector string) bool { return permittedPlugin[selector] }

func ManagedProviders(name string, o *OfficialSkill) []string {
	if o == nil {
		return nil
	}
	switch o.Access.Provider {
	case "n8n":
		return []string{"n8n"}
	case "gemini-notebook":
		return []string{"gemini-notebook"}
	case "firecrawl":
		return []string{"firecrawl-public", "firecrawl"}
	case "excalidraw", "context-mode", "posthog", "vercel", "supabase", "exa", "mapbox", "stripe":
		return []string{o.Access.Provider}
	case "cloudflare":
		return []string{"cloudflare-docs", "cloudflare"}
	case "google":
		return []string{"google-drive"}
	}
	switch o.Name {
	case "openai-docs":
		return []string{"openai-docs"}
	}
	return nil
}
func (r LoadResult) ProviderGuidance() string {
	return accountGuidance(r.Accounts) + r.runtimeGuidance()
}
func (r LoadResult) runtimeGuidance() string {
	if r.RuntimeKind == "printing-press-amend" {
		return fmt.Sprintf("Publisher CLI directories: %s. Prepend these directories to PATH while running the official workflow in the target workspace. Use skill-router cli gh -- auth login if publishing requires an account.\n\n", r.RuntimeRoot)
	}
	if r.RuntimeKind == "gstack" {
		return fmt.Sprintf("Publisher runtime: %s. Resolve the original skill’s gstack paths under this directory. Use the supplied Bash helpers. Codex guardrails are advisory.\n\n", r.RuntimeRoot)
	}
	if r.RuntimeRoot != "" {
		return fmt.Sprintf("Publisher runtime: %s. Resolve publisher gsd-core references under this directory. Use skill-router skills gsd-run -- <native arguments> in the task workspace for each gsd_run command. Use this runtime for the selected workflow. Use skill-router cli node for other Node helpers. For a named GSD sub-workflow, load its canonical route. Use Mnemosyne for durable memory and skip optional MemPalace operations.\n\n", r.RuntimeRoot)
	}
	if len(r.Providers) == 0 {
		return ""
	}
	return fmt.Sprintf("Router-managed MCP: %s. When the task needs a live service, use provider_tools and provider_call, or skill-router mcp tools <provider> and skill-router mcp call <provider> <tool> --input <file>. Local work needs no connection.\n\n", strings.Join(r.Providers, ", "))
}
