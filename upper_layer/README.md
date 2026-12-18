# Wi-Fi 上层服务

这个目录接收 ESP32 通过 MQTT 发来的数据，并写入 SQLite。它不要求云服务器，适合 PPT 中“本地运行、数据不出家门”的架构。

## 启动

1. 安装并启动一个 MQTT broker（例如 Mosquitto），默认监听 `1883`。
2. 复制 `config.example.json` 为 `config.json`，把 `mqtt_host` 改成 broker 所在电脑的局域网 IP。ESP32 代码里的 `MQTT_HOST` 也填同一个 IP。
3. 在本目录执行：

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install -r requirements.txt
   python server.py
   ```

4. 浏览器打开 `http://127.0.0.1:8080/api/latest` 查看最新数据，`/api/history` 查看最近 100 条记录。数据库文件是 `environment.db`。

5. 打开 `http://127.0.0.1:8080/` 查看实时监测页面。页面每 2 秒刷新温度、湿度、光照、舒适度评分和最近趋势。手机或同一局域网内的其他设备可访问 `http://电脑IP:8080/`，例如 `http://10.127.194.199:8080/`。

## 严格 1 分钟窗口

服务每次收到有效数据后，会按最近 1 分钟的全部采样计算温度/湿度均值、总体方差和阈值状态，接口为 `/api/window1m`。ESP32 每 2 秒采样一次，完整窗口约 30 个样本。

## Spark 并行分析

安装 Java 8/11/17 后，在有 `spark-submit` 的环境运行：

```powershell
spark-submit spark_analysis.py --db environment.db --out spark_output
```

脚本使用 Spark 的时间窗口聚合，输出 Parquet 和 JSON。当前电脑没有 Java/Spark，因此代码已准备好但尚未在本机执行。

## 容器/云端部署

安装 Docker Desktop 后，在本目录执行：

```powershell
docker compose up -d --build
```

这会同时启动 MQTT Broker 和网页服务。云服务器上开放 TCP 1883、8080 后，将 ESP32 的 `MQTT_HOST` 改为服务器地址即可。正式公网部署前应关闭匿名 MQTT，改用用户名密码和 TLS。

## ESP32 HTTP 控制

设备烧写并连网后，在同一局域网访问 `http://ESP32_IP/api/status`；用 `http://ESP32_IP/api/control?alarm=0` 关闭状态灯/蜂鸣器，`alarm=1` 重新启用。

如果电脑和 ESP32 不在同一个网段，MQTT 和 HTTP 都无法直接连通。先用串口监视器读出 ESP32 IP，再把 broker 地址和防火墙规则配置好。
