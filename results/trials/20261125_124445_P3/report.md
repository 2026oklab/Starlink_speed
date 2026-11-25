# 試行レポート: 20261125_124445_P3

- 開始: 2026-11-25T12:44:45.985+09:00  / 計測時間: 336.8 s
- 地点: **P3** 木の幹に近い位置  / 計測者: –
- 開空率(手入力): **10.0 %** (visual) / 遮蔽物: trees 
- 天候: – / 設置: – / 接続: wifi / PC距離: –
- アンテナ: mini1_pez_proto1 (fw 2026.11.06.cr90812.58757) / 方位 44.0172° 仰角 76.2549°
- PC時計ずれ(NTP): -0.055 s
- メモ: 再測定。前回試行 20261125_122359_P3 は PC の Wi-Fi 切断で無効。

## 判定: **D 困難**  (災害調査支援アプリの写真送信を想定した暫定基準)

## 主要指標

| 指標 | 値 |
|---|---|
| 下り 並列 (Mbps) | 218.82 |
| 上り 並列 (Mbps) | 28.33 |
| 下り 単一接続 (Mbps) | 163.54 |
| 上り 単一接続 (Mbps) | 11.36 |
| 下り 最低1秒区間 (Mbps) | 0.0 |
| 上り 最低1秒区間 (Mbps) | 2.87 |
| 写真1MB 送信 (s) | 1.54 |
| 写真3MB 送信 (s) | 3.13 |
| 写真3MB×10枚 送信目安 (s) | 31.3 |
| 画像テスト成功率 (%) | 100.0 |
| 実写真 送信 中央値 (s) | – |
| 遅延 中央値 (cloudflare, ms) | 28.83 |
| 遅延 p95 (ms) | 45.0 |
| ジッタ (ms) | 7.54 |
| 遅延 無負荷時 中央値 (ms) | 29.46 |
| 遅延 負荷時 中央値 (ms) | 28.52 |
| パケットロス (%) | 8.06 |
| 最長連続ロス (s) | 29.6 |
| インターネット(1.1.1.1) 遅延中央値 (ms) | 28.83 |
| Wi-Fi区間(PC→アンテナ) 遅延 (ms) | 3.03 |
| 15秒境界直後の遅延増 (ms) | 1.17 |
| ロス率 境界後2秒 / その他 (%) | 13.55 / 7.29 |
| アンテナ: 完全断 (s) | 73 |
| アンテナ: 完全断 10分換算 (s) | 129.6 |
| アンテナ: ロス平均 (%) | 26.05 |
| アンテナ: PoP遅延 中央値 (ms) | 24.84 |
| アンテナ: 遮蔽率 fraction_obstructed | 0.1202 |
| アンテナ: 遮蔽中サンプル (%) | 3.98 |
| アンテナ: 障害物マップ 開空比 | 0.5824 |
| アンテナ: 消費電力 平均 (W) | 25.8 |
| OpenAI 画像解析 初回応答 TTFT (ms) | – |
| OpenAI 画像解析 全体 (s) | – |
| api.openai.com HTTPS接続確立 (ms) | 211.2 |
| Ookla 下り/上り (Mbps) | – / – |
| Wi-Fi 信号 (%) / 受信リンク速度 (Mbps) | 94.0 / 497.25 |
| 速度試験サーバ | NRT |

アンテナ警告: `obstruction_map_reset`

## 写真サイズ別 転送時間 (中央値, 秒)

| サイズ | 方向 | 成功/回数 | 中央値 s | 最大 s |
|---|---|---|---|---|
| 0.3MB | 送信 | 3/3 | 0.82 | 0.85 |
| 0.3MB | 受信 | 3/3 | 0.57 | 0.6 |
| 1MB | 送信 | 3/3 | 1.54 | 1.57 |
| 1MB | 受信 | 3/3 | 0.73 | 0.87 |
| 3MB | 送信 | 3/3 | 3.13 | 3.25 |
| 3MB | 受信 | 3/3 | 0.82 | 0.86 |
| 6MB | 送信 | 3/3 | 4.81 | 5.27 |
| 6MB | 受信 | 3/3 | 0.94 | 1.05 |

