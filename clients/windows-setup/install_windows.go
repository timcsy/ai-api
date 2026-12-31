package main

import (
	"bytes"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"syscall"
	"time"
	"unsafe"
)

// Only an administrator may install Codex: its package holds a system service.
// So this program starts itself once more with that right, for this one job, and
// that copy trusts nothing it is told: it checks the package again and keeps
// others from changing it until Windows is done.
const installOnly = "--install-codex"

const (
	exitNoPackage = 2
	exitRefused   = 3
	exitNoAdmin   = 5
)

// By full path, so that a file next to this program cannot take its place.
var wintrust = syscall.NewLazyDLL(system("wintrust.dll"))

func full(err error) bool {
	const diskFull, handleDiskFull = syscall.Errno(112), syscall.Errno(39)
	return errors.Is(err, diskFull) || errors.Is(err, handleDiskFull)
}

func (d *windowsDesktop) Machine() string {
	const arm64 = 0xAA64
	var emulated, native uint16
	self, _ := syscall.GetCurrentProcess()
	_, _, _ = kernel32.NewProc("IsWow64Process2").Call(uintptr(self), uintptr(unsafe.Pointer(&emulated)), uintptr(unsafe.Pointer(&native)))
	if native == arm64 {
		return "arm64"
	}
	return "x64"
}

// CodexVersion reads it from the package's full name: name_version_machine__publisher.
func (d *windowsDesktop) CodexVersion() string {
	var count, length uint32
	ask := kernel32.NewProc("GetPackagesByPackageFamily")
	family := uintptr(unsafe.Pointer(utf16(codexFamily)))
	_, _, _ = ask.Call(family, uintptr(unsafe.Pointer(&count)), 0, uintptr(unsafe.Pointer(&length)), 0)
	if count == 0 || length == 0 {
		return runningVersion()
	}
	names, text := make([]*uint16, count), make([]uint16, length)
	if r, _, _ := ask.Call(uintptr(unsafe.Pointer(utf16(codexFamily))), uintptr(unsafe.Pointer(&count)), uintptr(unsafe.Pointer(&names[0])),
		uintptr(unsafe.Pointer(&length)), uintptr(unsafe.Pointer(&text[0]))); r != 0 {
		return ""
	}
	newest := ""
	for _, name := range strings.Split(string(syscallText(text)), "\x00") {
		if parts := strings.Split(name, "_"); len(parts) > 2 && older(newest, parts[1]) {
			newest = parts[1]
		}
	}
	return newest
}

// runningVersion believes a Codex that runs, whatever Windows' list says.
func runningVersion() string {
	for _, p := range codexProcesses() {
		if _, name, ok := strings.Cut(strings.ToLower(p.path), codexPackage); ok && p.app {
			v, _, _ := strings.Cut(name, "_")
			return v
		}
	}
	return ""
}

// Report names the installers that run now, of whoever they are.
func (d *windowsDesktop) Report() string {
	major, minor, build := uint32(0), uint32(0), uint32(0)
	syscall.NewLazyDLL("ntdll.dll").NewProc("RtlGetNtVersionNumbers").Call(uintptr(unsafe.Pointer(&major)), uintptr(unsafe.Pointer(&minor)), uintptr(unsafe.Pointer(&build)))
	said := fmt.Sprintf("Windows %d.%d.%d %s, processes:", major, minor, build&0xFFFF, d.Machine())
	snap, err := syscall.CreateToolhelp32Snapshot(syscall.TH32CS_SNAPPROCESS, 0)
	if err != nil {
		return said
	}
	defer syscall.CloseHandle(snap)
	var p syscall.ProcessEntry32
	p.Size = uint32(unsafe.Sizeof(p))
	for err = syscall.Process32First(snap, &p); err == nil; err = syscall.Process32Next(snap, &p) {
		name := strings.ToLower(syscall.UTF16ToString(p.ExeFile[:]))
		for _, known := range []string{"dism", "codex", "chatgpt", "appinstaller", "consent", "tiworker", "msiexec", "powershell"} {
			if strings.HasPrefix(name, known) {
				said += fmt.Sprintf(" %s(%d<%d)", name, p.ProcessID, p.ParentProcessID)
			}
		}
	}
	return said
}

// syscallText keeps the zeros between several names.
func syscallText(u []uint16) []rune {
	r := make([]rune, len(u))
	for i, c := range u {
		r[i] = rune(c)
	}
	return r
}

func hidden(name string, args ...string) *exec.Cmd {
	const noWindow = 0x08000000
	cmd := exec.Command(name, args...)
	cmd.SysProcAttr = &syscall.SysProcAttr{CreationFlags: noWindow}
	return cmd
}

