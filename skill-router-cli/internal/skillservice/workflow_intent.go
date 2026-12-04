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
	text   string
	span   WorkflowTextSpan
	inputs []WorkflowTextSpan
	limits []WorkflowTextSpan
}
type taskIntent struct {
	clauses []intentClause
	limits  []WorkflowTextSpan
	inputs  []WorkflowTextSpan
	missing string
}

var intentSentenceBreak = regexp.MustCompile(`[.!?]\s+|[;\n]+`)
var negativeAction = regexp.MustCompile(`(?i)\b(?:do not|don't|don’t|never|must not|avoid)\s+|\bwithout\s+(?:[a-z]+ing\b)`)
var positiveContrast = regexp.MustCompile(`(?i),?\s+(?:but(?:\s+do)?|instead,)\s+`)
var scopeOnly = regexp.MustCompile(`(?i)^(?:i (?:only|just) need the (?:measured value|result|output|answer)\b|(?:keep|preserve) the (?:existing|original) .+|(?:these|those|they) are (?:independent|separate) (?:jobs|tasks|outputs)\b|(?:stop|wait) (?:after|until)\b)`)

// A short reply format qualifies the existing deliverable without creating a second job.
var replyFormat = regexp.MustCompile(`(?i)^(?:please\s+)?(?:reply|respond|answer)(?:\s+(?:with|in))?\s+(?:(?:only|just)\s+)?(?:the\s+)?(?:number|answer|result|one word|a single word|one sentence|a single sentence)(?:\s+only)?[.!?]?$`)
var replyPlacement = regexp.MustCompile(`(?i)^(?:please\s+)?(?:give me|put|include|return|show me)\s+(both|the [\p{L}\p{N} -]+?)\s+in (?:this chat|your (?:reply|response))[.!?]?$`)

// Only treat a definite output as a placement instruction if that output was
// actually requested earlier. "Give me the budget in your reply" can add work.
func placementTargets(text string, clauses []intentClause) []int {
	m := replyPlacement.FindStringSubmatch(text)
	if m == nil || len(clauses) == 0 {
		return nil
	}
	if strings.EqualFold(m[1], "both") {
		if len(clauses) < 2 {
			return nil
		}
		return []int{len(clauses) - 2, len(clauses) - 1}
	}
	var targets []int
	for _, name := range strings.Split(strings.ToLower(m[1]), " and ") {
		name = strings.TrimPrefix(name, "the ")
		terms := workflowWords(name)
		required := len(terms)
		if name == "checklist" {
			terms = []string{"checklist", "check"}
			required = 1
		}
		best, score := -1, 0
		for i, c := range clauses {
			if hits := len(sharedTerms(terms, c.text)); hits > 0 && hits >= required && hits >= score {
				best, score = i, hits
			}
		}
		if best < 0 {
			return nil
		}
		if !slices.Contains(targets, best) {
			targets = append(targets, best)
		}
	}
	return targets
}

var suppliedLabel = regexp.MustCompile(`(?i)^(?:(?:meeting|room|source|supplied)\s+)?(notes|scores)\s*:`)
var noteStatement = regexp.MustCompile(`^(?:[-*]\s*)?[\p{Lu}][\p{L}'’-]*(?:\s+[\p{Lu}][\p{L}'’-]*){0,3}\s+(?:will|agreed to|plans to)\s+`)
var scoreStatement = regexp.MustCompile(`^(?:[-*]\s*)?[\p{Lu}][\p{L}'’-]*(?:\s+[\p{Lu}][\p{L}'’-]*){0,3}\s+scores?\s+[+-]?[0-9]`)
var requestLead = regexp.MustCompile(`(?i)^(?:` + workflowVerbs + `|draft|give|turn)\b`)
var requestAfterData = regexp.MustCompile(`(?i),\s*((?:and )?then|separately|independently),?\s+(?:please\s+)?(?:` + workflowVerbs + `|draft|give|turn)\b`)

func suppliedInputKind(text, block string) string {
	if m := suppliedLabel.FindStringSubmatch(text); m != nil {
		return strings.ToLower(m[1])
	}
	if block == "notes" && noteStatement.MatchString(text) && !strings.HasPrefix(text, "You ") {
		return block
	}
	if scoreStatement.MatchString(text) && !requestLead.MatchString(text) {
		return "scores"
	}
	return ""
}

