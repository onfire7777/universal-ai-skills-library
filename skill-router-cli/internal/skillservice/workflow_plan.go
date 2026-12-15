package skillservice

import (
	"fmt"
	"reflect"
	"regexp"
	"slices"
	"sort"
	"strings"
)

// A host can express requirements precisely, including independently requested
// review passes. Natural-language decomposition is a fallback for CLI callers.
type WorkflowPlanRequest struct {
	Runtime      []WorkflowRuntimeTool `json:"runtime"` // nil means no session inventory was supplied
	Prompt       string                `json:"prompt"`
	Requirements []WorkflowRequirement `json:"requirements,omitempty"`
	Available    []string              `json:"available"` // nil: host inventory unknown; []: known empty
}
type WorkflowElementRef struct {
	Skill     string `json:"skill"`
	File      string `json:"file"`
	StartLine int    `json:"startLine"`
	EndLine   int    `json:"endLine"`
	Digest    string `json:"digest"`
}
type WorkflowRequirement struct {
	Inputs     map[string]string    `json:"inputs,omitempty"` // artifact reference -> observed revision or content digest
	Sources    []WorkflowTextSpan   `json:"sources,omitempty"`
	Limits     []WorkflowTextSpan   `json:"limits,omitempty"`
	NeedsInput string               `json:"needsInput,omitempty"`
	Facets     []WorkflowFacet      `json:"facets,omitempty"`
	Checks     []WorkflowCheck      `json:"checks,omitempty"`
	Selection  string               `json:"selection,omitempty"`
	Elements   []WorkflowElementRef `json:"elements,omitempty"`
	ID         string               `json:"id"`
	Text       string               `json:"text"`
	Kind       string               `json:"kind"`
	Skills     []string             `json:"skills,omitempty"`
	DependsOn  []string             `json:"dependsOn,omitempty"`
}
type WorkflowPlan struct {
	Prompt  string              `json:"prompt"`
	Request WorkflowPlanRequest `json:"request"`
	Stages  []WorkflowStage     `json:"stages"`
	Gaps    []string            `json:"gaps,omitempty"`
}
type WorkflowStage struct {
	CheckActions  []WorkflowCheckAction   `json:"checkActions,omitempty"`
	FacetCoverage []WorkflowFacetCoverage `json:"facetCoverage,omitempty"`
	Requirement   WorkflowRequirement     `json:"requirement"`
	Contributions []WorkflowContribution  `json:"contributions"`
	Gaps          []string                `json:"gaps,omitempty"`
}
type WorkflowContribution struct {
	ProcedureLines []WorkflowProcedureLines `json:"procedureLines,omitempty"`
	ToolReadiness  WorkflowToolReadiness    `json:"toolReadiness"`
	Grounding      []WorkflowFacetSource    `json:"grounding,omitempty"`
	Reason         string                   `json:"reason"`
	BlockedReason  string                   `json:"blockedReason,omitempty"`
	Source         SkillSource              `json:"source"`
	Optional       bool                     `json:"optional,omitempty"`
	Requested      bool                     `json:"requested,omitempty"`
	Reuses         map[string]string        `json:"reuses,omitempty"`
	ID             string                   `json:"id"`
	Skill          string                   `json:"skill"`
	Revision       string                   `json:"revision"`
	Status         string                   `json:"status"`
	Method         string                   `json:"method"`
	Elements       []WorkflowElement        `json:"elements"`
}

