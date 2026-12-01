package skillservice

import (
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
)

func TestAuthoredProcedureRequiresInstructionsAndRespectsNamedPasses(t *testing.T) {
	dir := planningFixture(t)
	decl := "## Verify manuscript pagination\nApplies when: Inspect manuscript pagination after layout.\nInputs: The paginated manuscript.\nOutput: A checked set of folio numbers.\n"
	for name, text := range map[string]string{"editor": decl + "1. Record the folio number on each manuscript page. Compare their order against the page index.\n", "supplement": decl + "An informational placeholder.\n"} {
		if err := os.WriteFile(filepath.Join(dir, name, "SKILL.md"), []byte("# Review methods\n"+text), 0600); err != nil {
			t.Fatal(err)
		}
	}
	idx, err := BuildWorkflowIndex()
	if err != nil {
		t.Fatal(err)
	}
	eligible := map[string]bool{"editor": true, "supplement": true}
	r := WorkflowRequirement{Text: "Inspect manuscript pagination", Kind: "verification"}
	cs := includeDeclaredMethods(idx, "Inspect manuscript pagination in the report", r, nil, eligible)
	if len(cs) != 1 || cs[0].Skill != "editor" {
		t.Fatalf("found unexpected providers %v", cs)
	}
	eligible["editor"] = false
	if len(includeDeclaredMethods(idx, r.Text, r, nil, eligible)) != 0 {
		t.Fatal("released a method from an ineligible bundle")
	}
	eligible["editor"] = true
	r.Selection = "explicit"
	if len(includeDeclaredMethods(idx, r.Text, r, nil, eligible)) != 0 {
		t.Fatal("added elements outside explicit selection")
	}
	r.Selection = ""
	prior := WorkflowContribution{Skill: "supplement", Requested: true}
	cs = includeDeclaredMethods(idx, r.Text, r, []WorkflowContribution{prior}, eligible)
	if len(cs) != 1 || cs[0].Skill != prior.Skill {
		t.Fatal("expanded a named independent review")
	}
}
func TestDescriptiveFollowupKeepsTheAuthoredArtifactScope(t *testing.T) {
	dir := planningFixture(t)
	body := "# Journey\n## Sequence of scenes\nApplies when: Illustrate a customer experience in ordered scenes.\nInput: A person and a change in their routine.\nOutput: A visual narrative.\n1. Show how the person discovers the feature and how their routine improves.\n"
	if err := os.WriteFile(filepath.Join(dir, "editor", "SKILL.md"), []byte(body), 0600); err != nil {
		t.Fatal(err)
	}
	idx, err := BuildWorkflowIndex()
	if err != nil {
		t.Fatal(err)
	}
	hits := idx.Search("ordered scenes", "editor", 0)
	i := slices.IndexFunc(hits, func(h WorkflowHit) bool { return h.Element.Title == "Sequence of scenes" })
	if i < 0 {
		t.Fatal("missing fixture")
	}
	r := WorkflowRequirement{Text: "Show how the person discovers the feature", DependsOn: []string{"first"}}
	states := map[string]WorkflowStage{"first": {Contributions: []WorkflowContribution{{Skill: "editor", Elements: []WorkflowElement{hits[i].Element}}}}}
	if got, owner := describedArtifactScope(idx, r, states); owner != "editor" || !strings.Contains(got.Text, "(artifact: editor)") {
		t.Fatal("follow-up lost its source subject")
	}
	methods := []WorkflowContribution{
		{Skill: "editor"},
		{Skill: "related", Elements: []WorkflowElement{{Title: "Check the editor output"}}},
		{Skill: "unrelated", Elements: []WorkflowElement{{Title: "Debug a failing test"}}},
		{Skill: "independent", Requested: true},
	}
	filtered := keepArtifactContributions(idx, "editor", r, methods)
	if len(filtered) != 3 || filtered[0].Skill != "editor" || filtered[1].Skill != "related" || filtered[2].Skill != "independent" {
		t.Fatalf("lost a relevant or requested pass, or added an unrelated one: %+v", filtered)
	}
	r.Text = "Describe how a cache expires at midnight"
	if got, owner := describedArtifactScope(idx, r, states); owner != "" || got.Text != r.Text {
		t.Fatal("subject leaked into unrelated deliverable")
	}
}
