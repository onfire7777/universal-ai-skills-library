//go:build !windows

package skills

import (
	"os"
	"os/exec"
	"syscall"
)

func detachPlanWorker(cmd *exec.Cmd) {
	cmd.SysProcAttr = &syscall.SysProcAttr{Setsid: true}
}

func lockPlanDispatch(f *os.File) error {
	return syscall.Flock(int(f.Fd()), syscall.LOCK_EX|syscall.LOCK_NB)
}
