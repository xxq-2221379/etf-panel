# -*- coding: utf-8 -*-
"""从同花顺读取真实成交 → 重算「空仓10」逐轮收益 → 写回 data.json。

流程：
  1. 前台化同花顺委托端（ALT 解锁前台锁）
  2. 依次切「历史成交」「当日成交」两页，各抓图 OCR 解析
  3. 合并去重，只保留篮子里那 10 只 ETF
  4. 按「D 日买入 → 下一交易日卖出」配对成 round
  5. 写 data.json 的 rounds / pending / meta.updated
  6. 加 --push 时 git 提交推送

只依赖标准库 + 本目录的 ths_table / ths_nav / update。
"""
import datetime
import io
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import ths_nav as NAV            # noqa: E402
import ths_table as TBL          # noqa: E402

DATA = os.path.join(HERE, "data.json")

# 篮子里那 10 只（顺序即页面展示顺序）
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
BMAP = dict(BASKET)
CODES = {c for c, _ in BASKET}
BASKET_ORDER = BASKET


# ---------------- 取数 ----------------
def _page(label, retry=2):
    """切到 label 页并解析全部成交。切页失败会重试。"""
    today = datetime.date.today()
    layout = "today" if label == "当日成交" else "history"
    page_date = today.strftime("%Y%m%d") if layout == "today" else None
    last = None
    for i in range(retry + 1):
        try:
            if not NAV.nav(label):
                raise RuntimeError(f"找不到「{label}」菜单")
            recs, rows = TBL.read_page(layout=layout, page_date=page_date)
            if recs:
                return recs
            last = f"解析出 0 条（OCR {len(rows)} 行）"
        except Exception as e:                # noqa: BLE001
            last = e
    raise RuntimeError(f"读「{label}」失败：{last}")


def read_all():
    """历史成交（默认近一周）+ 当日成交，合并去重。"""
    recs = []
    for label in ("历史成交", "当日成交"):
        try:
            recs += _page(label)
        except Exception as e:                # noqa: BLE001
            print(f"! {label} 跳过：{e}", file=sys.stderr)

    seen, out = set(), []
    for r in recs:
        k = (r["date"], r["time"], r["code"], r["op"], r["qty"], r["price"])
        if k in seen:
            continue
        seen.add(k)
        out.append(r)
    out.sort(key=lambda z: (z["date"], z["time"]))
    return out


def _sanity(recs):
    """硬校验：价格必须落在前收 ±30% 内，否则判定 OCR 解析失败。

    OCR 丢小数点会让价格整体放大/缩小 10/100 倍，而"数量×价格≈金额"在
    放大后依然自洽，靠恒等式救不回来。用前收价兜底拦截，宁可报错也不写脏数据。
    """
    codes = {r["code"] for r in recs}
    first = {}
    for r in recs:
        first.setdefault(r["code"], r["date"])
    bad = []
    for c in codes:
        anch = TBL.anchors_for({c}, first[c]).get(c)
        if not anch:
            continue
        for r in recs:
            if r["code"] != c or not r["price"]:
                continue
            if abs(r["price"] - anch) / anch > 0.30:
                bad.append(f"{r['date']} {c} {r['op']} {r['qty']}@{r['price']}"
                           f"（前收 {anch}）")
    return bad


# ---------------- 配对成轮 ----------------
def build_rounds(recs):
    """D 日篮子买入 → 下一交易日篮子卖出，配成一轮。

    配对规则（对本策略足够且不会配错）：
      · 同一 code 的买入按时间顺序排成队列
      · 某日卖出某 code，就从该 code 的买入队列里按先后弹出对应股数
      · 一轮 = 同一天买入、且这些买入在同一天被卖光的那些 trade
    实际上每天只买一次、次日只卖一次，所以直接按「买入日」分桶即可，
    卖出日均取该 code 在买入日之后的第一笔卖出。
    """
    buys = [r for r in recs if r["op"] == "买入" and r["code"] in CODES]
    sells = [r for r in recs if r["op"] == "卖出" and r["code"] in CODES]

    by_day = {}
    for b in buys:
        by_day.setdefault(b["date"], []).append(b)

    sell_by_code = {}
    for s in sells:
        sell_by_code.setdefault(s["code"], []).append(s)

    rounds = []
    for day in sorted(by_day):
        trades = []
        sell_dates = set()
        for b in by_day[day]:
            qs = [s for s in sell_by_code.get(b["code"], []) if s["date"] > day]
            if not qs:
                continue                        # 还没卖 → 留在 pending
            s = qs[0]
            sell_dates.add(s["date"])
            trades.append({
                "code": b["code"], "name": BMAP.get(b["code"], b["name"]),
                "qty": b["qty"], "buy": b["price"], "sell": s["price"],
            })
        if not trades:
            continue

        cost = sum(t["qty"] * t["buy"] for t in trades)
        recv = sum(t["qty"] * t["sell"] for t in trades)
        sd = sorted(sell_dates)[0]
        rounds.append({
            "id": "", "buy_date": day, "sell_date": sd,
            "buy_label": day[5:], "sell_label": sd[5:],
            "note": f"{len(trades)} 只执行",
            "trades": trades,
            "_cost": round(cost, 2), "_recv": round(recv, 2),
        })

    for i, r in enumerate(rounds, 1):
        r["id"] = f"R{i}"
    return rounds


