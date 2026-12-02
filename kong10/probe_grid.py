# -*- coding: utf-8 -*-
"""探测同花顺表格控件能否取到文本（剪贴板 / 窗口消息 / UIA）。"""
import ctypes
import ctypes.wintypes as wt
import subprocess
import sys
import time

u = ctypes.windll.user32
HWND_MAIN = 68372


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
        out.append({
            "h": h, "cls": c.value, "txt": b.value,
            "x": r.left, "y": r.top, "w": r.right - r.left, "h_": r.bottom - r.top,
            "vis": bool(u.IsWindowVisible(h)),
        })
        return True

    u.EnumChildWindows(parent, cb, 0)
    return out


def get_clip():
    try:
        p = subprocess.run(["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"],
                           capture_output=True, timeout=10)
        return (p.stdout or b"").decode("utf-8", "ignore").replace("\x00", "")
    except Exception as e:
        return f"<err {e}>"


def set_clip(s):
    subprocess.run(["powershell", "-NoProfile", "-Command", "$input | Set-Clipboard"],
                   input=s.encode("utf-8", "ignore"), capture_output=True, timeout=10)


def click(x, y):
    u.SetCursorPos(x, y)
    time.sleep(0.1)
    u.mouse_event(0x0002, 0, 0, 0, 0)
    time.sleep(0.05)
    u.mouse_event(0x0004, 0, 0, 0, 0)
    time.sleep(0.2)


def kd(vk, up=False):
    u.keybd_event(vk, 0, 0x0002 if up else 0, 0)


def main():
    all_c = children(HWND_MAIN)
    grids = [c for c in all_c if c["cls"] == "CVirtualGridCtrl"]
    print(f"CVirtualGridCtrl 共 {len(grids)} 个：")
    for g in grids:
        print(f"  h={g['h']} 「{g['txt']}」 ({g['x']},{g['y']}) {g['w']}x{g['h_']} vis={g['vis']}")

    vis = [g for g in grids if g["vis"] and g["w"] > 500]
    if not vis:
        print("没有可见的大表格")
        return 1

    g = max(vis, key=lambda z: z["w"] * z["h_"])
    print(f"\n选最大可见表格 h={g['h']} ({g['x']},{g['y']}) {g['w']}x{g['h_']}")

    # 1) 尝试 WM_COPY / WM_KEYDOWN 消息
    print("\n[1] SendMessage WM_COPY(0x0301)")
    u.SendMessageW(g["h"], 0x0301, 0, 0)
    time.sleep(0.5)
    t = get_clip()
    print(f"  剪贴板 {len(t)} 字符: {t[:120]!r}")

    # 2) 点击表格内部，Ctrl+A / Ctrl+C
    cx, cy = g["x"] + g["w"] // 2, g["y"] + min(60, g["h_"] // 3)
    print(f"\n[2] 点击 ({cx},{cy}) → Ctrl+A → Ctrl+C")
    u.SetForegroundWindow(HWND_MAIN)
    time.sleep(0.3)
    click(cx, cy)
    set_clip("___MARK___")
    kd(0x11); kd(0x41); kd(0x41, True); kd(0x11, True)
    time.sleep(0.3)
    kd(0x11); kd(0x43); kd(0x43, True); kd(0x11, True)
    time.sleep(0.7)
    t2 = get_clip()
    print(f"  剪贴板 {len(t2)} 字符")
    for line in [l for l in t2.splitlines() if l.strip()][:6]:
        print("   ", line[:160])

    # 3) 只有 Ctrl+C（选中单行）
    print("\n[3] 单击第一行 → Ctrl+C")
    click(g["x"] + 120, g["y"] + 26)
    set_clip("___MARK___")
    kd(0x11); kd(0x43); kd(0x43, True); kd(0x11, True)
    time.sleep(0.7)
    t3 = get_clip()
    print(f"  剪贴板 {len(t3)} 字符")
    for line in [l for l in t3.splitlines() if l.strip()][:6]:
        print("   ", line[:160])

    print("\n" + "=" * 52)
    got = {k: v for k, v in (("WM_COPY", t), ("CtrlA+C", t2), ("CtrlC", t3))
           if v.strip() and "___MARK___" not in v}
    if got:
        best = max(got, key=lambda k: len(got[k]))
        print(f"结论：可复制 ✅  有效={list(got)}  最完整={best} {len(got[best])} 字符")
        print(f"  制表符 {got[best].count(chr(9))} 个")
    else:
        print("结论：不可复制 ❌  只能走 OCR / 券商接口")
    return 0


if __name__ == "__main__":
    sys.exit(main())
