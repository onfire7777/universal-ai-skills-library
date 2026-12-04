package skillservice

import (
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
)

func TestNegativeActionsRetainSpanAndPositiveAction(t *testing.T) {
	p := "Measure loudness in this WAV. I only need the measured value. Do not normalize, resample, transcribe, or write a new audio file."
	r := naturalRequirements(p)
	if len(r) != 1 || len(r[0].Limits) != 2 || r[0].Text != "Measure loudness in this WAV" {
		t.Fatal(r)
	}
	for _, span := range append(slices.Clone(r[0].Sources), r[0].Limits...) {
		if p[span.Start:span.End] != span.Text {
			t.Fatal(span)
		}
	}
	candidate := func(skill string) WorkflowContribution {
		return WorkflowContribution{Skill: skill, Elements: []WorkflowElement{{Title: "Workflow"}}}
	}
	m := limitMethods(r[0], []WorkflowContribution{candidate("tone"), candidate("transcription"), candidate("resampling")})
	if len(m) != 1 || m[0].Skill != "tone" {
		t.Fatal(m)
	}
	r = naturalRequirements("Measure this WAV without transcribing it, but transcribe my separate meeting recording.")
	if len(r) != 2 || len(r[0].Limits) != 1 || len(r[1].Limits) != 0 {
		t.Fatal(r)
	}
}

func TestInputStopAndIndependentOutput(t *testing.T) {
	p := "I need to reconcile a supplier statement with our ledger, but neither file has been supplied yet. Tell me exactly what inputs and matching fields you need before you can start. Stop after that list. Separately, draft an invitation."
	r := naturalRequirements(p)
	if len(r) != 2 || r[0].Kind != "prerequisite" || !strings.Contains(r[0].NeedsInput, "supplier statement") || len(r[1].DependsOn) > 0 {
		t.Fatal(r)
	}
	plan := planWithIndex(WorkflowPlan{Prompt: p}, &WorkflowIndex{}, r[:1])
	if len(plan.Stages) != 1 || len(plan.Stages[0].Contributions) != 0 || !strings.Contains(strings.Join(plan.Gaps, " "), "ledger") {
		t.Fatal(plan)
	}
}

func TestKeyboardCheckStaysWithItsArtifact(t *testing.T) {
	for _, p := range []string{
		"Prepare an accessible appointment form. Check that the form works with keyboard navigation. Create a PowerPoint deck.",
		"Prepare an accessible appointment form. Create a PowerPoint deck. Check that the form works with keyboard navigation.",
	} {
		r := naturalRequirements(p)
		i := slices.IndexFunc(r, func(r WorkflowRequirement) bool { return r.Kind == "verification" })
		if i < 0 || !slices.Equal(r[i].DependsOn, []string{r[0].ID}) || strings.Contains(r[i].Text, "PowerPoint") {
			t.Fatal(r)
		}
	}
	r := naturalRequirements("These are independent jobs. Summarize the meeting transcript. Separately, extract text from the PDF.")
	if len(r) != 2 || len(r[1].DependsOn) > 0 {
		t.Fatal(r)
	}
}

func TestCheckActionsShareFocusAndRetainIndependentPasses(t *testing.T) {
	dir := planningFixture(t)
	for name, body := range map[string]string{"editor": "- [ ] Tab through the entire page — no traps\n- [ ] Zoom to 200% and inspect text reflow", "copy-check": "- [ ] Keyboard navigation: Tab through the page, use Enter/Space to activate"} {
		path := filepath.Join(dir, name, "SKILL.md")
		f, err := os.OpenFile(path, os.O_APPEND|os.O_WRONLY, 0600)
		if err != nil {
			t.Fatal(err)
		}
		_, err = f.WriteString("\n## Keyboard checks\n" + body + "\n")
		f.Close()
		if err != nil {
			t.Fatal(err)
		}
	}
	idx, err := BuildWorkflowIndex()
	if err != nil {
		t.Fatal(err)
	}
	st := WorkflowStage{Requirement: WorkflowRequirement{Kind: "verification", Text: "Verify keyboard navigation"}}
	for _, b := range idx.Bundles {
		for _, e := range b.Elements {
			if e.Title == "Keyboard checks" {
				st.Contributions = append(st.Contributions, WorkflowContribution{ID: b.Skill, Skill: b.Skill, Elements: []WorkflowElement{e}})
			}
		}
	}
	actions := stageCheckActions(idx, st)
	if len(actions) != 3 || !slices.ContainsFunc(actions, func(a WorkflowCheckAction) bool {
		return strings.Contains(a.Check, "focus order") && len(a.Sources) == 2
	}) {
		t.Fatal(actions)
	}
	st.Requirement.Text += " in two independent passes"
	if len(stageCheckActions(idx, st)) != 4 {
		t.Fatal("independent observations were combined")
	}
}

