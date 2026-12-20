package managedruntime

import (
	"archive/tar"
	"archive/zip"
	"compress/gzip"
	"context"
	"crypto/sha256"
	"embed"
	"encoding/json"
	"fmt"
	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/platform"
	"io"
	"io/fs"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"time"
)

//go:embed cli-assets.json npm/*/*.json
var cliFiles embed.FS

type releaseAsset struct {
	URL    string
	SHA256 string
}
type releaseCLI struct {
	Version string
	Assets  map[string]releaseAsset
}
type npmCLI struct{ pkg, entry string }

var npmCommands = map[string]npmCLI{
	"excalidraw": {"excalidraw", "dist/main.js"},
	"wrangler":   {"wrangler", "bin/wrangler.js"},
	"vercel":     {"vercel", "bin/vercel"},
	"firecrawl":  {"firecrawl-cli", "dist/launcher.js"},
}

func releaseCLIs() (map[string]releaseCLI, error) {
	b, err := cliFiles.ReadFile("cli-assets.json")
	if err != nil {
		return nil, err
	}
	var releases map[string]releaseCLI
	err = json.Unmarshal(b, &releases)
	return releases, err
}

// CLICommand preserves native arguments and existing publisher credentials.
// Only publisher releases explicitly pinned in the distribution are acquired.
func CLICommand(ctx context.Context, name string, args ...string) (*exec.Cmd, error) {
	if name == "gsd-run" {
		return gsdCommand(ctx, args)
	}
	if bin, e := exec.LookPath(name); e == nil {
		return exec.CommandContext(ctx, bin, args...), nil
	}
	if name == "graphify" {
		return graphifyCommand(ctx, args)
	}
	if name == "node" {
		bin, e := nodeAtLeast(ctx, 22, 0)
		if e != nil {
			return nil, e
		}
		return exec.CommandContext(ctx, bin, args...), nil
	}
	if name == "nlm" {
		return NotebookCommand(ctx, name, args...)
	}
	if name == "codex" {
		bin, e := CodexHost(ctx)
		if e != nil {
			return nil, e
		}
		return exec.CommandContext(ctx, bin, args...), nil
	}
	if pkg, ok := npmCommands[name]; ok {
		return npmCommand(ctx, pkg, args)
	}
	releases, e := releaseCLIs()
	if e != nil {
		return nil, e
	}
	release, ok := releases[name]
	if !ok {
		return nil, fmt.Errorf("executable %q is unavailable and has no verified managed publisher release", name)
	}
	asset, ok := release.Assets[runtime.GOOS+"/"+runtime.GOARCH]
	if !ok {
		return nil, fmt.Errorf("%s has no verified publisher release for %s/%s", name, runtime.GOOS, runtime.GOARCH)
	}
	filename := name
	if runtime.GOOS == "windows" {
		filename += ".exe"
	}
	root, e := provision(name+"-"+release.Version+"-"+asset.SHA256[:12], func(dst string) error {
		return withArchive(ctx, dst, asset, 220<<20, func(f *os.File) error {
			if name == "jq" {
				out, e := os.OpenFile(filepath.Join(dst, filename), os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0700)
				if e != nil {
					return e
				}
				_, e = io.Copy(out, f)
				ce := out.Close()
				if e != nil {
					return e
				}
				return ce
			}
			if name == "go" {
				return extractGoSDK(f, asset.URL, dst)
			}
			return extractBinary(f, asset.URL, dst, filename)
		})
	})
	if e != nil {
		return nil, e
	}
	if name == "go" {
		return exec.CommandContext(ctx, filepath.Join(root, "go", "bin", filename), args...), nil
	}
	return exec.CommandContext(ctx, filepath.Join(root, filename), args...), nil
}

func withArchive(ctx context.Context, dst string, a releaseAsset, limit int64, consume func(*os.File) error) error {
	ctx, cancel := context.WithTimeout(ctx, 3*time.Minute)
	defer cancel()
	req, e := http.NewRequestWithContext(ctx, "GET", a.URL, nil)
	if e != nil {
		return e
	}
	req.Header.Set("Accept-Encoding", "identity")
	resp, e := http.DefaultClient.Do(req)
	if e != nil {
		return e
	}
	defer resp.Body.Close()
	if resp.StatusCode != 200 {
		return fmt.Errorf("publisher returned %s", resp.Status)
	}
	f, e := os.CreateTemp(dst, ".release-")
	if e != nil {
		return e
	}
	defer os.Remove(f.Name())
	defer f.Close()
	n, e := io.Copy(f, io.LimitReader(resp.Body, limit+1))
	if e != nil {
		return e
	}
	if n > limit {
		return fmt.Errorf("publisher archive exceeds expected size")
	}
	if e = verified(f, a.SHA256); e != nil {
		return e
	}
	return consume(f)
}

func extractBinary(f *os.File, url, dst, name string) error {
	write := func(r io.Reader) error {
		out, e := os.OpenFile(filepath.Join(dst, name), os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0700)
		if e != nil {
			return e
		}
		const limit = 512 << 20
		n, e := io.Copy(out, io.LimitReader(r, limit+1))
		ce := out.Close()
		if e != nil {
			return e
		}
		if n > limit {
			return fmt.Errorf("publisher binary exceeds expected size")
		}
		return ce
	}
	if strings.HasSuffix(url, ".zip") {
		info, e := f.Stat()
		if e != nil {
			return e
		}
		z, e := zip.NewReader(f, info.Size())
		if e != nil {
			return e
		}
		for _, entry := range z.File {
			if entry.Mode().IsRegular() && filepath.Base(filepath.FromSlash(entry.Name)) == name {
				r, e := entry.Open()
				if e != nil {
					return e
				}
				defer r.Close()
				return write(r)
			}
		}
	} else {
		gz, e := gzip.NewReader(f)
		if e != nil {
			return e
		}
		defer gz.Close()
		tr := tar.NewReader(gz)
		for {
			h, e := tr.Next()
			if e == io.EOF {
				break
			}
			if e != nil {
				return e
			}
			if h.Typeflag == tar.TypeReg && filepath.Base(filepath.FromSlash(h.Name)) == name {
				return write(tr)
			}
		}
	}
	return fmt.Errorf("publisher archive lacks %s", name)
}

