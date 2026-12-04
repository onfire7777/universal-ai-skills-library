package skillservice

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/accountpolicy"
	"io/fs"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"unicode/utf8"
)

type WorkflowAsset struct {
	Required bool   `json:"required,omitempty"`
	Reused   bool   `json:"reused,omitempty"`
	File     string `json:"file"`
	Digest   string `json:"digest"`
	Bytes    int    `json:"bytes"`
	Body     string `json:"body,omitempty"`
	Path     string `json:"path,omitempty"`
	Binary   bool   `json:"binary,omitempty"`
}
type WorkflowLoad struct {
	EntrypointDigest string                `json:"entrypointDigest,omitempty"`
	EntrypointReused bool                  `json:"entrypointReused,omitempty"`
	Elements         []string              `json:"elements,omitempty"`
	Accounts         []accountpolicy.Entry `json:"accounts,omitempty"`
	ID               string                `json:"id"`
	Receipt          string                `json:"receipt,omitempty"`
	Skill            string                `json:"skill"`
	Body             string                `json:"body,omitempty"`
	Assets           []WorkflowAsset       `json:"assets"`
}
type WorkflowBlockedLoad struct {
	ID     string `json:"id"`
	Skill  string `json:"skill"`
	Reason string `json:"reason"`
}

type WorkflowStageLoad struct {
	Mode          string                `json:"mode,omitempty"`
	Gaps          []string              `json:"gaps,omitempty"`
	Blocked       []WorkflowBlockedLoad `json:"blocked,omitempty"`
	Stage         string                `json:"stage"`
	Contributions []WorkflowLoad        `json:"contributions"`
}

func openWorkflowBundle(name string) (*os.Root, error) {
	if !isSafeSkillLookupName(name) {
		return nil, fmt.Errorf("invalid canonical skill name")
	}
	if skill, ok := cachedRegistrySkill(name); ok {
		return os.OpenRoot(filepath.Dir(skill.Path))
	}
	root, err := os.OpenRoot(repoSkillsDir())
	if err != nil {
		return nil, err
	}
	defer root.Close()
	// Canonical skill IDs are their immediate directory names. Never follow a
	// directory redirect to a different skill when hydrating indexed contents.
	info, err := root.Lstat(name)
	if err != nil {
		return nil, err
	}
	if !info.IsDir() {
		return nil, fmt.Errorf("%s is not a canonical bundle directory", name)
	}
	return root.OpenRoot(name)
}

func workflowLoadAllowed(prompt, name string) bool {
	_, err := loadEligibleWorkflowBody(prompt, name)
	return err == nil
}

var errWorkflowLoadIneligible = errors.New("outside automatic workflow loading")

// Use the returned, checked bytes when inlining a legacy pipeline body.
func loadEligibleWorkflowBody(prompt, name string) (string, error) {
	reqs := []WorkflowRequirement{{Text: prompt}}
	if !automaticPromptAllowed(prompt, reqs) {
		return "", errWorkflowLoadIneligible
	}
	manifest, err := loadManifest()
	if err != nil {
		return "", err
	}
	check := newRouteBundleCheck(manifest)
	defer check.close()
	entry, reason := check.eligible(prompt, name, reqs)
	if reason != "" {
		return "", fmt.Errorf("%s: %s: %w", name, reason, errWorkflowLoadIneligible)
	}
	// Verify the exact entrypoint bytes again immediately before delivery.
	root, err := openWorkflowBundle(name)
	if err != nil {
		return "", err
	}
	defer root.Close()
	data, err := root.ReadFile("SKILL.md")
	if err != nil {
		return "", err
	}
	sum := sha256.Sum256(data)
	if !utf8.Valid(data) || workflowSourceHeld(data) || !slices.ContainsFunc(entry.Bundle.Elements, func(e WorkflowElement) bool { return e.File == "SKILL.md" && e.Digest == hex.EncodeToString(sum[:]) }) {
		return "", fmt.Errorf("%s: %w", name, errWorkflowLoadIneligible)
	}
	return string(data), nil
}

func LoadWorkflowStage(plan WorkflowPlan, stageID string) (WorkflowStageLoad, error) {
	return LoadWorkflowSelection(plan, stageID, "", "")
}

// LoadWorkflowSelection validates the submitted plan before reading any
// selected files. Manifest mode reports the same checked file inventory
// without delivering their bodies or generating a load receipt.
func LoadWorkflowSelection(plan WorkflowPlan, stageID, contributionID, mode string) (WorkflowStageLoad, error) {
	return LoadWorkflowWithReceipts(plan, stageID, contributionID, mode, nil)
}

type WorkflowPriorLoad struct {
	Contribution string `json:"contribution"`
	Receipt      string `json:"receipt"`
}

