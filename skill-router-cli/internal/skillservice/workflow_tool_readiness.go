package skillservice

import (
	"fmt"
	"io/fs"
	"os/exec"
	"regexp"
	"slices"
	"strings"

	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/managedruntime"
)

// Runtime is a snapshot of exact operations advertised to the caller, with
// operation-scoped account evidence. A server listing alone proves visibility.
type WorkflowRuntimeTool struct {
	Kind        string         `json:"kind"`
	Provider    string         `json:"provider,omitempty"`
	Name        string         `json:"name"`
	InputSchema map[string]any `json:"inputSchema,omitempty"`
	Account     string         `json:"account,omitempty"` // authorized, none, unchecked or denied
}

type WorkflowToolBinding struct {
	WorkflowRuntimeTool
	SchemaConflict     string   `json:"schemaConflict,omitempty"`
	PublisherArguments []string `json:"publisherArguments,omitempty"` // argument names evidenced by the method, independent of the live wire schema
	Visibility         string   `json:"visibility"`
	Source             string   `json:"source"`
}

type WorkflowToolReadiness struct {
	State            string                `json:"state"` // instructions, ready, unavailable or unconfirmed
	Reason           string                `json:"reason,omitempty"`
	Operations       []WorkflowToolBinding `json:"operations,omitempty"`
	UnboundProviders []string              `json:"unboundProviders,omitempty"`
	MissingFiles     []string              `json:"missingFiles,omitempty"`
	RequiredFiles    []string              `json:"requiredFiles,omitempty"`
}

var bundleVariablePath = regexp.MustCompile(`(?:\$\{(?:SKILL_DIR|skillRoot|normalizeAbsolutePath\(skillRoot, *"skillRoot"\))\}|\$SKILL_DIR)/([A-Za-z0-9_./-]+\.[A-Za-z0-9]{1,12})`)
var mediaDocumentCLI = regexp.MustCompile("(?im)^\\s*(?:\\x60|\\$ )?(ffmpeg|ffprobe|qpdf)\\s+-")
var routedManagedOperation = regexp.MustCompile(`\bskill-router\s+mcp\s+call\s+([a-z][a-z0-9-]*)\s+([A-Za-z][A-Za-z0-9_.-]*)\b`)
var routedExecutable = regexp.MustCompile(`\bskill-router\s+cli\s+([A-Za-z][A-Za-z0-9_.-]*)\s+--\s+`)
var directNativeCall = regexp.MustCompile(`\btools\.(mcp__[A-Za-z0-9_]+__[A-Za-z0-9_]+)\s*\(`)
var nativeOperation = regexp.MustCompile(`\bmcp__[A-Za-z0-9_]+__[A-Za-z0-9_]+\b`)
var runtimeName = regexp.MustCompile(`^[a-zA-Z0-9][a-zA-Z0-9._-]{0,179}$`)

func (t WorkflowRuntimeTool) providerID() string {
	if t.Kind == "native" && t.Provider == "" {
		parts := strings.SplitN(t.Name, "__", 3)
		if len(parts) == 3 && parts[0] == "mcp" {
			return parts[1]
		}
	}
	return t.Provider
}

func validateRuntimeInventory(inventory []WorkflowRuntimeTool) error {
	if len(inventory) > 8192 {
		return fmt.Errorf("runtime exceeds 8192 operations")
	}
	seen := make(map[[3]string]bool, len(inventory))
	for _, t := range inventory {
		if !slices.Contains([]string{"cli", "mcp", "native"}, t.Kind) || !runtimeName.MatchString(t.Name) || t.Provider != "" && !runtimeName.MatchString(t.Provider) || t.Kind == "mcp" && t.Provider == "" {
			return fmt.Errorf("invalid runtime tool kind, provider or name")
		}
		if !slices.Contains([]string{"", "unchecked", "authorized", "none", "denied"}, t.Account) {
			return fmt.Errorf("invalid account evidence for %s", t.Name)
		}
		if t.InputSchema != nil && (t.Kind == "mcp" || t.Kind == "native") && t.InputSchema["type"] != "object" {
			return fmt.Errorf("%s inputSchema must describe an object", t.Name)
		}
		key := [3]string{t.Kind, t.providerID(), t.Name}
		if seen[key] {
			return fmt.Errorf("duplicate runtime operation %s", t.Name)
		}
		seen[key] = true
	}
	return nil
}