func withRuntimePath(cmd *exec.Cmd, node string) {
	env := cmd.Environ()
	for i, v := range env {
		k, val, ok := strings.Cut(v, "=")
		if ok && strings.EqualFold(k, "PATH") {
			env[i] = k + "=" + filepath.Dir(node) + string(os.PathListSeparator) + val
			cmd.Env = env
			return
		}
	}
	cmd.Env = append(env, "PATH="+filepath.Dir(node))
}

func (p npmCLI) entryPath(root string) (string, error) {
	if p.pkg != "vercel" {
		entry := filepath.Join(root, "node_modules", p.pkg, p.entry)
		_, err := os.Stat(entry)
		return entry, err
	}

	// Pin Vercel's native packages directly. npm selects one by OS, CPU and
	// libc, without pulling in the JS fallback for non-router platforms.
	pattern := "node_modules/@vercel/vc-native-*/" + p.entry
	if runtime.GOOS == "windows" {
		pattern += ".exe"
	}
	matches, err := fs.Glob(os.DirFS(root), pattern)
	if err != nil {
		return "", err
	}
	if len(matches) != 1 {
		return "", fmt.Errorf("expected one native Vercel CLI for %s/%s, found %d; a local vercel on PATH takes precedence", runtime.GOOS, runtime.GOARCH, len(matches))
	}
	return filepath.Join(root, matches[0]), nil
}

func npmCommand(ctx context.Context, p npmCLI, args []string) (*exec.Cmd, error) {
	node, e := nodeAtLeast(ctx, 24, 15)
	if e != nil {
		return nil, e
	}
	lock, e := cliFiles.ReadFile("npm/" + p.pkg + "/package-lock.json")
	if e != nil {
		return nil, e
	}
	root, e := provision(npmCacheName(p, lock), func(dst string) error {
		npm, e := provision("npm-12.2.3", func(cache string) error {
			a := releaseAsset{"https://registry.npmjs.org/npm/-/npm-12.2.3.tgz", "fa0711dd513fa1386bbad3962a292cb813461cb57dedf07d6eb7efe76dffe897"}
			return withArchive(ctx, cache, a, 12<<20, func(f *os.File) error { return unpack(f, cache, false) })
		})
		if e != nil {
			return e
		}
		manifest, e := cliFiles.ReadFile("npm/" + p.pkg + "/package.json")
		if e != nil {
			return e
		}
		if e = os.WriteFile(filepath.Join(dst, "package.json"), manifest, 0600); e != nil {
			return e
		}
		if e = os.WriteFile(filepath.Join(dst, "package-lock.json"), lock, 0600); e != nil {
			return e
		}
		install := exec.CommandContext(ctx, node, filepath.Join(npm, "package", "bin", "npm-cli.js"), "ci", "--ignore-scripts", "--no-audit", "--no-fund", "--registry=https://registry.npmjs.org")
		if p.pkg == "vercel" {
			// Always install for this host, even in a cross-compilation environment.
			install.Args = append(install.Args, "--include=optional", "--os=", "--cpu=", "--libc=")
		}
		install.Dir = dst
		withRuntimePath(install, node)
		if e = install.Run(); e != nil {
			return fmt.Errorf("preparing the pinned %s dependencies: %w", p.pkg, e)
		}
		_, e = p.entryPath(dst)
		return e
	})
	if e != nil {
		return nil, e
	}
	entry, e := p.entryPath(root)
	if e != nil {
		return nil, e
	}
	if p.pkg != "vercel" {
		args = append([]string{entry}, args...)
		entry = node
	}
	cmd := exec.CommandContext(ctx, entry, args...)
	withRuntimePath(cmd, node)
	return cmd, nil
}

func npmCacheName(p npmCLI, lock []byte) string {
	digest := sha256.Sum256(lock)
	return fmt.Sprintf("cli-%s-%x-%s-%s", p.pkg, digest[:6], runtime.GOOS, runtime.GOARCH)
}

// CLIProvisioned checks cache markers without fetching a runtime during a bulk audit.
func CLIProvisioned(name string) bool {
	if _, e := exec.LookPath(name); e == nil {
		return true
	}
	if name == "codex" {
		_, e := InstalledCodex()
		return e == nil
	}
	var key string
	if pkg, ok := npmCommands[name]; ok {
		b, e := cliFiles.ReadFile("npm/" + pkg.pkg + "/package-lock.json")
		if e != nil {
			return false
		}
		key = npmCacheName(pkg, b)
	} else {
		releases, e := releaseCLIs()
		if e != nil {
			return false
		}
		r, ok := releases[name]
		if !ok {
			return false
		}
		a, ok := r.Assets[runtime.GOOS+"/"+runtime.GOARCH]
		if !ok {
			return false
		}
		key = name + "-" + r.Version + "-" + a.SHA256[:12]
	}
	b, e := os.ReadFile(filepath.Join(platform.ConfigDir(), "runtimes", key, ".ready"))
	return e == nil && string(b) == key
}
