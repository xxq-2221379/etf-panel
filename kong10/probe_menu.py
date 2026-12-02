# -*- coding: utf-8 -*-
"""同花顺表格右键菜单探测：看有没有「导出 / 复制」类入口。"""
import ctypes
import ctypes.wintypes as wt
import subprocess
import sys
import time

u = ctypes.windll.user32
HWND_MAIN = 68372
GRID = 99753046


def all_windows():
    out = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(h, _):
        if not u.IsWindowVisible(h):
            return True
        c = ctypes.create_unicode_buffer(256)
        u.GetClassNameW(h, c, 256)
        n = u.GetWindowTextLengthW(h)
        b = ctypes.create_unicode_buffer(n + 2)
        u.GetWindowTextW(h, b, n + 2)
        r = wt.RECT()
        u.GetWindowRect(h, ctypes.byref(r))
        out.append({"h": h, "cls": c.value, "txt": b.value,
                    "x": r.left, "y": r.top, "w": r.right - r.left, "hh": r.bottom - r.top})
        return True

    u.EnumWindows(cb, 0)
    return out


def children(parent):
    out = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(h, _):
        c = ctypes.create_unicode_buffer(256)
        u.GetClassNameW(h, c, 256)
        n = u.GetWindowTextLengthW(h)
        b = ctypes.create_unicode_buffer(n + 2)
        u.GetWindowTextW(h, b, n + 2)
        r = wt.RECT()
        u.GetWindowRect(h, ctypes.byref(r))
        out.append({"h": h, "cls": c.value, "txt": b.value,
                    "x": r.left, "y": r.top, "w": r.right - r.left, "hh": r.bottom - r.top,
                    "vis": bool(u.IsWindowVisible(h))})
        return True

    u.EnumChildWindows(parent, cb, 0)
    return out


def right_click(x, y):
    u.SetCursorPos(x, y)
    time.sleep(0.12)
    u.mouse_event(0x0008, 0, 0, 0, 0)
    time.sleep(0.06)
    u.mouse_event(0x0010, 0, 0, 0, 0)
    time.sleep(0.6)


def main():
    before = {w["h"] for w in all_windows()}
    print("右键表格前窗口数:", len(before))

    u.SetForegroundWindow(HWND_MAIN)
    time.sleep(0.4)
    # 右键点表格中部一行
    right_click(700, 300)

    after = all_windows()
    new = [w for w in after if w["h"] not in before]
    print(f"右键后新增 {len(new)} 个窗口：")
    for w in new:
        print(f"  h={w['h']} cls={w['cls']} 「{w['txt']}」 ({w['x']},{w['y']}) {w['w']}x{w['hh']}")

    # 菜单通常是 #32768 或 PopupMenu
    menus = [w for w in after if w["cls"] in ("#32768", "PopupMenu", "ToolbarWindow32")
             and w["w"] > 40]
    for m in menus:
        print(f"\n菜单窗口 h={m['h']} cls={m['cls']} ({m['x']},{m['y']}) {m['w']}x{m['hh']}")
        kids = children(m["h"])
        for k in kids:
            if k["txt"].strip():
                print(f"   - 「{k['txt']}」 ({k['x']},{k['y']})")

    # 如果没拿到，直接枚举整个桌面所有含「导出/复制/Excel」文字的子控件
    print("\n全局搜索含「导出/复制/Excel」的控件：")
    hits = 0
    for w in after:
        for k in children(w["h"]):
            t = k["txt"]
            if any(x in t for x in ("导出", "复制", "Excel", "另存")):
                print(f"  [{w['txt'][:16] or w['cls']}] h={k['h']} 「{t}」 vis={k['vis']}")
                hits += 1
    if not hits:
        print("  （无）")

    # 按 ESC 关掉右键菜单
    u.keybd_event(0x1B, 0, 0, 0)
    u.keybd_event(0x1B, 0, 2, 0)
    return 0


if __name__ == "__main__":
    sys.exit(main())
