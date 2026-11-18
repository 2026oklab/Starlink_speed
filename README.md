# Starlink_speed — Starlink の開空率と通信性能の関係を測る

JACIC 研究助成「スマホ上の ChatGPT を中心とした **災害調査支援相棒君**」を、Starlink 経由で現場運用できるかを確かめるための計測ツールと結果置き場です。

- **何を測るか**: 空の開け具合（開空率）を変えたときの、上り/下り速度・遅延・パケットロス・通信断・**写真1枚を送るのにかかる時間**・ChatGPT(OpenAI API) の応答時間など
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

### 1. 現場で
| 手順 | 操作 |
|---|---|
| ① 接続確認 | PC を Starlink の Wi-Fi につなぎ **`check.bat`** を実行。`Starlink gRPC` と `ping starlink_gw` が OK ならOK |
| ② 計測 | **`run_trial.bat`** を実行 → 地点ID・開空率・天候などを聞かれるので入力 → 約7分で自動終了（短縮版は `run_quick.bat` 約3分） |
| ③ 開空率（写真） | 魚眼で撮った全天写真を **`sky_photo.bat`** にドラッグ＆ドロップ（試行への反映方法は下記） |
| ④ 共有 | **`push_results.bat`** を実行（集計し直して GitHub に push） |

計測中に `Ctrl+C` で中断しても、そこまでのデータは保存されレポートも作られます。

### 開空率を試行に反映する
```bash
.venv\Scripts\python -m starlink_bench sky 写真.jpg --trial results\trials\<試行ID>
```
`metadata.json` の `sky_open_ratio_pct` が空なら自動で書き込まれます（`--set` で上書き）。手で測った値を後から入れる場合は `results\trials\<試行ID>\metadata.json` の `"sky_open_ratio_pct"` を編集して `analyze.bat` を実行してください。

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
| 終了時 | アンテナの障害物マップ（画像・CSV）、履歴統計、位置情報、集計・図・レポート | `obstruction_map.*`, `summary.json`, `report.md`, `figures/` |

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
results/
  README.md               全試行の一覧と散布図（自動生成）
  summary.csv             全試行の集計表（自動生成, Excel可）
  trials/<試行ID>/        試行ごとの生データとレポート
*.bat                     Windows 用ワンクリック実行
tests/                    ネットなしで動作確認するための模擬サーバ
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
```

ネットや Starlink がなくても動作確認できます（模擬サーバ）:
```bash
.venv\Scripts\python tests\mock_speed_server.py 8765
```
別ウィンドウで:
```bash
.venv\Scripts\python -m starlink_bench --config tests\mock_config.json run --no-prompt --site-id TEST
```
（動作確認で作った `results\trials\*_TEST` フォルダは push 前に削除してください）
