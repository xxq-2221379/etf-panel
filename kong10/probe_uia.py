# -*- coding: utf-8 -*-
"""探测同花顺顶部工具栏条目 + UIA 能否读到表格内容。"""
import ctypes
import ctypes.wintypes as wt
import sys

u = ctypes.windll.user32
HWND_MAIN = 68372
TOOLBAR = 68618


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
                    "x": r.left, "y": r.top, "w": r.right - r.left, "hh": r.bottom - r.top})
        return True

    u.EnumChildWindows(parent, cb, 0)
    return out


def toolbar_items(tb):
    """ToolbarWindow32：WM_GETTEXT 拿不到条目，用 TB_GETBUTTON 麻烦；
    这里简单数一下按钮数并读 tooltip 文本。"""
    TB_BUTTONCOUNT = 0x0418
    n = u.SendMessageW(tb, TB_BUTTONCOUNT, 0, 0)
    print(f"ToolbarWindow32 h={tb} 按钮数 = {n}")
    return n


def uia_dump():
    try:
        import comtypes.client as cc
        cc.GetModule("UIAutomationCore.dll")
        import comtypes.gen.UIAutomationClient as UIA
    except Exception as e:
        print(f"  comtypes 不可用: {e}")
        return
    au = cc.CreateObject(UIA.CUIAutomation, interface=UIA.IUIAutomation)
    el = au.ElementFromHandle(HWND_MAIN)
    cond = au.CreatePropertyCondition(UIA.UIA_ControlTypePropertyId,
                                     UIA.UIA_DataGridControlId)
    found = el.FindAll(0 | 4, cond)   # TreeScope_Children|Descendants
    print(f"  UIA 找到 DataGrid {found.Length} 个")
    cond2 = au.CreatePropertyCondition(UIA.UIA_ControlTypePropertyId,
                                       UIA.UIA_TableControlId)
    f2 = el.FindAll(0 | 4, cond2)
    print(f"  UIA 找到 Table {f2.Length} 个")
    for i in range(min(f2.Length, 3)):
        t = f2.GetElement(i)
        name = t.CurrentName
        try:
            rows = t.GetCurrentPattern(UIA.UIA_GridPatternId)
            print(f"    Table[{i}] 「{name}」 rows={rows.CurrentRowCount}")
        except Exception as e:
            print(f"    Table[{i}] 「{name}」 无 grid pattern ({e})")


def main():
    toolbar_items(TOOLBAR)
    print("\nUIA 探测：")
    uia_dump()
    return 0


if __name__ == "__main__":
    sys.exit(main())
