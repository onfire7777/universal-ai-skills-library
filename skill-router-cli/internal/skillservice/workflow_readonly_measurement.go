package skillservice

import (
	"regexp"
	"slices"
	"strings"
)

// When a selected section includes a read-only operation and a transforming
// example, retain the authoritative full section while identifying exactly
// which lines the requested operation can use.
type WorkflowProcedureLines struct {
	File      string `json:"file"`
	StartLine int    `json:"startLine"`
	EndLine   int    `json:"endLine"`
	Purpose   string `json:"purpose"`
}

var measureAudio = regexp.MustCompile(`(?i)\b(?:lufs|(?:integrated |input )?loudness)\b`)
var measureIntent = regexp.MustCompile(`(?i)\b(?:measur(?:e|ement)|analy[sz]e|inspect|report|check|read[- ]only)\b`)
var readOnlyLimit = regexp.MustCompile(`(?i)\b(?:only|just|write|writing|modif\w*|chang\w*|normali[sz]\w*|resampl\w*)\b`)
var ffmpegMeter = regexp.MustCompile(`(?i)^ffmpeg(?:\s+[^;&|]*)?\s-i\s+[^;&|]*\b(?:loudnorm|ebur128)\b[^;&|]*\s-f\s+null\s+-(?:\s+2>&1)?\s*$`)
var pythonRead = regexp.MustCompile(`\b(?:soundfile|sf)\.read\(`)
var pythonMeter = regexp.MustCompile(`\.integrated_loudness\(`)
var pythonWrite = regexp.MustCompile(`\b(?:write|save|normalize|export)\b`)

func readOnlyMeasurementSections(idx *WorkflowIndex, r WorkflowRequirement, methods []WorkflowContribution) []WorkflowContribution {
	if !measureAudio.MatchString(r.Text) || !measureIntent.MatchString(r.Text) || !slices.ContainsFunc(r.Limits, func(l WorkflowTextSpan) bool { return readOnlyLimit.MatchString(l.Text) }) {
		return methods
	}
	out := methods[:0]
	for _, c := range methods {
		var kept []WorkflowElement
		for _, e := range c.Elements {
			procedure, ok := loudnessProcedure(e, idx.sourceText(e))
			if !ok {
				continue
			}
			kept = append(kept, e)
			c.ProcedureLines = append(c.ProcedureLines, procedure)
		}
		if len(kept) == 0 {
			continue
		}
		c.Elements = kept
		c.Method = "Measure integrated input loudness using the read-only procedure lines"
		out = append(out, c)
	}
	return out
}

func loudnessProcedure(e WorkflowElement, body string) (WorkflowProcedureLines, bool) {
	// Match a complete direct command, not a shell variable assignment or
	// embedded transform pipeline whose null pass requires generated files.
	pythonStart, hasRead := -1, false
	for i, line := range strings.Split(body, "\n") {
		code := strings.TrimSpace(line)
		if strings.HasPrefix(strings.ToLower(code), "ffmpeg ") && ffmpegMeter.MatchString(code) {
			return WorkflowProcedureLines{e.File, e.StartLine + i, e.StartLine + i, "Run the null-output measurement only and read integrated input loudness."}, true
		}
		if strings.HasPrefix(code, "```") {
			pythonStart, hasRead = -1, false
			if strings.EqualFold(code, "```python") {
				pythonStart = i + 1
			}
		}
		if pythonStart >= 0 {
			if pythonWrite.MatchString(code) {
				pythonStart = -1
				continue
			}
			hasRead = hasRead || pythonRead.MatchString(code)
			if hasRead && pythonMeter.MatchString(code) {
				return WorkflowProcedureLines{e.File, e.StartLine + pythonStart, e.StartLine + i, "Read the input and obtain the integrated loudness value."}, true
			}
		}
	}
	return WorkflowProcedureLines{}, false
}
