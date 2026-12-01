package discovery

import (
	"strings"
	"testing"
)

func TestTreeReportsChangedSourcesWithoutPromotion(t *testing.T) {
	sha := strings.Repeat("a", 40)
	old := strings.Repeat("b", 40)
	tree := []item{{Path: "skills/docs/SKILL.md", Type: "blob", Mode: "100644", SHA: sha}, {Path: "skills/docs/scripts/render.js", Type: "blob", Mode: "100644", SHA: sha}, {Path: "skills/gbrain/SKILL.md", Type: "blob", Mode: "100644", SHA: sha}}
	r := Tree("example/publisher", sha, tree, map[string]string{"example/publisher/skills/docs/SKILL.md": old})
	if len(r) != 1 || r[0].State != "instruction-changed" || r[0].Review != "manual-review-required" || !r[0].ExecutableAssets {
		t.Fatalf("incorrect comparison: %+v", r)
	}
}
