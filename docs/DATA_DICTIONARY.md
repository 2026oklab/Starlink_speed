# データ定義（記録される変数）

時刻はすべて `unix`（UNIX秒, UTC基準）と `time_local`（日本時間 ISO8601）で記録。CSV は UTF-8（BOM付き）で Excel でそのまま開けます。空欄は「取得できなかった/該当なし」。

## 試行フォルダ `results/trials/<YYYYMMDD_HHMMSS>_<地点ID>/`

| ファイル | 内容 | 粒度 |
|---|---|---|
| `metadata.json` | 入力したメタデータ、PC/OS、NTP時計ずれ、アンテナ機種・ファームウェア、計測計画、開始/終了時刻 | 1試行1つ |
| `events.csv` | 各テスト段階（phase）の開始・終了時刻 | 段階ごと |
| `ping.csv` | 遅延プローブの全結果 | 0.2〜1 秒毎 |
| `dish_status.csv` | アンテナの状態（gRPC `get_status`） | 1 秒毎 |
| `dish_history.csv` | アンテナ内部の1秒履歴（計測PCの取りこぼしを補完。試行前の最大15分も含む） | 1 秒毎 |
| `dish_history_stats.json` | アンテナが計算した試行期間の統計（ロス、遅延十分位、負荷別遅延、使用量、電力） | 1試行 |
| `obstruction_map.csv/.png`, `obstruction_map_meta.json` | アンテナが学習した障害物マップ | 1試行 |
| `wifi.csv` | PC の Wi-Fi 状態（Windows のみ） | 5 秒毎 |
| `tests_throughput.csv` | 速度試験 | 1テスト1行 |
| `throughput_timeline.csv` | 速度試験中の累積バイト数と瞬間速度 | 0.25 秒毎 |
| `tests_image.csv` | 写真サイズ別の転送時間 | 1回1行 |
| `tests_web_latency.csv` | HTTPS 接続時間の内訳 | 1回1行 |
| `tests_openai.csv` | OpenAI 画像解析の往復時間（任意） | 1回1行 |
| `tests_ookla.csv` | Ookla Speedtest の結果（任意） | 1回1行 |
| `sky_<写真名>.json`, `sky_<写真名>_overlay.png` | 全天写真からの開空率推定と判定画像 | 写真ごと |
| `lidar_scan_status.csv` | 計測前スキャン中の LiDAR の受信状態・IMU の傾き・直近5秒の遮蔽率（列は下記 `lidar_status.csv` と同じ） | 1 秒毎 |
| `lidar_scan_meta.json` | 計測前スキャンの地点ID・時刻・その時のアンテナの方位/仰角と位置 | 1スキャン |
| `lidar_status.csv` | 同上を計測中にも記録した場合のみ（`--lidar-live`） | 1 秒毎 |
| `lidar_env.json` | LiDAR による周辺環境の集計（開空率、アンテナ面の角度、方位別の障害物の高さ・距離 など） | 1試行 |
| `lidar_frames.npz` | 全天グリッドの「毎秒どのセルに物があったか」（衛星との照合・再計算用。計測前スキャンの場合はスキャン中の各秒） | 1 秒毎 |
| `lidar_sky.csv`, `lidar_sky.png` | 全天グリッドのセルごとの占有率と、その図 | 1試行 |
| `lidar_cloud.ply` | 周辺の点群（10 cm ボクセル、CloudCompare 等で表示可） | 1試行 |
| `starlink_tle_used.tle` | 試行中に上空にいた Starlink 衛星の軌道要素（再計算用） | 1試行 |
| `satellites.csv` | 毎秒の衛星数（上空・使える・遮蔽なし） | 1 秒毎 |
| `conditions_1s.csv` | 通信・アンテナ・LiDAR・衛星を秒単位で横に並べた表 | 1 秒毎 |
| `conditions_slot.csv` | 上の表を Starlink の 15 秒スロットごとに集計 | 15 秒毎 |
| `summary.json` | 解析結果（下記の集計指標すべて） | 1試行 |
| `report.md`, `figures/*.png` | 人が読むレポートと図 | 1試行 |

