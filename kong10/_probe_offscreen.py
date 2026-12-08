# -*- coding: utf-8 -*-
"""测试：把最小化的窗口移到屏幕外再 ShowWindow，PrintWindow 能否抓到内容。
测完全部复原。全程不抢焦点、用户屏幕上看不到窗口。"""
import ctypes, ctypes.wintypes as wt, time
u = ctypes.windll.user32; gdi = ctypes.windll.gdi32
try: ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception: pass

class WP(ctypes.Structure):
    _fields_ = [("length", wt.UINT), ("flags", wt.UINT), ("showCmd", wt.UINT),
                ("ptMinPosition", wt.POINT), ("ptMaxPosition", wt.POINT),
                ("rcNormalPosition", wt.RECT)]
class BMIH(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
                ("biPlanes", wt.WORD), ("biBitCount", wt.WORD),
                ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG),
                ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD)]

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

orig_iconic = bool(u.IsIconic(HW))
print("hwnd=%d 初始 icon=%d" % (HW, u.IsIconic(HW)))
if not orig_iconic:
    u.ShowWindow(HW, 6)
    time.sleep(1.0)

wp = WP(); wp.length = ctypes.sizeof(WP)
u.GetWindowPlacement(HW, ctypes.byref(wp))
nr = wp.rcNormalPosition
w, h = nr.right - nr.left, nr.bottom - nr.top
print("normal = (%d,%d)-(%d,%d) %dx%d" % (nr.left, nr.top, nr.right, nr.bottom, w, h))

OFF = -20000
# NOZORDER|NOACTIVATE|NOSIZE 只改位置
r = u.SetWindowPos(HW, 0, OFF, OFF, 0, 0, 0x0015)
print("SetWindowPos -> ", r, " err=", ctypes.get_last_error())
u.ShowWindow(HW, 4)   # SW_SHOWNOACTIVATE
time.sleep(1.5)
rr = wt.RECT(); u.GetWindowRect(HW, ctypes.byref(rr))
print("移动后 rect = (%d,%d)-(%d,%d) icon=%d vis=%d" % (rr.left, rr.top, rr.right, rr.bottom, u.IsIconic(HW), u.IsWindowVisible(HW)))

hdc = u.GetWindowDC(HW); mdc = gdi.CreateCompatibleDC(hdc)
bmp = gdi.CreateCompatibleBitmap(hdc, w, h); gdi.SelectObject(mdc, bmp)
ok = u.PrintWindow(HW, mdc, 2)
bi = BMIH(); bi.biSize = ctypes.sizeof(BMIH); bi.biWidth, bi.biHeight = w, -h
bi.biPlanes, bi.biBitCount, bi.biCompression = 1, 32, 0
buf = ctypes.create_string_buffer(w*h*4)
gdi.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bi), 0)
data = buf.raw
nz = sum(1 for i in range(0, len(data), 4*97) if data[i] or data[i+1] or data[i+2])
tot = len(range(0, len(data), 4*97))
print("屏幕外 PrintWindow ret=%d 非黑 %d/%d (%.1f%%)" % (ok, nz, tot, 100.0*nz/max(1,tot)))
gdi.DeleteObject(bmp); gdi.DeleteDC(mdc); u.ReleaseDC(HW, hdc)

# 复原
u.SetWindowPos(HW, 0, nr.left, nr.top, 0, 0, 0x0015)
time.sleep(0.4)
if orig_iconic:
    u.ShowWindow(HW, 6)
else:
    u.ShowWindow(HW, 9)
time.sleep(0.5)
rr2 = wt.RECT(); u.GetWindowRect(HW, ctypes.byref(rr2))
print("复原后 rect=(%d,%d)-(%d,%d) icon=%d" % (rr2.left, rr2.top, rr2.right, rr2.bottom, u.IsIconic(HW)))