# -*- coding: utf-8 -*-
"""Helpers to drive the running UE editor window (restore / screenshot / send console command)."""
import ctypes
import ctypes.wintypes as wt
import time
import os
from PIL import ImageGrab

u = ctypes.windll.user32
SHOTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "shots")
os.makedirs(SHOTS, exist_ok=True)

SW_RESTORE = 9
SW_MINIMIZE = 6


def find_ue_window(title_parts=("MetaHumanFactory", "Unreal Editor", "虚幻编辑器")):
    res = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    def cb(h, l):
        n = u.GetWindowTextLengthW(h)
        if n > 0 and u.IsWindowVisible(h):
            b = ctypes.create_unicode_buffer(n + 1)
            u.GetWindowTextW(h, b, n + 1)
            if any(p in b.value for p in title_parts):
                res.append((h, b.value))
        return True

    u.EnumWindows(cb, 0)
    return res


def screenshot(name):
    time.sleep(0.35)
    im = ImageGrab.grab(all_screens=False)
    p = os.path.join(SHOTS, name)
    im.save(p)
    return p


KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
KEYEVENTF_SCANCODE = 0x0008


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("pad", ctypes.c_byte * 32)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _INPUTUNION)]


def _send(inp):
    n = u.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
    return n


def key_vk(vk, scan=0, up=False):
    inp = INPUT()
    inp.type = 1
    inp.u.ki.wVk = vk
    inp.u.ki.wScan = scan
    inp.u.ki.dwFlags = (KEYEVENTF_KEYUP if up else 0)
    return _send(inp)


def press_vk(vk, scan=0, hold=0.05):
    key_vk(vk, scan, False)
    time.sleep(hold)
    key_vk(vk, scan, True)
    time.sleep(0.05)


def type_unicode(text, per_char_delay=0.02):
    for ch in text:
        inp = INPUT()
        inp.type = 1
        inp.u.ki.wVk = 0
        inp.u.ki.wScan = ord(ch)
        inp.u.ki.dwFlags = KEYEVENTF_UNICODE
        _send(inp)
        time.sleep(0.01)
        inp2 = INPUT()
        inp2.type = 1
        inp2.u.ki.wVk = 0
        inp2.u.ki.wScan = ord(ch)
        inp2.u.ki.dwFlags = KEYEVENTF_UNICODE | KEYEVENTF_KEYUP
        _send(inp2)
        time.sleep(per_char_delay)


def restore(hwnd):
    u.ShowWindow(hwnd, SW_RESTORE)
    time.sleep(0.8)
    u.SetForegroundWindow(hwnd)
    time.sleep(0.6)


def minimize(hwnd):
    u.ShowWindow(hwnd, SW_MINIMIZE)


def move_click(x, y, button="left", pause=0.15):
    u.SetCursorPos(int(x), int(y))
    time.sleep(0.12)
    down, up = (0x0002, 0x0004) if button == "left" else (0x0008, 0x0010)
    u.mouse_event(down, 0, 0, 0, 0)
    time.sleep(0.05)
    u.mouse_event(up, 0, 0, 0, 0)
    time.sleep(pause)


def move_dblclick(x, y):
    u.SetCursorPos(int(x), int(y))
    time.sleep(0.1)
    for _ in range(2):
        u.mouse_event(0x0002, 0, 0, 0, 0); time.sleep(0.03); u.mouse_event(0x0004, 0, 0, 0, 0)
        time.sleep(0.08)
    time.sleep(0.2)
