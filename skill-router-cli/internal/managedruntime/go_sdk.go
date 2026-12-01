package managedruntime

import (
	"archive/tar"
	"archive/zip"
	"compress/gzip"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
)

// Extract the official Go distribution, including its compiler, sources and tools.
func extractGoSDK(f *os.File, url, dst string) error {
	var expanded int64
	write := func(name string, mode os.FileMode, src io.Reader, size int64) error {
		if !strings.HasPrefix(name, "go/") {
			return fmt.Errorf("unexpected Go SDK path")
		}
		rel, err := filepath.Localize(name)
		if err != nil || !filepath.IsLocal(rel) {
			return fmt.Errorf("invalid Go SDK path")
		}
		expanded += size
		if size < 0 || expanded > 750<<20 {
			return fmt.Errorf("Go SDK exceeds expected size")
		}
		dest := filepath.Join(dst, rel)
		if err = os.MkdirAll(filepath.Dir(dest), 0700); err != nil {
			return err
		}
		perm := os.FileMode(0600)
		if mode&0111 != 0 {
			perm = 0700
		}
		out, err := os.OpenFile(dest, os.O_CREATE|os.O_EXCL|os.O_WRONLY, perm)
		if err != nil {
			return err
		}
		_, err = io.CopyN(out, src, size)
		ce := out.Close()
		if err != nil {
			return err
		}
		return ce
	}
	if strings.HasSuffix(url, ".zip") {
		st, e := f.Stat()
		if e != nil {
			return e
		}
		z, e := zip.NewReader(f, st.Size())
		if e != nil {
			return e
		}
		for _, a := range z.File {
			if a.FileInfo().IsDir() {
				continue
			}
			if !a.Mode().IsRegular() {
				return fmt.Errorf("unexpected Go SDK file")
			}
			r, e := a.Open()
			if e != nil {
				return e
			}
			e = write(a.Name, a.Mode(), r, int64(a.UncompressedSize64))
			r.Close()
			if e != nil {
				return e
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
			a, e := tr.Next()
			if e == io.EOF {
				break
			}
			if e != nil {
				return e
			}
			if a.Typeflag == tar.TypeDir {
				continue
			}
			if a.Typeflag != tar.TypeReg {
				return fmt.Errorf("unexpected Go SDK file")
			}
			if e = write(a.Name, a.FileInfo().Mode(), tr, a.Size); e != nil {
				return e
			}
		}
	}
	return nil
}
