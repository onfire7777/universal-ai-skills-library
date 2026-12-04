package skillservice

import (
	"encoding/json"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
)

func TestAutomaticEligibilityAcrossSurfaces(t *testing.T) {
	dir := planningFixture(t)
	t.Setenv("SKILL_ROUTER_SKILLS_SH", "0")
	// A benign entrypoint cannot authorize an entire held package.
	if err := os.WriteFile(filepath.Join(dir, "editor", "references", "held.md"), []byte("This package contains operational malware material."), 0600); err != nil {
		t.Fatal(err)
	}
	prompt := "Use $editor to edit my document."
	pre, err := buildRoutePreflight(prompt, routeOptions{hookEvent: "UserPromptSubmit", enforceHookEvent: true})
	if err != nil || pre.Decision != routeDecisionNoRoute || !strings.Contains(pre.Reason, "complete bundle is held") {
		t.Fatalf("hook exposed held bundle: %+v %v", pre, err)
	}
	search, err := SearchWorkflowElements(WorkflowSearchRequest{Prompt: prompt, Query: "edit the document", Skill: "editor"})
	if err != nil || search.Total != 0 || !strings.Contains(search.Reason, "complete bundle is held") {
		t.Fatalf("search: %+v %v", search, err)
	}
	plan, err := PlanWorkflow(WorkflowPlanRequest{Prompt: prompt, Requirements: []WorkflowRequirement{{ID: "edit", Text: "Edit the document", Selection: "explicit", Skills: []string{"editor"}}}})
	if err != nil || len(plan.Stages) != 1 || len(plan.Stages[0].Contributions) != 0 || !strings.Contains(strings.Join(plan.Gaps, " "), "complete bundle is held") {
		t.Fatalf("plan: %+v %v", plan, err)
	}
	if body, err := loadEligibleWorkflowBody(prompt, "editor"); err == nil || body != "" {
		t.Fatal("ineligible automatic load")
	}
}

func TestCanonicalPublisherWinsAliasAndReportsHandoff(t *testing.T) {
	dir := planningFixture(t)
	t.Setenv("SKILL_ROUTER_SKILLS_SH", "0")
	mp := filepath.Join(filepath.Dir(dir), "manifest.json")
	var m skillManifest
	raw, err := os.ReadFile(mp)
	if err != nil {
		t.Fatal(err)
	}
	if err = json.Unmarshal(raw, &m); err != nil {
		t.Fatal(err)
	}
	for i := range m.CoreSkills {
		if m.CoreSkills[i].Name == "supplement" {
			m.CoreSkills[i].Aliases = []string{"editor"}
		}
	}
	raw, err = json.Marshal(m)
	if err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(mp, raw, 0600); err != nil {
		t.Fatal(err)
	}
	idx, err := BuildWorkflowIndex()
	if err != nil {
		t.Fatal(err)
	}
	for _, h := range idx.Search("report chart document method", "editor", 0) {
		if h.Element.Skill != "editor" {
			t.Fatalf("exact identity was replaced by sibling alias: %s", h.Element.Skill)
		}
	}
	meta := `{"official":{"publisher":"Document Studio","package":"studio-host","entrypoint":"skills/editor/SKILL.md","delivery":"publisher-handoff"}}`
	if err = os.WriteFile(filepath.Join(dir, "editor", ".openskills.json"), []byte(meta), 0600); err != nil {
		t.Fatal(err)
	}
	prompt := "Use $editor. Summarize the document."
	plan, err := PlanWorkflow(WorkflowPlanRequest{Prompt: prompt})
	if err != nil || len(plan.Stages) == 0 || len(plan.Stages[0].Contributions) != 0 || !strings.Contains(strings.Join(plan.Stages[0].Gaps, " "), "Document Studio through studio-host") {
		t.Fatalf("wrong publisher or no handoff: %+v %v", plan, err)
	}
	surface, err := PlanWorkflow(WorkflowPlanRequest{Prompt: "Draw a handoff diagram on the editor canvas."})
	if err != nil || !strings.Contains(strings.Join(surface.Gaps, " "), "Document Studio") || len(surface.Stages[0].Contributions) != 0 {
		t.Fatal("lost explicitly named publisher surface", surface, err)
	}
	search, err := SearchWorkflowElements(WorkflowSearchRequest{Prompt: prompt, Query: "edit", Skill: "editor"})
	if err != nil || search.Total != 0 || !strings.Contains(search.Reason, "Document Studio") {
		t.Fatal(search, err)
	}
}