var intakeRequest = regexp.MustCompile(`(?i)\b(?:what|which|list|identify|request)\b[^.;!?]{0,80}\b(?:inputs?|files?|records?|fields?|information)\b[^.;!?]{0,120}\b(?:need|required|missing|before|start)\b`)
var absentInput = regexp.MustCompile(`(?i)\b(?:neither|no|missing|lack|not|haven't|hasn't|hasn’t|haven’t)\b[^.;!?]{0,85}\b(?:file[s]?|supplied|attached|provided|available|uploaded)\b|\b(?:file|ledger|statement|input|attachment|dataset|transcript|workbook|report)s? (?:is|are|was|were|remains?) (?:still )?(?:missing|unavailable|not (?:attached|provided|supplied))\b`)
var suppliedArtifact = regexp.MustCompile(`(?i)^(?:i|we) (?:already have|have (?:already )?(?:provided|attached|supplied)|am supplying|are supplying)\b`)
var separateLead = regexp.MustCompile(`(?i)^(?:separately|independently),\s*`)

func splitTaskIntent(prompt string) taskIntent {
	var in taskIntent
	var inputKinds []string
	inputBlock := ""
	start := 0
	breaks := append(intentSentenceBreak.FindAllStringIndex(prompt, -1), []int{len(prompt), len(prompt)})
	for _, boundary := range breaks {
		raw := prompt[start:boundary[0]]
		from := start
		start = boundary[1]
		sourceSpan := func(lo, hi int) WorkflowTextSpan {
			t := strings.TrimSpace(raw[lo:hi])
			offset := from + lo + strings.Index(raw[lo:hi], t)
			return WorkflowTextSpan{offset, offset + len(t), t}
		}
		span := sourceSpan(0, len(raw))
		if span.Text == "" {
			continue
		}
		inputBlock = suppliedInputKind(span.Text, inputBlock)
		if inputBlock != "" {
			inputKinds = append(inputKinds, inputBlock)
			// "Elm scores 9, then check the total" contains an instruction.
			// In notes, "Ada will order chairs, then confirm the booking"
			// still describes Ada. Only an explicitly independent task breaks out.
			m := requestAfterData.FindStringSubmatchIndex(raw)
			if m == nil || (inputBlock == "notes" && strings.HasSuffix(strings.ToLower(raw[m[2]:m[3]]), "then")) {
				in.inputs = append(in.inputs, span)
				continue
			}
			in.inputs = append(in.inputs, sourceSpan(0, m[0]))
			raw, from = raw[m[2]:], from+m[2]
			span = sourceSpan(0, len(raw))
			inputBlock = ""
		}
		if targets := placementTargets(span.Text, in.clauses); len(targets) > 0 {
			for _, i := range targets {
				in.clauses[i].limits = append(in.clauses[i].limits, span)
			}
			continue
		}
		if (scopeOnly.MatchString(span.Text) || replyFormat.MatchString(span.Text)) && (len(in.clauses) > 0 || boundary[1] < len(prompt)) {
			in.limits = append(in.limits, span)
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
			in.limits = append(in.limits, sourceSpan(left, end))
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
			in.clauses = append(in.clauses, intentClause{text: text, span: span})
		}
		if absentInput.MatchString(raw) && intakeRequest.MatchString(prompt) {
			in.missing = strings.TrimSpace(raw)
		}
	}
	// Match supplied data to the action naming it, including when the data
	// precedes the request. Unlabelled output scope and search terms stay clean.
	for j, data := range in.inputs {
		best, distance, named := -1, len(prompt)+1, false
		for i, c := range in.clauses {
			match := len(sharedTerms([]string{inputKinds[j]}, c.text)) > 0
			gap := max(c.span.Start-data.End, data.Start-c.span.End, 0)
			if (match && !named) || (match == named && gap < distance) {
				best, distance, named = i, gap, match
			}
		}
		if best >= 0 {
			in.clauses[best].inputs = append(in.clauses[best].inputs, data)
		}
	}
	return in
}

func attachIntent(result []WorkflowRequirement, in taskIntent) {
	for _, clause := range in.clauses {
		for i := range result {
			if strings.Contains(result[i].Text, clause.text) {
				result[i].Sources = mergeIntentSpans(result[i].Sources, []WorkflowTextSpan{clause.span})
				result[i].Limits = mergeIntentSpans(result[i].Limits, clause.limits)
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
	// Attach supplied data after positional limit binding. A note following
	// two tasks must not move a following prohibition to the first task.
	for _, clause := range in.clauses {
		for i := range result {
			if slices.Contains(result[i].Sources, clause.span) {
				result[i].Sources = mergeIntentSpans(result[i].Sources, clause.inputs)
			}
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
	in := splitTaskIntent(prompt)
	natural := requirementsFromIntent(prompt, in)
	if len(in.inputs) == 0 && !slices.ContainsFunc(natural, func(r WorkflowRequirement) bool { return r.NeedsInput != "" || len(r.Limits) > 0 }) {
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
		if score > 0 {
			for _, span := range in.inputs {
				if slices.Contains(c.Sources, span) {
					r.Sources = mergeIntentSpans(r.Sources, []WorkflowTextSpan{span})
				}
			}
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
