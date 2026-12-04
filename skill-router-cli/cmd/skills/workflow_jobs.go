package skills

import (
	"context"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"slices"
	"strings"
	"time"

	"github.com/modelcontextprotocol/go-sdk/mcp"
	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/platform"
	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/skillservice"
	"github.com/spf13/cobra"
)

const planWorkerTimeout = 2 * time.Minute

type hookPlanReceipt struct {
	Session      string `json:"session_id,omitempty"`
	Turn         string `json:"turn_id,omitempty"`
	Method       string `json:"method"`
	Tool         string `json:"tool"`
	PromptSHA256 string `json:"prompt_sha256"`
	Status       string `json:"status"`
	PlanSHA256   string `json:"plan_sha256,omitempty"`
	Stages       int    `json:"stages"`
	Gaps         int    `json:"gaps"`
	Error        string `json:"error,omitempty"`
}

func digest(b []byte) string { return fmt.Sprintf("%x", sha256.Sum256(b)) }

func quoteReceipt(path string) string {
	escape := "'\"'\"'"
	if runtime.GOOS == "windows" {
		escape = "''"
	}
	return "'" + strings.ReplaceAll(path, "'", escape) + "'"
}

func planJobsRoot() string { return filepath.Join(platform.ConfigDir(), "turn-plans") }

func dispatchWorkflowPlan(event codexPrompt) (string, error) {
	root := planJobsRoot()
	if err := os.MkdirAll(root, 0700); err != nil {
		return "", err
	}
	// Serialize duplicate detection, the active-worker limit, and publication. The OS
	// releases this short-lived lock when the hook exits, including on host timeout.
	lock, err := os.OpenFile(filepath.Join(root, "dispatch.lock"), os.O_CREATE|os.O_RDWR, 0600)
	if err != nil {
		return "", err
	}
	defer lock.Close()
	deadline := time.Now().Add(450 * time.Millisecond)
	for {
		if err = lockPlanDispatch(lock); err == nil {
			break
		}
		if time.Now().After(deadline) {
			return "", fmt.Errorf("workflow dispatch lock: %w", err)
		}
		time.Sleep(15 * time.Millisecond)
	}
	// Hash the supplied identifiers; neither prompt data nor host IDs become path components.
	var dir string
	if event.Session != "" && event.Turn != "" {
		identity, err := json.Marshal([]string{event.Session, event.Turn, event.Prompt})
		if err != nil {
			return "", err
		}
		dir = filepath.Join(root, "turn-"+digest(identity))
		if info, err := os.Stat(dir); err == nil {
			existing, err := readPlanReceipt(dir)
			// Reuse active work or a successful result. Retry a failed or abandoned
			// dispatch without exposing partial state to readers of this receipt.
			if err == nil && (existing.Status == "completed" || (existing.Status == "pending" && time.Since(info.ModTime()) < 2*planWorkerTimeout)) {
				return dir, nil
			}
			if err = os.RemoveAll(dir); err != nil {
				return "", err
			}
		}
	}
	if err := maintainPlanJobs(root, time.Now()); err != nil {
		return "", err
	}
	if dir == "" {
		dir, err = os.MkdirTemp(root, "turn-")
	} else {
		err = os.Mkdir(dir, 0700)
		if errors.Is(err, os.ErrExist) {
			return dir, nil
		}
	}
	if err != nil {
		return "", err
	}
	receipt := hookPlanReceipt{Session: event.Session, Turn: event.Turn, PromptSHA256: digest([]byte(event.Prompt)), Method: "tools/call", Tool: "workflow_plan", Status: "pending"}
	if err := writePlanReceipt(dir, receipt); err != nil {
		os.RemoveAll(dir)
		return "", err
	}
	request := filepath.Join(dir, "request.json")
	data, err := json.Marshal(skillservice.WorkflowPlanRequest{Prompt: event.Prompt})
	if err == nil {
		err = os.WriteFile(request, data, 0600)
	}
	if err == nil {
		var executable string
		executable, err = os.Executable()
		if err == nil {
			// Disk-backed input and nil stdio keep the hook's pipes independent of the worker.
			cmd := exec.Command(executable, "skills", "workflow", "codex-plan-worker", filepath.Base(dir))
			detachPlanWorker(cmd)
			err = cmd.Start()
			if err == nil {
				_ = cmd.Process.Release()
			}
		}
	}
	if err != nil {
		_ = os.Remove(request)
		receipt.Status, receipt.Error = "failed", err.Error()
		_ = writePlanReceipt(dir, receipt)
		return "", err
	}
	return dir, nil
}

