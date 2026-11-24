"""Run one measurement trial (one site / one sky-openness condition).

Background (whole trial):
  * dish status every 1 s + dish 1-Hz history buffer   -> dish_status.csv, dish_history.csv
  * ping / TCP probes (5 Hz to gateway & 1.1.1.1)      -> ping.csv
  * Wi-Fi link state every 5 s (Windows)               -> wifi.csv
  * LiDAR: normally the sky is scanned BEFORE the trial (`lidar scan`, LiDAR
    on the dish) and the LiDAR is removed; the newest scan of the same site
    is copied into the trial. Live recording during the trial only with
    --lidar-live or lidar.live_during_trial      -> lidar_status.csv
Foreground sequence:
  idle -> HTTPS latency -> download/upload (multi & single stream) x rounds
  -> image upload/download -> real photos -> OpenAI vision (opt) -> Ookla (opt) -> idle
End:
  obstruction map, dish history statistics, location, LiDAR environment
  record (lidar_env.json ...), metadata, report. The report joins all of
  this with Starlink satellite positions (conditions.py).
"""
from __future__ import annotations

import datetime as _dt
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import apps, dish as dishmod, lidar as lidarmod, netinfo, satellites, throughput
from .common import (CONFIG_DIR, EVENT_FIELDS, SAMPLE_IMAGES_DIR, TRIALS_DIR, CsvLog, Phase,
                     deep_merge, iso_local, load_config, log, read_json, slugify, write_json)
from .ping import PING_FIELDS, PingLogger

THROUGHPUT_FIELDS = ["test_id", "kind", "round", "streams", "start_unix", "time_local", "duration_s",
                     "bytes", "mbps", "mbps_steady", "mbps_min_1s", "mbps_max_1s", "ttfb_ms",
                     "server", "success", "errors", "error"]
IMAGE_FIELDS = ["test_id", "kind", "label", "size_bytes", "rep", "start_unix", "time_local",
                "duration_s", "bytes", "mbps", "ttfb_ms", "server", "success", "error"]
WEB_FIELDS = ["test_id", "host", "rep", "start_unix", "time_local", "ip", "dns_ms", "tcp_ms", "tls_ms",
              "ttfb_ms", "total_ms", "tls_version", "http_status", "success", "error"]
OPENAI_FIELDS = ["test_id", "kind", "model", "rep", "start_unix", "time_local", "size_bytes",
                 "request_bytes", "headers_ms", "ttft_ms", "duration_s", "prompt_tokens",
                 "completion_tokens", "output_chars", "output_text", "success", "error"]
OOKLA_FIELDS = ["test_id", "kind", "start_unix", "time_local", "duration_s", "download_mbps",
                "upload_mbps", "ping_ms", "jitter_ms", "download_latency_iqm_ms",
                "upload_latency_iqm_ms", "packet_loss_pct", "isp", "server", "result_url",
                "success", "error"]

LAST_META = CONFIG_DIR / "last_metadata.local.json"

# (key, prompt, default, choices-hint)
META_QUESTIONS = [
    ("operator", "計測者 (イニシャル等)", "", ""),
    ("site_id", "地点ID (英数字, 例 A01, campus-roof)", "", ""),
    ("site_name", "地点の説明 (日本語可)", "", ""),
    ("sky_open_ratio_pct", "開空率 [%] (未計測なら空欄→後で metadata.json に記入可)", "", ""),
    ("sky_open_method", "開空率の求め方", "fisheye_photo", "fisheye_photo / app_check / visual / other"),
    ("obstruction_type", "主な遮蔽物", "none", "none / trees / buildings / terrain / vehicle / mixed"),
    ("obstruction_detail", "遮蔽の方向・高度など (例: 北〜東に仰角40°まで樹木)", "", ""),
    ("map_reset", "この地点で障害物マップをリセットしたか (例: yes_15min前 / no)", "no", ""),
    ("weather", "天候", "", "晴 / 曇 / 雨 / 雪 / 霧"),
    ("dish_mount", "アンテナ設置 (地面/三脚/車上 と高さ m)", "", ""),
    ("connection", "PCとStarlinkの接続", "wifi", "wifi / ethernet"),
    ("pc_distance_m", "PC〜Starlinkルーター距離 [m]", "", ""),
    ("power_source", "Starlink電源", "", "AC / portable_battery / car / generator"),
    ("latitude", "緯度 (任意, 例 35.6812)", "", ""),
    ("longitude", "経度 (任意, 例 139.7671)", "", ""),
    ("lidar_position", "LiDAR の設置位置 (スキャン時)", "アンテナ面中央", "アンテナ面中央 / 横置き(位置を記入)"),
    ("lidar_heading_deg", "LiDAR 前方(x軸)の方位 [度, 北=0 時計回り] (空欄=アンテナの向きから自動推定)", "", ""),
    ("notes", "メモ", "", ""),
]
LIDAR_KEYS = ("lidar_position", "lidar_heading_deg")


