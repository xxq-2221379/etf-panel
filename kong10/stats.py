# -*- coding: utf-8 -*-
"""空仓10 全样本统计。

按策略定义（T 日收盘价买入 → T+1 日开盘价卖出）在**尽可能长的历史区间**上
逐日模拟十只 ETF，算出每只的均值/胜率/t 值，以及篮子合并口径。

和 update.py 的分工：
  · update.py  → 最近 MODEL_DAYS 个交易日、按真实金额整手取整的「逐日回溯」
  · stats.py   → 全历史、纯收益率口径的「统计画像」，用于判断这套策略到底靠不靠谱

用法：
    python stats.py            # 只算，打印摘要
    python stats.py --write    # 算完写入 data.json 的 stats 段
    python stats.py --push     # 写入并推送 GitHub

本机 Python 无 requests，全部走 urllib。
"""
import json
import os
import sys
import time
import urllib.request
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data.json")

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

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
HIST_LEN = 320


def _get(url, timeout=15, retry=3, referer=None):
    hdr = dict(UA)
    if referer:
        hdr["Referer"] = referer
    last = None
    for i in range(retry):
        try:
            req = urllib.request.Request(url, headers=hdr)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "ignore")
        except Exception as e:                      # noqa: BLE001
            last = e
            time.sleep(0.6 * (i + 1))
    raise last


def fetch_hist(code, mk, n=HIST_LEN):
    """日K [(date, open, close)] 升序。腾讯优先，新浪备（新浪只给 90 根）。"""
    sym = ("sh" if mk == 1 else "sz") + code

    # 1) 腾讯 ifzq（前复权，一次给满 320 根）
    try:
        u = ("https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
             f"?param={sym},day,,,{n},qfq")
        j = json.loads(_get(u, referer="https://gu.qq.com/"))
        d = (j.get("data") or {}).get(sym) or {}
        rows = d.get("qfqday") or d.get("day") or []
        out = []
        for r in rows:
            if len(r) < 3:
                continue
            try:
                out.append((r[0], float(r[1]), float(r[2])))
            except (ValueError, TypeError):
                continue
        if len(out) >= 60:
            return out, "腾讯前复权"
    except Exception:                                # noqa: BLE001
        pass

    # 2) 新浪（90 根）
    try:
        u = ("https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService"
             f".getKLineData?symbol={sym}&scale=240&len=90")
        j = json.loads(_get(u))
        out = []
        for r in j:
            try:
                out.append((r["day"], float(r["open"]), float(r["close"])))
            except (KeyError, ValueError, TypeError):
                continue
        if out:
            return out, "新浪"
    except Exception:                                # noqa: BLE001
        pass

    raise RuntimeError(f"{sym} 行情全部失败")


def mean(xs):
    return sum(xs) / len(xs) if xs else 0.0


def stdev(xs):
    if len(xs) < 2:
        return 0.0
    m = mean(xs)
    return (sum((x - m) ** 2 for x in xs) / (len(xs) - 1)) ** 0.5


def tstat(xs):
    sd = stdev(xs)
    if not sd or len(xs) < 2:
        return 0.0
    return mean(xs) / (sd / len(xs) ** 0.5)


