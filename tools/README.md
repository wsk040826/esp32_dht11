# tools —— 让别人扫码看实时数据

这里是把本机 `http://127.0.0.1:8080/` 临时公开到公网的小工具：

| 文件 | 说明 |
| --- | --- |
| `cloudflared.exe` | Cloudflare 官方隧道客户端（Windows amd64，已下载好，不提交到 git） |
| `tunnel.py` | 启动隧道 → 解析公网链接 → 生成 `qr.png` → 自动打开二维码 |
| `start_tunnel.bat` | Windows 双击入口（自动用 `upper_layer/.venv` 里的 Python） |
| `segno/` | 纯 Python 二维码库（[segno](https://github.com/heuer/segno)，BSD 许可），让脚本不用 pip 装东西 |

## 使用步骤

1. 启动 Mosquitto（`Start-Service mosquitto`）和看板服务：

   ```powershell
   cd D:\桌面\物联网实验\upper_layer
   .\.venv\Scripts\Activate.ps1
   python server.py
   ```

2. **双击 `tools\start_tunnel.bat`**，等 5~20 秒，窗口里会出现：

   ```
   公网访问地址 :  https://xxxx-xxxx.trycloudflare.com
   ```

   同时弹出 `tools\qr.png` —— 这就是让别人扫的二维码。

3. 用公网地址打开看板时，页面底部也会**自动显示当前公网地址的二维码**，投屏后老师可以直接对着屏幕扫。

4. 保持两个窗口（`server.py` 和隧道窗口）开着、电脑别睡眠；按 `Ctrl+C` 或关掉隧道窗口，链接立即失效。

## 注意

- 这是 Cloudflare 的**临时隧道**：每次启动域名都不同，二维码会重新生成；电脑重启或断网后需要重新运行 `start_tunnel.bat`。
- 隧道只映射 HTTP 8080（看板 / API），**不包含 MQTT 1883**；别人只能“看”数据，不能连你的 broker。
- 需要本机浏览器 / 同学手机能访问 `*.trycloudflare.com`（一般没问题；个别校园网若拦截，可换手机热点再试）。
- 只想给已有链接补一张二维码（不启动隧道）：

  ```powershell
  python tools\tunnel.py --qr-only https://xxxx.trycloudflare.com
  ```