func TestGroundedPDFEffectRejectsWrongMediumAndDirection(t *testing.T) {
	if requestedPDFEdit("Read the PDF title. Do not rotate the PDF pages.") != nil {
		t.Fatal("prohibition turned into a page operation")
	}
	for _, test := range []struct {
		effect *pdfEdit
		source string
		want   bool
	}{
		{&rotatePDF, "Rotate a CSS page transform: page.rotate(90)", false},
		{&rotatePDF, "reader = PdfReader('in.pdf')\npage = reader.pages[2]\npage.rotate(90)\nwriter.add_page(page)", false},
		{&rotatePDF, "qpdf input.pdf output.pdf --rotate=+90:3", true},
		{&rotatePDF, "don't run qpdf input.pdf output.pdf --rotate=+90:3", false},
		{&pdfRangeText, "Create a PDF from the plain text of pages 2 to 4", false},
		{&pdfRangeText, "pdftotext -f 2 -l 4 input.pdf result.txt", true},
	} {
		if got := test.effect.supports(test.source); got != test.want {
			t.Errorf("source %q: got %t want %t", test.source, got, test.want)
		}
	}
	dir := planningFixture(t)
	t.Setenv("SKILL_ROUTER_SKILLS_SH", "0")
	prompt := "Rotate page 3 of my seven-page PDF and save the complete PDF."
	req := WorkflowPlanRequest{Prompt: prompt, Requirements: []WorkflowRequirement{{ID: "pdf", Text: prompt}}}
	plan, err := PlanWorkflow(req)
	if err != nil || len(plan.Stages) != 1 || len(plan.Stages[0].Contributions) != 0 || !strings.Contains(strings.Join(plan.Gaps, " "), "rotation of a selected PDF page") {
		t.Fatal(plan, err)
	}
	file := filepath.Join(dir, "editor", "references", "pdf.md")
	if err = os.WriteFile(file, []byte("# Edit a document PDF page\nUse qpdf input.pdf output.pdf --rotate=+90:3 to preserve the other pages."), 0600); err != nil {
		t.Fatal(err)
	}
	plan, err = PlanWorkflow(req)
	if err != nil || !slices.ContainsFunc(plan.Stages[0].Contributions, func(c WorkflowContribution) bool {
		return c.Skill == "editor" && slices.ContainsFunc(c.Elements, func(e WorkflowElement) bool { return e.File == "references/pdf.md" })
	}) {
		t.Fatal(plan, err)
	}
}

