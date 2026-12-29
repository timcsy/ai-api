package main

import (
	"fmt"
	"strings"
	"syscall"
	"unsafe"
)

// codexRunning: the desktop app, the editor extension and the CLI all run codex.exe.
func codexRunning() bool {
	snap, err := syscall.CreateToolhelp32Snapshot(syscall.TH32CS_SNAPPROCESS, 0)
	if err != nil {
		return false
	}
	defer syscall.CloseHandle(snap)
	var p syscall.ProcessEntry32
	p.Size = uint32(unsafe.Sizeof(p))
	for err = syscall.Process32First(snap, &p); err == nil; err = syscall.Process32Next(snap, &p) {
		if strings.EqualFold(syscall.UTF16ToString(p.ExeFile[:]), "codex.exe") {
			return true
		}
	}
	return false
}

func openBrowser(url string) error {
	verb, _ := syscall.UTF16PtrFromString("open")
	target, err := syscall.UTF16PtrFromString(url)
	if err != nil {
		return err
	}
	const showNormal = 1
	r, _, _ := syscall.NewLazyDLL("shell32.dll").NewProc("ShellExecuteW").Call(
		0, uintptr(unsafe.Pointer(verb)), uintptr(unsafe.Pointer(target)), 0, 0, showNormal)
	if r <= 32 { // documented: values above 32 mean success
		return fmt.Errorf("找不到可用的瀏覽器（%d）", r)
	}
	return nil
}

func tell(message string) {
	text, _ := syscall.UTF16PtrFromString(message)
	title, _ := syscall.UTF16PtrFromString("Codex 設定")
	const iconWarning = 0x30
	_, _, _ = syscall.NewLazyDLL("user32.dll").NewProc("MessageBoxW").Call(
		0, uintptr(unsafe.Pointer(text)), uintptr(unsafe.Pointer(title)), iconWarning)
}
