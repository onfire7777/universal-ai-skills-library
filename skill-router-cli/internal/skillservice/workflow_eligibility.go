package skillservice

import (
	"fmt"
	"os"
	"regexp"
	"slices"
	"strings"
)

// Canonical names always win over a sibling bundle's alias. Lookup and
// eligibility use separate maps so an ineligible identity cannot resolve to
// a more convenient spelling or another publisher's implementation.
func workflowLookup(idx *WorkflowIndex) map[string]*WorkflowBundle {
	byName := map[string]*WorkflowBundle{}
	for i := range idx.Bundles {
		b := &idx.Bundles[i]
		byName[b.Skill] = b
	}
	for i := range idx.Bundles {
		b := &idx.Bundles[i]
		for _, alias := range b.Aliases {
			if _, exists := byName[alias]; !exists {
				byName[alias] = b
			}
		}
	}
	return byName
}

func workflowUnavailableReason(b *WorkflowBundle, prompt string, requirements []WorkflowRequirement) string {
	if b == nil {
		return "no local indexed bundle with this identity"
	}
	if official := b.Source.Official; official != nil && official.Delivery == "publisher-handoff" && !workflowOutOfScope(strings.ReplaceAll(b.Skill, "-", " ")+" "+b.SourceDescription+" "+b.Description) {
		host, entrypoint := official.Package, official.Entrypoint
		if official.CodexPlugin != "" && official.CodexEntrypoint != "" {
			host, entrypoint = official.CodexPlugin, official.CodexEntrypoint
		}
		return fmt.Sprintf("publisher handoff for %s through %s (%s); the local bundle is a locator", official.Publisher, host, entrypoint)
	}
	if b.AutomaticHold {
		return "the complete bundle is held from automatic use"
	}
	if !workflowBundleEligible(b) {
		return "the package metadata does not establish eligibility for automatic use"
	}
	if len(requirements) == 1 && codeSecuritySubject.MatchString(prompt) && codeArtifact.MatchString(prompt) && !sourceGroundsSecurityReview(*b) {
		return "the publisher does not describe a security review of application code"
	}
	if strings.HasPrefix(b.Skill, "skills-sh-") && !registryWorkflowMatches(prompt, requirements, b) {
		return "the cached registry source does not match this task"
	}
	return ""
}

// A hook only needs a handful of high-scoring candidates. Inspect their entire
// packages with the indexer's file and eligibility rules without rebuilding
// the index of thousands of unrelated skills for each prompt.
type routeBundleCheck struct {
	skills   map[string]manifestSkill
	paths    map[string]bool
	repo     *os.Root
	registry *os.Root
}

func newRouteBundleCheck(manifest skillManifest) *routeBundleCheck {
	check := &routeBundleCheck{skills: map[string]manifestSkill{}}
	for _, list := range [][]manifestSkill{manifest.CoreSkills, manifest.LibrarySkills} {
		for _, s := range list {
			check.skills[s.Name] = s
		}
	}
	check.repo, _ = os.OpenRoot(repoSkillsDir())
	if check.repo != nil {
		check.paths = workflowSourcePaths(check.repo.Name())
	}
	return check
}

func (c *routeBundleCheck) close() {
	if c.repo != nil {
		c.repo.Close()
	}
	if c.registry != nil {
		c.registry.Close()
	}
}

func (c *routeBundleCheck) bundle(name string) (workflowCacheEntry, error) {
	m, ok := c.skills[name]
	root, paths := c.repo, c.paths
	if !ok {
		s, found := cachedRegistrySkill(name)
		if !found {
			return workflowCacheEntry{}, fmt.Errorf("no locally indexed bundle with this identity")
		}
		if c.registry == nil {
			c.registry, _ = os.OpenRoot(skillsShRoot())
		}
		root, paths = c.registry, nil
		m = manifestSkill{Name: name, Directory: name, Description: s.Description}
	}
	if root == nil {
		return workflowCacheEntry{}, fmt.Errorf("bundle directory is unavailable")
	}
	entry, _, _, err := indexWorkflowBundle(root, m, "", workflowCacheEntry{}, paths)
	return entry, err
}

func (c *routeBundleCheck) eligible(prompt, name string, requirements []WorkflowRequirement) (workflowCacheEntry, string) {
	entry, err := c.bundle(name)
	if err != nil {
		return entry, "the complete local bundle is unavailable"
	}
	if reason := workflowUnavailableReason(&entry.Bundle, prompt, requirements); reason != "" {
		return entry, reason
	}

	if effect := requestedPDFEdit(prompt); effect != nil && !slices.ContainsFunc(entry.Bodies, effect.supports) {
		return entry, "this bundle does not document " + effect.name
	}
	return entry, ""
}

func automaticPromptAllowed(prompt string, requirements []WorkflowRequirement) bool {
	if workflowRequestHeld(prompt, requirements) {
		return false
	}
	if workflowTaskAllowed(prompt, requirements) {
		return true
	}
	idx, err := BuildWorkflowIndex()
	return err == nil && workflowIndexGroundsTask(idx, prompt, requirements)
}

