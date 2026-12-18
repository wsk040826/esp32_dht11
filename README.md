# 居室环境舒适度与异常监测系统

基于 **ESP32-WROOM-32 + DHT11** 的居室温湿度采集与异常监测系统：传感器数据经 Wi-Fi / MQTT 上报到本地 Python 服务，落盘 SQLite 并用网页看板实时展示，支持 HTTP 查询与报警控制、PySpark 窗口聚合，以及一键把看板公开成公网链接并生成二维码（别人扫码就能看实时数据）。

```
DHT11 / 光敏(预留) → ESP32 → Wi-Fi → MQTT(1883) → Python 服务 → SQLite → 网页看板(8080)
                                                        └──→ PySpark 窗口聚合(JSON/Parquet)
浏览器 → HTTP /api/status、/api/control?alarm=0|1 → ESP32 GPIO2（报警输出开关）
```

## 目录结构

| 路径 | 说明 |
| --- | --- |
| `code/esp32_environment_monitor/` | **真实硬件固件**（Arduino）：DHT11 单总线驱动、手写精简 MQTT 客户端、ESP32 本地 HTTP 服务 |
| `code_sim/esp32_environment_monitor_sim/` | **模拟固件**：用正弦曲线生成温湿度/光照数据，不接传感器也能跑通整条链路 |
| `upper_layer/server.py` | Python 上层服务：paho-mqtt 订阅 → SQLite 落盘 → HTTP API（`/api/latest`、`/api/history`、`/api/window1m`）与看板页面 |
| `upper_layer/dashboard.html` | 实时看板：温度/湿度、舒适度评分、1 小时预测、历史双曲线、1 分钟窗口统计、扫码卡片 |
| `upper_layer/spark_analysis.py` | PySpark 窗口聚合脚本，输出窗口内样本数、温湿度均值与方差 |
| `upper_layer/spark_output_json/` | PySpark 实测输出（10 分钟窗口，JSON Lines） |
| `upper_layer/Dockerfile`、`docker-compose.yml`、`mosquitto.conf` | 容器化部署（MQTT Broker + 看板服务） |
| `tools/` | **公网隧道 + 二维码工具**：`start_tunnel.bat` 一键生成公网链接和二维码，供他人扫码查看 |
| `操作步骤.md` | 本机启动 Mosquitto、`server.py` 的具体命令 |
| `居室环境舒适度与异常监测系统.pptx` | 原方案汇报 PPT |
| `居室环境舒适度与异常监测系统_验收总结版.pptx` | 验收总结 PPT |

## 快速开始

### 1. 启动上层服务（Windows / PowerShell）

先装并启动 MQTT Broker（如 Mosquitto，默认 1883）：

```powershell
Start-Service mosquitto
cd D:\桌面\物联网实验\upper_layer
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python server.py
```

浏览器打开 `http://127.0.0.1:8080/` 看实时看板；接口：
`/api/latest`（最新一条）、`/api/history`（最近 100 条）、`/api/window1m`（最近 1 分钟窗口统计）。

> 需要指定 broker 地址时，把 `config.example.json` 复制为 `config.json`，改 `mqtt_host`（运行 Mosquitto 的电脑在热点下的 IPv4 地址）。

### 2. 烧录 ESP32 固件

1. 把 `code/esp32_environment_monitor/secrets.example.h` 复制为同目录的 `secrets.h`，填入自己的 Wi-Fi 名称/密码和 `MQTT_HOST`（模拟版在 `code_sim/...` 同理）。
2. Arduino IDE 打开 `.ino`，开发板选 **ESP32 Dev Module**，上传；串口监视器 115200。
3. **Broker 自动发现**：板子上电后会 UDP 广播 `ENV_BROKER?`（端口 9999），电脑上的 `server.py` 会应答自己的 IP，所以手机热点给电脑换了 IP 也不用重新烧固件。只需在电脑防火墙放行一次 UDP 9999：

   ```powershell
   New-NetFirewallRule -DisplayName "EnvBroker UDP 9999" -Direction Inbound -Protocol UDP -LocalPort 9999 -Action Allow
   ```

   发现失败时会退回 `secrets.h` 里的 `MQTT_HOST`；串口出现 `Broker discovered: x.x.x.x` 即成功。

| 引脚 | 连接 |
| --- | --- |
| GPIO4 | DHT11 DATA（VCC→3V3，GND→GND） |
| GPIO34 | 光敏电阻 AO（ADC1，通道已保留，本次验收未接入标定） |
| GPIO2 | 状态 LED / 蜂鸣器（阈值告警时闪烁，可经 `/api/control?alarm=0\|1` 开关） |

设备每 2 秒向 `home/bedroom/telemetry` 发布一条 JSON，并暴露 `http://设备IP/api/status`、`http://设备IP/api/control?alarm=0|1`。

### 3. PySpark 窗口聚合（可选）

需要 Java 17+（PySpark 4.0）：

```powershell
spark-submit upper_layer/spark_analysis.py --db upper_layer/environment.db --out upper_layer/spark_output
```

Windows 下默认把窗口结果写成 `spark_output_json/part-00000.json`（规避 winutils 依赖）；Linux/云端可加 `--parquet`。

### 4. 让别人扫码看实时数据（公网临时隧道）

保持 `server.py` 运行，**双击 `tools\start_tunnel.bat`**：几秒后终端打印 `https://xxxx.trycloudflare.com`，并自动弹出二维码 `tools\qr.png`。别人（不用和你在同一个 Wi-Fi）扫码或用链接即可打开看板；用公网链接打开看板时，页面底部的「手机扫码查看」卡片也会自动显示当前地址的二维码。

详细说明和注意事项见 [`tools/README.md`](tools/README.md)。

## 接口一览

| 所属端 | 接口 | 说明 |
| --- | --- | --- |
| Python 上层 (8080) | `GET /` 或 `/dashboard` | 实时监测看板 `dashboard.html` |
| Python 上层 (8080) | `GET /api/latest` | 最新一条遥测 JSON |
| Python 上层 (8080) | `GET /api/history` | 最近 100 条历史记录 |
| Python 上层 (8080) | `GET /api/window1m` | 最近窗口统计（样本数、均值、方差、告警） |
| ESP32 (80) | `GET /api/status` | 设备当前遥测 JSON |
| ESP32 (80) | `GET /api/control?alarm=0\|1` | 关闭 / 启用 GPIO2 报警输出 |

## MQTT 遥测消息（`home/bedroom/telemetry`，每 2 秒）

```json
{"device_id":"esp32-bedroom-01","uptime_s":1532,"temperature_c":23.6,"humidity_rh":32.6,
 "light_raw":0,"predicted_temperature_1h":23.5,"threshold_alert":false,
 "prediction_alert":false,"alarm_enabled":true,"dht_ok":true}
```

阈值告警：温度 `<16` 或 `>30 °C`，湿度 `<20` 或 `>80 %RH`；`predicted_temperature_1h` 为 ESP32 用最近 30 个样本做线性回归后的保守趋势值（限幅 ±4 °C，范围 16–30 °C）。

## 实测数据（2026-11-19 至 2026-11-22）

- `environment.db` 累计入库 2,772 条，DHT11 有效采样 2,764 条（99.7%）
- 温度 21.4–29.0 °C（均值 24.07 °C），湿度 28.7–95.7 %RH
- 阈值越限告警 53 次，趋势提醒 245 次

> 仓库不包含 `secrets.h`、`environment.db`、`.venv` 等本机文件，克隆后按上面步骤自行生成即可。
