package skillservice

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"os"
	"path/filepath"
	"runtime"
	"slices"
	"strings"
	"testing"
)

func TestWorkflowDeliveryLargeManifestAndPartialStage(t *testing.T) {
	dir := planningFixture(t)
	entry := filepath.Join(dir, "editor", "SKILL.md")
	original, err := os.ReadFile(entry)
	if err != nil {
		t.Fatal(err)
	}
	large := append(original, []byte(strings.Repeat("Example document style.\n", 24000))...)
	if err := os.WriteFile(entry, large, 0600); err != nil {
		t.Fatal(err)
	}
	reference := filepath.Join(dir, "editor", "references", "style.md")
	asset := []byte("# Style\n" + strings.Repeat("Use sentence case.\n", 29000))
	if err := os.WriteFile(reference, asset, 0600); err != nil {
		t.Fatal(err)
	}
	req := WorkflowPlanRequest{Prompt: "Edit and check the report", Available: []string{}, Requirements: []WorkflowRequirement{{ID: "edit", Text: "Edit and check the report document", Skills: []string{"editor", "copy-check"}, Selection: "explicit"}}}
	p, err := PlanWorkflow(req)
	if err != nil {
		t.Fatal(err)
	}
	all, err := LoadWorkflowStage(p, "edit")
	if err != nil {
		t.Fatal(err)
	}
	if len(all.Contributions) != 1 || len(all.Blocked) != 1 || all.Blocked[0].Reason == "" || len(all.Gaps) == 0 {
		t.Fatalf("expected usable editor and a blocked copy-check: %+v", p.Stages[0])
	}
	id := all.Contributions[0].ID
	manifest, err := LoadWorkflowSelection(p, "edit", id, "manifest")
	if err != nil {
		t.Fatal(err)
	}
	data, _ := json.Marshal(manifest)
	if len(data) > 5000 || strings.Contains(string(data), `"receipt"`) || strings.Contains(string(data), `"body"`) || manifest.Mode != "manifest" {
		t.Fatalf("manifest inlined content or claimed full delivery (%d bytes)", len(data))
	}
	files := manifest.Contributions[0].Assets
	if len(files) != 2 {
		t.Fatalf("incomplete manifest: %+v", files)
	}
	for _, f := range files {
		path := filepath.Join(dir, "editor", filepath.FromSlash(f.File))
		body, err := os.ReadFile(path)
		if err != nil {
			t.Fatal(err)
		}
		digest := sha256.Sum256(body)
		if f.Path != path || f.Bytes != len(body) || f.Digest != hex.EncodeToString(digest[:]) {
			t.Fatalf("wrong source metadata for %s", f.File)
		}
	}
	full, err := LoadWorkflowSelection(p, "edit", id, "full")
	if err != nil {
		t.Fatal(err)
	}
	c := full.Contributions[0]
	if c.Body != string(large) || c.Receipt == "" || len(c.Assets) != 1 || c.Assets[0].Path != reference || c.Assets[0].Bytes != len(asset) {
		t.Fatal("full single-contribution output lost large skill or asset metadata")
	}
	blocked, err := LoadWorkflowSelection(p, "edit", all.Blocked[0].ID, "manifest")
	if err != nil || len(blocked.Contributions) != 0 || len(blocked.Blocked) != 1 {
		t.Fatalf("blocked selector delivered content: %+v %v", blocked, err)
	}
	if _, err := LoadWorkflowSelection(p, "edit", "missing-id", "full"); err == nil {
		t.Fatal("unknown ID ignored")
	}
	if _, err := LoadWorkflowSelection(p, "edit", id, "unknown"); err == nil {
		t.Fatal("unknown mode accepted")
	}
}

