#!/usr/bin/env python3
"""Met une fenêtre au premier plan de façon fiable (AttachThreadInput + Alt trick).
Usage: python tools/focus_window.py tog.exe
"""
import ctypes
import ctypes.wintypes as wt
import sys
import time

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
user32.SetProcessDPIAware()

EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)


def proc_name(pid: int) -> str:
    h = kernel32.OpenProcess(0x1000, False, pid)
    if not h:
        return "?"
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wt.DWORD(1024)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value.split("\\")[-1]
    finally:
        kernel32.CloseHandle(h)
    return "?"


def find_game(exe_kw="tog.exe"):
    res = []

    def cb(hwnd, lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        if n == 0:
            return True
        pid = wt.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if exe_kw.lower() in proc_name(pid.value).lower():
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            res.append((hwnd, buf.value))
        return True

    user32.EnumWindows(EnumWindowsProc(cb), 0)
    return res


def get_foreground():
    h = user32.GetForegroundWindow()
    n = user32.GetWindowTextLengthW(h)
    b = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(h, b, n + 1)
    return h, b.value


def focus(hwnd) -> bool:
    fg, _ = get_foreground()
    if fg == hwnd:
        return True
    cur_tid = kernel32.GetCurrentThreadId()
    fg_tid = user32.GetWindowThreadProcessId(fg, None)
    tgt_tid = user32.GetWindowThreadProcessId(hwnd, None)
    # ALT tap pour débloquer SetForegroundWindow
    user32.keybd_event(0x12, 0, 0, 0)
    user32.keybd_event(0x12, 0, 2, 0)
    for tid in {fg_tid, tgt_tid}:
        if tid and tid != cur_tid:
            user32.AttachThreadInput(cur_tid, tid, True)
    try:
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        user32.SetActiveWindow(hwnd)
        user32.SetFocus(hwnd)
    finally:
        for tid in {fg_tid, tgt_tid}:
            if tid and tid != cur_tid:
                user32.AttachThreadInput(cur_tid, tid, False)
    time.sleep(0.3)
    return user32.GetForegroundWindow() == hwnd


if __name__ == "__main__":
    kw = sys.argv[1] if len(sys.argv) > 1 else "tog.exe"
    wins = find_game(kw)
    print("fenêtres:", wins)
    if not wins:
        raise SystemExit(1)
    ok = focus(wins[0][0])
    print("focus ok:", ok, "| foreground:", get_foreground())


def get_foreground_hwnd():
    return user32.GetForegroundWindow()
