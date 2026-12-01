package skillservice

import (
	"cmp"
	"regexp"
	"slices"
	"strings"
)

type declaredMethod struct {
	element WorkflowElement
	score   float64
	terms   map[string]bool
}

var descriptiveFollowup = regexp.MustCompile(`(?i)^(?:show|portray|illustrate|depict|explain|describe)\s+(?:how|what|why|when|where|the (?:character|person|customer|effects?|result))\b`)

// Qualifying the content of an artifact is a continuation of its author's
// workflow. Require multiple terms from the new instruction in the prior
// source body; an unrelated following deliverable retains its own scope.
func describedArtifactScope(idx *WorkflowIndex, r WorkflowRequirement, states map[string]WorkflowStage) (WorkflowRequirement, string) {
	if r.Selection == "explicit" || len(r.DependsOn) == 0 || !descriptiveFollowup.MatchString(r.Text) {
		return r, ""
	}
	idx.search.once.Do(func() { idx.search.build(idx.Bundles) })
	words := procedureWords(idx, r.Text)
	best := 0.
	chosen := ""
	for _, parent := range r.DependsOn {
		for _, c := range states[parent].Contributions {
			if c.Status == "blocked" {
				continue
			}
			for _, e := range c.Elements {
				if !authoredProcedure(e) {
					continue
				}
				vocab := procedureVocabulary(methodEvidenceText(idx.sourceText(e)))
				terms := 0
				mass, total := 0., 0.
				for _, w := range words {
					total += w.weight
					if strings.Contains(vocab, " "+w.key+" ") {
						mass += w.weight
						terms++
					}
				}
				if terms >= 2 && total > 0 && mass/total >= .3 && mass/total > best {
					best = mass / total
					chosen = c.Skill
				}
			}
		}
	}
	if chosen != "" {
		r.Text += " (artifact: " + chosen + ")"
	}
	return r, chosen
}

// The follow-up qualifies an already selected artifact. Keep a complementary
// source when it actually names that artifact in its own instructions. A
// shared word such as “problem” does not introduce a debugging assignment.
func keepArtifactContributions(idx *WorkflowIndex, owner string, r WorkflowRequirement, methods []WorkflowContribution) []WorkflowContribution {
	if owner == "" || len(r.Facets) > 0 || !slices.ContainsFunc(methods, func(c WorkflowContribution) bool { return c.Skill == owner }) {
		return methods
	}
	artifact := strings.Join(workflowWords(owner), " ")
	return slices.DeleteFunc(methods, func(c WorkflowContribution) bool {
		if c.Skill == owner || c.Requested {
			return false
		}
		return !slices.ContainsFunc(c.Elements, func(e WorkflowElement) bool {
			return strings.Contains(" "+strings.Join(workflowWords(e.Title+" "+idx.sourceText(e)), " ")+" ", " "+artifact+" ")
		})
	})
}

// A local applicability declaration explains which operation a section
// performs. Require authored inputs, outputs, and an actual procedure;
// catalog descriptions or isolated examples cannot establish a method.
func authoredProcedure(e WorkflowElement) bool {
	return !e.Binary && e.Origins.AppliesWhen == "section text" && strings.HasPrefix(e.Origins.Requires, "section text") && e.Origins.Produces == "section text"
}

func methodEvidenceText(body string) string {
	// Keep source instructions independent of the labels being evaluated.
	var text strings.Builder
	for line := range strings.SplitSeq(body, "\n") {
		if strings.HasPrefix(strings.TrimSpace(line), "#") {
			continue
		}
		label, _, has := strings.Cut(strings.Trim(strings.TrimSpace(line), " *-"), ":")
		if has {
			switch strings.ToLower(label) {
			case "applies when", "when to use", "use when", "input", "inputs", "requires", "prerequisite", "prerequisites", "output", "outputs", "produces", "expected result", "deliverable", "deliverables":
				continue
			}
		}
		text.WriteString(line)
		text.WriteByte('\n')
	}
	return text.String()
}

func declaredMethodFit(e WorkflowElement, body string, words []procedureWord) (float64, map[string]bool) {
	applies := procedureVocabulary(positiveDescription(e.AppliesWhen))
	artifacts := procedureVocabulary(strings.Join(e.Requires, " ") + " " + strings.Join(e.Produces, " "))
	method := procedureVocabulary(body)
	title := procedureVocabulary(e.Title)
	var total, matched, physical float64
	var conditions int
	terms := map[string]bool{}
	for _, word := range words {
		token := " " + word.key + " "
		total += word.weight
		scope := strings.Contains(applies, token) || strings.Contains(title, token)
		if !scope && !strings.Contains(artifacts, token) {
			continue
		}
		terms[word.key] = true
		matched += word.weight
		if scope {
			conditions++
		}
		if strings.Contains(method, token) {
			physical += word.weight
		}
	}
	if total == 0 || conditions < 2 || len(terms) < 2 || physical == 0 {
		return 0, nil
	}
	return (matched + .38*physical) / total, terms
}

func includeDeclaredMethods(idx *WorkflowIndex, prompt string, r WorkflowRequirement, methods []WorkflowContribution, eligible map[string]bool) []WorkflowContribution {
	if r.Selection == "explicit" || r.Kind == "verification" && slices.ContainsFunc(methods, func(c WorkflowContribution) bool { return c.Requested }) {
		return methods
	}
	idx.search.once.Do(func() { idx.search.build(idx.Bundles) })
	local := facetQuery(r.Text, r.Facets)
	words := procedureWords(idx, local)
	if len(words) < 2 {
		return methods
	}
	// Preserve the user's named product in section applicability checks even
	// when a later operation refers only to "the slides" or "the game".
	scope := r
	scope.Text = local + " " + prompt
	var candidates []declaredMethod
	for i := range idx.Bundles {
		b := &idx.Bundles[i]
		if !eligible[b.Skill] {
			continue
		}
		for _, e := range b.Elements {
			if !authoredProcedure(e) || !applicableElement(e, scope) || !scopedToTask(b, scope.Text) {
				continue
			}
			text := methodEvidenceText(idx.sourceText(e))
			if !sourceInstruction.MatchString(text) {
				continue
			}
			score, terms := declaredMethodFit(e, text, words)
			if score < .51 {
				continue
			}
			if namesDeclaredFormat(prompt, b) {
				score *= 1.15
			}
			candidates = append(candidates, declaredMethod{e, score, terms})
		}
	}
	slices.SortStableFunc(candidates, func(a, b declaredMethod) int { return cmp.Compare(b.score, a.score) })
	if len(candidates) == 0 {
		return methods
	}
	covered := map[string]bool{}
	for _, candidate := range candidates {
		if candidate.score < candidates[0].score*.72 {
			break
		}
		var novel bool
		for t := range candidate.terms {
			if !covered[t] {
				novel = true
				break
			}
		}
		if !novel {
			continue
		}
		for t := range candidate.terms {
			covered[t] = true
		}
		e := candidate.element
		at := slices.IndexFunc(methods, func(c WorkflowContribution) bool { return c.Skill == e.Skill })
		if at < 0 {
			methods = append(methods, WorkflowContribution{Skill: e.Skill, Method: e.Title + " — " + e.Purpose, Reason: "The authored inputs, applicability and output match this operation", Elements: []WorkflowElement{e}})
		} else {
			addSourceElements(&methods[at], []WorkflowElement{e})
		}
	}
	return methods
}