var requiredReference = regexp.MustCompile(`(?i)\b(always read|must read|read first|required reading|mandatory reference)\b`)
var interfaceWords = regexp.MustCompile(`(?i)\b(dashboard|web|app|page|screen|user interface|user flow|users|focus|tab order|navigation|accessibility|form|menu|controls)\b`)
var fixingTest = regexp.MustCompile(`(?i)\b(failing test|test failure|broken test|fix|write|implement|create)\b`)
var outputReference = regexp.MustCompile(`(?i)\b(for the fix|the discrepancies|those findings|the results?|the resulting|from (?:that|those)|based on (?:that|those)|its final)\b`)
var verificationWords = regexp.MustCompile(`(?i)\b(check|audit|verify|verification|validate|test|tests|inspect|independently review)\b`)
var existingStandard = regexp.MustCompile(`(?i)\b(existing|current|our|house|approved)\s+(brand(?:ing)?|style guide|design system|design tokens|voice|template)\b`)
var readExistingStandard = regexp.MustCompile(`(?i)^(?:first\s+)?(?:read|consult|load|open|extract|inspect)\b`)
var keyboardWords = regexp.MustCompile(`(?i)\b(keyboard(?:-only)?|tab order|focus order)\b`)
var explicitName = regexp.MustCompile("(?i)(?:\\$|(?:use|using|apply|invoke|load|run)\\s+(?:the\\s+)?|`)([a-z0-9][a-z0-9-]*)(?:`|\\b)")
var requirementID = regexp.MustCompile(`^[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}$`)

func naturalRequirements(prompt string) []WorkflowRequirement {
	return requirementsFromIntent(prompt, splitTaskIntent(prompt))
}

