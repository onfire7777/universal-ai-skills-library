package skillservice

import (
	"slices"
	"testing"
)

func TestDiagramExportRemainsWithProducer(t *testing.T) {
	r := WorkflowRequirement{Kind: "deliverable", Text: "export a PNG"}
	prior := WorkflowStage{
		Requirement:   WorkflowRequirement{ID: "draw", Kind: "deliverable", Text: "Convert Mermaid to Excalidraw"},
		Contributions: []WorkflowContribution{{Skill: "excalidraw"}},
	}
	lookup := map[string]*WorkflowBundle{"excalidraw": {Skill: "excalidraw", SourceDescription: "Render a diagram as PNG or SVG."}}
	got := bindDiagramExport(r, prior, lookup)
	if !slices.Equal(got.DependsOn, []string{"draw"}) || !slices.Equal(got.Skills, []string{"excalidraw"}) {
		t.Fatal(got)
	}
	for _, text := range []string{"export a PNG of the logo", "save a PDF", "export another diagram as SVG", "export a PNG using Inkscape"} {
		next := r
		next.Text = text
		if out := bindDiagramExport(next, prior, lookup); len(out.Skills) != 0 {
			t.Fatal(out)
		}
	}
	// A skill mentioning PNG may only read that format.
	lookup["other"] = &WorkflowBundle{Skill: "other", SourceDescription: "Import a PNG."}
	prior.Contributions[0].Skill = "other"
	prior.Requirement.Text = "Convert text to other"
	if out := bindDiagramExport(r, prior, lookup); len(out.Skills) != 0 {
		t.Fatal(out)
	}
}

func TestExcalidrawRespectsRuntimeInventory(t *testing.T) {
	const body = "skill-router cli excalidraw -- render flow.excalidraw --out flow.png"
	element := WorkflowElement{Skill: "excalidraw", File: "SKILL.md", StartLine: 1, EndLine: 1}
	b := WorkflowBundle{Skill: "excalidraw", Elements: []WorkflowElement{element}}
	idx := &WorkflowIndex{Bundles: []WorkflowBundle{b}, search: &workflowSearchIndex{
		bodies: [][]string{{body}}, terms: [][]string{{workflowVocabulary(body)}},
	}}
	c := WorkflowContribution{Elements: b.Elements}

	for _, tc := range []struct {
		request WorkflowPlanRequest
		state   string
	}{
		{WorkflowPlanRequest{Available: []string{"tools:excalidraw"}}, "ready"},
		{WorkflowPlanRequest{Available: []string{}}, "unavailable"},
		{WorkflowPlanRequest{Runtime: []WorkflowRuntimeTool{}}, "unavailable"},
		{WorkflowPlanRequest{Runtime: []WorkflowRuntimeTool{{Kind: "cli", Name: "excalidraw", Account: "denied"}}}, "unavailable"},
		{WorkflowPlanRequest{Runtime: []WorkflowRuntimeTool{{Kind: "cli", Name: "excalidraw", Account: "none"}}}, "ready"},
	} {
		r := bindWorkflowTools(idx, &b, c, WorkflowRequirement{}, tc.request)
		if r.State != tc.state || len(r.Operations) != 1 || r.Operations[0].Name != "excalidraw" {
			t.Fatalf("wanted %s, got %+v", tc.state, r)
		}
	}
}

func TestNamedDiagramProvider(t *testing.T) {
	lookup := map[string]*WorkflowBundle{
		"excalidraw":     {Skill: "excalidraw"},
		"excalidraw-mcp": {Skill: "excalidraw-mcp"},
	}
	for text, want := range map[string]string{
		"Use Excalidraw MCP to draw a flowchart.":      "excalidraw-mcp",
		"Use Excalidraw MCP-free for a local diagram.": "excalidraw",
		"Use Excalidraw to render a diagram.":          "excalidraw",
		"Use $excalidraw MCP":                          "excalidraw",
		"Use `excalidraw` MCP":                         "excalidraw",
	} {
		if got := requestedSkills(WorkflowRequirement{Text: text}, lookup); !slices.Equal(got, []string{want}) {
			t.Errorf("%q: got %v, want %q", text, got, want)
		}
	}
}
