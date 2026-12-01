package managedruntime

import (
	"archive/tar"
	"compress/gzip"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/platform"
	"io"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"time"
)

type asset struct{ file, sha string }

// Build each immutable release in a sibling directory and publish it atomically.
// Concurrent first use may finish the same verified build in either order.
func provision(name string, build func(string) error) (string, error) {
	cache := filepath.Join(platform.ConfigDir(), "runtimes")
	dest := filepath.Join(cache, name)
	ready := func() bool {
		data, e := os.ReadFile(filepath.Join(dest, ".ready"))
		return e == nil && string(data) == name
	}
	if ready() {
		return dest, nil
	}
	if err := os.MkdirAll(cache, 0700); err != nil {
		return "", err
	}
	tmp, err := os.MkdirTemp(cache, ".stage-")
	if err != nil {
		return "", err
	}
	defer os.RemoveAll(tmp)
	if err = build(tmp); err != nil {
		return "", err
	}
	if err = os.WriteFile(filepath.Join(tmp, ".ready"), []byte(name), 0600); err != nil {
		return "", err
	}
	if err = os.Rename(tmp, dest); err != nil && !ready() {
		return "", err
	}
	return dest, nil
}
func verified(f *os.File, digest string) error {
	if _, err := f.Seek(0, io.SeekStart); err != nil {
		return err
	}
	h := sha256.New()
	if _, err := io.Copy(h, f); err != nil {
		return err
	}
	if hex.EncodeToString(h.Sum(nil)) != digest {
		return fmt.Errorf("publisher release failed its SHA-256 check")
	}
	_, err := f.Seek(0, 0)
	return err
}
func unpack(f *os.File, dst string, nodeOnly bool) error {
	gz, err := gzip.NewReader(f)
	if err != nil {
		return err
	}
	defer gz.Close()
	tr := tar.NewReader(gz)
	var total int64
	found := false
	for {
		h, err := tr.Next()
		if err == io.EOF {
			break
		}
		if err != nil {
			return err
		}
		if nodeOnly && !strings.HasSuffix(h.Name, "/bin/node") {
			continue
		}
		if h.Typeflag != tar.TypeReg {
			return fmt.Errorf("unexpected runtime archive member")
		}
		local, err := filepath.Localize(h.Name)
		if err != nil || !filepath.IsLocal(local) {
			return fmt.Errorf("invalid runtime archive path")
		}
		if nodeOnly {
			local = "node"
			found = true
		}
		total += h.Size
		if total > 250<<20 {
			return fmt.Errorf("runtime exceeds expected size")
		}
		path := filepath.Join(dst, local)
		if err = os.MkdirAll(filepath.Dir(path), 0700); err != nil {
			return err
		}
		out, err := os.OpenFile(path, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0700)
		if err != nil {
			return err
		}
		_, err = io.CopyN(out, tr, h.Size)
		ce := out.Close()
		if err != nil {
			return err
		}
		if ce != nil {
			return ce
		}
	}
	if nodeOnly && !found {
		return fmt.Errorf("official Node executable missing")
	}
	return nil
}
func GSDRoot() (string, error) {
	return provision("gsd-1.17.0-"+gsdDigest[:12], func(dst string) error {
		const name = "gsd-core-1.17.0.tgz"
		archive, err := packagePath(filepath.Join(platform.RepoDir(), "skills", "gsd-stats", "runtime", name), name, gsdDigest)
		if err != nil {
			return err
		}
		f, err := os.Open(archive)
		if err != nil {
			return err
		}
		defer f.Close()
		if err = verified(f, gsdDigest); err != nil {
			return err
		}
		return unpack(f, dst, false)
	})
}
func nodeAtLeast(ctx context.Context, majorRequired, minorRequired int) (string, error) {
	if bin, err := exec.LookPath("node"); err == nil {
		b, e := exec.CommandContext(ctx, bin, "--version").Output()
		parts := strings.Split(strings.TrimPrefix(strings.TrimSpace(string(b)), "v"), ".")
		major, parse := strconv.Atoi(parts[0])
		minor := 0
		if len(parts) > 1 {
			minor, _ = strconv.Atoi(parts[1])
		}
		if e == nil && parse == nil && (major > majorRequired || major == majorRequired && minor >= minorRequired) {
			return bin, nil
		}
	}
	a, ok := nodeAssets[runtime.GOOS+"/"+runtime.GOARCH]
	if !ok {
		return "", fmt.Errorf("no reviewed Node runtime for %s/%s", runtime.GOOS, runtime.GOARCH)
	}
	name := "node"
	if runtime.GOOS == "windows" {
		name = "node.exe"
	}
	root, err := provision("node-"+nodeVersion+"-"+runtime.GOOS+"-"+runtime.GOARCH, func(dst string) error {
		req, err := http.NewRequestWithContext(ctx, "GET", "https://nodejs.org/dist/"+nodeVersion+"/"+a.file, nil)
		if err != nil {
			return err
		}
		req.Header.Set("Accept-Encoding", "identity")
		client := http.Client{Timeout: 3 * time.Minute}
		resp, err := client.Do(req)
		if err != nil {
			return err
		}
		defer resp.Body.Close()
		if resp.StatusCode != 200 {
			return fmt.Errorf("Node publisher returned %s", resp.Status)
		}
		f, err := os.CreateTemp(dst, ".download-")
		if err != nil {
			return err
		}
		path := f.Name()
		defer os.Remove(path)
		defer f.Close()
		n, err := io.Copy(f, io.LimitReader(resp.Body, (175<<20)+1))
		if err != nil {
			return err
		}
		if n > 175<<20 {
			return fmt.Errorf("unexpected Node download size")
		}
		if err = verified(f, a.sha); err != nil {
			return err
		}
		if runtime.GOOS != "windows" {
			return unpack(f, dst, true)
		}
		out, err := os.OpenFile(filepath.Join(dst, name), os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0700)
		if err != nil {
			return err
		}
		defer out.Close()
		_, err = io.Copy(out, f)
		return err
	})
	if err != nil {
		return "", err
	}
	return filepath.Join(root, name), nil
}
func gsdCommand(ctx context.Context, args []string) (*exec.Cmd, error) {
	for _, a := range args {
		v := strings.ToLower(a)
		if strings.Contains(v, "gbrain") || strings.Contains(v, "mempalace") {
			return nil, fmt.Errorf("the router uses Mnemosyne for memory")
		}
	}
	root, err := GSDRoot()
	if err != nil {
		return nil, err
	}
	bin, err := nodeAtLeast(ctx, 22, 0)
	if err != nil {
		return nil, err
	}
	c := exec.CommandContext(ctx, bin, append([]string{filepath.Join(root, "gsd-core", "bin", "gsd-tools.cjs")}, args...)...)
	c.Env = append(os.Environ(), "RUNTIME_DIR="+root)
	if len(args) > 0 && args[0] == "graphify" {
		graph, e := CLICommand(ctx, "graphify")
		if e != nil {
			return nil, e
		}
		withRuntimePath(c, graph.Path)
	}
	return c, nil
}

func RunGSD(ctx context.Context, args []string, in io.Reader, out, diagnostics io.Writer) error {
	c, e := gsdCommand(ctx, args)
	if e != nil {
		return e
	}
	c.Stdin = in
	c.Stdout = out
	c.Stderr = diagnostics
	return c.Run()
}
