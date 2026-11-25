# 試行レポート: 20261125_113316_P364005

- 開始: 2026-11-25T11:33:16.517+09:00  / 計測時間: 309.8 s
- 地点: **P364005**   / 計測者: –
- 開空率(手入力): **–** (fisheye_photo) / 遮蔽物: none 
- 天候: – / 設置: – / 接続: wifi / PC距離: –
- アンテナ: mini1_pez_proto1 (fw 2026.11.06.cr90812.58757) / 方位 53.8748° 仰角 75.4333°
- PC時計ずれ(NTP): -0.0546 s
- メモ: 再測定。前回試行 20261125_111341_P364005 でアンテナ向きの差の注意が出たため、地面の印を確認（ずれ無し）の上、Starlink アプリを見ながら向きを再調節して LiDAR スキャンからやり直した。

## 判定: **A 快適**  (災害調査支援アプリの写真送信を想定した暫定基準)

## 主要指標

| 指標 | 値 |
|---|---|
| 下り 並列 (Mbps) | 262.65 |
| 上り 並列 (Mbps) | 22.15 |
| 下り 単一接続 (Mbps) | 204.85 |
| 上り 単一接続 (Mbps) | 9.92 |
| 下り 最低1秒区間 (Mbps) | 171.73 |
| 上り 最低1秒区間 (Mbps) | 3.37 |
| 写真1MB 送信 (s) | 1.16 |
| 写真3MB 送信 (s) | 2.1 |
| 写真3MB×10枚 送信目安 (s) | 21.0 |
| 画像テスト成功率 (%) | 100.0 |
| 実写真 送信 中央値 (s) | – |
| 遅延 中央値 (cloudflare, ms) | 28.09 |
| 遅延 p95 (ms) | 47.13 |
| ジッタ (ms) | 7.13 |
| 遅延 無負荷時 中央値 (ms) | 33.56 |
| 遅延 負荷時 中央値 (ms) | 25.96 |
| パケットロス (%) | 0.0 |
| 最長連続ロス (s) | 0.0 |
| インターネット(1.1.1.1) 遅延中央値 (ms) | 28.09 |
| Wi-Fi区間(PC→アンテナ) 遅延 (ms) | 3.01 |
| 15秒境界直後の遅延増 (ms) | 2.37 |
| ロス率 境界後2秒 / その他 (%) | 0.0 / 0.0 |
| アンテナ: 完全断 (s) | 0 |
| アンテナ: 完全断 10分換算 (s) | 0.0 |
| アンテナ: ロス平均 (%) | 0.16 |
| アンテナ: PoP遅延 中央値 (ms) | 24.56 |
| アンテナ: 遮蔽率 fraction_obstructed | 0.0 |
| アンテナ: 遮蔽中サンプル (%) | 0.0 |
| アンテナ: 障害物マップ 開空比 | 1.0 |
| アンテナ: 消費電力 平均 (W) | 25.3 |
| OpenAI 画像解析 初回応答 TTFT (ms) | – |
| OpenAI 画像解析 全体 (s) | – |
| api.openai.com HTTPS接続確立 (ms) | 187.0 |
| Ookla 下り/上り (Mbps) | – / – |
| Wi-Fi 信号 (%) / 受信リンク速度 (Mbps) | 92.0 / 526.5 |
| 速度試験サーバ | NRT |

アンテナ警告: `obstruction_map_reset`

## 写真サイズ別 転送時間 (中央値, 秒)

| サイズ | 方向 | 成功/回数 | 中央値 s | 最大 s |
|---|---|---|---|---|
| 0.3MB | 送信 | 3/3 | 0.65 | 0.67 |
| 0.3MB | 受信 | 3/3 | 0.55 | 0.68 |
| 1MB | 送信 | 3/3 | 1.16 | 1.18 |
| 1MB | 受信 | 3/3 | 0.58 | 0.58 |
| 3MB | 送信 | 3/3 | 2.1 | 2.15 |
| 3MB | 受信 | 3/3 | 0.68 | 0.73 |
| 6MB | 送信 | 3/3 | 3.67 | 3.75 |
| 6MB | 受信 | 3/3 | 0.77 | 0.8 |

## HTTPS 接続時間の内訳 (中央値, ms)

| ホスト | DNS | TCP | TLS | TTFB | 合計 |
|---|---|---|---|---|---|
| api.openai.com | 0.6 | 25.5 | 71.0 | 93.3 | 187.0 |
| chatgpt.com | 28.0 | 22.1 | 74.5 | 329.8 | 455.1 |
| speed.cloudflare.com | 0.7 | 21.2 | 66.1 | 113.9 | 210.9 |
| www.google.com | 0.7 | 21.3 | 71.0 | 322.4 | 430.2 |

## LiDAR による周辺環境

| 指標 | 値 |
|---|---|
> スキャン時から計測時までにアンテナの向きが 5.47° 変わっています。LiDAR の記録とのずれに注意

