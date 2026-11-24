# Starlink_speed — Starlink の開空率と通信性能の関係を測る

JACIC 研究助成「スマホ上の ChatGPT を中心とした **災害調査支援相棒君**」を、Starlink 経由で現場運用できるかを確かめるための計測ツールと結果置き場です。

- **何を測るか**: 空の開け具合（開空率）を変えたときの、上り/下り速度・遅延・パケットロス・通信断・**写真1枚を送るのにかかる時間**・ChatGPT(OpenAI API) の応答時間など
- **周辺環境（任意, LiDAR）**: Unitree L2 / L1 をつなぐと、アンテナ周りの遮蔽物・アンテナ面の角度・方位別の開空率を自動で記録し、**その時刻に上空にいた Starlink 衛星の位置**と照らし合わせて「遮蔽されていない使える衛星の数」と通信状態の関係を秒単位・15秒スロット単位で定量化します
- **どこで測るか**: Windows 10/11 のノート PC（Starlink の Wi-Fi に接続）
- **リポジトリ**: https://github.com/2026oklab/Starlink_speed （研究室オーガナイゼーション。書き込みにはメンバー権限が必要）
- **結果はどこに**: [`results/README.md`](results/README.md)（一覧と散布図）と `results/trials/<試行ID>/report.md`（試行ごとのレポート）。GitHub 上でそのまま閲覧できます。

> 当日の手順は **[docs/EXPERIMENT_PROTOCOL.md](docs/EXPERIMENT_PROTOCOL.md)**、記録される全変数の意味は **[docs/DATA_DICTIONARY.md](docs/DATA_DICTIONARY.md)**、背景と考え方は **[docs/BACKGROUND.md](docs/BACKGROUND.md)** を参照してください。

---

## クイックスタート (Windows)

### 0. 事前にインストールするもの（インターネットにつながる場所で）
1. **Python 3.12**（https://www.python.org/downloads/ ）— インストール時に「Add python.exe to PATH」にチェック
2. **Git for Windows**（https://git-scm.com/download/win ）
3. このリポジトリを取得
   ```bash
   git clone https://github.com/2026oklab/Starlink_speed.git
   ```
