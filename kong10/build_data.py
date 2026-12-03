# -*- coding: utf-8 -*-
"""把已核对过的真实成交整理成 data.json：只留「每日尾盘买入 / 每日早盘卖出」。

数据来源：同花顺委托端 历史成交（筛选切到「近一月」才含 12-02）+ 当日成交。
每条都是人工核对过的成交记录，不做任何推算。
"""
import io
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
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

# 每日尾盘买入：date -> [(code, qty, price)]
BUYS = {
    "2026-11-30": [
        ("159557", 2300, 1.337), ("159718", 3800, 0.841), ("513060", 6000, 0.524),
        ("513230", 3600, 0.863), ("513280", 3100, 1.028), ("513310", 800, 3.872),
        ("513560", 3500, 0.894), ("513990", 3200, 0.984), ("520690", 4900, 0.657),
        ("520970", 3800, 0.835),
    ],
    "2026-12-01": [
        ("159718", 2500, 0.840), ("513230", 3500, 0.862), ("513280", 700, 1.035),
        ("513310", 1200, 3.740), ("513990", 4100, 0.979), ("520690", 5000, 0.665),
    ],
    "2026-12-02": [
        ("159557", 3500, 1.350), ("159718", 5800, 0.847), ("513060", 9200, 0.530),
        ("513230", 5600, 0.859), ("513280", 4600, 1.043), ("513310", 1200, 3.835),
        ("513560", 2600, 0.871), ("513990", 2400, 0.976), ("520690", 7500, 0.672),
        ("520970", 2800, 0.843),
    ],
}

# 每日早盘卖出：date -> [(code, qty, price)]
SELLS = {
    "2026-12-01": [
        ("159557", 2300, 1.357), ("159718", 3800, 0.862), ("513060", 6000, 0.534),
        ("513230", 3600, 0.856), ("513280", 3100, 1.060), ("513310", 800, 3.873),
        ("513560", 3500, 0.882), ("513990", 3200, 0.979), ("520690", 4900, 0.709),
        ("520970", 3800, 0.854),
    ],
    "2026-12-02": [
        ("159718", 2500, 0.836), ("513230", 3500, 0.856), ("513280", 700, 1.048),
        ("513310", 1200, 3.860), ("513990", 4100, 0.975), ("520690", 5000, 0.664),
    ],
    "2026-12-03": [
        ("159557", 3500, 1.377), ("159718", 5800, 0.852), ("513060", 9200, 0.533),
        ("513230", 5600, 0.858), ("513280", 4600, 1.054), ("513310", 1200, 3.874),
        ("513560", 2600, 0.876), ("513990", 2400, 0.976), ("520690", 7500, 0.679),
        ("520970", 2800, 0.852),
    ],
}


def _sort(lst):
    return sorted(lst, key=lambda x: ORDER.get(x[0], 99))


def build():
    buy_days = {
        d: [{"code": c, "name": NAME[c], "qty": q, "price": p,
             "amount": round(q * p, 2)} for c, q, p in _sort(v)]
        for d, v in sorted(BUYS.items())
    }
    sell_days = {
        d: [{"code": c, "name": NAME[c], "qty": q, "price": p,
             "amount": round(q * p, 2)} for c, q, p in _sort(v)]
        for d, v in sorted(SELLS.items())
    }

    # 按「D 日买 → 下一个有卖出的交易日卖」配对
    rounds = []
    for bd in sorted(BUYS):
        sds = [d for d in SELLS if d > bd]
        if not sds:
            continue
        sd = min(sds)
        smap = {c: (q, p) for c, q, p in SELLS[sd]}
        trades = []
        for c, q, bp in BUYS[bd]:
            if c not in smap:
                continue
            sq, sp = smap[c]
            qq = min(q, sq)
            cost, recv = qq * bp, qq * sp
            trades.append({
                "code": c, "name": NAME[c], "qty": qq,
                "buy": bp, "sell": sp,
                "cost": round(cost, 2), "recv": round(recv, 2),
                "pnl": round(recv - cost, 2),
                "pct": round((sp / bp - 1) * 100, 3) if bp else 0,
            })
        if not trades:
            continue
        cost = sum(t["cost"] for t in trades)
        recv = sum(t["recv"] for t in trades)
        rounds.append({
            "id": f"R{len(rounds) + 1}",
            "buy_date": bd, "sell_date": sd,
            "n": len(trades),
            "cost": round(cost, 2), "recv": round(recv, 2),
            "pnl": round(recv - cost, 2),
            "pct": round((recv / cost - 1) * 100, 3) if cost else 0,
            "trades": trades,
        })

    # 每只 ETF 累计
    per = {}
    for r in rounds:
        for t in r["trades"]:
            a = per.setdefault(t["code"], {
                "code": t["code"], "name": t["name"],
                "rounds": 0, "qty": 0, "cost": 0.0, "recv": 0.0, "pnl": 0.0})
            a["rounds"] += 1
            a["qty"] += t["qty"]
            a["cost"] += t["cost"]
            a["recv"] += t["recv"]
            a["pnl"] += t["pnl"]
    per_list = []
    for v in per.values():
        v["cost"] = round(v["cost"], 2)
        v["recv"] = round(v["recv"], 2)
        v["pnl"] = round(v["pnl"], 2)
        v["pct"] = round(v["pnl"] / v["cost"] * 100, 3) if v["cost"] else 0
        per_list.append(v)
    per_list.sort(key=lambda x: ORDER.get(x["code"], 99))

    # 待卖出：最后买入日里还没配到卖出的
    last_buy = max(BUYS)
    sold = set()
    for r in rounds:
        if r["buy_date"] == last_buy:
            sold |= {t["code"] for t in r["trades"]}
    pending = [c for c, _, _ in BUYS[last_buy] if c not in sold]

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

    import datetime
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
        "pending": {
            "buy_date": last_buy,
            "codes": pending,
            "n": len(pending),
        },
    }


if __name__ == "__main__":
    d = build()
    with io.open(DATA, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)
    t = d["total"]
    print(f"轮次 {t['n_rounds']}  成交 {t['n_trades']} 笔")
    for r in d["rounds"]:
        print(f"  {r['id']} {r['buy_date']}→{r['sell_date']} "
              f"{r['n']}只 投入{r['cost']:>9,.2f} 回款{r['recv']:>9,.2f} "
              f"盈亏{r['pnl']:>+8,.2f} ({r['pct']:+.3f}%)")
    print(f"  合计 投入 {t['cost']:,.2f} 回款 {t['recv']:,.2f} "
          f"盈亏 {t['pnl']:+,.2f} ({t['pct']:+.3f}%)")
    print(f"  单轮平均 {t['round_avg']:+.3f}%  占用峰值 {t['max_capital']:,.2f}")
    print(f"  待卖 {d['pending']['n']} 只：{d['pending']['codes']}")
