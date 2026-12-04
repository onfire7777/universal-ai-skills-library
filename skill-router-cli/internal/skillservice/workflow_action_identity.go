package skillservice

import (
	"cmp"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"slices"
	"strings"
)

// Inputs are caller-observed artifact revisions. The router never reads
// arbitrary paths or interprets a locator as proof that a file was inspected.
func actionIdentity(r WorkflowRequirement, b *WorkflowBundle, m WorkflowContribution, deps []string, pass int, binding WorkflowToolReadiness) string {
	elements := make([]string, len(m.Elements))
	for i, e := range m.Elements {
		elements[i] = workflowElementAddress(e) + "@" + e.Digest + ":" + e.SectionDigest
	}
	slices.Sort(elements)
	scope := deliveryScope(m, b)
	sourceFiles := map[string]string{}
	for _, file := range scope.order {
		if entries := scope.files[file]; len(entries) > 0 {
			sourceFiles[file] = entries[0].Digest
		}
	}
	limits := make([]string, len(r.Limits))
	for i, l := range r.Limits {
		limits[i] = l.Text
	}
	slices.Sort(limits)
	// Normalize inventories and independently named checks supplied as sets.
	binding.Operations = slices.Clone(binding.Operations)
	slices.SortFunc(binding.Operations, func(a, b WorkflowToolBinding) int {
		return strings.Compare(a.Kind+"\x00"+a.Provider+"\x00"+a.Name, b.Kind+"\x00"+b.Provider+"\x00"+b.Name)
	})
	binding.RequiredFiles = slices.Clone(binding.RequiredFiles)
	slices.Sort(binding.RequiredFiles)
	checks := slices.Clone(r.Checks)
	slices.SortFunc(checks, func(a, b WorkflowCheck) int { return strings.Compare(a.ID, b.ID) })
	// Search order, nearby source spans and unrelated sibling skills do not
	// alter the action. Preserve named pass identity and actual producer IDs.
	fields := []any{r.Kind, strings.Join(strings.Fields(r.Text), " "), r.Inputs,
		r.Facets, checks, limits, r.NeedsInput, b.Skill, b.Source, sourceFiles, elements, deps, m.Requested, pass, binding}
	if len(m.ProcedureLines) > 0 {
		lines := slices.Clone(m.ProcedureLines)
		slices.SortFunc(lines, func(a, b WorkflowProcedureLines) int {
			return cmp.Or(strings.Compare(a.File, b.File), cmp.Compare(a.StartLine, b.StartLine), cmp.Compare(a.EndLine, b.EndLine), strings.Compare(a.Purpose, b.Purpose))
		})
		fields = append(fields, lines)
	}
	payload, _ := json.Marshal(fields)
	digest := sha256.Sum256(payload)
	return hex.EncodeToString(digest[:12])
}
