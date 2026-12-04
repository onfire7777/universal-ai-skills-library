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

func TestBriefResponseFormatDoesNotCreateAnIndependentWorkflow(t *testing.T) {
	for _, prompt := range []string{
		"What is 8 plus 7? Please reply with the number only.",
		"Name the capital of France. Answer in one word.",
		"Respond in a single sentence. What is photosynthesis?",
	} {
		rs := naturalRequirements(prompt)
		if RecommendWorkflowPlan(prompt) || len(rs) != 1 || len(rs[0].Limits) != 1 {
			t.Errorf("expected one task with a retained reply format for %q, got %+v", prompt, rs)
		}
	}
	for _, prompt := range []string{
		"Compare the two rooms. Then check whether reversing the weights changes the winner. Reply with the result only.",
		"Measure the audio peak. Do not resample the file. Answer with the number only.",
	} {
		if !RecommendWorkflowPlan(prompt) {
			t.Errorf("substantive requirements lost for %q", prompt)
		}
	}
}

func TestSuppliedInputsAndReplyPlacementStayWithRequestedWork(t *testing.T) {
	tests := []struct {
		name            string
		prompt          string
		tasks           []string
		data            []string
		dataStage       int
		placement       string
		placementStages []int
	}{
		{"meeting", "Turn these meeting notes into a three-row action table with owners and deadlines. Then draft a short follow-up email for the people who attended. Notes: Ada will send the floor plan on Tuesday. Bo will confirm the chairs by Wednesday. Inez will publish the rota on Friday. Please give me both in this chat.",
			[]string{"action table", "follow-up email"}, []string{"Notes: Ada will send the floor plan on Tuesday", "Bo will confirm the chairs by Wednesday", "Inez will publish the rota on Friday"}, 0, "Please give me both in this chat.", []int{0, 1}},
		{"keyboard", "Write concise interface copy for a desktop settings dialog that switches from light mode to dark mode. Then give me a separate keyboard-only check for focus order, activating the switch, and closing the dialog. Put the copy and checklist in your reply.",
			[]string{"interface copy", "keyboard-only check"}, nil, 0, "Put the copy and checklist in your reply.", []int{0, 1}},
		{"scores", "Compare two library workshop rooms with a simple weighted score: travel convenience is 60% and seating comfort is 40%. Elm scores 9 and 4, while Ash scores 5 and 8. Check whether swapping the weights changes the winner, then give the librarian a one-sentence recommendation.",
			[]string{"weighted score", "swapping the weights", "recommendation"}, []string{"Elm scores 9 and 4, while Ash scores 5 and 8"}, 0, "", nil},
		{"frontloaded notes", "Notes: Álvaro will check the keyboard focus on the form. Bo will use the existing brand. Summarize the notes in a table. Separately, draft an invitation. Put the table in your reply.",
			[]string{"table", "invitation"}, []string{"Notes: Álvaro will check the keyboard focus on the form", "Bo will use the existing brand"}, 0, "Put the table in your reply.", []int{0}},
		{"new deliverable", "Write a summary. Give me the budget in your reply.", []string{"summary", "budget"}, nil, 0, "", nil},
		{"inline score check", "Compare the scores. Elm scores 9 and 4, then check the total.", []string{"Compare", "check the total"}, []string{"Elm scores 9 and 4"}, 0, "", nil},
		{"independent action after notes", "Summarize the notes. Notes: Ada will order chairs, then confirm the booking. Bo will lead, separately, draft an invitation.", []string{"Summarize", "draft an invitation"}, []string{"Notes: Ada will order chairs, then confirm the booking", "Bo will lead"}, 0, "", nil},
	}
	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			rs, err := normalizeRequirements(WorkflowPlanRequest{Prompt: tc.prompt})
			if err != nil || len(rs) != len(tc.tasks) {
				t.Fatalf("requirements: %+v, error: %v", rs, err)
			}
			for i, r := range rs {
				if !strings.Contains(r.Text, tc.tasks[i]) {
					t.Fatalf("wrong task %d: %+v", i, r)
				}
				for _, data := range tc.data {
					present := slices.ContainsFunc(r.Sources, func(s WorkflowTextSpan) bool { return s.Text == data })
					if present != (i == tc.dataStage) || strings.Contains(r.Text, data) {
						t.Fatalf("input scope: %+v", r)
					}
				}
				if tc.placement != "" {
					found := slices.ContainsFunc(r.Limits, func(s WorkflowTextSpan) bool { return s.Text == tc.placement })
					if found != slices.Contains(tc.placementStages, i) {
						t.Fatalf("reply placement scope: %+v", r)
					}
				}
				for _, s := range append(slices.Clone(r.Sources), r.Limits...) {
					if tc.prompt[s.Start:s.End] != s.Text {
						t.Fatal(s)
					}
				}
			}
			if tc.name == "frontloaded notes" && len(rs[1].DependsOn) != 0 {
				t.Fatal("independent invitation acquired a dependency", rs)
			}
		})
	}
}

func TestStructuredRequirementsKeepOnlyTheirOwnSuppliedData(t *testing.T) {
	prompt := "Summarize the meeting notes. Separately, draft an invitation. Notes: Ada will send a map. Bo will print it."
	input := []WorkflowRequirement{{ID: "invitation", Text: "Draft an invitation"}, {ID: "summary", Text: "Summarize meeting notes"}}
	rs, err := normalizeRequirements(WorkflowPlanRequest{Prompt: prompt, Requirements: input})
	if err != nil || len(rs) != 2 || len(rs[0].Sources) != 0 || len(rs[1].Sources) != 2 || len(input[1].Sources) != 0 {
		t.Fatal(rs, err)
	}
	for _, s := range rs[1].Sources {
		if prompt[s.Start:s.End] != s.Text {
			t.Fatal(s)
		}
	}
}

func TestLabeledMissingInputStillBlocksDependentWork(t *testing.T) {
	prompt := "Notes: The ledger file is missing. List the inputs I need before reconciling it. Then reconcile the ledger."
	steps := naturalRequirements(prompt)
	if len(steps) != 2 || steps[0].Kind != "prerequisite" || !strings.Contains(steps[0].NeedsInput, "ledger") ||
		!slices.Contains(steps[1].DependsOn, steps[0].ID) {
		t.Fatalf("labeled missing input lost prerequisite: %+v", steps)
	}
}
