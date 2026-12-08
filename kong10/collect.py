# -*- coding: utf-8 -*-
"""从同花顺读取真实成交 → 只保留「每日尾盘买入 / 每日早盘卖出」→ 写 data.json。

口径（用户指定）：
  · 只统计篮子里那 10 只 ETF，别的一概不要
  · 只记录两种事实：每天尾盘买的、每天早盘卖的
  · 每只 ETF 一条，另有总体汇总
  · 不做推算、不做策略解释

取数要点（血泪教训）：
  同花顺「历史成交」页默认筛「近一周」，会把前一天的成交藏起来，
  导致配对时把 D 日买入配到 D+2 的卖出上。每次读之前必须先把筛选
  切到「近一月」，并且配对严格限定「次一交易日」。
"""
import datetime
import io
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import ths_nav as NAV            # noqa: E402
import ths_table as TBL          # noqa: E402

DATA = os.path.join(HERE, "data.json")

BASKET = [
    ("513560", "香港科技ETF兴银"),
    ("513990", "港股通ETF招商"),
    ("159557", "恒生医疗ETF嘉实"),
    ("513230", "港股通消费ETF华夏"),
    ("513310", "中韩半导体ETF华泰柏瑞"),
    ("513280", "恒生生物科技ETF汇添富"),
    ("513060", "恒生医疗ETF博时"),
    ("159718", "港股医药ETF平安"),
    ("520970", "港股通创新药ETF嘉实"),
    ("520690", "港股创新药ETF博时"),
]
ORDER = {c: i for i, (c, _) in enumerate(BASKET)}
NAME = dict(BASKET)
CODES = set(ORDER)

# 「近一月」按钮在窗口坐标里的位置（顶部筛选条，y≈152）
NEAR_MONTH_XY = (975, 152)


def _ok(v):
    return v is not None and not (isinstance(v, float) and v != v)


# ---------------- 取数 ----------------
def _switch_filter():
    """把「历史成交」页筛选切到「近一月」。

    默认是「近一周」，只显示最近 5 个自然日，跨周末或隔一天就会漏掉
    昨天的成交 —— 这是上一版把 12-01 买入配到 12-03 卖出的根因。
    """
    try:
        NAV.foreground()
        NAV.click_screen(NAV.HWND, *NEAR_MONTH_XY)
        import time
        time.sleep(1.2)
        return True
    except Exception as e:                    # noqa: BLE001
        print(f"! 切换筛选失败：{e}", file=sys.stderr)
        return False


def _page(label, retry=2):
    today = datetime.date.today()
    layout = "today" if label == "当日成交" else "history"
    page_date = today.strftime("%Y%m%d") if layout == "today" else None
    last = None
    for _ in range(retry + 1):
        try:
            if not NAV.nav(label):
                raise RuntimeError(f"找不到「{label}」菜单")
            if layout == "history":
                _switch_filter()
                recs = _read_wide(layout, page_date)
            else:
                recs, _rows = TBL.read_page(layout=layout, page_date=page_date)
            if recs:
                return recs
            last = "解析出 0 条"
        except Exception as e:                # noqa: BLE001
            last = e
    raise RuntimeError(f"读「{label}」失败：{last}")


# 表格左边界（窗口坐标）。x 小于它的都是左侧菜单树，不能进表格。
TABLE_X0 = 700


def _read_wide(layout, page_date=None):
    """整窗截图 + OCR，只取表格区，用锚定行重建表格。

    两个坑都在这：
      1) 左侧菜单树（x<700）会被「归最近列」吸进日期列，拼出
         '0双向委托20261202'，必须先按 x 滤掉；
      2) 行距只有 34px 而 OCR 的 y 抖动常达 ±10px，普通 y 聚类会把
         上下两行粘成一行，直接丢行（实测丢过 10 行买入）。改用
         日期/时间列当锚点重建整行。
    """
    words = [w for w in TBL.ocr_words(_capture()) if w[0] >= TABLE_X0]
    if layout == "history":
        rows = TBL.build_rows_anchored(words, "date", r"2026\d{4}", layout="history")
    else:
        rows = TBL.build_rows_anchored(words, "time", r"\d{2}[：:]\d{2}", layout="today")
    return TBL.parse(rows, {}, page_date)


