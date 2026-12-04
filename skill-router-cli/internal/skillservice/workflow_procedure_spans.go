package skillservice

import (
	"path"
	"regexp"
	"strings"
)

// Each span indexes explicitly labeled content within the enclosing element's
// file and section digest. The excerpt introduces the span without copying its
// complete source. Lines are one-based and inclusive, like WorkflowElement.
type WorkflowProcedureSpan struct {
	Role      string `json:"role"`
	StartLine int    `json:"startLine"`
	EndLine   int    `json:"endLine"`
	Excerpt   string `json:"excerpt"`
}

func authoredProcedureRole(label string) string {
	switch strings.ToLower(strings.TrimSpace(strings.Trim(strings.TrimSpace(label), "*_"))) {
	case "input", "inputs", "required input", "required inputs", "input contract":
		return "input"
	case "action", "actions", "step", "steps", "workflow", "procedure":
		return "action"
	case "output", "outputs", "produces", "expected result", "expected output", "deliverable", "deliverables", "output contract":
		return "output"
	case "prerequisite", "prerequisites", "precondition", "preconditions", "requires":
		return "prerequisite"
	case "verify", "verification", "validation", "check", "checks", "acceptance criteria", "verification checklist":
		return "verification"
	}
	return ""
}

var numberedProcedureStep = regexp.MustCompile(`(?i)^step\s+[0-9]+(?:$|[.:) \t-])`)

func authoredHeadingRole(title string) string {
	if numberedProcedureStep.MatchString(title) {
		return "action"
	}
	return authoredProcedureRole(title)
}

func authoredProcedureSpans(e WorkflowElement, body string) []WorkflowProcedureSpan {
	ext := strings.ToLower(path.Ext(e.File))
	if e.Binary || (ext != ".md" && ext != ".markdown" && ext != ".txt") {
		return nil
	}
	defaultRole := ""
	skip := 0
	switch e.Origins.Title {
	case "heading":
		defaultRole = authoredHeadingRole(e.Title)
		skip = 1
	case "setext heading":
		defaultRole = authoredHeadingRole(e.Title)
		skip = 2
	}
	if e.StartLine == 1 && e.Origins.Title == "filename" && strings.HasPrefix(body, "---\n") {
		return nil
	} // metadata-only entrypoint
	if defaultRole == "" && !strings.Contains(body, ":") {
		return nil
	}
	var spans []WorkflowProcedureSpan
	pending, fence, previousRole := "", "", ""

	offset := -1
	for raw := range strings.SplitSeq(body, "\n") {
		offset++
		if offset < skip {
			continue
		}
		text := strings.TrimSpace(raw)
		if text == "" {
			continue
		}
		// Fenced examples may contain labels that look like authored facts.
		// Preserve code under an explicit heading, without reinterpreting it.
		if strings.HasPrefix(text, "```") || strings.HasPrefix(text, "~~~") {
			marker := text[:len(text)-len(strings.TrimLeft(text, string(text[0])))]
			if fence == "" {
				pending = ""
				fence = marker
				continue
			}
			if strings.HasPrefix(marker, fence) && strings.TrimSpace(text[len(marker):]) == "" {
				fence = ""
				continue
			}
		}
		role := defaultRole
		excerpt := text
		if fence == "" {
			content := text
			bulleted := strings.HasPrefix(content, "- ") || strings.HasPrefix(content, "* ") || strings.HasPrefix(content, "+ ")
			if bulleted {
				content = strings.TrimSpace(content[2:])
			}
			key, value, label := strings.Cut(content, ":")
			if explicit := authoredProcedureRole(key); label && explicit != "" {
				value = strings.TrimSpace(strings.TrimLeft(value, "*_ "))
				if value == "" {
					pending = explicit
					continue
				}
				role, excerpt, pending = explicit, value, ""
			} else if pending != "" && bulleted {
				role, excerpt = pending, content
			} else {
				pending = ""
			}
		}
		if role == "" {
			previousRole = ""
			continue
		}
		line := e.StartLine + offset
		if n := len(spans); n > 0 && previousRole == role {
			spans[n-1].EndLine = line
		} else {
			spans = append(spans, WorkflowProcedureSpan{Role: role, StartLine: line, EndLine: line, Excerpt: workflowExcerpt(excerpt, 96)})
		}
		previousRole = role
	}
	return spans
}
