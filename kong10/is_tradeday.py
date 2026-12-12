"""Exit 0 if today is an A-share trading day (per tradedays.json), else exit 9.

Used by run_update.cmd so the kong10 panel only refreshes on trading days
(weekends / holidays are skipped entirely: no collect, no git push, no QQ push).
"""
import json
import os
import sys
import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
P = os.path.join(HERE, "tradedays.json")

try:
    with open(P, encoding="utf-8") as f:
        days = json.load(f).get("days", [])
except Exception as e:
    # 日历读不出来时不要卡死：按交易日处理，宁可多跑一次
    print("! tradedays.json unreadable: %r -> treated as trading day" % (e,))
    sys.exit(0)

today = datetime.date.today()
ts = today.isoformat()

if ts in days:
    print("trading day: %s" % ts)
    sys.exit(0)

# 日历只覆盖某一年（现在是 2026 全年，242 天）。若今天已超出日历范围，
# 不能把整年都判成休市 —— 退化成「周一~周五算交易日」，等工作日再靠
# 采集本身判空（长假会天然没有成交，不影响结果）。
if days:
    lo, hi = min(days), max(days)
    if ts < lo or ts > hi:
        if today.weekday() < 5:
            print(
                "calendar covers %s..%s, %s out of range -> weekday fallback: trading"
                % (lo, hi, ts)
            )
            sys.exit(0)
        print("calendar covers %s..%s, %s out of range and weekend -> skip" % (lo, hi, ts))
        sys.exit(9)

print("skip: %s is not an A-share trading day" % ts)
sys.exit(9)