def _capture():
    """当前窗口整屏截图（scale=1，与整窗坐标一致）。

    抓图偶尔会失败（委托端正在重启、窗口被隐藏、计划任务抢不到窗口）。
    失败时把 shot.py 自己的输出一并抛出来，否则日志里只剩一句
    "exit status 3"，看不出到底缺了什么。
    """
    import subprocess
    p = os.path.join(HERE, "_page_cap.png")
    last = None
    for attempt in range(3):
        try:
            subprocess.run([sys.executable, os.path.join(HERE, "shot.py"),
                            "--scale", "1", "--out", p],
                           check=True, capture_output=True, timeout=120)
            return p
        except subprocess.CalledProcessError as e:
            out = (e.stdout or b"").decode("utf-8", "replace").strip()
            err = (e.stderr or b"").decode("utf-8", "replace").strip()
            last = "抓图失败(第%d次) rc=%s out=%r err=%r" % (attempt + 1, e.returncode, out, err)
            print("! " + last, file=sys.stderr)
            time.sleep(3)
    raise RuntimeError(last or "抓图失败")


def read_all():
    recs = []
    for label in ("历史成交", "当日成交"):
        try:
            recs += _page(label)
        except Exception as e:                # noqa: BLE001
            print(f"! {label} 跳过：{e}", file=sys.stderr)

    seen, out = set(), []
    for r in recs:
        if r["code"] not in CODES:
            continue                          # 篮外的（股票等）一概不要
        k = (r["date"], r["code"], r["op"], r["qty"], r["price"])
        if k in seen:
            continue
        seen.add(k)
        out.append(r)
    out.sort(key=lambda z: (z["date"], z["time"]))
    return out


# ---------------- 整理 ----------------
def _merge(by_day):
    """同一只可能分多笔成交，按 code 合并数量和金额，价格取加权均价。

    by_day: {date: [rec, ...]} → {date: [{code,name,qty,price,amount}, ...]}
    """
    out = {}
    for day, lst in by_day.items():
        acc = {}
        for r in lst:
            q, p = r["qty"], r["price"]
            if not q or not _ok(p):
                continue
            a = acc.setdefault(r["code"], {"qty": 0, "amt": 0.0})
            a["qty"] += q
            a["amt"] += q * p
        rows = []
        for code, a in acc.items():
            if not a["qty"]:
                continue
            rows.append({
                "code": code, "name": NAME.get(code, code),
                "qty": a["qty"],
                "price": round(a["amt"] / a["qty"], 3),
                "amount": round(a["amt"], 2),
            })
        rows.sort(key=lambda x: ORDER.get(x["code"], 99))
        if rows:
            out[day] = rows
    return dict(sorted(out.items()))


def _next_day(day, days):
    for d in days:
        if d > day:
            return d
    return None


def _merge_into(days, fresh):
    """把新读到的一天合并进已有记录：已有优先，只补不覆盖。

    为什么要这么保守：历史成交页的表格行数远超窗口高度，截图只能拍到
    可见的那几行，越靠下的日期缺得越多（实测 12-02 有 17 笔，只拍到 8 笔）。
    如果让残缺的新数据覆盖已有记录，每天的自动更新都会把之前核对好的
    行弄丢。所以规则是：
      · 某天已有的 code 一律保留原值和原数量（那是逐笔核对过的）
      · 只把已有记录里没有的 code 补进去
      · 已有记录里没有的日期，整段新增
    """
    out = {d: list(v) for d, v in days.items()}
    for day, rows in fresh.items():
        cur = out.get(day)
        if not cur:
            out[day] = list(rows)
            continue
        have = {x["code"] for x in cur}
        add = [r for r in rows if r["code"] not in have]
        if add:
            cur = cur + add
            cur.sort(key=lambda x: ORDER.get(x["code"], 99))
            out[day] = cur
    return dict(sorted(out.items()))


