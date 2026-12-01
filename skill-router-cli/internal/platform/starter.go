package platform

import (
	"archive/zip"
	"bytes"
	"crypto/sha256"
	_ "embed"
	"fmt"
	"io"
	"os"
	"path/filepath"
)

//go:embed starter.zip
var starter []byte
var starterRevision = fmt.Sprintf("%x", sha256.Sum256(starter))[:20]

// Publish a complete, version-specific directory atomically. A second process
// may finish the identical extraction while the first is still reading files.
func starterDir() (string, error) {
	parent := filepath.Join(ConfigDir(), "starter")
	dest := filepath.Join(parent, starterRevision)
	if isRepoDir(dest) {
		return dest, nil
	}
	if err := os.MkdirAll(parent, 0700); err != nil {
		return "", err
	}
	temp, err := os.MkdirTemp(parent, "unpack-")
	if err != nil {
		return "", err
	}
	defer os.RemoveAll(temp)
	zr, err := zip.NewReader(bytes.NewReader(starter), int64(len(starter)))
	if err != nil {
		return "", err
	}
	for _, f := range zr.File {
		if !filepath.IsLocal(filepath.FromSlash(f.Name)) {
			return "", fmt.Errorf("invalid starter file %q", f.Name)
		}
		target := filepath.Join(temp, filepath.FromSlash(f.Name))
		if err = os.MkdirAll(filepath.Dir(target), 0700); err != nil {
			return "", err
		}
		in, err := f.Open()
		if err != nil {
			return "", err
		}
		data, err := io.ReadAll(in)
		in.Close()
		if err != nil {
			return "", err
		}
		if err = os.WriteFile(target, data, 0600); err != nil {
			return "", err
		}
	}
	if err = os.Rename(temp, dest); err != nil && !isRepoDir(dest) {
		return "", err
	}
	return dest, nil
}
