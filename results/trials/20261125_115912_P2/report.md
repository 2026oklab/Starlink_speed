# 試行レポート: 20261125_115912_P2

- 開始: 2026-11-25T11:59:12.443+09:00  / 計測時間: 318.9 s
- 地点: **P2** 木の下、開空率0.7(目測)  / 計測者: wa
- 開空率(手入力): **70.0 %** (visual) / 遮蔽物: trees 
- 天候: 晴 / 設置: – / 接続: wifi / PC距離: –
- アンテナ: mini1_pez_proto1 (fw 2026.11.06.cr90812.58757) / 方位 48.3949° 仰角 77.0939°
- PC時計ずれ(NTP): -0.0451 s

## 判定: **A 快適**  (災害調査支援アプリの写真送信を想定した暫定基準)

## 主要指標

| 指標 | 値 |
|---|---|
| 下り 並列 (Mbps) | 251.25 |
| 上り 並列 (Mbps) | 32.33 |
| 下り 単一接続 (Mbps) | 190.57 |
| 上り 単一接続 (Mbps) | 11.35 |
| 下り 最低1秒区間 (Mbps) | 0.51 |
| 上り 最低1秒区間 (Mbps) | 22.45 |
| 写真1MB 送信 (s) | 1.34 |
| 写真3MB 送信 (s) | 2.96 |
| 写真3MB×10枚 送信目安 (s) | 29.6 |
| 画像テスト成功率 (%) | 100.0 |
| 実写真 送信 中央値 (s) | – |
| 遅延 中央値 (cloudflare, ms) | 28.16 |
| 遅延 p95 (ms) | 44.93 |
| ジッタ (ms) | 6.36 |
| 遅延 無負荷時 中央値 (ms) | 29.96 |
| 遅延 負荷時 中央値 (ms) | 27.37 |
| パケットロス (%) | 0.51 |
| 最長連続ロス (s) | 0.0 |
| インターネット(1.1.1.1) 遅延中央値 (ms) | 28.16 |
| Wi-Fi区間(PC→アンテナ) 遅延 (ms) | 2.82 |
| 15秒境界直後の遅延増 (ms) | 0.66 |
| ロス率 境界後2秒 / その他 (%) | 3.08 / 0.15 |
| アンテナ: 完全断 (s) | 0 |
| アンテナ: 完全断 10分換算 (s) | 0.0 |
| アンテナ: ロス平均 (%) | 1.35 |
| アンテナ: PoP遅延 中央値 (ms) | 24.4 |
| アンテナ: 遮蔽率 fraction_obstructed | 0.0061 |
| アンテナ: 遮蔽中サンプル (%) | 0.95 |
| アンテナ: 障害物マップ 開空比 | 0.8289 |
| アンテナ: 消費電力 平均 (W) | 21.2 |
| OpenAI 画像解析 初回応答 TTFT (ms) | – |
| OpenAI 画像解析 全体 (s) | – |
| api.openai.com HTTPS接続確立 (ms) | 227.0 |
| Ookla 下り/上り (Mbps) | – / – |
| Wi-Fi 信号 (%) / 受信リンク速度 (Mbps) | 96.0 / 526.5 |
| 速度試験サーバ | NRT |

アンテナ警告: `obstruction_map_reset`

## 写真サイズ別 転送時間 (中央値, 秒)

| サイズ | 方向 | 成功/回数 | 中央値 s | 最大 s |
|---|---|---|---|---|
| 0.3MB | 送信 | 3/3 | 0.73 | 0.81 |
| 0.3MB | 受信 | 3/3 | 0.57 | 0.59 |
| 1MB | 送信 | 3/3 | 1.34 | 1.44 |
| 1MB | 受信 | 3/3 | 0.69 | 0.74 |
| 3MB | 送信 | 3/3 | 2.96 | 3.06 |
| 3MB | 受信 | 3/3 | 0.79 | 0.81 |
| 6MB | 送信 | 3/3 | 3.7 | 5.83 |
| 6MB | 受信 | 3/3 | 0.9 | 1.21 |

## HTTPS 接続時間の内訳 (中央値, ms)

| ホスト | DNS | TCP | TLS | TTFB | 合計 |
|---|---|---|---|---|---|
| api.openai.com | 28.7 | 26.1 | 73.4 | 86.1 | 227.0 |
| chatgpt.com | 0.8 | 29.5 | 74.1 | 299.8 | 417.7 |
| speed.cloudflare.com | 0.6 | 26.0 | 69.8 | 121.6 | 218.9 |
| www.google.com | 0.9 | 25.2 | 73.4 | 318.6 | 415.2 |

## LiDAR による周辺環境