func TestRuntimeBindingAndProgressiveHelperDelivery(t *testing.T) {
	dir := planningFixture(t)
	skillDir := filepath.Join(dir, "editor")
	body := []byte("---\nname: editor\ndescription: Edit documents using the existing house style.\nrequires:\n  helpers: [host/read.mjs]\n  operations: [mcp:docs/read_document]\n---\n# Document editor\n## Workflow\nInspect the existing report and edit the document.\n")
	if err := os.WriteFile(filepath.Join(skillDir, "SKILL.md"), body, 0600); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(filepath.Join(skillDir, "host"), 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(skillDir, "host", "read.mjs"), []byte("export function read(tools) { return tools.readDocument(); }\n"), 0600); err != nil {
		t.Fatal(err)
	}
	req := WorkflowPlanRequest{Prompt: "Inspect an existing report and check the document.", Requirements: []WorkflowRequirement{{ID: "inspect", Text: "Inspect an existing report document", Skills: []string{"editor"}, Selection: "explicit"}, {ID: "review", Text: "Independently review the report document", Skills: []string{"editor"}, Selection: "explicit"}}}
	missing, err := PlanWorkflow(req)
	if err != nil {
		t.Fatal(err)
	}
	c := missing.Stages[0].Contributions[0]
	if c.Status != "blocked" || c.ToolReadiness.State != "unconfirmed" || c.ToolReadiness.Operations[0].Name != "read_document" {
		t.Fatalf("unknown runtime %#v", c)
	}
	req.Runtime = []WorkflowRuntimeTool{}
	empty, err := PlanWorkflow(req)
	if err != nil {
		t.Fatal(err)
	}
	c = empty.Stages[0].Contributions[0]
	if c.Status != "blocked" || c.ToolReadiness.State != "unavailable" {
		t.Fatalf("confirmed empty runtime %#v", c)
	}
	manifest, err := LoadWorkflowSelection(empty, "inspect", c.ID, "manifest")
	if err != nil {
		t.Fatal(err)
	}
	if len(manifest.Blocked) != 1 || len(manifest.Contributions) != 1 || !slices.ContainsFunc(manifest.Contributions[0].Assets, func(a WorkflowAsset) bool {
		return a.File == "host/read.mjs" && a.Required && a.Digest != "" && a.Path != ""
	}) {
		t.Fatal(manifest)
	}
	req.Runtime = []WorkflowRuntimeTool{{Kind: "mcp", Provider: "docs", Name: "read_document", InputSchema: map[string]any{"type": "object"}, Account: "unchecked"}}
	visible, _ := PlanWorkflow(req)
	if visible.Stages[0].Contributions[0].ToolReadiness.State != "unconfirmed" {
		t.Fatal("discovery treated as authorization")
	}
	req.Runtime[0].Account = "authorized"
	ready, err := PlanWorkflow(req)
	if err != nil {
		t.Fatal(err)
	}
	c = ready.Stages[0].Contributions[0]
	if c.Status != "planned" || c.ToolReadiness.State != "ready" || c.ToolReadiness.Operations[0].InputSchema["type"] != "object" {
		t.Fatal(c)
	}
	full, err := LoadWorkflowSelection(ready, "inspect", c.ID, "full")
	if err != nil {
		t.Fatal(err)
	}
	earlier := full.Contributions[0]
	ref := WorkflowPriorLoad{Contribution: c.ID, Receipt: earlier.Receipt}
	delta, err := LoadWorkflowWithReceipts(ready, "review", "", "full", []WorkflowPriorLoad{ref})
	if err != nil {
		t.Fatal(err)
	}
	fresh, err := LoadWorkflowStage(ready, "review")
	if err != nil {
		t.Fatal(err)
	}
	if len(delta.Contributions) != 1 {
		t.Fatal(delta)
	}
	item := delta.Contributions[0]
	if item.Body != "" || !item.EntrypointReused || item.Receipt == "" || item.Receipt != fresh.Contributions[0].Receipt || len(item.Assets) != 1 || !item.Assets[0].Reused || item.Assets[0].Body != "" {
		t.Fatal(item)
	}
	ref.Receipt = "invalid"
	if _, err := LoadWorkflowWithReceipts(ready, "review", "", "full", []WorkflowPriorLoad{ref}); err == nil {
		t.Fatal("invalid prior receipt")
	}
}