// Limit private prompt retention and avoid starting new work if the host is saturated.
func maintainPlanJobs(root string, now time.Time) error {
	type stored struct {
		path    string
		updated time.Time
	}
	dirs, err := os.ReadDir(root)
	if err != nil {
		return err
	}
	var completed []stored
	active := 0
	for _, d := range dirs {
		if !d.IsDir() || !strings.HasPrefix(d.Name(), "turn-") {
			continue
		}
		info, err := d.Info()
		if err != nil {
			continue
		}
		path := filepath.Join(root, d.Name())
		age := now.Sub(info.ModTime())
		if age > 24*time.Hour {
			_ = os.RemoveAll(path)
			continue
		}
		r, err := readPlanReceipt(path)
		if (err != nil || r.Status == "pending") && age < 2*planWorkerTimeout {
			active++
			continue
		}
		completed = append(completed, stored{path, info.ModTime()})
	}
	if len(completed) >= 128 {
		slices.SortFunc(completed, func(a, b stored) int { return a.updated.Compare(b.updated) })
		for _, d := range completed[:len(completed)-127] {
			_ = os.RemoveAll(d.path)
		}
	}
	if active >= 8 {
		return errors.New("automatic workflow planning is busy")
	}
	return nil
}

func readPlanReceipt(dir string) (hookPlanReceipt, error) {
	var receipt hookPlanReceipt
	data, err := os.ReadFile(filepath.Join(dir, "receipt.json"))
	if err == nil {
		err = json.Unmarshal(data, &receipt)
	}
	return receipt, err
}

func writePlanReceipt(dir string, receipt hookPlanReceipt) error {
	data, err := json.MarshalIndent(receipt, "", "  ")
	if err != nil {
		return err
	}
	file, err := os.CreateTemp(dir, ".receipt-*")
	if err != nil {
		return err
	}
	defer os.Remove(file.Name())
	_, err = file.Write(data)
	if closeErr := file.Close(); err == nil {
		err = closeErr
	}
	if err != nil {
		return err
	}
	return os.Rename(file.Name(), filepath.Join(dir, "receipt.json"))
}

func workflowWorkerCommand() *cobra.Command {
	return &cobra.Command{Use: "codex-plan-worker turn-directory", Hidden: true, Args: cobra.ExactArgs(1), RunE: func(cmd *cobra.Command, args []string) error {
		name := args[0]
		if !filepath.IsLocal(name) || name != filepath.Base(name) || !strings.HasPrefix(name, "turn-") {
			return errors.New("invalid turn directory")
		}
		return runPlanWorker(cmd.Context(), filepath.Join(planJobsRoot(), name))
	}}
}

func runPlanWorker(ctx context.Context, dir string) error {
	receipt, err := readPlanReceipt(dir)
	if err != nil {
		return err
	}
	if receipt.Status != "pending" || receipt.Tool != "workflow_plan" || receipt.Method != "tools/call" {
		return errors.New("invalid pending workflow receipt")
	}
	plan, data, err := prepareHookPlan(ctx, dir, receipt.PromptSHA256)
	if err == nil {
		err = os.WriteFile(filepath.Join(dir, "plan.json"), data, 0600)
	}
	if err != nil {
		receipt.Status, receipt.Error = "failed", err.Error()
	} else {
		receipt.Status, receipt.PlanSHA256 = "completed", digest(data)
		receipt.Stages, receipt.Gaps = len(plan.Stages), len(plan.Gaps)
	}
	return errors.Join(err, writePlanReceipt(dir, receipt))
}

