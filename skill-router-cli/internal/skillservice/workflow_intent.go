package skillservice

import (
	"regexp"
	"slices"
	"strings"
)

// Source ranges use UTF-8 byte offsets in the unmodified request, with an
// exclusive end so clients can recover the author's exact wording.
type WorkflowTextSpan struct {
	Start int    `json:"start"`
	End   int    `json:"end"`
	Text  string `json:"text"`
}
type intentClause struct {
	text string
	span WorkflowTextSpan
}
type taskIntent struct {
	clauses []intentClause
	limits  []WorkflowTextSpan
	missing string
}

var intentSentenceBreak = regexp.MustCompile(`[.!?]\s+|[;\n]+`)
var negativeAction = regexp.MustCompile(`(?i)\b(?:do not|don't|don’t|never|must not|avoid)\s+|\bwithout\s+(?:[a-z]+ing\b)`)
var positiveContrast = regexp.MustCompile(`(?i),?\s+(?:but(?:\s+do)?|instead,)\s+`)
var scopeOnly = regexp.MustCompile(`(?i)^(?:i (?:only|just) need the (?:measured value|result|output|answer)\b|(?:keep|preserve) the (?:existing|original) .+|(?:these|those|they) are (?:independent|separate) (?:jobs|tasks|outputs)\b|(?:stop|wait) (?:after|until)\b)`)
var intakeRequest = regexp.MustCompile(`(?i)\b(?:what|which|list|identify|request)\b[^.;!?]{0,80}\b(?:inputs?|files?|records?|fields?|information)\b[^.;!?]{0,120}\b(?:need|required|missing|before|start)\b`)
var absentInput = regexp.MustCompile(`(?i)\b(?:neither|no|missing|lack|not|haven't|hasn't|hasn’t|haven’t)\b[^.;!?]{0,85}\b(?:file[s]?|supplied|attached|provided|available|uploaded)\b|\b(?:file|ledger|statement|input|attachment|dataset|transcript|workbook|report)s? (?:is|are|was|were|remains?) (?:still )?(?:missing|unavailable|not (?:attached|provided|supplied))\b`)
var suppliedArtifact = regexp.MustCompile(`(?i)^(?:i|we) (?:already have|have (?:already )?(?:provided|attached|supplied)|am supplying|are supplying)\b`)
var separateLead = regexp.MustCompile(`(?i)^(?:separately|independently),\s*`)

func splitTaskIntent(prompt string) taskIntent {
	var in taskIntent
	start := 0
	breaks := append(intentSentenceBreak.FindAllStringIndex(prompt, -1), []int{len(prompt), len(prompt)})
	for _, boundary := range breaks {
		raw := prompt[start:boundary[0]]
		from := start
		start = boundary[1]
		addLimit := func(lo, hi int) {
			t := strings.TrimSpace(raw[lo:hi])
			if t != "" {
				offset := from + lo + strings.Index(raw[lo:hi], t)
				in.limits = append(in.limits, WorkflowTextSpan{offset, offset + len(t), t})
			}
		}
		if scopeOnly.MatchString(strings.TrimSpace(raw)) && (len(in.clauses) > 0 || boundary[1] < len(prompt)) {
			addLimit(0, len(raw))
			continue
		}
		// Remove negative clauses before splitting coordinated imperatives.
		// Otherwise "do not resize, resample or write" becomes a write job.
		mask := []byte(raw)
		for cursor := 0; cursor < len(raw); {
			match := negativeAction.FindStringIndex(raw[cursor:])
			if match == nil {
				break
			}
			left := cursor + match[0]
			end := len(raw)
			if b := positiveContrast.FindStringIndex(raw[cursor+match[1]:]); b != nil {
				end = cursor + match[1] + b[0]
				cursor = cursor + match[1] + b[1]
			} else {
				cursor = end
			}
			addLimit(left, end)
			for i := left; i < cursor; i++ {
				mask[i] = ' '
			}
			if cursor < len(raw) {
				mask[cursor-1] = ';'
			}
		}
		positive := string(mask)
		pos := 0
		for _, text := range workflowClauses(positive) {
			text = strings.TrimSpace(strings.TrimRight(text, ", "))
			if text == "" {
				continue
			}
			at := strings.Index(positive[pos:], text)
			var span WorkflowTextSpan
			if at >= 0 {
				lo := pos + at
				span = WorkflowTextSpan{from + lo, from + lo + len(text), raw[lo : lo+len(text)]}
				pos = lo + len(text)
			} else {
				// Shared-verb decomposition synthesizes words (e.g. "export a
				// statement"). Its actual source is the containing sentence.
				span = WorkflowTextSpan{from, from + len(raw), raw}
			}
			in.clauses = append(in.clauses, intentClause{text, span})
		}
		if absentInput.MatchString(raw) && intakeRequest.MatchString(prompt) {
			in.missing = strings.TrimSpace(raw)
		}
	}
	return in
}

