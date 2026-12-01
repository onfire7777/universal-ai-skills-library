package managedruntime

import (
	"archive/tar"
	"archive/zip"
	"bytes"
	"compress/gzip"
	"context"
	"crypto/sha256"
	_ "embed"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"time"

	"github.com/onfire7777/universal-ai-skills-library/skill-router-cli/internal/platform"
)

//go:embed uv-assets.json
var uvManifest []byte

type uvAsset struct {
	Name   string
	SHA256 string
}

const uvVersion = "0.12.18"

func ManagedUV(ctx context.Context) (string, error) {
	if found, err := exec.LookPath("uv"); err == nil {
		return found, nil
	}
	var assets map[string]uvAsset
	if err := json.Unmarshal(uvManifest, &assets); err != nil {
		return "", err
	}
	asset, ok := assets[runtime.GOOS+"/"+runtime.GOARCH]
	if !ok {
		return "", fmt.Errorf("no managed Python launcher for %s/%s", runtime.GOOS, runtime.GOARCH)
	}
	dir := filepath.Join(platform.ConfigDir(), "runtime", "uv-"+uvVersion)
	name := "uv"
	if runtime.GOOS == "windows" {
		name += ".exe"
	}
	target := filepath.Join(dir, name)
	if f, err := os.Stat(target); err == nil && f.Mode().IsRegular() {
		return target, nil
	}
	if err := os.MkdirAll(dir, 0700); err != nil {
		return "", err
	}
	req, err := http.NewRequestWithContext(ctx, "GET", "https://github.com/astral-sh/uv/releases/download/"+uvVersion+"/"+asset.Name, nil)
	if err != nil {
		return "", err
	}
	client := http.Client{Timeout: 2 * time.Minute}
	resp, err := client.Do(req)
	if err != nil {
		return "", err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return "", fmt.Errorf("uv download failed: %s", resp.Status)
	}
	const limit = 80 << 20
	data, err := io.ReadAll(io.LimitReader(resp.Body, limit+1))
	if err != nil {
		return "", err
	}
	checksum := sha256.Sum256(data)
	if len(data) > limit || hex.EncodeToString(checksum[:]) != asset.SHA256 {
		return "", fmt.Errorf("uv archive failed integrity check")
	}
	stream, err := uvExecutable(data, name)
	if err != nil {
		return "", err
	}
	defer stream.Close()
	tmp, err := os.CreateTemp(dir, ".uv-*")
	if err != nil {
		return "", err
	}
	defer os.Remove(tmp.Name())
	n, err := io.Copy(tmp, io.LimitReader(stream, 200<<20))
	if err == nil && (n == 0 || n >= 200<<20) {
		err = fmt.Errorf("invalid uv executable size")
	}
	if err == nil {
		err = tmp.Chmod(0700)
	}
	closeErr := tmp.Close()
	if err != nil {
		return "", err
	}
	if closeErr != nil {
		return "", closeErr
	}
	if err = os.Rename(tmp.Name(), target); err != nil {
		if f, e := os.Stat(target); e == nil && f.Mode().IsRegular() {
			return target, nil
		}
		return "", err
	}
	return target, nil
}

func uvExecutable(data []byte, name string) (io.ReadCloser, error) {
	if name == "uv.exe" {
		z, err := zip.NewReader(bytes.NewReader(data), int64(len(data)))
		if err != nil {
			return nil, err
		}
		for _, entry := range z.File {
			if filepath.Base(entry.Name) == name && entry.Mode().IsRegular() {
				return entry.Open()
			}
		}
	} else {
		g, err := gzip.NewReader(bytes.NewReader(data))
		if err != nil {
			return nil, err
		}
		t := tar.NewReader(g)
		for {
			hdr, err := t.Next()
			if err == io.EOF {
				break
			}
			if err != nil {
				g.Close()
				return nil, err
			}
			if hdr.Typeflag == tar.TypeReg && filepath.Base(hdr.Name) == name {
				return struct {
					io.Reader
					io.Closer
				}{t, g}, nil
			}
		}
		g.Close()
	}
	return nil, fmt.Errorf("official uv archive lacks %s", name)
}