def median(xs):
    s = sorted(xs)
    n = len(s)
    if not n:
        return 0.0
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def build():
    """拉行情并按共同交易日逐日模拟。"""
    kl = {}
    src = {}
    for code, name, mk in BASKET:
        try:
            kl[code], s = fetch_hist(code, mk)
            src[code] = s
        except Exception as e:                       # noqa: BLE001
            print(f"  [warn] {code} {name} 拉取失败: {e}")
            kl[code] = []
        time.sleep(0.12)

    per = {}                                          # code -> {date: (open, close)}
    for code, _, _ in BASKET:
        per[code] = {d: (o, c) for d, o, c in kl[code]}

    # 十只共同交易日（需要 T 与 T+1 两天都有数据，故少一天）
    all_days = sorted({d for v in per.values() for d in v})
    common = [d for d in all_days if all(d in per[c] for c, _, _ in BASKET)]
    if len(common) < 30:
        raise RuntimeError(f"共同交易日仅 {len(common)} 天，数据不足")

    # 剔除最新一天（T+1 开盘价还没出来时不能拿它当 T）
    today = datetime.now().strftime("%Y-%m-%d")
    now_t = datetime.now()
    if common and common[-1] == today and now_t.hour < 15:
        common = common[:-1]

    rounds = []          # 每轮：{buy_date, sell_date, rets:{code:pct}, ret:等权}
    for i in range(len(common) - 1):
        d0, d1 = common[i], common[i + 1]
        rets = {}
        ok = True
        for code, _, _ in BASKET:
            c0 = per[code][d0][1]
            o1 = per[code][d1][0]
            if c0 <= 0 or o1 <= 0:
                ok = False
                break
            rets[code] = (o1 - c0) / c0 * 100
        if not ok:
            continue
        rounds.append({
            "buy_date": d0, "sell_date": d1,
            "rets": rets,
            "ret": mean(list(rets.values())),
        })

    if not rounds:
        raise RuntimeError("没有任何有效轮次")

    # 每只单笔序列
    per_stat = []
    for code, name, _ in BASKET:
        xs = [r["rets"][code] for r in rounds if code in r["rets"]]
        if not xs:
            continue
        cum = 1.0
        for x in xs:
            cum *= (1 + x / 100)
        per_stat.append({
            "code": code, "name": name,
            "n": len(xs),
            "mean": round(mean(xs), 4),
            "median": round(median(xs), 4),
            "sd": round(stdev(xs), 4),
            "t": round(tstat(xs), 2),
            "win": round(sum(1 for x in xs if x > 0) / len(xs) * 100, 1),
            "cum": round((cum - 1) * 100, 2),
            "min": round(min(xs), 2), "max": round(max(xs), 2),
        })
    per_stat.sort(key=lambda d: -d["cum"])

    # 篮子合并（每轮等权十只）
    rs = [r["ret"] for r in rounds]
    cum = 1.0
    for x in rs:
        cum *= (1 + x / 100)

    # 单笔口径（十只 × 每轮，全部单笔放一起）
    singles = [r["rets"][c] for r in rounds for c, _, _ in BASKET if c in r["rets"]]

    # 过滤规则检验：当日跌幅超过阈值 → 次日是否更差？
    filt = []
    for thr in (2.0, 3.0, 3.5, 5.0):
        out, keep = [], []          # out=被剔除(跌超阈值), keep=被保留
        for r in rounds:
            for c, _, _ in BASKET:
                if c not in r["rets"]:
                    continue
                # 当日涨跌幅 = 相对前一交易日收盘；这里用 T 日收盘 vs T-1 收盘
                d0 = r["buy_date"]
                idx = common.index(d0)
                if idx == 0:
                    continue
                prev_close = per[c][common[idx - 1]][1]
                chg = (per[c][d0][1] - prev_close) / prev_close * 100
                if chg <= -thr:
                    out.append(r["rets"][c])
                else:
                    keep.append(r["rets"][c])
        if not out or not keep:
            continue
        filt.append({
            "thr": thr,
            "out_n": len(out), "out_mean": round(mean(out), 4),
            "out_win": round(sum(1 for x in out if x > 0) / len(out) * 100, 1),
            "out_t": round(tstat(out), 2),
            "keep_n": len(keep), "keep_mean": round(mean(keep), 4),
            "keep_win": round(sum(1 for x in keep if x > 0) / len(keep) * 100, 1),
            "keep_t": round(tstat(keep), 2),
            "diff": round(mean(out) - mean(keep), 4),
        })

    # 分段稳定性（每 60 轮一段）
    seg = []
    for i in range(0, len(rounds), 60):
        chunk = rounds[i:i + 60]
        if len(chunk) < 5:
            continue
        cc = 1.0
        for r in chunk:
            cc *= (1 + r["ret"] / 100)
        seg.append({
            "from": chunk[0]["buy_date"], "to": chunk[-1]["sell_date"],
            "n": len(chunk),
            "cum": round((cc - 1) * 100, 2),
            "mean": round(mean([r["ret"] for r in chunk]), 4),
        })

    return {
        "rule": "每个共同交易日 T 收盘价等权买入十只，T+1 开盘价卖出",
        "source": ", ".join(sorted(set(src.values()))),
        "window": [common[0], common[-1]],
        "n_rounds": len(rounds),
        "n_singles": len(singles),
        "round": {
            "mean": round(mean(rs), 4),
            "median": round(median(rs), 4),
            "sd": round(stdev(rs), 4),
            "t": round(tstat(rs), 2),
            "win": round(sum(1 for x in rs if x > 0) / len(rs) * 100, 1),
            "cum": round((cum - 1) * 100, 2),
        },
        "single": {
            "mean": round(mean(singles), 4),
            "median": round(median(singles), 4),
            "sd": round(stdev(singles), 4),
            "t": round(tstat(singles), 2),
            "win": round(sum(1 for x in singles if x > 0) / len(singles) * 100, 1),
        },
        "per": per_stat,
        "filter": filt,
        "segments": seg,
        "updated": datetime.now().astimezone().isoformat(timespec="seconds"),
    }


def main():
    do_write = "--write" in sys.argv or "--push" in sys.argv
    do_push = "--push" in sys.argv
    now = datetime.now().astimezone()
    print(f"[{now:%Y-%m-%d %H:%M:%S}] 计算空仓10 全样本统计")

    S = build()
    R = S["round"]
    print(f"  区间 {S['window'][0]} ~ {S['window'][1]}  {S['n_rounds']} 轮 / "
          f"{S['n_singles']} 单笔  源={S['source']}")
    print(f"  轮级：均值 {R['mean']:+.4f}%  中位 {R['median']:+.4f}%  "
          f"t={R['t']}  胜率 {R['win']}%  累计 {R['cum']:+.2f}%")
    sg = S["single"]
    print(f"  单笔：均值 {sg['mean']:+.4f}%  t={sg['t']}  胜率 {sg['win']}%")
    print("  每只：")
    for p in S["per"]:
        print(f"    {p['code']} {p['name']:<22} 均值{p['mean']:+.4f}% "
              f"t={p['t']:>6} 胜率{p['win']:>5}% 累计{p['cum']:+9.2f}%")
    print("  过滤规则（跌超阈值被剔除 vs 保留）：")
    for f in S["filter"]:
        print(f"    跌>{f['thr']}%  剔除n={f['out_n']:>4} 均值{f['out_mean']:+.4f}% "
              f"胜率{f['out_win']:>5}%  | 保留n={f['keep_n']:>5} "
              f"均值{f['keep_mean']:+.4f}% 胜率{f['keep_win']:>5}%  差{f['diff']:+.4f}pp")

    if not do_write:
        return 0

    with open(DATA, "r", encoding="utf-8") as f:
        D = json.load(f)
    D["stats"] = S
    D["meta"]["updated"] = now.isoformat(timespec="seconds")
    with open(DATA, "w", encoding="utf-8") as f:
        json.dump(D, f, ensure_ascii=False, indent=2)
    print("  已写入 data.json 的 stats 段")

    if do_push:
        import gitpush
        gitpush.MSG_DEFAULT = f"data: 更新空仓10 全样本统计 {now:%Y-%m-%d %H:%M}"
        ok, note = gitpush.push(HERE, "origin", "main")
        print("  push:", note)
        return 0 if ok else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
