# -*- coding: utf-8 -*-
"""测试：窗口最小化时，用 rcNormalPosition 尺寸 PrintWindow 能不能抓到内容。
全程不还原窗口、不抢焦点、不打扰用户。"""
import ctypes, ctypes.wintypes as wt, os, sys
u = ctypes.windll.user32; gdi = ctypes.windll.gdi32
try: ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception: pass

class WP(ctypes.Structure):
    _fields_ = [("length", wt.UINT), ("flags", wt.UINT), ("showCmd", wt.UINT),
                ("ptMinPosition", wt.POINT), ("ptMaxPosition", wt.POINT),
                ("rcNormalPosition", wt.RECT)]

HW = 0
def cb(h, _l):
    global HW
    n = u.GetWindowTextLengthW(h)
    if n == 0: return True
    b = ctypes.create_unicode_buffer(n + 1)
    u.GetWindowTextW(h, b, n + 1)
    if "\u7f51\u4e0a\u80a1\u7968\u4ea4\u6613\u7cfb\u7edf" in b.value:
        HW = h
    return True
CB = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
u.EnumWindows(CB(cb), 0)
print("hwnd =", HW, " icon =", u.IsIconic(HW))

wp = WP(); wp.length = ctypes.sizeof(WP)
u.GetWindowPlacement(HW, ctypes.byref(wp))
nr = wp.rcNormalPosition
w, h = nr.right - nr.left, nr.bottom - nr.top
print("normal size = %dx%d" % (w, h))

class BMIH(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
                ("biPlanes", wt.WORD), ("biBitCount", wt.WORD),
                ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG),
                ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD)]

hdc = u.GetWindowDC(HW)
mdc = gdi.CreateCompatibleDC(hdc)
bmp = gdi.CreateCompatibleBitmap(hdc, w, h)
gdi.SelectObject(mdc, bmp)
ok = u.PrintWindow(HW, mdc, 2)
print("PrintWindow ret =", ok)
bi = BMIH(); bi.biSize = ctypes.sizeof(BMIH)
bi.biWidth, bi.biHeight = w, -h
bi.biPlanes, bi.biBitCount, bi.biCompression = 1, 32, 0
buf = ctypes.create_string_buffer(w * h * 4)
gdi.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bi), 0)
data = buf.raw
nz = sum(1 for i in range(0, len(data), 4 * 97) if data[i] or data[i+1] or data[i+2])
tot = len(range(0, len(data), 4 * 97))
print("非黑采样点 = %d / %d  (%.1f%%)" % (nz, tot, 100.0*nz/max(1,tot)))
gdi.DeleteObject(bmp); gdi.DeleteDC(mdc); u.ReleaseDC(HW, hdc)