def build(recs, prev=None):
    buys, sells = {}, {}
    for r in recs:
        (buys if r["op"] == "买入" else sells).setdefault(r["date"], []).append(r)

    buy_days = _merge(buys)
    sell_days = _merge(sells)
    if prev:
        buy_days = _merge_into(prev.get("buy_days", {}), buy_days)
        sell_days = _merge_into(prev.get("sell_days", {}), sell_days)

    days = sorted(set(buy_days) | set(sell_days))

    rounds = []
    for bd in sorted(buy_days):
        sd = _next_day(bd, days)
        if not sd or sd not in sell_days:
            continue                          # 还没卖 → pending
        smap = {x["code"]: x for x in sell_days[sd]}
        trades = []
        for b in buy_days[bd]:
            s = smap.get(b["code"])
            if not s:
                continue
            q = min(b["qty"], s["qty"])
            cost = q * b["price"]
            recv = q * s["price"]
            trades.append({
                "code": b["code"], "name": b["name"], "qty": q,
                "buy": b["price"], "sell": s["price"],
                "cost": round(cost, 2), "recv": round(recv, 2),
                "pnl": round(recv - cost, 2),
                "pct": round((s["price"] / b["price"] - 1) * 100, 3)
                if b["price"] else 0,
            })
        if not trades:
            continue
        cost = sum(t["cost"] for t in trades)
        recv = sum(t["recv"] for t in trades)
        rounds.append({
            "id": f"R{len(rounds) + 1}",
            "buy_date": bd, "sell_date": sd, "n": len(trades),
            "cost": round(cost, 2), "recv": round(recv, 2),
            "pnl": round(recv - cost, 2),
            "pct": round((recv / cost - 1) * 100, 3) if cost else 0,
            "trades": trades,
        })

    per = {}
    for r in rounds:
        for t in r["trades"]:
            a = per.setdefault(t["code"], {
                "code": t["code"], "name": t["name"], "rounds": 0,
                "qty": 0, "cost": 0.0, "recv": 0.0, "pnl": 0.0})
            a["rounds"] += 1
            a["qty"] += t["qty"]
            a["cost"] += t["cost"]
            a["recv"] += t["recv"]
            a["pnl"] += t["pnl"]
    per_list = []
    for v in per.values():
        for k in ("cost", "recv", "pnl"):
            v[k] = round(v[k], 2)
        v["pct"] = round(v["pnl"] / v["cost"] * 100, 3) if v["cost"] else 0
        per_list.append(v)
    per_list.sort(key=lambda x: ORDER.get(x["code"], 99))

    last_buy = max(buy_days) if buy_days else None
    bought = {b["code"] for b in buy_days.get(last_buy, [])} if last_buy else set()
    sold = {t["code"] for r in rounds if r["buy_date"] == last_buy
            for t in r["trades"]}
    pending = [c for c, _ in BASKET if c in bought and c not in sold]

    total = {
        "cost": round(sum(r["cost"] for r in rounds), 2),
        "recv": round(sum(r["recv"] for r in rounds), 2),
        "pnl": round(sum(r["pnl"] for r in rounds), 2),
        "n_rounds": len(rounds),
        "n_trades": sum(r["n"] for r in rounds),
        "max_capital": round(max((r["cost"] for r in rounds), default=0), 2),
    }
    total["pct"] = round(total["pnl"] / total["cost"] * 100, 3) if total["cost"] else 0
    total["round_avg"] = round(
        sum(r["pct"] for r in rounds) / len(rounds), 3) if rounds else 0

    now = datetime.datetime.now().astimezone().replace(microsecond=0).isoformat()
    return {
        "meta": {
            "updated": now,
            "basket": [{"code": c, "name": n} for c, n in BASKET],
            "strategy": "空仓10 · 尾盘买入 / 次日早盘卖出",
            "account": "****7376",
            "broker": "国泰海通",
            "scope": "只统计篮子里的 10 只 ETF",
            "commission_note": "ETF 免印花税，佣金约万 0.1（未计入）",
            "data_source": "同花顺委托端 历史成交（近一月）+ 当日成交，逐笔核对",
        },
        "rounds": rounds,
        "buy_days": buy_days,
        "sell_days": sell_days,
        "per": per_list,
        "total": total,
        "pending": {"buy_date": last_buy, "codes": pending, "n": len(pending)},
    }


