//go:build !windows

package main

import (
	"bytes"
	"os"
	"os/exec"
	"strconv"
	"syscall"
)

func hideWindow(cmd *exec.Cmd) { cmd.SysProcAttr = &syscall.SysProcAttr{Setpgid: true} }
func initJob()                 {}
func newConsole(*exec.Cmd)     {}
func attachToJob(*exec.Cmd)    {}

func killTree(pid int) {
	_ = syscall.Kill(-pid, syscall.SIGTERM)
	_ = syscall.Kill(pid, syscall.SIGTERM)
}

func forceKill(pid int) {
	_ = syscall.Kill(-pid, syscall.SIGKILL)
	_ = syscall.Kill(pid, syscall.SIGKILL)
}

func processAlive(pid int) bool {
	if pid <= 0 {
		return false
	}
	if b, err := os.ReadFile("/proc/" + strconv.Itoa(pid) + "/stat"); err == nil {
		// gli zombie (stato Z) non contano come vivi
		for i := len(b) - 1; i > 0; i-- {
			if b[i] == ')' {
				return i+2 < len(b) && b[i+2] != 'Z'
			}
		}
	}
	return syscall.Kill(pid, 0) == nil
}

func processImage(pid int) string {
	p, err := os.Readlink("/proc/" + strconv.Itoa(pid) + "/exe")
	if err != nil {
		return ""
	}
	return p
}

// processCommand: riga di comando del processo (argomenti separati da spazi).
func processCommand(pid int) string {
	b, err := os.ReadFile("/proc/" + strconv.Itoa(pid) + "/cmdline")
	if err != nil {
		return ""
	}
	return string(bytes.ReplaceAll(bytes.TrimRight(b, "\x00"), []byte{0}, []byte{' '}))
}