// Previous full loads can satisfy repeated text reads. Revalidate their receipts
// and file digests here before eliding any bytes from a new contribution.
func LoadWorkflowWithReceipts(plan WorkflowPlan, stageID, contributionID, mode string, previous []WorkflowPriorLoad) (WorkflowStageLoad, error) {
	result := WorkflowStageLoad{Stage: stageID, Contributions: []WorkflowLoad{}}
	if mode != "" && mode != "full" && mode != "manifest" {
		return result, fmt.Errorf("load mode must be full or manifest")
	}
	if mode == "manifest" {
		result.Mode = mode
	}
	idx, err := validatedWorkflowIndex(plan)
	if err != nil {
		return result, err
	}
	if idx == nil {
		return result, fmt.Errorf("task has no eligible workflow")
	}
	var stage *WorkflowStage
	for i := range plan.Stages {
		if plan.Stages[i].Requirement.ID == stageID {
			stage = &plan.Stages[i]
			break
		}
	}
	if stage == nil {
		return result, fmt.Errorf("unknown workflow stage %q", stageID)
	}
	known, err := priorWorkflowDigests(plan, idx, previous)
	if err != nil {
		return result, err
	}
	result.Gaps = slices.Clone(stage.Gaps)
	found := false
	for _, c := range stage.Contributions {
		if contributionID != "" && c.ID != contributionID {
			continue
		}
		found = true
		if c.Status == "blocked" {
			result.Blocked = append(result.Blocked, WorkflowBlockedLoad{ID: c.ID, Skill: c.Skill, Reason: c.BlockedReason})
			// A missing session operation prevents execution. Its eligible source
			// and packaged helpers remain inspectable when this is the only blocker.
			if c.BlockedReason != c.ToolReadiness.Reason || len(c.ToolReadiness.MissingFiles) > 0 {
				continue
			}
		}
		i := slices.IndexFunc(idx.Bundles, func(b WorkflowBundle) bool { return b.Skill == c.Skill })
		if i < 0 {
			return result, fmt.Errorf("missing bundle %s", c.Skill)
		}
		load, err := readWorkflowContribution(c, &idx.Bundles[i], mode == "manifest")
		if err != nil {
			return WorkflowStageLoad{}, err
		}
		if len(known) > 0 {
			if mode != "manifest" && known[load.EntrypointDigest] {
				load.Body = ""
				load.EntrypointReused = true
			}
			for j := range load.Assets {
				asset := &load.Assets[j]
				if known[asset.Digest] {
					asset.Reused = true
					asset.Body = ""
				}
			}
		}
		result.Contributions = append(result.Contributions, load)
	}
	if contributionID != "" && !found {
		return result, fmt.Errorf("unknown contribution %q in stage %q", contributionID, stageID)
	}
	return result, nil
}

func priorWorkflowDigests(plan WorkflowPlan, idx *WorkflowIndex, previous []WorkflowPriorLoad) (map[string]bool, error) {
	if len(previous) > 64 {
		return nil, fmt.Errorf("previousLoads exceeds 64 receipts")
	}
	if len(previous) == 0 {
		return nil, nil
	}
	outputs := make(map[string]WorkflowContribution)
	for _, s := range plan.Stages {
		for _, c := range s.Contributions {
			outputs[c.ID] = c
		}
	}
	bundles := make(map[string]*WorkflowBundle)
	for i := range idx.Bundles {
		b := &idx.Bundles[i]
		bundles[b.Skill] = b
	}
	known := make(map[string]bool)
	for _, p := range previous {
		c, ok := outputs[p.Contribution]
		if !ok || p.Receipt == "" || c.Status == "blocked" || bundles[c.Skill] == nil {
			return nil, fmt.Errorf("previousLoads contains an unavailable contribution")
		}
		loaded, err := hydrateContribution(c, bundles[c.Skill])
		if err != nil {
			return nil, err
		}
		if loaded.Receipt != p.Receipt {
			return nil, fmt.Errorf("previousLoads receipt does not match current full load")
		}
		known[loaded.EntrypointDigest] = true
		for _, a := range loaded.Assets {
			if a.Path == "" && !a.Binary {
				known[a.Digest] = true
			}
		}
	}
	return known, nil
}

func hydrateContribution(c WorkflowContribution, b *WorkflowBundle) (WorkflowLoad, error) {
	return readWorkflowContribution(c, b, false)
}

// The same source graph defines the receipt and the evidence identity.
// Adding an unrelated sibling asset need not invalidate an observed action.
type workflowDeliveryScope struct {
	files    map[string][]WorkflowElement
	required map[string]bool
	order    []string
}

