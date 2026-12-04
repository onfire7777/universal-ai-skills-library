package skills

import (
	"encoding/json"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"strings"

	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/platform"
	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/skillservice"
	"github.com/spf13/cobra"
)

const userPromptEvent = "UserPromptSubmit"

var canonicalSkillID = regexp.MustCompile(`^[a-z0-9][a-z0-9._-]{0,127}$`)

func workflowHookCommand() *cobra.Command {
	cmd := &cobra.Command{
		Use: "codex-hook", Short: "Route a Codex UserPromptSubmit event and dispatch eligible workflow plans", Args: cobra.NoArgs,
		RunE: func(cmd *cobra.Command, args []string) error {
			repo, _ := cmd.Flags().GetString("repo")
			state, _ := cmd.Flags().GetString("state")
			if !filepath.IsAbs(repo) || !filepath.IsAbs(state) {
				return fmt.Errorf("--repo and --state must be absolute directories")
			}
			// The automatic hook only uses the checkout and state selected during installation.
			for _, entry := range os.Environ() {
				key, _, _ := strings.Cut(entry, "=")
				if strings.HasPrefix(key, "SKILL_ROUTER_") {
					os.Unsetenv(key)
				}
			}
			if enabled, set := platform.ConfigNestedBool("skills_sh", "enabled"); !set || enabled {
				os.Setenv("SKILL_ROUTER_SKILLS_SH", "1")
				os.Setenv("SKILL_ROUTER_SKILLS_SH_HOOK", "1")
				os.Setenv("SKILL_ROUTER_SKILLS_SH_DIR", filepath.Join(platform.ConfigDir(), "skills-sh"))
			}
			if enabled, set := platform.ConfigNestedBool("skills_sh", "enabled"); set && !enabled {
				os.Setenv("SKILL_ROUTER_SKILLS_SH", "0")
			}
			os.Setenv("SKILL_ROUTER_REPO_DIR", repo)
			os.Setenv("SKILL_ROUTER_CONFIG_DIR", state)
			os.Setenv("SKILL_ROUTER_MANIFEST", filepath.Join(repo, "manifest.json"))
			return codexHookResult(cmd.InOrStdin(), cmd.OutOrStdout())
		},
	}
	cmd.Flags().String("repo", "", "Canonical checkout selected at installation")
	cmd.Flags().String("state", "", "Directory for the isolated hook cache")
	return cmd
}

type codexPrompt struct {
	Event   string `json:"hook_event_name"`
	Session string `json:"session_id"`
	Turn    string `json:"turn_id"`
	Prompt  string `json:"prompt"`
}

func codexHookResult(in io.Reader, out io.Writer) error {
	return routeCodexPrompt(in, out, dispatchWorkflowPlan)
}

func routeCodexPrompt(in io.Reader, out io.Writer, dispatch func(codexPrompt) (string, error)) error {
	var event codexPrompt
	if err := json.NewDecoder(in).Decode(&event); err != nil || event.Event != userPromptEvent || strings.TrimSpace(event.Prompt) == "" {
		return nil
	}
	hint := "no clear skill matched."
	if skillservice.RecommendWorkflowPlan(event.Prompt) {
		receipt, err := dispatch(event)
		if err != nil {
			hint = "automatic workflow planning could not start. Call workflow_plan with the original prompt before proceeding."
		} else {
			hint = fmt.Sprintf("workflow_plan has been dispatched for this turn. Before starting the task, retrieve its result with skill-router skills workflow await --receipt %s. Use the returned plan with workflow_load for each applicable stage. If retrieval fails, call workflow_plan with the original prompt. Replan when requirements, independent checks or runtime evidence need refinement.", quoteReceipt(receipt))
		}
	} else {
		route, err := skillservice.Route(event.Prompt, skillservice.RouteOptions{HookEvent: userPromptEvent})
		switch {
		case err != nil:
			hint = "unavailable. Use the configured fallback."
		case route.Decision == "route" && route.Selected != nil && (route.Selected.Source == "core" || route.Selected.Source == "library" || route.Selected.Source == "ext:skills.sh") && canonicalSkillID.MatchString(route.Selected.Name):
			hint = fmt.Sprintf("candidate %s. For a single requirement, load this skill if it fits. For multiple requirements, call workflow_plan.", route.Selected.Name)
		case route.Decision == "no_route" && route.Reason != "":
			hint = "no clear skill matched. " + route.Reason
		}
	}
	return json.NewEncoder(out).Encode(map[string]any{"hookSpecificOutput": map[string]string{"hookEventName": userPromptEvent, "additionalContext": "Universal AI Skills Router preflight: " + hint}})
}
