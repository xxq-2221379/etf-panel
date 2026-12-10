# -*- coding: utf-8 -*-
"""同花顺「历史成交 / 当日成交」表格取数：PrintWindow 抓图 → Windows OCR → 按列坐标重建。

为什么必须这么做（都实测过）：
  · 表格是 CVirtualGridCtrl 自绘控件，Ctrl+A/Ctrl+C、WM_COPY、右键菜单、UIA 全部拿不到文本
  · PrintWindow(PW_RENDERFULLCONTENT) 能后台抓到完整画面，不需要窗口在最前、不抢焦点
  · 代价是只能靠 OCR 认字，所以必须用「列坐标」和「数量×价格≈金额」恒等式把数字救回来

列坐标来自 2026-12-02 实测的「历史成交」页表头（窗口坐标，屏幕 2560x1600、窗口 rect=(0,84,2588,1628)）：
  成交日期 775 / 成交时间 887 / 证券代码 989 / 证券名称 1165 / 操作 1341 /
  成交数量 1450 / 成交均价 1564 / 成交金额 1689
"""
import ctypes
import ctypes.wintypes as wt
import io
import json
import os
import re
import struct
import subprocess
import sys
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
# 委托端窗口 HWND 不再写死：同花顺每次重启句柄都会变（实测 68372 → 265256），
# 写死会让整个采集静默失败（读历史成交解析出 0 条）。改成按窗口标题现场找。
HWND = 0
TITLE_KEY = "网上股票交易系统"


def find_hwnd():
    """按标题找委托端主窗口；找不到返回 0。"""
    u = ctypes.windll.user32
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
            # 只要够大的主窗口，排除同名的小弹窗
            if r.right - r.left > 800 and r.bottom - r.top > 500:
                found.append((h, r.right - r.left, r.bottom - r.top))
        return True

    CB = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    u.EnumWindows(CB(cb), 0)
    found.sort(key=lambda x: -x[1] * x[2])
    return found[0][0] if found else 0


def resolve_hwnd():
    """返回可用句柄；会顺手把模块级 HWND 更新成现场找到的那个。"""
    global HWND
    h = find_hwnd()
    if h:
        HWND = h
    return HWND

sys.path.insert(0, HERE)
try:
    from update import fetch_kline
except Exception:                                    # pragma: no cover
    def fetch_kline(code, mk, lmt=8):
        return []

# 表格可见区域（窗口坐标）：x0, y0, w, h
TABLE_BOX = (725, 205, 1030, 1180)

# 列硬边界（窗口坐标 x）：left, right
# 两个页面列不一样：「历史成交」带成交日期，「当日成交」没有；宽度也不同。
LAYOUTS = {
    "history": [
        ("date",   725,  831),
        ("time",   831,  938),
        ("code",   938, 1077),
        ("name",  1077, 1253),
        ("op",    1253, 1395),
        ("qty",   1395, 1507),
        ("price", 1507, 1626),
        ("amount", 1626, 1751),
    ],
    "today": [
        ("date",   730,  730),      # 当日成交没有日期列，占位（parse 时用 page_date 补）
        ("time",   730,  825),
        ("code",   825,  935),
        ("name",   935, 1060),
        ("op",    1060, 1145),
        ("qty",    1145, 1260),
        ("price", 1260, 1385),
        ("amount", 1385, 1510),
    ],
}
COLS = LAYOUTS["history"]

# 最后一列（金额）右侧还有「成交编号」「股东代码」两列，OCR 会把它们粘到金额上
# （实测 2720.00+114002010+300 → '2720000114002010300'）。留 6px 容差后一律丢弃。
TAIL_DROP = 6

# 代码 → 真实名称（OCR 对中文名常出错，这里强制纠正）
NAMES = {
    "513560": "香港科技ETF兴银",
    "513990": "港股通ETF招商",
    "159557": "恒生医疗ETF嘉实",
    "513230": "港股通消费ETF华夏",
    "513310": "中韩半导体ETF华泰柏瑞",
    "513280": "恒生生物科技ETF汇添富",
    "513060": "恒生医疗ETF博时",
    "159718": "港股医药ETF平安",
    "520970": "港股通创新药ETF嘉实",
    "520690": "港股创新药ETF博时",
}

u = ctypes.windll.user32


# ---------------- DPI ----------------
def _dpi_aware():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            u.SetProcessDPIAware()
        except Exception:
            pass


_dpi_aware()


# ---------------- 抓图 ----------------
class _BMIH(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
                ("biPlanes", wt.WORD), ("biBitCount", wt.WORD),
                ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG),
                ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD)]


