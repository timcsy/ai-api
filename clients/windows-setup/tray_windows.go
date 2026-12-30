package main

import (
	_ "embed"
	"encoding/binary"
	"os"
	"runtime"
	"sync"
	"syscall"
	"time"
	"unsafe"
)

//go:embed icon.ico
var icon []byte

const (
	windowClass = "CodexHelperTray" // how a second start finds the first

	wmDestroy  = 0x0002
	wmCommand  = 0x8000 // WM_APP
	msgIcon    = wmCommand + 1
	msgShow    = wmCommand + 2
	msgNotify  = wmCommand + 3
	msgLeave   = wmCommand + 4
	menuOpen   = 1
	menuLeave  = 2
	clicked    = 0x0202 // WM_LBUTTONUP
	rightClick = 0x0205 // WM_RBUTTONUP
	noteClick  = 0x0405 // NIN_BALLOONUSERCLICK
)

// tray is the icon in the corner. All of it runs on one thread, as Windows wants.
type tray struct {
	open    func()
	arrived func(remove bool) // started again by the person, maybe to uninstall

	mu      sync.Mutex
	notes   [][2]string
	hwnd    uintptr
	data    notifyIconData
	shown   bool    // Windows accepted the last request
	created uintptr // message: Explorer restarted, show the icon again
}

type notifyIconData struct {
	size            uint32
	hwnd            uintptr
	id, flags       uint32
	callbackMessage uint32
	icon            uintptr
	tip             [128]uint16
	state, mask     uint32
	info            [256]uint16
	version         uint32
	infoTitle       [64]uint16
	infoFlags       uint32
	guid            [16]byte
	balloonIcon     uintptr
}

type windowClassEx struct {
	size, style                        uint32
	proc                               uintptr
	classExtra, windowExtra            int32
	instance, icon, cursor, background uintptr
	menuName, className                *uint16
	smallIcon                          uintptr
}

type message struct {
	hwnd           uintptr
	id             uint32
	wParam, lParam uintptr
	time           uint32
	x, y           int32
	private        uint32
}

func (t *tray) loop(ready func()) {
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()
	t.start()
	ready()
	var m message
	for {
		r, _, _ := user32.NewProc("GetMessageW").Call(uintptr(unsafe.Pointer(&m)), 0, 0, 0)
		if int32(r) <= 0 {
			return
		}
		_, _, _ = user32.NewProc("DispatchMessageW").Call(uintptr(unsafe.Pointer(&m)))
	}
}

func (t *tray) start() {
	instance, _, _ := kernel32.NewProc("GetModuleHandleW").Call(0)
	c := windowClassEx{proc: syscall.NewCallback(t.handle), instance: instance, className: utf16(windowClass)}
	c.size = uint32(unsafe.Sizeof(c))
	_, _, _ = user32.NewProc("RegisterClassExW").Call(uintptr(unsafe.Pointer(&c)))
	t.created, _, _ = user32.NewProc("RegisterWindowMessageW").Call(uintptr(unsafe.Pointer(utf16("TaskbarCreated"))))
	t.hwnd, _, _ = user32.NewProc("CreateWindowExW").Call(0, uintptr(unsafe.Pointer(utf16(windowClass))), uintptr(unsafe.Pointer(utf16(windowClass))), 0, 0, 0, 0, 0, 0, 0, instance, 0)

	const hasMessage, hasIcon, hasTip = 1, 2, 4
	t.data = notifyIconData{hwnd: t.hwnd, id: 1, flags: hasMessage | hasIcon | hasTip, callbackMessage: msgIcon, icon: loadIcon()}
	t.data.size = uint32(unsafe.Sizeof(t.data))
	put16(t.data.tip[:], appName)
	t.shell(0)
}

// shell: 0 add, 1 change, 2 remove.
func (t *tray) shell(what uintptr) bool {
	r, _, _ := shell32.NewProc("Shell_NotifyIconW").Call(what, uintptr(unsafe.Pointer(&t.data)))
	t.shown = r != 0
	return t.shown
}