### 全ファイル共通
| 列 | 意味 |
|---|---|
| `phase` | そのサンプルを取った時に実行中だったテスト段階（`idle_before`, `download_multi_r0`, `image_up_3.0MB_1` など）。**負荷時/無負荷時の比較に使う** |
| `ho_phase_s` | 直近の Starlink 15秒境界（毎分 12, 27, 42, 57 秒）からの経過秒（0〜15）。衛星切替の影響の解析に使う |

### `ping.csv`
| 列 | 意味 |
|---|---|
| `label` | `dish_local`=アンテナ本体 192.168.100.1（**PC〜アンテナ間 Wi-Fi の遅延**）、`starlink_gw`=100.64.0.1（Starlink網の最初のゲートウェイ ≒ **衛星区間を含む遅延**）、`cloudflare`=1.1.1.1、`google_dns`=8.8.8.8（インターネットまで）、`cloudflare_tcp`=1.1.1.1:443 への TCP 接続時間（ICMP が遮断される環境の保険） |
| `method` | `icmp`（Windows の IcmpSendEcho API、管理者権限不要）/ `tcp` |
| `ok`, `rtt_ms`, `status` | 応答の有無（1/0）、往復時間 ms、失敗理由（`timeout` 等）。タイムアウト 1 秒 |

### `dish_status.csv`（Starlink gRPC）
| 列 | 意味 |
|---|---|
| `state` | `CONNECTED` 以外は通信断の理由（`OBSTRUCTED`, `SEARCHING`, `NO_SATS` 等） |
| `pop_ping_latency_ms` | アンテナ→Starlink PoP の往復遅延（アンテナ自身が測定） |
| `pop_ping_drop_rate` | アンテナ→PoP の ping ロス率（0〜1） |
| `downlink_throughput_bps` / `uplink_throughput_bps` | その時点の実使用量（最大能力ではない） |
| `fraction_obstructed` | アンテナが判定した **遮蔽されている割合**（0〜1）。障害物マップに基づく累積値。**地点移動後はマップをリセットしないと前の地点の値が混ざる** |
| `currently_obstructed` | 今この瞬間に遮蔽されていると判定しているか |
| `obstruction_duration` / `obstruction_interval` | 長時間遮蔽の平均継続秒数 / 平均発生間隔秒 |
| `valid_s` | 障害物判定に使ったデータ量の目安 |
| `seconds_to_first_nonempty_slot` | 次に衛星が割り当てられるまでの秒数 |
| `is_snr_above_noise_floor` | 信号対雑音比が最低限（約3 dB）を超えているか |
| `direction_azimuth` / `direction_elevation` | アンテナ面が向いている方位・仰角（度） |
| `gps_ready`, `gps_sats` | GPS 測位状態と衛星数 |
| `alerts`, `active_alerts` | 警告ビット / 有効な警告名（`thermal_throttle`, `is_heating`, `power_supply_thermal_throttle` 等） |

### `dish_history.csv`
`pop_ping_latency_ms`, `pop_ping_drop_rate`, `downlink_throughput_bps`, `uplink_throughput_bps`, `power_w`（消費電力 W）。`counter` はアンテナ起動からの通し番号。`pop_ping_drop_rate = 1` の秒を **完全断** として数える。

### 障害物マップ `obstruction_map.*`
123×123 程度の格子。値 −1 = データなし、0〜1 = その方向の信号品質（1 = 遮蔽なし）。PNG は 白=遮蔽なし、赤=遮蔽、灰=データなし。`dish_open_ratio` = (値≥1 のセル数)/(データのあるセル数)。マップは衛星が通過するにつれて埋まるので **短時間では疎** になる点に注意。座標系等は `obstruction_map_meta.json`。

### `tests_throughput.csv`
| 列 | 意味 |
|---|---|
| `kind` | `download_multi`（4本並列）/ `download_single`（1本）/ `upload_multi` / `upload_single` |
| `mbps` | 全期間の平均速度 |
| `mbps_steady` | 最初の1秒（TCPの立ち上がり）を除いた平均速度。**集計ではこちらを使用** |
| `mbps_min_1s` / `mbps_max_1s` | 1秒窓での最低/最高速度（瞬断・15秒切替による落ち込みの指標） |
| `ttfb_ms` | 最初の1バイトが届くまで（下りのみ） |
| `server` | Cloudflare のデータセンター（例 `NRT`=東京, `KIX`=大阪） |

