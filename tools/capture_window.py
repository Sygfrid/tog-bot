#!/usr/bin/env python3
"""Capture la zone client d'une fenêtre (par titre ou nom de processus) et l'enregistre en PNG.
Usage: python tools/capture_window.py --exe tog.exe --out refs/live.png
       python tools/capture_window.py --title "Tower of God" --out refs/live.png [--print]
"""
import argparse
import ctypes
import ctypes.wintypes as wt
import sys
from pathlib import Path

import cv2
import numpy as np

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
user32.SetProcessDPIAware()

EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)


def find_window(title_kw: str | None, exe_kw: str | None):
    results = []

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

    def cb(hwnd, lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        if n == 0:
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        pid = wt.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        title, exe = buf.value, proc_name(pid.value)
        ok = True
        if title_kw:
            ok = ok and title_kw.lower() in title.lower()
        if exe_kw:
            ok = ok and exe_kw.lower() in exe.lower()
        if ok:
            results.append((hwnd, title, exe))
        return True

    user32.EnumWindows(EnumWindowsProc(cb), 0)
    return results


def client_rect_screen(hwnd):
    rc = wt.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(rc))
    pt = wt.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    return pt.x, pt.y, rc.right - rc.left, rc.bottom - rc.top


def capture_client(hwnd) -> np.ndarray:
    """Capture via BitBlt (mss) de la zone client ; PrintWindow en secours si noir."""
    import mss

    x, y, w, h = client_rect_screen(hwnd)
    with mss.mss() as sct:
        shot = sct.grab({"left": x, "top": y, "width": w, "height": h})
        img = np.array(shot, dtype=np.uint8)[:, :, :3].copy()
    if img.mean() < 3:  # quasi noir -> PrintWindow
        img = capture_printwindow(hwnd, w, h)
    return img


def capture_printwindow(hwnd, w, h) -> np.ndarray:
    from ctypes import wintypes

    hdc = user32.GetDC(0)
    memdc = ctypes.windll.gdi32.CreateCompatibleDC(hdc)
    bmp = ctypes.windll.gdi32.CreateCompatibleBitmap(hdc, w, h)
    ctypes.windll.gdi32.SelectObject(memdc, bmp)
    user32.PrintWindow(hwnd, memdc, 2)  # PW_RENDERFULLCONTENT
    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                    ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                    ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                    ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]
    bmi = BITMAPINFOHEADER()
    bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.biWidth = w
    bmi.biHeight = -h
    bmi.biPlanes = 1
    bmi.biBitCount = 32
    buf = ctypes.create_string_buffer(w * h * 4)
    ctypes.windll.gdi32.GetDIBits(memdc, bmp, 0, h, buf, ctypes.byref(bmi), 0)
    ctypes.windll.gdi32.DeleteObject(bmp)
    ctypes.windll.gdi32.DeleteDC(memdc)
    user32.ReleaseDC(0, hdc)
    return np.frombuffer(buf, dtype=np.uint8).reshape(h, w, 4)[:, :, :3].copy()


def save_png(img: np.ndarray, path: str) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    ok, buf = cv2.imencode(".png", img)
    buf.tofile(path)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--title", default=None)
    ap.add_argument("--exe", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--hwnd", type=int, default=None)
    args = ap.parse_args()

    if args.hwnd:
        hwnd = args.hwnd
    else:
        wins = find_window(args.title, args.exe)
        if not wins:
            print("fenêtre introuvable")
            return 1
        for h, t, e in wins:
            x, y, w, hh = client_rect_screen(h)
            print(f"candidat hwnd={h} {e} '{t}' client=({x},{y}) {w}x{hh}")
        hwnd = wins[0][0]

    x, y, w, h = client_rect_screen(hwnd)
    img = capture_client(hwnd)
    if args.out:
        save_png(img, args.out)
    print(f"capturé hwnd={hwnd} client=({x},{y}) {w}x{h} -> {args.out} (moyenne={img.mean():.1f})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
