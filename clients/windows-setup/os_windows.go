package main

import (
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"syscall"
	"time"
	"unsafe"
)

var (
	kernel32 = syscall.NewLazyDLL("kernel32.dll")
	user32   = syscall.NewLazyDLL("user32.dll")
	shell32  = syscall.NewLazyDLL("shell32.dll")
	ole32    = syscall.NewLazyDLL("ole32.dll")
)

// Convert the result to uintptr only inside the call that uses it, or the text
// may be gone by then.
func utf16(s string) *uint16 {
	p, err := syscall.UTF16PtrFromString(s)
	if err != nil { // only a zero byte inside can do this
		return new(uint16)
	}
	return p
}

// windowsDesktop is Desktop for real.
type windowsDesktop struct {
	mu  sync.Mutex
	app string // how to start the Codex app, learnt when it was last seen running
	bar *tray
}

type process struct {
	id   uint32
	app  bool   // the desktop app, not an editor's or a terminal's codex.exe
	path string // may be empty
}

// The Store package keeps this name even where the app is called ChatGPT.
const codexPackage = `\openai.codex_`

// codexProcesses: everything of Codex in this person's own session.
func codexProcesses() []process {
	const queryLimited = 0x1000
	mine, ok := session(uint32(os.Getpid()))
	snap, err := syscall.CreateToolhelp32Snapshot(syscall.TH32CS_SNAPPROCESS, 0)
	if err != nil || !ok {
		return nil
	}
	defer syscall.CloseHandle(snap)
	var found []process
	var p syscall.ProcessEntry32
	p.Size = uint32(unsafe.Sizeof(p))
	for err = syscall.Process32First(snap, &p); err == nil; err = syscall.Process32Next(snap, &p) {
		if at, ok := session(p.ProcessID); !ok || at != mine {
			continue
		}
		path := ""
		if h, err := syscall.OpenProcess(queryLimited, false, p.ProcessID); err == nil {
			buf := make([]uint16, 1024)
			n := uint32(len(buf))
			if r, _, _ := kernel32.NewProc("QueryFullProcessImageNameW").Call(uintptr(h), 0,
				uintptr(unsafe.Pointer(&buf[0])), uintptr(unsafe.Pointer(&n))); r != 0 {
				path = syscall.UTF16ToString(buf[:n])
			}
			_ = syscall.CloseHandle(h)
		}
		app := strings.Contains(strings.ToLower(path), codexPackage)
		if app || strings.EqualFold(syscall.UTF16ToString(p.ExeFile[:]), "codex.exe") {
			found = append(found, process{p.ProcessID, app, path})
		}
	}
	return found
}

func session(pid uint32) (uint32, bool) {
	var id uint32
	r, _, _ := kernel32.NewProc("ProcessIdToSessionId").Call(uintptr(pid), uintptr(unsafe.Pointer(&id)))
	return id, r != 0
}