func requirementsFromIntent(prompt string, in taskIntent) []WorkflowRequirement {
	if len(in.inputs) > 0 {
		// Domain keywords in quoted notes or scores describe input data. Only
		// the request can introduce a prerequisite or a verification pass.
		request := []byte(prompt)
		for _, span := range in.inputs {
			for i := span.Start; i < span.End; i++ {
				request[i] = ' '
			}
		}
		prompt = string(request)
	}
	var result []WorkflowRequirement
	intake, haveIntake := intakeRequirement(prompt, in)
	if haveIntake {
		result = append(result, intake)
	}
	parts := make([]string, 0, len(in.clauses))
	for _, c := range in.clauses {
		if haveIntake && slices.Contains(intake.Sources, c.span) {
			continue
		}
		parts = append(parts, c.text)
	}
	if len(result) == 0 && len(parts) == 0 && (len(in.limits) > 0 || len(in.inputs) > 0) {
		return []WorkflowRequirement{{ID: "step-1", Kind: "constraint", Text: "Clarify the requested positive action", NeedsInput: "No positive action was requested.", Limits: in.limits, Sources: in.inputs}}
	}
	// Context supplied by the user is an input to implementation. An accessibility
	// constraint also calls for a separate observable check after the edit.
	standard := existingStandard.FindString(prompt)
	// Use the author's first explicit source-reading step as the prerequisite.
	// A later independent review still needs its own stage.
	firstReadsStandard := len(parts) > 0 && readExistingStandard.MatchString(strings.TrimSpace(parts[0])) && existingStandard.MatchString(parts[0])
	if standard != "" && !firstReadsStandard {
		result = append(result, WorkflowRequirement{Text: "Extract and apply the " + standard + " guidelines and visual identity rules", Kind: "prerequisite"})
	}
	contextInput := ""
	if len(parts) > 1 && (contextStatement.MatchString(parts[0]) || suppliedArtifact.MatchString(parts[0])) {
		contextInput = parts[0]
		parts = parts[1:]
	}
	explicitKeyboard := false
	for i, raw := range parts {
		p := strings.TrimSpace(raw)
		if standard != "" && strings.HasPrefix(strings.ToLower(p), "matches ") && !strings.Contains(strings.ToLower(p), " and ") {
			continue
		}
		if p == "" {
			continue
		}
		kind := "deliverable"
		if i == 0 && firstReadsStandard {
			kind = "prerequisite"
		} else if (verificationWords.MatchString(p) || renderForCheck.MatchString(p)) && !fixingTest.MatchString(p) {
			kind = "verification"
		}
		if i == 0 && contextInput != "" {
			p += " (context: " + contextInput + ")"
		}
		if keyboardWords.MatchString(p) && interfaceWords.MatchString(prompt) && (kind == "verification" || strings.HasPrefix(strings.ToLower(p), "makes ")) {
			if kind == "verification" {
				explicitKeyboard = true
				p = "Test keyboard navigation, interactions and visible focus order. " + p
			} else {
				if strings.HasPrefix(strings.ToLower(p), "makes ") && len(result) > 0 {
					result[len(result)-1].Text += " and improve the usability of common tasks"
				}
				continue
			}
		}
		// A stated teaching, coaching or facilitation objective and the user's
		// immediate method describe one task. The method can establish coverage
		// for the objective without inventing a previous artifact.
		if len(result) > 0 && refinesGuidedObjective(result[len(result)-1].Text, p) && result[len(result)-1].Kind == "deliverable" && kind == "deliverable" {
			result[len(result)-1].Text += ". " + p
		} else {
			result = append(result, WorkflowRequirement{Text: p, Kind: kind})
		}
	}
	if !explicitKeyboard && keyboardWords.MatchString(prompt) && interfaceWords.MatchString(prompt) { // retain named passes in structured requests or text
		text := "Test keyboard navigation, interactions and visible focus order for the requested tasks"
		for _, p := range parts {
			if keyboardWords.MatchString(p) {
				text += ". " + p
			}
		}
		result = append(result, WorkflowRequirement{Text: text, Kind: "verification"})
	}
	previousWork := ""
	previousContext := ""
	previousText := ""
	var prerequisites []string
	explicitSequence := segmentPrompt(prompt)
	for i := range result {
		r := &result[i]
		r.ID = fmt.Sprintf("step-%d", i+1)
		if r.NeedsInput != "" {
			continue
		}
		if r.Kind == "prerequisite" {
			prerequisites = append(prerequisites, r.ID)
			continue
		}
		refersBack := refersToPriorResult(r.Text)
		depends := r.Kind == "verification" || outputReference.MatchString(r.Text) || refersBack || afterPriorWork.MatchString(r.Text)
		for _, step := range explicitSequence[min(1, len(explicitSequence)):] {
			first := strings.Fields(step)
			if len(first) > 0 && strings.HasPrefix(strings.ToLower(r.Text), strings.ToLower(strings.Join(first[:min(3, len(first))], " "))) {
				depends = true
				break
			}
		}
		if depends && previousWork != "" {
			r.DependsOn = []string{previousWork}
		} else {
			r.DependsOn = slices.Clone(prerequisites)
		}
		producer, named := namedCheckProducer(result[:i], r.Text)
		boundCheck := r.Kind == "verification" && named && !directPriorSubject.MatchString(r.Text)
		if separateLead.MatchString(r.Text) {
			r.DependsOn = nil
		} else if boundCheck {
			r.DependsOn = []string{producer}
			for _, prior := range result[:i] {
				if prior.ID == producer {
					context := workflowContext(prior.Text)
					if context != "" && inheritsArtifactContext(context, r.Text) {
						r.Text += " (context: " + context + ")"
					}
					break
				}
			}
		} else if i > 0 && directPriorSubject.MatchString(r.Text) {
			previous := result[i-1]
			if subject := antecedentSubject(previous.Text); subject != "" {
				// Independent checks of the same delivered object share its prerequisite.
				if r.Kind != "verification" || previous.Kind != "verification" || len(sharedTerms(methodTerms(subject), previousText)) == 0 {
					r.DependsOn = []string{previous.ID}
				}
				r.Text += " (context: " + subject + ")"
			}
		} else if previousWork != "" && depends && (refersBack || r.Kind == "verification") && previousContext != "" && inheritsArtifactContext(previousContext, r.Text) {
			r.Text += " (context: " + previousContext + ")"
		}
		if i > 0 && r.Kind == "deliverable" {
			prior := result[i-1]
			if (analysisReadout.MatchString(r.Text) && prior.Kind == "verification" && checkedFindings.MatchString(prior.Text)) || checkedDecisionReadout(prior, *r) {
				r.DependsOn = []string{prior.ID}
			}
		}
		if i > 0 && !boundCheck && consumesPrecedingStage(r.Text) {
			prior := result[i-1]
			r.DependsOn = []string{prior.ID}
			r.Text = handoffContext(workflowContext(prior.Text), r.Text)
		} else if i > 0 && len(r.DependsOn) == 0 {
			prior := result[i-1]
			if len(prior.DependsOn) > 0 && coordinatedHandoff(prompt, prior.Text, r.Text) {
				r.DependsOn = slices.Clone(prior.DependsOn)
				r.Text = handoffContext(workflowContext(prior.Text), r.Text)
			}
		}
		if haveIntake && !independentWork.MatchString(r.Text) && referencesMissingInput(intake, r.Text) && !slices.Contains(r.DependsOn, result[0].ID) {
			r.DependsOn = append(r.DependsOn, result[0].ID)
		}
		if r.Kind != "verification" {
			previousWork = r.ID
			previousContext = workflowContext(r.Text)
			previousText = r.Text
		}
	}
	attachIntent(result, in)
	return result
}

