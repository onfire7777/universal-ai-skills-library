package skillservice

import (
	"regexp"
	"slices"
	"strings"
)

// A host can summarize a requirement as a platform facet ("Gleam") while
// the user asked for a portable method or a comparison across a boundary.
// Keep the facet witnesses and add concrete sections for the missing method.
// Neither registry membership nor installation popularity is evidence.
type stageProcedure struct {
	task, stage, topic, section *regexp.Regexp
	query, reason               string
}

func procedure(task, stage, topic, section, query, reason string) stageProcedure {
	re := func(expr string) *regexp.Regexp { return regexp.MustCompile("(?is)" + expr) }
	return stageProcedure{re(task), re(stage), re(topic), re(section), query, reason}
}

var stageProcedures = []stageProcedure{
	procedure(`caption|subtitle|\bSRT\b`, `(?:display|render|overlay|show).{0,100}(?:sync|timing|timecode|timestamp)|(?:sync|timed).{0,80}(?:caption|cue|subtitle)`, `caption|subtitle|remotion`, `(?:startMs|startTime|timestamp).{0,120}(?:fps|frameRate).{0,600}durationInFrames`, "captions rendering sequences start frame duration page timing timestamps fps", "Converts caption timestamps into the start frame and display duration"),
	procedure(`failing test|test.{0,35}fails|red[-– ]green|test.first|before.and.after test`, `regression|fail|verify.{0,30}(red|test|before)|red[-– ]green|test.{0,30}implementation|test.first`, `test.driven|regression.test`, `fail(?:s|ure).{0,180}(?:expected|right reason).{0,200}(?:missing|wrong reason|typo)`, "verify red watch it fail expected failure missing feature", "Checks that the regression fails for the intended reason"),
	procedure(`\bgleam\b.*let assert|let assert.*\bgleam\b`, `paired test|test.{0,30}implementation|worked example|red[-– ]green`, `gleam`, `let assert (?:Ok|Error)\([^)]*\)\s*=`, "Gleam let assert Ok Result testing examples", "Shows the Gleam Result assertion used in the paired test"),
	procedure(`\bpython\b.*(?:pattern|match.case)|(?:pattern|match.case).*\bpython\b`, `side.by.side|compar|equivalen|match.case|guarded pattern|translat`, `python`, `(?m)^\s*case\s+[^:\n]+\s+if\s+[^:\n]+:`, "Python match case guarded pattern", "Provides executable Python guarded-pattern syntax"),
	procedure(`(?:pydantic|fastapi).*(?:json|schema|response model)|(?:json|schema|response model).*(?:pydantic|fastapi)`, `(?:compar|contract|pair|validat|check|verif).{0,100}(?:contract|decoder|client|field|missing|invalid|typed|response|shared (?:json|examples)|both implementations)|(?:missing|wrongly typed).{0,60}(?:field|id|name)`, `pydantic|fastapi`, `class\s+\w+\([^)]*(?:BaseModel|Base)\):.{0,900}(?:\| None|Optional\[).{0,35}= None`, "Pydantic schemas required and optional response fields", "Shows how the server declares required and optional fields"),
	procedure(`\bgleam\b.*(?:json|decod)|(?:json|decod).*\bgleam\b`, `(?:compar|contract|pair|validat|check|verif).{0,100}(?:contract|decoder|client|field|missing|invalid|typed|response|shared (?:json|examples)|both implementations)|(?:missing|wrongly typed).{0,60}(?:field|id|name)`, `gleam`, `decode\.field\([^\n]+decode\.int\).{0,600}decode\.optional_field\(`, "Gleam decode field optional_field decoding JSON", "Shows how the client decodes required and optional fields"),
	procedure(`devtools|network waterfall|requests overlap`, `waterfall|overlap|network.{0,30}(?:requests|timing|panel)|request timing`, `devtools|browser.network`, `list_network_requests.{0,160}get_network_request`, "Chrome DevTools debugging inspection network requests", "Provides request-level browser inspection"),
	procedure(`devtools|performance recording|performance trace`, `performance recording|profiling|performance trace|late request|slow render|lcp`, `devtools|browser.performance`, `performance_start_trace.{0,450}performance_analyze_insight`, "Chrome DevTools performance profiling recording analyze insight", "Provides a concrete browser trace and insight procedure"),
}

func addStageProcedures(idx *WorkflowIndex, prompt string, r WorkflowRequirement, methods []WorkflowContribution, lookup map[string]*WorkflowBundle, eligible map[string]bool) []WorkflowContribution {
	if r.Selection == "explicit" || len(r.Elements) > 0 || len(r.Skills) > 0 || len(methods) == 0 || (r.Kind == "verification" && slices.ContainsFunc(methods, func(c WorkflowContribution) bool { return c.Requested })) {
		return methods
	}
	scope := r.Text
	for _, c := range r.Checks {
		scope += " " + c.Text
	}
	for _, f := range r.Facets {
		if f.Kind != "exclude" {
			scope += " " + strings.Join(f.AnyOf, " ")
		}
	}
	matchers := compileFacetMatchers(r.Facets)
	for _, p := range stageProcedures {
		if !p.task.MatchString(prompt) || !p.stage.MatchString(scope) {
			continue
		}
		covered := slices.ContainsFunc(methods, func(c WorkflowContribution) bool {
			return p.topic.MatchString(c.Skill+" "+lookup[c.Skill].Description) && slices.ContainsFunc(c.Elements, func(e WorkflowElement) bool { return p.section.MatchString(idx.sourceText(e)) })
		})
		if covered {
			continue
		}
		// Prefer a section of an already selected bundle, then the local copy of
		// an equivalent method. Ranking within each group uses the source index.
		bestPriority := 4
		var best WorkflowElement
		for _, h := range idx.Search(p.query, "", 0) {
			e := h.Element
			b := lookup[e.Skill]
			if b == nil || !eligible[e.Skill] || !p.topic.MatchString(b.Skill+" "+b.Description) || !p.section.MatchString(h.body) {
				continue
			}
			if _, excluded := sourceFacets(matchers, e, h.body, h.vocabulary); excluded != "" {
				continue
			}
			priority := 1
			if strings.HasPrefix(e.Skill, "skills-sh-") {
				priority = 2
			}
			if slices.ContainsFunc(methods, func(c WorkflowContribution) bool { return c.Skill == e.Skill }) {
				priority = 0
			}
			if priority < bestPriority {
				best = e
				bestPriority = priority
			}
			if priority == 0 {
				break
			}
		}
		if best.Skill == "" {
			continue
		}
		i := slices.IndexFunc(methods, func(c WorkflowContribution) bool { return c.Skill == best.Skill })
		if i < 0 {
			methods = append(methods, WorkflowContribution{Skill: best.Skill, Elements: []WorkflowElement{best}, Method: best.Title, Reason: p.reason})
		} else {
			methods[i].Elements = append(methods[i].Elements, best)
		}
	}
	return methods
}
