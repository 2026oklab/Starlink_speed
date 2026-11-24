"""Join the environment (LiDAR), the satellite geometry and the network
measurements second by second, and quantify how the number of clear,
usable satellites relates to loss / latency / throughput.

Outputs in the trial folder:
  satellites.csv        per second: satellites up / usable / clear (see satellites.py)
  conditions_1s.csv     per second: network + dish + LiDAR + satellite columns
  conditions_slot.csv   per 15-s Starlink slot (:12/:27/:42/:57)
  figures/sky_lidar_sats.png, conditions_timeline.png, loss_vs_clear_sats.png
and summary keys lidar_* / sat_* / cond_* (see docs/DATA_DICTIONARY.md).
"""
from __future__ import annotations

import csv
import math
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

from .common import iso_local, read_json

COND_FIELDS = ["unix", "time_local", "phase", "ho_phase_s", "slot", "gw_sent", "gw_lost", "gw_loss",
               "gw_rtt_ms", "dish_drop_rate", "dish_pop_latency_ms", "dish_dl_mbps", "dish_ul_mbps",
               "dish_currently_obstructed", "dish_state", "tput_kind", "tput_mbps",
               "n_vis", "n_fov", "n_fov_clear", "n_fov_blocked", "n_fov_unobserved", "n_fov_clear_dyn", "n_fov_clear_map",
               "frac_fov_clear", "best_clear_el_deg", "lidar_blocked25_pct", "lidar_blocked_fov_pct",
               "lidar_tilt_deg", "lidar_acc_std_ms2"]
SLOT_FIELDS = ["trial_id", "site_id", "slot", "start_unix", "time_local", "seconds", "loaded",
               "gw_sent", "gw_loss_pct", "gw_rtt_median_ms", "gw_rtt_max_ms", "dish_drop_mean_pct",
               "dish_outage_s", "tput_down_median_mbps", "tput_up_median_mbps",
               "n_fov_mean", "n_fov_clear_mean", "n_fov_clear_min", "frac_fov_clear_mean",
               "n_fov_clear_map_mean", "best_clear_el_mean", "lidar_blocked_fov_mean_pct",
               "lidar_open_fov_pct", "lidar_open_above_25deg_pct", "sky_open_ratio_pct"]
CLEAR_BINS = ["0", "1", "2", "3", "4-5", "6+"]

LIDAR_SUMMARY = [("lidar_open_sky_pct", "lidar_open_sky_pct"), ("lidar_open_ratio_pct", "lidar_open_ratio_pct"),
                 ("lidar_open_above_25deg_pct", "lidar_open_above_25deg_pct"),
                 ("lidar_open_above_40deg_pct", "lidar_open_above_40deg_pct"),
                 ("lidar_open_fov_pct", "lidar_open_fov_pct"),
                 ("lidar_porous_above_25deg_pct", "lidar_porous_above_25deg_pct"),
                 ("lidar_dish_tilt_deg", "dish_tilt_deg"), ("lidar_dish_el_deg", "dish_boresight_el_deg"),
                 ("lidar_dish_az_deg", "dish_boresight_az_deg"),
                 ("lidar_dish_el_minus_reported_deg", "dish_el_lidar_minus_reported_deg"),
                 ("lidar_heading_deg", "heading_deg"), ("lidar_heading_source", "heading_source"),
                 ("lidar_tilt_deg", "lidar_tilt_deg"), ("lidar_source", "source"), ("lidar_mount", "mount"),
                 ("lidar_unobserved_above_25deg_pct", "lidar_unobserved_above_25deg_pct"),
                 ("lidar_unobserved_fov_pct", "lidar_unobserved_fov_pct"),
                 ("lidar_scan_s", "seconds"), ("lidar_by_sector_25deg", "by_sector_above_25deg"),
                 ("lidar_horizon_profile_deg", "horizon_profile_deg"),
                 ("lidar_nearest_obstacle_m", "nearest_obstacle_m")]


def _f(v: Any) -> Optional[float]:
    if v in (None, ""):
        return None
    try:
        x = float(v)
        return None if math.isnan(x) else x
    except (TypeError, ValueError):
        return None


def _read(path: Path) -> List[Dict[str, str]]:
    if not path.exists():
        return []
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def _write(path: Path, fields: List[str], rows: List[Dict[str, Any]]) -> None:
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: ("" if r.get(k) is None else (round(r[k], 4) if isinstance(r[k], float) else r[k]))
                        for k in fields})