## HTTPS 接続時間の内訳 (中央値, ms)

| ホスト | DNS | TCP | TLS | TTFB | 合計 |
|---|---|---|---|---|---|
| api.openai.com | 0.8 | 25.8 | 83.4 | 100.3 | 211.2 |
| chatgpt.com | 0.8 | 21.6 | 83.5 | 287.4 | 392.8 |
| speed.cloudflare.com | 0.8 | 26.3 | 82.7 | 117.9 | 242.9 |
| www.google.com | 0.8 | 28.5 | 83.2 | 345.5 | 471.4 |

## LiDAR による周辺環境

| 指標 | 値 |
|---|---|
| センサ | unitree_l1 |
| 設置 (dish_center=アンテナ面中央) | dish_center |
| 取得方法 (pre_trial_scan=計測前にスキャンして LiDAR を外した) | pre_trial_scan |
| スキャン終了から計測開始まで (分) | 28.6 |
| スキャン時と計測時のアンテナ向きの差 (°) | 1.9 |
| 記録秒数 | 60 |
| 開空率 (立体角, 仰角0°以上, %) | 23.4 |
| 開空率 (魚眼写真と同じ面積定義, %) | 24.7 |
| 仰角25°以上の開空率 (%) | 19.0 |
| アンテナ視野内(仰角25°以上)の開空率 (%) | 25.5 |
| 部分的な遮蔽(枝葉など) 仰角25°以上 (%) | 1.4 |
| LiDAR の視野外で未観測 仰角25°以上 (%) | 0.0 |
| LiDAR の視野外で未観測 アンテナ視野内 (%) | 0.0 |
| 5秒窓の遮蔽率 中央値 (人・車など含む, %) | 81.26 |
| アンテナ面の傾き (°) | 14.79 |
| アンテナ指向 仰角 (LiDAR, °) | 75.21 |
| アンテナ指向 仰角 (アンテナ申告, °) | 76.2549 |
| アンテナ指向 方位 (LiDAR, °) | 42.98 |
| アンテナ指向 方位 (アンテナ申告, °) | 44.0172 |
| LiDAR x軸の方位 (°) | 51.93 |
| 方位の決め方 | dish_axis_vs_reported_azimuth |
| LiDAR 本体の傾き (°) | 14.79 |
| 計測中の傾き変化 (°, 風・振動) | 0.122 |

方位別の開空率 (仰角25°以上, %): N 21.9 / NE 39.6 / E 67.8 / SE 22.8 / S 0.0 / SW 0.0 / W 0.0 / NW 0.0

方位別の最寄り障害物 (仰角10°以上, 水平距離 m): N 0.0 / NE 0.0 / E 0.1 / SE 0.1 / S 0.1 / SW 0.0 / W 0.0 / NW 0.1

## 衛星の位置関係と通信状態

| 指標 | 値 |
|---|---|
| 軌道計算 | sgp4 |
| TLE の古さ (日) | 1.12 |
| アンテナ指向の出典 | dish_reported |
| 仰角25.0°以上の衛星数 平均 | 64.74 |
| アンテナ視野内の衛星数 平均 | 39.85 |
| そのうち LiDAR で遮蔽なし 平均 | 17.48 |
| 遮蔽なしの割合 平均 (未観測方向を除く) | 0.438 |
| LiDAR 未観測方向にいる衛星 平均 | 0.0 |
| 遮蔽なし衛星が0機の時間 (%) | 0.0 |
| アンテナ障害物マップで遮蔽なし 平均 | 3.51 |
| 遮蔽なし衛星≥2機の秒のロス率 (%) | 8.06 |
| 15秒スロット: 遮蔽なし割合とロス率の順位相関 | 0.233 |
| 15秒スロット: 遮蔽なし衛星数とアンテナロスの順位相関 | 0.077 |
| LiDAR と障害物マップの一致率 (東=右と仮定, %) | 76.8 |
| 同 (東=左と仮定, %) | 39.6 |
| 解析した15秒スロット数 | 23 |