def save(d):
    with io.open(DATA, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)


def load_prev():
    try:
        with io.open(DATA, encoding="utf-8") as f:
            return json.load(f)
    except Exception:                          # noqa: BLE001
        return None


# ---------------- 窗口状态 ----------------
def _trader_hwnd():
    """按标题找委托端主窗口（同花顺重启后句柄会变，不能写死）。"""
    import ctypes
    import ctypes.wintypes as wt
    u = ctypes.windll.user32
    hit = [0]

    def cb(h, _l):
        n = u.GetWindowTextLengthW(h)
        if n == 0:
            return True
        b = ctypes.create_unicode_buffer(n + 1)
        u.GetWindowTextW(h, b, n + 1)
        if "网上股票交易系统" in b.value:
            hit[0] = h
        return True

    CB = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    u.EnumWindows(CB(cb), 0)
    return hit[0]


def pop_trader():
    """把最小化的委托端还原出来（NAV.nav 要点菜单，最小化时点不到）。

    返回 True 表示「本来是最小化的，结束后请帮我最小化回去」。
    """
    import ctypes
    u = ctypes.windll.user32
    h = _trader_hwnd()
    if not h:
        return False
    if not u.IsIconic(h):
        return False
    u.ShowWindow(h, 9)                 # SW_RESTORE
    for _ in range(30):                # 等窗口真的展开
        import ctypes.wintypes as wt
        r = wt.RECT()
        u.GetWindowRect(h, ctypes.byref(r))
        if r.right - r.left > 800 and r.bottom - r.top > 500:
            return True
        time.sleep(0.1)
    return True


def re_min_trader():
    """整轮跑完把委托端最小化回任务栏，别把窗口一直摊在用户屏幕上。"""
    import ctypes
    u = ctypes.windll.user32
    h = _trader_hwnd()
    if h:
        u.ShowWindow(h, 6)             # SW_MINIMIZE


def main():
    push = "--push" in sys.argv
    prev = load_prev()
    was_min = pop_trader()
    try:
        recs = read_all()
    finally:
        if was_min:
            re_min_trader()
    if not recs:
        print("! 没读到篮子成交，data.json 不动")
        return 2
    d = build(recs, prev)
    if not d["rounds"]:
        print("! 没配成任何一轮，data.json 不动")
        return 2
    save(d)

    t = d["total"]
    print(f"=== {len(recs)} 条篮子成交 → {t['n_rounds']} 轮 ===")
    for name, days in (("买入", d["buy_days"]), ("卖出", d["sell_days"])):
        for day, rows in days.items():
            amt = sum(r["amount"] for r in rows)
            print(f"  {name} {day}  {len(rows)} 只  {amt:,.2f}")
    for r in d["rounds"]:
        print(f"  {r['id']} {r['buy_date']}→{r['sell_date']} {r['n']}只 "
              f"{r['pnl']:+,.2f} ({r['pct']:+.3f}%)")
    print(f"  合计 {t['pnl']:+,.2f} ({t['pct']:+.3f}%)")

    if push:
        import gitpush
        gitpush.MSG_DEFAULT = f"data: kong10 买入/卖出记录 更新至 {t['n_rounds']} 轮"
        ok, note = gitpush.push(HERE, "origin", "main")
        print(f"git push: {note}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
