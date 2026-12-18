#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
使用 cpolar 将本机 8080 端口的看板映射到国内可直连的 HTTPS 公网地址，
自动生成二维码 tools/qr.png 并打开。支持多台手机同时扫码、不互踢。

首次使用:
    1. 前往 https://www.cpolar.com/ 注册免费账号并下载 Windows 版（安装或将 cpolar.exe 放到 tools/ 目录）
    2. 在官网后台左侧「验证」复制 Authtoken，运行一次:
       cpolar authtoken <你的Authtoken>
    3. 保持 server.py 运行，双击 tools/start_cpolar.bat 即可
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "segno"))
try:
    import segno
except Exception:
    segno = None

URL_RE = re.compile(r"https?://[a-zA-Z0-9.-]+\.cpolar\.[a-z]+")
QR_PATH = os.path.join(HERE, "qr.png")
URL_TXT = os.path.join(HERE, "latest_url.txt")


def find_cpolar():
    for candidate in (
        os.path.join(HERE, "cpolar.exe"),
        os.path.join(HERE, "cpolar"),
        shutil.which("cpolar"),
        r"C:\Program Files\cpolar\cpolar.exe",
        r"C:\Program Files (x86)\cpolar\cpolar.exe",
    ):
        if candidate and os.path.isfile(candidate):
            return candidate
    return None


def probe_local(port):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/latest", timeout=2) as r:
            return r.status == 200
    except Exception:
        return False


def make_and_open_qr(url, no_open=False):
    with open(URL_TXT, "w", encoding="utf-8") as f:
        f.write(url + "\n")
    print("=" * 62)
    print("  公网访问地址 :  " + url)
    print("  本机看板地址 :  http://127.0.0.1:8080/")
    print("=" * 62)
    if segno is not None:
        segno.make(url, error="m").save(QR_PATH, scale=12, border=4)
        print("[QR] 二维码图片已保存: " + QR_PATH)
        if not no_open:
            try:
                if sys.platform.startswith("win"):
                    os.startfile(QR_PATH)
                elif sys.platform == "darwin":
                    subprocess.Popen(["open", QR_PATH])
                else:
                    subprocess.Popen(["xdg-open", QR_PATH])
            except Exception:
                print("[i] 请手动打开 " + QR_PATH)
    print("[i] 用该链接打开网页时，页面底部也会自动显示同一个二维码。")
    print("[i] 保持本窗口开着；按 Ctrl+C 结束隧道（链接随即失效）。\n")


def poll_cpolar_api(stop_evt, found_cb):
    while not stop_evt.is_set():
        for api_port in (4042, 4040):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{api_port}/api/tunnels", timeout=1) as r:
                    data = json.loads(r.read().decode("utf-8", "replace"))
                tunnels = data.get("tunnels") or []
                urls = [t.get("public_url", "") for t in tunnels if t.get("public_url")]
                https_urls = [u for u in urls if u.startswith("https://")]
                pick = https_urls[0] if https_urls else (urls[0] if urls else None)
                if pick:
                    found_cb(pick)
                    return
            except Exception:
                pass
        time.sleep(1.0)


def main():
    ap = argparse.ArgumentParser(description="通过 cpolar 公开本机看板并生成二维码")
    ap.add_argument("--port", type=int, default=8080, help="本机端口，默认 8080")
    ap.add_argument("--region", default="cn", help="cpolar 区域，默认 cn（国内）")
    ap.add_argument("--token", default="", help="首次绑定 authtoken")
    ap.add_argument("--no-open", action="store_true", help="不自动弹出二维码图片")
    args = ap.parse_args()

    cp = find_cpolar()
    if not cp:
        print("[!] 未找到 cpolar.exe。")
        print("    1. 打开 https://www.cpolar.com/download 下载 Windows 版并安装（或把 cpolar.exe 放到 tools/ 目录）")
        print("    2. 首次运行绑定 token: cpolar authtoken <你的Authtoken>")
        print("    3. 重新双击 tools\\start_cpolar.bat")
        return 2

    if args.token:
        print("[i] 正在绑定 cpolar authtoken...")
        r = subprocess.run([cp, "authtoken", args.token.strip()], check=False)
        if r.returncode != 0:
            print("[!] 绑定失败，请检查 authtoken 是否正确。")
            return r.returncode

    if not probe_local(args.port):
        print(f"[!] 未检测到 http://127.0.0.1:{args.port} 在响应，请确认 python server.py 正在运行。\n")

    cmd = [cp, "http", "-log=stdout"]
    if args.region:
        cmd.append(f"-region={args.region}")
    cmd.append(str(args.port))
    print("[i] 启动 cpolar: " + " ".join(cmd))
    print("[i] 正在等待分配国内公网地址（约 3~10 秒）...\n")

    proc = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", bufsize=1
    )

    announced = False
    lock = threading.Lock()
    stop_evt = threading.Event()

    def on_url(u):
        nonlocal announced
        with lock:
            if announced:
                return
            announced = True
            stop_evt.set()
        make_and_open_qr(u, no_open=args.no_open)

    threading.Thread(target=poll_cpolar_api, args=(stop_evt, on_url), daemon=True).start()

    try:
        for line in proc.stdout:
            if not announced:
                m = URL_RE.search(line)
                if m and m.group(0).startswith("https://"):
                    on_url(m.group(0))
                elif any(k in line for k in ("ERR", "EROR", "error", "err=", "authtoken", "failed", "region")):
                    if "err=nil" not in line and "err=<nil>" not in line:
                        print("[cpolar] " + line.rstrip())
        if not announced:
            code = proc.wait()
            print(f"\n[!] cpolar 已退出（返回码 {code}），未能拿到公网地址。")
            print("    常见原因：尚未绑定 authtoken（运行 cpolar authtoken <你的Token>），或网络不可用。")
            return 1
    except KeyboardInterrupt:
        print("\n[i] 正在关闭 cpolar 隧道...")
    finally:
        stop_evt.set()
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


if __name__ == "__main__":
    sys.exit(main())
