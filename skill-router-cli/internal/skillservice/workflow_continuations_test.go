package skillservice

import (
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
)

func TestAssetHandoffMatchesTheProducerFilenames(t *testing.T) {
	dir := planningFixture(t)
	for name, source := range map[string]string{
		"editor":     "# Package artwork\n## Export tiles\n~~~sh\nconvert artwork.svg north-tile.png\nconvert artwork.svg south-tile.png\n~~~\n## HTML tags\n~~~html\n<img src='north-tile.png'><img src='south-tile.png'>\n~~~\n",
		"supplement": "# Web display\n## Connect both assets in HTML\nApplies when: Show the HTML needed to connect both assets in a slide.\nInputs: Slide graphics.\nOutput: An HTML slide.\n1. Show the HTML needed to connect both assets in a slide.\n~~~html\n<img src='slide-page.png'><img src='slide-mark.png'>\n~~~\n",
	} {
		if err := os.WriteFile(filepath.Join(dir, name, "SKILL.md"), []byte(source), 0600); err != nil {
			t.Fatal(err)
		}
	}
	idx, err := BuildWorkflowIndex()
	if err != nil {
		t.Fatal(err)
	}
	idx.Search("HTML", "", 1)
	lookup := map[string]*WorkflowBundle{}
	for i, b := range idx.Bundles {
		lookup[b.Skill] = &idx.Bundles[i]
	}
	producer := WorkflowContribution{Skill: "editor", Status: "planned", Elements: lookup["editor"].Elements}
	generic := WorkflowContribution{Skill: "supplement", Status: "planned", Elements: lookup["supplement"].Elements}
	states := map[string]WorkflowStage{"export": {Requirement: WorkflowRequirement{Text: "Package artwork for the display"}, Contributions: []WorkflowContribution{producer, generic}}}
	req := WorkflowRequirement{Text: "Show the HTML needed to connect both assets", Kind: "deliverable", DependsOn: []string{"export"}}
	methods := producerContinuations(idx, req, []WorkflowContribution{generic}, lookup, states)
	if len(methods) != 1 || methods[0].Skill != "editor" || !slices.ContainsFunc(methods[0].Elements, func(e WorkflowElement) bool { return strings.Contains(e.Title, "HTML tags") }) {
		t.Fatalf("did not bind the requested outputs to the concrete implementation: %v", namesOfMethods(methods))
	}
	// A late-discovered, strongly worded method must not displace the one
	// that can reference the actual outputs. Exercise the complete planner,
	// since checking the producer pass alone misses this regression.
	export := slices.IndexFunc(producer.Elements, func(e WorkflowElement) bool { return e.Title == "Export tiles" })
	if export < 0 {
		t.Fatal("missing the producer procedure")
	}
	e := producer.Elements[export]
	first := WorkflowRequirement{ID: "export", Text: "Export tiles", Kind: "deliverable", Selection: "explicit", Elements: []WorkflowElementRef{{Skill: e.Skill, File: e.File, StartLine: e.StartLine, EndLine: e.EndLine, Digest: e.Digest}}}
	req.ID = "wire"
	prompt := "Export tiles and show the HTML needed to connect both assets"
	p := planWithIndex(WorkflowPlan{Prompt: prompt, Request: WorkflowPlanRequest{Prompt: prompt}}, idx, []WorkflowRequirement{first, req})
	final := p.Stages[1].Contributions
	if len(final) != 1 || final[0].Skill != "editor" || !slices.ContainsFunc(final[0].Elements, func(e WorkflowElement) bool { return e.Title == "HTML tags" }) {
		t.Fatalf("a generic format match displaced the producer's implementation: %v", namesOfMethods(final))
	}
	generic.Requested = true
	methods = producerContinuations(idx, req, []WorkflowContribution{generic}, lookup, states)
	if len(methods) != 2 {
		t.Fatal("deleted an independently requested pass")
	}
	req.DependsOn = nil
	methods = producerContinuations(idx, req, []WorkflowContribution{generic}, lookup, states)
	if len(methods) != 1 || methods[0].Skill != "supplement" {
		t.Fatal("bound an independent task")
	}
}
func namesOfMethods(methods []WorkflowContribution) []string {
	var names []string
	for _, c := range methods {
		names = append(names, c.Skill)
	}
	return names
}
