"""MQTT -> SQLite upper-layer collector for the ESP32 monitor."""
import json, os, socket, sqlite3, threading, statistics, urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    import paho.mqtt.client as mqtt
except ImportError:
    raise SystemExit("缺少依赖，请先运行: python -m pip install -r requirements.txt")

BASE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE, "config.json")
if os.path.exists(CONFIG_PATH):
    with open(CONFIG_PATH, "r", encoding="utf-8") as f: CFG = json.load(f)
else:
    with open(os.path.join(BASE, "config.example.json"), "r", encoding="utf-8") as f: CFG = json.load(f)
CFG["mqtt_host"] = os.getenv("MQTT_HOST", CFG["mqtt_host"])
CFG["mqtt_port"] = int(os.getenv("MQTT_PORT", CFG["mqtt_port"]))
CFG["http_host"] = os.getenv("HTTP_HOST", CFG["http_host"])
CFG["http_port"] = int(os.getenv("HTTP_PORT", CFG["http_port"]))
CFG["cloud_mqtt_host"] = os.getenv("CLOUD_MQTT_HOST", CFG.get("cloud_mqtt_host", ""))
CFG["cloud_mqtt_port"] = int(os.getenv("CLOUD_MQTT_PORT", CFG.get("cloud_mqtt_port", 1883)))
CFG["cloud_mqtt_topic"] = os.getenv("CLOUD_MQTT_TOPIC", CFG.get("cloud_mqtt_topic", "esp32-dht11/wsk040826/snapshot"))
CFG["bemfa_uid"] = os.getenv("BEMFA_UID", CFG.get("bemfa_uid", ""))
CFG["bemfa_topic"] = os.getenv("BEMFA_TOPIC", CFG.get("bemfa_topic", ""))
CFG["bemfa_type"] = int(os.getenv("BEMFA_TYPE", CFG.get("bemfa_type", 1)))
DB_PATH = os.path.join(BASE, CFG.get("database", "environment.db"))
DB_LOCK = threading.Lock()
CLOUD_CLIENT = None
BEMFA_EVENT = threading.Event()
BEMFA_LAST_ERR = None

