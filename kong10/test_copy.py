# -*- coding: utf-8 -*-
"""测试同花顺表格能否复制文本。

思路：
  1. 找到同花顺委托端主窗（标题含「网上股票交易系统」）
  2. 前置窗口，把焦点给表格区
  3. 试三种复制方式，每试一种读一次剪贴板：
       A. Ctrl+A 然后 Ctrl+C（大多数 Win32 表格控件支持全选）
       B. 鼠标点击表格左上角第一个单元格，再 Shift+点击最后一行（区域选择），Ctrl+C
       C. 直接 Ctrl+C（当前行）
  4. 打印剪贴板文本前若干行，判断是不是成交/持仓表格

结论怎么读：
  - 剪贴板出现「代码 名称 数量 均价」这类制表符分隔的行 → 能复制，自动化可走剪贴板
  - 剪贴板一直是空的或还是之前内容 → 自绘控件不支持复制，只能逐格 OCR

用法：python test_copy.py
"""
import ctypes
import ctypes.wintypes as wt
import time
import subprocess
import sys

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

SW_RESTORE = 9
VK_CONTROL = 0x11
VK_A = 0x41
VK_C = 0x43
VK_SHIFT = 0x10
KEYEVENTF_KEYUP = 0x0002


def find_window(keyword="网上股票交易系统"):
    found = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        if n == 0:
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        if keyword in buf.value:
            found.append((hwnd, buf.value))
        return True

    user32.EnumWindows(cb, 0)
    return found


def foreground(hwnd):
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
        time.sleep(0.4)
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.3)


def click(x, y):
    user32.SetCursorPos(x, y)
    time.sleep(0.12)
    user32.mouse_event(0x0002, 0, 0, 0, 0)   # LEFTDOWN
    time.sleep(0.06)
    user32.mouse_event(0x0004, 0, 0, 0, 0)   # LEFTUP
    time.sleep(0.18)


def key(vk, ctrl=False, shift=False):
    if ctrl:
        user32.keybd_event(VK_CONTROL, 0, 0, 0)
    if shift:
        user32.keybd_event(VK_SHIFT, 0, 0, 0)
    user32.keybd_event(vk, 0, 0, 0)
    time.sleep(0.05)
    user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)
    if shift:
        user32.keybd_event(VK_SHIFT, 0, KEYEVENTF_KEYUP, 0)
    if ctrl:
        user32.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)
    time.sleep(0.25)


def clipboard_text():
    """PowerShell 读剪贴板，避开 python 的 win32clipboard 依赖。"""
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"],
            capture_output=True, timeout=8,
        )
        t = r.stdout.decode("utf-8", "ignore") or ""
        return t.replace("\x00", "")
    except Exception as e:
        return f"<读取失败 {e}>"


def set_clipboard(s):
    try:
        p = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "$input | Set-Clipboard"],
            input=s.encode("utf-8", "ignore"), capture_output=True, timeout=8,
        )
        return p.returncode == 0
    except Exception:
        return False


def preview(t, n=8):
    lines = [l for l in t.splitlines() if l.strip()][:n]
    if not lines:
        return "  <空>"
    return "\n".join("  " + l[:150] for l in lines)


def main():
    wins = find_window()
    if not wins:
        print("没找到同花顺委托端窗口，请先打开「网上股票交易系统5.0」")
        return 1
    hwnd, title = wins[0]
    rect = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    L, T, R, B = rect.left, rect.top, rect.right, rect.bottom
    W, H = R - L, B - T
    print(f"窗口 hwnd={hwnd} 「{title}」 ({L},{T})-({R},{B}) {W}x{H}")

    foreground(hwnd)
    time.sleep(0.5)

    MARK = "___MARKER___"
    results = {}

    # ---- A. 点表格区，Ctrl+A + Ctrl+C ----
    print("\n[A] 点击表格区 → Ctrl+A → Ctrl+C")
    # 表格大致在窗口左中区域，避开左侧菜单和右侧按钮
    click(L + int(W * 0.42), T + int(H * 0.38))
    time.sleep(0.3)
    set_clipboard(MARK)
    key(VK_A, ctrl=True)
    key(VK_C, ctrl=True)
    time.sleep(0.6)
    tA = clipboard_text()
    results["A"] = tA
    print(f"  长度 {len(tA)}")
    print(preview(tA))

    # ---- B. 点左上单元格，Shift+点右侧和下方，Ctrl+C ----
    print("\n[B] 拖选区域（点左上 → Shift+点右下）→ Ctrl+C")
    x0, y0 = L + int(W * 0.30), T + int(H * 0.26)
    x1, y1 = L + int(W * 0.85), T + int(H * 0.62)
    click(x0, y0)
    user32.keybd_event(VK_SHIFT, 0, 0, 0)
    time.sleep(0.08)
    click(x1, y1)
    user32.keybd_event(VK_SHIFT, 0, KEYEVENTF_KEYUP, 0)
    time.sleep(0.25)
    set_clipboard(MARK)
    key(VK_C, ctrl=True)
    time.sleep(0.6)
    tB = clipboard_text()
    results["B"] = tB
    print(f"  长度 {len(tB)}")
    print(preview(tB))

    # ---- C. 单行 Ctrl+C ----
    print("\n[C] 单击一行 → Ctrl+C")
    click(L + int(W * 0.45), T + int(H * 0.34))
    time.sleep(0.25)
    set_clipboard(MARK)
    key(VK_C, ctrl=True)
    time.sleep(0.6)
    tC = clipboard_text()
    results["C"] = tC
    print(f"  长度 {len(tC)}")
    print(preview(tC))

    # ---- 结论 ----
    print("\n" + "=" * 50)
    ok = [k for k, v in results.items() if v.strip() and MARK not in v]
    if ok:
        print(f"结论：能复制 ✅  有效方式 {ok}")
        best = max(ok, key=lambda k: len(results[k]))
        print(f"  最完整的是 [{best}]，{len(results[best])} 字符")
        tab = results[best].count("\t")
        print(f"  制表符 {tab} 个 → 可解析成 {tab + 1} 列")
    else:
        print("结论：不能复制 ❌  三种方式剪贴板都没拿到表格内容")
        print("  → 自绘控件，自动取数只能逐格 OCR，或改读券商接口/导出")
    return 0


if __name__ == "__main__":
    sys.exit(main())
