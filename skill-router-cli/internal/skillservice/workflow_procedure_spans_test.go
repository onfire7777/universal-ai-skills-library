package skillservice

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
)

func TestAuthoredProcedureLineRanges(t *testing.T) {
	e := WorkflowElement{File: "references/guide.md", Title: "Formatting", StartLine: 20, Origins: WorkflowOrigins{Title: "heading"}}
	lines := []string{"## Formatting", "- **Input:** the draft", "Prerequisites:", "- A reviewed style guide", "- The final font choice", "````text", "Output: in an example", "```", "Action: still in an example", "````", "Action: apply the font", "Output: editable draft", "Verification: compare all headings", "Unlabeled commentary."}
	got := authoredProcedureSpans(e, strings.Join(lines, "\n"))
	want := []WorkflowProcedureSpan{{"input", 21, 21, "the draft"}, {"prerequisite", 23, 24, "A reviewed style guide"}, {"action", 30, 30, "apply the font"}, {"output", 31, 31, "editable draft"}, {"verification", 32, 32, "compare all headings"}}
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("procedure ranges = %#v", got)
	}
	e.Title = "Verification"
	e.Origins.Title = "setext heading"
	e.StartLine = 7
	got = authoredProcedureSpans(e, "Verification\n------------\nCompare headings.\n\nReview font sizes.\n")
	if !reflect.DeepEqual(got, []WorkflowProcedureSpan{{"verification", 9, 11, "Compare headings."}}) {
		t.Fatal(got)
	}
	e.Title = "Tips"
	e.Origins.Title = "heading"
	if got := authoredProcedureSpans(e, "## Tips\nConsider a draft.\nType: editable."); got != nil {
		t.Fatal(got)
	}
	e.Title = "Step 3: Map semantic tokens"
	got = authoredProcedureSpans(e, "### Step 3: Map semantic tokens\nAssign a token to each role.")
	if len(got) != 1 || got[0].Role != "action" {
		t.Fatal(got)
	}
	e.File = "code.js"
	if got := authoredProcedureSpans(e, "Input: sample"); got != nil {
		t.Fatal(got)
	}
}

func TestAuthoredProcedureSearchPlanAndLoad(t *testing.T) {
	skills := planningFixture(t)
	file := filepath.Join(skills, "editor", "SKILL.md")
	body := "---\nname: editor\ndescription: Edit a draft document.\n---\n# Editing\n## Kestrel proof\nInput: the draft\nAction: verify headings\nOutput: revised draft\nVerification: inspect every heading\n## Notes\nA neutral observation.\n"
	if err := os.WriteFile(file, []byte(body), 0600); err != nil {
		t.Fatal(err)
	}
	const prompt = "Verify headings in the draft document"
	search, err := SearchWorkflowElements(WorkflowSearchRequest{Prompt: prompt, Query: "Kestrel proof", Skill: "editor", Limit: 10})
	if err != nil {
		t.Fatal(err)
	}
	var e WorkflowElement
	for _, hit := range search.Hits {
		if hit.Element.Title == "Kestrel proof" {
			e = hit.Element
		}
	}
	if len(e.Procedure) != 4 {
		t.Fatal(e)
	}
	sum := sha256.Sum256([]byte(body))
	if e.Digest != hex.EncodeToString(sum[:]) || e.Procedure[0].StartLine != 7 || e.Procedure[3].EndLine != 10 {
		t.Fatal(e)
	}
	req := WorkflowPlanRequest{Prompt: prompt, Requirements: []WorkflowRequirement{{ID: "verify", Text: prompt, Selection: "explicit", Elements: []WorkflowElementRef{{Skill: e.Skill, File: e.File, StartLine: e.StartLine, EndLine: e.EndLine, Digest: e.Digest}}}}}
	p, err := PlanWorkflow(req)
	if err != nil {
		t.Fatal(err)
	}
	var found bool
	for _, c := range p.Stages[0].Contributions {
		for _, selected := range c.Elements {
			if selected.SectionDigest == e.SectionDigest && reflect.DeepEqual(selected.Procedure, e.Procedure) {
				found = true
			}
		}
	}
	if !found {
		t.Fatal("selected plan lost procedure provenance")
	}
	if _, err = LoadWorkflowStage(p, "verify"); err != nil {
		t.Fatal(err)
	}
	data, _ := json.Marshal(WorkflowElement{File: "SKILL.md", Title: "Notes"})
	if strings.Contains(string(data), "\"procedure\"") {
		t.Fatal("empty metadata emitted")
	}
	if err := os.WriteFile(file, []byte(strings.Replace(body, "inspect every heading", "compare every title", 1)), 0600); err != nil {
		t.Fatal(err)
	}
	if _, err = LoadWorkflowStage(p, "verify"); err == nil {
		t.Fatal("source changed but load was accepted")
	}
}