func system(parts ...string) string {
	dir := make([]uint16, syscall.MAX_PATH)
	_, _, _ = kernel32.NewProc("GetSystemDirectoryW").Call(uintptr(unsafe.Pointer(&dir[0])), uintptr(len(dir)))
	return filepath.Join(append([]string{syscall.UTF16ToString(dir)}, parts...)...)
}

// RegisterCodex needs no administrator once the package is on the computer.
func (d *windowsDesktop) RegisterCodex() error {
	cmd := hidden(system("WindowsPowerShell", "v1.0", "powershell.exe"), "-NoProfile", "-NonInteractive", "-Command",
		"$ErrorActionPreference='Stop'; Add-AppxPackage -RegisterByFamilyName -MainPackage "+codexFamily)
	var said bytes.Buffer
	cmd.Stdout, cmd.Stderr = &said, &said
	cmd.WaitDelay = 5 * time.Second // whoever else holds its output
	err := cmd.Start()
	if err == nil {
		tooLong := time.AfterFunc(2*time.Minute, func() { _ = cmd.Process.Kill() })
		err = cmd.Wait()
		tooLong.Stop()
	}
	out := said.Bytes()
	if err != nil {
		return fmt.Errorf("Windows 無法啟用 Codex：%w %s", err, firstLine(out))
	}
	return nil
}

func firstLine(b []byte) string {
	line, _, _ := strings.Cut(strings.TrimSpace(string(b)), "\n")
	return strings.TrimSpace(line)
}

// Signed asks Windows whether the file is whole and signed by someone it trusts.
func (d *windowsDesktop) Signed(path string) error {
	f, err := os.Open(path)
	if err != nil {
		return err
	}
	defer f.Close()
	return signed(path, f)
}

func signed(path string, f *os.File) error {
	type fileInfo struct {
		size  uint32
		path  *uint16
		file  uintptr
		known uintptr
	}
	type data struct {
		size                  uint32
		policy, sip           uintptr
		ui, revocation, union uint32
		file                  *fileInfo
		action                uint32
		state                 uintptr
		url                   uintptr
		flags, context        uint32
		signature             uintptr
	}
	const noUI, oneFile, verify, done, cacheOnly = 2, 1, 1, 2, 0x1000
	action := guid{0x00AAC56B, 0xCD44, 0x11D0, [8]byte{0x8C, 0xC2, 0x00, 0xC0, 0x4F, 0xC2, 0x95, 0xEE}}
	info := fileInfo{path: utf16(path), file: f.Fd()}
	info.size = uint32(unsafe.Sizeof(info))
	d := data{ui: noUI, union: oneFile, file: &info, action: verify, flags: cacheOnly}
	d.size = uint32(unsafe.Sizeof(d))
	check := wintrust.NewProc("WinVerifyTrust")
	noWindow := ^uintptr(0)
	r, _, _ := check.Call(noWindow, uintptr(unsafe.Pointer(&action)), uintptr(unsafe.Pointer(&d)))
	d.action = done
	_, _, _ = check.Call(noWindow, uintptr(unsafe.Pointer(&action)), uintptr(unsafe.Pointer(&d)))
	runtime.KeepAlive(f)
	if r != 0 {
		return fmt.Errorf("0x%08X", uint32(r))
	}
	return nil
}

// InstallCodex starts the copy with the right and waits for it.
func (d *windowsDesktop) InstallCodex(path, license string) error {
	self, err := os.Executable()
	if err != nil {
		return err
	}
	// The other copy may be another person, who has no such network drive.
	files := []string{self, path, license}
	for i, file := range files {
		if files[i], err = local(file); err != nil {
			return errors.New("無法把安裝檔複製到這台電腦，請確認磁碟還有空間。")
		}
		if files[i] != file {
			defer os.Remove(files[i])
		}
	}
	code, err := asAdministrator(files[0], installOnly+" "+syscall.EscapeArg(files[1])+" "+syscall.EscapeArg(files[2]))
	const cancelled = syscall.Errno(1223)
	switch {
	case errors.Is(err, cancelled):
		return errors.New("Windows 詢問時沒有按「是」，所以沒有安裝。需要系統管理員權限；如果這不是你自己的電腦，請管理電腦的人協助。")
	case err != nil:
		return fmt.Errorf("無法開始安裝：%w", err)
	}
	return explain(code)
}

func explain(code uint32) error {
	switch code {
	case 0, 3010: // 3010: done, a restart is advised
		return nil
	case exitNoAdmin:
		return errors.New("這個帳號沒有系統管理員權限，不能安裝 Codex。如果這不是你自己的電腦，請管理電腦的人協助。")
	case exitNoPackage, exitRefused:
		return errors.New("安裝檔沒有通過檢查，所以沒有安裝。")
	case 112, 0x80070070:
		return errors.New("磁碟空間不足。請空出至少 3 GB 再試一次。")
	case 0x80073CFD, 0x80073CF9:
		return errors.New("這台電腦的 Windows 太舊或缺少更新，不能安裝 Codex。請先執行 Windows Update。")
	}
	return fmt.Errorf("Windows 沒有完成安裝（0x%08X）。請重新開機後再試一次。", code)
}

