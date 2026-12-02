# -*- coding: utf-8 -*-
"""空仓10 看板数据更新。

用法：
    python update.py            # 更新模型口径 + 刷新行情快照
    python update.py --push     # 更新后提交并推送 GitHub

模型口径（= 用户策略的定义，可完全自动化）：
    第 D 个交易日收盘价买入 10 只等权 → 第 D+1 个交易日开盘价卖出。
实际口径（rounds）来自同花顺成交核对，手工维护，脚本不覆盖。

注意：本机 Python 没有 requests，全部走 urllib。
"""
import json
import os
import sys
import time
import urllib.request
import urllib.error
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data.json")

# 空仓10 篮子（与 clip_basket.txt 一致）
BASKET = [
    ("513560", "香港科技ETF兴银", 1),
    ("513990", "港股通ETF招商", 1),
    ("159557", "恒生医疗ETF嘉实", 0),
    ("513230", "港股通消费ETF华夏", 1),
    ("513310", "中韩半导体ETF华泰柏瑞", 1),
    ("513280", "恒生生物科技ETF汇添富", 1),
    ("513060", "恒生医疗ETF博时", 1),
    ("159718", "港股医药ETF平安", 0),
    ("520970", "港股通创新药ETF嘉实", 1),
    ("520690", "港股创新药ETF博时", 1),
]

CAPITAL = 31476.20          # 单轮占用本金（11-30 那轮实际投入）
MODEL_DAYS = 12             # 模型口径保留多少个交易日

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}


def _get(url, timeout=12, retry=3):
    """东财偶尔直接断连，重试几次。"""
    last = None
    for i in range(retry):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "ignore")
        except Exception as e:
            last = e
            time.sleep(0.6 * (i + 1))
    raise last


def fetch_kline(code, mk, lmt=MODEL_DAYS + 6):
    """日K（前复权）。返回 [(date, open, close), ...] 升序。
    腾讯为主源（稳定），东财备用。"""
    sym = ("sh" if mk == 1 else "sz") + code
    try:
        u = ("https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
             f"?param={sym},day,,,{lmt},qfq")
        j = json.loads(_get(u))
        node = (j.get("data") or {}).get(sym) or {}
        rows = node.get("qfqday") or node.get("day") or []
        out = []
        for p in rows:
            if len(p) < 3:
                continue
            try:
                out.append((p[0], float(p[1]), float(p[2])))
            except ValueError:
                continue
        if out:
            return out
    except Exception:
        pass

    secid = ("1." if mk == 1 else "0.") + code
    u = (
        "https://push2his.eastmoney.com/api/qt/stock/kline/get"
        f"?secid={secid}&fields1=f1,f2,f3,f4,f5"
        "&fields2=f51,f52,f53,f54,f55&klt=101&fqt=1"
        f"&end=20500101&lmt={lmt}"
    )
    j = json.loads(_get(u))
    out = []
    for line in (j.get("data") or {}).get("klines") or []:
        p = line.split(",")
        if len(p) < 3:
            continue
        try:
            out.append((p[0], float(p[1]), float(p[2])))
        except ValueError:
            continue
    return out


def build_model():
    """按策略定义算出每个交易日的理论结果。"""
    kl = {}
    names = {}
    for code, name, mk in BASKET:
        names[code] = name
        try:
            kl[code] = fetch_kline(code, mk)
        except Exception as e:
            print(f"  [warn] {code} {name} K线失败: {e}")
            kl[code] = []
        time.sleep(0.15)

    # 以 513310 的交易日序列为日历基准，缺失的用并集补齐
    days = sorted({d for v in kl.values() for d, _, _ in v})[-MODEL_DAYS:]
    idx = {c: {d: (o, cl) for d, o, cl in v} for c, v in kl.items()}

    per_share = CAPITAL / len(BASKET)
    rounds = []
    for i in range(len(days) - 1):
        d0, d1 = days[i], days[i + 1]
        trades, cost, recv = [], 0.0, 0.0
        for code, name, _ in BASKET:
            a = idx[code].get(d0)
            b = idx[code].get(d1)
            if not a or not b:
                continue
            buy, sell = a[1], b[0]      # 收盘买 / 次日开盘卖
            if buy <= 0 or sell <= 0:
                continue
            qty = int(per_share / buy / 100) * 100     # 整手
            if qty <= 0:
                continue
            c = round(qty * buy, 2)
            r = round(qty * sell, 2)
            trades.append({"code": code, "name": name, "qty": qty,
                           "buy": buy, "sell": sell})
            cost += c
            recv += r
        if not trades:
            continue
        cost, recv = round(cost, 2), round(recv, 2)
        pnl = round(recv - cost, 2)
        rounds.append({
            "buy_date": d0, "sell_date": d1,
            "buy_label": d0[5:].replace("-", "-") + " 尾盘",
            "sell_label": d1[5:] + " 早盘",
            "count": len(trades),
            "cost": cost, "recv": recv, "pnl": pnl,
            "pct": round(pnl / cost * 100, 3) if cost else 0,
            "trades": trades,
        })
    return rounds, days


def main():
    do_push = "--push" in sys.argv
    now = datetime.now().astimezone()
    print(f"[{now:%Y-%m-%d %H:%M:%S}] 更新空仓10 看板")

    with open(DATA, "r", encoding="utf-8") as f:
        D = json.load(f)

    print("  拉取 10 只 ETF 日K ...")
    model, days = build_model()
    if not model:
        print("  [error] 模型口径为空，放弃写入")
        return 1

    D["model"] = {
        "capital": CAPITAL,
        "rule": "每个交易日收盘价等权买入 10 只，次一交易日开盘价卖出",
        "updated": now.isoformat(timespec="seconds"),
        "last_day": days[-1] if days else None,
        "rounds": model,
    }
    D["meta"]["updated"] = now.isoformat(timespec="seconds")

    # 汇总
    tot = round(sum(r["pnl"] for r in model), 2)
    cap = max(r["cost"] for r in model)
    D["model"]["total_pnl"] = tot
    D["model"]["total_pct"] = round(tot / cap * 100, 3) if cap else 0
    D["model"]["max_capital"] = round(cap, 2)

    with open(DATA, "w", encoding="utf-8") as f:
        json.dump(D, f, ensure_ascii=False, indent=2)

    print(f"  模型口径 {len(model)} 轮，累计 {tot:+.2f} 元，"
          f"占本金 {D['model']['total_pct']:+.3f}%")
    for r in model[-3:]:
        print(f"    {r['buy_date']}→{r['sell_date']}  {r['count']}只  "
              f"投入{r['cost']:.2f}  {r['pnl']:+.2f} ({r['pct']:+.3f}%)")

    if do_push:
        import subprocess
        def git(*a):
            return subprocess.run(["git"] + list(a), cwd=HERE,
                                  capture_output=True, text=True,
                                  encoding="utf-8", errors="replace")
        git("add", "-A")
        msg = f"data: 更新空仓10 模型口径 {now:%Y-%m-%d %H:%M}"
        c = git("commit", "-m", msg)
        if c.returncode != 0 and "nothing to commit" not in (c.stdout + c.stderr):
            print("  [warn] commit:", (c.stdout + c.stderr).strip()[:200])
        p = git("-c", "http.curloptResolve=github.com:443:20.200.245.247",
                "push", "origin", "main")
        ok = p.returncode == 0
        print("  push:", "OK" if ok else ("FAIL " + (p.stderr or "")[:200]))
        return 0 if ok else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
