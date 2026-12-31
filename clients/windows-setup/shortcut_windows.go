package main

import (
	"bytes"
	"crypto/rand"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"runtime"
	"strconv"
	"syscall"
	"time"
	"unsafe"
)

const (
	trayOnly      = "--tray"
	uninstallOnly = "--uninstall" // from the list of apps in Windows
)

type guid struct {
	a    uint32
	b, c uint16
	d    [8]byte
}

var (
	folderDesktop = guid{0xB4BFCC3A, 0xDB2C, 0x424C, [8]byte{0xB0, 0x29, 0x7F, 0xE9, 0x9A, 0x87, 0xC6, 0x41}}
	folderStart   = guid{0xA77F5D77, 0x2E2B, 0x44C3, [8]byte{0xA6, 0xA2, 0xAB, 0xA6, 0x01, 0x05, 0x4A, 0x51}}
	folderStartup = guid{0xB97D20BB, 0xF46A, 0x4C97, [8]byte{0xBA, 0x10, 0x5E, 0x36, 0x08, 0x43, 0x08, 0x54}}

	classShellLink = guid{0x00021401, 0, 0, [8]byte{0xC0, 0, 0, 0, 0, 0, 0, 0x46}}
	iidShellLink   = guid{0x000214F9, 0, 0, [8]byte{0xC0, 0, 0, 0, 0, 0, 0, 0x46}}
	iidPersistFile = guid{0x0000010B, 0, 0, [8]byte{0xC0, 0, 0, 0, 0, 0, 0, 0x46}}
)

// Everything goes into the person's own account: no administrator.
func installedPath() string {
	return filepath.Join(os.Getenv("LOCALAPPDATA"), "Programs", "CodexHelper", "codex-helper.exe")
}

func versionPath() string { return filepath.Join(filepath.Dir(installedPath()), "version.txt") }

// shortcut is the .lnk of this program in such a folder ("" if unknown).
func shortcut(folder guid) string {
	if dir := knownFolder(folder); dir != "" {
		return filepath.Join(dir, appName+".lnk")
	}
	return ""
}

// knownFolder is empty if Windows does not know it.
func knownFolder(folder guid) string {
	var p *uint16
	r, _, _ := shell32.NewProc("SHGetKnownFolderPath").Call(uintptr(unsafe.Pointer(&folder)), 0, 0, uintptr(unsafe.Pointer(&p)))
	if p == nil {
		return ""
	}
	defer ole32.NewProc("CoTaskMemFree").Call(uintptr(unsafe.Pointer(p)))
	if r != 0 {
		return ""
	}
	var s []uint16
	for q := p; *q != 0; q = (*uint16)(unsafe.Add(unsafe.Pointer(q), 2)) {
		s = append(s, *q)
	}
	return syscall.UTF16ToString(s)
}

func exists(path string) bool {
	_, err := os.Stat(path)
	return path != "" && err == nil
}

func (d *windowsDesktop) Installed() bool {
	return exists(installedPath()) && exists(shortcut(folderStart))
}

func copySelf() error {
	self, err := os.Executable()
	if err != nil {
		return err
	}
	to := installedPath()
	if there, err := os.ReadFile(versionPath()); exists(to) && err == nil && number(there) >= number(version) {
		return nil // an old download must not replace a newer program
	}
	program, err := programOnly(self)
	if err != nil {
		return err
	}
	if err = os.MkdirAll(filepath.Dir(to), 0o700); err != nil {
		return err
	}
	return errors.Join(
		writeFile(filepath.Join(filepath.Dir(to), "icon.ico"), icon),
		writeFile(to, program),
		writeFile(versionPath(), version),
	)
}

func (d *windowsDesktop) Install() error {
	if err := copySelf(); err != nil {
		return errors.New("無法把程式放進你的帳戶，請確認磁碟還有空間。")
	}
	for _, folder := range []guid{folderStart, folderDesktop} {
		if err := makeShortcut(shortcut(folder), installedPath(), ""); err != nil {
			return errors.New("無法建立捷徑：" + err.Error())
		}
	}
	register()
	return nil
}

// Windows lists the programs that have an entry here under Settings, Apps.
const listed = `Software\Microsoft\Windows\CurrentVersion\Uninstall\CodexHelper`

var advapi32 = syscall.NewLazyDLL("advapi32.dll")

// register is a convenience: without it the helper still removes itself.
func register() {
	const text, word = 1, 4
	set := func(name string, kind uintptr, data unsafe.Pointer, size int) {
		_, _, _ = advapi32.NewProc("RegSetKeyValueW").Call(uintptr(syscall.HKEY_CURRENT_USER),
			uintptr(unsafe.Pointer(utf16(listed))), uintptr(unsafe.Pointer(utf16(name))), kind, uintptr(data), uintptr(size))
	}
	for name, value := range map[string]string{
		"DisplayName":     appName,
		"DisplayVersion":  strconv.Itoa(number(version)),
		"DisplayIcon":     filepath.Join(filepath.Dir(installedPath()), "icon.ico"),
		"InstallLocation": filepath.Dir(installedPath()),
		"UninstallString": `"` + installedPath() + `" ` + uninstallOnly,
	} {
		if u, err := syscall.UTF16FromString(value); err == nil {
			set(name, text, unsafe.Pointer(&u[0]), 2*len(u))
		}
	}
	yes := uint32(1)
	set("NoModify", word, unsafe.Pointer(&yes), 4)
	set("NoRepair", word, unsafe.Pointer(&yes), 4)
}

