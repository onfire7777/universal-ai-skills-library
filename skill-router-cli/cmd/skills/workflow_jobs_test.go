package skills

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
	"time"

	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/platform"
	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/skillservice"
)

func TestCodexPlanDispatchLifecycle(t *testing.T) {
	// Use the shipped CLI so the detached process, MCP handshake, named tool call
	// and readback all exercise the same entry points Codex uses.
	root, err := filepath.Abs("../..")
	if err != nil {
		t.Fatal(err)
	}
	fixture, err := filepath.Abs("testdata/route-fixture")
	if err != nil {
		t.Fatal(err)
	}
	binary := filepath.Join(t.TempDir(), "skill-router")
	if runtime.GOOS == "windows" {
		binary += ".exe"
	}
	build := exec.Command("go", "build", "-o", binary, ".")
	build.Dir = root
	if output, err := build.CombinedOutput(); err != nil {
		t.Fatalf("build: %v %s", err, output)
	}
	configureEvalCmdFixture(t)
	installedConfig := filepath.Join(platform.HomeDir(), ".skill-router")
	if err := os.MkdirAll(installedConfig, 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(installedConfig, "config.json"), []byte(`{"skills_sh":{"enabled":false}}`), 0600); err != nil {
		t.Fatal(err)
	}
	state := t.TempDir()
	submit := func(event codexPrompt) string {
		t.Helper()
		cmd := exec.Command(binary, "skills", "workflow", "codex-hook", "--repo", fixture, "--state", state)
		raw, err := json.Marshal(event)
		if err != nil {
			t.Fatal(err)
		}
		cmd.Stdin = bytes.NewReader(raw)
		data, err := cmd.CombinedOutput()
		if err != nil {
			t.Fatalf("hook: %v %s", err, data)
		}
		return string(data)
	}
	simple := codexPrompt{Event: userPromptEvent, Prompt: "Format this report"}
	for _, p := range []string{"Format this report", "Summarize this malware report and review the malware report"} {
		simple.Prompt = p
		if hint := submit(simple); strings.Contains(hint, "workflow await") {
			t.Fatalf("dispatched ineligible prompt: %s", hint)
		}
	}
	if _, err := os.Stat(filepath.Join(state, "turn-plans")); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("simple/held prompt created job storage: %v", err)
	}
	event := codexPrompt{Event: userPromptEvent, Session: "../unsafe/session", Turn: "turn/a", Prompt: "Organize files in the folder. Then draft a short follow-up email."}
	first := submit(event)
	retry := submit(event)
	if first != retry || !strings.Contains(first, "workflow_plan has been dispatched") {
		t.Fatalf("duplicate dispatch: %s %s", first, retry)
	}
	paths, err := filepath.Glob(filepath.Join(state, "turn-plans", "turn-*"))
	if err != nil || len(paths) != 1 {
		t.Fatalf("jobs: %v %v", paths, err)
	}
	dir := paths[0]
	cmd := exec.Command(binary, "skills", "workflow", "await", "--receipt", dir, "--timeout", "40s")
	data, err := cmd.CombinedOutput()
	if err != nil {
		t.Fatalf("await: %v %s", err, data)
	}
	receipt, err := readPlanReceipt(dir)
	if err != nil {
		t.Fatal(err)
	}
	var plan skillservice.WorkflowPlan
	if err = json.Unmarshal(data, &plan); err != nil {
		t.Fatal(err)
	}
	if receipt.Status != "completed" || receipt.Method != "tools/call" || receipt.Tool != "workflow_plan" || receipt.Session != event.Session || receipt.Turn != event.Turn || receipt.PromptSHA256 != digest([]byte(event.Prompt)) || receipt.PlanSHA256 != digest(data) || receipt.Stages < 2 || len(plan.Stages) != receipt.Stages || plan.Prompt != event.Prompt {
		t.Fatalf("receipt or plan mismatch: %+v, %d stages", receipt, len(plan.Stages))
	}
	for _, path := range []string{dir, filepath.Join(dir, "receipt.json"), filepath.Join(dir, "plan.json")} {
		info, err := os.Stat(path)
		if err != nil {
			t.Fatal(err)
		}
		if runtime.GOOS != "windows" && info.Mode().Perm()&0077 != 0 {
			t.Fatalf("public receipt data: %s %v", path, info.Mode())
		}
	}
	if _, err := os.Stat(filepath.Join(dir, "request.json")); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("temporary prompt retained: %v", err)
	}
	// The public await result can be sent unmodified through the next workflow API.
	load := exec.Command(binary, "skills", "workflow", "load")
	// The fixture has no external packages. The normal command uses the same
	// fixture and isolated state, independently of the machine's router setup.
	load.Env = append(os.Environ(), "SKILL_ROUTER_REPO_DIR="+fixture, "SKILL_ROUTER_CONFIG_DIR="+state, "SKILL_ROUTER_SKILLS_SH=0")
	request, err := json.Marshal(map[string]any{"plan": plan, "stage": plan.Stages[0].Requirement.ID, "mode": "manifest"})
	if err != nil {
		t.Fatal(err)
	}
	load.Stdin = bytes.NewReader(request)
	output, err := load.CombinedOutput()
	if err != nil || !json.Valid(output) {
		t.Fatalf("load dispatched plan: %s %v", output, err)
	}
	if err = os.WriteFile(filepath.Join(dir, "plan.json"), []byte("{}"), 0600); err != nil {
		t.Fatal(err)
	}
	var out bytes.Buffer
	if err = awaitHookPlan(context.Background(), dir, &out); err == nil || out.Len() != 0 {
		t.Fatal("tampered plan returned")
	}
}

func TestHookPlanFailureAndExpiry(t *testing.T) {
	root := t.TempDir()
	dir := filepath.Join(root, "turn-old")
	if err := os.Mkdir(dir, 0700); err != nil {
		t.Fatal(err)
	}
	r := hookPlanReceipt{Method: "tools/call", Tool: "workflow_plan", Status: "pending"}
	if err := writePlanReceipt(dir, r); err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), time.Millisecond)
	defer cancel()
	if err := awaitHookPlan(ctx, dir, io.Discard); !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("expected bounded wait, got %v", err)
	}
	if err := runPlanWorker(context.Background(), dir); err == nil {
		t.Fatal("missing request accepted")
	}
	if err := awaitHookPlan(context.Background(), dir, io.Discard); err == nil || !strings.Contains(err.Error(), "failed") {
		t.Fatalf("missing failure receipt: %v", err)
	}
	expired := time.Now().Add(-25 * time.Hour)
	if err := os.Chtimes(dir, expired, expired); err != nil {
		t.Fatal(err)
	}
	if err := maintainPlanJobs(root, time.Now()); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(dir); !errors.Is(err, os.ErrNotExist) {
		t.Fatal("expired private data retained")
	}
}

func TestAwaitDefaultCoversWorkerDeadline(t *testing.T) {
	timeout, err := workflowAwaitCommand().Flags().GetDuration("timeout")
	if err != nil || timeout <= planWorkerTimeout {
		t.Fatalf("reader timeout %v must include worker completion and receipt publication: %v", timeout, err)
	}
}