### `tests_image.csv`
| 列 | 意味 |
|---|---|
| `kind` | `image_upload` / `image_download`（ランダムデータ = JPEG 相当の非圧縮性）/ `image_upload_real`（`sample_images/` の実写真） |
| `size_bytes` | 送受信サイズ |
| `duration_s` | **新規接続（DNS + TCP + TLS）から完了までの時間**。アプリが写真を1枚送るときの体感に相当 |
| `success` | 完了したか |

写真サイズの目安: スマホ写真(12MP JPEG) 2〜5 MB、HEIC 1.5〜3 MB、48MP 写真 10 MB 以上。ChatGPT アプリ等は送信前に縮小することが多く、その場合 0.2〜0.5 MB 程度。

### `tests_web_latency.csv`
`dns_ms`（名前解決）、`tcp_ms`（TCP 接続）、`tls_ms`（TLS 暗号化の握手）、`ttfb_ms`（要求→最初の応答）、`total_ms`（合計）。チャットの1往復など小さな通信は、この固定費が体感速度をほぼ決める。

### `tests_openai.csv`（任意）
`request_bytes`（画像を base64 にした送信量）、`headers_ms`（送信完了〜応答ヘッダ）、`ttft_ms`（**最初の文字が返ってくるまで**）、`duration_s`（回答完了まで）、`prompt_tokens`/`completion_tokens`、`output_text`（回答の冒頭）。

### `tests_ookla.csv`（任意）
Ookla Speedtest CLI の下り/上り Mbps、ping、ジッタ、負荷時遅延（IQM）、パケットロス、サーバ、結果URL。

### `wifi.csv`（Windows）
`signal_pct`（信号強度 %）、`rx_mbps`/`tx_mbps`（リンク速度）、`band`、`channel`、`radio_type`。Wi-Fi が細いとそこがボトルネックになるため、衛星側の問題と切り分けるのに使う。

### 座標と角度（LiDAR・衛星共通）
- **方位** は真北 = 0°・時計回り、**仰角** は水平 = 0°・天頂 = 90°。図は北が上・東が右・中心が天頂。
- LiDAR の点は IMU の重力方向で水平に補正し、全天の方向に変換。原点は、面中央設置（`mount: dish_center`, 既定）では LiDAR＝アンテナ面中央、横置き（`beside`）では点群から検出したアンテナ面の中心。アンテナ・ケーブル等を除くため原点から 0.3 m 以内（`self_exclude_radius_m`）の点は無視。
- 面中央設置では **LiDAR の上向きの軸＝アンテナの指向** とみなし、アンテナの傾き・指向仰角は IMU から求める（`dish_method = lidar_on_dish_imu`）。横置きでは点群の平面当てはめ（`plane_fit`）。
- LiDAR が傾いていると、LiDAR 自身の視野（L2 は LiDAR 座標で仰角 −5° 以上と仮定, `fov_min_el_deg`）から外れる空ができる。その方向は「未観測」として開空率の計算から除外し、衛星も遮蔽なし・ありのどちらにも数えない。
- 全天グリッドは仰角 2° ごとの帯を、ほぼ同じ立体角になるよう方位方向に分割（約 5,600 セル）。
- **占有率** = そのセルに LiDAR の反射があった秒数 / 記録秒数。`occupied_threshold`（既定 0.25）以上を「遮蔽」、0.02〜0.25 を「部分的な遮蔽」（枝葉・ネット等）とする。人や車が一時的に通っただけのセルは低い値になる。
- **アンテナ視野**: アンテナ指向（アンテナが報告する方位・仰角。なければ LiDAR で測ったアンテナ面の法線）から `dish_fov_half_deg`（既定 55°）以内、かつ仰角 25° 以上。
- **LiDAR の方位**（`lidar_heading_deg`, LiDAR の x 軸を上から見た真方位）は、メタデータの入力値、または「LiDAR で測ったアンテナ指向の向き（面中央設置では LiDAR 軸の傾く向き）」と「アンテナが報告する方位」の差から求める。