def collect_metadata(args, with_lidar: bool = False) -> Dict[str, Any]:
    last = read_json(LAST_META, {}) or {}
    meta: Dict[str, Any] = {}
    preset = {k: getattr(args, k, None) for k, *_ in META_QUESTIONS}
    interactive = not args.no_prompt
    if interactive:
        print("\n=== 試行メタデータ入力 (Enter で [ ] 内の値を採用) ===")
    for key, prompt, default, hint in META_QUESTIONS:
        if key in LIDAR_KEYS and not with_lidar and preset.get(key) in (None, ""):
            continue
        if preset.get(key) not in (None, ""):
            meta[key] = preset[key]
            continue
        # Interactive: previous answers are offered as defaults (handy for
        # repeated trials at one site). Non-interactive: only with --repeat-last.
        dflt = default
        if (interactive and key not in ("sky_open_ratio_pct", "notes")) or args.repeat_last:
            dflt = last.get(key, default)
        if not interactive:
            meta[key] = dflt
            continue
        h = f" ({hint})" if hint else ""
        ans = input(f"{prompt}{h} [{dflt}]: ").strip()
        meta[key] = ans if ans else dflt
    while not meta.get("site_id"):
        meta["site_id"] = input("地点IDは必須です: ").strip() if interactive else "site"
    for k in ("sky_open_ratio_pct", "pc_distance_m", "latitude", "longitude", "lidar_heading_deg"):
        v = meta.get(k)
        if isinstance(v, str) and v.strip():
            try:
                meta[k] = float(v)
            except ValueError:
                pass
        elif v == "":
            meta[k] = None
    try:
        write_json(LAST_META, meta)
    except OSError:
        pass
    return meta


def _plan(cfg: Dict[str, Any], quick: bool) -> Dict[str, Any]:
    plan = cfg["plan"]
    if quick:
        plan = deep_merge(plan, cfg.get("quick_plan", {}))
    return plan


def estimate(plan: Dict[str, Any]) -> Dict[str, float]:
    secs = plan["idle_before_s"] + plan["idle_after_s"]
    secs += len(plan["web_latency_hosts"]) * plan["web_latency_repeats"] * 0.8
    tp = sum(plan[k]["duration_s"] for k in ("download_multi", "download_single",
                                              "upload_multi", "upload_single"))
    secs += plan["throughput_rounds"] * (tp + 8)
    imgs = len(plan["image_sizes_mb"]) * plan["image_repeats"]
    secs += imgs * (6 if plan.get("image_download", True) else 3)
    secs += plan.get("openai_vision_repeats", 0) * 8 + plan.get("ookla_runs", 0) * 40
    return {"minutes": secs / 60}


