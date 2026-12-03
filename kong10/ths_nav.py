# -*- coding: utf-8 -*-
"""同花顺委托端：靠 OCR 定位左侧菜单文字再点击（对窗口尺寸变化免疫）。

这套菜单是自绘控件，PostMessage 无效、UIA 读不到、坐标又随窗口尺寸漂移，
所以运行时先截图 OCR 找出目标菜单项的实际位置，再点它。
"""
import ctypes
import ctypes.wintypes as wt
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import shot as S          # noqa: E402  抓图 + PNG 生成
import ths_table as T     # noqa: E402  OCR 封装

HWND = 0            # 现场解析，别写死：同花顺重启后句柄会变
u = S.ctypes.windll.user32


def _hwnd(or_hwnd=None):
    global HWND
    if or_hwnd:
        return or_hwnd
    h = T.resolve_hwnd()
    if h:
        HWND = h
    return HWND

# 左侧树控件没被 topmost 窗口盖住的那一窄条（见 nav() 注释）
SAFE_X = 55

# 系统缩放 175%：本进程若不声明 DPI 感知，GetWindowRect 返回逻辑坐标、
# SetCursorPos 也按逻辑坐标理解，看似自洽，但 PrintWindow 出来的位图是物理
# 像素尺寸，两边一套算就会错位 1.75 倍。统一在进程启动时声明感知。
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)   # PER_MONITOR_AWARE
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def ocr_window(scale=2):
    """整窗截图 + OCR，返回 [(窗口坐标x, 窗口坐标y, 文字)]。"""
    path = os.path.join(HERE, "_nav.png")
    subprocess.run([sys.executable, os.path.join(HERE, "shot.py"),
                    "--scale", str(scale), "--out", path],
                   check=True, capture_output=True, timeout=120)
    words = T.ocr_words(path)
    return [(x / scale, y / scale, t) for x, y, w, t in words]


def find_menu(words, label, x_max=400):
    """在左侧区域里按行聚字，找出与 label 匹配的那一行，返回窗口坐标中心。"""
    chars = [(x, y, t) for x, y, t in words if x < x_max]
    chars.sort(key=lambda z: z[1])

    lines = []
    for x, y, t in chars:
        for ln in lines:
            if abs(ln["cy"] - y) <= 10:
                ln["items"].append((x, y, t))
                ln["cy"] = sum(i[1] for i in ln["items"]) / len(ln["items"])
                break
        else:
            lines.append({"cy": float(y), "items": [(x, y, t)]})

    for ln in lines:
        txt = "".join(t for _, _, t in sorted(ln["items"]))
        cleaned = "".join(ch for ch in txt if "\u4e00" <= ch <= "\u9fa5")
        if cleaned == label:
            xs = [x for x, _, _ in ln["items"]]
            # x 略往右偏，避开左侧图标；y 用行中心
            return int(sum(xs) / len(xs)) + 8, int(round(ln["cy"]))
    return None


def foreground(hwnd=None):
    """把窗口真正拿到前台。

    实测：SetForegroundWindow 会被前台锁挡住直接返回失败，
    必须先模拟一次 ALT 键（系统视为用户操作）才能解锁。
    """
    hwnd = _hwnd(hwnd)
    if not hwnd:
        return False
    u.ShowWindow(hwnd, 9)
    time.sleep(0.2)
    VK_MENU = 0x12
    u.keybd_event(VK_MENU, 0, 0, 0)
    time.sleep(0.03)
    u.keybd_event(VK_MENU, 0, 2, 0)
    time.sleep(0.06)
    ok = u.SetForegroundWindow(hwnd)
    time.sleep(0.45)
    return bool(ok) or u.GetForegroundWindow() == hwnd


def click_screen(hwnd, wx, wy):
    """点击窗口坐标 (wx, wy)：换算成屏幕坐标后用真实鼠标点。"""
    r = wt.RECT()
    u.GetWindowRect(hwnd, ctypes.byref(r))
    sx, sy = r.left + wx, r.top + wy
    u.SetCursorPos(sx, sy)
    time.sleep(0.12)
    u.mouse_event(0x0002, 0, 0, 0, 0)
    time.sleep(0.06)
    u.mouse_event(0x0004, 0, 0, 0, 0)
    return sx, sy


def nav(label, hwnd=None, verify=True):
    """切到左侧菜单 label 指向的页面。返回 (ok, 坐标)。

    坑：用户桌面上有个 Chrome 窗口是 topmost，糖住了同花顺 x>=70 的区域
    （WindowFromPoint((155,600)) 返回 Chrome_WidgetWin_1，而不是同花顺）。
    SetWindowPos(HWND_TOPMOST) 也压不过它。但左侧树控件 rect 是 (8,213,714,1428)，
    x<70 这一窄条是露出来的，点那里同样命中整行 → OCR 只取 y，x 固定用 SAFE_X。
    """
    foreground(hwnd)

    pos = find_menu(ocr_window(), label)
    if not pos:
        return False, None
    _, wy = pos
    hwnd = _hwnd(hwnd)
    sx, sy = click_screen(hwnd, SAFE_X, wy)
    time.sleep(1.0)
    return True, (sx, sy)


if __name__ == "__main__":
    label = sys.argv[1] if len(sys.argv) > 1 else "历史成交"
    ok, pos = nav(label)
    print(f"{label}: {'已点击 ' + str(pos) if ok else '未找到菜单项'}")