// RecommendWorkflowPlan performs no corpus or filesystem I/O on the prompt hook.
func RecommendWorkflowPlan(prompt string) bool {
	if workflowOutOfScope(prompt) {
		return false
	}
	rs := naturalRequirements(prompt)
	return len(rs) > 1 || slices.ContainsFunc(rs, func(r WorkflowRequirement) bool {
		return r.NeedsInput != "" || multipleNamedPasses.MatchString(r.Text) || slices.ContainsFunc(r.Limits, func(limit WorkflowTextSpan) bool {
			return !replyFormat.MatchString(limit.Text) && !replyPlacement.MatchString(limit.Text)
		})
	})
}

func normalizeRequirements(req WorkflowPlanRequest) ([]WorkflowRequirement, error) {
	if strings.TrimSpace(req.Prompt) == "" {
		return nil, fmt.Errorf("a task prompt is required")
	}
	list := slices.Clone(req.Requirements)
	if len(list) == 0 {
		list = naturalRequirements(req.Prompt)
	} else {
		applyIntentLimits(req.Prompt, list)
	}
	if len(list) > 256 {
		return nil, fmt.Errorf("a plan supports at most 256 requirements")
	}
	ids := make(map[string]bool)
	for i := range list {
		r := &list[i]
		if r.ID == "" {
			r.ID = fmt.Sprintf("step-%d", i+1)
		}
		if !requirementID.MatchString(r.ID) || ids[r.ID] {
			return nil, fmt.Errorf("invalid or repeated requirement id %q", r.ID)
		}
		ids[r.ID] = true
		for _, spans := range [][]WorkflowTextSpan{r.Sources, r.Limits} {
			for _, span := range spans {
				if span.Start < 0 || span.End <= span.Start || span.End > len(req.Prompt) || req.Prompt[span.Start:span.End] != span.Text {
					return nil, fmt.Errorf("%s has a text span that does not match the original prompt", r.ID)
				}
			}
		}
		if r.Selection != "" && r.Selection != "explicit" && r.Selection != "discover" {
			return nil, fmt.Errorf("%s has unknown selection %q", r.ID, r.Selection)
		}
		if r.Selection == "explicit" && len(r.Skills) == 0 && len(r.Elements) == 0 {
			return nil, fmt.Errorf("%s explicit selection requires skills or section locators", r.ID)
		}
		for reference, revision := range r.Inputs {
			if strings.TrimSpace(reference) == "" || strings.TrimSpace(revision) == "" {
				return nil, fmt.Errorf("%s requires a nonempty reference and revision for each input artifact", r.ID)
			}
		}
		if err := validateWorkflowFacets(r.Facets); err != nil {
			return nil, fmt.Errorf("%s: %w", r.ID, err)
		}
		if err := validateWorkflowChecks(*r); err != nil {
			return nil, err
		}
		if strings.TrimSpace(r.Text) == "" {
			return nil, fmt.Errorf("%s has no requirement text", r.ID)
		}
		if r.Kind == "" {
			r.Kind = "deliverable"
		}
		switch r.Kind {
		case "deliverable", "constraint", "verification", "prerequisite":
		default:
			return nil, fmt.Errorf("%s has unknown kind %q", r.ID, r.Kind)
		}
	}
	for _, r := range list {
		for _, d := range r.DependsOn {
			if !ids[d] {
				return nil, fmt.Errorf("%s depends on unknown requirement %q", r.ID, d)
			}
		}
	}
	var ordered []WorkflowRequirement
	done := make(map[string]bool)
	for len(ordered) < len(list) {
		start := len(ordered)
		for _, r := range list {
			if done[r.ID] {
				continue
			}
			ready := true
			for _, d := range r.DependsOn {
				ready = ready && done[d]
			}
			if ready {
				ordered = append(ordered, r)
				done[r.ID] = true
			}
		}
		if start == len(ordered) {
			return nil, fmt.Errorf("requirements contain a dependency cycle")
		}
	}
	return ordered, nil
}