4. フォルダ内の **`setup_windows.bat`** をダブルクリック（必要なパッケージを `.venv` に入れます）
5. （任意）Ookla Speedtest CLI の `speedtest.exe` を `tools\` に置く → [tools/README.md](tools/README.md)
6. （任意）OpenAI の応答時間も測るなら、環境変数 `OPENAI_API_KEY` を設定（下記）
7. （任意）LiDAR を使うなら下記「LiDAR の準備」

### 1. 現場で
| 手順 | 操作 |
|---|---|
| ① 接続確認 | PC を Starlink の Wi-Fi につなぎ **`check.bat`** を実行。`Starlink gRPC` と `ping starlink_gw` が OK ならOK（LiDAR を使う場合は `LiDAR` と `Starlink 衛星軌道 TLE` も OK に） |
| ② 計測 | 地点ごとの手順書に従う: **[LiDAR あり](docs/PROCEDURE_WITH_LIDAR.md)**（`lidar_scan.bat` で空をスキャン → LiDAR を外す → `run_trial.bat`）/ **[LiDAR なし](docs/PROCEDURE_WITHOUT_LIDAR.md)**（`run_trial.bat` のみ）。`run_trial.bat` は地点ID・開空率・天候などを聞かれるので入力 → 約7分で自動終了（短縮版は `run_quick.bat` 約3分） |
| ③ 開空率（写真） | 魚眼で撮った全天写真を **`sky_photo.bat`** にドラッグ＆ドロップ（試行への反映方法は下記） |
| ④ 共有 | **`push_results.bat`** を実行（集計し直して GitHub に push） |

計測中に `Ctrl+C` で中断しても、そこまでのデータは保存されレポートも作られます。

### 開空率を試行に反映する
```bash
.venv\Scripts\python -m starlink_bench sky 写真.jpg --trial results\trials\<試行ID>
```
`metadata.json` の `sky_open_ratio_pct` が空なら自動で書き込まれます（`--set` で上書き）。手で測った値を後から入れる場合は `results\trials\<試行ID>\metadata.json` の `"sky_open_ratio_pct"` を編集して `analyze.bat` を実行してください。

### LiDAR の準備（任意）
| 機種 | 接続 | PC 側の設定 |
|---|---|---|
| **Unitree L2** | LAN ケーブル（UDP） | 有線 LAN アダプタの IPv4 を **固定 `192.168.1.2` / `255.255.255.0`**（L2 の既定の送信先）。Windows ファイアウォールで Python の受信（UDP 6201）を許可 |
| **Unitree L1** | USB（シリアル 2 Mbps） | CP210x ドライバ。ポートは自動検出（だめなら `config/local.json` で `{"lidar": {"l1": {"port": "COM5"}}}`） |

- 使い方: 速度計測の **前に** LiDAR を **アンテナ面の中央** に載せ（底面をアンテナ面にぴったり付けて固定）、`lidar_scan.bat` で 60 秒スキャンし、**LiDAR を外してから** `run_trial.bat` で計測します。同じ地点IDのスキャン（3 時間以内）が試行に自動で取り込まれます。LiDAR の上向きの軸＝アンテナの向きなので、**アンテナの角度は LiDAR の IMU で測られます**。手順の詳細は [docs/PROCEDURE_WITH_LIDAR.md](docs/PROCEDURE_WITH_LIDAR.md)。
- 方位: アンテナが報告する方位（Starlink の gRPC）と LiDAR の傾きの向きから **自動で決まる** ので、通常は入力不要です（開始時の質問「LiDAR 前方の方位」は空欄で Enter）。アンテナがほぼ真上を向いている（傾き 5° 未満）か方位を報告しない場合だけ、LiDAR の x 軸（Unitree の取扱説明書の座標系図で確認）を上から見た真方位をコンパスで測って入力します。
- 計測時には LiDAR を外しているので、LiDAR が通信性能に影響することはありません。スキャン後にアンテナが動くと記録がずれるため、脚の位置に印を付けて外してください（レポートの「スキャン時と計測時のアンテナ向きの差」で確認できます）。LiDAR を載せたまま計測中も記録したい場合は `run_trial.bat --lidar-live`。
- LiDAR をアンテナの横に置く方式（`config/local.json` で `{"lidar": {"mount": "beside"}}`）も使えます。その場合は横 0.6〜1.0 m・アンテナ面より 0.3〜0.5 m 低い位置に置き、アンテナ面を点群から検出します。
- `lidar_scan.bat` は最初に受信状態と傾きを 5 秒表示してから、地点IDを聞いてスキャンします（保存先 `results\lidar_scans\<日時>_<地点ID>`、git 管理外。試行に取り込まれたものは試行フォルダにコピーされます）。
- 点群ファイル（ROS の bag から書き出した `.pcd` など）から作ることもできます: `python -m starlink_bench lidar import cloud.pcd --trial results\trials\<試行ID> --heading-deg 30`

### OpenAI API キーの設定（任意）
コマンドプロンプトで一度だけ実行し、新しいウィンドウを開き直します（キーはリポジトリには保存されません）。
```bash
setx OPENAI_API_KEY "sk-..."
```
モデルは `config/default.json` の `openai.model`（既定 `gpt-4o-mini`）。相棒君で実際に使うモデルに合わせる場合は `config/local.json` を作って上書きしてください：
```json
{ "openai": { "model": "使うモデル名" } }
```

---

## 1回の試行で行うこと

| 段階 | 内容 | 主な出力 |
|---|---|---|
| 常時（バックグラウンド） | アンテナの状態を毎秒取得（gRPC: 遮蔽率・PoP遅延・ロス率・向き・警告など）＋アンテナ内部の1秒履歴 | `dish_status.csv`, `dish_history.csv` |
| 常時 | ping 5回/秒（Starlink ゲートウェイ 100.64.0.1、1.1.1.1）、1回/秒（アンテナ本体、8.8.8.8、TCP） | `ping.csv` |
| 常時 | Wi-Fi 信号強度・リンク速度（5秒毎） | `wifi.csv` |
| 1. 無負荷 60秒 | ベースラインの遅延・ロス | |
| 2. HTTPS 接続時間 | api.openai.com / chatgpt.com などへの DNS・TCP・TLS・初回応答の内訳 | `tests_web_latency.csv` |
| 3. 速度 ×2回 | 下り/上り それぞれ 4本並列（回線容量）と 1本（アプリ1接続の実力）各15秒 | `tests_throughput.csv`, `throughput_timeline.csv` |
| 4. 写真転送 | 0.3 / 1 / 3 / 6 MB を各3回、毎回新しい HTTPS 接続で送信・受信 | `tests_image.csv` |
| 5. 実写真（任意） | `sample_images/` の写真を送信 | `tests_image.csv` |
| 6. OpenAI（任意） | 写真を1024pxに縮小して画像解析を依頼、初回応答(TTFT)と全体時間 | `tests_openai.csv` |
| 7. Ookla（任意） | 一般的な speedtest の値（比較用） | `tests_ookla.csv` |
| 8. 無負荷 60秒 | | |
| 計測前（LiDAR あり） | `lidar_scan.bat`: LiDAR をアンテナ面中央に載せて 60 秒。最初の約8秒で水平（IMU）とアンテナの角度を求め、以後は毎秒「どの方向に物があるか」を全天グリッドで記録。その後 LiDAR を外し、試行の開始時に同じ地点IDのスキャンを取り込む | `lidar_frames.npz`, `lidar_scan_status.csv`, `lidar_scan_meta.json` |
| 終了時 | アンテナの障害物マップ（画像・CSV）、履歴統計、位置情報、集計・図・レポート | `obstruction_map.*`, `summary.json`, `report.md`, `figures/` |
| 取り込んだスキャンから（LiDAR あり） | 開空率（全天・仰角25°以上・アンテナ視野内・方位別）、アンテナ面の傾きと向き、方位別の障害物の高さ・距離、点群 | `lidar_env.json`, `lidar_sky.*`, `lidar_cloud.ply` |
| 解析時 | Starlink 衛星の軌道（TLE）から毎秒の衛星位置を計算し、LiDAR の遮蔽・アンテナ視野と照合して通信状態と突き合わせ | `satellites.csv`, `conditions_1s.csv`, `conditions_slot.csv` |

データ使用量の目安: 標準 約1 GB/試行、短縮版 約0.3 GB/試行（回線速度による）。

## リポジトリ構成
```
README.md                 このファイル
docs/                     実験手順・変数定義・背景
config/default.json       計測設定（変更は config/local.json に）
starlink_bench/           計測・解析プログラム (Python)
  run_trial.py            試行の実行
  dish.py                 Starlink アンテナ gRPC
  ping.py                 遅延計測 (Windows は管理者権限不要)
  throughput.py           速度・写真転送
  netinfo.py              HTTPS内訳, Wi-Fi, NTP
  apps.py                 OpenAI / Ookla
  analyze.py              レポート・集計・図
  sky.py                  全天写真から開空率
  lidar.py                LiDAR (Unitree L2/L1) の受信と周辺環境の記録
  satellites.py           Starlink 衛星の位置計算 (TLE + SGP4)
  conditions.py           衛星・LiDAR・通信の秒/15秒単位の突き合わせ