func (t *tray) handle(hwnd, id, wParam, lParam uintptr) uintptr {
	switch id {
	case msgIcon:
		switch lParam & 0xffff {
		case clicked, noteClick:
			go t.open()
		case rightClick:
			t.menu()
		}
		return 0
	case msgShow:
		go t.arrived(wParam != 0)
		return 0
	case msgNotify:
		t.mu.Lock()
		notes := t.notes
		t.notes = nil
		t.mu.Unlock()
		for _, n := range notes {
			const hasInfo, infoIcon = 0x10, 1
			d := t.data
			t.data.flags |= hasInfo
			t.data.infoFlags = infoIcon
			put16(t.data.infoTitle[:], n[0])
			put16(t.data.info[:], n[1])
			t.shell(1)
			t.data = d
		}
		return 0
	case msgLeave:
		_, _, _ = user32.NewProc("DestroyWindow").Call(hwnd)
		return 0
	case wmDestroy:
		t.shell(2)
		_, _, _ = user32.NewProc("PostQuitMessage").Call(0)
		return 0
	case t.created:
		if t.created != 0 {
			t.shell(0)
			return 0
		}
	}
	r, _, _ := user32.NewProc("DefWindowProcW").Call(hwnd, id, wParam, lParam)
	return r
}

func (t *tray) menu() {
	menu, _, _ := user32.NewProc("CreatePopupMenu").Call()
	defer user32.NewProc("DestroyMenu").Call(menu)
	_, _, _ = user32.NewProc("AppendMenuW").Call(menu, 0, menuOpen, uintptr(unsafe.Pointer(utf16("打開"))))
	_, _, _ = user32.NewProc("AppendMenuW").Call(menu, 0, menuLeave, uintptr(unsafe.Pointer(utf16("結束（不再通知）"))))
	var at struct{ x, y int32 }
	_, _, _ = user32.NewProc("GetCursorPos").Call(uintptr(unsafe.Pointer(&at)))
	_, _, _ = user32.NewProc("SetForegroundWindow").Call(t.hwnd) // or the menu would not go away
	const returnChoice, rightButton = 0x100, 0x2
	choice, _, _ := user32.NewProc("TrackPopupMenu").Call(menu, returnChoice|rightButton, uintptr(at.x), uintptr(at.y), 0, t.hwnd, 0)
	switch choice {
	case menuOpen:
		go t.open()
	case menuLeave:
		_, _, _ = user32.NewProc("DestroyWindow").Call(t.hwnd)
	}
}

func (t *tray) notify(title, text string) {
	t.mu.Lock()
	t.notes = append(t.notes, [2]string{title, text})
	t.mu.Unlock()
	_, _, _ = user32.NewProc("PostMessageW").Call(t.hwnd, msgNotify, 0, 0)
}

// put16 always leaves a zero at the end.
func put16(into []uint16, s string) {
	u, _ := syscall.UTF16FromString(s)
	clear(into)
	copy(into[:len(into)-1], u)
}

// loadIcon picks the 32-pixel picture out of the embedded .ico file.
func loadIcon() uintptr {
	const smallIconWidth, version = 49, 0x30000
	want, _, _ := user32.NewProc("GetSystemMetrics").Call(smallIconWidth)
	for i := range int(binary.LittleEndian.Uint16(icon[4:])) {
		e := icon[6+16*i:]
		size, at := binary.LittleEndian.Uint32(e[8:]), binary.LittleEndian.Uint32(e[12:])
		if e[0] == 32 {
			h, _, _ := user32.NewProc("CreateIconFromResourceEx").Call(
				uintptr(unsafe.Pointer(&icon[at])), uintptr(size), 1, version, want, want, 0)
			return h
		}
	}
	return 0
}

func running() uintptr {
	hwnd, _, _ := user32.NewProc("FindWindowW").Call(uintptr(unsafe.Pointer(utf16(windowClass))), 0)
	return hwnd
}

// handedOver: is another copy already in the corner? Then it shows itself and
// this one ends, unless this one is a newer download: that one takes its place.
func handedOver(quiet, remove bool) bool {
	installed, err := os.ReadFile(versionPath())
	newer := err == nil && number(installed) < number(version)
	hwnd := running()
	if hwnd != 0 && !newer {
		if !quiet {
			why := uintptr(0)
			if remove {
				why = 1
			}
			_, _, _ = user32.NewProc("PostMessageW").Call(hwnd, msgShow, why, 0)
		}
		return true
	}
	if hwnd != 0 {
		_, _, _ = user32.NewProc("PostMessageW").Call(hwnd, msgLeave, 0, 0)
		for range 50 {
			if running() == 0 {
				break
			}
			time.Sleep(100 * time.Millisecond)
		}
		time.Sleep(500 * time.Millisecond) // until its file can be replaced
	}
	if newer {
		_ = copySelf()
	}
	return false
}