func PlanWorkflow(req WorkflowPlanRequest) (WorkflowPlan, error) {
	plan, _, err := buildWorkflowPlan(req, true)
	return plan, err
}
func buildWorkflowPlan(req WorkflowPlanRequest, discover bool) (WorkflowPlan, *WorkflowIndex, error) {
	if err := validateRuntimeInventory(req.Runtime); err != nil {
		return WorkflowPlan{}, nil, err
	}
	requirements, err := normalizeRequirements(req)
	if err != nil {
		return WorkflowPlan{}, nil, err
	}
	plan := WorkflowPlan{Prompt: req.Prompt, Request: req, Stages: []WorkflowStage{}}
	if workflowRequestHeld(req.Prompt, requirements) {
		plan.Gaps = []string{"This task has no eligible automatic workflow."}
		return plan, nil, nil
	}
	if discover && skillsShEnabled() {
		discoverWorkflowRegistry(requirements)
	}
	index, err := BuildWorkflowIndex()
	if err != nil {
		return plan, nil, err
	}
	if !workflowTaskAllowed(req.Prompt, requirements) && !workflowIndexGroundsTask(index, req.Prompt, requirements) {
		plan.Gaps = []string{"This task has no eligible automatic workflow."}
		lookup := workflowLookup(index)
		for _, r := range requirements {
			for _, name := range requestedSkills(r, lookup) {
				if reason := workflowUnavailableReason(lookup[strings.ToLower(name)], req.Prompt, requirements); reason != "" {
					plan.Gaps = append(plan.Gaps, r.ID+": "+name+": "+reason)
				}
			}
		}
		return plan, nil, nil
	}
	return planWithIndex(plan, index, requirements), index, nil
}
func planWithIndex(plan WorkflowPlan, index *WorkflowIndex, requirements []WorkflowRequirement) WorkflowPlan {
	lookup := workflowLookup(index)
	eligible := make(map[string]bool, len(index.Bundles))
	for i := range index.Bundles {
		b := &index.Bundles[i]
		eligible[b.Skill] = workflowUnavailableReason(b, plan.Prompt, requirements) == ""
	}
	prerequisites := verifiedPrerequisites(plan.Request)
	taken := make(map[string]*WorkflowBundle)
	previousActions := make(map[string]string)
	states := make(map[string]WorkflowStage)
	procedureContext := procedureDiscovery{prompt: plan.Request.Prompt}
	var promptClauses []WorkflowRequirement
	if len(plan.Request.Requirements) > 0 {
		promptClauses = naturalRequirements(plan.Prompt)
	}
	for _, r := range requirements {
		if len(plan.Request.Requirements) == 0 && len(plan.Stages) > 0 {
			r = bindDiagramExport(r, plan.Stages[len(plan.Stages)-1], lookup)
		}
		facets, inheritedGaps := inheritWorkflowFacets(r, states)
		r.Facets = facets
		stage := WorkflowStage{Requirement: r, Contributions: []WorkflowContribution{}, Gaps: inheritedGaps}
		if r.NeedsInput != "" {
			stage.Gaps = append(stage.Gaps, "User input required: "+r.NeedsInput)
			states[r.ID] = stage
			plan.Stages = append(plan.Stages, stage)
			plan.Gaps = append(plan.Gaps, r.ID+": "+stage.Gaps[len(stage.Gaps)-1])
			continue
		}
		var blockedDeps []string
		for _, d := range r.DependsOn {
			if len(states[d].Gaps) > 0 {
				blockedDeps = append(blockedDeps, d)
				stage.Gaps = append(stage.Gaps, "Prerequisite requirement is unresolved: "+d)
			}
		}
		names := requestedSkills(r, lookup)
		scoped := retrievalRequirement(promptClauses, r)
		scoped, describedOwner := describedArtifactScope(index, scoped, states)
		namedOnly := len(names) > 0 && (invocationOnly.MatchString(r.Text) || len(publisherSurfaceNames(r.Text, lookup)) > 0)
		if namedOnly {
			scoped.Selection = "explicit"
		}
		methods := selectMethods(index, scoped, names, lookup, eligible)
		methods = discoverAuthoredProcedures(index, &procedureContext, scoped, methods, lookup, eligible)
		methods = discoverTaskDetails(index, scoped, methods, lookup, eligible)
		bindFinalAssets := refersToPriorAssets(scoped) && len(r.Facets) == 0 && len(r.Elements) == 0 && r.Selection != "explicit"
		if !bindFinalAssets {
			methods = producerContinuations(index, scoped, methods, lookup, states)
		}
		completeAuthoredWorkflow(index, scoped, methods, lookup)
		methods = includeDirectObjectives(index, scoped, methods, eligible)
		methods = includeDeclaredMethods(index, plan.Prompt, scoped, methods, eligible)
		methods = keepArtifactContributions(index, describedOwner, r, methods)
		addArtifactFeatureSections(index, scoped, methods, lookup)
		pinned := make(map[string][]WorkflowElement)
		for _, ref := range r.Elements {
			b := lookup[strings.ToLower(ref.Skill)]
			if b == nil || !eligible[b.Skill] {
				stage.Gaps = append(stage.Gaps, "Requested section is unavailable for this workflow: "+ref.Skill+" ("+workflowUnavailableReason(b, plan.Prompt, requirements)+")")
				continue
			}
			j := slices.IndexFunc(b.Elements, func(e WorkflowElement) bool {
				return e.File == ref.File && e.Digest == ref.Digest && e.StartLine == ref.StartLine && e.EndLine == ref.EndLine
			})
			if j < 0 {
				stage.Gaps = append(stage.Gaps, "Requested section changed or was not found: "+ref.Skill+"/"+ref.File)
				continue
			}
			e := b.Elements[j]
			if !slices.ContainsFunc(pinned[b.Skill], func(el WorkflowElement) bool { return el.File == e.File && el.StartLine == e.StartLine }) {
				pinned[b.Skill] = append(pinned[b.Skill], e)
			}
		}
		// Iterate in request order so canonical spelling and aliases of a pinned
		// skill preserve the order of the user's explicit passes.
		for _, ref := range r.Elements {
			b := lookup[strings.ToLower(ref.Skill)]
			if b == nil {
				continue
			}
			sections := pinned[b.Skill]
			if len(sections) == 0 {
				continue
			}
			delete(pinned, b.Skill)
			found := false
			for i := range methods {
				m := &methods[i]
				if m.Skill != b.Skill {
					continue
				}
				found = true
				m.Requested = true
				if r.Selection == "explicit" {
					m.Reason = "Explicitly selected source sections"
					m.Method = sections[0].Title
					m.Elements = slices.Clone(sections)
					continue
				}
				for _, e := range sections {
					if !slices.ContainsFunc(m.Elements, func(el WorkflowElement) bool { return el.File == e.File && el.StartLine == e.StartLine }) {
						m.Elements = append(m.Elements, e)
					}
				}
			}
			if !found {
				methods = append(methods, WorkflowContribution{Skill: b.Skill, Requested: true, Reason: "Explicitly selected source sections", Method: sections[0].Title, Elements: sections})
			}
		}
		for _, n := range names {
			b := lookup[strings.ToLower(n)]
			if b == nil || !eligible[b.Skill] {
				stage.Gaps = append(stage.Gaps, "Requested skill is unavailable for this workflow: "+n+" ("+workflowUnavailableReason(b, plan.Prompt, requirements)+")")
			}
		}
		if len(r.Facets) > 0 {
			var excluded []string
			methods, excluded = methodsForFacets(index, scoped, methods, lookup, eligible)
			stage.Gaps = append(stage.Gaps, excluded...)
		}
		methods = recoverSelectedProcedures(index, scoped, methods, lookup)
		methods = declaredExaminedSubject(index, r, methods, lookup)
		// Compare every discovered method against the actual previous outputs
		// before ranking. A later generic example can use the same format
		// without integrating the files the user asked to connect.
		if bindFinalAssets {
			methods = producerContinuations(index, scoped, methods, lookup, states)
		}
		methods = relevantWorkflowMethods(index, scoped, methods, lookup)
		methods, operationGaps := groundWorkflowOperations(index, plan.Request.Prompt, r, methods, lookup, eligible)
		stage.Gaps = append(stage.Gaps, operationGaps...)
		methods = addStageProcedures(index, plan.Prompt, scoped, methods, lookup, eligible)
		methods = checkedDecisionMethods(index, r, methods, lookup, states)
		methods = limitMethods(r, methods)
		methods = readOnlyMeasurementSections(index, r, methods)
		if namedOnly {
			methods = slices.DeleteFunc(methods, func(c WorkflowContribution) bool { return !c.Requested })
		}
		methods, effectGap := groundPDFEdit(index, r, methods, eligible, names, lookup)
		if len(names) == 0 && len(r.Elements) == 0 && pendingPDFCopy(r, states) {
			methods = nil
		}
		if effectGap != "" {
			stage.Gaps = append(stage.Gaps, effectGap)
		}
		requestedPasses := map[string]int{}
		for _, m := range methods {
			if m.Requested {
				requestedPasses[m.Skill]++
			}
		}
		passWithinSkill := map[string]int{}
		for _, m := range methods {
			b := lookup[m.Skill]
			reason := incompatibility(b, taken, prerequisites)
			m.ToolReadiness = bindWorkflowTools(index, b, m, r, plan.Request)
			if reason == "" {
				reason = m.ToolReadiness.Reason
			}

			deps := make([]string, 0, len(r.DependsOn))
			for _, d := range r.DependsOn {
				for _, c := range states[d].Contributions {
					if !c.Optional {
						deps = append(deps, c.ID)
					}
				}
			}
			slices.Sort(deps)
			passWithinSkill[m.Skill]++
			signature := actionIdentity(r, b, m, deps, passWithinSkill[m.Skill], m.ToolReadiness)
			m.ID = r.ID + "-" + signature
			m.Revision = b.Revision
			m.Status = "planned"
			if len(blockedDeps) > 0 {
				if reason != "" {
					reason += "; "
				}
				reason += "Unresolved prerequisite requirements: " + strings.Join(blockedDeps, ", ")
			}
			m.Source = b.Source
			if reason != "" {
				m.BlockedReason = reason
				m.Status = "blocked"
			} else {
				taken[b.Skill] = b
			}
			// Reuse identical source actions only for the same task and role. Named
			// reviews retain a separate observation even when their source overlaps.
			if reason == "" && requestedPasses[m.Skill] < 2 && !(r.Kind == "verification" && m.Requested) && !strings.Contains(strings.ToLower(r.Text), "independent") {
				for _, e := range m.Elements {
					address := workflowElementAddress(e)
					key := signature + "\x00" + address
					if prior := previousActions[key]; prior != "" && prior != m.ID {
						if m.Reuses == nil {
							m.Reuses = make(map[string]string)
						}
						m.Reuses[address] = prior
					} else {
						previousActions[key] = m.ID
					}
				}
			}
			stage.Contributions = append(stage.Contributions, m)
		}
		stage.accountBlockedMethods(index, plan.Prompt)
		if len(stage.Contributions) == 0 && len(stage.Gaps) == 0 {
			stage.Gaps = append(stage.Gaps, "No relevant indexed skill element covers this requirement.")
		}
		if len(r.Facets) > 0 {
			stage.FacetCoverage = workflowFacetCoverage(index, stage)
			for _, c := range stage.FacetCoverage {
				if !c.Satisfied {
					stage.Gaps = append(stage.Gaps, "No eligible source covers facet "+c.Facet.ID+" ("+strings.Join(c.Facet.AnyOf, ", ")+")")
				}
			}
		}
		stage.CheckActions = stageCheckActions(index, stage)
		states[r.ID] = stage
		plan.Stages = append(plan.Stages, stage)
		for _, gap := range stage.Gaps {
			plan.Gaps = append(plan.Gaps, r.ID+": "+gap)
		}
	}
	return plan
}

