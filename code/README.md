# ESP32 烧写代码

工程目录：`esp32_environment_monitor/esp32_environment_monitor.ino`

目标板：`ESP32 Dev Module`（适用于 ESP32-WROOM-32）。代码只使用 ESP32 Arduino 核心自带的 `WiFi` 和 `WebServer`，不需要额外安装 DHT 或 MQTT 库。

上电前修改 `.ino` 顶部的 `WIFI_SSID`、`WIFI_PASSWORD`、`MQTT_HOST`。默认引脚：DHT11 DATA 接 GPIO4，光敏电阻 AO 接 GPIO34，可选状态灯/蜂鸣器接 GPIO2。

串口监视器选择 115200 baud。设备每 2 秒读取一次温湿度和光照，并向 `home/bedroom/telemetry` 发布 JSON；HTTP 接口为 `/api/status` 和 `/api/control?alarm=0|1`。