### `lidar_status.csv`
| 列 | 意味 |
|---|---|
| `packets`, `points`, `seq_gaps` | その1秒に受信したパケット数・点数・欠落パケット数 |
| `imu_samples`, `tilt_deg`, `roll_deg`, `pitch_deg` | IMU の件数と LiDAR 本体の傾き（重力方向から） |
| `acc_std_ms2`, `gyro_max_dps` | 加速度のばらつき・最大角速度（風・振動の指標） |
| `blocked25_win_pct` | 直近 5 秒の間に反射があった、仰角 25° 以上の空の割合 %（人や車などの一時的な遮蔽も含む） |
| `blocked_fov_win_pct` | 同じくアンテナ視野内の割合 % |
| `dirty_index`, `apd_temp_c` | LiDAR の窓の汚れ指標・受光素子温度（L2/L1 が報告する値） |

### `lidar_env.json`
| キー | 意味 |
|---|---|
| `lidar_open_sky_pct` | 開空率（仰角 0° 以上、立体角で重み付け）% |
| `lidar_open_ratio_pct` | 開空率（魚眼写真の面積比と同じ定義）%。`sky_open_ratio_pct`（写真）と比較できる |
| `lidar_open_above_25deg_pct`, `lidar_open_above_40deg_pct` | 仰角 25° / 40° 以上の開空率 % |
| `lidar_open_fov_pct` | **アンテナ視野内の開空率 %**（アンテナが実際に使う空の範囲） |
| `lidar_porous_above_25deg_pct` | 部分的な遮蔽の割合 % |
| `lidar_unobserved_sky_pct`, `lidar_unobserved_above_25deg_pct`, `lidar_unobserved_fov_pct` | LiDAR の視野外で見えなかった空の割合 %（全天 / 仰角25°以上 / アンテナ視野内） |
| `mount`, `dish_method` | 設置方式（`dish_center` / `beside`）と、アンテナ角度の求め方 |
| `captured`, `scan_dir`, `scan_start_local`, `scan_dish_azimuth`, `scan_dish_elevation` | 計測前スキャンから取り込んだか（`pre_trial_scan`）、スキャンのフォルダ・時刻・その時のアンテナの向き |
| `by_elevation`, `by_sector_above_25deg` | 仰角帯別 / 方位 8 区分別の開空率 %（方位不明時は LiDAR 座標の角度 `phi0`〜`phi315`） |
| `horizon_profile_deg` | 方位 10° ごとの「遮蔽がある最大仰角」（北から時計回り 36 個） |
| `nearest_obstacle_m` | 方位 8 区分ごとの、仰角 10° 以上にある最も近い障害物までの水平距離 m |
| `dish_found`, `dish_tilt_deg` | アンテナ面を検出できたか、アンテナ面の傾き（水平 = 0°） |
| `dish_boresight_el_deg`, `dish_boresight_az_deg` | LiDAR で測ったアンテナの指向（面の法線）の仰角・方位 |
| `dish_el_lidar_minus_reported_deg` | LiDAR で測った指向仰角 − アンテナが報告する仰角 |
| `dish_center_lidar_xyz_m`, `dish_extent_m`, `dish_plane_rms_mm` | アンテナ面の中心（LiDAR 座標）、大きさ（長辺・短辺）、平面からのばらつき（後ろ2つは横置きのみ） |
| `heading_deg`, `heading_source` | LiDAR x 軸を上から見た真方位と、その決め方（`metadata` / `dish_axis_vs_reported_azimuth`（面中央設置）/ `dish_plate_vs_reported_azimuth`（横置き）/ 不明） |
| `lidar_tilt_deg`, `lidar_up_source` | LiDAR 本体の傾きと、水平補正の根拠（`imu` 等） |
| `max_range_seen_m` | 観測された最大距離 m。**これより遠い障害物（暗い面では 30 m 程度）は空として扱われる** |

### `satellites.csv`
衛星の位置は CelesTrak の Starlink 軌道要素（TLE）を SGP4 で計算（`sgp4` が無い場合は簡易計算 `j2_fallback`、誤差 1〜2°）。高度 330〜620 km の衛星のみ。

