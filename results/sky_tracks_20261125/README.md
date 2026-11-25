# 衛星の軌跡・LiDAR 障害物・速度試験の比較 (2026-11-25)

対象は各地点の有効な試行 3 つです: `20261125_113316_P364005`（再測定）、`20261125_115912_P2`、`20261125_124445_P3`（再測定）。
アンテナ視野は「アンテナ指向から 55° 以内、かつ仰角 25° 以上」としています（`config/default.json` の仮定値）。衛星位置は試行時に保存した TLE（`starlink_tle_used.tle`）から計算しました。

## 1. 天空図: 衛星の軌跡と LiDAR 障害物

全地点を並べた図:

![全地点](sky_tracks_all_sites.png)

地点ごとの図（左: 全軌道、右: 隠れている軌道だけ）:

- [P364005](sky_tracks_P364005.png)
- [P2](sky_tracks_P2.png)
- [P3](sky_tracks_P3.png)

線の色: 赤 = 視野内で LiDAR の障害物に隠れている部分、青 = 視野内で遮られていない部分、灰 = 視野外。
数値は [`sky_tracks_stats.csv`](sky_tracks_stats.csv) にあります。作図スクリプトは `plot_sky_tracks.py` です。

## 2. 衛星ごとの視野内滞在時間（測定時間内のみ）

![視野内滞在時間](fov_dwell_hist.png)

- 灰 = 視野内にいた秒数、青 = 障害物に隠れず連続して見えた最長の秒数
- 測定時間内（約 5 分）の秒数だけを数えています。1 パスは 2〜3 分なので、約 6 割のパスは測定の開始または終了で途中から・途中までしか数えられておらず、時間は短めに出ます（CSV の `cut_at_trial_start` / `cut_at_trial_end` 列）。
- 衛星・パスごとの値は [`fov_dwell_passes.csv`](fov_dwell_passes.csv)、地点ごとの集計は [`fov_dwell_summary.csv`](fov_dwell_summary.csv) にあります。作図スクリプトは `plot_fov_dwell.py` です。

## 3. 速度試験ごとの速度と衛星の見え方

![速度試験ごとの比較](speed_tests_vs_visibility.png)

> **注意: データ数が少なすぎるため、この比較は参考になりません。**
> 各図の点は 6 個（3 地点 × 2 周）だけで、地点も 3 つしかありません。図中の相関係数 r（最大 +0.85）にも統計的な意味はありません。速度と衛星の見え方の関係を論じるには、地点数・試行数を大幅に増やす必要があります。

この図・表からはっきり言えるのは次の事実だけです。

- P3 は遮蔽のない衛星が少なく（平均約 18 機、他の地点は 24〜29 機）、P3 で 2 回の通信断（上り単一 1 周目 11 秒で 0 Mbps、下り 4 並列 2 周目 5 秒）がありました。
- その 2 回とも、遮蔽のない衛星は最小でも 15 機以上いました。LiDAR で測った止まっている障害物の数だけでは、通信断を説明できません。

指標（すべて試験中の 15 秒間について）:

| 列 | 意味 |
|---|---|
| `clear_mean` / `clear_min` | 視野内で遮蔽されていない衛星の数（平均 / 最小） |
| `clear_whole` | 15 秒間ずっと遮蔽されずに見え続けた衛星の数 |
| `remain_best_s` / `remain_med_s` | 試験開始時に見えている衛星が、あと何秒続けて見えるか（最大 / 中央値）。測定終了時点で打ち切り |
| `outage_s` | アンテナの PoP ping ドロップ率が 100% だった秒数 |

表は [`speed_tests_vs_visibility.md`](speed_tests_vs_visibility.md)、CSV は [`speed_tests_vs_visibility.csv`](speed_tests_vs_visibility.csv) にあります。作成スクリプトは `compare_speed_tests.py` です。

## 再作成

リポジトリのルートで実行します（`sgp4` などの `requirements.txt` のパッケージが必要）。

```
python results/sky_tracks_20261125/plot_sky_tracks.py results results/sky_tracks_20261125 20261125_113316_P364005 20261125_115912_P2 20261125_124445_P3
python results/sky_tracks_20261125/plot_fov_dwell.py results results/sky_tracks_20261125 20261125_113316_P364005 20261125_115912_P2 20261125_124445_P3
python results/sky_tracks_20261125/compare_speed_tests.py results results/sky_tracks_20261125 20261125_113316_P364005 20261125_115912_P2 20261125_124445_P3
```