def init_db():
    with sqlite3.connect(DB_PATH) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS telemetry (
          id INTEGER PRIMARY KEY AUTOINCREMENT, received_at TEXT NOT NULL,
          device_id TEXT, temperature_c REAL, humidity_rh REAL, light_raw INTEGER,
          predicted_temperature_1h REAL, threshold_alert INTEGER, prediction_alert INTEGER,
          alarm_enabled INTEGER, dht_ok INTEGER, raw_json TEXT NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS window_stats (
          id INTEGER PRIMARY KEY AUTOINCREMENT, window_end TEXT NOT NULL,
          sample_count INTEGER NOT NULL, temperature_mean REAL, temperature_variance REAL,
          humidity_mean REAL, humidity_variance REAL, threshold_alert INTEGER NOT NULL)""")

def update_10min_window():
    """Strict 1-minute window statistics. Samples arrive every 2 seconds."""
    with DB_LOCK, sqlite3.connect(DB_PATH) as db:
        rows = db.execute("SELECT received_at, temperature_c, humidity_rh FROM telemetry WHERE received_at >= datetime('now','-1 minute') AND dht_ok=1 ORDER BY id").fetchall()
        if not rows: return None
        temps = [float(r[1]) for r in rows if r[1] is not None]; hums = [float(r[2]) for r in rows if r[2] is not None]
        if not temps or not hums: return None
        result = {"window_end": rows[-1][0], "sample_count": len(rows), "temperature_mean": statistics.fmean(temps), "temperature_variance": statistics.pvariance(temps), "humidity_mean": statistics.fmean(hums), "humidity_variance": statistics.pvariance(hums), "threshold_alert": int(statistics.fmean(temps) < 16 or statistics.fmean(temps) > 30 or statistics.fmean(hums) < 20 or statistics.fmean(hums) > 80)}
        db.execute("INSERT INTO window_stats(window_end,sample_count,temperature_mean,temperature_variance,humidity_mean,humidity_variance,threshold_alert) VALUES(?,?,?,?,?,?,?)", tuple(result.values()))
        return result

def build_cloud_snapshot():
    with DB_LOCK, sqlite3.connect(DB_PATH) as db:
        row = db.execute("SELECT raw_json, received_at FROM telemetry ORDER BY id DESC LIMIT 1").fetchone()
        if not row: return None
        hist = db.execute("SELECT received_at, temperature_c, humidity_rh FROM telemetry ORDER BY id DESC LIMIT 60").fetchall()
        win = db.execute("SELECT window_end, sample_count, temperature_mean, temperature_variance, humidity_mean, humidity_variance, threshold_alert FROM window_stats ORDER BY id DESC LIMIT 1").fetchone()
    return {
        "received_at": row[1],
        "latest": json.loads(row[0]),
        "window": dict(zip(["window_end","sample_count","temperature_mean","temperature_variance","humidity_mean","humidity_variance","threshold_alert"], win)) if win else None,
        "history": [{"received_at": r[0], "temperature_c": r[1], "humidity_rh": r[2]} for r in hist],
    }

def build_compact_snapshot():
    with DB_LOCK, sqlite3.connect(DB_PATH) as db:
        row = db.execute("SELECT raw_json, received_at FROM telemetry ORDER BY id DESC LIMIT 1").fetchone()
        if not row: return None
        hist = db.execute("SELECT temperature_c, humidity_rh FROM telemetry ORDER BY id DESC LIMIT 30").fetchall()
        win = db.execute("SELECT window_end, sample_count, temperature_mean, temperature_variance, humidity_mean, humidity_variance, threshold_alert FROM window_stats ORDER BY id DESC LIMIT 1").fetchone()
    snap = {"r": row[1], "d": json.loads(row[0]), "h": [[round(float(r[0]), 1) if r[0] is not None else None, round(float(r[1]), 1) if r[1] is not None else None] for r in hist]}
    if win:
        snap["w"] = {"e": win[0], "n": win[1], "tm": round(float(win[2]), 2), "tv": round(float(win[3]), 3), "hm": round(float(win[4]), 2), "hv": round(float(win[5]), 3), "a": win[6]}
    return snap

def bemfa_worker():
    global BEMFA_LAST_ERR
    uid = (CFG.get("bemfa_uid") or "").strip()
    topic = (CFG.get("bemfa_topic") or "").strip()
    btype = int(CFG.get("bemfa_type", 1))
    print(f"Bemfa bridge enabled: topic={topic}, type={btype} (HTTPS postJsonMsg)")
    ok_printed = False
    while True:
        BEMFA_EVENT.wait(timeout=30)
        BEMFA_EVENT.clear()
        try:
            snap = build_compact_snapshot()
            if not snap: continue
            msg = json.dumps(snap, ensure_ascii=False, separators=(",", ":"))
            body = json.dumps({"uid": uid, "topic": topic, "type": btype, "msg": msg}, ensure_ascii=False).encode("utf-8")
            req = urllib.request.Request("https://apis.bemfa.com/va/postJsonMsg", data=body, headers={"Content-Type": "application/json; charset=utf-8"})
            with urllib.request.urlopen(req, timeout=6) as r:
                resp = json.loads(r.read().decode("utf-8", "replace"))
            if resp.get("code") == 0:
                if not ok_printed: print("Bemfa push OK ->", topic); ok_printed = True
                BEMFA_LAST_ERR = None
            else:
                err = str(resp)
                if err != BEMFA_LAST_ERR: print("Bemfa push failed:", err); BEMFA_LAST_ERR = err
        except Exception as exc:
            err = str(exc)
            if err != BEMFA_LAST_ERR: print("Bemfa push error (check VPN/network):", err); BEMFA_LAST_ERR = err

def publish_cloud_snapshot():
    if (CFG.get("bemfa_uid") or "").strip() and (CFG.get("bemfa_topic") or "").strip():
        BEMFA_EVENT.set()
    if CLOUD_CLIENT is None or not CFG.get("cloud_mqtt_host"): return
    try:
        snap = build_cloud_snapshot()
        if snap: CLOUD_CLIENT.publish(CFG["cloud_mqtt_topic"], json.dumps(snap, ensure_ascii=False), qos=0, retain=True)
    except Exception:
        pass

def start_cloud_bridge():
    global CLOUD_CLIENT
    if (CFG.get("bemfa_uid") or "").strip() and (CFG.get("bemfa_topic") or "").strip():
        threading.Thread(target=bemfa_worker, daemon=True).start()
        BEMFA_EVENT.set()
    host = (CFG.get("cloud_mqtt_host") or "").strip()
    if not host: return
    def _on_connect(client, userdata, flags, reason_code, properties=None):
        print(f"Cloud MQTT connected: {host}:{CFG['cloud_mqtt_port']} ({reason_code}) -> {CFG['cloud_mqtt_topic']}")
        publish_cloud_snapshot()
    try:
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"esp32-bridge-{os.getpid()}")
        c.on_connect = _on_connect
        c.connect_async(host, int(CFG["cloud_mqtt_port"]), 60)
        c.loop_start()
        CLOUD_CLIENT = c
    except Exception as exc:
        print("Cloud MQTT bridge disabled:", exc)

def save_payload(payload):
    data = json.loads(payload)
    with DB_LOCK, sqlite3.connect(DB_PATH) as db:
        db.execute("INSERT INTO telemetry VALUES (NULL,?,?,?,?,?,?,?,?,?,?,?)", (
            datetime.now(timezone.utc).isoformat(), data.get("device_id"), data.get("temperature_c"),
            data.get("humidity_rh"), data.get("light_raw"), data.get("predicted_temperature_1h"),
            int(bool(data.get("threshold_alert"))), int(bool(data.get("prediction_alert"))),
            int(bool(data.get("alarm_enabled"))), int(bool(data.get("dht_ok"))), payload))
    update_10min_window()
    publish_cloud_snapshot()

class ApiHandler(BaseHTTPRequestHandler):
    def send_json(self, value, status=200):
        raw = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_response(status); self.send_header("Content-Type", "application/json; charset=utf-8"); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)
    def do_GET(self):
        if self.path == "/" or self.path.startswith("/dashboard"):
            path = os.path.join(BASE, "dashboard.html")
            with open(path, "rb") as f: raw = f.read()
            self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw); return
        if self.path.startswith("/api/latest"):
            with sqlite3.connect(DB_PATH) as db: row = db.execute("SELECT raw_json,received_at FROM telemetry ORDER BY id DESC LIMIT 1").fetchone()
            self.send_json({"received_at": row[1], "data": json.loads(row[0])} if row else {"data": None}); return
        if self.path.startswith("/api/history"):
            with sqlite3.connect(DB_PATH) as db: rows = db.execute("SELECT received_at,temperature_c,humidity_rh,light_raw,predicted_temperature_1h,threshold_alert,prediction_alert FROM telemetry ORDER BY id DESC LIMIT 100").fetchall()
            self.send_json([dict(zip(["received_at","temperature_c","humidity_rh","light_raw","predicted_temperature_1h","threshold_alert","prediction_alert"], r)) for r in rows]); return
        if self.path.startswith("/api/window1m"):
            with sqlite3.connect(DB_PATH) as db: row = db.execute("SELECT window_end,sample_count,temperature_mean,temperature_variance,humidity_mean,humidity_variance,threshold_alert FROM window_stats ORDER BY id DESC LIMIT 1").fetchone()
            self.send_json(dict(zip(["window_end","sample_count","temperature_mean","temperature_variance","humidity_mean","humidity_variance","threshold_alert"], row)) if row else {"data": None}); return
        self.send_json({"service":"esp32-environment-upper-layer","endpoints":["/api/latest","/api/history","/api/window1m"]})
    def log_message(self, *_): pass

def on_connect(client, userdata, flags, reason_code, properties=None):
    print("MQTT connected:", reason_code); client.subscribe(CFG["mqtt_topic"])
def on_message(client, userdata, message):
    try: save_payload(message.payload.decode("utf-8")); print("stored", message.topic)
    except Exception as exc: print("invalid telemetry:", exc)

DISCOVERY_PORT = 9999

def udp_responder():
    """应答 ESP32 在局域网里的广播 "ENV_BROKER?"，让它自动找到运行本服务的电脑。
    这样电脑在手机热点下的 IP 变化后，板子不用重新烧固件。"""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind(("0.0.0.0", DISCOVERY_PORT))
    except OSError as exc:
        print("UDP discovery disabled:", exc); return
    print(f"UDP discovery: listening on {DISCOVERY_PORT} (ESP32 broker auto-discovery)")
    while True:
        try:
            data, addr = sock.recvfrom(256)
            if data.startswith(b"ENV_BROKER"):
                sock.sendto(b"ENV_BROKER", addr)
                print("broker discovery reply ->", addr[0])
        except Exception:
            pass

def main():
    init_db(); threading.Thread(target=udp_responder, daemon=True).start(); start_cloud_bridge()
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="upper-layer-collector"); client.on_connect = on_connect; client.on_message = on_message
    client.connect(CFG["mqtt_host"], int(CFG["mqtt_port"]), 60); client.loop_start()
    server = ThreadingHTTPServer((CFG["http_host"], int(CFG["http_port"])), ApiHandler); print(f"HTTP API: http://{CFG['http_host']}:{CFG['http_port']}")
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally:
        if CLOUD_CLIENT is not None: CLOUD_CLIENT.loop_stop()
        client.loop_stop(); server.server_close()
if __name__ == "__main__": main()
