package skillservice

import (
	"regexp"
	"slices"
	"strings"
)

// Match a product name in the source description only when its authored
// spelling also begins the canonical bundle name. A title-cased heading or
// another product mentioned in passing does not establish the adapter target.
var namedAdapterPhrase = regexp.MustCompile(`\b[A-Z][A-Za-z0-9]*([ \t]+[A-Z][A-Za-z0-9]*)+\b`)
var workflowActionWord = regexp.MustCompile(`^(?:` + workflowVerbs + `)$`)

func adapterProduct(b *WorkflowBundle) []string {
	if b == nil || !slices.ContainsFunc(b.Requires, func(req string) bool { return strings.HasPrefix(req, "mcp:") }) {
		return nil
	}
	name := workflowWords(b.Skill)
	if len(name) < 2 {
		return nil
	}
	var best []string
	for _, phrase := range namedAdapterPhrase.FindAllString(positiveDescription(b.SourceDescription), -1) {
		words := workflowWords(phrase)
		start := slices.Index(words, name[0])
		if start < 0 {
			continue
		}
		words = words[start:]
		n := 0
		for n < min(len(words), len(name)) && words[n] == name[n] {
			n++
		}
		if n >= 2 && n > len(best) {
			best = words[:n]
		}
	}
	return best
}

// “Browser console” can share its last word with a named remote service.
// Require evidence that a specialist adapter operates on the qualified object,
// or that the request actually names the product. An unrelated remote service
// should not impose its account prerequisite on a local task.
func adapterSubjectMismatch(idx *WorkflowIndex, r WorkflowRequirement, c WorkflowContribution, b *WorkflowBundle) bool {
	if c.Requested || r.Selection == "explicit" {
		return false
	}
	product := adapterProduct(b)
	if len(product) == 0 {
		return false
	}
	words := workflowWords(r.Text)
	if strings.Contains(" "+strings.Join(words, " ")+" ", " "+strings.Join(product, " ")+" ") {
		return false
	}
	head := product[len(product)-1]
	for i, word := range words {
		if word != head || i == 0 {
			continue
		}
		modifier := words[i-1]
		if slices.Contains(product, modifier) || workflowStop[modifier] || planFiller[modifier] || objectFiller.MatchString(modifier) || workflowActionWord.MatchString(modifier) {
			continue
		}
		qualifier := " " + modifier + " " + head + " "
		contains := func(source string) bool {
			return strings.Contains(" "+strings.Join(workflowWords(source), " ")+" ", qualifier)
		}
		if contains(positiveDescription(b.SourceDescription)) || slices.ContainsFunc(c.Elements, func(e WorkflowElement) bool { return contains(positiveDescription(e.Title + " " + idx.sourceText(e))) }) {
			continue
		}
		return true
	}
	return false
}