| 列 | 意味 |
|---|---|
| `n_up` | 地平線より上の衛星数 |
| `n_vis` | 仰角 `min_elevation_deg`（既定 25°）以上の衛星数 |
| `n_fov` | そのうちアンテナ視野内（＝**使える衛星**）の数 |
| `n_fov_clear` / `n_fov_blocked` | 使える衛星のうち、LiDAR の静的な遮蔽マスクで遮蔽されていない / されている数 |
| `n_fov_unobserved` | 使える衛星のうち、LiDAR の視野外（未観測）の方向にいる数 |
| `n_fov_clear_dyn` | さらにその時刻 ±2 秒の LiDAR フレームでも遮蔽がない数（人・車などの一時的な遮蔽を考慮） |
| `n_fov_clear_map` / `n_fov_blocked_map` | アンテナ自身の障害物マップで判定した場合の数（データのない方向は数えない） |
| `frac_fov_clear` | `n_fov_clear / (n_fov_clear + n_fov_blocked)`（未観測を除く） |
| `best_clear_el_deg` | 遮蔽されていない使える衛星の最大仰角 |
| `mean_off_boresight_deg` | 使える衛星のアンテナ指向からの平均角度 |
| `slot` | Starlink 15 秒スロットの通し番号（(unix − 12) / 15 の整数部） |

Starlink はどの衛星が実際に割り当てられたかを公開していないため、これらは「割り当て可能な衛星がどれだけあったか」の指標です。

### `conditions_1s.csv` / `conditions_slot.csv`
秒単位の表は `ping.csv`（ゲートウェイの送信数・ロス数・RTT 中央値）、`dish_history.csv`（ロス率・PoP 遅延・通信量）、`dish_status.csv`（遮蔽判定・状態）、`throughput_timeline.csv`（速度試験中の速度）、`satellites.csv`、`lidar_status.csv` を UNIX 秒で結合したもの。スロット表はそれを 15 秒ごとに集計（10 秒未満のスロットは除外）し、`loaded`（速度試験などの負荷中か）、`gw_loss_pct`、`dish_drop_mean_pct`、`dish_outage_s`、`tput_down_median_mbps`、`n_fov_clear_mean/min`、`frac_fov_clear_mean`、`lidar_blocked_fov_mean_pct` などを持つ。全試行分は `results/slots_all.csv` にまとまる（地点をまたいだ回帰分析用）。

## 集計指標（`summary.json` / `results/summary.csv`）

