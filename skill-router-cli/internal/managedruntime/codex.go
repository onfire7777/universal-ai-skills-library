package managedruntime

import (
	"archive/tar"
	"compress/gzip"
	"context"
	"crypto/sha512"
	_ "embed"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/platform"
	"io"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"time"
)

//go:embed codex-assets.json
var codexRelease []byte

const codexVersion = "0.172.0"

type codexAsset struct{ URL, Integrity, Target string }

// CodexHost prefers the user's signed-in client. On an empty machine the router
// stages the complete official platform runtime in its private, immutable cache.
func CodexHost(ctx context.Context) (string, error) {
	if home := os.Getenv("CODEX_HOME"); home != "" {
		if !filepath.IsAbs(home) {
			return "", fmt.Errorf("CODEX_HOME must be an absolute directory")
		}
		if err := os.MkdirAll(home, 0700); err != nil {
			return "", err
		}
	}
	if bin, err := exec.LookPath("codex"); err == nil {
		return bin, nil
	}
	var assets map[string]codexAsset
	if err := json.Unmarshal(codexRelease, &assets); err != nil {
		return "", err
	}
	a, ok := assets[runtime.GOOS+"/"+runtime.GOARCH]
	if !ok {
		return "", fmt.Errorf("no publisher Codex runtime for %s/%s", runtime.GOOS, runtime.GOARCH)
	}
	root, err := provision("codex-"+codexVersion+"-"+runtime.GOOS+"-"+runtime.GOARCH, func(dst string) error { return fetchCodex(ctx, dst, a) })
	if err != nil {
		return "", err
	}
	name := "codex"
	if runtime.GOOS == "windows" {
		name += ".exe"
	}
	bin := filepath.Join(root, "bin", name)
	if _, err := os.Stat(bin); err != nil {
		return "", err
	}
	return bin, nil
}

func fetchCodex(ctx context.Context, dst string, a codexAsset) error {
	req, err := http.NewRequestWithContext(ctx, "GET", a.URL, nil)
	if err != nil {
		return err
	}
	req.Header.Set("Accept-Encoding", "identity")
	client := http.Client{Timeout: 4 * time.Minute}
	res, err := client.Do(req)
	if err != nil {
		return err
	}
	defer res.Body.Close()
	if res.StatusCode != 200 {
		return fmt.Errorf("Codex publisher returned %s", res.Status)
	}
	f, err := os.CreateTemp(dst, ".publisher-")
	if err != nil {
		return err
	}
	defer os.Remove(f.Name())
	defer f.Close()
	h := sha512.New()
	const limit = 350 << 20
	n, err := io.Copy(io.MultiWriter(f, h), io.LimitReader(res.Body, limit+1))
	if err != nil {
		return err
	}
	if n > limit || "sha512-"+base64.StdEncoding.EncodeToString(h.Sum(nil)) != a.Integrity {
		return fmt.Errorf("Codex publisher archive failed integrity verification")
	}
	if _, err = f.Seek(0, io.SeekStart); err != nil {
		return err
	}
	gz, err := gzip.NewReader(f)
	if err != nil {
		return err
	}
	defer gz.Close()
	tr := tar.NewReader(gz)
	prefix := "package/vendor/" + a.Target + "/"
	var total int64
	executable := "bin/codex"
	if runtime.GOOS == "windows" {
		executable += ".exe"
	}
	found := false
	for {
		hd, err := tr.Next()
		if err == io.EOF {
			break
		}
		if err != nil {
			return err
		}
		rel, ok := strings.CutPrefix(hd.Name, prefix)
		if !ok || hd.Typeflag == tar.TypeDir {
			continue
		}
		local, err := filepath.Localize(rel)
		if err != nil || !filepath.IsLocal(local) || hd.Typeflag != tar.TypeReg {
			return fmt.Errorf("invalid Codex archive member")
		}
		total += hd.Size
		if total > 650<<20 {
			return fmt.Errorf("Codex archive exceeds expected size")
		}
		file := filepath.Join(dst, local)
		if err = os.MkdirAll(filepath.Dir(file), 0700); err != nil {
			return err
		}
		perm := os.FileMode(0600)
		if hd.Mode&0111 != 0 || rel == executable {
			perm = 0700
		}
		out, err := os.OpenFile(file, os.O_CREATE|os.O_EXCL|os.O_WRONLY, perm)
		if err != nil {
			return err
		}
		_, err = io.CopyN(out, tr, hd.Size)
		ce := out.Close()
		if err != nil {
			return err
		}
		if ce != nil {
			return ce
		}
		if rel == executable {
			found = true
		}
	}
	if !found {
		return fmt.Errorf("Codex archive lacks its official entrypoint")
	}
	return nil
}

// InstalledCodex returns an existing managed client without starting an installation.
func InstalledCodex() (string, error) {
	name := "codex"
	if runtime.GOOS == "windows" {
		name += ".exe"
	}
	bin := filepath.Join(platform.ConfigDir(), "runtimes", "codex-"+codexVersion+"-"+runtime.GOOS+"-"+runtime.GOARCH, "bin", name)
	fi, err := os.Stat(bin)
	if err != nil {
		return "", err
	}
	if !fi.Mode().IsRegular() {
		return "", fmt.Errorf("invalid Codex executable")
	}
	return bin, nil
}