func TestStructuredHostKeepsUserProhibition(t *testing.T) {
	prompt := "Measure the integrated loudness of this WAV. Do not transcribe it."
	if !RecommendWorkflowPlan(prompt) {
		t.Fatal("single candidate would lose the user's prohibition")
	}
	req := WorkflowPlanRequest{Prompt: prompt, Requirements: []WorkflowRequirement{{ID: "meter", Text: "Measure WAV integrated loudness"}}}
	rs, err := normalizeRequirements(req)
	if err != nil || len(rs[0].Limits) != 1 || len(req.Requirements[0].Limits) != 0 {
		t.Fatal(rs, err)
	}
}

func TestCaptionSyncRecoversTimingAndPreservesOverlay(t *testing.T) {
	dir := planningFixture(t)
	path := filepath.Join(dir, "editor", "SKILL.md")
	raw := "---\nname: editor\ndescription: Display captions in a video.\n---\n# Caption editor\n## Overlay\nDisplay each subtitle on the video.\n## Rendering sequences\nCalculate the start frame from the caption timestamp and fps. Specify durationInFrames to turn off the overlay.\n"
	if err := os.WriteFile(path, []byte(raw), 0600); err != nil {
		t.Fatal(err)
	}
	idx, err := BuildWorkflowIndex()
	if err != nil {
		t.Fatal(err)
	}
	b := &idx.Bundles[slices.IndexFunc(idx.Bundles, func(b WorkflowBundle) bool { return b.Skill == "editor" })]
	b.Description = "Caption editor for video overlays."
	e := b.Elements[slices.IndexFunc(b.Elements, func(e WorkflowElement) bool { return e.Title == "Overlay" })]
	r := WorkflowRequirement{Text: "Display the cues over my video in sync"}
	out := addStageProcedures(idx, "Import SRT and display subtitles in sync", r, []WorkflowContribution{{Skill: b.Skill, Elements: []WorkflowElement{e}}}, map[string]*WorkflowBundle{b.Skill: b}, map[string]bool{b.Skill: true})
	if len(out) != 1 || len(out[0].Elements) != 2 || out[0].Elements[1].Title != "Rendering sequences" {
		t.Fatal(out)
	}
}

func TestLiteralSpanAndBoundReadOnlyEffects(t *testing.T) {
	req := WorkflowPlanRequest{Prompt: "Measure the loudness.", Requirements: []WorkflowRequirement{{ID: "meter", Text: "Measure loudness", Sources: []WorkflowTextSpan{{0, 7, "forged!"}}}}}
	if _, err := normalizeRequirements(req); err == nil {
		t.Fatal("accepted a source range that differs from the prompt")
	}
	e := WorkflowElement{File: "guide.md", StartLine: 30}
	body := "## Loudness\n```bash\nffmpeg -i input.wav -af loudnorm=print_format=json -f null -\nffmpeg -i input.wav -af loudnorm -ar 48000 output.wav\n```"
	got, ok := loudnessProcedure(e, body)
	if !ok || got.StartLine != 32 || got.EndLine != 32 {
		t.Fatal(got, ok)
	}
	for _, section := range []string{"# Sound effect generator\nconst generate = require('jsfxr');", "# Full processing pipeline\nOUTPUT=$(ffmpeg -i intermediate.wav -af loudnorm -f null -)\nffmpeg -i result.wav output.wav"} {
		if _, ok = loudnessProcedure(e, section); ok {
			t.Fatal("accepted a generation or processing script")
		}
	}
}