func verifiedPrerequisites(req WorkflowPlanRequest) []string {
	list := slices.Clone(req.Available)
	for _, t := range req.Runtime {
		switch t.Kind {
		case "cli":
			list = append(list, "tools:"+t.Name)
		case "mcp":
			list = append(list, "mcp:"+t.Provider)
		}
	}
	return list
}

func bindWorkflowTools(idx *WorkflowIndex, b *WorkflowBundle, c WorkflowContribution, stage WorkflowRequirement, req WorkflowPlanRequest) WorkflowToolReadiness {
	out := WorkflowToolReadiness{State: "instructions"}
	add := func(kind, provider, name, src string) {
		if name == "" || slices.ContainsFunc(out.Operations, func(t WorkflowToolBinding) bool { return t.Kind == kind && t.Provider == provider && t.Name == name }) {
			return
		}
		op := WorkflowToolBinding{WorkflowRuntimeTool: WorkflowRuntimeTool{Kind: kind, Provider: provider, Name: name, Account: "unchecked"}, Visibility: "unknown", Source: src}
		if req.Runtime != nil {
			op.Visibility = "missing"
		}
		for _, t := range req.Runtime {
			if t.Kind == kind && t.providerID() == provider && t.Name == name {
				op.WorkflowRuntimeTool = t
				op.Provider = t.providerID()
				if op.Account == "" {
					op.Account = "unchecked"
				}
				op.Visibility = "visible"
				break
			}
		}
		if kind == "cli" {
			if req.Runtime == nil {
				visible := slices.Contains(req.Available, "tools:"+name)
				if req.Available == nil {
					_, err := exec.LookPath(name)
					visible = err == nil
					if !visible && name == "excalidraw" {
						// Managed npm installs live outside PATH. This lookup never downloads.
						visible = managedruntime.CLIProvisioned(name)
					}
				}
				if visible {
					op.Visibility = "visible"
				} else {
					op.Visibility = "missing"
				}
			}
			// The bundled local diagram commands need no workspace account.
			// Respect any explicit runtime inventory, including missing or denied access.
			if req.Runtime == nil && b.Skill == "excalidraw" && name == "excalidraw" {
				op.Account = "none"
			}
			if op.InputSchema == nil {
				op.InputSchema = map[string]any{"type": "array", "items": map[string]any{"type": "string"}}
			}
			if (name == "ffmpeg" || name == "ffprobe" || name == "qpdf") && op.Account == "unchecked" {
				op.Account = "none"
			}
		}
		out.Operations = append(out.Operations, op)
	}

	// These optional frontmatter declarations are also supported for local
	// skills. They bind data to a stage and never execute an instruction.
	var providers []string
	for _, declaration := range b.Requires {
		key, value, _ := strings.Cut(declaration, ":")
		switch key {
		case "helpers":
			if fs.ValidPath(value) && value != "." {
				out.RequiredFiles = append(out.RequiredFiles, value)
			}
		case "mcp":
			if runtimeName.MatchString(value) {
				providers = append(providers, value)
			}
		case "tools":
			if runtimeName.MatchString(value) {
				add("cli", "", value, "SKILL.md frontmatter")
			}
		case "operations":
			kind, operation, ok := strings.Cut(value, ":")
			if !ok {
				continue
			}
			provider, name, qualified := strings.Cut(operation, "/")
			if kind == "cli" && runtimeName.MatchString(operation) {
				add("cli", "", operation, "SKILL.md frontmatter")
			}
			if (kind == "native" || kind == "mcp") && qualified && runtimeName.MatchString(provider) && runtimeName.MatchString(name) {
				add(kind, provider, name, "SKILL.md frontmatter")
			}
		}
	}
	for _, e := range c.Elements {
		body := idx.sourceText(e)
		for _, tool := range req.Runtime {
			if tool.Kind == "mcp" && slices.Contains(providers, tool.Provider) && mentionsToolName(body, tool.Name) {
				add(tool.Kind, tool.Provider, tool.Name, workflowElementAddress(e))
			}
		}
		for _, m := range routedManagedOperation.FindAllStringSubmatch(body, -1) {
			add("mcp", m[1], m[2], workflowElementAddress(e))
		}
		for _, m := range routedExecutable.FindAllStringSubmatch(body, -1) {
			add("cli", "", m[1], workflowElementAddress(e))
		}
		for _, m := range directNativeCall.FindAllStringSubmatch(body, -1) {
			parts := strings.SplitN(m[1], "__", 3)
			add("native", parts[1], m[1], workflowElementAddress(e))
		}

		for _, match := range mediaDocumentCLI.FindAllStringSubmatch(body, -1) {
			add("cli", "", strings.ToLower(match[1]), workflowElementAddress(e))
		}
	}
	// The official Slides template reader accepts a presentation ID or URL and
	// resolves the native Google Drive operation. Bind only that read workflow.
	official := b.Source.Official
	if official != nil && official.Publisher == "OpenAI" && official.Package == "google-drive" && official.Name == "google-slides" && official.Delivery == "bundled" && strings.Contains(strings.ToLower(stage.Text), "template") {
		for _, e := range b.Elements {
			if e.File == "SKILL.md" && e.Digest == official.SHA256 && strings.EqualFold(e.Title, "Parse a Template Deck") {
				out.RequiredFiles = append(out.RequiredFiles, e.References...)
			}
		}
	}
	slices.Sort(out.RequiredFiles)
	out.RequiredFiles = slices.Compact(out.RequiredFiles)
	if len(out.RequiredFiles) > 0 {
		files := make(map[string][]WorkflowElement)
		for _, e := range b.Elements {
			files[e.File] = append(files[e.File], e)
		}
		mandatory := requiredWorkflowFileClosure(files, out.RequiredFiles)
		for _, file := range out.RequiredFiles {
			if len(files[file]) == 0 {
				out.MissingFiles = append(out.MissingFiles, file)
			}
		}
		// Iterate in source order for stable operation IDs across replans.
		for _, e := range b.Elements {
			if !mandatory[e.File] || e.File == "SKILL.md" {
				continue
			}
			for _, name := range nativeOperation.FindAllString(idx.sourceText(e), -1) {
				parts := strings.SplitN(name, "__", 3)
				add("native", parts[1], name, workflowElementAddress(e))
			}
		}
	}
	var problems []string
	for _, provider := range providers {
		if !slices.ContainsFunc(out.Operations, func(op WorkflowToolBinding) bool { return op.Kind == "mcp" && op.Provider == provider }) {
			out.UnboundProviders = append(out.UnboundProviders, provider)
			out.State = "unconfirmed"
			if req.Runtime != nil {
				problems = append(problems, "exact "+provider+" operation and input schema unconfirmed")
			}
		}
	}
	// Record the publisher's own call arguments separately from a schema
	// advertised by a connected host. Never promote them to live availability.
	for i := range out.Operations {
		op := &out.Operations[i]
		if op.Name == "mcp__codex_apps__google_drive_get_presentation" && official != nil && official.Package == "google-drive" {
			if op.Account == "none" && official.Access.Authentication == "required-for-account-operations" {
				op.Account = "unchecked"
			}
			for _, e := range b.Elements {
				body := idx.sourceText(e)
				if e.File == "host/read-template-to-file.mjs" && strings.Contains(body, "presentation_id: presentationId") && strings.Contains(body, "presentation_url: presentationUrl") {
					op.PublisherArguments = []string{"presentation_id", "presentation_url"}
					if op.InputSchema != nil && !slices.ContainsFunc(op.PublisherArguments, func(key string) bool { return permitsSingleStringArgument(op.InputSchema, key) }) {
						op.SchemaConflict = "advertised input schema rejects both publisher calls"
					}
					break
				}
			}
		}
	}
	for _, op := range out.Operations {
		state := "ready"
		switch {
		case op.Visibility == "missing" || op.Account == "denied" || op.SchemaConflict != "":
			state = "unavailable"
		case op.Visibility != "visible" || op.Account == "unchecked" || op.InputSchema == nil:
			state = "unconfirmed"
		}
		// Legacy tools declarations historically confirm a CLI via 'available'.
		// Preserve loading those sources when account applicability is unspecified.
		if state == "unconfirmed" && req.Runtime == nil && op.Kind == "cli" && slices.Contains(req.Available, "tools:"+op.Name) && out.State != "unavailable" {
			out.State = "unconfirmed"
			continue
		}
		if state != "ready" {
			if out.State != "unavailable" {
				out.State = state
			}
			schema := ""
			if op.InputSchema == nil && op.Visibility == "visible" {
				schema = ", input schema unconfirmed"
			} else if op.SchemaConflict != "" {
				schema = ", " + op.SchemaConflict
			}
			problems = append(problems, fmt.Sprintf("%s %s (visibility %s, account %s%s)", op.Kind, op.Name, op.Visibility, op.Account, schema))
		} else if out.State == "instructions" {
			out.State = "ready"
		}
	}
	if len(out.MissingFiles) > 0 {
		out.State = "unavailable"
		problems = append(problems, "missing helper files "+strings.Join(out.MissingFiles, ", "))
	}
	if len(problems) > 0 {
		out.Reason = b.Skill + " has " + out.State + " execution prerequisites: " + strings.Join(problems, "; ")
	}
	return out
}

