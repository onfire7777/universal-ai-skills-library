package skillservice

import "testing"

func TestAdapterQualifiedSubjectAndNamedProduct(t *testing.T) {
	idx := new(WorkflowIndex)
	b := &WorkflowBundle{Skill: "orbit-release-board-automation", SourceDescription: "Automate Orbit Release Board tasks using an account connection.", Requires: []string{"mcp:service"}}
	c := WorkflowContribution{Skill: b.Skill}
	for _, tc := range []struct {
		text   string
		reject bool
	}{
		{"Inspect the circuit board traces", true},
		{"Inspect Orbit Release Board entries", false},
		{"Review circuit board traces and the entries in Orbit Release Board", false},
		{"Review the release board entries", false},
		{"Review the board", false},
		{"List board entries", false},
	} {
		if got := adapterSubjectMismatch(idx, WorkflowRequirement{Text: tc.text}, c, b); got != tc.reject {
			t.Errorf("%q mismatch %v, expected %v", tc.text, got, tc.reject)
		}
	}
	b.SourceDescription += " Import circuit board traces for hardware releases."
	if adapterSubjectMismatch(idx, WorkflowRequirement{Text: "Inspect circuit board traces"}, c, b) {
		t.Fatal("rejected authored support for the alternate qualified object")
	}
	b.SourceDescription = "Automate Orbit Release Board tasks."
	c.Requested = true
	if adapterSubjectMismatch(idx, WorkflowRequirement{Text: "Inspect circuit board traces"}, c, b) {
		t.Fatal("discarded an explicit pass")
	}
}
