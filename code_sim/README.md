# DHT11 模拟版 ESP32 工程

这个工程不需要连接 DHT11，也不需要连接光敏电阻。ESP32 会自动生成温度、湿度、光照数据，然后通过 Wi-Fi 和 MQTT 发送给 `upper_layer` 服务。

## 使用方法

1. 用 Arduino IDE 打开 `esp32_environment_monitor_sim.ino`。
2. 把同目录的 `secrets.example.h` 复制为 `secrets.h`，填入：

   ```cpp
   const char* WIFI_SSID = "手机热点名称";
   const char* WIFI_PASSWORD = "手机热点密码";
   const char* MQTT_HOST = "运行 Mosquitto 的电脑IP";
   ```

   （`secrets.h` 不会提交到 GitHub。固件上电后会先 UDP 广播 `ENV_BROKER?` 自动寻找运行 `server.py` 的电脑，找不到才用这里的 `MQTT_HOST`。）

3. 开发板选择 `ESP32 Dev Module`，上传并打开串口监视器，波特率 `115200`。
4. 串口输出中出现 `Wi-Fi connected, IP=...` 后，说明 ESP32 已连上 Wi-Fi。
5. 程序每 2 秒向 `home/bedroom/telemetry` 发布一条模拟数据，数据格式和真实 DHT11 版本一致，因此可以直接配合 `upper_layer/server.py` 使用。

## 手机热点测试

让运行 Mosquitto 和 `server.py` 的电脑、ESP32 同时连接同一个手机热点。把电脑在该热点下的 IPv4 地址填入 `MQTT_HOST`，不要填写 `127.0.0.1`，因为 `127.0.0.1` 只代表 ESP32 自己，设备无法访问电脑。

ESP32-WROOM-32 只能使用 2.4 GHz Wi-Fi。若串口出现 `Wi-Fi connection timed out`：在手机热点设置中把频段改为 **2.4 GHz/兼容模式**，安全性改为 **WPA2-Personal**（不要使用 WPA3-only），然后重新上传或复位。SSID 和密码要逐字检查，区分大小写。

如果只想测试 Wi-Fi，不启动 MQTT，串口仍会显示 IP；浏览器访问 `http://设备IP/api/status` 可以查看当前模拟数据。
