# tools/

## Ookla Speedtest CLI（任意）
一般的な「スピードテスト」の値と比較したい場合に使います。

1. https://www.speedtest.net/apps/cli から **Windows 版** の zip をダウンロード
2. 中の `speedtest.exe` をこのフォルダ（`tools\speedtest.exe`）に置く
3. `check.bat` で「Ookla speedtest CLI」が OK になれば、計測時に自動で1回実行されます

初回実行時にライセンスへの同意が必要ですが、本ツールは `--accept-license --accept-gdpr` を付けて実行します（Ookla の利用規約を確認のうえ使用してください）。`speedtest.exe` はリポジトリには含めません（.gitignore 済み）。