def run(args) -> Optional[Path]:
    cfg = load_config(args.config)
    plan = _plan(cfg, args.quick)
    est = estimate(plan)
    lcfg = lidarmod.lidar_config(cfg)
    lidar_src = None
    use_lidar = lcfg.get("enabled", True) and not getattr(args, "no_lidar", False)
    live = use_lidar and (lcfg.get("live_during_trial", False) or getattr(args, "lidar_live", False))
    if live:
        log("LiDAR を確認中...")
        lidar_src, msg = lidarmod.open_source(lcfg)
        log(f"  LiDAR: {msg}" if lidar_src else f"  LiDAR なしで続行 ({msg})")
    scfg = cfg.get("satellites", {})
    if scfg.get("enabled", True):
        # fetch Starlink TLEs in the background (cached in cache/tle/)
        threading.Thread(target=satellites.fetch_tle, daemon=True,
                         args=(scfg.get("tle_url"), scfg.get("tle_max_age_h", 12))).start()
    recent_scan = use_lidar and lidarmod.SCANS_DIR.exists() and any(
        time.time() - p.stat().st_mtime < float(lcfg.get("scan_max_age_h", 3)) * 3600
        for p in lidarmod.SCANS_DIR.glob("*/lidar_scan_meta.json"))
    meta = collect_metadata(args, with_lidar=lidar_src is not None or bool(recent_scan))
    scan_dir = None
    if use_lidar and lidar_src is None:
        scan_dir = Path(args.lidar_scan) if getattr(args, "lidar_scan", None) else \
            lidarmod.find_scan(meta["site_id"], float(lcfg.get("scan_max_age_h", 3)))
        if scan_dir is not None:
            sm = read_json(scan_dir / "lidar_scan_meta.json", {}) or {}
            log(f"LiDAR スキャン {scan_dir.name} ({sm.get('scan_start_local', '')[11:19]} 取得, "
                f"{sm.get('seconds')} 秒) をこの試行に取り込みます")
            if not args.no_prompt and input("  よろしいですか? [Y/n]: ").strip().lower() in ("n", "no"):
                scan_dir = None
        elif not args.no_prompt:
            log(f"  地点 {meta['site_id']} の LiDAR スキャン (直近 {lcfg.get('scan_max_age_h', 3)} 時間) はありません"
                " — LiDAR なしで計測します")

    t_start = time.time()
    stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    trial_id = f"{stamp}_{slugify(str(meta['site_id']))}"
    out = TRIALS_DIR / trial_id
    out.mkdir(parents=True, exist_ok=True)
    log(f"試行ID: {trial_id}")
    log(f"保存先: {out}")
    log(f"所要時間の目安: 約 {est['minutes']:.0f} 分  (Ctrl+C で中断しても途中までのデータは保存されます)")

    netinfo.prevent_sleep(True)
    events = CsvLog(out / "events.csv", EVENT_FIELDS)
    phase = Phase(events)
    stop = threading.Event()

    # ---- static info
    info: Dict[str, Any] = {"trial_id": trial_id, "start_unix": t_start, "start_local": iso_local(t_start),
                            "tool_version": "1.1", "quick": bool(args.quick), "plan": plan,
                            "metadata": meta}
    log("PC情報・時計ずれ(NTP)を取得中...")
    info["pc"] = netinfo.pc_info()
    info["pc"].update(netinfo.power_info())
    info["ntp"] = netinfo.sntp_offset(cfg["ntp_servers"])
    if info["ntp"].get("offset_s") is not None and abs(info["ntp"]["offset_s"]) > 0.5:
        log(f"  注意: PC時計が {info['ntp']['offset_s']:+.2f} s ずれています (w32tm /resync 推奨)")
    info["wifi_start"] = netinfo.wifi_status()

    dish = None
    if dishmod.available():
        dish = dishmod.Dish(cfg["dish_grpc_target"])
        try:
            info["dish_start"] = dishmod.device_info(dish)
            log(f"Starlink: state={info['dish_start']['state']}  "
                f"obstructed={_pct(info['dish_start']['fraction_obstructed'])}  "
                f"hw={info['dish_start']['hardware_version']}")
        except Exception as e:  # noqa: BLE001
            info["dish_start"] = {"error": f"{e.__class__.__name__}: {str(e)[:150]}"}
            log(f"  注意: Starlink アンテナの gRPC ({cfg['dish_grpc_target']}) に接続できません。"
                "アンテナ情報なしで続行します。")
    else:
        log("  注意: starlink-grpc-core 未インストール。アンテナ情報なしで続行します。")
    if scan_dir is not None:
        try:
            lidarmod.attach_scan(scan_dir, out)
            info["lidar"] = {"mode": "pre_trial_scan", "scan": scan_dir.name}
        except Exception as e:  # noqa: BLE001
            log(f"  LiDAR スキャンの取り込みに失敗: {e.__class__.__name__}: {e}")
    write_json(out / "metadata.json", info)

    # ---- background loggers
    threads: List[threading.Thread] = []
    ping_out = CsvLog(out / "ping.csv", PING_FIELDS)
    pingers = [PingLogger(t, cfg["ping_timeout_ms"], ping_out, phase, stop) for t in cfg["ping_targets"]]
    threads += pingers
    dlog = None
    if dish is not None and "error" not in info.get("dish_start", {}):
        dlog = dishmod.DishLogger(dish, CsvLog(out / "dish_status.csv", dishmod.STATUS_FIELDS),
                                  CsvLog(out / "dish_history.csv", dishmod.HISTORY_FIELDS),
                                  phase, stop, cfg["dish_status_interval_s"], cfg["dish_history_poll_s"])
        threads.append(dlog)
    if netinfo.IS_WINDOWS:
        threads.append(netinfo.WifiLogger(CsvLog(out / "wifi.csv", netinfo.WIFI_FIELDS), phase, stop,
                                          cfg["wifi_poll_s"]))
    lrec = lthread = None
    if lidar_src is not None:
        lrec = lidarmod.Recorder(lcfg, lidar_src.name)
        ds = info.get("dish_start") or {}
        if meta.get("lidar_heading_deg") is not None and ds.get("direction_azimuth") is not None:
            lrec.boresight_hint = (float(meta["lidar_heading_deg"]), float(ds["direction_azimuth"]),
                                   float(ds["direction_elevation"]))
        lthread = lidarmod.LidarLogger(lidar_src, lrec, CsvLog(out / "lidar_status.csv", lidarmod.STATUS_FIELDS),
                                       phase, stop)
        threads.append(lthread)
        log(f"LiDAR 記録開始 ({lidar_src.name}) — 計測中はアンテナと LiDAR の周りに立たないでください")
    for th in threads:
        th.start()

    aborted = False
    try:
        _sequence(cfg, plan, out, phase)
    except KeyboardInterrupt:
        aborted = True
        log("中断されました。ここまでのデータを保存します...")
        phase.note("aborted", "KeyboardInterrupt")
    finally:
        phase.set("finishing")
        stop.set()
        for th in threads:
            th.join(timeout=15)
        t_end = time.time()
        if dish is not None and dlog is not None:
            log("アンテナの障害物マップ・履歴統計を保存中...")
            info["dish_end"] = dishmod.save_end_of_trial(dish, out, int(t_end - t_start))
            try:
                info["dish_end"]["device"] = dishmod.device_info(dish)
            except Exception:  # noqa: BLE001
                pass
        if dish is not None:
            dish.close()
        if lrec is not None:
            log("LiDAR の環境記録を保存中...")
            try:
                az, el = lidarmod.dish_reported_direction(out)
                env = lidarmod.finalize(lrec, out, meta.get("lidar_heading_deg"), az, el,
                                        extra={"lidar_position": meta.get("lidar_position")})
                info["lidar"] = {"source": lidar_src.name, "seconds": env.get("seconds"),
                                 "dish_found": env.get("dish_found"), "heading_source": env.get("heading_source"),
                                 "error": lthread.error}
                log(f"  開空率(25°以上) {env.get('lidar_open_above_25deg_pct')} %  "
                    f"アンテナ視野内 {env.get('lidar_open_fov_pct', '-')} %  "
                    f"アンテナ傾き {str(env.get('dish_tilt_deg')) + '°' if env.get('dish_found') else '不明 (面を検出できず)'}"
                    f" 方位 {env.get('dish_boresight_az_deg', '-')}°")
            except Exception as e:  # noqa: BLE001
                info["lidar"] = {"source": lidar_src.name, "error": f"{e.__class__.__name__}: {e}"}
                log(f"  LiDAR 保存エラー: {e.__class__.__name__}: {e}")
        info.update({"end_unix": t_end, "end_local": iso_local(t_end),
                     "duration_s": round(t_end - t_start, 1), "aborted": aborted,
                     "ping_counts": {p.t["label"]: {"sent": p.sent, "received": p.received}
                                     for p in pingers},
                     "dish_status_samples": getattr(dlog, "samples", 0),
                     "dish_status_errors": getattr(dlog, "errors", 0)})
        info["wifi_end"] = netinfo.wifi_status()
        write_json(out / "metadata.json", info)
        phase.set("done")
        events.close()
        netinfo.prevent_sleep(False)

    log("解析・レポート作成中...")
    try:
        from . import analyze
        s = analyze.analyze_trial(out)
        analyze.aggregate()
        _print_summary(s)
    except Exception as e:  # noqa: BLE001
        log(f"  解析でエラー (データは保存済み): {e.__class__.__name__}: {e}")
    log(f"完了: {out}")
    log("結果を共有するには push_results.bat を実行してください。")
    return out