func TestWorkflowPublisherRootedReferences(t *testing.T) {
	known := map[string]bool{"host/read.mjs": true, "host/receive.pl": true}
	body := "`/bin/cat -- '${SKILL_DIR}/host/read.mjs'`\n`${normalizeAbsolutePath(skillRoot, \"skillRoot\")}/host/receive.pl`"
	paths := workflowReferences("SKILL.md", body, known)
	if !slices.Equal(paths, []string{"host/read.mjs", "host/receive.pl"}) {
		t.Fatal(paths)
	}
	if got := workflowReferences("SKILL.md", "`/host/read.mjs`\n`$SKILL_DIR/../../host/read.mjs`", known); len(got) != 0 {
		t.Fatal(got)
	}
}

func TestProviderDiscoveryIsScopedToTheSelectedOperation(t *testing.T) {
	dir := planningFixture(t)
	entry := filepath.Join(dir, "editor", "SKILL.md")
	skill := "---\nname: editor\ndescription: Read a report document.\nrequires:\n  mcp: [docs]\n---\n# Report\n## Workflow\nUse `read_document` to inspect the report title.\n"
	if err := os.WriteFile(entry, []byte(skill), 0600); err != nil {
		t.Fatal(err)
	}
	req := WorkflowPlanRequest{Prompt: "Inspect a report title", Requirements: []WorkflowRequirement{{ID: "title", Text: "Inspect the report title", Skills: []string{"editor"}, Selection: "explicit"}}, Runtime: []WorkflowRuntimeTool{{Kind: "mcp", Provider: "docs", Name: "list_public_docs", InputSchema: map[string]any{"type": "object"}, Account: "none"}}}
	var c WorkflowContribution
	plan := func() {
		p, e := PlanWorkflow(req)
		if e != nil {
			t.Fatal(e)
		}
		c = p.Stages[0].Contributions[0]
	}
	plan()
	if c.Status != "blocked" || c.ToolReadiness.State != "unconfirmed" || !slices.Equal(c.ToolReadiness.UnboundProviders, []string{"docs"}) || len(c.ToolReadiness.Operations) != 0 {
		t.Fatal(c)
	}
	req.Runtime = append(req.Runtime, WorkflowRuntimeTool{Kind: "mcp", Provider: "docs", Name: "read_document", InputSchema: map[string]any{"type": "object"}, Account: "unchecked"})
	plan()
	if c.Status != "blocked" || c.ToolReadiness.Operations[0].Visibility != "visible" {
		t.Fatal(c)
	}
	req.Runtime[1].Account = "authorized"
	plan()
	if c.Status != "planned" || c.ToolReadiness.State != "ready" || c.ToolReadiness.Operations[0].Name != "read_document" {
		t.Fatal(c)
	}
}

func TestRuntimeNativeIdentityAndInputSchema(t *testing.T) {
	tool := WorkflowRuntimeTool{Kind: "native", Name: "mcp__codex_apps__document_read", InputSchema: map[string]any{"type": "object"}}
	if provider := tool.providerID(); provider != "codex_apps" {
		t.Fatal(provider)
	}
	qualified := tool
	qualified.Provider = "codex_apps"
	if err := validateRuntimeInventory([]WorkflowRuntimeTool{tool, qualified}); err == nil {
		t.Fatal("duplicate native operation with an inferred provider")
	}
	tool.InputSchema = map[string]any{"type": "array"}
	if err := validateRuntimeInventory([]WorkflowRuntimeTool{tool}); err == nil {
		t.Fatal("invalid native object schema")
	}
}

func TestTemplateReaderChecksExactPublishedCallShapes(t *testing.T) {
	const id, url = "presentation_id", "presentation_url"
	closed := func(required []any, props map[string]any) map[string]any {
		return map[string]any{"type": "object", "required": required, "properties": props, "additionalProperties": false}
	}
	cases := []struct {
		schema          map[string]any
		wantID, wantURL bool
	}{
		{map[string]any{"type": "object"}, true, true},
		{closed([]any{"wrong"}, map[string]any{"wrong": map[string]any{}}), false, false},
		{closed(nil, map[string]any{id: map[string]any{"type": "string"}}), true, false},
		{closed([]any{id, "fields"}, map[string]any{id: map[string]any{}, "fields": map[string]any{}}), false, false},
		{map[string]any{"type": "object", "oneOf": []any{closed([]any{id}, map[string]any{id: map[string]any{"type": "string"}}), closed([]any{url}, map[string]any{url: map[string]any{"type": "string"}})}}, true, true},
	}
	for _, tc := range cases {
		if got := permitsSingleStringArgument(tc.schema, id); got != tc.wantID {
			t.Fatal(tc, got)
		}
		if got := permitsSingleStringArgument(tc.schema, url); got != tc.wantURL {
			t.Fatal(tc, got)
		}
	}
}