| 列 | 意味 |
|---|---|
| `sky_open_ratio_pct` | 開空率（手入力 or 全天写真から）% |
| `dish_fraction_obstructed` | アンテナ判定の遮蔽率（試行終了時点） |
| `dish_open_ratio_map` | 障害物マップの開空比 |
| `dish_currently_obstructed_pct` | 試行中「遮蔽中」と判定されていた時間の割合 % |
| `dish_outage_s`, `dish_outage_per10min_s` | 完全断（1秒単位で100%ロス）の秒数 / 10分あたりに換算 |
| `dish_drop_mean_pct` | アンテナ→PoP のロス率平均 % |
| `download_multi_mbps` / `upload_multi_mbps` | 回線容量（4本並列, 各ラウンド平均） |
| `download_single_mbps` / `upload_single_mbps` | アプリ1接続あたりの速度 |
| `*_dip_mbps` | 速度試験中の1秒窓での最低速度 |
| `image_up_1MB_s`, `image_up_3MB_s` | 写真 1 MB / 3 MB の送信時間（中央値） |
| `photos10_3MB_s` | 3 MB 写真10枚を順に送る目安（= 3MB送信時間×10） |
| `image_success_pct` | 写真転送テストの成功率 |
| `gw_rtt_median_ms`, `gw_rtt_p95_ms` | Starlink ゲートウェイまでの遅延 中央値 / 95パーセンタイル |
| `gw_rtt_idle_median_ms` / `gw_rtt_loaded_median_ms` | 無負荷時 / 通信中（負荷時）の遅延中央値。差が大きいほどバッファ詰まり（bufferbloat） |
| `gw_loss_pct`, `gw_longest_loss_burst_s` | パケットロス率 %, 最長連続ロス秒数 |
| `gw_jitter_ms` | 連続する遅延の差の平均 |
| `inet_rtt_median_ms` | インターネット（1.1.1.1）までの遅延 |
| `wifi_hop_rtt_median_ms` | PC〜アンテナ（Wi-Fi 区間）の遅延 |
| `handover_spike_ms` | 15秒境界直後2秒の遅延中央値 − 全体中央値 |
| `handover_loss_first2s_pct` / `handover_loss_rest_pct` | 境界直後2秒 / それ以外 のロス率 |
| `openai_ttft_ms`, `openai_total_s` | OpenAI 画像解析の初回応答 / 全体時間（中央値） |
| `openai_https_setup_ms` | api.openai.com への接続確立にかかる時間 |
| `lidar_*` | `lidar_env.json` の主要値（`lidar_open_fov_pct`, `lidar_open_above_25deg_pct`, `lidar_dish_el_deg` 等）と、`lidar_blocked25_dyn_median_pct`（5 秒窓の遮蔽率の中央値）、`lidar_tilt_change_deg`（計測中の LiDAR の傾き変化） |
| `dish_azimuth`, `dish_elevation` | アンテナが報告する指向の方位・仰角（試行終了時） |
| `lidar_capture` | LiDAR の記録方法（`pre_trial_scan` = 計測前にスキャンして LiDAR を外した / `live` = 計測中も載せていた） |
| `lidar_scan_to_trial_min` | スキャン終了から計測開始までの分 |
| `lidar_scan_dish_moved_deg` | スキャン時と計測時のアンテナ向き（方位・仰角）の差 °。3° を超えるとレポートに注意が出る |
| `sat_n_vis_mean`, `sat_n_fov_mean` | 仰角 25° 以上 / アンテナ視野内の衛星数の平均 |
| `sat_n_fov_clear_mean`, `sat_frac_fov_clear_mean` | **遮蔽されていない使える衛星** の数・割合の平均 |
| `sat_zero_clear_pct` | 遮蔽されていない使える衛星が 0 機だった時間の割合 % |
| `sat_tle_age_days`, `sat_propagator`, `sat_boresight_source` | 軌道要素の古さ、軌道計算方法、アンテナ指向の出典 |
| `cond_loss_clear_le1_pct` / `cond_loss_clear_ge2_pct` | 遮蔽なし衛星が 1 機以下 / 2 機以上だった秒のゲートウェイロス率 % |
| `cond_by_clear_sats` | 遮蔽なし衛星数（0,1,2,3,4-5,6+）別の秒数・ロス率・アンテナロス率（summary.json のみ） |
| `cond_rho_slot_*` | 15 秒スロット単位の Spearman 順位相関（`fracclear_loss`: 遮蔽なし割合とロス、`nclear_dishdrop`: 遮蔽なし衛星数とアンテナロス、`nclear_down`: 同と下り速度、`lidardyn_loss`: LiDAR 動的遮蔽とロス）。スロット数が 6 未満なら空欄 |
| `sat_lidar_vs_dishmap_agree_east_right_pct` / `_east_left_pct` | 衛星軌跡上で LiDAR とアンテナ障害物マップの遮蔽判定が一致した割合。高い方がマップの東西の向きとして正しい（`config` の `dish_map.east_right` を合わせる） |
| `verdict` | 相棒君の運用判定（下記） |

## 相棒君 運用判定（暫定基準）
写真を送って ChatGPT に判断してもらう使い方を想定した **暫定** の目安です。基準は `starlink_bench/analyze.py` の `VERDICT_RULES` で変更でき、変更後 `analyze.bat` で全試行に再適用されます。

| 判定 | 3MB写真送信 | ロス率 | 完全断(10分あたり) | 遅延 p95 |
|---|---|---|---|---|
| A 快適 | ≤ 3 秒 | ≤ 1 % | ≤ 2 秒 | ≤ 150 ms |
| B 実用可 | ≤ 10 秒 | ≤ 5 % | ≤ 30 秒 | ≤ 400 ms |
| C 制約あり | ≤ 30 秒 | ≤ 20 % | ≤ 120 秒 | ≤ 2000 ms |
| D 困難 | それ以外 | | | |

すべての条件を満たした最上位の判定になります。