func prepareHookPlan(ctx context.Context, dir, promptSHA string) (skillservice.WorkflowPlan, []byte, error) {
	var plan skillservice.WorkflowPlan
	request := filepath.Join(dir, "request.json")
	raw, err := os.ReadFile(request)
	if err != nil {
		return plan, nil, err
	}
	if err = os.Remove(request); err != nil {
		return plan, nil, err
	}
	var req skillservice.WorkflowPlanRequest
	if err = json.Unmarshal(raw, &req); err != nil {
		return plan, nil, err
	}
	if digest([]byte(req.Prompt)) != promptSHA || !skillservice.RecommendWorkflowPlan(req.Prompt) {
		return plan, nil, errors.New("ineligible or mismatched prompt")
	}
	ctx, cancel := context.WithTimeout(ctx, planWorkerTimeout)
	defer cancel()
	data, err := callHookPlanner(ctx, req.Prompt)
	if err != nil {
		return plan, nil, err
	}
	if err = json.Unmarshal(data, &plan); err != nil {
		return plan, nil, err
	}
	if plan.Prompt != req.Prompt || plan.Stages == nil {
		return plan, nil, errors.New("unexpected workflow_plan result")
	}
	return plan, data, nil
}

func callHookPlanner(ctx context.Context, prompt string) ([]byte, error) {
	executable, err := os.Executable()
	if err != nil {
		return nil, err
	}
	cmd := exec.CommandContext(ctx, executable, "serve")
	client := mcp.NewClient(&mcp.Implementation{Name: "skill-router-codex-hook", Version: "1"}, nil)
	session, err := client.Connect(ctx, &mcp.CommandTransport{Command: cmd}, nil)
	if err != nil {
		return nil, err
	}
	defer session.Close()
	result, err := session.CallTool(ctx, &mcp.CallToolParams{Name: "workflow_plan", Arguments: map[string]string{"prompt": prompt}})
	if err != nil {
		return nil, err
	}
	if len(result.Content) != 1 {
		return nil, errors.New("workflow_plan returned no single plan")
	}
	body, ok := result.Content[0].(*mcp.TextContent)
	if !ok {
		return nil, errors.New("workflow_plan returned a non-text result")
	}
	if result.IsError {
		return nil, fmt.Errorf("workflow_plan: %s", body.Text)
	}
	return []byte(body.Text), nil
}

func workflowAwaitCommand() *cobra.Command {
	cmd := &cobra.Command{Use: "await", Short: "Wait for a Codex hook receipt and read its verified workflow plan", Args: cobra.NoArgs}
	dir := cmd.Flags().String("receipt", "", "Absolute turn receipt directory supplied by the Codex hook")
	timeout := cmd.Flags().Duration("timeout", planWorkerTimeout+5*time.Second, "Maximum time to wait for a completed receipt")
	cmd.RunE = func(cmd *cobra.Command, args []string) error {
		if !filepath.IsAbs(*dir) || *timeout <= 0 || *timeout > 5*time.Minute {
			return errors.New("use an absolute --receipt and positive --timeout up to 5m")
		}
		if info, err := os.Stat(*dir); err != nil || !info.IsDir() {
			return errors.New("workflow receipt directory is unavailable")
		}
		ctx, cancel := context.WithTimeout(cmd.Context(), *timeout)
		defer cancel()
		return awaitHookPlan(ctx, *dir, cmd.OutOrStdout())
	}
	return cmd
}

func awaitHookPlan(ctx context.Context, dir string, out io.Writer) error {
	ticker := time.NewTicker(100 * time.Millisecond)
	defer ticker.Stop()
	for {
		receipt, err := readPlanReceipt(dir)
		if err != nil && !errors.Is(err, os.ErrNotExist) {
			return err
		}
		if err == nil {
			switch receipt.Status {
			case "completed":
				data, err := os.ReadFile(filepath.Join(dir, "plan.json"))
				if err != nil {
					return err
				}
				if receipt.Tool != "workflow_plan" || receipt.Method != "tools/call" || digest(data) != receipt.PlanSHA256 {
					return errors.New("workflow plan receipt or digest mismatch")
				}
				_, err = out.Write(data)
				return err
			case "failed":
				return fmt.Errorf("automatic workflow_plan failed: %s", receipt.Error)
			case "pending":
			default:
				return errors.New("unrecognized workflow receipt status")
			}
		}
		select {
		case <-ctx.Done():
			return fmt.Errorf("waiting for workflow_plan: %w", ctx.Err())
		case <-ticker.C:
		}
	}
}
