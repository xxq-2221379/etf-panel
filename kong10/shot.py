# -*- coding: utf-8 -*-
"""PrintWindow 后台抓图 + 可选裁剪放大，输出 PNG（纯标准库，不依赖 Pillow）。

用法：
    python shot.py                      # 整窗 1:1
    python shot.py --scale 2            # 整窗放大 2 倍（OCR 更准）
    python shot.py --crop 415,158,1059,799 --scale 2   # 只抓表格区域
"""
import ctypes
import ctypes.wintypes as wt
import os
import struct
import sys
import zlib

u = ctypes.windll.user32
gdi = ctypes.windll.gdi32

HWND = 0            # 现场解析：同花顺重启后句柄会变（68372 → 265256）
TITLE_KEY = "网上股票交易系统"
HERE = os.path.dirname(os.path.abspath(__file__))


def find_hwnd():
    """按标题找委托端主窗口，取面积最大的那个；找不到返回 0。"""
    found = []

    def cb(h, _l):
        if not u.IsWindowVisible(h):
            return True
        n = u.GetWindowTextLengthW(h)
        if n == 0:
            return True
        b = ctypes.create_unicode_buffer(n + 1)
        u.GetWindowTextW(h, b, n + 1)
        if TITLE_KEY in b.value:
            r = wt.RECT()
            u.GetWindowRect(h, ctypes.byref(r))
            w, hh = r.right - r.left, r.bottom - r.top
            if w > 800 and hh > 500:
                found.append((h, w * hh))
        return True

    CB = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    u.EnumWindows(CB(cb), 0)
    found.sort(key=lambda x: -x[1])
    return found[0][0] if found else 0


def resolve_hwnd():
    global HWND
    h = find_hwnd()
    if h:
        HWND = h
    return HWND

# 系统缩放 175%：不声明 DPI 感知时 GetWindowRect 给逻辑坐标，而 PrintWindow
# 出的位图是物理像素，两者混用会错位。统一声明为物理像素。
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


class BMIH(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
                ("biPlanes", wt.WORD), ("biBitCount", wt.WORD),
                ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG),
                ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD)]


def grab(hwnd):
    """返回 (w, h, bgra bytes)，自上而下。"""
    r = wt.RECT()
    u.GetWindowRect(hwnd, ctypes.byref(r))
    w, h = r.right - r.left, r.bottom - r.top
    hdc = u.GetWindowDC(hwnd)
    mdc = gdi.CreateCompatibleDC(hdc)
    bmp = gdi.CreateCompatibleBitmap(hdc, w, h)
    gdi.SelectObject(mdc, bmp)
    u.PrintWindow(hwnd, mdc, 2)          # PW_RENDERFULLCONTENT
    bi = BMIH()
    bi.biSize = ctypes.sizeof(BMIH)
    bi.biWidth, bi.biHeight = w, -h
    bi.biPlanes, bi.biBitCount, bi.biCompression = 1, 32, 0
    buf = ctypes.create_string_buffer(w * h * 4)
    gdi.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bi), 0)
    gdi.DeleteObject(bmp)
    gdi.DeleteDC(mdc)
    u.ReleaseDC(hwnd, hdc)
    return w, h, buf.raw


def crop(w, h, bgra, box):
    x, y, cw, ch = box
    x = max(0, min(x, w - 1)); y = max(0, min(y, h - 1))
    cw = min(cw, w - x); ch = min(ch, h - y)
    out = bytearray()
    for yy in range(y, y + ch):
        off = (yy * w + x) * 4
        out += bgra[off:off + cw * 4]
    return cw, ch, bytes(out)


def scale_up(w, h, bgra, k):
    if k == 1:
        return w, h, bgra
    nw, nh = w * k, h * k
    out = bytearray(nw * nh * 4)
    for yy in range(h):
        src = yy * w * 4
        row = bgra[src:src + w * 4]
        wide = bytearray(w * k * 4)
        for xx in range(w):
            px = row[xx * 4:xx * 4 + 4]
            for j in range(k):
                o = (xx * k + j) * 4
                wide[o:o + 4] = px
        for i in range(k):
            dst = (yy * k + i) * nw * 4
            out[dst:dst + nw * 4] = wide
    return nw, nh, bytes(out)


def write_png(w, h, bgra, path):
    rows = []
    for y in range(h):
        line = bgra[y * w * 4:(y + 1) * w * 4]
        rgb = bytearray(w * 3)
        rgb[0::3] = line[2::4]
        rgb[1::3] = line[1::4]
        rgb[2::3] = line[0::4]
        rows.append(b"\x00" + bytes(rgb))
    raw = b"".join(rows)

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data +
                struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(raw, 6))
    png += chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)
    return len(png)


def main():
    args = sys.argv[1:]
    k = 1
    box = None
    out = os.path.join(HERE, "_shot.png")
    for i, a in enumerate(args):
        if a == "--scale":
            k = int(args[i + 1])
        elif a == "--crop":
            box = tuple(int(v) for v in args[i + 1].split(","))
        elif a == "--out":
            out = args[i + 1]

    hwnd = resolve_hwnd()
    if not hwnd:
        print("! 找不到「网上股票交易系统」窗口，委托端是不是关了？")
        return 3
    w, h, bgra = grab(hwnd)
    if box:
        w, h, bgra = crop(w, h, bgra, box)
    w, h, bgra = scale_up(w, h, bgra, k)
    sz = write_png(w, h, bgra, out)
    print(f"{w}x{h}  scale={k}  png={sz}B  -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
