package skillservice

import (
	"fmt"
	"strings"
)

type WorkflowSearchRequest struct {
	Facets []WorkflowFacet `json:"facets,omitempty"`
	Prompt string          `json:"prompt"`
	Query  string          `json:"query"`
	Skill  string          `json:"skill,omitempty"`
	Offset int             `json:"offset,omitempty"`
	Limit  int             `json:"limit,omitempty"`
}

type WorkflowSearchResult struct {
	Hits   []WorkflowHit `json:"hits"`
	Total  int           `json:"total"`
	Offset int           `json:"offset"`
	Limit  int           `json:"limit"`
	Reason string        `json:"reason,omitempty"`
}

// SearchWorkflowElements lets a host inspect other applicable techniques before
// refining its requirements. Search results carry evidence locations and metadata.
// The same task and package eligibility rules apply to named and unscoped search.
func SearchWorkflowElements(req WorkflowSearchRequest) (WorkflowSearchResult, error) {
	out := WorkflowSearchResult{Hits: []WorkflowHit{}, Offset: req.Offset, Limit: req.Limit}
	if strings.TrimSpace(req.Prompt) == "" || strings.TrimSpace(req.Query) == "" {
		return out, fmt.Errorf("prompt and search query are required")
	}
	if req.Offset < 0 || req.Limit < 0 || req.Limit > 100 {
		return out, fmt.Errorf("offset must be nonnegative and limit must be from 0 to 100")
	}
	if out.Limit == 0 {
		out.Limit = 10
	}
	if err := validateWorkflowFacets(req.Facets); err != nil {
		return out, err
	}
	matchers := compileFacetMatchers(req.Facets)
	nPositive := 0
	for _, m := range matchers {
		if m.facet.Kind != "exclude" {
			nPositive++
		}
	}
	r := WorkflowRequirement{Text: req.Query, Skills: []string{req.Skill}, Facets: req.Facets}
	if workflowRequestHeld(req.Prompt, []WorkflowRequirement{r}) {
		out.Reason = "This task has no eligible automatic workflow."
		return out, nil
	}
	idx, err := BuildWorkflowIndex()
	if err != nil {
		return out, err
	}

	allowed := map[string]bool{}
	canonical := ""
	skill := strings.ToLower(strings.TrimSpace(req.Skill))
	if skill != "" {
		b := workflowLookup(idx)[skill]
		if reason := workflowUnavailableReason(b, req.Prompt, []WorkflowRequirement{r}); reason != "" {
			out.Reason = "The requested skill is unavailable for this task: " + reason + "."
			return out, nil
		}
		canonical = b.Skill
	}
	if !workflowTaskAllowed(req.Prompt, []WorkflowRequirement{r}) && !workflowIndexGroundsTask(idx, req.Prompt, []WorkflowRequirement{r}) {
		out.Reason = "No eligible source grounds this task."
		return out, nil
	}
	for i := range idx.Bundles {
		b := &idx.Bundles[i]
		allowed[b.Skill] = workflowUnavailableReason(b, req.Prompt, []WorkflowRequirement{r}) == ""
	}
	effect := requestedPDFEdit(req.Query)
	for _, hit := range idx.Search(facetQuery(req.Query, req.Facets), canonical, 0) {
		e := hit.Element
		if !allowed[e.Skill] || !usefulElement(e) || effect != nil && !effect.supports(hit.body) {
			continue
		}
		visible := strings.Join([]string{e.File, e.Title, e.Role, e.Purpose, e.AppliesWhen, strings.Join(e.Context, " "), strings.Join(e.Requires, " "), strings.Join(e.Produces, " "), strings.Join(e.References, " ")}, " ")
		if workflowOutOfScope(strings.ReplaceAll(visible, "-", " ")) {
			continue
		}
		if len(matchers) > 0 {
			matches, excluded := sourceFacets(matchers, e, hit.body, hit.vocabulary)
			if excluded != "" || len(matches) < nPositive {
				continue
			}
			hit.FacetMatches = matches
		}
		if out.Total >= out.Offset && len(out.Hits) < out.Limit {
			out.Hits = append(out.Hits, hit)
		}
		out.Total++
	}
	if effect != nil && out.Total == 0 {
		out.Reason = "No eligible source documents " + effect.name + "."
	} else if len(matchers) > 0 && out.Total == 0 {
		out.Reason = "No eligible source section satisfies the requested facets."
	}
	return out, nil
}