| 遮蔽なし衛星数 | 秒数 | GWロス % | アンテナロス % |
|---|---|---|---|
| 6+ | 339 | 8.06 | 26.05 |

## 図

### 時系列 (遅延・アンテナ通信量・ロス)

![時系列 (遅延・アンテナ通信量・ロス)](figures/timeline.png)

### 15秒周期で折り返した遅延とロス

![15秒周期で折り返した遅延とロス](figures/handover_cycle.png)

### スループットの時間変化

![スループットの時間変化](figures/throughput_timeline.png)

### 写真1枚の転送時間

![写真1枚の転送時間](figures/image_transfer.png)

### 遅延の累積分布

![遅延の累積分布](figures/rtt_cdf.png)

### LiDAR の遮蔽マスクと衛星の軌跡 (北が上・東が右, 中心=天頂, ★=アンテナ指向, 破線=アンテナ視野)

![LiDAR の遮蔽マスクと衛星の軌跡 (北が上・東が右, 中心=天頂, ★=アンテナ指向, 破線=アンテナ視野)](figures/sky_lidar_sats.png)

### 使える衛星数と通信状態の時系列

![使える衛星数と通信状態の時系列](figures/conditions_timeline.png)

### 遮蔽されていない衛星数別のロス率

![遮蔽されていない衛星数別のロス率](figures/loss_vs_clear_sats.png)

### アンテナの障害物マップ (白=遮蔽なし, 赤=遮蔽, 灰=データなし)

![obstruction map](obstruction_map.png)


## ファイル

- [`conditions_1s.csv`](conditions_1s.csv) (57 kB)
- [`conditions_slot.csv`](conditions_slot.csv) (4 kB)
- [`dish_history.csv`](dish_history.csv) (111 kB)
- [`dish_history_stats.json`](dish_history_stats.json) (4 kB)
- [`dish_status.csv`](dish_status.csv) (70 kB)
- [`events.csv`](events.csv) (7 kB)
- [`lidar_cloud.ply`](lidar_cloud.ply) (1128 kB)
- [`lidar_env.json`](lidar_env.json) (3 kB)
- [`lidar_frames.npz`](lidar_frames.npz) (20 kB)
- [`lidar_scan_meta.json`](lidar_scan_meta.json) (0 kB)
- [`lidar_scan_status.csv`](lidar_scan_status.csv) (8 kB)
- [`lidar_sky.csv`](lidar_sky.csv) (214 kB)
- [`lidar_sky.png`](lidar_sky.png) (275 kB)
- [`metadata.json`](metadata.json) (5 kB)
- [`obstruction_map.csv`](obstruction_map.csv) (102 kB)
- [`obstruction_map.png`](obstruction_map.png) (4 kB)
- [`obstruction_map_meta.json`](obstruction_map_meta.json) (0 kB)
- [`ping.csv`](ping.csv) (265 kB)
- [`satellites.csv`](satellites.csv) (35 kB)
- [`starlink_tle_used.tle`](starlink_tle_used.tle) (106 kB)
- [`summary.json`](summary.json) (10 kB)
- [`tests_image.csv`](tests_image.csv) (3 kB)
- [`tests_throughput.csv`](tests_throughput.csv) (1 kB)
- [`tests_web_latency.csv`](tests_web_latency.csv) (2 kB)
- [`throughput_timeline.csv`](throughput_timeline.csv) (41 kB)
- [`wifi.csv`](wifi.csv) (9 kB)

各列の意味は [docs/DATA_DICTIONARY.md](../../../docs/DATA_DICTIONARY.md) を参照。
