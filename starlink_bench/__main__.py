"""Command line entry point:  python -m starlink_bench <command>

  check     : verify PC / Starlink / internet before going to the field
  run       : run one measurement trial (interactive metadata prompts)
  analyze   : rebuild all reports and results/summary.csv
  sky       : estimate sky openness from a fisheye photo
  map       : save (or reset) the dish obstruction map
  lidar     : LiDAR check / environment scan / import a point-cloud file
  sats      : download Starlink TLEs / recompute satellite geometry for a trial
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path


def _utf8_console() -> None:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass


def cmd_check(args) -> int:
    from . import apps, dish as dishmod, netinfo
    from .common import load_config
    from .ping import quick_probe
    cfg = load_config(args.config)
    ok_all = True

    def line(ok, name, detail=""):
        nonlocal ok_all
        mark = "OK " if ok else ("-- " if ok is None else "NG ")
        if ok is False:
            ok_all = False
        print(f"  [{mark}] {name:34s} {detail}")

    print("\n=== 環境チェック ===")
    print(f"  Python {sys.version.split()[0]} / {netinfo.pc_info()['os']}")
    for mod in ("requests", "numpy", "matplotlib", "PIL", "starlink_grpc", "sgp4", "serial"):
        try:
            __import__(mod)
            line(True, f"package {mod}")
        except ImportError:
            line(False, f"package {mod}", "-> setup_windows.bat を実行")

    if dishmod.available():
        d = dishmod.Dish(cfg["dish_grpc_target"])
        try:
            info = dishmod.device_info(d)
            line(True, "Starlink gRPC", f"state={info['state']} hw={info['hardware_version']} "
                 f"obstructed={info['fraction_obstructed']} alerts={info['active_alerts']}")
            try:
                loc = d.location()
                line(None if loc.get("latitude") is None else True, "Starlink 位置情報",
                     "取得不可 (アプリで「ローカルネットワークで位置情報を許可」をONにすると記録)"
                     if loc.get("latitude") is None else f"{loc['latitude']:.4f}, {loc['longitude']:.4f}")
            except Exception:  # noqa: BLE001
                line(None, "Starlink 位置情報", "取得不可 (任意)")
        except Exception as e:  # noqa: BLE001
            line(False, "Starlink gRPC", f"{cfg['dish_grpc_target']} に接続不可: {e.__class__.__name__}"
                 " (Starlink の Wi-Fi に接続していますか?)")
        finally:
            d.close()

    for t in cfg["ping_targets"]:
        rec, n, best = quick_probe(t["host"], t.get("method", "icmp"), int(t.get("port", 443)))
        line(rec > 0, f"ping {t['label']} ({t['host']})",
             f"{rec}/{n} 応答, 最小 {best:.1f} ms" if best is not None else f"{rec}/{n} 応答")

    r = netinfo.https_timing(cfg["speed_server_base"].split("//")[-1].split("/")[0])
    line(r.get("success"), "速度試験サーバ (HTTPS)", f"{r.get('total_ms')} ms {r.get('error') or ''}")
    r = netinfo.https_timing("api.openai.com")
    line(r.get("success"), "api.openai.com (HTTPS)", f"{r.get('total_ms')} ms {r.get('error') or ''}")

    ntp = netinfo.sntp_offset(cfg["ntp_servers"])
    off = ntp.get("offset_s")
    line(None if off is None else abs(off) < 0.5, "PC時計のずれ (NTP)",
         "取得不可" if off is None else f"{off:+.3f} s" + (" -> 管理者で w32tm /resync" if abs(off) >= 0.5 else ""))

    if netinfo.IS_WINDOWS:
        wf = netinfo.wifi_status()
        line(None if wf.get("error") else True, "Wi-Fi 状態",
             wf.get("error") or f"SSID={wf.get('ssid')} signal={wf.get('signal_pct')}% "
             f"rx={wf.get('rx_mbps')}Mbps band={wf.get('band')}")
        pw = netinfo.power_info()
        if pw:
            line(None, "PC 電源", f"AC={pw.get('pc_ac_power')} battery={pw.get('pc_battery_pct')}% "
                 f"saver={pw.get('pc_battery_saver')}")

    lcfg = cfg.get("lidar", {})
    if lcfg.get("enabled", True):
        from . import lidar as lidarmod
        src, msg = lidarmod.open_source(lcfg)
        if src is not None:
            b = src.read(1.0)
            src.close()
            pts = sum(len(p) for p in b.pts)
            line(True, "LiDAR (任意)", f"{msg}, {pts} 点/秒, IMU {len(b.acc)} 件/秒")
        else:
            line(None, "LiDAR (任意)", f"未接続 ({msg})")
    from . import satellites
    scfg = cfg.get("satellites", {})
    if scfg.get("enabled", True):
        p = satellites.fetch_tle(scfg.get("tle_url"), scfg.get("tle_max_age_h", 12))
        line(None if p is None else True, "Starlink 衛星軌道 TLE",
             "取得不可 (衛星との照合はスキップ)" if p is None else
             f"{p.name} ({len(satellites.parse_tle(p.read_text(encoding='utf-8')))} 機, "
             f"{'sgp4' if satellites.SatrecArray else '簡易計算(sgp4 未導入)'})")
    line(True if apps.find_speedtest() else None, "Ookla speedtest CLI (任意)",
         apps.find_speedtest() or "なし (tools/README.md 参照)")
    line(True if os.environ.get("OPENAI_API_KEY") else None, "OPENAI_API_KEY (任意)",
         "設定あり" if os.environ.get("OPENAI_API_KEY") else "未設定 -> OpenAI テストはスキップ")
    print("\n" + ("準備OKです。run_trial.bat で計測を開始できます。" if ok_all else
                  "NG の項目を確認してください (NG があっても計測自体は実行できます)。") + "\n")
    return 0


def cmd_run(args) -> int:
    from .run_trial import run
    run(args)
    return 0


def cmd_analyze(args) -> int:
    from . import analyze
    if args.trial:
        s = analyze.analyze_trial(Path(args.trial))
        print(f"{s['trial_id']}: {s.get('verdict')}")
    rows = analyze.aggregate(reanalyze=args.all)
    print(f"{len(rows)} 試行を集計 -> results/summary.csv, results/README.md")
    return 0


def cmd_sky(args) -> int:
    from .sky import run_cli
    run_cli(args)
    return 0


def cmd_map(args) -> int:
    from . import dish as dishmod
    from .common import RESULTS_DIR, load_config
    cfg = load_config(args.config)
    d = dishmod.Dish(cfg["dish_grpc_target"])
    try:
        if args.reset:
            ans = input("アンテナの障害物マップを消去して取り直しますか? (yes/no): ").strip().lower()
            if ans == "yes":
                d.reset_obstruction_map()
                print("消去しました。マップは衛星通過に伴い数分〜数時間かけて再構築されます。")
            return 0
        out = Path(args.out) if args.out else RESULTS_DIR / "obstruction_maps" / time.strftime("%Y%m%d_%H%M%S")
        out.mkdir(parents=True, exist_ok=True)
        meta = dishmod.save_obstruction_map(d, out)
        print(f"保存: {out}  dish_open_ratio={meta.get('dish_open_ratio')}  valid_cells={meta.get('valid_cells')}")
    finally:
        d.close()
    return 0


def cmd_lidar(args) -> int:
    from . import lidar as lidarmod
    from .common import load_config
    cfg = load_config(args.config)
    lcfg = lidarmod.lidar_config(cfg)
    if args.lidar_cmd == "check":
        src, msg = lidarmod.open_source(lcfg)
        if src is None:
            print(f"LiDAR なし: {msg}")
            return 1
        print(f"{msg}: 5 秒間受信します...")
        rec = lidarmod.Recorder(dict(lcfg, prescan_s=4), src.name)
        rows = []
        t_end = time.time() + 5
        nxt = time.time() + 1
        while time.time() < t_end:
            rec.add(src.read(0.1))
            if time.time() >= nxt:
                rows.append(rec.end_second(nxt))
                nxt += 1
        src.close()
        rec.finish()
        for r in rows:
            print(f"  points={r['points']:6d} packets={r['packets']:4d} gaps={r['seq_gaps']} "
                  f"imu={r['imu_samples']} tilt={r.get('tilt_deg')}° dirty={r.get('dirty_index')}")
        if rec.dish and rec.mount == "dish_center":
            ph, el = lidarmod.dir_to_azel(rec.dish["normal_lvl"])
            print(f"  アンテナ面中央に設置: アンテナの傾き {rec.dish['tilt_deg']:.1f}°, 指向仰角 {el:.1f}° (IMU)")
        elif rec.dish:
            ph, el = lidarmod.dir_to_azel(rec.dish["normal_lvl"])
            print(f"  アンテナ面を検出: 傾き {rec.dish['tilt_deg']:.1f}°, 指向仰角 {el:.1f}°, "
                  f"LiDAR座標での向き {ph:.1f}° (x軸から反時計回り), 大きさ {rec.dish['extent_m']} m")
        else:
            print("  アンテナ面は検出されませんでした (横置き: LiDAR をアンテナより 0.3〜0.5 m 低く, 0.6〜1 m 離して置く)")
        return 0
    if args.lidar_cmd == "scan":
        rc = lidarmod.scan_cli(args, dict(cfg, lidar=lcfg))
        if rc == 0 and args.trial:
            _reanalyze(args.trial)
        return rc
    if args.lidar_cmd == "import":
        trial = Path(args.trial) if args.trial else None
        out = trial or Path(args.file).with_suffix("")
        az, el = lidarmod.dish_reported_direction(trial)
        up = [float(v) for v in args.up.split(",")] if args.up else None
        env = lidarmod.import_cloud(Path(args.file), lcfg, out, lidarmod.heading_from_meta(trial, args.heading_deg),
                                    az, el, up)
        lidarmod.print_env(env)
        print(f"保存: {out}")
        if trial:
            _reanalyze(args.trial)
        return 0
    return 1


def _reanalyze(trial: str) -> None:
    from . import analyze
    analyze.analyze_trial(Path(trial))
    analyze.aggregate()
    print(f"再解析しました: {Path(trial) / 'report.md'}")


def cmd_sats(args) -> int:
    from . import satellites
    from .common import load_config
    scfg = load_config(args.config).get("satellites", {})
    if args.fetch or not args.trial:
        p = satellites.fetch_tle(scfg.get("tle_url"), 0 if args.fetch else scfg.get("tle_max_age_h", 12))
        print(f"TLE: {p}" if p else "TLE を取得できませんでした")
    if args.trial:
        t = Path(args.trial)
        if args.reselect and (t / "starlink_tle_used.tle").exists():
            (t / "starlink_tle_used.tle").unlink()
        _reanalyze(args.trial)
        from .common import read_json
        s = read_json(t / "summary.json", {}) or {}
        for k in ("sat_note", "sat_propagator", "sat_tle_age_days", "sat_n_fov_mean", "sat_n_fov_clear_mean",
                  "cond_loss_clear_le1_pct", "cond_loss_clear_ge2_pct", "cond_rho_slot_fracclear_loss"):
            if s.get(k) is not None:
                print(f"  {k}: {s[k]}")
    return 0


def main(argv=None) -> int:
    _utf8_console()
    p = argparse.ArgumentParser(prog="starlink_bench", description="Starlink field measurement toolkit")
    p.add_argument("--config", help="extra JSON config to merge over config/default.json")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("check", help="環境チェック")

    r = sub.add_parser("run", help="計測を1試行実行")
    r.add_argument("--quick", action="store_true", help="短縮版 (約4分)")
    r.add_argument("--no-prompt", action="store_true", help="質問せず既定値/前回値/引数で実行")
    r.add_argument("--repeat-last", action="store_true", help="前回の入力値を既定値にする")
    r.add_argument("--no-lidar", action="store_true", help="LiDAR (事前スキャン・ライブとも) を使わない")
    r.add_argument("--lidar-scan", help="取り込む事前スキャンのフォルダ (既定: 同じ地点IDの最新)")
    r.add_argument("--lidar-live", action="store_true", help="計測中も LiDAR を記録する (アンテナに載せたまま)")
    for k in ("operator", "site_id", "site_name", "sky_open_ratio_pct", "sky_open_method",
              "obstruction_type", "obstruction_detail", "map_reset", "weather", "dish_mount", "connection",
              "pc_distance_m", "power_source", "latitude", "longitude", "lidar_position", "lidar_heading_deg",
              "notes"):
        r.add_argument(f"--{k.replace('_', '-')}", dest=k)

    a = sub.add_parser("analyze", help="レポート再作成・集計")
    a.add_argument("--trial", help="特定の試行フォルダだけ解析")
    a.add_argument("--all", action="store_true", help="全試行を図も含めて再解析")

    s = sub.add_parser("sky", help="全天(魚眼)写真から開空率を推定")
    s.add_argument("photo")
    s.add_argument("--trial", help="結果を保存し metadata に反映する試行フォルダ")
    s.add_argument("--set", action="store_true", help="既存の開空率を上書き")
    s.add_argument("--fov", type=float, default=180.0, help="魚眼の画角 (度)")
    s.add_argument("--threshold", type=float, help="青チャンネルのしきい値 (0-255, 既定: 自動)")
    s.add_argument("--north-deg", type=float, default=0.0, help="写真上で北が上から時計回りに何度か")
    s.add_argument("--cx", type=float)
    s.add_argument("--cy", type=float)
    s.add_argument("--radius", type=float)

    m = sub.add_parser("map", help="アンテナの障害物マップを保存/消去")
    m.add_argument("--out")
    m.add_argument("--reset", action="store_true")

    li = sub.add_parser("lidar", help="LiDAR: 接続確認 / 周辺環境スキャン / 点群ファイル取り込み")
    lsub = li.add_subparsers(dest="lidar_cmd", required=True)
    lsub.add_parser("check", help="受信・IMU・アンテナ面検出の確認 (5秒)")
    ls = lsub.add_parser("scan", help="計測前の空のスキャン (LiDAR をアンテナに載せて実行し, 後で外す)")
    ls.add_argument("--site-id", help="地点ID (計測と同じID。省略時は質問)")
    ls.add_argument("--seconds", type=float, default=60)
    ls.add_argument("--trial", help="結果を書き込む試行フォルダ (lidar_* を置き換え再解析)")
    ls.add_argument("--out", help="保存先フォルダ (既定 results/lidar_scans/<日時>_<地点ID>)")
    ls.add_argument("--heading-deg", type=float, help="LiDAR x軸の方位 (北=0 時計回り)")
    lim = lsub.add_parser("import", help="点群ファイル (.pcd/.ply/.xyz/.csv/.npz) から作成")
    lim.add_argument("file")
    lim.add_argument("--trial", help="結果を書き込む試行フォルダ")
    lim.add_argument("--heading-deg", type=float, help="点群 x軸の方位 (北=0 時計回り)")
    lim.add_argument("--up", help="点群座標での上向きベクトル 'x,y,z' (既定: z が上)")

    sa = sub.add_parser("sats", help="Starlink 衛星軌道 (TLE) の取得 / 試行の衛星位置を再計算")
    sa.add_argument("--fetch", action="store_true", help="TLE を今すぐ取得")
    sa.add_argument("--trial", help="衛星位置を再計算して再解析する試行フォルダ")
    sa.add_argument("--reselect", action="store_true", help="試行内の TLE を捨ててキャッシュから選び直す")

    args = p.parse_args(argv)
    return {"check": cmd_check, "run": cmd_run, "analyze": cmd_analyze, "sky": cmd_sky,
            "map": cmd_map, "lidar": cmd_lidar, "sats": cmd_sats}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