func attachIntent(result []WorkflowRequirement, in taskIntent) {
	for _, clause := range in.clauses {
		for i := range result {
			if strings.Contains(result[i].Text, clause.text) && !slices.Contains(result[i].Sources, clause.span) {
				result[i].Sources = append(result[i].Sources, clause.span)
			}
		}
	}
	for _, limit := range in.limits {
		// A trailing limit belongs to the nearest preceding action. A leading
		// limit qualifies the next action; preserve its exact source span.
		best, offset := 0, -1
		for i, r := range result {
			for _, source := range r.Sources {
				if source.Start <= limit.Start && source.Start >= offset {
					best, offset = i, source.Start
				}
			}
		}
		if len(result) > 0 {
			result[best].Limits = append(result[best].Limits, limit)
		}
	}
}

var intakeStop = regexp.MustCompile(`(?i)\b(?:stop after|(?:inputs?|fields?|information) (?:i |you |we )?need before|before (?:you|we|i) can (?:start|begin))\b`)

func intakeRequirement(prompt string, in taskIntent) (WorkflowRequirement, bool) {
	if in.missing == "" || !intakeRequest.MatchString(prompt) || !intakeStop.MatchString(prompt) {
		return WorkflowRequirement{}, false
	}
	var question string
	for _, c := range in.clauses {
		if intakeRequest.MatchString(c.text) {
			question = c.text
			break
		}
	}
	if question == "" {
		question = "Identify the missing inputs before starting."
	}
	need := in.missing
	// A reconciliation intake needs to identify like-for-like transaction
	// records. Preserve the named sources and ask for their common fields.
	if checkTotals.MatchString(in.missing) && strings.Contains(strings.ToLower(in.missing), "ledger") && strings.Contains(strings.ToLower(in.missing), "statement") {
		need = "Supply the statement and the ledger for the same reporting period, including transaction date, amount, currency and a common matching key such as invoice number or payment reference."
		if strings.Contains(strings.ToLower(in.missing), "supplier statement") {
			need = strings.Replace(need, "the statement", "the supplier statement", 1)
		}
	}
	r := WorkflowRequirement{ID: "step-1", Kind: "prerequisite", Text: question, NeedsInput: need}
	for _, c := range in.clauses {
		if c.text == question || strings.Contains(in.missing, c.text) {
			r.Sources = append(r.Sources, c.span)
		}
	}

	return r, true
}

var artifactNoun = regexp.MustCompile(`(?i)\b(form|dashboard|webpage|page|menu|screen|deck|presentation|workbook|spreadsheet|report|booklet|invitation|invoice|video|audio|diagram|handbook|document)s?\b`)

// Bind an explicitly named object before inheriting context from previous
// work. A keyboard check on an earlier form still targets the form after a
// deck is introduced. If both are input artifacts, do not invent a producer.
func namedCheckProducer(previous []WorkflowRequirement, text string) (string, bool) {
	subject := artifactNoun.FindStringSubmatch(text)
	if subject == nil {
		return "", false
	}

	for i := len(previous) - 1; i >= 0; i-- {
		if previous[i].Kind == "verification" || previous[i].Kind == "prerequisite" {
			continue
		}
		for _, m := range artifactNoun.FindAllStringSubmatch(previous[i].Text, -1) {

			if strings.EqualFold(m[1], subject[1]) {
				return previous[i].ID, true
			}
		}
	}
	return "", false
}

// Match prohibited action predicates against action labels. References to
// operations in explanatory prose (e.g. a read-only normalization meter) are
// not themselves instructions to perform those operations.
var actionSeparators = regexp.MustCompile(`(?i),|\b(?:or|and)\b`)
var forbiddenVerb = regexp.MustCompile(`(?i)^(?:please\s+)?(?:do not|don't|don’t|never|must not|avoid|without)\s+`)
var commonActionForms = map[string]string{
	"transcription": "transcrib", "transcribed": "transcrib", "transcribing": "transcrib", "transcribe": "transcrib",
	"normalization": "normaliz", "normalise": "normaliz", "normalisation": "normaliz",
	"writing": "writ", "written": "writ", "wrote": "writ", "translation": "translat",
}