def clear_bin(n: Optional[float]) -> Optional[str]:
    if n is None:
        return None
    n = int(n)
    return str(n) if n <= 3 else ("4-5" if n <= 5 else "6+")


def spearman(x: List[float], y: List[float]) -> Optional[float]:
    if len(x) < 6:
        return None
    rx = np.argsort(np.argsort(x, kind="stable"), kind="stable").astype(float)
    ry = np.argsort(np.argsort(y, kind="stable"), kind="stable").astype(float)
    # average ranks for ties
    for arr, r in ((np.asarray(x), rx), (np.asarray(y), ry)):
        for v in np.unique(arr):
            m = arr == v
            if m.sum() > 1:
                r[m] = r[m].mean()
    if rx.std() == 0 or ry.std() == 0:
        return None
    return round(float(np.corrcoef(rx, ry)[0, 1]), 3)


# ---------------------------------------------------------------- main entry
def analyze(trial: Path, s: Dict[str, Any], meta: Dict[str, Any], cfg: Dict[str, Any],
            plots: bool = True) -> Dict[str, Any]:
    trial = Path(trial)
    out: Dict[str, Any] = {}
    env = read_json(trial / "lidar_env.json", {}) or {}
    if env and (trial / "lidar_frames.npz").exists():
        # heading added/changed in metadata.json after the trial -> recompute
        md = meta.get("metadata", {})
        hd = _f(md.get("lidar_heading_deg"))
        az, el = _f(s.get("dish_azimuth")), _f(s.get("dish_elevation"))
        stale = (hd is not None and hd != env.get("heading_deg")) or (
            hd is None and env.get("heading_deg") is None and env.get("dish_found") and az is not None)
        if stale:
            from . import lidar
            env = lidar.rebuild_from_frames(trial, lidar.lidar_config(cfg), hd, az, el)
    for key, src in LIDAR_SUMMARY:
        if env.get(src) is not None:
            out[key] = env[src]
    if env.get("scan_dish_azimuth") is not None and _f(s.get("dish_azimuth")) is not None:
        # pre-trial scan: the dish must not have moved when the LiDAR was taken off
        da = (float(s["dish_azimuth"]) - env["scan_dish_azimuth"] + 180) % 360 - 180
        de = (_f(s.get("dish_elevation")) or 0) - (env.get("scan_dish_elevation") or 0)
        out["lidar_scan_dish_moved_deg"] = round(math.hypot(da, de), 2)
        if out["lidar_scan_dish_moved_deg"] > 3:
            out["lidar_note"] = (f"スキャン時から計測時までにアンテナの向きが {out['lidar_scan_dish_moved_deg']}° "
                                 "変わっています。LiDAR の記録とのずれに注意")
    if env.get("scan_start_unix") and meta.get("start_unix"):
        out["lidar_scan_to_trial_min"] = round((meta["start_unix"] - env["scan_end_unix"]) / 60, 1)
    out["lidar_capture"] = env.get("captured", "live" if env else None) if env else None
    lst = _read(trial / "lidar_status.csv") or _read(trial / "lidar_scan_status.csv")
    if lst:
        b25 = [_f(r.get("blocked25_win_pct")) for r in lst]
        b25 = [v for v in b25 if v is not None]
        tilt = [_f(r.get("tilt_deg")) for r in lst if _f(r.get("tilt_deg")) is not None]
        if b25:
            out["lidar_blocked25_dyn_median_pct"] = round(float(np.median(b25)), 2)
            out["lidar_blocked25_dyn_max_pct"] = round(float(np.max(b25)), 2)
        if len(tilt) > 2:
            out["lidar_tilt_change_deg"] = round(float(np.percentile(tilt, 99) - np.percentile(tilt, 1)), 3)

    sat = _satellites(trial, s, meta, cfg, env, out)
    rows = _join(trial, s, meta, sat_rows=_read(trial / "satellites.csv"))
    if rows:
        _write(trial / "conditions_1s.csv", COND_FIELDS, rows)
        slots = _slots(rows, s, out)
        _write(trial / "conditions_slot.csv", SLOT_FIELDS, slots)
        out.update(_stats(rows, slots))
    if plots:
        try:
            _plots(trial, s, out, env, sat, rows, cfg)
        except Exception as e:  # noqa: BLE001
            print(f"  conditions plot error: {e.__class__.__name__}: {e}")
    return out


