package skillservice

import (
	"regexp"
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
