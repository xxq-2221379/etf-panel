# -*- coding: utf-8 -*-
"""只读验证：还原最小化窗口 -> PrintWindow 抓图 -> 立刻最小化回去。
不做任何鼠标点击、不切页、不下单。"""
import ctypes, ctypes.wintypes as wt, subprocess, os, sys, time
u = ctypes.windll.user32
try: ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception: pass

KONG = r"C:\Users\22213\Desktop\etf-t0-backtest\site\kong10"
PY = sys.executable
HW = 0
def cb(hwnd, _l):
    global HW
    n = u.GetWindowTextLengthW(hwnd)
    if n == 0: return True
    b = ctypes.create_unicode_buffer(n + 1)
    u.GetWindowTextW(hwnd, b, n + 1)
    if "\u7f51\u4e0a\u80a1\u7968\u4ea4\u6613\u7cfb\u7edf" in b.value:
        HW = hwnd
    return True
CB = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
u.EnumWindows(CB(cb), 0)
print("hwnd =", HW, " icon =", u.IsIconic(HW))

was_iconic = bool(u.IsIconic(HW))
if was_iconic:
    u.ShowWindow(HW, 4)      # SW_SHOWNOACTIVATE
    time.sleep(1.2)
    print("已还原(不抢焦点)")

out = os.path.join(KONG, "_decode_probe.png")
t0 = time.time()
r = subprocess.run([PY, os.path.join(KONG, "shot.py"), "--scale", "1", "--out", out],
                   capture_output=True, text=True, timeout=120)
print("shot rc =", r.returncode, " %.1fs" % (time.time()-t0))
print("stdout:", r.stdout.strip())
print("stderr:", r.stderr.strip()[:500])
if os.path.exists(out):
    print("png =", os.path.getsize(out), "B")
    os.remove(out)

if was_iconic:
    u.ShowWindow(HW, 6)      # SW_MINIMIZE
    print("已最小化回去，icon =", u.IsIconic(HW))