def _sequence(cfg: Dict[str, Any], plan: Dict[str, Any], out: Path, phase: Phase) -> None:
    base = cfg["speed_server_base"].rstrip("/")
    tl = CsvLog(out / "throughput_timeline.csv", throughput.TIMELINE_FIELDS)
    tp_out = CsvLog(out / "tests_throughput.csv", THROUGHPUT_FIELDS)
    img_out = CsvLog(out / "tests_image.csv", IMAGE_FIELDS)
    web_out = CsvLog(out / "tests_web_latency.csv", WEB_FIELDS)

    def stamp(r: Dict[str, Any]) -> Dict[str, Any]:
        r["time_local"] = iso_local(r.get("start_unix"))
        return r

    # 1. idle baseline
    if plan["idle_before_s"] > 0:
        phase.set("idle_before")
        log(f"[1] 無負荷ベースライン {plan['idle_before_s']} 秒 (ping とアンテナ状態のみ記録)")
        time.sleep(plan["idle_before_s"])

    # 2. HTTPS latency breakdown
    phase.set("web_latency")
    log("[2] HTTPS 接続時間の内訳 (DNS/TCP/TLS/TTFB)")
    for rep in range(plan["web_latency_repeats"]):
        for host in plan["web_latency_hosts"]:
            t = time.time()
            r = netinfo.https_timing(host)
            r.update({"test_id": f"web_{host}_{rep}", "rep": rep, "start_unix": t})
            web_out.write(stamp(r))
            if rep == 0:
                log(f"    {host:24s} total={r.get('total_ms')} ms "
                    f"(tls={r.get('tls_ms')}, ttfb={r.get('ttfb_ms')}) {r.get('error') or ''}")

    # 3. throughput
    for rnd in range(plan["throughput_rounds"]):
        for key, direction in (("download_multi", "down"), ("download_single", "down"),
                               ("upload_multi", "up"), ("upload_single", "up")):
            p = plan[key]
            if p.get("duration_s", 0) <= 0:
                continue
            tid = f"{key}_r{rnd}"
            phase.set(tid)
            log(f"[3] {key} ({p['streams']} 本並列, {p['duration_s']} 秒) round {rnd + 1}")
            r = throughput.timed_transfer(base, direction, p["streams"], p["duration_s"], tid, tl)
            r["round"] = rnd
            tp_out.write(stamp(r))
            log(f"    -> {r['mbps']} Mbps (steady {r['mbps_steady']}, min1s {r['mbps_min_1s']})"
                f" server={r['server']} {('ERR ' + r['error']) if r.get('error') else ''}")
            phase.set("cooldown")
            time.sleep(3)

    # 4. synthetic image transfers
    log("[4] 画像サイズ別の送信/受信時間 (毎回新規 HTTPS 接続)")
    for mb in plan["image_sizes_mb"]:
        size = int(mb * 1e6)
        for rep in range(plan["image_repeats"]):
            for direction in (("up", "down") if plan.get("image_download", True) else ("up",)):
                tid = f"image_{direction}_{mb}MB_{rep}"
                phase.set(tid)
                r = throughput.image_transfer(base, direction, size, tid, label=f"{mb}MB")
                r["rep"] = rep
                img_out.write(stamp(r))
                if rep == 0:
                    log(f"    {mb:>4} MB {direction:4s}: {r['duration_s']} s ({r['mbps']} Mbps)"
                        f" {('ERR ' + r['error']) if r.get('error') else ''}")

    # 5. real photos from sample_images/
    real = throughput.list_real_images(SAMPLE_IMAGES_DIR) if plan.get("real_image_upload", True) else []
    if real:
        log(f"[5] sample_images の実写真 {len(real)} 枚を送信")
        for i, pth in enumerate(real):
            data = pth.read_bytes()
            tid = f"image_real_{i}"
            phase.set(tid)
            r = throughput.image_transfer(base, "up", len(data), tid, payload=data, label=pth.suffix.lower())
            r["rep"] = 0
            img_out.write(stamp(r))
            log(f"    photo {i + 1} ({len(data) / 1e6:.1f} MB): {r['duration_s']} s")

    # 6. OpenAI vision round trip
    ocfg = cfg.get("openai", {})
    if ocfg.get("enabled") and plan.get("openai_vision_repeats", 0) > 0:
        import os
        if os.environ.get("OPENAI_API_KEY"):
            o_out = CsvLog(out / "tests_openai.csv", OPENAI_FIELDS)
            src = next((p for p in real if p.suffix.lower() in (".jpg", ".jpeg", ".png")), None)
            jpeg = apps.prepare_vision_image(src, ocfg["image_max_px"], ocfg["jpeg_quality"])
            log(f"[6] OpenAI 画像解析の往復時間 (model={ocfg['model']}, 画像 {len(jpeg) / 1e3:.0f} kB)")
            for rep in range(plan["openai_vision_repeats"]):
                tid = f"openai_{rep}"
                phase.set(tid)
                r = apps.openai_vision(ocfg, jpeg, tid)
                r["rep"] = rep
                o_out.write(stamp(r))
                log(f"    TTFT={r.get('ttft_ms')} ms total={r.get('duration_s')} s "
                    f"{('ERR ' + r['error']) if r.get('error') else ''}")
        else:
            log("[6] OpenAI テストはスキップ (環境変数 OPENAI_API_KEY 未設定)")

    # 7. Ookla
    if cfg.get("ookla", {}).get("enabled") and plan.get("ookla_runs", 0) > 0:
        if apps.find_speedtest():
            k_out = CsvLog(out / "tests_ookla.csv", OOKLA_FIELDS)
            for i in range(plan["ookla_runs"]):
                tid = f"ookla_{i}"
                phase.set(tid)
                log("[7] Ookla Speedtest CLI 実行中...")
                r = apps.ookla(tid, cfg["ookla"].get("timeout_s", 150))
                k_out.write(stamp(r))
                log(f"    down={r.get('download_mbps')} up={r.get('upload_mbps')} "
                    f"ping={r.get('ping_ms')} {('ERR ' + r['error']) if r.get('error') else ''}")
        else:
            log("[7] Ookla はスキップ (tools/speedtest.exe なし)")

    # 8. idle tail
    if plan["idle_after_s"] > 0:
        phase.set("idle_after")
        log(f"[8] 無負荷 {plan['idle_after_s']} 秒")
        time.sleep(plan["idle_after_s"])
    for f in (tl, tp_out, img_out, web_out):
        f.close()