func local(path string) (string, error) {
	const remote = 4
	root := filepath.VolumeName(path) + `\`
	kind, _, _ := kernel32.NewProc("GetDriveTypeW").Call(uintptr(unsafe.Pointer(utf16(root))))
	if kind != remote {
		return path, nil
	}
	from, err := os.Open(path)
	if err != nil {
		return "", err
	}
	defer from.Close()
	to, err := os.CreateTemp("", "codex-*"+filepath.Ext(path))
	if err != nil {
		return "", err
	}
	_, err = io.Copy(to, from)
	if err = errors.Join(err, to.Close()); err != nil {
		_ = os.Remove(to.Name())
	}
	return to.Name(), err
}

func asAdministrator(program, arguments string) (uint32, error) {
	type info struct {
		size, mask                        uint32
		window                            uintptr
		verb, file, parameters, directory *uint16
		show                              int32
		instance, idList                  uintptr
		class                             *uint16
		key                               uintptr
		hotKey                            uint32
		icon                              uintptr
		process                           syscall.Handle
	}
	const keepProcess, wait = 0x40, 0x100
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()
	defer comApartment()()
	i := info{mask: keepProcess | wait, verb: utf16("runas"), file: utf16(program), parameters: utf16(arguments)}
	i.size = uint32(unsafe.Sizeof(i))
	if r, _, err := shell32.NewProc("ShellExecuteExW").Call(uintptr(unsafe.Pointer(&i))); r == 0 {
		return 0, err
	}
	defer syscall.CloseHandle(i.process)
	if _, err := syscall.WaitForSingleObject(i.process, syscall.INFINITE); err != nil {
		return 0, err
	}
	var code uint32
	err := syscall.GetExitCodeProcess(i.process, &code)
	return code, err
}

func administrator() bool {
	const elevation = 20
	var token syscall.Token
	self, _ := syscall.GetCurrentProcess()
	if syscall.OpenProcessToken(self, syscall.TOKEN_QUERY, &token) != nil {
		return false
	}
	defer token.Close()
	var yes, n uint32
	return syscall.GetTokenInformation(token, elevation, (*byte)(unsafe.Pointer(&yes)), 4, &n) == nil && yes != 0
}

// installForAll is all that ever runs with an administrator's right. A teacher's
// software may start it too, for a whole class at once.
func installForAll(args []string) int {
	d := &windowsDesktop{}
	machine := d.Machine()
	var path string
	if len(args) > 0 {
		path = args[0]
	} else if self, err := os.Executable(); err == nil {
		source := filepath.Dir(self)
		if hasPackage(self) {
			source = self
		}
		if p := (&Setup{}).best(source, machine); p != nil {
			path = p.path
		}
	}
	if path == "" {
		return exitNoPackage
	}
	license := filepath.Join(filepath.Dir(path), licenseFile)
	if len(args) > 1 {
		license = args[1]
	}
	if !administrator() {
		return exitNoAdmin
	}
	if hasPackage(path) {
		dir, err := os.MkdirTemp("", "codex")
		if err != nil {
			return exitNoPackage
		}
		defer os.RemoveAll(dir)
		if path, license, err = unpack(path, dir, nil); err != nil {
			return exitNoPackage
		}
	}
	f, err := openUnchanging(path)
	if err != nil {
		return exitNoPackage
	}
	defer f.Close()
	if _, err := inspect(path, machine); err != nil || signed(path, f) != nil {
		return exitRefused
	}
	err = hidden(system("dism.exe"), "/Online", "/Add-ProvisionedAppxPackage", "/PackagePath:"+path, "/LicensePath:"+license, "/Region:all", "/Quiet", "/NoRestart").Run()
	var failed *exec.ExitError
	switch {
	case errors.As(err, &failed):
		return failed.ExitCode()
	case err != nil:
		return 1
	}
	return 0
}

// openUnchanging lets others read the file, but not write, replace or remove it.
func openUnchanging(path string) (*os.File, error) {
	h, err := syscall.CreateFile(utf16(path), syscall.GENERIC_READ, syscall.FILE_SHARE_READ, nil, syscall.OPEN_EXISTING, syscall.FILE_ATTRIBUTE_NORMAL, 0)
	if err != nil {
		return nil, err
	}
	return os.NewFile(uintptr(h), path), nil
}
