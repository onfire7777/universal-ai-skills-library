package skillservice

import (
	"os"
	"path/filepath"
	"slices"
	"testing"
)

func TestPortabilityDoesNotRequireRepeatingPlatformInMethod(t *testing.T) {
	dir := planningFixture(t)
	// Use an arbitrary package name: selection must come from the source,
	// not a fixed ID or its installed/registry origin.
	file := filepath.Join(dir, "editor", "SKILL.md")
	body := "---\nname: editor\ndescription: Test-driven development for software.\n---\n# Test-driven development\n## Check the failure\nRun the failing test. Confirm the failure message is expected and the cause is a missing feature, not a typo.\n"
	if err := os.WriteFile(file, []byte(body), 0600); err != nil {
		t.Fatal(err)
	}
	idx, err := BuildWorkflowIndex()
	if err != nil {
		t.Fatal(err)
	}
	lookup := map[string]*WorkflowBundle{}
	eligible := map[string]bool{}
	for i := range idx.Bundles {
		b := &idx.Bundles[i]
		lookup[b.Skill] = b
		eligible[b.Skill] = !b.AutomaticHold
	}
	lookup["editor"].Description = "Test-driven development for software."
	seed := []WorkflowContribution{{Skill: "supplement", Elements: []WorkflowElement{lookup["supplement"].Elements[0]}}}
	r := WorkflowRequirement{Text: "Write a failing regression test", Facets: []WorkflowFacet{{ID: "platform", Kind: "platform", AnyOf: []string{"Rust"}}}}
	run := func(req WorkflowRequirement) []WorkflowContribution {
		return addStageProcedures(idx, "Show a failing test in Rust", req, slices.Clone(seed), lookup, eligible)
	}
	out := run(r)
	if len(out) != 2 || out[1].Skill != "editor" {
		t.Fatalf("missing evidence-backed portable method: %#v", out)
	}
	if twice := addStageProcedures(idx, "Show a failing test in Rust", r, out, lookup, eligible); len(twice) != 2 || len(twice[1].Elements) != 1 {
		t.Fatal("duplicated already grounded procedure")
	}
	r.Facets = append(r.Facets, WorkflowFacet{ID: "excluded", Kind: "exclude", AnyOf: []string{"missing feature"}})
	if len(run(r)) != 1 {
		t.Fatal("retained excluded evidence")
	}
	r.Facets = nil
	r.Text = "Implement the parser"
	if len(run(r)) != 1 {
		t.Fatal("carried test method into unrelated implementation")
	}
	r.Text = "Write a failing regression test"
	r.Selection = "explicit"
	if len(run(r)) != 1 {
		t.Fatal("expanded explicit selection")
	}
	r.Selection = ""
	eligible["editor"] = false
	if len(run(r)) != 1 {
		t.Fatal("selected ineligible source")
	}
}
