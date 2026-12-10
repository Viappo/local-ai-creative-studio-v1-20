//go:build windows

package main

import (
	"os/exec"
	"strconv"
	"syscall"
	"unsafe"
)

const createNoWindow = 0x08000000

var (
	kernel32               = syscall.NewLazyDLL("kernel32.dll")
	procCreateJobObject    = kernel32.NewProc("CreateJobObjectW")
	procSetInformationJob  = kernel32.NewProc("SetInformationJobObject")
	procAssignProcessToJob = kernel32.NewProc("AssignProcessToJobObject")
	procOpenProcess        = kernel32.NewProc("OpenProcess")
	procQueryImageName     = kernel32.NewProc("QueryFullProcessImageNameW")
	procGetExitCode        = kernel32.NewProc("GetExitCodeProcess")
	jobHandle              uintptr
)

// I processi figli non aprono finestre di console proprie.
func hideWindow(cmd *exec.Cmd) {
	cmd.SysProcAttr = &syscall.SysProcAttr{HideWindow: true, CreationFlags: createNoWindow}
}

// newConsole: finestra di console propria e visibile (riparazione di ComfyUI con il suo avanzamento).
func newConsole(cmd *exec.Cmd) {
	cmd.SysProcAttr = &syscall.SysProcAttr{CreationFlags: 0x00000010} // CREATE_NEW_CONSOLE
}

// Job Object con KILL_ON_JOB_CLOSE: se il launcher viene chiuso o termina in modo anomalo,
// Windows termina automaticamente tutti i processi figli (nessun processo orfano).
type ioCounters struct{ a, b, c, d, e, f uint64 }
type basicLimit struct {
	PerProcessUserTimeLimit int64
	PerJobUserTimeLimit     int64
	LimitFlags              uint32
	MinimumWorkingSetSize   uintptr
	MaximumWorkingSetSize   uintptr
	ActiveProcessLimit      uint32
	Affinity                uintptr
	PriorityClass           uint32
	SchedulingClass         uint32
}
type extendedLimit struct {
	Basic                 basicLimit
	IoInfo                ioCounters
	ProcessMemoryLimit    uintptr
	JobMemoryLimit        uintptr
	PeakProcessMemoryUsed uintptr
	PeakJobMemoryUsed     uintptr
}

func initJob() {
	h, _, _ := procCreateJobObject.Call(0, 0)
	if h == 0 {
		return
	}
	var info extendedLimit
	info.Basic.LimitFlags = 0x2000 // JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
	r, _, _ := procSetInformationJob.Call(h, 9, uintptr(unsafe.Pointer(&info)), unsafe.Sizeof(info))
	if r == 0 {
		return
	}
	jobHandle = h
}

func attachToJob(cmd *exec.Cmd) {
	if jobHandle == 0 || cmd.Process == nil {
		return
	}
	const processAllAccess = 0x1F0FFF
	ph, _, _ := procOpenProcess.Call(processAllAccess, 0, uintptr(cmd.Process.Pid))
	if ph == 0 {
		return
	}
	procAssignProcessToJob.Call(jobHandle, ph)
	syscall.CloseHandle(syscall.Handle(ph))
}

func killTree(pid int) {
	c := exec.Command("taskkill", "/T", "/F", "/PID", strconv.Itoa(pid))
	hideWindow(c)
	_ = c.Run()
}

const processQueryLimitedInformation = 0x1000

func processAlive(pid int) bool {
	if pid <= 0 {
		return false
	}
	h, _, _ := procOpenProcess.Call(processQueryLimitedInformation, 0, uintptr(pid))
	if h == 0 {
		return false
	}
	defer syscall.CloseHandle(syscall.Handle(h))
	var code uint32
	r, _, _ := procGetExitCode.Call(h, uintptr(unsafe.Pointer(&code)))
	return r != 0 && code == 259 // STILL_ACTIVE
}

// processImage: percorso completo dell'eseguibile di un processo (per riconoscere i processi orfani dello Studio).
func processImage(pid int) string {
	h, _, _ := procOpenProcess.Call(processQueryLimitedInformation, 0, uintptr(pid))
	if h == 0 {
		return ""
	}
	defer syscall.CloseHandle(syscall.Handle(h))
	buf := make([]uint16, 1024)
	size := uint32(len(buf))
	r, _, _ := procQueryImageName.Call(h, 0, uintptr(unsafe.Pointer(&buf[0])), uintptr(unsafe.Pointer(&size)))
	if r == 0 {
		return ""
	}
	return syscall.UTF16ToString(buf[:size])
}

// processCommand: su Windows basta il percorso dell'eseguibile (i venv hanno il proprio python.exe).
func processCommand(pid int) string { return "" }

func forceKill(pid int) { killTree(pid) } // taskkill /F e gia forzato