def grab(hwnd=None):
    if not hwnd:
        hwnd = resolve_hwnd()
    if not hwnd:
        raise RuntimeError("找不到「网上股票交易系统」窗口，委托端是不是关了？")
    r = wt.RECT()
    u.GetWindowRect(hwnd, ctypes.byref(r))
    w, h = r.right - r.left, r.bottom - r.top
    hdc = u.GetWindowDC(hwnd)
    mdc = ctypes.windll.gdi32.CreateCompatibleDC(hdc)
    bmp = ctypes.windll.gdi32.CreateCompatibleBitmap(hdc, w, h)
    ctypes.windll.gdi32.SelectObject(mdc, bmp)
    u.PrintWindow(hwnd, mdc, 2)
    bi = _BMIH()
    bi.biSize = ctypes.sizeof(_BMIH)
    bi.biWidth, bi.biHeight = w, -h
    bi.biPlanes, bi.biBitCount, bi.biCompression = 1, 32, 0
    buf = ctypes.create_string_buffer(w * h * 4)
    ctypes.windll.gdi32.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bi), 0)
    ctypes.windll.gdi32.DeleteObject(bmp)
    ctypes.windll.gdi32.DeleteDC(mdc)
    u.ReleaseDC(hwnd, hdc)
    return w, h, buf.raw


def _png(w, h, bgra, path):
    rows = []
    for y in range(h):
        line = bgra[y * w * 4:(y + 1) * w * 4]
        rgb = bytearray(w * 3)
        rgb[0::3] = line[2::4]
        rgb[1::3] = line[1::4]
        rgb[2::3] = line[0::4]
        rows.append(b"\x00" + bytes(rgb))
    raw = b"".join(rows)

    def ch(tag, d):
        return (struct.pack(">I", len(d)) + tag + d +
                struct.pack(">I", zlib.crc32(tag + d) & 0xFFFFFFFF))

    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n"
                + ch(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                + ch(b"IDAT", zlib.compress(raw, 6))
                + ch(b"IEND", b""))


def capture(scale=2, box=None):
    """裁表格区域、放大 scale 倍、存盘，返回 (png_path, scale, ox, oy)。"""
    x0, y0, bw, bh = box or TABLE_BOX
    W, H, bgra = grab()
    bw = min(bw, W - x0)
    bh = min(bh, H - y0)

    out = bytearray()
    for yy in range(y0, y0 + bh):
        off = (yy * W + x0) * 4
        out += bgra[off:off + bw * 4]

    nw, nh = bw * scale, bh * scale
    big = bytearray(nw * nh * 4)
    for yy in range(bh):
        row = out[yy * bw * 4:(yy + 1) * bw * 4]
        wide = bytearray(nw * 4)
        for xx in range(bw):
            px = row[xx * 4:xx * 4 + 4]
            for j in range(scale):
                o = (xx * scale + j) * 4
                wide[o:o + 4] = px
        for i in range(scale):
            d = (yy * scale + i) * nw * 4
            big[d:d + nw * 4] = wide

    path = os.path.join(HERE, "_tbl.png")
    _png(nw, nh, bytes(big), path)
    return path, scale, x0, y0


# ---------------- OCR ----------------
def ocr_words(png_path):
    """调 ocr_words.ps1，返回 [(x, y, w, text)]（缩放后坐标）。"""
    ps1 = os.path.join(HERE, "ocr_words.ps1")
    txt = png_path + ".txt"
    if os.path.exists(txt):
        os.remove(txt)
    # 注意：必须 Out-File -Encoding utf8，用 > 会写成 UTF-16 导致解析全废
    subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
         f"& '{ps1}' -Path '{png_path}' | Out-File -FilePath '{txt}' -Encoding utf8"],
        capture_output=True, timeout=300,
    )
    if not os.path.exists(txt):
        raise RuntimeError("OCR 未产出文本，检查 ocr_words.ps1")

    words = []
    for ln in io.open(txt, encoding="utf-8-sig", errors="ignore"):
        p = ln.rstrip("\n").split("\t")
        if len(p) != 5:
            continue
        try:
            words.append((int(p[0]), int(p[1]), int(p[2]), p[4]))
        except ValueError:
            continue
    return words


# ---------------- 重建表格 ----------------
def build_rows(words, scale, ox, oy, layout="history"):
    cols = LAYOUTS.get(layout, COLS)
    lines = []
    for x, y, w, t in words:
        gx, gy = ox + x / scale, oy + y / scale
        for ln in lines:
            if abs(ln["y"] - gy) < 9:
                ln["words"].append((gx, t))
                break
        else:
            lines.append({"y": gy, "words": [(gx, t)]})

    lines.sort(key=lambda z: z["y"])
    tail = max(hi for _, _, hi in cols) + TAIL_DROP
    rows = []
    for ln in lines:
        cells = {k: [] for k, _, _ in cols}
        for gx, t in sorted(ln["words"]):
            if gx >= tail:                        # 金额列右侧的成交编号/股东代码，一律丢掉
                continue
            best = None
            for k, lo, hi in cols:
                if lo <= gx < hi:
                    best = k
                    break
            if best is None:                      # 落在列外→归最近列
                best = min(cols, key=lambda c: min(abs(gx - c[1]), abs(gx - c[2])))[0]
            cells[best].append(t)
        rows.append({"y": round(ln["y"], 1),
                     **{k: "".join(v) for k, v in cells.items()}})
    return rows


