package skillservice

import (
	"regexp"
	"slices"
	"strings"
)

type WorkflowActionSource struct {
	Contribution string `json:"contribution"`
	File         string `json:"file"`
	Line         int    `json:"line"`
}
type WorkflowCheckAction struct {
	Check   string                 `json:"check"`
	Sources []WorkflowActionSource `json:"sources"`
}

var checklistItem = regexp.MustCompile(`^\s*[-*]\s+\[[ xX]\]\s+(.+)$`)
var focusTraversal = regexp.MustCompile(`(?i)\b(?:tab(?:bing)? through|(?:logical )?(?:tab|focus) order)\b`)
var trapCheck = regexp.MustCompile(`(?i)\b(?:no (?:keyboard |focus )?traps?|keyboard traps?|tab into and out)\b`)
var activationCheck = regexp.MustCompile(`(?i)\b(?:enter\s*[/+]\s*space|(?:enter|return) (?:or|and) space)\b`)
var keyboardCheckSubject = regexp.MustCompile(`(?i)\b(?:keyboard|focus(?:able|ed|ing)?|tab(?:bing)?|enter|spacebar|arrow keys?)\b`)
var broaderAccessCheck = regexp.MustCompile(`(?i)\b(?:WCAG|accessibility audit|screen readers?|zoom|contrast|reduced motion|touch targets?|all accessibility)\b`)
var keyboardClauseSeparator = regexp.MustCompile(`\s*[;,—]\s*`)

// Only consolidate matching observable checks on the same stage. Preserve
// the complete original lines and a distinct action for each extra check or
// explicitly independent pass. Unrecognized instructions retain their words.
func stageCheckActions(idx *WorkflowIndex, s WorkflowStage) []WorkflowCheckAction {
	if s.Requirement.Kind != "verification" {
		return nil
	}
	keyboard := keyboardWords.MatchString(s.Requirement.Text)
	keyboardOnly := keyboard && !broaderAccessCheck.MatchString(s.Requirement.Text)
	where := map[string]int{}
	var actions []WorkflowCheckAction
	for _, c := range s.Contributions {
		if c.Status == "blocked" {
			continue
		}
		for _, e := range c.Elements {
			if e.Binary {
				continue
			}
			for n, line := range strings.Split(idx.sourceText(e), "\n") {
				item := checklistItem.FindStringSubmatch(line)
				if item == nil {
					continue
				}
				if keyboardOnly && !keyboardCheckSubject.MatchString(item[1]) {
					continue
				}
				parts := []string{item[1]}
				if keyboard && (focusTraversal.MatchString(item[1]) || trapCheck.MatchString(item[1]) || activationCheck.MatchString(item[1])) {
					parts = keyboardClauseSeparator.Split(item[1], -1)
				}
				for _, part := range parts {
					label := strings.TrimSpace(strings.ReplaceAll(part, "**", ""))
					if label == "" {
						continue
					}
					if keyboard {
						switch {
						case focusTraversal.MatchString(label) || strings.EqualFold(label, "logical order") && focusTraversal.MatchString(item[1]):
							label = "Traverse the controls in focus order"
						case trapCheck.MatchString(label):
							label = "Check for keyboard traps"
						case activationCheck.MatchString(label):
							label = "Activate controls with Enter or Space"
						}
					}
					key := strings.ToLower(strings.Join(strings.Fields(label), " "))
					if c.Requested || strings.Contains(strings.ToLower(s.Requirement.Text), "independent") {
						key = c.ID + "\x00" + key
					}
					i, exists := where[key]
					if !exists {
						i = len(actions)
						where[key] = i
						actions = append(actions, WorkflowCheckAction{Check: label})
					}
					source := WorkflowActionSource{c.ID, e.File, e.StartLine + n}
					if !slices.Contains(actions[i].Sources, source) {
						actions[i].Sources = append(actions[i].Sources, source)
					}
				}
			}
		}
	}
	return actions
}