func TestMandatoryFileClosureThroughAnOptionalShortcut(t *testing.T) {
	files := map[string][]WorkflowElement{
		"a":        {{References: []string{"b"}}},
		"b":        {{References: []string{"c"}}},
		"c":        {{References: []string{"d"}}},
		"d":        {{References: []string{"b"}}},
		"optional": {{References: []string{"c"}}},
	}
	required := requiredWorkflowFileClosure(files, []string{"a"})
	if len(required) != 4 || !required["d"] || required["optional"] {
		t.Fatal(required)
	}
}

func TestLegacyEmptyToolInventoryIsAuthoritative(t *testing.T) {
	dir := planningFixture(t)
	p := filepath.Join(dir, "editor", "SKILL.md")
	body := "---\nname: editor\ndescription: Edit an audio report document.\n---\n# Edit report\n## Measure audio\n```shell\nffmpeg -i voice.wav -f null -\n```\n"
	if err := os.WriteFile(p, []byte(body), 0600); err != nil {
		t.Fatal(err)
	}
	// This executable is a local presence fixture. Planning does not launch it.
	bindir := t.TempDir()
	executable := "ffmpeg"
	if runtime.GOOS == "windows" {
		executable += ".exe"
	}
	if err := os.WriteFile(filepath.Join(bindir, executable), []byte("#!/bin/sh\nexit 1\n"), 0700); err != nil {
		t.Fatal(err)
	}
	t.Setenv("PATH", bindir+string(os.PathListSeparator)+os.Getenv("PATH"))
	req := WorkflowPlanRequest{Prompt: "Measure audio for this report", Requirements: []WorkflowRequirement{{ID: "audio", Text: "Measure audio in a report", Selection: "explicit", Skills: []string{"editor"}}}}
	check := func(want string) {
		p, e := PlanWorkflow(req)
		if e != nil {
			t.Fatal(e)
		}
		op := p.Stages[0].Contributions[0].ToolReadiness
		if op.State != want {
			t.Fatal(op)
		}
	}
	check("ready")
	req.Available = []string{}
	check("unavailable")
	req.Available = []string{"tools:ffmpeg"}
	check("ready")
	req.Runtime = []WorkflowRuntimeTool{{Kind: "cli", Name: "ffmpeg", Account: "denied"}}
	check("unavailable")
}

func TestNestedPublisherHelperContributesItsActualOperation(t *testing.T) {
	dir := filepath.Join(planningFixture(t), "editor")
	for file, body := range map[string]string{
		"SKILL.md":       "---\nname: editor\ndescription: Read a document.\nrequires:\n  helpers: [read.mjs]\n---\n# Report\n## Workflow\nRead the report.\n",
		"read.mjs":       "import { read } from './operations.mjs';\n",
		"operations.mjs": "export function read(tools) { return tools.mcp__docs__read_report({}); }\n",
	} {
		if err := os.WriteFile(filepath.Join(dir, file), []byte(body), 0600); err != nil {
			t.Fatal(err)
		}
	}
	req := WorkflowPlanRequest{Prompt: "Read the report document", Requirements: []WorkflowRequirement{{ID: "read", Text: "Read the report document", Skills: []string{"editor"}, Selection: "explicit"}}, Runtime: []WorkflowRuntimeTool{}}
	p, err := PlanWorkflow(req)
	if err != nil {
		t.Fatal(err)
	}
	c := p.Stages[0].Contributions[0]
	if c.Status != "blocked" || len(c.ToolReadiness.Operations) != 1 || c.ToolReadiness.Operations[0].Name != "mcp__docs__read_report" || !strings.HasPrefix(c.ToolReadiness.Operations[0].Source, "operations.mjs#L") {
		t.Fatal(c)
	}
}