// appID turns ...\OpenAI.Codex_1.2.3_x64__abc\app\Codex.exe into OpenAI.Codex_abc!App.
func appID(path string) string {
	i := strings.Index(strings.ToLower(path), codexPackage)
	if i < 0 {
		return ""
	}
	full, _, _ := strings.Cut(path[i+1:], `\`)
	name, _, _ := strings.Cut(full, "_")
	publisher := full[strings.LastIndex(full, "_")+1:]
	return name + "_" + publisher + "!App"
}

func (d *windowsDesktop) CodexRunning() bool {
	found := codexProcesses()
	for _, p := range found {
		if p.app {
			d.mu.Lock()
			d.app = appID(p.path)
			d.mu.Unlock()
			break
		}
	}
	return len(found) > 0
}

// CloseCodex asks its windows to close, and ends whatever is still there after
// three seconds: the app stays in the corner of the screen when its window closes.
func (d *windowsDesktop) CloseCodex() (appWasOpen bool, err error) {
	d.CodexRunning() // remember how to start it
	begun := time.Now()
	asked := map[uint32]bool{}
	for {
		found := codexProcesses()
		if len(found) == 0 {
			return appWasOpen, nil
		}
		waited := time.Since(begun)
		if waited > 10*time.Second {
			return appWasOpen, errors.New("codex is still running")
		}
		for _, p := range found {
			appWasOpen = appWasOpen || p.app
			if !asked[p.id] {
				asked[p.id] = true
				closeWindows(p.id)
			}
			if waited > 3*time.Second {
				if h, err := syscall.OpenProcess(syscall.PROCESS_TERMINATE, false, p.id); err == nil {
					_ = syscall.TerminateProcess(h, 1)
					_ = syscall.CloseHandle(h)
				}
			}
		}
		time.Sleep(250 * time.Millisecond)
	}
}

// eachWindow calls `see` for every top-level window until it returns false.
var (
	eachMu   sync.Mutex
	eachSee  func(hwnd uintptr) bool
	eachProc = syscall.NewCallback(func(hwnd, _ uintptr) uintptr {
		if eachSee(hwnd) {
			return 1
		}
		return 0
	})
)

func eachWindow(see func(hwnd uintptr) bool) {
	eachMu.Lock()
	defer eachMu.Unlock()
	eachSee = see
	_, _, _ = user32.NewProc("EnumWindows").Call(eachProc, 0)
}

func closeWindows(pid uint32) {
	const wmClose = 0x10
	eachWindow(func(hwnd uintptr) bool {
		var owner uint32
		_, _, _ = user32.NewProc("GetWindowThreadProcessId").Call(hwnd, uintptr(unsafe.Pointer(&owner)))
		visible, _, _ := user32.NewProc("IsWindowVisible").Call(hwnd)
		if owner == pid && visible != 0 {
			_, _, _ = user32.NewProc("PostMessageW").Call(hwnd, wmClose, 0, 0)
		}
		return true
	})
}

func open(target, arguments string) error {
	const showNormal = 1
	r, _, _ := shell32.NewProc("ShellExecuteW").Call(0, uintptr(unsafe.Pointer(utf16("open"))), uintptr(unsafe.Pointer(utf16(target))), uintptr(unsafe.Pointer(utf16(arguments))), 0, showNormal)
	if r <= 32 { // documented: values above 32 mean success
		return fmt.Errorf("無法打開（%d）", r)
	}
	return nil
}

func (d *windowsDesktop) OpenURL(url string) error {
	if open(url, "") != nil {
		return errors.New("找不到可以用的瀏覽器。")
	}
	return nil
}

func (d *windowsDesktop) OpenCodex() error {
	d.mu.Lock()
	app := d.app
	d.mu.Unlock()
	if app != "" && open(`shell:AppsFolder\`+app, "") == nil {
		return nil
	}
	if open("codex://threads/new", "") != nil {
		return errors.New("找不到 Codex 桌面版，請自己打開。")
	}
	return nil
}

const appName = "Codex 小幫手"

// showPage brings the window up, or opens it: Edge without tabs and address bar
// looks like any other program, and comes with Windows.
func showPage(url string) error {
	const restore = 9
	shown := false
	eachWindow(func(hwnd uintptr) bool {
		if strings.HasPrefix(text(hwnd, "GetWindowTextW"), appName) && strings.HasPrefix(text(hwnd, "GetClassNameW"), "Chrome_WidgetWin") {
			_, _, _ = user32.NewProc("ShowWindow").Call(hwnd, restore)
			_, _, _ = user32.NewProc("SetForegroundWindow").Call(hwnd)
			shown = true
		}
		return !shown
	})
	if shown || open("msedge.exe", "--no-first-run --window-size=480,740 --app="+url) == nil {
		return nil
	}
	return open(url, "")
}

func text(hwnd uintptr, of string) string {
	buf := make([]uint16, 256)
	n, _, _ := user32.NewProc(of).Call(hwnd, uintptr(unsafe.Pointer(&buf[0])), uintptr(len(buf)))
	return syscall.UTF16ToString(buf[:n])
}

func (d *windowsDesktop) Notify(title, text string) {
	if d.bar != nil {
		d.bar.notify(title, text)
	}
}

func (d *windowsDesktop) Leave() {
	time.AfterFunc(5*time.Second, func() {
		_, _, _ = user32.NewProc("PostMessageW").Call(d.bar.hwnd, msgLeave, 0, 0)
	})
}

func tell(message string) {
	const iconWarning = 0x30
	_, _, _ = user32.NewProc("MessageBoxW").Call(0, uintptr(unsafe.Pointer(utf16(message))), uintptr(unsafe.Pointer(utf16(appName))), iconWarning)
}

func run(base, home string) {
	if len(os.Args) > 1 && os.Args[1] == installOnly {
		os.Exit(installForAll(os.Args[2:]))
	}
	quiet := len(os.Args) > 1 && os.Args[1] == trayOnly
	remove := len(os.Args) > 1 && os.Args[1] == uninstallOnly
	d := &windowsDesktop{}
	s := NewSetup(base, home, filepath.Join(os.Getenv("LOCALAPPDATA"), "CodexHelper"), d)
	if user, err := os.UserHomeDir(); err == nil { // also when CODEX_HOME is elsewhere
		s.agents = filepath.Join(user, ".agents")
	}
	self, err := os.Executable()
	if err == nil {
		s.started(self)
	}
	if handedOver(quiet, remove) {
		return
	}
	sweep()
	if d.Installed() || d.Autostart() {
		register() // versions before 9 did not
	}
	// Windows does not let go of a program that runs: the installed copy goes on,
	// so that what was opened can be deleted afterwards.
	if err == nil && (hasPackage(self) || len(packages(filepath.Dir(self))) > 0) && !strings.EqualFold(self, installedPath()) && copySelf() == nil && open(installedPath(), "") == nil {
		return
	}
	url, err := serve(s)
	if err != nil {
		tell("無法開啟：" + err.Error())
		os.Exit(1)
	}
	d.bar = &tray{open: func() {
		if err := showPage(url); err != nil {
			tell("找不到可以用的瀏覽器。")
		}
	}}
	d.bar.arrived = func(remove bool) {
		if remove {
			s.ask("ask_remove")
		} else {
			s.Begin()
		}
		d.bar.open()
	}
	d.bar.loop(func() {
		if !quiet {
			d.bar.arrived(remove)
		}
		go s.watch()
	})
}
