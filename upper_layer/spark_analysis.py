"""PySpark analysis for strict 1-minute environment windows.

Run with: spark-submit spark_analysis.py --db environment.db --out spark_output
The script intentionally creates a Spark DataFrame from SQLite rows so SQLite
does not need a JDBC driver. It computes parallel window aggregates and writes
Parquet plus JSON output for later dashboard/cloud ingestion.
"""
import argparse, sqlite3, os, sys, csv, tempfile, json
from pyspark.sql import SparkSession, functions as F, types as T

def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--db', default='environment.db'); ap.add_argument('--out', default='spark_output'); ap.add_argument('--parquet', action='store_true', help='Linux/cloud with Hadoop filesystem support'); args = ap.parse_args()
    con = sqlite3.connect(args.db)
    rows = con.execute("SELECT received_at, temperature_c, humidity_rh, light_raw FROM telemetry WHERE dht_ok=1").fetchall(); con.close()
    # 先导出 CSV，再由 Spark 原生读取，避免 Windows Python worker 回连问题。
    fd, csv_path = tempfile.mkstemp(prefix='telemetry_', suffix='.csv'); os.close(fd)
    with open(csv_path, 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f); w.writerow(['received_at','temperature_c','humidity_rh','light_raw']); w.writerows(rows)
    # Windows 本地运行时固定少量 worker，并绑定回环地址，避免 Python
    # worker 因多网卡/防火墙无法回连 driver。
    os.environ.setdefault('SPARK_LOCAL_IP', '127.0.0.1')
    os.environ.setdefault('PYSPARK_PYTHON', sys.executable)
    spark = (SparkSession.builder.master('local[2]')
             .config('spark.driver.host', '127.0.0.1')
             .config('spark.driver.bindAddress', '127.0.0.1')
             .config('spark.python.worker.reuse', 'true')
             .appName('Environment10MinuteAnalysis').getOrCreate())
    df = (spark.read.option('header', True).option('inferSchema', True).csv(csv_path)
          .withColumn('event_time', F.to_timestamp('received_at')))
    stats = (df.withWatermark('event_time', '30 seconds').groupBy(F.window('event_time', '1 minute')).agg(F.count('*').alias('sample_count'), F.avg('temperature_c').alias('temperature_mean'), F.variance('temperature_c').alias('temperature_variance'), F.avg('humidity_rh').alias('humidity_mean'), F.variance('humidity_rh').alias('humidity_variance'), F.avg('light_raw').alias('light_mean')).withColumn('threshold_alert', ((F.col('temperature_mean') < 16) | (F.col('temperature_mean') > 30) | (F.col('humidity_mean') < 20) | (F.col('humidity_mean') > 80)).cast('boolean')))
    if args.parquet:
        stats.write.mode('overwrite').parquet(args.out)
    # Windows 本地默认写 JSON，避免 winutils.exe 依赖。
    result_rows = []
    for r in stats.orderBy('window').collect():
        item = r.asDict(recursive=True)
        if item.get('window'):
            item['window']['start'] = item['window']['start'].isoformat(); item['window']['end'] = item['window']['end'].isoformat()
        result_rows.append(item)
    os.makedirs(args.out + '_json', exist_ok=True)
    with open(os.path.join(args.out + '_json', 'part-00000.json'), 'w', encoding='utf-8') as f:
        for item in result_rows: f.write(json.dumps(item, ensure_ascii=False) + '\n')
    print(json.dumps(result_rows, ensure_ascii=False, indent=2))
    spark.stop()
    os.remove(csv_path)

if __name__ == '__main__': main()