// removed is what a program leaves behind that took itself away; the next one
// that starts deletes it.
const removed = "codex-helper-removed-"

func sweep() {
	old, _ := filepath.Glob(filepath.Join(os.TempDir(), removed+"*.exe"))
	for _, path := range old {
		_ = os.Remove(path)
	}
}

// Uninstall takes away the shortcuts, the entry in the list and the program.
// Windows does not delete a program that runs, but it lets it be moved.
func (d *windowsDesktop) Uninstall() error {
	for _, folder := range []guid{folderStart, folderDesktop, folderStartup} {
		if path := shortcut(folder); exists(path) {
			if err := os.Remove(path); err != nil {
				return errors.New("無法移除捷徑，請自己刪除：" + path)
			}
		}
	}
	dir := filepath.Dir(installedPath())
	if os.RemoveAll(dir) != nil {
		_ = os.Rename(installedPath(), filepath.Join(os.TempDir(), removed+rand.Text()+".exe"))
		if os.RemoveAll(dir) != nil {
			return errors.New("捷徑已經移除，但程式刪不掉。請再試一次，或自己刪除：" + dir)
		}
	}
	_, _, _ = advapi32.NewProc("RegDeleteTreeW").Call(uintptr(syscall.HKEY_CURRENT_USER), uintptr(unsafe.Pointer(utf16(listed))))
	return nil
}

func (d *windowsDesktop) Autostart() bool { return exists(shortcut(folderStartup)) }

func (d *windowsDesktop) SetAutostart(on bool) error {
	path := shortcut(folderStartup)
	if !on {
		if err := os.Remove(path); err != nil && !errors.Is(err, os.ErrNotExist) {
			return errors.New("無法關閉，請自己刪除：" + path)
		}
		return nil
	}
	if err := copySelf(); err != nil {
		return errors.New("無法把程式放進你的帳戶，請確認磁碟還有空間。")
	}
	if err := makeShortcut(path, installedPath(), trayOnly); err != nil {
		return errors.New("無法設定：" + err.Error())
	}
	register()
	return nil
}

// A COM object: a pointer to its table of functions.
type object struct{ table *[21]uintptr }

//go:uintptrescapes
func (o *object) call(function int, args ...uintptr) error {
	r, _, _ := syscall.SyscallN(o.table[function], append([]uintptr{uintptr(unsafe.Pointer(o))}, args...)...)
	return failed(r)
}

func failed(r uintptr) error {
	if int32(r) < 0 {
		return fmt.Errorf("0x%08X", uint32(r))
	}
	return nil
}

// comApartment prepares this thread for COM; call what it returns when done.
func comApartment() func() {
	const apartment = 2
	if r, _, _ := ole32.NewProc("CoInitializeEx").Call(0, apartment); failed(r) != nil {
		return func() {}
	}
	return func() { _, _, _ = ole32.NewProc("CoUninitialize").Call() }
}

const shortcutOnly = "--shortcut"

func init() {
	if len(os.Args) == 5 && os.Args[1] == shortcutOnly {
		if err := writeShortcut(os.Args[2], os.Args[3], os.Args[4]); err != nil {
			fmt.Fprint(os.Stderr, err)
			os.Exit(1)
		}
		os.Exit(0)
	}
}

// makeShortcut has a second copy of this program do it. The shell does this work,
// with whatever has been added to it, and on one computer it never came back: a
// copy can be ended.
func makeShortcut(path, target, arguments string) error {
	if path == "" {
		return errors.New("找不到資料夾")
	}
	self, err := os.Executable()
	if err != nil {
		return err
	}
	cmd := hidden(self, shortcutOnly, path, target, arguments)
	var said bytes.Buffer
	cmd.Stderr, cmd.WaitDelay = &said, time.Second
	if err := cmd.Start(); err != nil {
		return err
	}
	late := time.AfterFunc(10*time.Second, func() { _ = cmd.Process.Kill() })
	defer late.Stop()
	if err := cmd.Wait(); err != nil {
		if exists(path) {
			return nil // an earlier one, or it was written after all
		}
		return fmt.Errorf("%w %s", err, firstLine(said.Bytes()))
	}
	return nil
}

func writeShortcut(path, target, arguments string) error {
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()
	defer comApartment()()
	const inProcess = 1
	const queryInterface, release, setArguments, setIcon, setPath, saveFile = 0, 2, 11, 17, 20, 6
	var link, file *object
	r, _, _ := ole32.NewProc("CoCreateInstance").Call(uintptr(unsafe.Pointer(&classShellLink)), 0, inProcess,
		uintptr(unsafe.Pointer(&iidShellLink)), uintptr(unsafe.Pointer(&link)))
	if err := failed(r); err != nil {
		return err
	}
	defer link.call(release)
	if err := errors.Join(
		link.call(setPath, uintptr(unsafe.Pointer(utf16(target)))),
		link.call(setArguments, uintptr(unsafe.Pointer(utf16(arguments)))),
		link.call(setIcon, uintptr(unsafe.Pointer(utf16(filepath.Join(filepath.Dir(target), "icon.ico")))), 0),
		link.call(queryInterface, uintptr(unsafe.Pointer(&iidPersistFile)), uintptr(unsafe.Pointer(&file))),
	); err != nil {
		return err
	}
	defer file.call(release)
	return file.call(saveFile, uintptr(unsafe.Pointer(utf16(path))), 1)
}