results/
  README.md               全試行の一覧と散布図（自動生成）
  summary.csv             全試行の集計表（自動生成, Excel可）
  slots_all.csv           全試行の15秒スロット表（衛星数とロス等, 自動生成）
  trials/<試行ID>/        試行ごとの生データとレポート
*.bat                     Windows 用ワンクリック実行
tests/                    ネットなしで動作確認するための模擬サーバ・模擬 LiDAR
cache/tle/                衛星軌道のダウンロードキャッシュ（git 管理外）
```

## ほかの人が結果を見るには
GitHub のこのリポジトリで [`results/README.md`](results/README.md) を開くと、全試行の表と「開空率 vs 速度・ロス・写真送信時間」の散布図が見られます。各試行のリンクから詳細レポートと生データ（CSV）に飛べます。`results/summary.csv` は Excel でそのまま開けます。

## コマンド一覧（上級者向け）
```bash
.venv\Scripts\python -m starlink_bench check
.venv\Scripts\python -m starlink_bench run [--quick] [--site-id A01 --sky-open-ratio-pct 80 ...] [--no-prompt] [--repeat-last]
.venv\Scripts\python -m starlink_bench analyze [--all] [--trial results\trials\<ID>]
.venv\Scripts\python -m starlink_bench sky photo.jpg [--trial ...] [--north-deg 0] [--threshold 120] [--fov 180]
.venv\Scripts\python -m starlink_bench map [--reset]
.venv\Scripts\python -m starlink_bench lidar check | scan [--site-id A01] [--seconds 60] | import cloud.pcd [--trial ...] [--heading-deg 30]
.venv\Scripts\python -m starlink_bench sats [--fetch] [--trial results\trials\<ID>] [--reselect]
.venv\Scripts\python -m starlink_bench run [--no-lidar] [--lidar-scan results\lidar_scans\<フォルダ>] [--lidar-live]
```

ネットや Starlink がなくても動作確認できます（模擬サーバ）:
```bash
.venv\Scripts\python tests\mock_speed_server.py 8765
```
別ウィンドウで:
```bash
.venv\Scripts\python -m starlink_bench --config tests\mock_config.json run --no-prompt --site-id TEST
```
LiDAR も模擬できます（合成した建物・樹木・アンテナ面を L2 の UDP パケットで送信）:
```bash
.venv\Scripts\python tests\mock_lidar_l2.py
.venv\Scripts\python tests\test_lidar_sats.py      (デコーダ・アンテナ面検出・衛星計算の単体テスト)
```
（動作確認で作った `results\trials\*_TEST` フォルダは push 前に削除してください）
