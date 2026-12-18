# -*- coding: utf-8 -*-
import ctypes
from ctypes import wintypes as wt

u = ctypes.windll.user32
k32 = ctypes.windll.kernel32

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

u.OpenClipboard.argtypes = [wt.HWND]
u.OpenClipboard.restype = wt.BOOL
u.CloseClipboard.argtypes = []
u.CloseClipboard.restype = wt.BOOL
u.EmptyClipboard.argtypes = []
u.EmptyClipboard.restype = wt.BOOL
u.GetClipboardData.argtypes = [wt.UINT]
u.GetClipboardData.restype = wt.HANDLE
u.SetClipboardData.argtypes = [wt.UINT, wt.HANDLE]
u.SetClipboardData.restype = wt.HANDLE
u.IsClipboardFormatAvailable.argtypes = [wt.UINT]
u.IsClipboardFormatAvailable.restype = wt.BOOL
k32.GlobalLock.argtypes = [wt.HGLOBAL]
k32.GlobalLock.restype = ctypes.c_void_p
k32.GlobalUnlock.argtypes = [wt.HGLOBAL]
k32.GlobalUnlock.restype = wt.BOOL
k32.GlobalAlloc.argtypes = [wt.UINT, ctypes.c_size_t]
k32.GlobalAlloc.restype = wt.HGLOBAL
k32.GlobalFree.argtypes = [wt.HGLOBAL]
k32.GlobalFree.restype = wt.HGLOBAL


def get_clip():
    if not u.IsClipboardFormatAvailable(CF_UNICODETEXT):
        return None
    for _ in range(10):
        if u.OpenClipboard(None):
            break
        import time
        time.sleep(0.05)
    else:
        raise RuntimeError("cannot open clipboard")
    try:
        h = u.GetClipboardData(CF_UNICODETEXT)
        if not h:
            return ""
        p = k32.GlobalLock(h)
        try:
            return ctypes.wstring_at(p)
        finally:
            k32.GlobalUnlock(h)
    finally:
        u.CloseClipboard()


def set_clip(text):
    data = (text + "\0").encode("utf-16-le")
    for _ in range(10):
        if u.OpenClipboard(None):
            break
        import time
        time.sleep(0.05)
    else:
        raise RuntimeError("cannot open clipboard")
    try:
        u.EmptyClipboard()
        h = k32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        if not h:
            raise MemoryError("GlobalAlloc failed")
        p = k32.GlobalLock(h)
        ctypes.memmove(p, data, len(data))
        k32.GlobalUnlock(h)
        if not u.SetClipboardData(CF_UNICODETEXT, h):
            k32.GlobalFree(h)
            raise RuntimeError("SetClipboardData failed")
    finally:
        u.CloseClipboard()