func TestMissingLedgerHoldsOnlyItsOwnWork(t *testing.T) {
	p := "The ledger file is missing. List the inputs I need before reconciling it. Separately, summarize the supplied meeting transcript."
	meeting := WorkflowRequirement{ID: "meeting", Text: "Summarize the supplied meeting transcript"}
	for _, requirements := range [][]WorkflowRequirement{
		nil,
		{{ID: "intake", Text: "List the inputs I need before reconciling it"}, meeting},
		{meeting, {ID: "intake", Text: "Identify the missing ledger inputs"}},
		{meeting},
	} {
		rs, err := normalizeRequirements(WorkflowPlanRequest{Prompt: p, Requirements: requirements})
		if err != nil {
			t.Fatal(err)
		}
		for _, r := range rs {
			if strings.Contains(r.Text, "transcript") {
				if r.NeedsInput != "" || len(r.DependsOn) != 0 || len(r.Limits) != 0 || slices.ContainsFunc(r.Sources, func(s WorkflowTextSpan) bool { return strings.Contains(s.Text, "ledger") }) {
					t.Fatalf("unrelated transcript held: %+v", r)
				}
			} else if !strings.Contains(r.NeedsInput, "ledger") || slices.ContainsFunc(r.Sources, func(s WorkflowTextSpan) bool { return strings.Contains(s.Text, "transcript") }) {
				t.Fatalf("intake lost scope: %+v", r)
			}
		}
		want := 2
		if len(requirements) == 1 {
			want = 1
		}
		if len(rs) != want {
			t.Fatal(rs)
		}
	}
	strict := naturalRequirements("The ledger file is missing. List the inputs I need before reconciling it. Stop after that list.")
	if len(strict) != 1 || strict[0].NeedsInput == "" {
		t.Fatal(strict)
	}
	dependent := naturalRequirements("The ledger file is missing. List the inputs I need before reconciling it. Then reconcile the ledger. Separately, draft an appointment invitation.")
	if len(dependent) != 3 || !slices.Contains(dependent[1].DependsOn, dependent[0].ID) || len(dependent[2].DependsOn) > 0 {
		t.Fatal(dependent)
	}
}

func TestReorderedIndependentNamedReviewsPreserveDistinctCheckIdentities(t *testing.T) {
	planningFixture(t)
	passes := []WorkflowRequirement{
		{ID: "house-review", Text: "Independently review grammar", Kind: "verification", Selection: "explicit", Skills: []string{"copy-check"}, Checks: []WorkflowCheck{{ID: "house-grammar", Text: "Verify grammar in house style", EvidenceKind: "test"}}},
		{ID: "second-review", Text: "Independently review grammar", Kind: "verification", Selection: "explicit", Skills: []string{"copy-check"}, Checks: []WorkflowCheck{{ID: "second-grammar", Text: "Verify grammar in an independent second pass", EvidenceKind: "test"}}},
	}
	checks := map[string]string{}
	for run := 0; run < 2; run++ {
		p, err := PlanWorkflow(WorkflowPlanRequest{Prompt: "Independently review the grammar of this report twice.", Requirements: passes, Available: []string{"tools:speller"}})
		if err != nil || len(p.Stages) != 2 {
			t.Fatal(p, err)
		}
		for _, s := range p.Stages {
			if len(s.Gaps) > 0 || len(s.Contributions) != 1 {
				t.Fatal(s)
			}
			id, contribution := s.Requirement.Checks[0].ID, s.Contributions[0].ID
			if run == 0 {
				checks[id] = contribution
			} else if checks[id] != contribution {
				t.Fatal(id, checks, contribution)
			}
		}
		slices.Reverse(passes)
	}
	if len(checks) != 2 || checks["house-grammar"] == checks["second-grammar"] {
		t.Fatal(checks)
	}
}
