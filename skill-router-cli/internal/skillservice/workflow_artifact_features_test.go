package skillservice

import (
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
)

func TestNaturalArtifactHandoffPreservesProducerFormat(t *testing.T) {
	rs := naturalRequirements("Add the expense table to a Word report, then render the report to inspect its pages.")
	if len(rs) != 2 || !strings.Contains(rs[1].Text, "Word") || !slices.Contains(rs[1].DependsOn, rs[0].ID) {
		t.Fatalf("follow-up lost the format of its source: %#v", rs)
	}
	rs = naturalRequirements("Write the Word report, then inspect the unrelated HTML page.")
	if len(rs) != 2 || strings.Contains(rs[1].Text, "Word") {
		t.Fatalf("unrelated medium inherited: %#v", rs)
	}
}

func TestCompoundAdjectiveDoesNotNameUnavailableSkill(t *testing.T) {
	if names := requestedSkills(WorkflowRequirement{Text: "Use open-ended interview questions."}, nil); len(names) != 0 {
		t.Fatal(names)
	}
	for _, s := range []string{"Use missing-tool to edit a file.", "Use missing-tool.", "Use $missing-tool here."} {
		if names := requestedSkills(WorkflowRequirement{Text: s}, nil); !slices.Contains(names, "missing-tool") {
			t.Fatal(s, names)
		}
	}
}

func TestNaturalInsertionAndFileVerificationStaySeparate(t *testing.T) {
	stages := naturalRequirements("Rename each PDF using a consistent name, put a table in the Word document, and render the document for a visual inspection of its pages.")
	if len(stages) != 3 || stages[2].Kind != "verification" || !strings.Contains(stages[2].Text, "Word") || strings.Contains(stages[2].Text, "PDF") || !slices.Contains(stages[2].DependsOn, stages[1].ID) {
		t.Fatal(stages)
	}
}

func TestResearchReadoutConsumesCheckedFindings(t *testing.T) {
	stages := naturalRequirements("Code the interviews into themes, verify the themes against contradictory evidence, and create a deck for the research readout.")
	if len(stages) != 3 || !slices.Equal(stages[2].DependsOn, []string{stages[1].ID}) {
		t.Fatal(stages)
	}
}

func TestArtifactFieldsUseAuthoredSectionsOfSelectedProducer(t *testing.T) {
	dir := planningFixture(t)
	raw := "---\nname: editor\ndescription: Create catalogue cards with stock labels.\n---\n# Card production\n## Fields\nStore stock labels in `card.stockLabel` for each catalogue card.\n## Other fields\nUse `card.deliveryDate` to set the shipping date.\n## Native preview\nRender sample.cvx into a grid of images.\n## Conversion\nConvert input.docx to sample.cvx before rendering the images.\n"
	if err := os.WriteFile(filepath.Join(dir, "editor", "SKILL.md"), []byte(raw), 0600); err != nil {
		t.Fatal(err)
	}
	idx, err := BuildWorkflowIndex()
	if err != nil {
		t.Fatal(err)
	}
	i := slices.IndexFunc(idx.Bundles, func(b WorkflowBundle) bool { return b.Skill == "editor" })
	b := &idx.Bundles[i]
	lookup := map[string]*WorkflowBundle{"editor": b}
	for _, tc := range []struct {
		text, selection string
		want            bool
	}{
		{"Create catalogue cards with stock labels.", "", true},
		{"Create catalogue cards without stock labels.", "", false},
		{"Create an audio commentary with stock labels.", "", false},
		{"Create PowerPoint slides with stock labels.", "", false},
		{"Create catalogue cards with stock labels.", "explicit", false},
	} {
		methods := []WorkflowContribution{{Skill: b.Skill}}
		addArtifactFeatureSections(idx, WorkflowRequirement{Text: tc.text, Selection: tc.selection, Kind: "deliverable"}, methods, lookup)
		got := methods[0].Elements
		if tc.want && (len(got) != 1 || got[0].Title != "Fields") || !tc.want && len(got) != 0 {
			t.Errorf("%s %s: %#v", tc.text, tc.selection, got)
		}
	}
	editor := *b
	editor.SourceDescription = "Render Canvas drawings (.cvx files)."
	request := WorkflowRequirement{Kind: "verification", Text: "Render and inspect the Word document."}
	owners := []*WorkflowBundle{{Skill: "docx"}}
	for _, e := range b.Elements {
		switch e.Title {
		case "Native preview", "Conversion":
			incompatible := differentNativeFileCheck(idx, request, &editor, WorkflowContribution{Elements: []WorkflowElement{e}}, owners)
			if incompatible != (e.Title == "Native preview") {
				t.Fatalf("wrong medium for %s: %t", e.Title, incompatible)
			}
		}
	}
}
