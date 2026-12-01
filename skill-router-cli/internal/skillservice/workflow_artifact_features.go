package skillservice

import (
	"path"
	"regexp"
	"slices"
	"strings"
)

// An artifact can retain its ordinary noun in a later clause ("render the report")
// while losing its producer's more specific format ("the Word report"). Only
// carry context across an actual dependency with a matching definite reference.
var definiteArtifact = regexp.MustCompile(`(?i)\b(?:the|that|this|its|their)\s+(?:(?:finished|resulting|generated|final|exported|completed)\s+)?(report|document|deck|presentation|spreadsheet|workbook|handbook|invoice|transcript|image|diagram|video|audio|table|chart|file)\b`)

func inheritsArtifactContext(previous, current string) bool {
	named := workflowContext(current)
	if named == "" {
		return true
	}
	match := definiteArtifact.FindStringSubmatch(current)
	return len(match) > 0 && strings.EqualFold(named, match[1]) && slices.ContainsFunc(strings.Split(previous, ", "), func(word string) bool { return strings.EqualFold(word, match[1]) })
}

// A readout of the preceding analysis consumes its checked findings. Preserve
// that verification as a dependency even when the readout introduces a new
// medium for delivery.
var analysisReadout = regexp.MustCompile(`(?i)\b(?:readout|summary of (?:the |these |those |our )?(?:findings|results|themes)|(?:findings|results) (?:brief|presentation|report))\b`)
var checkedFindings = regexp.MustCompile(`(?i)\b(?:findings?|themes?|evidence|results?|hypotheses|conclusions?)\b`)

var inlineField = regexp.MustCompile("\x60([^\x60\n]{2,120})\x60")
var structuredField = regexp.MustCompile(`[[:lower:]][[:upper:]]|[[:alnum:]][./_:][[:alnum:]]`)
var fieldQualifier = regexp.MustCompile(`(?i)\b(?:with|including|containing|featuring|include|attach|add|provide|embed)\s+([^,.;()]+)`)
var fieldClauseEnd = regexp.MustCompile(`(?i)\s+(?:for|from|using|to|about|while|in|during)\s+`)
var markupField = regexp.MustCompile(`(?:<[a-z]+ [^<>]{0,90}(?:class|name|id)="[^"]+"|[.][a-z][a-z0-9_-]{2,} (?:class|selector|field))`)
var declaredExtension = regexp.MustCompile(`^[a-z][a-z0-9]{1,8}$`)
var explicitMedium = regexp.MustCompile(`(?i)\b(?:HTML|PDF|DOCX|PPTX|XLSX|SVG|PNG|JPEG|ODT|ODS|ODP|Keynote|PowerPoint|Excel|Word|Google Slides|Google Docs|Google Sheets)\b`)

// A format's author may describe its editable parts as a field, package path
// or API next to a plain-language explanation. Match the request against that
// same line. A catalog description alone cannot establish a usable procedure.
func artifactLineSupport(line string, declared map[string]bool, terms []procedureWord, named bool) bool {
	if len(line) > 8192 || negativeApplicability.MatchString(line) || sourceNegation.MatchString(line) {
		return false
	}
	var fieldWords string
	for _, f := range inlineField.FindAllStringSubmatch(line, -1) {
		if structuredField.MatchString(f[1]) || markupField.MatchString(f[1]) {
			fieldWords += procedureVocabulary(f[1])
		}
	}
	if fieldWords == "" && !markupField.MatchString(line) {
		return false
	}
	if slices.ContainsFunc(procedurePairs(line), func(p string) bool { return declared[p] }) {
		return true
	}
	if !named || fieldWords == "" {
		return false
	}
	vocab := procedureVocabulary(line)
	total, encoded := 0, false
	for _, w := range terms {
		key := " " + w.key + " "
		if strings.Contains(vocab, key) {
			total++
			encoded = encoded || strings.Contains(fieldWords, key)
		}
	}
	return total >= 2 && encoded
}

