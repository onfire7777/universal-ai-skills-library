package managedruntime

import (
	"embed"
	"os"
	"path/filepath"
)

//go:embed packages/*.tgz packages/*.whl
var bundledPackages embed.FS

// Return the pinned package supplied with the binary when the checkout has
// no copy. Verify bytes before publishing, then reuse the immutable cache.
func packagePath(checkout, name, digest string) (string, error) {
	if _, err := os.Stat(checkout); !os.IsNotExist(err) {
		return checkout, err
	}
	dir, err := provision("package-"+digest, func(dst string) error {
		data, err := bundledPackages.ReadFile("packages/" + name)
		if err != nil {
			return err
		}
		target := filepath.Join(dst, name)
		if err = os.WriteFile(target, data, 0600); err != nil {
			return err
		}
		f, err := os.Open(target)
		if err != nil {
			return err
		}
		defer f.Close()
		return verified(f, digest)
	})
	if err != nil {
		return "", err
	}
	return filepath.Join(dir, name), nil
}