def _pct(v) -> str:
    return "-" if v is None else f"{v * 100:.1f}%"


def _print_summary(s: Dict[str, Any]) -> None:
    keys = [("download_multi_mbps", "下り(並列) Mbps"), ("upload_multi_mbps", "上り(並列) Mbps"),
            ("download_single_mbps", "下り(単一) Mbps"), ("upload_single_mbps", "上り(単一) Mbps"),
            ("image_up_3MB_s", "3MB写真 送信 秒"), ("photos10_3MB_s", "3MB写真10枚 送信目安 秒"),
            ("gw_rtt_median_ms", "GW遅延 中央値 ms"), ("gw_rtt_p95_ms", "GW遅延 p95 ms"),
            ("gw_loss_pct", "GW パケットロス %"), ("dish_outage_s", "アンテナ断(100%ロス) 秒"),
            ("dish_fraction_obstructed", "アンテナ判定 遮蔽率"),
            ("lidar_open_above_25deg_pct", "LiDAR 開空率(仰角25°以上) %"),
            ("lidar_open_fov_pct", "LiDAR 開空率(アンテナ視野内) %"),
            ("lidar_dish_el_deg", "アンテナ指向 仰角 (LiDAR) °"),
            ("sat_n_fov_clear_mean", "使える&遮蔽なし衛星数 平均"),
            ("cond_loss_clear_le1_pct", "上記≤1機の秒のロス %"),
            ("cond_loss_clear_ge2_pct", "上記≥2機の秒のロス %"),
            ("openai_ttft_ms", "OpenAI TTFT ms"),
            ("verdict", "相棒君 運用判定")]
    print("\n========== 結果サマリ ==========")
    for k, label in keys:
        if s.get(k) is not None:
            print(f"  {label:28s}: {s[k]}")
    print("================================\n")
