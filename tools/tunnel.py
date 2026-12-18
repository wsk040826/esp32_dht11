#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
把本机 8080 端口的看板通过 Cloudflare 临时隧道（trycloudflare）公开到互联网，
并自动生成二维码图片 qr.png（打开即给老师/同学扫）。

用法（在项目根目录）:
    python tools/tunnel.py                 # 启动隧道 -> 打印公网地址 + 生成二维码
    python tools/tunnel.py --port 8080
    python tools/tunnel.py --qr-only https://xxxx.trycloudflare.com   # 只给已有链接出二维码

说明:
    * 隧道是临时的：本脚本窗口开着、电脑开着，别人才能访问；Ctrl+C 或关窗口后链接失效。
    * 每次启动生成的 https://xxxx.trycloudflare.com 域名都不一样，二维码会跟着重新生成。
    * 只依赖 Python 3 标准库 + 同目录自带的 segno（已随仓库提交），无需 pip 安装。
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "segno"))
try:
    import segno  # 纯 Python 二维码库，随仓库放在 tools/segno/
except Exception:  # pragma: no cover
    segno = None

URL_RE = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")
QR_PATH = os.path.join(HERE, "qr.png")
URL_TXT = os.path.join(HERE, "latest_url.txt")


def find_cloudflared():
    names = ("cloudflared.exe", "cloudflared") if os.name == "nt" else ("cloudflared", "cloudflared.exe")
    for name in names:
        p = os.path.join(HERE, name)
        if os.path.isfile(p):
            return p
    return shutil.which("cloudflared")


def make_qr(url, out_path=QR_PATH):
    if segno is None:
        print("[!] 没找到 tools/segno，无法生成二维码（可以用手机浏览器打开下方的网址）")
        return None
    qr = segno.make(url, error="m")
    qr.save(out_path, scale=10, border=3)
    print("[QR] 二维码图片已保存: " + out_path)
    return out_path


def open_qr(path):
    try:
        if sys.platform.startswith("win"):
            os.startfile(path)  # noqa: S606 - Windows 下用系统默认看图程序打开
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except Exception:
        print("[i] 没能自动打开图片，请手动双击 tools/qr.png")


def probe_local(port):
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/api/latest" % port, timeout=2) as r:
            return r.status == 200
    except Exception:
        return False


def run_tunnel(port, no_open):
    cf = find_cloudflared()
    if not cf:
        print("[!] 没找到 cloudflared.exe（应在 tools/ 目录下）。")
        print("    请重新下载: https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe")
        print("    放到 tools/cloudflared.exe 后重试。")
        return 2
    if not probe_local(port):
        print("[!] 没有检测到 http://127.0.0.1:%d 在响应。" % port)
        print("    请先确认 Mosquitto 和 python server.py 已启动，再运行本脚本；")
        print("    隧道仍会尝试启动，但你打开的页面可能显示『等待设备数据』。\n")

    cmd = [cf, "tunnel", "--no-autoupdate", "--url", "http://127.0.0.1:%d" % port]
    print("[i] 启动 Cloudflare 临时隧道: " + " ".join(cmd))
    print("[i] 正在等待分配公网地址（一般 5~20 秒，需要能访问外网）...\n")
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace", bufsize=1)
    url = None
    try:
        for line in proc.stdout:
            if url is None:
                m = URL_RE.search(line)
                if m:
                    url = m.group(0)
                    with open(URL_TXT, "w", encoding="utf-8") as f:
                        f.write(url + "\n")
                    print("=" * 62)
                    print("  公网访问地址 :  " + url)
                    print("  本机看板地址 :  http://127.0.0.1:%d/" % port)
                    print("=" * 62)
                    print("[i] 把上面的链接或 tools/qr.png 发给别人，扫码即可看实时数据。")
                    print("[i] 用这个公网地址打开看板时，页面底部也会自动显示二维码。")
                    print("[i] 保持本窗口开着；按 Ctrl+C 结束隧道（链接随即失效）。\n")
                    qr = make_qr(url)
                    if qr and not no_open:
                        open_qr(qr)
                elif any(k in line for k in ("ERR", "error", "Error", "failed", "Failed")):
                    print("[cloudflared] " + line.rstrip())
        if url is None:
            print("\n[!] 隧道没有拿到公网地址就退出了（返回码 %s）。" % proc.wait())
            print("    常见原因：本机网络不通 https://cloudflare.com，或 443 端口被拦截。")
            print("    可以重试几次；仍不行就换手机热点网络再试。")
            return 1
    except KeyboardInterrupt:
        print("\n[i] 正在关闭隧道...")
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
    print("[i] 隧道已关闭。")
    return 0


def main():
    ap = argparse.ArgumentParser(description="把本机看板公开成临时公网链接并生成二维码")
    ap.add_argument("--port", type=int, default=8080, help="本机 server.py 的端口，默认 8080")
    ap.add_argument("--qr-only", metavar="URL", help="不启动隧道，只为指定 URL 生成 tools/qr.png")
    ap.add_argument("--no-open", action="store_true", help="生成二维码后不自动打开图片")
    args = ap.parse_args()

    if args.qr_only:
        p = make_qr(args.qr_only)
        if p and not args.no_open:
            open_qr(p)
        return 0 if p else 1
    return run_tunnel(args.port, args.no_open)


if __name__ == "__main__":
    sys.exit(main())