func incompatibility(b *WorkflowBundle, taken map[string]*WorkflowBundle, available []string) string {
	var conflicts []string
	for name, other := range taken {
		if name == b.Skill {
			continue
		}
		if slices.Contains(b.Conflicts, name) || slices.Contains(other.Conflicts, b.Skill) || slices.Contains(b.Supersedes, name) || slices.Contains(other.Supersedes, b.Skill) {
			conflicts = append(conflicts, name)
		}
	}
	if len(conflicts) > 0 {
		sort.Strings(conflicts)
		return b.Skill + " is incompatible with " + strings.Join(conflicts, ", ")
	}
	var missing []string
	for _, need := range b.Requires {
		key, _, ok := strings.Cut(need, ":")
		if !ok || (key != "tools" && key != "env" && key != "mcp") {
			continue
		}
		if !slices.Contains(available, need) {
			missing = append(missing, need)
		}
	}
	if len(missing) > 0 {
		label := "missing"
		if available == nil {
			label = "unconfirmed"
		}
		return b.Skill + " has " + label + " prerequisites: " + strings.Join(missing, ", ")
	}
	return ""
}

func requestedSkills(r WorkflowRequirement, lookup map[string]*WorkflowBundle) []string {
	if len(r.Skills) > 0 {
		return r.Skills
	}
	var names []string
	// Interpret direct invocations, backticks, and explicitly joined skill names.
	// Plain words in task descriptions remain retrieval signals.
	commands := commandInvocations(r.Text)
	for _, match := range explicitName.FindAllStringSubmatchIndex(r.Text, -1) {
		if slices.ContainsFunc(commands, func(command []int) bool { return match[2] >= command[0] && match[3] <= command[1] }) {
			continue
		}
		n := strings.ToLower(r.Text[match[2]:match[3]])
		if lookup[n] == nil {
			spelling := r.Text[match[0]:match[1]]
			if strings.HasPrefix(spelling, "$") || strings.HasPrefix(spelling, "`") || strings.Contains(n, "-") && invocationBoundary.MatchString(r.Text[match[1]:]) {
				names = append(names, n)
			}
			continue
		}
		tail := r.Text[match[1]:]
		// "Use <name> MCP" can identify a separate provider workflow.
		// A literal $name or backtick selector keeps its original identity.
		if !strings.ContainsAny(r.Text[match[0]:match[1]], "$`") {
			if m := mcpSuffix.FindStringSubmatchIndex(tail); m != nil && lookup[n+"-mcp"] != nil && lookup[n+"-mcp"].Skill == n+"-mcp" {
				n += "-mcp"
				tail = tail[m[3]:]
			}
		}
		names = append(names, n)
		if repeatPass.MatchString(tail) {
			names = append(names, n)
		}
		for {
			p := joinedSkill.FindStringSubmatchIndex(tail)
			if p == nil {
				break
			}
			name := strings.ToLower(tail[p[2]:p[3]])
			if lookup[name] == nil {
				break
			}
			names = append(names, name)
			tail = tail[p[1]:]
		}
	}
	for _, n := range publisherSurfaceNames(r.Text, lookup) {
		if !slices.Contains(names, n) {
			names = append(names, n)
		}
	}
	return names
}

var mcpSuffix = regexp.MustCompile(`(?i)^(\s+mcp)(?:$|[\s,.;:!?)])`)
var invocationBoundary = regexp.MustCompile(`(?i)^\s*(?:$|[,.;:!?)]|(?:skill|workflow|to|for|and|twice|on|before|after)\b)`)
var repeatPass = regexp.MustCompile(`(?i)^\s+(?:twice|two (?:times|passes)|in two (?:independent )?passes)\b`)
var joinedSkill = regexp.MustCompile("(?i)^\\s*(?:,\\s*(?:and\\s+)?|and\\s+|\\+\\s*)`?([a-z0-9][a-z0-9-]*)`?")

func validatedWorkflowIndex(plan WorkflowPlan) (*WorkflowIndex, error) {
	current, index, err := buildWorkflowPlan(plan.Request, false)
	if err != nil {
		return nil, err
	}
	if !reflect.DeepEqual(current, plan) {
		return nil, fmt.Errorf("workflow plan has changed or is stale; plan again from the original requirements")
	}
	return index, nil
}