def _location(s: Dict[str, Any], meta: Dict[str, Any]):
    lat, lon = _f(s.get("latitude")), _f(s.get("longitude"))
    loc = ((meta.get("dish_end") or {}).get("location") or {})
    if lat is None or lon is None:
        lat, lon = _f(loc.get("latitude")), _f(loc.get("longitude"))
    h = _f(loc.get("altitude")) or 0.0
    return lat, lon, h


def _satellites(trial: Path, s: Dict[str, Any], meta: Dict[str, Any], cfg: Dict[str, Any],
                env: Dict[str, Any], out: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    from . import satellites as satmod
    scfg = cfg.get("satellites", {})
    if not scfg.get("enabled", True):
        return None
    lat, lon, h = _location(s, meta)
    t0, t1 = _f(meta.get("start_unix")), _f(meta.get("end_unix"))
    if lat is None or lon is None or t0 is None or t1 is None:
        out["sat_note"] = "緯度経度がないため衛星位置は計算していません (metadata.json の latitude/longitude を記入)"
        return None
    used = trial / "starlink_tle_used.tle"
    if used.exists():
        tles = satmod.parse_tle(used.read_text(encoding="utf-8"))
        src = used.name
    else:
        p = satmod.latest_cached(t0)
        if p is None:
            out["sat_note"] = "TLE がありません (`python -m starlink_bench sats --fetch` を実行)"
            return None
        tles = satmod.select_visible(satmod.parse_tle(p.read_text(encoding="utf-8")), t0, t1, lat, lon, h,
                                     scfg.get("min_alt_km", 330), scfg.get("max_alt_km", 620))
        src = p.name
    if not tles:
        out["sat_note"] = "可視衛星なし (TLE を確認)"
        return None
    epochs = [satmod.tle_epoch_unix(l1) for _, l1, _ in tles]
    age = (t0 - float(np.median(epochs))) / 86400.0
    # boresight: the dish's own report, else the LiDAR plate fit
    bs = None
    if _f(s.get("dish_azimuth")) is not None and _f(s.get("dish_elevation")) is not None:
        bs, bsrc = (float(s["dish_azimuth"]), float(s["dish_elevation"])), "dish_reported"
    elif env.get("dish_boresight_az_deg") is not None:
        bs, bsrc = (env["dish_boresight_az_deg"], env["dish_boresight_el_deg"]), (
            "lidar_axis_imu" if env.get("mount") == "dish_center" else "lidar_plate")
    else:
        bsrc = "none (all satellites above min elevation)"
    lm = None
    if (trial / "lidar_frames.npz").exists():
        lm = satmod.LidarMask(trial / "lidar_frames.npz", float(env.get("occupied_threshold", 0.25)))
        if lm.heading is None:
            out["sat_note"] = ("LiDAR の方位が不明なため衛星との照合をしていません "
                               "(metadata.json に lidar_heading_deg を記入して analyze)")
    dm = None
    if (trial / "obstruction_map.csv").exists():
        dcfg = cfg.get("dish_map", {})
        dm = satmod.DishMap(trial / "obstruction_map.csv", read_json(trial / "obstruction_map_meta.json", {}) or {},
                            bool(dcfg.get("east_right", True)), dcfg.get("max_theta_deg"))
    res = satmod.compute(trial, tles, t0, t1, lat, lon, h, scfg, bs, lm, dm)
    _write(trial / "satellites.csv", satmod.SAT_FIELDS, res["rows"])
    if not used.exists():
        satmod.save_tle_subset(used, res["tles"])
    rows = res["rows"]
    out.update({
        "sat_propagator": res["propagator"], "sat_tle_source": src, "sat_tle_age_days": round(age, 2),
        "sat_boresight_source": bsrc, "sat_min_elevation_deg": res["min_el"], "sat_fov_half_deg": res["fov_half"],
        "sat_n_vis_mean": round(float(np.mean([r["n_vis"] for r in rows])), 2),
        "sat_n_fov_mean": round(float(np.mean([r["n_fov"] for r in rows])), 2),
    })
    if rows and rows[0].get("n_fov_clear") is not None:
        nc = [r["n_fov_clear"] for r in rows]
        fr = [r["frac_fov_clear"] for r in rows if r.get("frac_fov_clear") is not None]
        out.update({"sat_n_fov_clear_mean": round(float(np.mean(nc)), 2),
                    "sat_frac_fov_clear_mean": round(float(np.mean(fr)), 3) if fr else None,
                    "sat_zero_clear_pct": round(100 * sum(1 for v in nc if v == 0) / len(nc), 1),
                    "sat_n_fov_unobserved_mean": round(float(np.mean([r.get("n_fov_unobserved") or 0
                                                                      for r in rows])), 2)})
    if dm is not None and rows and rows[0].get("n_fov_clear_map") is not None:
        out["sat_n_fov_clear_map_mean"] = round(float(np.mean([r["n_fov_clear_map"] for r in rows])), 2)
        # agreement between the LiDAR mask and the dish map along the satellite tracks
        if lm is not None and lm.heading is not None:
            out.update(_map_agreement(res, dm))
    if abs(age) > 3:
        out["sat_note"] = (f"TLE が試行時刻から {age:.1f} 日離れています。衛星位置の誤差が大きい可能性があります"
                           " (計測時にインターネット接続があれば自動で最新を取得)")
    return res


def _map_agreement(res: Dict[str, Any], dm) -> Dict[str, Any]:
    """Share of track points (above min elevation) where LiDAR and dish map
    agree, for both possible east/west orientations of the dish map."""
    az, el, blk = res["az"], res["el"], res["blocked"]
    m = el >= res["min_el"]
    out = {}
    for name, sign in (("east_right", 1.0), ("east_left", -1.0)):
        old = dm.sign
        dm.sign = sign
        v = dm.value(az, el)
        dm.sign = old
        k = m & (v >= 0)
        if k.sum() < 30:
            continue
        agree = ((v[k] < 1.0) == blk[k]).mean()
        out[f"sat_lidar_vs_dishmap_agree_{name}_pct"] = round(100 * float(agree), 1)
    return out


def _join(trial: Path, s: Dict[str, Any], meta: Dict[str, Any], sat_rows: List[Dict[str, str]]
          ) -> List[Dict[str, Any]]:
    t0, t1 = _f(meta.get("start_unix")), _f(meta.get("end_unix"))
    if t0 is None or t1 is None:
        return []
    from .common import handover_phase
    secs = np.arange(math.floor(t0), math.ceil(t1) + 1)
    R: Dict[int, Dict[str, Any]] = {int(t): {"unix": int(t), "time_local": iso_local(t),
                                             "ho_phase_s": round(handover_phase(t + 0.5), 1),
                                             "slot": int((t + 0.5 - 12) // 15)} for t in secs}
    gw = s.get("gw_label")
    rtts: Dict[int, List[float]] = {}
    for r in _read(trial / "ping.csv"):
        if r.get("label") != gw:
            continue
        u = _f(r.get("unix"))
        if u is None or int(u) not in R:
            continue
        row = R[int(u)]
        row["phase"] = r.get("phase")
        row["gw_sent"] = row.get("gw_sent", 0) + 1
        if r.get("ok") == "1":
            rtts.setdefault(int(u), []).append(_f(r["rtt_ms"]))
        else:
            row["gw_lost"] = row.get("gw_lost", 0) + 1
    for k, row in R.items():
        if row.get("gw_sent"):
            row.setdefault("gw_lost", 0)
            row["gw_loss"] = round(row["gw_lost"] / row["gw_sent"], 3)
        if rtts.get(k):
            row["gw_rtt_ms"] = round(float(np.median(rtts[k])), 2)
    seen = set()
    for r in _read(trial / "dish_history.csv"):
        u, c = _f(r.get("unix")), r.get("counter")
        if u is None or c in seen or int(u) not in R:
            continue
        seen.add(c)
        row = R[int(u)]
        row["dish_drop_rate"] = _f(r.get("pop_ping_drop_rate"))
        row["dish_pop_latency_ms"] = _f(r.get("pop_ping_latency_ms"))
        dl, ul = _f(r.get("downlink_throughput_bps")), _f(r.get("uplink_throughput_bps"))
        row["dish_dl_mbps"] = None if dl is None else round(dl / 1e6, 3)
        row["dish_ul_mbps"] = None if ul is None else round(ul / 1e6, 3)
    for r in _read(trial / "dish_status.csv"):
        u = _f(r.get("unix"))
        if u is None or int(u) not in R or r.get("ok") != "1":
            continue
        row = R[int(u)]
        row["dish_currently_obstructed"] = r.get("currently_obstructed")
        row["dish_state"] = r.get("state")
        row.setdefault("phase", r.get("phase"))
    tp: Dict[int, Dict[str, List[float]]] = {}
    for r in _read(trial / "throughput_timeline.csv"):
        u, v = _f(r.get("unix")), _f(r.get("mbps_interval"))
        if u is None or v is None or int(u) not in R:
            continue
        tp.setdefault(int(u), {}).setdefault(r.get("kind", ""), []).append(v)
    for k, d in tp.items():
        kind = max(d, key=lambda x: len(d[x]))
        R[k]["tput_kind"] = kind
        R[k]["tput_mbps"] = round(float(np.mean(d[kind])), 3)
    for r in sat_rows:
        u = _f(r.get("unix"))
        if u is None or int(u) not in R:
            continue
        for k in ("n_vis", "n_fov", "n_fov_clear", "n_fov_blocked", "n_fov_unobserved", "n_fov_clear_dyn",
                  "n_fov_clear_map",
                  "frac_fov_clear", "best_clear_el_deg"):
            R[int(u)][k] = _f(r.get(k))
    for r in _read(trial / "lidar_status.csv"):
        u = _f(r.get("unix"))
        if u is None or int(u) not in R:
            continue
        row = R[int(u)]
        row["lidar_blocked25_pct"] = _f(r.get("blocked25_win_pct"))
        row["lidar_blocked_fov_pct"] = _f(r.get("blocked_fov_win_pct"))
        row["lidar_tilt_deg"] = _f(r.get("tilt_deg"))
        row["lidar_acc_std_ms2"] = _f(r.get("acc_std_ms2"))
    return [R[k] for k in sorted(R)]


def _mean(v: List[Optional[float]], n: int = 2) -> Optional[float]:
    v = [x for x in v if x is not None]
    return round(float(np.mean(v)), n) if v else None


def _slots(rows: List[Dict[str, Any]], s: Dict[str, Any], out: Dict[str, Any]) -> List[Dict[str, Any]]:
    by: Dict[int, List[Dict[str, Any]]] = {}
    for r in rows:
        by.setdefault(r["slot"], []).append(r)
    slots = []
    for k, rs in sorted(by.items()):
        if len(rs) < 10:
            continue  # partial slot at the start / end
        sent = sum(r.get("gw_sent") or 0 for r in rs)
        lost = sum(r.get("gw_lost") or 0 for r in rs)
        rtt = [r["gw_rtt_ms"] for r in rs if r.get("gw_rtt_ms") is not None]
        drop = [r["dish_drop_rate"] for r in rs if r.get("dish_drop_rate") is not None]
        down = [r["tput_mbps"] for r in rs if str(r.get("tput_kind", "")).startswith("down") and
                not str(r.get("tput_kind")).endswith("_1x")]
        up = [r["tput_mbps"] for r in rs if str(r.get("tput_kind", "")).startswith("up") and
              not str(r.get("tput_kind")).endswith("_1x")]
        ncl = [r.get("n_fov_clear") for r in rs if r.get("n_fov_clear") is not None]
        slots.append({
            "trial_id": s.get("trial_id"), "site_id": s.get("site_id"), "slot": k,
            "start_unix": k * 15 + 12, "time_local": iso_local(k * 15 + 12), "seconds": len(rs),
            "loaded": int(any(str(r.get("phase") or "").startswith(("download", "upload", "image_", "ookla", "openai"))
                              for r in rs)),
            "gw_sent": sent, "gw_loss_pct": round(100 * lost / sent, 2) if sent else None,
            "gw_rtt_median_ms": round(float(np.median(rtt)), 2) if rtt else None,
            "gw_rtt_max_ms": round(float(np.max(rtt)), 2) if rtt else None,
            "dish_drop_mean_pct": round(100 * float(np.mean(drop)), 2) if drop else None,
            "dish_outage_s": sum(1 for d in drop if d >= 1.0) if drop else None,
            "tput_down_median_mbps": round(float(np.median(down)), 2) if len(down) >= 3 else None,
            "tput_up_median_mbps": round(float(np.median(up)), 2) if len(up) >= 3 else None,
            "n_fov_mean": _mean([r.get("n_fov") for r in rs]),
            "n_fov_clear_mean": _mean(ncl), "n_fov_clear_min": min(ncl) if ncl else None,
            "frac_fov_clear_mean": _mean([r.get("frac_fov_clear") for r in rs], 3),
            "n_fov_clear_map_mean": _mean([r.get("n_fov_clear_map") for r in rs]),
            "best_clear_el_mean": _mean([r.get("best_clear_el_deg") for r in rs], 1),
            "lidar_blocked_fov_mean_pct": _mean([r.get("lidar_blocked_fov_pct") for r in rs]),
            "lidar_open_fov_pct": out.get("lidar_open_fov_pct"),
            "lidar_open_above_25deg_pct": out.get("lidar_open_above_25deg_pct"),
            "sky_open_ratio_pct": s.get("sky_open_ratio_pct"),
        })
    return slots


def _stats(rows: List[Dict[str, Any]], slots: List[Dict[str, Any]]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    # per-second loss and dish drop by number of clear usable satellites
    bins: Dict[str, Dict[str, float]] = {}
    for r in rows:
        b = clear_bin(r.get("n_fov_clear"))
        if b is None:
            continue
        d = bins.setdefault(b, {"sent": 0, "lost": 0, "s": 0, "drop": 0.0, "nd": 0})
        d["s"] += 1
        d["sent"] += r.get("gw_sent") or 0
        d["lost"] += r.get("gw_lost") or 0
        if r.get("dish_drop_rate") is not None:
            d["drop"] += r["dish_drop_rate"]
            d["nd"] += 1
    if bins:
        out["cond_by_clear_sats"] = {
            b: {"seconds": int(bins[b]["s"]),
                "gw_loss_pct": round(100 * bins[b]["lost"] / bins[b]["sent"], 2) if bins[b]["sent"] else None,
                "dish_drop_pct": round(100 * bins[b]["drop"] / bins[b]["nd"], 2) if bins[b]["nd"] else None}
            for b in CLEAR_BINS if b in bins}
        low = [r for r in rows if r.get("n_fov_clear") is not None and r["n_fov_clear"] <= 1]
        hi = [r for r in rows if r.get("n_fov_clear") is not None and r["n_fov_clear"] >= 2]
        for name, grp in (("le1", low), ("ge2", hi)):
            sent = sum(r.get("gw_sent") or 0 for r in grp)
            if sent:
                out[f"cond_loss_clear_{name}_pct"] = round(100 * sum(r.get("gw_lost") or 0 for r in grp) / sent, 2)
    # slot-level rank correlations
    pairs = [(sl["frac_fov_clear_mean"], sl["gw_loss_pct"]) for sl in slots
             if sl.get("frac_fov_clear_mean") is not None and sl.get("gw_loss_pct") is not None]
    if pairs:
        out["cond_rho_slot_fracclear_loss"] = spearman([a for a, _ in pairs], [b for _, b in pairs])
    pairs = [(sl["n_fov_clear_mean"], sl["dish_drop_mean_pct"]) for sl in slots
             if sl.get("n_fov_clear_mean") is not None and sl.get("dish_drop_mean_pct") is not None]
    if pairs:
        out["cond_rho_slot_nclear_dishdrop"] = spearman([a for a, _ in pairs], [b for _, b in pairs])
    pairs = [(sl["n_fov_clear_mean"], sl["tput_down_median_mbps"]) for sl in slots
             if sl.get("n_fov_clear_mean") is not None and sl.get("tput_down_median_mbps") is not None]
    if pairs:
        out["cond_rho_slot_nclear_down"] = spearman([a for a, _ in pairs], [b for _, b in pairs])
    pairs = [(sl["lidar_blocked_fov_mean_pct"], sl["gw_loss_pct"]) for sl in slots
             if sl.get("lidar_blocked_fov_mean_pct") is not None and sl.get("gw_loss_pct") is not None]
    if pairs:
        out["cond_rho_slot_lidardyn_loss"] = spearman([a for a, _ in pairs], [b for _, b in pairs])
    out["cond_slots"] = len(slots)
    return out


# --------------------------------------------------------------------- plots
def _plots(trial: Path, s: Dict[str, Any], out: Dict[str, Any], env: Dict[str, Any],
           sat: Optional[Dict[str, Any]], rows: List[Dict[str, Any]], cfg: Dict[str, Any]) -> None:
    from .analyze import C_BLUE, C_ORANGE, C_AQUA, C_TEXT2, _plt
    figdir = trial / "figures"
    figdir.mkdir(exist_ok=True)
    # 1. sky plot with LiDAR mask and satellite tracks
    if (trial / "lidar_frames.npz").exists() and env:
        from .lidar import SkyGrid, plot_sky
        from .satellites import LidarMask
        lm = LidarMask(trial / "lidar_frames.npz", float(env.get("occupied_threshold", 0.25)))
        z = np.load(trial / "lidar_frames.npz")
        b = z["boresight_lvl"]
        b = None if np.isnan(b).any() else b
        tracks = None
        if sat is not None:
            tracks = []
            blk = sat["blocked"]
            for i in range(len(sat["az"])):
                m = sat["el"][i] >= 0
                if m.sum() < 2:
                    continue
                bb = (blk[i] & m & sat["fov"][i])[m] if blk is not None else np.zeros(m.sum(), bool)
                tracks.append((sat["az"][i][m], sat["el"][i][m], bb))
        plot_sky(figdir / "sky_lidar_sats.png", lm.grid, lm.occ, lm.threshold, lm.heading, b,
                 float(env.get("dish_fov_half_deg", 55)), env, tracks,
                 title="LiDAR sky mask + Starlink tracks (orange = in dish FOV but blocked)", obs=lm.obs)
    if not rows:
        return
    plt = _plt()
    t0 = rows[0]["unix"]
    x = [(r["unix"] - t0) / 60 for r in rows]
    has_sat = any(r.get("n_fov") is not None for r in rows)
    # 2. timeline
    fig, axes = plt.subplots(3, 1, figsize=(10, 7), sharex=True, gridspec_kw={"height_ratios": [2, 2, 2]})
    ax = axes[0]
    if has_sat:
        ax.step(x, [r.get("n_fov") or 0 for r in rows], where="mid", color=C_TEXT2, lw=1, label="usable (in FOV)")
        if any(r.get("n_fov_clear") is not None for r in rows):
            ax.step(x, [r.get("n_fov_clear") or 0 for r in rows], where="mid", color=C_BLUE, lw=1.4,
                    label="usable & clear (LiDAR)")
        if any(r.get("n_fov_clear_map") is not None for r in rows):
            ax.step(x, [r.get("n_fov_clear_map") or 0 for r in rows], where="mid", color=C_AQUA, lw=1,
                    label="usable & clear (dish map)")
        ax.legend(loc="upper right", fontsize=7)
    ax.set_ylabel("satellites")
    ax.set_title("Satellite availability vs network condition")
    ax = axes[1]
    ax.fill_between(x, [100 * (r.get("gw_loss") or 0) for r in rows], step="mid", color=C_ORANGE, lw=0,
                    alpha=0.8, label="gateway loss %")
    ax.plot(x, [100 * r["dish_drop_rate"] if r.get("dish_drop_rate") is not None else np.nan for r in rows],
            color=C_TEXT2, lw=0.8, label="dish drop %")
    lb = [r.get("lidar_blocked_fov_pct") for r in rows]
    if any(v is not None for v in lb):
        ax.plot(x, [np.nan if v is None else v for v in lb], color=C_AQUA, lw=1, label="LiDAR blocked in FOV %")
    ax.set_ylim(0, 100)
    ax.set_ylabel("%")
    ax.legend(loc="upper right", fontsize=7)
    ax = axes[2]
    ax.scatter(x, [r["tput_mbps"] if r.get("tput_mbps") is not None else np.nan for r in rows], s=4,
               color=C_BLUE, label="throughput test Mbps")
    ax.plot(x, [r["gw_rtt_ms"] if r.get("gw_rtt_ms") is not None else np.nan for r in rows], color=C_ORANGE,
            lw=0.8, label="gateway RTT ms")
    ax.set_xlabel("minutes since trial start")
    ax.legend(loc="upper right", fontsize=7)
    fig.tight_layout()
    fig.savefig(figdir / "conditions_timeline.png", dpi=110)
    plt.close(fig)
    # 3. loss by number of clear satellites
    cb = out.get("cond_by_clear_sats")
    if cb:
        fig, ax = plt.subplots(figsize=(7, 3.8))
        keys = [k for k in CLEAR_BINS if k in cb]
        xs = np.arange(len(keys))
        lv = [cb[k]["gw_loss_pct"] or 0 for k in keys]
        dv = [cb[k]["dish_drop_pct"] or 0 for k in keys]
        ax.bar(xs - 0.2, lv, width=0.38, color=C_ORANGE, label="gateway loss %")
        ax.bar(xs + 0.2, dv, width=0.38, color=C_BLUE, label="dish drop %")
        for i, k in enumerate(keys):
            ax.annotate(f"n={cb[k]['seconds']}s", (xs[i], max(lv[i], dv[i])), ha="center", va="bottom",
                        fontsize=7, color=C_TEXT2, xytext=(0, 2), textcoords="offset points")
        ax.set_xticks(xs, keys)
        ax.set_xlabel("usable satellites not blocked by LiDAR-seen obstacles")
        ax.set_ylabel("%")
        ax.set_title("Loss vs number of clear usable satellites (per second)")
        ax.legend()
        fig.tight_layout()
        fig.savefig(figdir / "loss_vs_clear_sats.png", dpi=110)
        plt.close(fig)


# ------------------------------------------------------------- aggregation
def aggregate_slots(trials: List[Path], out_csv: Path, plot_path: Optional[Path] = None) -> int:
    """Pool the 15-s slot rows of all trials (for cross-site regression)."""
    rows: List[Dict[str, str]] = []
    for t in trials:
        rows += _read(t / "conditions_slot.csv")
    _write(out_csv, SLOT_FIELDS, rows)
    if plot_path is not None and rows:
        pts = [(_f(r["n_fov_clear_mean"]), _f(r["gw_loss_pct"]), _f(r["dish_drop_mean_pct"])) for r in rows]
        pts = [p for p in pts if p[0] is not None and p[1] is not None]
        if len(pts) >= 5:
            from .analyze import C_BLUE, C_ORANGE, C_SURF, _plt
            plt = _plt()
            plot_path.parent.mkdir(parents=True, exist_ok=True)
            fig, axs = plt.subplots(1, 2, figsize=(11, 4))
            xs = np.array([p[0] for p in pts])
            axs[0].scatter(xs + np.random.default_rng(0).uniform(-0.15, 0.15, len(xs)), [p[1] for p in pts],
                           s=10, color=C_BLUE, alpha=0.5, edgecolor=C_SURF, lw=0.5)
            axs[0].set_xlabel("mean clear usable satellites in the 15-s slot")
            axs[0].set_ylabel("gateway loss in slot [%]")
            axs[0].set_title(f"15-s slots, all trials (n = {len(pts)})")
            edges = [0, 1, 2, 3, 4, 6, 100]
            labels, loss, drop, counts = [], [], [], []
            for lo, hi in zip(edges[:-1], edges[1:]):
                g = [p for p in pts if lo <= p[0] < hi]
                if not g:
                    continue
                labels.append(f"{lo}-{hi}" if hi < 100 else f"{lo}+")
                loss.append(float(np.mean([p[1] for p in g])))
                d = [p[2] for p in g if p[2] is not None]
                drop.append(float(np.mean(d)) if d else 0.0)
                counts.append(len(g))
            xx = np.arange(len(labels))
            axs[1].bar(xx - 0.2, loss, width=0.38, color=C_ORANGE, label="gateway loss %")
            axs[1].bar(xx + 0.2, drop, width=0.38, color=C_BLUE, label="dish drop %")
            for i, c in enumerate(counts):
                axs[1].annotate(f"n={c}", (xx[i], max(loss[i], drop[i])), ha="center", va="bottom", fontsize=7,
                                xytext=(0, 2), textcoords="offset points")
            axs[1].set_xticks(xx, labels)
            axs[1].set_xlabel("mean clear usable satellites (binned)")
            axs[1].set_ylabel("mean %")
            axs[1].set_title("Loss by satellite availability")
            axs[1].legend()
            fig.tight_layout()
            fig.savefig(plot_path, dpi=110)
            plt.close(fig)
    return len(rows)