func actionStem(w string) string {
	w = strings.ToLower(w)
	if alias, ok := commonActionForms[w]; ok {
		return alias
	}
	for _, suffix := range []string{"ing", "ed", "es", "e", "s"} {
		if len(w) > len(suffix)+3 && strings.HasSuffix(w, suffix) {
			return strings.TrimSuffix(w, suffix)
		}
	}
	return w
}

func limitMethods(r WorkflowRequirement, methods []WorkflowContribution) []WorkflowContribution {
	verbs := map[string]bool{}
	for _, l := range r.Limits {
		if !forbiddenVerb.MatchString(l.Text) {
			continue
		}
		for _, part := range actionSeparators.Split(forbiddenVerb.ReplaceAllString(l.Text, ""), -1) {
			words := workflowWords(part)
			if len(words) > 0 {
				verbs[actionStem(words[0])] = true
			}
		}
	}
	if len(verbs) == 0 {
		return methods
	}
	blockedLabel := func(label string) bool {
		if m := negativeAction.FindStringIndex(label); m != nil {
			label = label[:m[0]]
		}
		for _, w := range workflowWords(strings.NewReplacer("-", " ", "_", " ").Replace(label)) {
			if verbs[actionStem(w)] {
				return true
			}
		}
		return false
	}
	out := methods[:0]
	for _, c := range methods {
		if blockedLabel(c.Skill) {
			continue
		}
		c.Elements = slices.DeleteFunc(c.Elements, func(e WorkflowElement) bool { return blockedLabel(e.Title) })
		if len(c.Elements) == 0 {
			continue
		}
		if blockedLabel(c.Method) {
			c.Method = c.Elements[0].Title
		}
		out = append(out, c)
	}
	return out
}

// Host task summaries can omit limitations or missing inputs. Match those
// instructions against the entire decomposition (including independent work)
// before attaching them. A host selecting just the transcript should never
// inherit a ledger limitation because it supplied only one requirement.
func applyIntentLimits(prompt string, requirements []WorkflowRequirement) {
	natural := naturalRequirements(prompt)
	if !slices.ContainsFunc(natural, func(r WorkflowRequirement) bool { return r.NeedsInput != "" || len(r.Limits) > 0 }) {
		return
	}
	for i := range requirements {
		r := &requirements[i]
		best, score, tied := -1, 0, false
		for j, c := range natural {
			matches := len(sharedTerms(methodTerms(c.Text), r.Text))
			if c.NeedsInput != "" {
				for _, source := range c.Sources {
					matches = max(matches, len(sharedTerms(methodTerms(source.Text), r.Text)))
				}
			}
			if strings.EqualFold(c.Text, r.Text) {
				matches += 100
			}
			for _, a := range r.Sources {
				if slices.Contains(c.Sources, a) {
					matches += 100
				}
			}
			if matches > score {
				best, score, tied = j, matches, false
			} else if matches == score {
				tied = true
			}
		}
		if len(natural) == 1 && len(requirements) == 1 && natural[0].NeedsInput == "" {
			best, tied = 0, false
		}
		if best < 0 || tied {
			continue
		}
		c := natural[best]
		if c.NeedsInput != "" {
			if score < 2 && !referencesMissingInput(c, r.Text) {
				continue
			}
			if r.NeedsInput == "" {
				r.NeedsInput = c.NeedsInput
			}
			r.Sources = mergeIntentSpans(r.Sources, c.Sources)
		}
		r.Limits = mergeIntentSpans(r.Limits, c.Limits)
	}
}

func mergeIntentSpans(current, extra []WorkflowTextSpan) []WorkflowTextSpan {
	out := slices.Clone(current)
	for _, s := range extra {
		if !slices.Contains(out, s) {
			out = append(out, s)
		}
	}
	return out
}

var genericIntakeWord = regexp.MustCompile(`(?i)^(?:need|missing|file|input|which|what|before|suppl(?:y|ied)|availabl[e]|attach(?:ed|ment)|list|information|requir(?:ed|ement)|start|field|provid(?:e|ed)|yet|record)s?$`)

func referencesMissingInput(intake WorkflowRequirement, task string) bool {
	for _, s := range intake.Sources {
		if !absentInput.MatchString(s.Text) {
			continue
		}
		for _, w := range sharedTerms(methodTerms(s.Text), task) {
			if !genericIntakeWord.MatchString(w) {
				return true
			}
		}
	}
	return false
}
