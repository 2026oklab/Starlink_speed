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