func mentionsToolName(text, name string) bool {
	for _, word := range strings.FieldsFunc(text, func(r rune) bool {
		return !(r >= 'a' && r <= 'z' || r >= 'A' && r <= 'Z' || r >= '0' && r <= '9' || r == '_' || r == '-' || r == '.')
	}) {
		if word == name {
			return true
		}
	}
	return false
}

// The publisher template reader sends exactly one of two string arguments.
// Check contradictions demonstrable from the actual schema. Constraints that
// depend on the eventual value are left to the host operation.
func permitsSingleStringArgument(schema map[string]any, key string) bool {
	// Schemas decoded from the CLI/MCP wire represent arrays as []any.
	// Accept the equivalent typed arrays from direct Go callers as well.
	switch required := schema["required"].(type) {
	case []any:
		for _, want := range required {
			if name, ok := want.(string); ok && name != key {
				return false
			}
		}
	case []string:
		if slices.ContainsFunc(required, func(name string) bool { return name != key }) {
			return false
		}
	}
	props, _ := schema["properties"].(map[string]any)
	param, listed := props[key]
	if closed, ok := schema["additionalProperties"].(bool); ok && !closed && !listed && schema["patternProperties"] == nil {
		return false
	}
	if allow, ok := param.(bool); ok && !allow {
		return false
	}
	if p, ok := param.(map[string]any); ok {
		if t, ok := p["type"].(string); ok && t != "string" {
			return false
		}
	}
	for _, op := range []string{"allOf", "anyOf", "oneOf"} {
		choices, ok := schema[op].([]any)
		if !ok {
			continue
		}
		anyPossible := false
		for _, choice := range choices {
			possible := true
			switch child := choice.(type) {
			case map[string]any:
				possible = permitsSingleStringArgument(child, key)
			case bool:
				possible = child
			}
			if op == "allOf" && !possible {
				return false
			}
			anyPossible = anyPossible || possible
		}
		if op != "allOf" && !anyPossible {
			return false
		}
	}
	return true
}
