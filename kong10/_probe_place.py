# -*- coding: utf-8 -*-
import ctypes, ctypes.wintypes as wt, sys
u = ctypes.windll.user32
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

class WINDOWPLACEMENT(ctypes.Structure):
    _fields_ = [("length", wt.UINT), ("flags", wt.UINT), ("showCmd", wt.UINT),
                ("ptMinPosition", wt.POINT), ("ptMaxPosition", wt.POINT),
                ("rcNormalPosition", wt.RECT)]

h = 0
TITLE = "\u7f51\u4e0a\u80a1\u7968\u4ea4\u6613\u7cfb\u7edf"

def cb(hwnd, _l):
    global h
    n = u.GetWindowTextLengthW(hwnd)
    if n == 0:
        return True
    b = ctypes.create_unicode_buffer(n + 1)
    u.GetWindowTextW(hwnd, b, n + 1)
    if TITLE in b.value:
        r = wt.RECT()
        u.GetWindowRect(hwnd, ctypes.byref(r))
        wp = WINDOWPLACEMENT()
        wp.length = ctypes.sizeof(WINDOWPLACEMENT)
        u.GetWindowPlacement(hwnd, ctypes.byref(wp))
        nr = wp.rcNormalPosition
        print("hwnd=%d vis=%d icon=%d" % (hwnd, u.IsWindowVisible(hwnd), u.IsIconic(hwnd)))
        print("  GetWindowRect      = (%d,%d)-(%d,%d)  %dx%d" % (r.left, r.top, r.right, r.bottom, r.right-r.left, r.bottom-r.top))
        print("  rcNormalPosition   = (%d,%d)-(%d,%d)  %dx%d" % (nr.left, nr.top, nr.right, nr.bottom, nr.right-nr.left, nr.bottom-nr.top))
        print("  showCmd=%d flags=0x%x" % (wp.showCmd, wp.flags))
        if h == 0:
            h = hwnd
    return True

CB = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
u.EnumWindows(CB(cb), 0)
print("picked hwnd =", h)