# ESP32 烧写代码

工程目录：`esp32_environment_monitor/esp32_environment_monitor.ino`

目标板：`ESP32 Dev Module`（适用于 ESP32-WROOM-32）。代码只使用 ESP32 Arduino 核心自带的 `WiFi`、`WiFiUdp` 和 `WebServer`，不需要额外安装 DHT 或 MQTT 库。

## 配置

把同目录的 `secrets.example.h` 复制为 `secrets.h`，填入 Wi-Fi 名称/密码；`MQTT_HOST` 填运行 Mosquitto 的电脑在当前热点下的 IPv4。`secrets.h` 已被 `.gitignore` 忽略，不会被提交到 GitHub。

## Broker 自动发现（电脑热点 IP 变了也不用重烧固件）

上电后固件会先在局域网里 UDP 广播 `ENV_BROKER?`（端口 9999），电脑上的 `server.py` 收到后应答自己的地址，板子就自动连过去；发现失败才退回 `secrets.h` 里的 `MQTT_HOST`。MQTT 连不上时也会重新广播一次再试。所以手机热点给电脑换了 IP 后，只要电脑防火墙放行 UDP 9999，板子会自动找到新地址。串口出现 `Broker discovered: x.x.x.x` 即表示发现成功。

默认引脚：DHT11 DATA 接 GPIO4，光敏电阻 AO 接 GPIO34，可选状态灯/蜂鸣器接 GPIO2。

串口监视器选择 115200 baud。设备每 2 秒读取一次温湿度和光照，并向 `home/bedroom/telemetry` 发布 JSON；HTTP 接口为 `/api/status` 和 `/api/control?alarm=0|1`。