def build_rows_anchored(words, anchor_key, pattern, tol=9, layout="history"):
    """以某一列（日期/时间）里符合 pattern 的字为锚点，重建整行。

    比 build_rows 的「y 距离聚类」稳得多：同花顺行距只有 34px，OCR 的
    y 抖动常达 ±10px，聚类会把上下两行粘成一行，拼出两套数字，整行作废
    （实测丢了 10 行买入）。而日期/时间列每行必有一个、且格式固定，
    拿它当锚就不会错行。
    """
    cols = LAYOUTS.get(layout, COLS)
    rng = [(lo, hi) for k, lo, hi in cols if k == anchor_key]
    if not rng:
        return []
    alo, ahi = rng[0]

    anchors = []
    for x, y, w, t in words:
        if alo <= x < ahi and re.search(pattern, t or ""):
            anchors.append(y)
    anchors.sort()
    merged = []
    for y in anchors:
        if merged and abs(merged[-1] - y) < 4:      # 同一行的重复锚点
            continue
        merged.append(y)

    tail = max(hi for _, _, hi in cols) + TAIL_DROP
    rows = []
    for ay in merged:
        cells = {k: [] for k, _, _ in cols}
        for x, y, w, t in words:
            if abs(y - ay) > tol:
                continue
            if x >= tail:                         # 金额列右侧的成交编号/股东代码，一律丢掉
                continue
            best = None
            for k, lo, hi in cols:
                if lo <= x < hi:
                    best = k
                    break
            if best is None:                          # 落列外 → 归最近列
                best = min(cols, key=lambda c: min(abs(x - c[1]), abs(x - c[2])))[0]
            cells[best].append((x, t))
        rows.append({"y": round(ay, 1),
                     **{k: "".join(t for _, t in sorted(v)) for k, v in cells.items()}})
    return rows


def _dec_candidates(s):
    """OCR 常把小数点吃掉：'0664'→0.664、'23940'→23.94。
    枚举所有插点位置（最多 3 位小数），交给恒等式挑。"""
    s = re.sub(r"[^\d.]", "", s or "")
    if "." in s:
        try:
            return [float(s)]
        except ValueError:
            return []
    out = []
    for i in range(1, len(s)):
        for dp in (1, 2, 3):
            if i + dp != len(s):
                continue
            try:
                out.append(float(s[:i] + "." + s[i:]))
            except ValueError:
                pass
    try:
        out.append(float(s))
    except ValueError:
        pass
    return out


def _n_dec(v):
    s = ("%.6f" % v).rstrip("0")
    return len(s.split(".")[-1]) if "." in s else 0


def _vote_dp(raws):
    """从本页"小数点还在"的那些单元格里投票出该列的小数位数。

    这一步很关键：OCR 丢点后 '6000×52.4=314400' 与 '6000×0.524=3144' 都自洽，
    光靠数量×价格≈金额 判不出来，会把价格整体放大 100 倍。
    但同一列里其它行（0.664 / 0.836 / 0.975）是明确 3 位小数，投票即可定标。
    """
    from collections import Counter
    c = Counter()
    for s in raws:
        s = (s or "").strip()
        if "." not in s:
            continue
        try:
            c[_n_dec(float(re.sub(r"[^\d.]", "", s)))] += 1
        except ValueError:
            continue
    return c.most_common(1)[0][0] if c else None


def _resolve(qty, price_raw, amount_raw, anchor=None, dp_price=None, dp_amount=None):
    """用「数量×价格≈金额」+ 小数位投票 + 涨跌幅锚定 反推真实价格/金额。"""
    q = None
    qs = re.sub(r"\D", "", (qty or ""))
    if qs:
        q = int(qs)

    pc = _dec_candidates(price_raw)
    ac = _dec_candidates(amount_raw)

    best = None
    for p in pc:
        for a in ac:
            if q and abs(q * p - a) > 1.0:
                continue
            score = 0
            if q and abs(q * p - a) <= max(1.0, a * 0.002):
                score += 100
            # 小数位与本页多数一致 → 强加分；不一致 → 扣分
            if dp_price is not None:
                score += 30 if _n_dec(p) == dp_price else -30 * abs(_n_dec(p) - dp_price)
            if dp_amount is not None:
                score += 10 if _n_dec(a) == dp_amount else -10 * abs(_n_dec(a) - dp_amount)
            if anchor:
                if abs(p - anchor) / anchor > 0.30:
                    score -= 500
                score -= abs(p - anchor) / anchor * 50
            if best is None or score > best[0]:
                best = (score, p, a)

    if best:
        return q, best[1], best[2]
    p = pc[0] if pc else None
    a = ac[0] if ac else None
    return q, p, a


