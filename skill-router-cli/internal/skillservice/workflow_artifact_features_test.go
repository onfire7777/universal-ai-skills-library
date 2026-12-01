package skillservice

import (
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
	if len(stages) != 3 || !strings.Contains(stages[2].Text, "Word") || strings.Contains(stages[2].Text, "PDF") || !slices.Contains(stages[2].DependsOn, stages[1].ID) {
		t.Fatal(stages)
	}
}

func TestResearchReadoutConsumesCheckedFindings(t *testing.T) {
	stages := naturalRequirements("Code the interviews into themes, verify the themes against contradictory evidence, and create a deck for the research readout.")
	if len(stages) != 3 || !slices.Equal(stages[2].DependsOn, []string{stages[1].ID}) {
		t.Fatal(stages)
	}
}
