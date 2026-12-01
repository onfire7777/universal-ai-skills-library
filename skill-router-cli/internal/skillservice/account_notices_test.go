package skillservice

import (
	"strings"
	"testing"
)

func TestLoadAccountNoticesCoverSkillCLIAndMCP(t *testing.T) {
	source := SkillSource{Official: &OfficialSkill{Access: SkillAccess{Provider: "stripe", Authentication: "operation-dependent", Instructions: "Private transactions require your Stripe account."}}}
	notices := skillAccounts("billing", source, "Run `stripe customers list` or use mcp__stripe__list_customers.")
	if len(notices) != 3 {
		t.Fatalf("expected skill, CLI and MCP notices: %#v", notices)
	}
	rendered := accountGuidance(notices)
	for _, fragment := range []string{"skill billing", "mcp stripe", "cli stripe", "skill-router cli stripe -- login"} {
		if !strings.Contains(rendered, fragment) {
			t.Fatalf("missing %s: %s", fragment, rendered)
		}
	}
	for _, n := range notices {
		if n.Status != "unchecked" {
			t.Fatalf("unexpected live session claim: %#v", n)
		}
	}
}