// Keep diagnostics and the recommendation on the same eligibility decision.
// Check only prospective positive or review candidates. Once the explain
// window is full, unchecked rows remain catalog matches, never recommendations.
func checkedRouteCandidates(prompt string, candidates []routeCandidate, manifest skillManifest) ([]routeCandidate, string) {
	reqs := []WorkflowRequirement{{Text: prompt}}
	if len(candidates) == 0 || !slices.ContainsFunc(candidates, func(c routeCandidate) bool { return isEligibleRouteCandidate(c) || isReviewableRouteCandidate(c) }) {
		return candidates, ""
	}
	if workflowRequestHeld(prompt, reqs) {
		return nil, "This task has no eligible automatic workflow."
	}
	check := newRouteBundleCheck(manifest)
	defer check.close()
	lookup := map[string]*WorkflowBundle{}
	for name := range check.skills {
		lookup[name] = &WorkflowBundle{Skill: name}
	}
	for _, list := range [][]manifestSkill{manifest.CoreSkills, manifest.LibrarySkills} {
		for _, skill := range list {
			for _, a := range skill.Aliases {
				if lookup[a] == nil {
					lookup[a] = lookup[skill.Name]
				}
			}
		}
	}
	for _, match := range namedHostSurface.FindAllStringSubmatch(prompt, -1) {
		b := lookup[strings.ToLower(match[1])]
		if b != nil {
			entry, err := check.bundle(b.Skill)
			if err == nil {
				b.Source = entry.Bundle.Source
			}
		}
	}
	named := requestedSkills(reqs[0], lookup)
	if len(named) == 1 && lookup[strings.ToLower(named[0])] != nil {
		b := lookup[strings.ToLower(named[0])]
		_, reason := check.eligible(prompt, b.Skill, reqs)
		if reason != "" {
			return nil, b.Skill + ": " + reason
		}
		if !automaticPromptAllowed(prompt, reqs) {
			return nil, b.Skill + ": the task is outside automatic workflow scope"
		}
		// A single explicitly invoked, eligible publisher is the recommendation.
		// A similarly named registry skill cannot acquire that identity by score.
		for _, candidate := range candidates {
			if candidate.name == b.Skill && isEligibleRouteCandidate(candidate) {
				return []routeCandidate{candidate}, ""
			}
		}
	}
	if !automaticPromptAllowed(prompt, reqs) {
		return nil, "This task has no eligible automatic workflow."
	}
	out := make([]routeCandidate, 0, len(candidates))
	firstReason := ""
	eligibleCount := 0
	strongest, _, hasStrongest := chooseRouteCandidate(candidates)
	replacingHeld := false
	for _, c := range candidates {
		if isEligibleRouteCandidate(c) || isReviewableRouteCandidate(c) {
			if eligibleCount >= 8 {
				continue
			}
			entry, reason := check.eligible(prompt, c.name, reqs)
			if reason != "" {
				if hasStrongest && c.name == strongest.name {
					replacingHeld = true
				}
				if firstReason == "" {
					firstReason = c.name + ": " + reason
				}
				continue
			}
			if replacingHeld && !equivalentRouteOperation(prompt, entry) {
				continue
			}
			if isEligibleRouteCandidate(c) {
				eligibleCount++
			}
		}
		out = append(out, c)
	}
	return out, firstReason
}

// If the leading source is held, a shared keyword cannot establish that the
// next source performs the same operation. Require independent method evidence
// before recommending a fallback. Workflow search remains available for
// investigating cases beyond these directly checkable operations.
var directReviewArtifact = regexp.MustCompile(`(?i)\b(?:pull requests?|PR|diff)\b`)
var reviewScope = regexp.MustCompile(`(?i)\breview(?:ing|s)? (?:a |the )?pull requests?\b`)
var reviewMethod = regexp.MustCompile(`(?i)\b(?:logic correctness|edge cases handled|tests cover edge cases)\b`)
var delegateReview = regexp.MustCompile(`(?i)\b(?:delegat(?:e|ing)|dispatch|request a review|separate reviewer)\b`)

func equivalentRouteOperation(prompt string, entry workflowCacheEntry) bool {
	if effect := requestedPDFEdit(prompt); effect != nil {
		return slices.ContainsFunc(entry.Bodies, effect.supports)
	}
	if directReviewArtifact.MatchString(prompt) && !delegateReview.MatchString(prompt) && reviewScope.MatchString(entry.Bundle.SourceDescription) && !delegateReview.MatchString(entry.Bundle.SourceDescription) {
		return slices.ContainsFunc(entry.Bodies, reviewMethod.MatchString)
	}
	return false
}

// A publisher product specified as the host of an artifact is a real
// constraint, even when the request does not spell it as a skill invocation.
var namedHostSurface = regexp.MustCompile(`(?i)\b(?:in|on|with)\s+(?:the\s+|a\s+)?([a-z0-9][a-z0-9-]+)\s+(?:canvas|plugin|workspace|app)\b`)

func publisherSurfaceNames(text string, lookup map[string]*WorkflowBundle) []string {
	var names []string
	for _, match := range namedHostSurface.FindAllStringSubmatch(text, -1) {
		b := lookup[strings.ToLower(match[1])]
		if b != nil && b.Source.Official != nil && !slices.Contains(names, b.Skill) {
			names = append(names, b.Skill)
		}
	}
	return names
}

// General writing guidance can share the words "anti-pattern" and "review"
// with a code-audit request. Require both the requested subject and artifact
// in the publisher's declarations before offering a source in this scope.
var codeSecuritySubject = regexp.MustCompile(`(?i)\bsecurity (?:anti[- ]patterns?|code (?:review|audit)|patterns?)\b`)
var codeArtifact = regexp.MustCompile(`(?i)\b(?:code|source files?|implementation)\b`)

func sourceGroundsSecurityReview(b WorkflowBundle) bool {
	desc := b.SourceDescription
	return strings.Contains(strings.ToLower(desc), "security") && codeArtifact.MatchString(desc)
}