func recoverArtifactFeatures(idx *WorkflowIndex, r WorkflowRequirement, methods []WorkflowContribution, eligible map[string]bool) []WorkflowContribution {
	if r.Selection == "explicit" || len(r.Elements) > 0 || r.Kind != "deliverable" || slices.ContainsFunc(methods, func(c WorkflowContribution) bool { return c.Requested }) {
		return methods
	}
	query := omittedMethod.ReplaceAllString(r.Text, " ")
	qualifiers := map[string]bool{}
	for _, m := range fieldQualifier.FindAllStringSubmatch(query, -1) {
		for _, p := range procedurePairs(fieldClauseEnd.Split(m[1], 2)[0]) {
			qualifiers[p] = true
		}
	}
	terms := procedureWords(idx, query)
	medium := strings.ToLower(explicitMedium.FindString(query))
	for i := range idx.Bundles {
		b := &idx.Bundles[i]
		if !eligible[b.Skill] {
			continue
		}
		desc := positiveDescription(b.SourceDescription)
		named := declaredExtension.MatchString(b.Skill) && strings.Contains(desc, "."+b.Skill) && (namesDeclaredFormat(query, b) || slices.Contains(workflowWords(query), b.Skill))
		declared := map[string]bool{}
		if len(qualifiers) > 0 && (medium == "" || strings.Contains(strings.ToLower(desc), medium)) {
			for _, p := range procedurePairs(desc) {
				if qualifiers[p] {
					declared[p] = true
				}
			}
		}
		if !named && (len(declared) == 0 || len(sharedTerms(methodTerms(string(directObjectiveOf(query))), desc)) == 0) || !scopedToTask(b, query) {
			continue
		}
		var elements []WorkflowElement
		for _, e := range b.Elements {
			base := path.Base(e.File)
			example := strings.HasPrefix(base, "example.") || strings.HasPrefix(base, "template.")
			if (e.File != "SKILL.md" && !(example && len(declared) > 0)) || !applicableElement(e, r) {
				continue
			}
			for line := range strings.SplitSeq(idx.sourceText(e), "\n") {
				if artifactLineSupport(line, declared, terms, named) {
					elements = append(elements, e)
					break
				}
			}
		}
		if len(elements) == 0 {
			continue
		}
		at := slices.IndexFunc(methods, func(c WorkflowContribution) bool { return c.Skill == b.Skill })
		if at >= 0 {
			addSourceElements(&methods[at], elements)
			continue
		}
		methods = append(methods, WorkflowContribution{Skill: b.Skill, Reason: "Documents a source field for the requested artifact feature", Method: elements[0].Title, Elements: elements})
	}
	return methods
}

// A native-file check needs evidence that it can operate on the declared
// document. A rendering procedure using a different declared file format may
// share all the verification verbs while consuming a different artifact.
func differentNativeFileCheck(idx *WorkflowIndex, r WorkflowRequirement, b *WorkflowBundle, c WorkflowContribution, owners []*WorkflowBundle) bool {
	if r.Kind != "verification" || len(owners) != 1 || owners[0] == b {
		return false
	}
	target := "." + strings.ToLower(owners[0].Skill)
	declared := namedFileFormat.FindAllStringSubmatch(positiveDescription(b.SourceDescription), -1)
	if len(declared) != 1 {
		return false
	}
	other := "." + strings.ToLower(declared[0][3])
	if target == other || slices.ContainsFunc(workflowWords(r.Text), func(w string) bool {
		return strings.EqualFold(w, declared[0][1]) || strings.EqualFold(w, declared[0][3])
	}) {
		return false
	}
	usesOther := false
	for _, e := range c.Elements {
		source := strings.ToLower(idx.sourceText(e))
		if strings.Contains(source, target) {
			return false
		}
		usesOther = usesOther || strings.Contains(source, other)
	}
	return usesOther
}