func deliveryScope(c WorkflowContribution, b *WorkflowBundle) workflowDeliveryScope {
	byFile := make(map[string][]WorkflowElement)
	for _, e := range b.Elements {
		byFile[e.File] = append(byFile[e.File], e)
	}
	queue := append([]string{"SKILL.md"}, c.ToolReadiness.RequiredFiles...)
	required := requiredWorkflowFileClosure(byFile, c.ToolReadiness.RequiredFiles)
	required["SKILL.md"] = true
	for _, e := range c.Elements {
		required[e.File] = true // a source section chosen for this action
		queue = append(queue, e.File)
		queue = append(queue, e.References...)
	}
	// Include entrypoint dependencies that are unconditionally required. Other
	// references follow only the selected section and its transitive assets.
	for _, e := range byFile["SKILL.md"] {
		if requiredReference.MatchString(e.Title + " " + e.Purpose) {
			queue = append(queue, e.References...)
			for _, ref := range e.References {
				required[ref] = true
			}
		}
	}
	scope := workflowDeliveryScope{files: byFile, required: required}
	seen := make(map[string]bool)
	for len(queue) > 0 {
		file := queue[0]
		queue = queue[1:]
		if seen[file] {
			continue
		}
		seen[file] = true
		scope.order = append(scope.order, file)
		if file != "SKILL.md" {
			for _, e := range byFile[file] {
				queue = append(queue, e.References...)
			}
		}
	}
	return scope
}

func readWorkflowContribution(c WorkflowContribution, b *WorkflowBundle, manifest bool) (WorkflowLoad, error) {
	result := WorkflowLoad{ID: c.ID, Skill: c.Skill, Assets: []WorkflowAsset{}}
	for _, e := range c.Elements {
		result.Elements = append(result.Elements, workflowElementAddress(e))
	}
	root, err := openWorkflowBundle(c.Skill)
	if err != nil {
		return result, err
	}
	defer root.Close()
	directory, err := filepath.Abs(root.Name())
	if err != nil {
		return result, err
	}
	scope := deliveryScope(c, b)
	for _, file := range scope.order {
		elements := scope.files[file]
		if len(elements) == 0 || !fs.ValidPath(file) {
			return result, fmt.Errorf("indexed file is absent: %s", file)
		}
		data, err := root.ReadFile(filepath.FromSlash(file))
		if err != nil {
			return result, err
		}
		sum := sha256.Sum256(data)
		digest := hex.EncodeToString(sum[:])
		if digest != elements[0].Digest {
			return result, fmt.Errorf("%s/%s changed during hydration; plan again", c.Skill, file)
		}
		binary := !utf8.Valid(data) || bytes.IndexByte(data, 0) >= 0
		if !binary && workflowSourceHeld(data) {
			return result, fmt.Errorf("%s is outside automatic workflow loading", c.Skill)
		}
		if file == "SKILL.md" && binary {
			return result, fmt.Errorf("entrypoint is not text: %s", c.Skill)
		}
		if file == "SKILL.md" {
			result.EntrypointDigest = digest
		}
		a := WorkflowAsset{Required: scope.required[file], File: file, Digest: digest, Bytes: len(data), Binary: binary}
		switch {
		case manifest || binary || file != "SKILL.md" && len(data) > 512*1024:
			a.Path = filepath.Join(directory, filepath.FromSlash(file))
		case file == "SKILL.md":
			result.Body = string(data)
		default:
			a.Body = string(data)
		}
		if manifest || file != "SKILL.md" {
			result.Assets = append(result.Assets, a)
		}

	}
	slices.SortFunc(result.Assets, func(a, b WorkflowAsset) int {
		if a.Required != b.Required {
			if a.Required {
				return -1
			}
			return 1
		}
		return strings.Compare(a.File, b.File)
	})
	if !manifest {
		var instructions strings.Builder
		instructions.WriteString(result.Body)
		for _, asset := range result.Assets {
			instructions.WriteByte('\n')
			instructions.WriteString(asset.Body)
		}
		result.Accounts = skillAccounts(c.Skill, c.Source, instructions.String())
		result.Receipt = workflowLoadReceipt(c, result)
	}
	return result, nil
}

// Compute mandatory runtime dependencies separately from the read queue. A
// shorter optional path must not hide required descendants, even in a cycle.
func requiredWorkflowFileClosure(files map[string][]WorkflowElement, roots []string) map[string]bool {
	required := make(map[string]bool)
	queue := slices.Clone(roots)
	for len(queue) > 0 {
		file := queue[0]
		queue = queue[1:]
		if required[file] {
			continue
		}
		required[file] = true
		if file == "SKILL.md" {
			continue
		}
		for _, e := range files[file] {
			queue = append(queue, e.References...)
		}
	}
	return required
}
