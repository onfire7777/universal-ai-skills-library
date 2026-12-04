package skillservice

import (
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
)

func TestNaturalHandoffsConsumeCheckedResults(t *testing.T) {
	for _, prompt := range []string{
		"Prepare the quarterly workbook. Then check it for duplicate rows. From the cleaned rows, calculate the total.",
		"Write an API definition. Lint that specification. Next generate a client from the validated definition.",
		"Create a recording. Normalize the assembled recording. Finally measure the finished recording.",
	} {
		r := naturalRequirements(prompt)
		if len(r) != 3 || !slices.Equal(r[1].DependsOn, []string{r[0].ID}) || !slices.Equal(r[2].DependsOn, []string{r[1].ID}) {
			t.Errorf("ordered inputs lost in %s: %+v", prompt, r)
		}
	}
}

func TestCoordinatedHandoffKeepsIndependentArtifactsSeparate(t *testing.T) {
	requests := []struct {
		prompt string
		linked bool
	}{
		{"Plot the monthly totals. Review the finished chart and write alt text explaining the trend.", true},
		{"Plot the monthly totals. Review the finished chart and create a calendar invitation.", false},
		{"Read the proposal. Convert the approved artwork to PDF.", false},
	}
	for _, request := range requests {
		r := naturalRequirements(request.prompt)
		if (len(r[len(r)-1].DependsOn) != 0) != request.linked {
			t.Errorf("unexpected dependency in %s: %+v", request.prompt, r)
		}
	}
}

func TestRecommendationFollowsCheckedDecisionEvidence(t *testing.T) {
	prompt := "Compare the options by weighted score. Check whether changing the weights flips the winner, then give the board a one-sentence recommendation."
	reqs := naturalRequirements(prompt)
	if len(reqs) != 3 || !slices.Equal(reqs[2].DependsOn, []string{reqs[1].ID}) {
		t.Fatalf("decision readout lost the checked result: %+v", reqs)
	}
	if checkedDecisionReadout(reqs[1], WorkflowRequirement{Kind: "deliverable", Text: "Give the librarian a parking recommendation"}) || checkedDecisionReadout(reqs[1], WorkflowRequirement{Kind: "deliverable", Text: "Separately, provide a book recommendation"}) || checkedDecisionReadout(reqs[1], WorkflowRequirement{Kind: "deliverable", Text: "Recommend a book about the winner"}) {
		t.Fatal("linked an independent recommendation")
	}
	fixture := planningFixture(t)
	path := filepath.Join(fixture, "editor", "SKILL.md")
	content, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	const advice = "Present the recommendation with the trade-offs and sensitivity analysis."
	content = append(content, []byte("\n## Decision readout\n"+advice+"\n")...)
	if err := os.WriteFile(path, content, 0600); err != nil {
		t.Fatal(err)
	}
	idx, err := BuildWorkflowIndex()
	if err != nil {
		t.Fatal(err)
	}
	lookup := workflowLookup(idx)
	r := reqs[2]
	states := map[string]WorkflowStage{reqs[1].ID: {Requirement: reqs[1], Contributions: []WorkflowContribution{{Skill: "editor"}}}}
	noisy := []WorkflowContribution{{Skill: "copy-check"}}
	m := checkedDecisionMethods(idx, r, noisy, lookup, states)
	if len(m) != 1 || m[0].Skill != "editor" || len(m[0].ProcedureLines) != 1 || strings.Split(string(content), "\n")[m[0].ProcedureLines[0].StartLine-1] != advice {
		t.Fatalf("missing authored rationale: %+v", m)
	}
	states[reqs[1].ID] = WorkflowStage{Requirement: reqs[1], Contributions: []WorkflowContribution{{Skill: "copy-check"}}}
	if m = checkedDecisionMethods(idx, r, noisy, lookup, states); len(m) != 0 {
		t.Fatalf("invented coverage from an unrelated producer: %+v", m)
	}
	r.Selection = "explicit"
	if m = checkedDecisionMethods(idx, r, noisy, lookup, states); len(m) != 1 || m[0].Skill != "copy-check" {
		t.Fatal("changed an explicitly selected pass")
	}
}