| 指標 | 値 |
|---|---|
| センサ | unitree_l1 |
| 設置 (dish_center=アンテナ面中央) | dish_center |
| 取得方法 (pre_trial_scan=計測前にスキャンして LiDAR を外した) | pre_trial_scan |
| スキャン終了から計測開始まで (分) | 9.9 |
| スキャン時と計測時のアンテナ向きの差 (°) | 2.05 |
| 記録秒数 | 60 |
| 開空率 (立体角, 仰角0°以上, %) | 34.2 |
| 開空率 (魚眼写真と同じ面積定義, %) | 34.3 |
| 仰角25°以上の開空率 (%) | 36.1 |
| アンテナ視野内(仰角25°以上)の開空率 (%) | 46.8 |
| 部分的な遮蔽(枝葉など) 仰角25°以上 (%) | 2.1 |
| LiDAR の視野外で未観測 仰角25°以上 (%) | 0.0 |
| LiDAR の視野外で未観測 アンテナ視野内 (%) | 0.0 |
| 5秒窓の遮蔽率 中央値 (人・車など含む, %) | 63.77 |
| アンテナ面の傾き (°) | 14.16 |
| アンテナ指向 仰角 (LiDAR, °) | 75.84 |
| アンテナ指向 仰角 (アンテナ申告, °) | 77.0939 |
| アンテナ指向 方位 (LiDAR, °) | 50.39 |
| アンテナ指向 方位 (アンテナ申告, °) | 48.3949 |
| LiDAR x軸の方位 (°) | 47.73 |
| 方位の決め方 | dish_axis_vs_reported_azimuth |
| LiDAR 本体の傾き (°) | 14.16 |
| 計測中の傾き変化 (°, 風・振動) | 1.098 |

方位別の開空率 (仰角25°以上, %): N 75.2 / NE 74.4 / E 85.7 / SE 30.4 / S 0.0 / SW 0.0 / W 0.0 / NW 22.4

方位別の最寄り障害物 (仰角10°以上, 水平距離 m): N 0.0 / NE 0.1 / E 0.1 / SE 0.1 / S 0.1 / SW 0.1 / W 0.0 / NW 0.0

## 衛星の位置関係と通信状態

| 指標 | 値 |
|---|---|
| 軌道計算 | sgp4 |
| TLE の古さ (日) | 1.2 |
| アンテナ指向の出典 | dish_reported |
| 仰角25.0°以上の衛星数 平均 | 63.02 |
| アンテナ視野内の衛星数 平均 | 39.0 |
| そのうち LiDAR で遮蔽なし 平均 | 25.63 |
| 遮蔽なしの割合 平均 (未観測方向を除く) | 0.658 |
| LiDAR 未観測方向にいる衛星 平均 | 0.0 |
| 遮蔽なし衛星が0機の時間 (%) | 0.0 |
| アンテナ障害物マップで遮蔽なし 平均 | 3.51 |
| 遮蔽なし衛星≥2機の秒のロス率 (%) | 0.51 |
| 15秒スロット: 遮蔽なし割合とロス率の順位相関 | 0.307 |
| 15秒スロット: 遮蔽なし衛星数とアンテナロスの順位相関 | -0.364 |
| LiDAR と障害物マップの一致率 (東=右と仮定, %) | 80.5 |
| 同 (東=左と仮定, %) | 18.9 |
| 解析した15秒スロット数 | 21 |

| 遮蔽なし衛星数 | 秒数 | GWロス % | アンテナロス % |
|---|---|---|---|
| 6+ | 321 | 0.51 | 1.36 |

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

- [`conditions_1s.csv`](conditions_1s.csv) (55 kB)
- [`conditions_slot.csv`](conditions_slot.csv) (4 kB)
- [`dish_history.csv`](dish_history.csv) (112 kB)
- [`dish_history_stats.json`](dish_history_stats.json) (4 kB)
- [`dish_status.csv`](dish_status.csv) (68 kB)
- [`events.csv`](events.csv) (7 kB)
- [`lidar_cloud.ply`](lidar_cloud.ply) (1162 kB)
- [`lidar_env.json`](lidar_env.json) (3 kB)
- [`lidar_frames.npz`](lidar_frames.npz) (20 kB)
- [`lidar_scan_meta.json`](lidar_scan_meta.json) (0 kB)
- [`lidar_scan_status.csv`](lidar_scan_status.csv) (8 kB)
- [`lidar_sky.csv`](lidar_sky.csv) (214 kB)
- [`lidar_sky.png`](lidar_sky.png) (259 kB)
- [`metadata.json`](metadata.json) (4 kB)
- [`obstruction_map.csv`](obstruction_map.csv) (103 kB)
- [`obstruction_map.png`](obstruction_map.png) (3 kB)
- [`obstruction_map_meta.json`](obstruction_map_meta.json) (0 kB)
- [`ping.csv`](ping.csv) (292 kB)
- [`satellites.csv`](satellites.csv) (33 kB)
- [`starlink_tle_used.tle`](starlink_tle_used.tle) (103 kB)
- [`summary.json`](summary.json) (10 kB)
- [`tests_image.csv`](tests_image.csv) (3 kB)
- [`tests_throughput.csv`](tests_throughput.csv) (1 kB)
- [`tests_web_latency.csv`](tests_web_latency.csv) (2 kB)
- [`throughput_timeline.csv`](throughput_timeline.csv) (42 kB)
- [`wifi.csv`](wifi.csv) (8 kB)

各列の意味は [docs/DATA_DICTIONARY.md](../../../docs/DATA_DICTIONARY.md) を参照。
