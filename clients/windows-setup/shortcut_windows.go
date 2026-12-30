package main

import (
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"runtime"
	"syscall"
	"unsafe"
)

const trayOnly = "--tray"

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

// Everything goes into the person's own account: no administrator, no registry.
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
	program, err := os.ReadFile(self)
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
	return nil
}

// Uninstall takes the shortcuts away. The program file itself may be the one
// running now; it is removed if Windows allows it and does nothing if it stays.
func (d *windowsDesktop) Uninstall() error {
	for _, folder := range []guid{folderStart, folderDesktop, folderStartup} {
		if path := shortcut(folder); exists(path) {
			if err := os.Remove(path); err != nil {
				return errors.New("無法移除捷徑，請自己刪除：" + path)
			}
		}
	}
	_ = os.RemoveAll(filepath.Dir(installedPath()))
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

func makeShortcut(path, target, arguments string) error {
	if path == "" {
		return errors.New("找不到資料夾")
	}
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