def build_pending(rounds, recs):
    """最近一次买入里，还没卖出的那些 → 待观察。"""
    buys = [r for r in recs if r["op"] == "买入" and r["code"] in CODES]
    if not buys:
        return []
    last = max(r["date"] for r in buys)
    done = set()
    for rd in rounds:
        if rd["buy_date"] == last:
            done |= {t["code"] for t in rd["trades"]}
    left = [b for b in buys if b["date"] == last and b["code"] not in done]
    if not left:
        return []
    # 同一只可能分多笔成交（分批挂单），按代码去重，只数按「几只」算不按「几笔」算
    seen, uniq = set(), []
    for b in left:
        if b["code"] in seen:
            continue
        seen.add(b["code"])
        uniq.append(b["code"])
    # 按篮子顺序排，一眼能看出缺了哪只
    order = {c: i for i, (c, _, _) in enumerate(BASKET_ORDER)} if BASKET_ORDER else {}
    uniq.sort(key=lambda c: order.get(c, 999))
    missing = [c for c in order if c not in seen] if order else []
    return [{
        "buy_date": last, "sell_date": "次一交易日",
        "label": f"{last[5:]} 尾盘",
        "status": f"已持有 {len(uniq)}/{len(order) or len(uniq)} 只，待次日早盘卖出",
        "codes": uniq,
        "missing": missing,
    }]


# ---------------- 落盘 ----------------
def load():
    with io.open(DATA, encoding="utf-8") as f:
        return json.load(f)


def save(d):
    # indent 必须与 update.py 一致，否则两个脚本交替写会让 git diff 全是噪声
    with io.open(DATA, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)


def main():
    push = "--push" in sys.argv

    d = load()
    recs = read_all()

    bad = _sanity(recs)
    if bad:
        print("! 价格异常，拒绝写入（OCR 可能丢小数点）：")
        for b in bad[:10]:
            print("   ", b)
        return 3

    rounds = build_rounds(recs)
    pure = [{k: v for k, v in r.items() if not k.startswith("_")} for r in rounds]
    pending = build_pending(rounds, recs)

    if not pure:
        print("! 没读到任何篮子成交，data.json 不动")
        return 2

    import datetime
    now = datetime.datetime.now().astimezone().replace(microsecond=0).isoformat()

    d["rounds"] = pure
    d["pending"] = pending
    d["meta"]["updated"] = now
    d["meta"]["data_source"] = "同花顺委托端 历史成交 / 当日成交 自动解析（OCR）"
    save(d)

    tc = sum(r["_cost"] for r in rounds)
    tr = sum(r["_recv"] for r in rounds)
    print(f"=== 写入 {len(pure)} 轮，{len(recs)} 条成交 ===")
    for r in rounds:
        p = r["_recv"] - r["_cost"]
        pct = p / r["_cost"] * 100 if r["_cost"] else 0
        print(f"  {r['id']}  {r['buy_date']}→{r['sell_date']}  "
              f"{len(r['trades'])} 只  投入 {r['_cost']:>10,.2f}  "
              f"回款 {r['_recv']:>10,.2f}  盈亏 {p:>+9,.2f} ({pct:+.2f}%)")
    print(f"  合计投入周转 {tc:,.2f}  回款 {tr:,.2f}  盈亏 {tr - tc:+,.2f}")
    if pending:
        print(f"  待卖：{pending[0]['status']}")

    if push:
        _git(pure, now)
    return 0


def _git(rounds, now):
    import gitpush
    gitpush.MSG_DEFAULT = f"data: kong10 更新至 {now[:16]}（{len(rounds)} 轮）"
    ok, note = gitpush.push(HERE, "origin", "main")
    print(f"git push: {note}")
    return ok


if __name__ == "__main__":
    sys.exit(main())