def parse(rows, anchors=None, page_date=None):
    """清洗成结构化成交记录。

    anchors:   {code: 前收价}，用涨跌幅锚定反推价格
    page_date: 「当日成交」页没有日期列，用外部传入的当天日期补上
    """
    # 先按"是本页多数小数位"给价格/金额列定标
    dp_price = _vote_dp([r.get("price") for r in rows])
    dp_amount = _vote_dp([r.get("amount") for r in rows])

    recs = []
    for r in rows:
        code = re.sub(r"\D", "", r.get("code", ""))
        if not re.fullmatch(r"\d{6}", code):
            continue
        op_raw = r.get("op", "")
        if "买" in op_raw:
            op = "买入"
        elif "卖" in op_raw:
            op = "卖出"
        else:
            continue
        name = NAMES.get(code) or re.sub(r"[^\u4e00-\u9fa5A-Za-z]", "", r.get("name", ""))
        q, p, a = _resolve(r.get("qty"), r.get("price"), r.get("amount"),
                           (anchors or {}).get(code), dp_price, dp_amount)
        d = re.sub(r"\D", "", r.get("date", ""))
        if not re.fullmatch(r"\d{8}", d):
            d = re.sub(r"\D", "", page_date or "")
        if not re.fullmatch(r"\d{8}", d):
            continue
        t = re.sub(r"\D", "", r.get("time", ""))
        t = (t[:2] + ":" + t[2:4] + ":" + t[4:6]) if len(t) >= 6 else t
        recs.append({
            "date": f"{d[:4]}-{d[4:6]}-{d[6:]}", "time": t,
            "code": code, "name": name, "op": op,
            "qty": q, "price": p, "amount": a,
            "_raw": {"qty": r.get("qty"), "price": r.get("price"), "amount": r.get("amount")},
        })
    return recs


def anchors_for(codes, date):
    """取 date 前一交易日收盘价做锚。简化：取最近 5 根，取 date 之前的最后一根。"""
    out = {}
    for c in codes:
        mk = "1" if c.startswith(("6", "5")) else "0"
        try:
            bars = fetch_kline(c, mk, 10)
        except Exception:
            bars = []
        if not bars:
            continue
        prev = None
        for b in bars:
            # fetch_kline 返回 [(date, open, close), ...]，按时间升序
            if b[0] < date:
                prev = b[2]
        if prev:
            out[c] = prev
    return out


def read_page(scale=2, box=None, layout="history", page_date=None):
    """一步读当前页全部成交（自动补锚）。"""
    png, sc, ox, oy = capture(scale, box)
    words = ocr_words(png)
    rows = build_rows(words, sc, ox, oy, layout)

    codes = {re.sub(r"\D", "", r.get("code", "")) for r in rows}
    codes = {c for c in codes if re.fullmatch(r"\d{6}", c)}
    d = page_date
    if not d:
        for r in rows:
            dd = re.sub(r"\D", "", r.get("date", ""))
            if re.fullmatch(r"\d{8}", dd):
                d = f"{dd[:4]}-{dd[4:6]}-{dd[6:]}"
                break
    anchors = anchors_for(codes, d) if d else {}
    return parse(rows, anchors, page_date), rows


def main():
    jout = None
    if "--json" in sys.argv:
        jout = sys.argv[sys.argv.index("--json") + 1]

    recs, rows = read_page()
    print(f"{len(rows)} 行 → {len(recs)} 条成交\n")
    hd = "{:<12}{:<10}{:<8}{:<24}{:<6}{:>8}{:>10}{:>12}"
    print(hd.format("日期", "时间", "代码", "名称", "操作", "数量", "均价", "金额"))
    print("-" * 92)
    for r in recs:
        print(hd.format(r["date"], r["time"], r["code"], r["name"][:10], r["op"],
                        r["qty"] or 0, f"{r['price'] or 0:.3f}", f"{r['amount'] or 0:.2f}"))

    b = sum(r["amount"] or 0 for r in recs if r["op"] == "买入")
    s = sum(r["amount"] or 0 for r in recs if r["op"] == "卖出")
    print("-" * 92)
    print(f"买入合计 {b:.2f}　卖出合计 {s:.2f}")

    if jout:
        with open(jout, "w", encoding="utf-8") as f:
            json.dump(recs, f, ensure_ascii=False, indent=2)
        print(f"\n已写 {jout}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