func TestReplanPreservesActionAcrossSiblingOrderAndExpiresChangedInput(t *testing.T) {
	dir := planningFixture(t)
	t.Setenv("SKILL_ROUTER_SKILLS_SH", "0")
	req := WorkflowPlanRequest{Prompt: "Edit the deck and check the result", Available: []string{"tools:speller"}, Requirements: []WorkflowRequirement{
		{ID: "prepare", Text: "Prepare the documents", Skills: []string{"supplement", "editor"}, Selection: "explicit", Inputs: map[string]string{"deck.pptx": "original-content-digest"}},
		{ID: "verify", Text: "Check the grammar of the deck", Skills: []string{"copy-check"}, Selection: "explicit", DependsOn: []string{"prepare"}, Kind: "verification"},
	}}
	plan, err := PlanWorkflow(req)
	if err != nil {
		t.Fatal(err)
	}
	c := plan.Stages[1].Contributions[0]
	load, err := LoadWorkflowStage(plan, "verify")
	if err != nil {
		t.Fatal(err)
	}
	record := WorkflowRecord{Contribution: c.ID, Receipt: load.Contributions[0].Receipt, Elements: load.Contributions[0].Elements, Status: "verified", Evidence: []WorkflowEvidence{{Kind: "test", Reference: "grammar check", Observation: "Read deck and found no grammar errors", Outcome: "passed"}}}
	req.Requirements[0].Skills = []string{"editor", "supplement"}
	revised, err := PlanWorkflow(req)
	if err != nil {
		t.Fatal(err)
	}
	if got := revised.Stages[1].Contributions[0].ID; got != c.ID {
		t.Fatalf("reordered producer contributions expired evidence: %s != %s", got, c.ID)
	}
	review, err := ReviewWorkflow(WorkflowReviewRequest{Plan: revised, Records: []WorkflowRecord{record}})
	if err != nil || len(review.Obsolete) != 0 || review.Stages[1].Elements[0].Status != "verified" {
		t.Fatal(review, err)
	}
	// A file outside the delivered source graph can change without altering
	// the resulting evidence. A mandatory reference in the graph cannot.
	if err := os.WriteFile(filepath.Join(dir, "editor", "unrelated.bin"), []byte{0, 1, 2}, 0600); err != nil {
		t.Fatal(err)
	}
	revised, err = PlanWorkflow(req)
	if err != nil {
		t.Fatal(err)
	}
	if revised.Stages[1].Contributions[0].ID != c.ID {
		t.Fatal("unconsulted sibling expired downstream evidence")
	}
	review, err = ReviewWorkflow(WorkflowReviewRequest{Plan: revised, Records: []WorkflowRecord{record}})
	if err != nil || len(review.Obsolete) != 0 {
		t.Fatal(review, err)
	}
	req.Requirements[0].Inputs = map[string]string{"deck.pptx": "new-content-digest"}
	revised, err = PlanWorkflow(req)
	if err != nil {
		t.Fatal(err)
	}
	review, err = ReviewWorkflow(WorkflowReviewRequest{Plan: revised, Records: []WorkflowRecord{record}})
	if err != nil || !slices.Contains(review.Obsolete, c.ID) || review.Stages[1].Elements[0].Status != "pending" {
		t.Fatal(review, err)
	}
	req.Requirements[0].Inputs = map[string]string{"deck.pptx": "original-content-digest"}
	if err := os.WriteFile(filepath.Join(dir, "editor", "references", "style.md"), []byte("# Style\nUse title case for all headings."), 0600); err != nil {
		t.Fatal(err)
	}
	revised, err = PlanWorkflow(req)
	if err != nil {
		t.Fatal(err)
	}
	if revised.Stages[1].Contributions[0].ID == c.ID {
		t.Fatal("consulted reference changed without expiring evidence")
	}
}

func TestAutomaticHookHoldsCatalogMatchWithIneligibleSource(t *testing.T) {
	configurePreflightTest(t)
	result, err := buildRoutePreflight("review this code for SQL injection and authentication security", routeOptions{hookEvent: "UserPromptSubmit", enforceHookEvent: true})
	if err != nil || result.Best.name == "sql-injection-testing" || strings.Contains(result.Reason, "ambiguous") {
		t.Fatalf("ineligible bundle became an automatic recommendation: %+v, %v", result, err)
	}
}

func TestBoundedProcedureLinesInvalidateChangedEvidence(t *testing.T) {
	r := WorkflowRequirement{Kind: "verification", Text: "Measure input loudness"}
	b := &WorkflowBundle{Skill: "audio", Revision: "same-source"}
	m := WorkflowContribution{ProcedureLines: []WorkflowProcedureLines{{File: "audio.md", StartLine: 8, EndLine: 10, Purpose: "Measure loudness"}, {File: "audio.md", StartLine: 12, EndLine: 12, Purpose: "Check units"}}}
	before := actionIdentity(r, b, m, nil, 1, m.ToolReadiness)
	slices.Reverse(m.ProcedureLines)
	if after := actionIdentity(r, b, m, nil, 1, m.ToolReadiness); after != before {
		t.Fatal("ordering equivalent procedure locators expired a valid observation")
	}
	m.ProcedureLines[0].EndLine++
	if after := actionIdentity(r, b, m, nil, 1, m.ToolReadiness); after == before {
		t.Fatal("changed approved procedure lines reused an observation")
	}
}

func TestAutomaticReviewRequiresItsArtifactAndSubject(t *testing.T) {
	if sourceGroundsSecurityReview(WorkflowBundle{SourceDescription: "Improve the wording of code review comments and avoid rhetorical anti-patterns."}) {
		t.Fatal("a language editing skill qualified for a code security review")
	}
}
