# -*- coding: utf-8 -*-
"""把空仓10 看板链接推到 QQ（每天两次，10:00 / 16:00 由计划任务调）。

只用标准库 urllib，不依赖 requests —— run_update.cmd 用的是 uv 的裸 python，
里面没装 requests。

用法：
    python push_link.py            # 正常推送
    python push_link.py --dry      # 只打印，不真发
"""
import datetime
import json
import os
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data.json")
CFG = r"C:\Users\22213\surfcore\config.json"
OWNER_QQ = 2221379540
LINK = "https://xxq-2221379.github.io/etf-panel/kong10/"


def _token():
    with open(CFG, encoding="utf-8") as f:
        d = json.load(f)
    sl = d.get("snowluma", {}) or {}
    base = (sl.get("httpUrl") or "http://127.0.0.1:3000").rstrip("/")
    return base, (sl.get("accessToken") or "")


def send(text):
    base, token = _token()
    req = urllib.request.Request(
        base + "/send_private_msg",
        data=json.dumps({"user_id": OWNER_QQ, "message": text},
                        ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": "Bearer " + token,
                 "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.status, r.read().decode("utf-8", "replace")[:200]


def build_text(failed=False):
    """从 data.json 拼一句人话；读不到就只发链接。

    抓图/成交读取失败时也要推一条 —— 老大要的是「每天两次都有声音」，
    不能让他以为推送又挂了。
    """
    try:
        with open(DATA, encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        return f"空仓10 看板\n{LINK}"

    t = d.get("total") or {}
    p = d.get("pending") or {}
    now = datetime.datetime.now().strftime("%m-%d %H:%M")

    if failed:
        lines = [f"【空仓10 看板】{now} 本轮没取到成交",
                 "看板仍是上一次的数据，晚点我再补",
                 "",
                 LINK]
        return "\n".join(lines)

    lines = [f"【空仓10 看板更新】{now}"]
    if t:
        lines.append(f"{t.get('n_rounds', 0)} 轮 / {t.get('n_trades', 0)} 笔 / "
                     f"合计 {t.get('pnl', 0):+,.2f} 元（{t.get('pct', 0):+.3f}%）")
    if p.get("n"):
        lines.append(f"今日尾盘买入 {p['n']} 只，待明早卖出")
    elif p.get("buy_date"):
        lines.append(f"{p['buy_date']} 买入批次已卖完")
    lines += ["", LINK]
    return "\n".join(lines)


def main():
    dry = "--dry" in sys.argv
    failed = "--failed" in sys.argv
    text = build_text(failed=failed)
    if dry:
        print(text)
        print("--- DRY, 未发送 ---")
        return 0
    try:
        code, body = send(text)
        print(f"qq push: HTTP {code} {body}")
        return 0 if code == 200 else 1
    except Exception as e:
        print(f"qq push FAILED: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
