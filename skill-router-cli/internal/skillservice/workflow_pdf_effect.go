package skillservice

import (
	"regexp"
	"slices"
	"strings"
)

var invocationOnly = regexp.MustCompile("(?i)^\\s*(?:(?:use|using|apply|invoke|load|run)\\s+(?:the\\s+)?)?[$`]?[-a-z0-9]+[`]?(?:\\s+skill)?[.!]?\\s*$")

type pdfEdit struct {
	name   string
	method *regexp.Regexp
}

var (
	pdfObject    = regexp.MustCompile(`(?i)\bpdf\b`)
	rotateAction = regexp.MustCompile(`(?i)\brotat(?:e|ing|ion)\b`)
	rotatePDF    = pdfEdit{"rotation of a selected PDF page", regexp.MustCompile(`(?im)(?:\bqpdf\b[^\n]*--rotate=[+-]?\d+:\S+|(?:pages?\s*\[[^\]]+\]|\bpage)\s*\.\s*(?:rotate|set_rotation)\s*\(\s*[^)]+\))`)}
)

var completePDF = regexp.MustCompile(`(?i)\b(?:clone_document_from_reader|clone_from|for\s+\w+\s+in\s+reader\.pages)\b`)
var pdfLibrary = regexp.MustCompile(`(?i)\b(?:pdfreader|pdfwriter|pdfplumber|pypdf|pymupdf|fitz)\b|\.pdf\b`)
var (
	pdfTextRequest = regexp.MustCompile(`(?i)\b(?:extract|export|read)\b[^.!?]{0,100}\b(?:text|pages?)\b`)
	pageRange      = regexp.MustCompile(`(?i)\bpages?\s+\d+\s*(?:[-–—]|to|through)\s*\d+|\bpage range\b`)
	pdfRangeText   = pdfEdit{"plain-text extraction from a specified PDF page range", regexp.MustCompile(`(?im)(?:\bpdftotext\b[^\n]*(?:-f\s+[^\s]+[^\n]*-l\s+[^\s]+|-l\s+[^\s]+[^\n]*-f\s+[^\s]+)|\bpages?\s*\[[^\]\n]+:[^\]\n]*\][^;]{0,350}\.extract_text\s*\()`)}
)

func requestedPDFEdit(text string) *pdfEdit {
	// Qualify each positive action separately. A constraint about PDF rotation
	// must never turn a metadata read into a page-edit request.
	for _, clause := range splitTaskIntent(text).clauses {
		action := clause.text
		if !pdfObject.MatchString(action) {
			continue
		}
		if pdfTextRequest.MatchString(action) && pageRange.MatchString(action) {
			return &pdfRangeText
		}
		if rotateAction.MatchString(action) && strings.Contains(strings.ToLower(action), "page") {
			return &rotatePDF
		}
	}
	return nil
}

func (edit *pdfEdit) supports(body string) bool {
	for _, loc := range edit.method.FindAllStringIndex(body, -1) {
		if sourceNegation.MatchString(body[max(0, loc[0]-100):loc[0]]) {
			continue
		}
		op := strings.ToLower(body[loc[0]:loc[1]])
		if strings.HasPrefix(op, "qpdf") || strings.HasPrefix(op, "pdftotext") {
			return true
		}
		// With a PDF writer, preserving the remaining pages requires copying
		// the entire input. A one-page writer or a CSS page object cannot do it.
		if pdfLibrary.MatchString(body) && (edit != &rotatePDF || completePDF.MatchString(body)) {
			return true
		}
	}
	return false
}

func groundPDFEdit(idx *WorkflowIndex, r WorkflowRequirement, methods []WorkflowContribution, eligible map[string]bool, names []string, lookup map[string]*WorkflowBundle) ([]WorkflowContribution, string) {
	effect := requestedPDFEdit(r.Text)
	if effect == nil {
		return methods, ""
	}
	covered := false
	pinned := len(r.Elements) > 0
	var out []WorkflowContribution
	for _, c := range methods {
		var kept []WorkflowElement
		for _, e := range c.Elements {
			if effect.supports(idx.sourceText(e)) {
				covered = true
				kept = append(kept, e)
			}
		}
		if len(kept) > 0 {
			if !pinned {
				c.Elements = kept
				c.Method = kept[0].Title
			}
			out = append(out, c)
		} else if c.Requested {
			out = append(out, c)
		}
	}
	if !covered && !pinned {
		matchers := compileFacetMatchers(r.Facets)
		for _, h := range idx.Search(r.Text, "", 0) {
			e := h.Element
			b := lookup[e.Skill]
			if b == nil || !eligible[e.Skill] || !applicableElement(e, r) || !effect.supports(h.body) {
				continue
			}
			if len(names) > 0 && !slices.ContainsFunc(names, func(n string) bool { return lookup[strings.ToLower(n)] == b }) {
				continue
			}
			if _, excluded := sourceFacets(matchers, e, h.body, h.vocabulary); excluded != "" {
				continue
			}
			i := slices.IndexFunc(out, func(c WorkflowContribution) bool { return c.Skill == b.Skill })
			if i >= 0 {
				out[i].Elements = append(out[i].Elements, e)
			} else {
				out = append(out, WorkflowContribution{Skill: b.Skill, Reason: "Source documents the requested PDF page operation", Method: e.Title, Elements: []WorkflowElement{e}})
			}
			covered = true
			break
		}
	}
	if !covered {
		return out, "No eligible source documents " + effect.name + "."
	}
	return out, ""
}

var saveCopy = regexp.MustCompile(`(?i)^(?:save|write|export)\b[^.!?]{0,100}\b(?:copy|original order)\b`)

// Saving the edited PDF consumes the edit stage's artifact. A document
// generator cannot provide that artifact when the actual edit is unresolved.
func pendingPDFCopy(r WorkflowRequirement, states map[string]WorkflowStage) bool {
	if !saveCopy.MatchString(r.Text) {
		return false
	}
	for _, prerequisite := range r.DependsOn {
		stage := states[prerequisite]
		if requestedPDFEdit(stage.Requirement.Text) != nil && len(stage.Gaps) > 0 && len(stage.Contributions) == 0 {
			return true
		}
	}
	return false
}
