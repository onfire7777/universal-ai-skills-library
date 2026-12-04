package skillservice

import (
	"regexp"
	"slices"
	"strings"
)

// Sentence-initial sequencing survives clause splitting. An inline connector
// can instead be consumed by segmentPrompt, which records it separately.
var orderedFollowup = regexp.MustCompile(`(?i)^(?:then|next|finally|lastly|afterwards?|subsequently)\b[,:]?\s+`)
var independentWork = regexp.MustCompile(`(?i)\b(?:separately|as a separate task|in parallel|unrelated)\b`)
var previousObject = regexp.MustCompile(`(?i)\b(?:(?:the|that|these|those|from|using)\s+(?:cleaned|assembled|compiled|edited|finished|generated|measured|prepared|processed|rendered|revised|validated)\s+\w+|(?:use|lint|change|update|build|revise|check|test|plot|turn|take|weigh)\s+(?:that|these|those)\s+\w+)`)
var dependentComparison = regexp.MustCompile(`(?i)^(?:compare|read|interpret|summari[sz]e)\b.*\b(?:baseline|original|resulting|measured|its|their)\b`)

func consumesPrecedingStage(text string) bool {
	return !independentWork.MatchString(text) && (orderedFollowup.MatchString(text) || previousObject.MatchString(text) || dependentComparison.MatchString(text))
}

// Keep the medium of a chain of edits even when an intermediate sentence
// names only a part of the artifact. A newly named medium starts its own scope.
func handoffContext(previous, current string) string {
	if previous == "" || strings.Contains(current, " (context: ") || independentWork.MatchString(current) || !inheritsArtifactContext(previous, current) {
		return current
	}
	return current + " (context: " + previous + ")"
}

var definiteOperand = regexp.MustCompile(`(?i)\b(?:the|that|those|these|its|their)\s+\w+`)

// A refinement of a dependent action in the same sentence still consumes its
// input. Require a definite operand to keep standalone new deliverables free.
func coordinatedHandoff(prompt, previous, current string) bool {
	clean := func(s string) string {
		clause, _, _ := strings.Cut(s, " (context: ")
		return strings.ToLower(strings.Join(strings.Fields(clause), " "))
	}
	if independentWork.MatchString(current) || !definiteOperand.MatchString(current) {
		return false
	}
	text, left, right := clean(prompt), clean(previous), clean(current)
	for _, join := range []string{" and ", ", and ", ", ", " while ", " so that "} {
		if strings.Contains(text, left+join+right) {
			return true
		}
	}
	return false
}

var contextStatement = regexp.MustCompile(`(?i)^(?:(?:our|the|my)\b.{1,100}?\b(?:says|states|reports|repeats|asserts)\b|[[:alpha:]][^.!?]{0,60}?\bis\s+(?:slow|unavailable|unresponsive|outdated)\s+(?:in|when|on|for)\b)`)

// A recommendation with no new subject can consume the outcome of a sensitivity
// check. A recommendation about a separately named object keeps its own scope.
var decisionReadout = regexp.MustCompile(`(?i)\b(?:(?:an?|the|your|our|give|deliver|provide|present|make|write|state)\s+(?:(?:brief|short|clear|concise|final|one[- ]sentence|single[- ]sentence)\s+)*recommendations?(?:\s+(?:from|based on|using)\s+(?:these|those|the)\s+(?:results|findings))?|recommend\s+(?:(?:an?|the|which)\s+(?:best\s+|winning\s+)?(?:option|alternative|choice)|one))\s*[.!?]?$`)
var decisionCheck = regexp.MustCompile(`(?i)\b(?:sensitivity|(?:swapping|reversing|changing|varying|adjusting)\s+(?:the\s+)?weights?|(?:changes?|flips?|reverses?)\s+(?:the\s+)?(?:winner|ranking|decision|preferred option))\b`)
var decisionRationale = regexp.MustCompile(`(?i)\b(?:sensitivity|trade[- ]offs?|weighted scores?|rationale|ranking|winning (?:choice|option)|best[- ]scoring option)\b`)
var recommendationInstruction = regexp.MustCompile(`(?i)\b(?:(?:deliver|give|present|provide|make|write|state|include|justify|explain)\b[^.;!?\n]{0,100}\brecommendations?|recommend\s+(?:the|an?)\s+(?:best |winning |top[- ]ranked )?(?:option|choice|alternative))\b`)

func checkedDecisionReadout(prior, next WorkflowRequirement) bool {
	return prior.Kind == "verification" && next.Kind == "deliverable" && !independentWork.MatchString(next.Text) && decisionReadout.MatchString(next.Text) && decisionCheck.MatchString(prior.Text)
}

// Follow the verified producer only when its original instructions connect a
// recommendation to the decision evidence. A cosmetic match such as sentence
// count cannot justify selecting another skill to determine the winner.
func checkedDecisionMethods(idx *WorkflowIndex, r WorkflowRequirement, methods []WorkflowContribution, lookup map[string]*WorkflowBundle, states map[string]WorkflowStage) []WorkflowContribution {
	if len(r.DependsOn) != 1 || r.Selection == "explicit" || len(r.Skills)+len(r.Elements)+len(r.Facets) > 0 || slices.ContainsFunc(methods, func(c WorkflowContribution) bool { return c.Requested }) {
		return methods
	}
	prior := states[r.DependsOn[0]]
	if !checkedDecisionReadout(prior.Requirement, r) {
		return methods
	}
	var grounded []WorkflowContribution
	for _, c := range prior.Contributions {
		b := lookup[c.Skill]
		if b == nil || slices.ContainsFunc(grounded, func(g WorkflowContribution) bool { return g.Skill == c.Skill }) {
			continue
		}
		var selected WorkflowElement
		var procedure WorkflowProcedureLines
		for _, e := range b.Elements {
			if !applicableElement(e, r) || e.File != "SKILL.md" {
				continue
			}
			for i, line := range strings.Split(idx.sourceText(e), "\n") {
				if recommendationInstruction.MatchString(line) && decisionRationale.MatchString(line) && !sourceNegation.MatchString(line) {
					selected = e
					procedure = WorkflowProcedureLines{File: e.File, StartLine: e.StartLine + i, EndLine: e.StartLine + i, Purpose: "Use the checked decision evidence to deliver the recommendation."}
					break
				}
			}
			if selected.File != "" {
				break
			}
		}
		if selected.File != "" {
			grounded = append(grounded, WorkflowContribution{Skill: c.Skill, Method: selected.Title, Elements: []WorkflowElement{selected}, ProcedureLines: []WorkflowProcedureLines{procedure}, Reason: "The preceding check's source explains how its decision evidence supports the recommendation."})
		}
	}
	return grounded
}
