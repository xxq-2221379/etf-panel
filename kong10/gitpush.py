# -*- coding: utf-8 -*-
"""git 推送（绕开被 Steam++ 写坏的 hosts）。

背景：
  · C:\\WINDOWS\\...\\etc\\hosts 里 GitHub 被 Steam++ 指向 127.0.0.1，且该进程
    常驻占用文件——直接改 hosts 会把文件写废（实测被截断成 0 字节）。
  · 所以用 git 的 http.curloptResolve 把域名钉到指定 IP，完全不碰系统文件。
  · 缺点：IP 会失效（2026-12-02 当天 20.200.245.247 就不通了），所以这里
    每次推送前先探一遍候选 IP，用能通的那个。
"""
import subprocess

# 候选 IP，按当天实测的可用性排序；失效了会自动往后试
# 2026-12-03 实测：140.82.116.3 / 20.26.156.215 稳定通，老一批基本全挂
GITHUB_IPS = [
    "140.82.116.3",
    "20.26.156.215",
    "20.27.177.113",
    "20.205.243.166",
    "20.200.245.247",
    "140.82.113.3",
    "4.237.22.38",
    "20.247.166.64",
]

PROBE = "https://github.com/{slug}/info/refs?service=git-upload-pack"
SLUG = "xxq-2221379/etf-panel"


def _curl_ok(ip, timeout=8):
    """用 curl 探该 IP 上 git smart-http 端点是否可达。
    网络抖动大，单次探测常假阴性，所以探两次，任一次 2xx 就算通。
    """
    url = PROBE.format(slug=SLUG)
    for _ in range(2):
        try:
            r = subprocess.run(
                ["curl.exe", "-s", "-o", "NUL", "-w", "%{http_code}",
                 "--max-time", str(timeout),
                 "--resolve", f"github.com:443:{ip}", url],
                capture_output=True, text=True, timeout=timeout + 5,
            )
            if r.stdout.strip().startswith("2"):
                return True
        except Exception:
            pass
    return False


def pick_ip():
    for ip in GITHUB_IPS:
        if _curl_ok(ip):
            return ip
    return None


def push(cwd, remote="origin", branch="main"):
    """add -A → commit（有改动才提交）→ push。返回 (ok, 说明)。"""
    def git(*a):
        return subprocess.run(["git"] + list(a), cwd=cwd,
                              capture_output=True, text=True,
                              encoding="utf-8", errors="replace")

    git("add", "-A")

    st = git("status", "--porcelain")
    if st.stdout.strip():
        c = git("commit", "-m", MSG_DEFAULT)
        if c.returncode != 0:
            return False, "commit 失败: " + (c.stdout + c.stderr).strip()[:200]

    ip = pick_ip()
    if not ip:
        return False, "所有候选 GitHub IP 都不通（网络问题，稍后重试）"

    ip6 = ip
    p = git("-c", f"http.curloptResolve=github.com:443:{ip6}",
            "-c", "http.curlReResolve=1",
            "push", remote, branch)
    if p.returncode == 0:
        return True, f"OK via {ip6}"

    # 兜底：换个 IP 再试一次
    for alt in GITHUB_IPS:
        if alt == ip6:
            continue
        if not _curl_ok(alt, timeout=5):
            continue
        p = git("-c", f"http.curloptResolve=github.com:443:{alt}",
                "push", remote, branch)
        if p.returncode == 0:
            return True, f"OK via {alt}（首选 IP 失败后切换）"
    return False, "push 失败: " + (p.stderr or "")[:200]


MSG_DEFAULT = "data: 更新空仓10 看板"