| センサ | unitree_l1 |
| 設置 (dish_center=アンテナ面中央) | dish_center |
| 取得方法 (pre_trial_scan=計測前にスキャンして LiDAR を外した) | pre_trial_scan |
| スキャン終了から計測開始まで (分) | 6.4 |
| スキャン時と計測時のアンテナ向きの差 (°) | 5.47 |
| 記録秒数 | 60 |
| 開空率 (立体角, 仰角0°以上, %) | 49.0 |
| 開空率 (魚眼写真と同じ面積定義, %) | 46.1 |
| 仰角25°以上の開空率 (%) | 62.4 |
| アンテナ視野内(仰角25°以上)の開空率 (%) | 81.0 |
| 部分的な遮蔽(枝葉など) 仰角25°以上 (%) | 2.2 |
| LiDAR の視野外で未観測 仰角25°以上 (%) | 0.0 |
| LiDAR の視野外で未観測 アンテナ視野内 (%) | 0.0 |
| 5秒窓の遮蔽率 中央値 (人・車など含む, %) | 38.44 |
| アンテナ面の傾き (°) | 16.44 |
| アンテナ指向 仰角 (LiDAR, °) | 73.56 |
| アンテナ指向 仰角 (アンテナ申告, °) | 75.4333 |
| アンテナ指向 方位 (LiDAR, °) | 59.21 |
| アンテナ指向 方位 (アンテナ申告, °) | 53.8748 |
| LiDAR x軸の方位 (°) | 57.46 |
| 方位の決め方 | dish_axis_vs_reported_azimuth |
| LiDAR 本体の傾き (°) | 16.44 |
| 計測中の傾き変化 (°, 風・振動) | 0.36 |

方位別の開空率 (仰角25°以上, %): N 76.2 / NE 63.5 / E 96.3 / SE 95.3 / S 36.0 / SW 20.1 / W 30.2 / NW 81.6

方位別の最寄り障害物 (仰角10°以上, 水平距離 m): N 0.4 / NE 0.3 / E 0.3 / SE 0.4 / S 0.6 / SW 1.4 / W 1.5 / NW 0.4

## 衛星の位置関係と通信状態

| 指標 | 値 |
|---|---|
| 軌道計算 | sgp4 |
| TLE の古さ (日) | 1.12 |
| アンテナ指向の出典 | dish_reported |
| 仰角25.0°以上の衛星数 平均 | 64.57 |
| アンテナ視野内の衛星数 平均 | 37.58 |
| そのうち LiDAR で遮蔽なし 平均 | 25.29 |
| 遮蔽なしの割合 平均 (未観測方向を除く) | 0.674 |
| LiDAR 未観測方向にいる衛星 平均 | 0.0 |
| 遮蔽なし衛星が0機の時間 (%) | 0.0 |
| アンテナ障害物マップで遮蔽なし 平均 | 2.39 |
| 遮蔽なし衛星≥2機の秒のロス率 (%) | 0.0 |
| 15秒スロット: 遮蔽なし衛星数とアンテナロスの順位相関 | -0.224 |
| LiDAR と障害物マップの一致率 (東=右と仮定, %) | 94.8 |
| 同 (東=左と仮定, %) | 90.9 |
| 解析した15秒スロット数 | 21 |

| 遮蔽なし衛星数 | 秒数 | GWロス % | アンテナロス % |
|---|---|---|---|
| 6+ | 312 | 0.0 | 0.16 |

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

- [`conditions_1s.csv`](conditions_1s.csv) (54 kB)
- [`conditions_slot.csv`](conditions_slot.csv) (4 kB)
- [`dish_history.csv`](dish_history.csv) (112 kB)
- [`dish_history_stats.json`](dish_history_stats.json) (4 kB)
- [`dish_status.csv`](dish_status.csv) (61 kB)
- [`events.csv`](events.csv) (7 kB)
- [`lidar_cloud.ply`](lidar_cloud.ply) (1376 kB)
- [`lidar_env.json`](lidar_env.json) (3 kB)
- [`lidar_frames.npz`](lidar_frames.npz) (21 kB)
- [`lidar_scan_meta.json`](lidar_scan_meta.json) (0 kB)
- [`lidar_scan_status.csv`](lidar_scan_status.csv) (7 kB)
- [`lidar_sky.csv`](lidar_sky.csv) (214 kB)
- [`lidar_sky.png`](lidar_sky.png) (236 kB)
- [`metadata.json`](metadata.json) (5 kB)
- [`obstruction_map.csv`](obstruction_map.csv) (103 kB)
- [`obstruction_map.png`](obstruction_map.png) (2 kB)
- [`obstruction_map_meta.json`](obstruction_map_meta.json) (0 kB)
- [`ping.csv`](ping.csv) (285 kB)
- [`satellites.csv`](satellites.csv) (32 kB)
- [`starlink_tle_used.tle`](starlink_tle_used.tle) (100 kB)
- [`summary.json`](summary.json) (10 kB)
- [`tests_image.csv`](tests_image.csv) (3 kB)
- [`tests_throughput.csv`](tests_throughput.csv) (1 kB)
- [`tests_web_latency.csv`](tests_web_latency.csv) (2 kB)
- [`throughput_timeline.csv`](throughput_timeline.csv) (42 kB)
- [`wifi.csv`](wifi.csv) (8 kB)

各列の意味は [docs/DATA_DICTIONARY.md](../../../docs/DATA_DICTIONARY.md) を参照。
