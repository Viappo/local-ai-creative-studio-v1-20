//go:build !windows

package main

import (
	"os/exec"
	"syscall"
)

func hideWindow(cmd *exec.Cmd) { cmd.SysProcAttr = &syscall.SysProcAttr{Setpgid: true} }
func initJob()                 {}
func attachToJob(*exec.Cmd)    {}
func killTree(pid int)         { _ = syscall.Kill(-pid, syscall.SIGTERM) }
