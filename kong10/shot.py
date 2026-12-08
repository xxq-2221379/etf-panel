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
import time
import zlib

u = ctypes.windll.user32
gdi = ctypes.windll.gdi32

HWND = 0            # 现场解析：同花顺重启后句柄会变（68372 → 265256）
RESTORE_MINIMIZED = [False]   # 抓图前窗口是不是最小化的；是就抓完再最小化回去
TITLE_KEY = "网上股票交易系统"
HERE = os.path.dirname(os.path.abspath(__file__))


class WINDOWPLACEMENT(ctypes.Structure):
    _fields_ = [("length", wt.UINT), ("flags", wt.UINT), ("showCmd", wt.UINT),
                ("ptMinPosition", wt.POINT), ("ptMaxPosition", wt.POINT),
                ("rcNormalPosition", wt.RECT)]


def _normal_size(h):
    """窗口的「正常尺寸」（还原后的大小）。

    窗口最小化时 GetWindowRect 返回 (-32000,-32000) 和 276x45 这种假尺寸，
    用它做面积过滤会把最小化的委托端整个漏掉——这是 2026-12-08 看板连续
    抓图失败的真正原因（老大的交易端最小化到任务栏了）。
    """
    wp = WINDOWPLACEMENT()
    wp.length = ctypes.sizeof(WINDOWPLACEMENT)
    if not u.GetWindowPlacement(h, ctypes.byref(wp)):
        return 0, 0
    r = wp.rcNormalPosition
    return r.right - r.left, r.bottom - r.top


def _collect(include_hidden=False):
    """枚举标题含 TITLE_KEY 的窗口：[(hwnd, area, visible)]。"""
    found = []

    def cb(h, _l):
        vis = bool(u.IsWindowVisible(h))
        if include_hidden is False and not vis:
            return True
        n = u.GetWindowTextLengthW(h)
        if n == 0:
            return True
        b = ctypes.create_unicode_buffer(n + 1)
        u.GetWindowTextW(h, b, n + 1)
        if TITLE_KEY in b.value:
            w, hh = _normal_size(h)
            if w > 800 and hh > 500:
                found.append((h, w * hh, vis))
        return True

    CB = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    u.EnumWindows(CB(cb), 0)
    found.sort(key=lambda x: -x[1])
    return found


def find_hwnd():
    """按标题找委托端主窗口，取面积最大的那个；找不到返回 0。"""
    found = _collect(include_hidden=False)
    return found[0][0] if found else 0


def resolve_hwnd(wait=40.0):
    """找窗口，找不到就尝试把隐藏/最小化的窗口捞出来，最多等 wait 秒。

    计划任务在非交互上下文里跑时，委托端有可能还停在登录窗、或者窗口
    没被创建，直接 exit 3 会让整轮更新白费。这里改成「等一等 + 主动
    ShowWindow」，比立刻放弃靠谱。
    """
    global HWND
    deadline = time.time() + max(0.0, wait)
    while True:
        h = find_hwnd()
        if h:
            if u.IsIconic(h):
                # 记下来，抓完图要把它最小化回去，别把窗口留在用户屏幕上
                RESTORE_MINIMIZED[0] = True
                u.ShowWindow(h, 9)          # SW_RESTORE
            # 还原后窗口有动画，GetWindowRect 可能还有几百毫秒给回 -32000 的假坐标，
            # 固定 sleep 不够稳（2026-12-08 就栽在这：还原后 0.9s 仍读到假尺寸，
            # 于是判定「没有可用窗口」直接 exit 3）。改成轮询等它变成真尺寸。
            ok = False
            for _ in range(30):             # 最多等 3 秒
                r = wt.RECT()
                u.GetWindowRect(h, ctypes.byref(r))
                if r.right - r.left > 800 and r.bottom - r.top > 500:
                    ok = True
                    break
                time.sleep(0.1)
            if ok:
                HWND = h
                return HWND
        # 可见窗口里没有，就去隐藏窗口堆里捞，捞到就显示出来
        for hh, _a, _v in _collect(include_hidden=True):
            try:
                u.ShowWindow(hh, 9)      # SW_RESTORE
                u.SetWindowPos(hh, 0, 0, 0, 0, 0, 0x0043)  # NOSIZE|NOMOVE|NOZORDER|NOACTIVATE
            except Exception:
                pass
        if time.time() >= deadline:
            return 0
        time.sleep(2.0)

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

    hwnd = resolve_hwnd(wait=float(os.environ.get("SHOT_WAIT", "20")))
    if not hwnd:
        print("! 找不到「网上股票交易系统」窗口，委托端是不是关了？")
        # 诊断：把所有能看到的顶层窗口标题打出来，方便事后定位
        seen = []

        def _dbg(h, _l):
            n = u.GetWindowTextLengthW(h)
            if n:
                b = ctypes.create_unicode_buffer(n + 1)
                u.GetWindowTextW(h, b, n + 1)
                t = b.value
                if t and any(k in t for k in ("交易", "同花顺", "登录", "委托")):
                    seen.append("%s(vis=%d)" % (t, 1 if u.IsWindowVisible(h) else 0))
            return True

        CBd = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
        u.EnumWindows(CBd(_dbg), 0)
        print("  诊断: 相关窗口 = %r" % (seen,))
        return 3
    w, h, bgra = grab(hwnd)
    if box:
        w, h, bgra = crop(w, h, bgra, box)
    w, h, bgra = scale_up(w, h, bgra, k)
    sz = write_png(w, h, bgra, out)
    print(f"{w}x{h}  scale={k}  png={sz}B  -> {out}")
    # 默认不在这里最小化回去：collect.py 一轮要抓好几次图、还要点左侧菜单切页，
    # 中途把窗口最小化会让后面的 NAV.nav() 直接找不到窗口（2026-12-08 实测）。
    # 由 collect.py 在整轮开头还原、结尾最小化。需要独立使用时设 SHOT_REMIN=1。
    if RESTORE_MINIMIZED[0] and os.environ.get("SHOT_REMIN") == "1":
        try:
            u.ShowWindow(hwnd, 6)       # SW_MINIMIZE
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
