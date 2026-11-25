"""Per-trial analysis (summary.json, report.md, figures) and the cross-trial
aggregate (results/summary.csv, results/README.md, results/plots/)."""
from __future__ import annotations

import csv
import math
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import numpy as np

from .common import RESULTS_DIR, TRIALS_DIR, read_json, write_json

# ------------------------------------------------------------------ styling
C_BLUE, C_ORANGE, C_AQUA = "#2a78d6", "#eb6834", "#1baf7a"
C_TEXT, C_TEXT2, C_GRID, C_SURF = "#0b0b0b", "#52514e", "#e4e3df", "#fcfcfb"
C_SHADE_DOWN, C_SHADE_UP = "#2a78d61a", "#eb68341a"

GW_LABELS = ("starlink_gw", "cloudflare", "google_dns")
INET_LABELS = ("cloudflare", "google_dns", "cloudflare_tcp")

# Provisional thresholds for the disaster-survey assistant use case
# (see docs/DATA_DICTIONARY.md). Edit here if the team agrees on others.
VERDICT_RULES = [
    ("A 快適", dict(img3=3.0, loss=1.0, outage=2.0, p95=150.0)),
    ("B 実用可", dict(img3=10.0, loss=5.0, outage=30.0, p95=400.0)),
    ("C 制約あり(写真は可だが遅い/途切れる)", dict(img3=30.0, loss=20.0, outage=120.0, p95=2000.0)),
]


def _plt():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({
        "figure.facecolor": C_SURF, "axes.facecolor": C_SURF, "savefig.facecolor": C_SURF,
        "axes.edgecolor": C_GRID, "axes.labelcolor": C_TEXT2, "axes.titlecolor": C_TEXT,
        "xtick.color": C_TEXT2, "ytick.color": C_TEXT2, "grid.color": C_GRID,
        "axes.grid": True, "grid.linewidth": 0.8, "axes.spines.top": False,
        "axes.spines.right": False, "font.size": 9, "axes.titlesize": 10,
        "axes.titleweight": "bold", "legend.frameon": False, "lines.linewidth": 2,
    })
    return plt


# ---------------------------------------------------------------- CSV utils
def read_csv(path: Path) -> List[Dict[str, str]]:
    if not path.exists():
        return []
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def fnum(v: Any) -> Optional[float]:
    if v in (None, ""):
        return None
    try:
        x = float(v)
        return None if math.isnan(x) else x
    except (TypeError, ValueError):
        return None


def pct(a: Iterable[float], q: float) -> Optional[float]:
    arr = np.asarray([x for x in a if x is not None], dtype=float)
    return round(float(np.percentile(arr, q)), 2) if arr.size else None


def med(a: Iterable[Optional[float]]) -> Optional[float]:
    return pct(a, 50)


def rnd(v: Optional[float], n: int = 2) -> Optional[float]:
    return None if v is None else round(float(v), n)


def is_loaded(phase: str) -> bool:
    return phase.startswith(("download", "upload", "image_", "ookla", "openai"))


# ----------------------------------------------------------------- analysis
def ping_stats(rows: List[Dict[str, str]]) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    by: Dict[str, List[Dict[str, str]]] = {}
    for r in rows:
        by.setdefault(r["label"], []).append(r)
    for label, rs in by.items():
        rtt = [fnum(r["rtt_ms"]) for r in rs if r["ok"] == "1"]
        idle = [fnum(r["rtt_ms"]) for r in rs if r["ok"] == "1" and r["phase"].startswith("idle")]
        load = [fnum(r["rtt_ms"]) for r in rs if r["ok"] == "1" and is_loaded(r["phase"])]
        n = len(rs)
        lost = sum(1 for r in rs if r["ok"] != "1")
        idle_n = [r for r in rs if r["phase"].startswith("idle")]
        jit = np.abs(np.diff(np.asarray(rtt))) if len(rtt) > 2 else np.array([])
        # Longest run of consecutive losses (in seconds)
        longest, cur, t_start = 0.0, 0, None
        for r in rs:
            if r["ok"] != "1":
                if t_start is None:
                    t_start = fnum(r["unix"])
                cur = fnum(r["unix"]) - t_start
                longest = max(longest, cur)
            else:
                t_start = None
        out[label] = {
            "host": rs[0]["host"], "method": rs[0]["method"], "sent": n, "lost": lost,
            "loss_pct": rnd(100 * lost / n) if n else None,
            "idle_loss_pct": rnd(100 * sum(1 for r in idle_n if r["ok"] != "1") / len(idle_n)) if idle_n else None,
            "rtt_min_ms": rnd(min(rtt)) if rtt else None,
            "rtt_median_ms": med(rtt), "rtt_mean_ms": rnd(np.mean(rtt)) if rtt else None,
            "rtt_p95_ms": pct(rtt, 95), "rtt_p99_ms": pct(rtt, 99),
            "rtt_max_ms": rnd(max(rtt)) if rtt else None,
            "jitter_ms": rnd(float(np.mean(jit))) if jit.size else None,
            "rtt_idle_median_ms": med(idle), "rtt_loaded_median_ms": med(load),
            "rtt_loaded_p95_ms": pct(load, 95),
            "longest_loss_burst_s": rnd(longest, 1),
        }
    return out


def handover_profile(rows: List[Dict[str, str]], label: str) -> Dict[str, Any]:
    """Fold probe results onto the 15-s Starlink reconfiguration cycle."""
    rs = [r for r in rows if r["label"] == label]
    bins: List[List[float]] = [[] for _ in range(15)]
    lost = [0] * 15
    total = [0] * 15
    for r in rs:
        ph = fnum(r["ho_phase_s"])
        if ph is None:
            continue
        b = min(int(ph), 14)
        total[b] += 1
        if r["ok"] == "1":
            bins[b].append(fnum(r["rtt_ms"]))
        else:
            lost[b] += 1
    medians = [med(b) for b in bins]
    p95s = [pct(b, 95) for b in bins]
    loss = [rnd(100 * l / t) if t else None for l, t in zip(lost, total)]
    valid = [m for m in medians if m is not None]
    overall = med([x for b in bins for x in b])
    spike = None
    if medians[0] is not None and overall is not None:
        spike = rnd(max(m for m in medians[:2] if m is not None) - overall)
    loss_first2 = sum(lost[:2]) / max(1, sum(total[:2])) * 100
    loss_rest = sum(lost[2:]) / max(1, sum(total[2:])) * 100
    return {"label": label, "median_ms": medians, "p95_ms": p95s, "loss_pct": loss,
            "samples": total, "overall_median_ms": overall,
            "spike_after_boundary_ms": spike,
            "loss_first2s_pct": rnd(loss_first2), "loss_rest_pct": rnd(loss_rest),
            "valid_bins": len(valid)}


def dish_stats(hist: List[Dict[str, str]], status: List[Dict[str, str]],
               t0: float, t1: float) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    seen = set()
    h = []
    for r in hist:
        c = r.get("counter")
        u = fnum(r["unix"])
        if c in seen or u is None or u < t0 - 1 or u > t1 + 1:
            continue
        seen.add(c)
        h.append(r)
    if h:
        drop = [fnum(r["pop_ping_drop_rate"]) or 0.0 for r in h]
        lat = [fnum(r["pop_ping_latency_ms"]) for r in h]
        dl = [(fnum(r["downlink_throughput_bps"]) or 0) / 1e6 for r in h]
        ul = [(fnum(r["uplink_throughput_bps"]) or 0) / 1e6 for r in h]
        pw = [fnum(r["power_w"]) for r in h if fnum(r["power_w"])]
        out.update({
            "dish_hist_samples": len(h),
            "dish_outage_s": int(sum(1 for d in drop if d >= 1.0)),
            "dish_drop_mean_pct": rnd(100 * float(np.mean(drop))),
            "dish_seconds_with_drop": int(sum(1 for d in drop if d > 0)),
            "dish_pop_latency_median_ms": med(lat), "dish_pop_latency_p95_ms": pct(lat, 95),
            "dish_dl_peak_mbps": rnd(max(dl)), "dish_ul_peak_mbps": rnd(max(ul)),
            "dish_power_mean_w": rnd(float(np.mean(pw)), 1) if pw else None,
        })
    ok = [r for r in status if r.get("ok") == "1"]
    if ok:
        last = ok[-1]
        states: Dict[str, int] = {}
        for r in ok:
            states[r["state"]] = states.get(r["state"], 0) + 1
        obs = [r for r in ok if r.get("currently_obstructed") == "1"]
        alerts = sorted({a for r in ok for a in (r.get("active_alerts") or "").split(";") if a})
        out.update({
            "dish_fraction_obstructed": fnum(last.get("fraction_obstructed")),
            "dish_currently_obstructed_pct": rnd(100 * len(obs) / len(ok)),
            "dish_states": states,
            "dish_azimuth": fnum(last.get("direction_azimuth")),
            "dish_elevation": fnum(last.get("direction_elevation")),
            "dish_obstruction_duration_s": fnum(last.get("obstruction_duration")),
            "dish_obstruction_interval_s": fnum(last.get("obstruction_interval")),
            "dish_alerts": alerts,
            "dish_status_samples": len(ok),
        })
    return out


def verdict(s: Dict[str, Any]) -> str:
    img3 = s.get("image_up_3MB_s")
    loss = s.get("gw_loss_pct")
    outage = s.get("dish_outage_per10min_s")
    p95 = s.get("gw_rtt_p95_ms")
    if img3 is None:
        return "判定不可(画像テスト失敗)"
    for name, th in VERDICT_RULES:
        if (img3 <= th["img3"] and (loss is None or loss <= th["loss"])
                and (outage is None or outage <= th["outage"]) and (p95 is None or p95 <= th["p95"])):
            return name
    return "D 困難"


def analyze_trial(trial: Path, plots: bool = True) -> Dict[str, Any]:
    trial = Path(trial)
    meta = read_json(trial / "metadata.json", {}) or {}
    md = meta.get("metadata", {})
    t0 = meta.get("start_unix") or 0
    t1 = meta.get("end_unix") or 1e12

    ping = read_csv(trial / "ping.csv")
    hist = read_csv(trial / "dish_history.csv")
    status = read_csv(trial / "dish_status.csv")
    tp = read_csv(trial / "tests_throughput.csv")
    img = read_csv(trial / "tests_image.csv")
    web = read_csv(trial / "tests_web_latency.csv")
    oai = read_csv(trial / "tests_openai.csv")
    ook = read_csv(trial / "tests_ookla.csv")
    wifi = read_csv(trial / "wifi.csv")
    obs_meta = read_json(trial / "obstruction_map_meta.json", {}) or {}

    s: Dict[str, Any] = {
        "trial_id": meta.get("trial_id", trial.name),
        "start_local": meta.get("start_local"), "duration_s": meta.get("duration_s"),
        "aborted": meta.get("aborted"), "quick": meta.get("quick"),
        "operator": md.get("operator"), "site_id": md.get("site_id"), "site_name": md.get("site_name"),
        "sky_open_ratio_pct": md.get("sky_open_ratio_pct"), "sky_open_method": md.get("sky_open_method"),
        "obstruction_type": md.get("obstruction_type"), "obstruction_detail": md.get("obstruction_detail"),
        "weather": md.get("weather"), "dish_mount": md.get("dish_mount"),
        "map_reset": md.get("map_reset"), "power_source": md.get("power_source"),
        "connection": md.get("connection"), "pc_distance_m": md.get("pc_distance_m"),
        "latitude": md.get("latitude"), "longitude": md.get("longitude"), "notes": md.get("notes"),
        "dish_hardware": (meta.get("dish_start") or {}).get("hardware_version"),
        "dish_software": (meta.get("dish_start") or {}).get("software_version"),
        "ntp_offset_s": (meta.get("ntp") or {}).get("offset_s"),
    }
    loc = ((meta.get("dish_end") or {}).get("location") or {})
    if s["latitude"] is None and loc.get("latitude") is not None:
        s["latitude"], s["longitude"] = rnd(loc["latitude"], 4), rnd(loc["longitude"], 4)
    if obs_meta:
        s["dish_open_ratio_map"] = rnd(obs_meta.get("dish_open_ratio"), 4)
        s["dish_map_valid_cells"] = obs_meta.get("valid_cells")

    # ping
    ps = ping_stats(ping)
    s["ping"] = ps
    # Skip a target that (almost) never answers, e.g. a CGNAT gateway that
    # filters ICMP but let one stray reply through: it is not a link measure.
    gw = next((ps[l] for l in GW_LABELS if l in ps and ps[l]["rtt_median_ms"] is not None
               and (ps[l].get("loss_pct") or 0) < 50), None)
    inet = next((ps[l] for l in INET_LABELS if l in ps and ps[l]["rtt_median_ms"] is not None), None)
    if gw:
        s.update({"gw_label": next(l for l in GW_LABELS if ps.get(l) is gw),
                  "gw_rtt_median_ms": gw["rtt_median_ms"], "gw_rtt_p95_ms": gw["rtt_p95_ms"],
                  "gw_loss_pct": gw["loss_pct"], "gw_jitter_ms": gw["jitter_ms"],
                  "gw_rtt_idle_median_ms": gw["rtt_idle_median_ms"],
                  "gw_rtt_loaded_median_ms": gw["rtt_loaded_median_ms"],
                  "gw_longest_loss_burst_s": gw["longest_loss_burst_s"]})
    if inet:
        s.update({"inet_rtt_median_ms": inet["rtt_median_ms"], "inet_loss_pct": inet["loss_pct"]})
    if "dish_local" in ps:
        s["wifi_hop_rtt_median_ms"] = ps["dish_local"]["rtt_median_ms"]
        s["wifi_hop_loss_pct"] = ps["dish_local"]["loss_pct"]
    ho_label = s.get("gw_label")
    if ho_label:
        s["handover"] = handover_profile(ping, ho_label)
        s["handover_spike_ms"] = s["handover"]["spike_after_boundary_ms"]
        s["handover_loss_first2s_pct"] = s["handover"]["loss_first2s_pct"]
        s["handover_loss_rest_pct"] = s["handover"]["loss_rest_pct"]

    # dish
    s.update(dish_stats(hist, status, t0, t1))
    if s.get("dish_outage_s") is not None and s.get("dish_hist_samples"):
        s["dish_outage_per10min_s"] = rnd(s["dish_outage_s"] / s["dish_hist_samples"] * 600, 1)

    # throughput
    for kind in ("download_multi", "download_single", "upload_multi", "upload_single"):
        rs = [r for r in tp if r["kind"] == kind and r["success"] == "1"]
        vals = [fnum(r["mbps_steady"]) or fnum(r["mbps"]) for r in rs]
        vals = [v for v in vals if v is not None]
        if vals:
            s[f"{kind}_mbps"] = rnd(float(np.mean(vals)))
            s[f"{kind}_mbps_min"] = rnd(min(vals))
            lows = [fnum(r["mbps_min_1s"]) for r in rs if fnum(r["mbps_min_1s"]) is not None]
            s[f"{kind}_dip_mbps"] = rnd(min(lows)) if lows else None
    servers = {r["server"] for r in tp if r.get("server")}
    s["speed_server"] = ",".join(sorted(servers)) or None

    # images
    sizes = sorted({fnum(r["size_bytes"]) for r in img if not r["kind"].endswith("_real")} - {None})
    s["images"] = {}
    for size in sizes:
        for d in ("up", "down"):
            rs = [r for r in img if fnum(r["size_bytes"]) == size and r["kind"] == f"image_{d}load"]
            if not rs:
                continue
            ok = [fnum(r["duration_s"]) for r in rs if r["success"] == "1"]
            key = f"{size / 1e6:g}MB_{d}"
            s["images"][key] = {"n": len(rs), "ok": len(ok), "median_s": med(ok), "max_s": rnd(max(ok)) if ok else None}
    up3 = s["images"].get("3MB_up")
    if up3 is None:  # nearest size to 3 MB
        ups = [(abs(float(k.split("MB")[0]) - 3), v) for k, v in s["images"].items() if k.endswith("_up")]
        up3 = min(ups, key=lambda x: x[0])[1] if ups else None
    if up3 and up3.get("median_s") is not None:
        s["image_up_3MB_s"] = up3["median_s"]
        s["photos10_3MB_s"] = rnd(up3["median_s"] * 10, 1)
    if s["images"].get("1MB_up", {}).get("median_s") is not None:
        s["image_up_1MB_s"] = s["images"]["1MB_up"]["median_s"]
    img_all = [r for r in img]
    if img_all:
        s["image_success_pct"] = rnd(100 * sum(1 for r in img_all if r["success"] == "1") / len(img_all))
    real = [fnum(r["duration_s"]) for r in img if r["kind"].endswith("_real") and r["success"] == "1"]
    if real:
        s["real_photo_upload_median_s"] = med(real)

    # web latency
    s["web"] = {}
    for host in sorted({r["host"] for r in web}):
        rs = [r for r in web if r["host"] == host and r["success"] == "1"]
        s["web"][host] = {k: med([fnum(r[k]) for r in rs]) for k in ("dns_ms", "tcp_ms", "tls_ms", "ttfb_ms", "total_ms")}
    if "api.openai.com" in s["web"]:
        s["openai_https_setup_ms"] = s["web"]["api.openai.com"]["total_ms"]

    # OpenAI
    ok = [r for r in oai if r["success"] == "1"]
    if oai:
        s["openai_success"] = f"{len(ok)}/{len(oai)}"
        s["openai_model"] = oai[0].get("model")
    if ok:
        s["openai_ttft_ms"] = med([fnum(r["ttft_ms"]) for r in ok])
        s["openai_total_s"] = med([fnum(r["duration_s"]) for r in ok])

    # Ookla
    ok = [r for r in ook if r["success"] == "1"]
    if ok:
        s["ookla_download_mbps"] = med([fnum(r["download_mbps"]) for r in ok])
        s["ookla_upload_mbps"] = med([fnum(r["upload_mbps"]) for r in ok])
        s["ookla_ping_ms"] = med([fnum(r["ping_ms"]) for r in ok])
        s["ookla_server"] = ok[0].get("server")

    # Wi-Fi
    sig = [fnum(r.get("signal_pct")) for r in wifi]
    if any(v is not None for v in sig):
        s["wifi_signal_median_pct"] = med(sig)
        s["wifi_rx_median_mbps"] = med([fnum(r.get("rx_mbps")) for r in wifi])
        s["wifi_band"] = next((r.get("band") for r in wifi if r.get("band")), None)

    s["verdict"] = verdict(s)

    # LiDAR environment + satellite geometry joined with the measurements
    try:
        from . import conditions
        from .common import load_config
        s.update(conditions.analyze(trial, s, meta, load_config(), plots))
    except Exception as e:  # noqa: BLE001
        print(f"  conditions error: {e.__class__.__name__}: {e}")
    write_json(trial / "summary.json", s)
    if plots:
        try:
            make_trial_plots(trial, s, ping, hist, tp, img, t0)
        except Exception as e:  # noqa: BLE001
            print(f"  plot error: {e.__class__.__name__}: {e}")
    write_trial_report(trial, s, meta)
    return s


# -------------------------------------------------------------------- plots
def _phase_spans(trial: Path, t0: float) -> List[Tuple[float, float, str]]:
    ev = read_csv(trial / "events.csv")
    spans, cur = [], None
    for r in ev:
        if r["event"] == "phase_start":
            cur = (fnum(r["unix"]), r["phase"])
        elif r["event"] == "phase_end" and cur and r["phase"] == cur[1]:
            spans.append(((cur[0] - t0) / 60, (fnum(r["unix"]) - t0) / 60, cur[1]))
            cur = None
    return spans


def _shade(ax, spans):
    for a, b, name in spans:
        if name.startswith("download"):
            ax.axvspan(a, b, color=C_SHADE_DOWN, lw=0)
        elif name.startswith("upload"):
            ax.axvspan(a, b, color=C_SHADE_UP, lw=0)


def make_trial_plots(trial: Path, s: Dict[str, Any], ping, hist, tp, img, t0: float) -> None:
    plt = _plt()
    spans = _phase_spans(trial, t0)
    figdir = trial / "figures"
    figdir.mkdir(exist_ok=True)

    # 1. timeline -------------------------------------------------------
    fig, axes = plt.subplots(3, 1, figsize=(10, 7.5), sharex=True,
                             gridspec_kw={"height_ratios": [3, 2, 1.2]})
    ax = axes[0]
    tl_labels = list(dict.fromkeys([s.get("gw_label") or "starlink_gw", "cloudflare"]))
    for label, color in zip(tl_labels, (C_BLUE, C_ORANGE)):
        rs = [r for r in ping if r["label"] == label]
        x = [(fnum(r["unix"]) - t0) / 60 for r in rs if r["ok"] == "1"]
        y = [fnum(r["rtt_ms"]) for r in rs if r["ok"] == "1"]
        if x:
            ax.scatter(x, y, s=3, color=color, label=f"{label} RTT", alpha=0.7, lw=0)
        xl = [(fnum(r["unix"]) - t0) / 60 for r in rs if r["ok"] != "1"]
        if xl:
            ax.scatter(xl, [0] * len(xl), marker="|", s=40, color=color, alpha=0.9)
    p99 = s.get("gw_rtt_p95_ms")
    if p99:
        ax.set_ylim(0, max(150, min(p99 * 3, 1500)))
    ax.set_ylabel("RTT [ms]")
    ax.set_title("Latency (ticks at 0 = lost probe). Shaded: blue=download test, orange=upload test")
    ax.legend(loc="upper right", markerscale=4)
    _shade(ax, spans)

    ax = axes[1]
    if hist:
        hx = [(fnum(r["unix"]) - t0) / 60 for r in hist]
        ax.plot(hx, [(fnum(r["downlink_throughput_bps"]) or 0) / 1e6 for r in hist], color=C_BLUE,
                lw=1.2, label="dish downlink")
        ax.plot(hx, [(fnum(r["uplink_throughput_bps"]) or 0) / 1e6 for r in hist], color=C_ORANGE,
                lw=1.2, label="dish uplink")
        ax.legend(loc="upper right")
    ax.set_ylabel("Mbps (dish 1 Hz)")
    _shade(ax, spans)

    ax = axes[2]
    if hist:
        ax.fill_between(hx, [100 * (fnum(r["pop_ping_drop_rate"]) or 0) for r in hist], step="mid",
                        color=C_ORANGE, lw=0, alpha=0.8)
    ax.set_ylim(0, 100)
    ax.set_ylabel("dish drop %")
    ax.set_xlabel("minutes since trial start")
    _shade(ax, spans)
    fig.tight_layout()
    fig.savefig(figdir / "timeline.png", dpi=110)
    plt.close(fig)

    # 2. 15-s handover cycle ---------------------------------------------
    ho = s.get("handover")
    if ho and ho["valid_bins"] >= 10:
        fig, (a1, a2) = plt.subplots(2, 1, figsize=(7, 5), sharex=True,
                                     gridspec_kw={"height_ratios": [2, 1]})
        x = np.arange(15) + 0.5
        m = [np.nan if v is None else v for v in ho["median_ms"]]
        p = [np.nan if v is None else v for v in ho["p95_ms"]]
        a1.plot(x, m, color=C_BLUE, marker="o", ms=4, label="median")
        a1.plot(x, p, color=C_ORANGE, marker="o", ms=4, label="p95")
        a1.set_ylabel("RTT [ms]")
        a1.set_title(f"RTT vs time since Starlink 15 s boundary (:12/:27/:42/:57) - {ho['label']}")
        a1.legend()
        a2.bar(x, [0 if v is None else v for v in ho["loss_pct"]], width=0.8, color=C_ORANGE)
        a2.set_ylabel("loss %")
        a2.set_xlabel("seconds after boundary")
        a2.set_xticks(range(0, 16, 3))
        fig.tight_layout()
        fig.savefig(figdir / "handover_cycle.png", dpi=110)
        plt.close(fig)

    # 3. RTT CDF ----------------------------------------------------------
    fig, ax = plt.subplots(figsize=(7, 4))
    colors = [C_BLUE, C_ORANGE, C_AQUA]
    i = 0
    for label in ("starlink_gw", "cloudflare", "dish_local"):
        y = sorted(fnum(r["rtt_ms"]) for r in ping if r["label"] == label and r["ok"] == "1")
        if y:
            ax.plot(y, np.linspace(0, 1, len(y)), color=colors[i], label=label)
            i += 1
    ax.set_xscale("log")
    ax.set_xlabel("RTT [ms] (log)")
    ax.set_ylabel("cumulative fraction")
    ax.set_title("RTT distribution")
    ax.legend()
    fig.tight_layout()
    fig.savefig(figdir / "rtt_cdf.png", dpi=110)
    plt.close(fig)

    # 4. images -----------------------------------------------------------
    imgs = s.get("images") or {}
    if imgs:
        sizes = sorted({float(k.split("MB")[0]) for k in imgs})
        fig, ax = plt.subplots(figsize=(7, 4))
        w = 0.38
        xs = np.arange(len(sizes))
        for j, (d, color) in enumerate((("up", C_ORANGE), ("down", C_BLUE))):
            vals = [(imgs.get(f"{sz:g}MB_{d}") or {}).get("median_s") for sz in sizes]
            if any(v is not None for v in vals):
                bars = ax.bar(xs + (j - 0.5) * w, [v or 0 for v in vals], width=w - 0.04, color=color,
                              label="upload" if d == "up" else "download")
                for b, v in zip(bars, vals):
                    if v is not None:
                        ax.annotate(f"{v:.2f}s" if v < 1 else f"{v:.1f}s", (b.get_x() + b.get_width() / 2, b.get_height()),
                                    ha="center", va="bottom", fontsize=8, color=C_TEXT2)
        ax.set_xticks(xs, [f"{sz:g} MB" for sz in sizes])
        ax.set_ylabel("seconds (median, new HTTPS connection)")
        ax.set_title("Time to transfer one photo")
        ax.legend()
        fig.tight_layout()
        fig.savefig(figdir / "image_transfer.png", dpi=110)
        plt.close(fig)

    # 5. throughput timeline ---------------------------------------------
    tl = read_csv(trial / "throughput_timeline.csv")
    if tl:
        fig, axs = plt.subplots(1, 2, figsize=(10, 3.6), sharey=False)
        for ax, d, title in ((axs[0], "down", "Download"), (axs[1], "up", "Upload")):
            tests = sorted({r["test_id"] for r in tl if r["kind"].startswith(d)})
            for k, tid in enumerate(tests):
                rs = [r for r in tl if r["test_id"] == tid]
                ax.plot([fnum(r["elapsed_s"]) for r in rs], [fnum(r["mbps_interval"]) for r in rs],
                        lw=1.2, color=[C_BLUE, C_ORANGE, C_AQUA][k % 3] if k < 3 else C_TEXT2,
                        alpha=1 if k < 3 else 0.5, label=tid)
            ax.set_title(f"{title} throughput (250 ms bins)")
            ax.set_xlabel("seconds")
            ax.set_ylabel("Mbps")
            if tests:
                ax.legend(fontsize=7)
        fig.tight_layout()
        fig.savefig(figdir / "throughput_timeline.png", dpi=110)
        plt.close(fig)


# ------------------------------------------------------------------- report
def _v(x, unit: str = "") -> str:
    if x is None or x == "":
        return "–"
    return f"{x}{unit}"


def write_trial_report(trial: Path, s: Dict[str, Any], meta: Dict[str, Any]) -> None:
    L: List[str] = []
    L.append(f"# 試行レポート: {s['trial_id']}\n")
    L.append(f"- 開始: {s.get('start_local')}  / 計測時間: {_v(s.get('duration_s'), ' s')}"
             f"{'  / **中断あり**' if s.get('aborted') else ''}{'  / クイック計測' if s.get('quick') else ''}")
    L.append(f"- 地点: **{_v(s.get('site_id'))}** {s.get('site_name') or ''}  / 計測者: {_v(s.get('operator'))}")
    L.append(f"- 開空率(手入力): **{_v(s.get('sky_open_ratio_pct'), ' %')}** ({_v(s.get('sky_open_method'))})"
             f" / 遮蔽物: {_v(s.get('obstruction_type'))} {s.get('obstruction_detail') or ''}")
    L.append(f"- 天候: {_v(s.get('weather'))} / 設置: {_v(s.get('dish_mount'))} / 接続: {_v(s.get('connection'))}"
             f" / PC距離: {_v(s.get('pc_distance_m'), ' m')}")
    L.append(f"- アンテナ: {_v(s.get('dish_hardware'))} (fw {_v(s.get('dish_software'))})"
             f" / 方位 {_v(s.get('dish_azimuth'))}° 仰角 {_v(s.get('dish_elevation'))}°")
    L.append(f"- PC時計ずれ(NTP): {_v(s.get('ntp_offset_s'), ' s')}")
    if s.get("notes"):
        L.append(f"- メモ: {s['notes']}")
    L.append("")
    L.append(f"## 判定: **{s.get('verdict')}**  (災害調査支援アプリの写真送信を想定した暫定基準)\n")
    L.append("## 主要指標\n")
    L.append("| 指標 | 値 |\n|---|---|")
    rows = [
        ("下り 並列 (Mbps)", s.get("download_multi_mbps")), ("上り 並列 (Mbps)", s.get("upload_multi_mbps")),
        ("下り 単一接続 (Mbps)", s.get("download_single_mbps")), ("上り 単一接続 (Mbps)", s.get("upload_single_mbps")),
        ("下り 最低1秒区間 (Mbps)", s.get("download_multi_dip_mbps")),
        ("上り 最低1秒区間 (Mbps)", s.get("upload_multi_dip_mbps")),
        ("写真1MB 送信 (s)", s.get("image_up_1MB_s")), ("写真3MB 送信 (s)", s.get("image_up_3MB_s")),
        ("写真3MB×10枚 送信目安 (s)", s.get("photos10_3MB_s")), ("画像テスト成功率 (%)", s.get("image_success_pct")),
        ("実写真 送信 中央値 (s)", s.get("real_photo_upload_median_s")),
        (f"遅延 中央値 ({s.get('gw_label')}, ms)", s.get("gw_rtt_median_ms")),
        ("遅延 p95 (ms)", s.get("gw_rtt_p95_ms")), ("ジッタ (ms)", s.get("gw_jitter_ms")),
        ("遅延 無負荷時 中央値 (ms)", s.get("gw_rtt_idle_median_ms")),
        ("遅延 負荷時 中央値 (ms)", s.get("gw_rtt_loaded_median_ms")),
        ("パケットロス (%)", s.get("gw_loss_pct")), ("最長連続ロス (s)", s.get("gw_longest_loss_burst_s")),
        ("インターネット(1.1.1.1) 遅延中央値 (ms)", s.get("inet_rtt_median_ms")),
        ("Wi-Fi区間(PC→アンテナ) 遅延 (ms)", s.get("wifi_hop_rtt_median_ms")),
        ("15秒境界直後の遅延増 (ms)", s.get("handover_spike_ms")),
        ("ロス率 境界後2秒 / その他 (%)", f"{_v(s.get('handover_loss_first2s_pct'))} / {_v(s.get('handover_loss_rest_pct'))}"),
        ("アンテナ: 完全断 (s)", s.get("dish_outage_s")), ("アンテナ: 完全断 10分換算 (s)", s.get("dish_outage_per10min_s")),
        ("アンテナ: ロス平均 (%)", s.get("dish_drop_mean_pct")),
        ("アンテナ: PoP遅延 中央値 (ms)", s.get("dish_pop_latency_median_ms")),
        ("アンテナ: 遮蔽率 fraction_obstructed", s.get("dish_fraction_obstructed")),
        ("アンテナ: 遮蔽中サンプル (%)", s.get("dish_currently_obstructed_pct")),
        ("アンテナ: 障害物マップ 開空比", s.get("dish_open_ratio_map")),
        ("アンテナ: 消費電力 平均 (W)", s.get("dish_power_mean_w")),
        ("OpenAI 画像解析 初回応答 TTFT (ms)", s.get("openai_ttft_ms")),
        ("OpenAI 画像解析 全体 (s)", s.get("openai_total_s")),
        ("api.openai.com HTTPS接続確立 (ms)", s.get("openai_https_setup_ms")),
        ("Ookla 下り/上り (Mbps)", f"{_v(s.get('ookla_download_mbps'))} / {_v(s.get('ookla_upload_mbps'))}"),
        ("Wi-Fi 信号 (%) / 受信リンク速度 (Mbps)", f"{_v(s.get('wifi_signal_median_pct'))} / {_v(s.get('wifi_rx_median_mbps'))}"),
        ("速度試験サーバ", s.get("speed_server")),
    ]
    for k, v in rows:
        L.append(f"| {k} | {_v(v)} |")
    if s.get("dish_alerts"):
        L.append(f"\nアンテナ警告: `{', '.join(s['dish_alerts'])}`")
    if s.get("images"):
        L.append("\n## 写真サイズ別 転送時間 (中央値, 秒)\n")
        L.append("| サイズ | 方向 | 成功/回数 | 中央値 s | 最大 s |\n|---|---|---|---|---|")
        for k, v in s["images"].items():
            size, d = k.rsplit("_", 1)
            L.append(f"| {size} | {'送信' if d == 'up' else '受信'} | {v['ok']}/{v['n']} | {_v(v['median_s'])} | {_v(v['max_s'])} |")
    if s.get("web"):
        L.append("\n## HTTPS 接続時間の内訳 (中央値, ms)\n")
        L.append("| ホスト | DNS | TCP | TLS | TTFB | 合計 |\n|---|---|---|---|---|---|")
        for h, v in s["web"].items():
            L.append(f"| {h} | {_v(v['dns_ms'])} | {_v(v['tcp_ms'])} | {_v(v['tls_ms'])} | {_v(v['ttfb_ms'])} | {_v(v['total_ms'])} |")
    L += _lidar_sat_report(s)
    figs = [("timeline.png", "時系列 (遅延・アンテナ通信量・ロス)"),
            ("handover_cycle.png", "15秒周期で折り返した遅延とロス"),
            ("throughput_timeline.png", "スループットの時間変化"),
            ("image_transfer.png", "写真1枚の転送時間"),
            ("rtt_cdf.png", "遅延の累積分布"),
            ("sky_lidar_sats.png", "LiDAR の遮蔽マスクと衛星の軌跡 (北が上・東が右, 中心=天頂, ★=アンテナ指向, 破線=アンテナ視野)"),
            ("conditions_timeline.png", "使える衛星数と通信状態の時系列"),
            ("loss_vs_clear_sats.png", "遮蔽されていない衛星数別のロス率")]
    L.append("\n## 図\n")
    for f, cap in figs:
        if (trial / "figures" / f).exists():
            L.append(f"### {cap}\n\n![{cap}](figures/{f})\n")
    if (trial / "obstruction_map.png").exists():
        L.append("### アンテナの障害物マップ (白=遮蔽なし, 赤=遮蔽, 灰=データなし)\n\n"
                 "![obstruction map](obstruction_map.png)\n")
    for f in sorted(trial.glob("sky_*overlay*.png")):
        L.append(f"### 全天写真の空領域判定\n\n![sky](./{f.name})\n")
    L.append("\n## ファイル\n")
    for f in sorted(trial.iterdir()):
        if f.is_file() and f.name != "report.md":
            L.append(f"- [`{f.name}`]({f.name}) ({f.stat().st_size / 1024:.0f} kB)")
    L.append("\n各列の意味は [docs/DATA_DICTIONARY.md](../../../docs/DATA_DICTIONARY.md) を参照。")
    (trial / "report.md").write_text("\n".join(L) + "\n", encoding="utf-8")


def _lidar_sat_report(s: Dict[str, Any]) -> List[str]:
    L: List[str] = []
    if any(k.startswith("lidar_") for k in s):
        L.append("\n## LiDAR による周辺環境\n")
        L.append("| 指標 | 値 |\n|---|---|")
        if s.get("lidar_note"):
            L.append(f"> {s['lidar_note']}\n")
        for k, label in (("lidar_source", "センサ"), ("lidar_mount", "設置 (dish_center=アンテナ面中央)"),
                         ("lidar_capture", "取得方法 (pre_trial_scan=計測前にスキャンして LiDAR を外した)"),
                         ("lidar_scan_to_trial_min", "スキャン終了から計測開始まで (分)"),
                         ("lidar_scan_dish_moved_deg", "スキャン時と計測時のアンテナ向きの差 (°)"),
                         ("lidar_scan_s", "記録秒数"),
                         ("lidar_open_sky_pct", "開空率 (立体角, 仰角0°以上, %)"),
                         ("lidar_open_ratio_pct", "開空率 (魚眼写真と同じ面積定義, %)"),
                         ("lidar_open_above_25deg_pct", "仰角25°以上の開空率 (%)"),
                         ("lidar_open_fov_pct", "アンテナ視野内(仰角25°以上)の開空率 (%)"),
                         ("lidar_porous_above_25deg_pct", "部分的な遮蔽(枝葉など) 仰角25°以上 (%)"),
                         ("lidar_unobserved_above_25deg_pct", "LiDAR の視野外で未観測 仰角25°以上 (%)"),
                         ("lidar_unobserved_fov_pct", "LiDAR の視野外で未観測 アンテナ視野内 (%)"),
                         ("lidar_blocked25_dyn_median_pct", "5秒窓の遮蔽率 中央値 (人・車など含む, %)"),
                         ("lidar_dish_tilt_deg", "アンテナ面の傾き (°)"), ("lidar_dish_el_deg", "アンテナ指向 仰角 (LiDAR, °)"),
                         ("dish_elevation", "アンテナ指向 仰角 (アンテナ申告, °)"),
                         ("lidar_dish_az_deg", "アンテナ指向 方位 (LiDAR, °)"), ("dish_azimuth", "アンテナ指向 方位 (アンテナ申告, °)"),
                         ("lidar_heading_deg", "LiDAR x軸の方位 (°)"), ("lidar_heading_source", "方位の決め方"),
                         ("lidar_tilt_deg", "LiDAR 本体の傾き (°)"), ("lidar_tilt_change_deg", "計測中の傾き変化 (°, 風・振動)")):
            if s.get(k) is not None:
                L.append(f"| {label} | {_v(s.get(k))} |")
        if s.get("lidar_by_sector_25deg"):
            sec = s["lidar_by_sector_25deg"]
            L.append("\n方位別の開空率 (仰角25°以上, %): " + " / ".join(f"{k} {_v(v)}" for k, v in sec.items()))
        if s.get("lidar_nearest_obstacle_m"):
            L.append("\n方位別の最寄り障害物 (仰角10°以上, 水平距離 m): " +
                     " / ".join(f"{k} {_v(v)}" for k, v in s["lidar_nearest_obstacle_m"].items()))
    if any(k.startswith(("sat_", "cond_")) for k in s):
        L.append("\n## 衛星の位置関係と通信状態\n")
        if s.get("sat_note"):
            L.append(f"> {s['sat_note']}\n")
        L.append("| 指標 | 値 |\n|---|---|")
        for k, label in (("sat_propagator", "軌道計算"), ("sat_tle_age_days", "TLE の古さ (日)"),
                         ("sat_boresight_source", "アンテナ指向の出典"),
                         ("sat_n_vis_mean", f"仰角{_v(s.get('sat_min_elevation_deg'))}°以上の衛星数 平均"),
                         ("sat_n_fov_mean", "アンテナ視野内の衛星数 平均"),
                         ("sat_n_fov_clear_mean", "そのうち LiDAR で遮蔽なし 平均"),
                         ("sat_frac_fov_clear_mean", "遮蔽なしの割合 平均 (未観測方向を除く)"),
                         ("sat_n_fov_unobserved_mean", "LiDAR 未観測方向にいる衛星 平均"),
                         ("sat_zero_clear_pct", "遮蔽なし衛星が0機の時間 (%)"),
                         ("sat_n_fov_clear_map_mean", "アンテナ障害物マップで遮蔽なし 平均"),
                         ("cond_loss_clear_le1_pct", "遮蔽なし衛星≤1機の秒のロス率 (%)"),
                         ("cond_loss_clear_ge2_pct", "遮蔽なし衛星≥2機の秒のロス率 (%)"),
                         ("cond_rho_slot_fracclear_loss", "15秒スロット: 遮蔽なし割合とロス率の順位相関"),
                         ("cond_rho_slot_nclear_dishdrop", "15秒スロット: 遮蔽なし衛星数とアンテナロスの順位相関"),
                         ("cond_rho_slot_nclear_down", "15秒スロット: 遮蔽なし衛星数と下り速度の順位相関"),
                         ("cond_rho_slot_lidardyn_loss", "15秒スロット: LiDAR動的遮蔽とロス率の順位相関"),
                         ("sat_lidar_vs_dishmap_agree_east_right_pct", "LiDAR と障害物マップの一致率 (東=右と仮定, %)"),
                         ("sat_lidar_vs_dishmap_agree_east_left_pct", "同 (東=左と仮定, %)"),
                         ("cond_slots", "解析した15秒スロット数")):
            if s.get(k) is not None:
                L.append(f"| {label} | {_v(s.get(k))} |")
        cb = s.get("cond_by_clear_sats")
        if cb:
            L.append("\n| 遮蔽なし衛星数 | 秒数 | GWロス % | アンテナロス % |\n|---|---|---|---|")
            for k, v in cb.items():
                L.append(f"| {k} | {v['seconds']} | {_v(v['gw_loss_pct'])} | {_v(v['dish_drop_pct'])} |")
    return L


# ---------------------------------------------------------------- aggregate
SUMMARY_COLUMNS = [
    "trial_id", "start_local", "duration_s", "aborted", "quick", "operator", "site_id", "site_name",
    "latitude", "longitude", "sky_open_ratio_pct", "sky_open_method", "obstruction_type",
    "obstruction_detail", "map_reset", "weather", "dish_mount", "power_source", "connection", "pc_distance_m",
    "dish_hardware", "dish_software", "dish_fraction_obstructed", "dish_currently_obstructed_pct",
    "dish_open_ratio_map", "dish_outage_s", "dish_outage_per10min_s", "dish_drop_mean_pct",
    "dish_seconds_with_drop", "dish_pop_latency_median_ms", "dish_pop_latency_p95_ms",
    "dish_obstruction_duration_s", "dish_obstruction_interval_s", "dish_power_mean_w",
    "download_multi_mbps", "upload_multi_mbps", "download_single_mbps", "upload_single_mbps",
    "download_multi_dip_mbps", "upload_multi_dip_mbps",
    "image_up_1MB_s", "image_up_3MB_s", "photos10_3MB_s", "image_success_pct", "real_photo_upload_median_s",
    "gw_label", "gw_rtt_median_ms", "gw_rtt_p95_ms", "gw_jitter_ms", "gw_loss_pct",
    "gw_longest_loss_burst_s", "gw_rtt_idle_median_ms", "gw_rtt_loaded_median_ms",
    "inet_rtt_median_ms", "inet_loss_pct", "wifi_hop_rtt_median_ms", "wifi_hop_loss_pct",
    "handover_spike_ms", "handover_loss_first2s_pct", "handover_loss_rest_pct",
    "lidar_source", "lidar_mount", "lidar_capture", "lidar_scan_to_trial_min", "lidar_scan_dish_moved_deg",
    "lidar_scan_s", "lidar_unobserved_above_25deg_pct", "lidar_open_sky_pct", "lidar_open_ratio_pct", "lidar_open_above_25deg_pct",
    "lidar_open_above_40deg_pct", "lidar_open_fov_pct", "lidar_porous_above_25deg_pct",
    "lidar_blocked25_dyn_median_pct", "lidar_blocked25_dyn_max_pct", "lidar_tilt_deg", "lidar_tilt_change_deg",
    "lidar_dish_tilt_deg", "lidar_dish_el_deg", "lidar_dish_az_deg", "lidar_dish_el_minus_reported_deg",
    "lidar_heading_deg", "lidar_heading_source",
    "dish_azimuth", "dish_elevation",
    "sat_propagator", "sat_tle_age_days", "sat_boresight_source", "sat_n_vis_mean", "sat_n_fov_mean",
    "sat_n_fov_clear_mean", "sat_frac_fov_clear_mean", "sat_zero_clear_pct", "sat_n_fov_clear_map_mean",
    "cond_loss_clear_le1_pct", "cond_loss_clear_ge2_pct", "cond_rho_slot_fracclear_loss",
    "cond_rho_slot_nclear_dishdrop", "cond_rho_slot_nclear_down", "cond_rho_slot_lidardyn_loss", "cond_slots",
    "openai_model", "openai_success", "openai_ttft_ms", "openai_total_s", "openai_https_setup_ms",
    "ookla_download_mbps", "ookla_upload_mbps", "ookla_ping_ms",
    "wifi_signal_median_pct", "wifi_rx_median_mbps", "wifi_band", "ntp_offset_s", "speed_server",
    "verdict",
]


def aggregate(reanalyze: bool = False) -> List[Dict[str, Any]]:
    trials = sorted(p for p in TRIALS_DIR.glob("*") if p.is_dir() and (p / "metadata.json").exists())
    rows = []
    for t in trials:
        s = read_json(t / "summary.json")
        if s is None or reanalyze:
            try:
                s = analyze_trial(t, plots=True)
            except Exception as e:  # noqa: BLE001
                print(f"  skip {t.name}: {e}")
                continue
        else:
            # metadata.json may have been edited by hand (e.g. sky_open_ratio_pct added later)
            md = (read_json(t / "metadata.json", {}) or {}).get("metadata", {})
            if any(md.get(k) != s.get(k) for k in ("sky_open_ratio_pct", "site_name", "obstruction_type")) or \
                    any(md.get(k) not in (None, "") and md.get(k) != s.get(k) for k in ("latitude", "longitude")) or \
                    (md.get("lidar_heading_deg") not in (None, "") and
                     md.get("lidar_heading_deg") != s.get("lidar_heading_deg")):
                s = analyze_trial(t, plots=False)
        rows.append(s)
    RESULTS_DIR.mkdir(exist_ok=True)
    with open(RESULTS_DIR / "summary.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=SUMMARY_COLUMNS, extrasaction="ignore")
        w.writeheader()
        for s in rows:
            w.writerow({k: ("" if s.get(k) is None else s.get(k)) for k in SUMMARY_COLUMNS})
    try:
        aggregate_plots(rows)
    except Exception as e:  # noqa: BLE001
        print(f"  aggregate plot error: {e.__class__.__name__}: {e}")
    try:
        from .conditions import aggregate_slots
        aggregate_slots(trials, RESULTS_DIR / "slots_all.csv", RESULTS_DIR / "plots" / "slots_loss_vs_clear_sats.png")
    except Exception as e:  # noqa: BLE001
        print(f"  slot aggregate error: {e.__class__.__name__}: {e}")
    write_index(rows)
    return rows


def _x_open(s: Dict[str, Any]) -> Tuple[Optional[float], Optional[float], Optional[float]]:
    manual = fnum(s.get("sky_open_ratio_pct"))
    fo = fnum(s.get("dish_fraction_obstructed"))
    dish = None if fo is None else (1 - fo) * 100
    lid = fnum(s.get("lidar_open_fov_pct"))
    if lid is None:
        lid = fnum(s.get("lidar_open_above_25deg_pct"))
    return manual, dish, lid


AGG_METRICS = [
    ("download_multi_mbps", "Download (4 streams) [Mbps]"),
    ("upload_multi_mbps", "Upload (4 streams) [Mbps]"),
    ("image_up_3MB_s", "3 MB photo upload [s]"),
    ("gw_loss_pct", "Packet loss to gateway [%]"),
    ("dish_outage_per10min_s", "Full outage [s per 10 min]"),
    ("gw_rtt_p95_ms", "RTT p95 [ms]"),
]


def aggregate_plots(rows: List[Dict[str, Any]]) -> None:
    if not rows:
        return
    plt = _plt()
    pdir = RESULTS_DIR / "plots"
    pdir.mkdir(exist_ok=True)
    for which, fname, xlabel in ((0, "vs_sky_open_ratio.png", "Sky open ratio (measured) [%]"),
                                 (1, "vs_dish_unobstructed.png", "Dish-reported unobstructed = (1 - fraction_obstructed) x 100 [%]"),
                                 (2, "vs_lidar_open_fov.png", "LiDAR open sky in dish FOV [%]")):
        pts = [(s, _x_open(s)[which]) for s in rows]
        pts = [(s, x) for s, x in pts if x is not None]
        if not pts:
            continue
        fig, axes = plt.subplots(2, 3, figsize=(12, 7))
        for ax, (key, title) in zip(axes.flat, AGG_METRICS):
            xy = [(x, fnum(s.get(key)), s.get("site_id")) for s, x in pts if fnum(s.get(key)) is not None]
            if xy:
                ax.scatter([a for a, _, _ in xy], [b for _, b, _ in xy], s=36, color=C_BLUE,
                           edgecolor=C_SURF, linewidth=1.5, zorder=3)
                if len(xy) <= 12:
                    for a, b, lab in xy:
                        ax.annotate(str(lab), (a, b), xytext=(4, 3), textcoords="offset points",
                                    fontsize=7, color=C_TEXT2)
            ax.set_title(title)
            ax.set_xlabel(xlabel if len(xlabel) < 40 else xlabel.split(" = ")[0] + " [%]")
            ax.set_xlim(-2, 102)
            ax.set_ylim(bottom=0)
        fig.suptitle(f"Starlink performance vs sky openness  (n = {len(pts)} trials)", color=C_TEXT,
                     fontweight="bold")
        fig.tight_layout()
        fig.savefig(pdir / fname, dpi=110)
        plt.close(fig)


def write_index(rows: List[Dict[str, Any]]) -> None:
    L = ["# 計測結果一覧 (自動生成)\n",
         "> このファイルは `analyze.bat` / `push_results.bat` 実行時に自動で作り直されます。直接編集しないでください。\n",
         f"試行数: **{len(rows)}**　/　全データ: [`summary.csv`](summary.csv)（Excel で開けます）\n"]
    for f, cap in (("vs_sky_open_ratio.png", "開空率(実測)と通信性能"),
                   ("vs_dish_unobstructed.png", "アンテナ判定の非遮蔽率と通信性能"),
                   ("vs_lidar_open_fov.png", "LiDAR で測ったアンテナ視野内の開空率と通信性能"),
                   ("slots_loss_vs_clear_sats.png", "15秒スロットごとの「遮蔽されていない衛星数」とロス (全試行)")):
        if (RESULTS_DIR / "plots" / f).exists():
            L.append(f"## {cap}\n\n![{cap}](plots/{f})\n")
    L.append("## 試行一覧\n")
    L.append("| 試行 | 日時 | 地点 | 開空率% | LiDAR視野内開空% | アンテナ遮蔽率 | 下りMbps | 上りMbps | 3MB写真 s | ロス% | 完全断 s/10分 | p95 ms | OpenAI TTFT ms | 判定 |")
    L.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for s in sorted(rows, key=lambda r: r.get("trial_id", ""), reverse=True):
        fo = s.get("dish_fraction_obstructed")
        L.append("| [{t}](trials/{t}/report.md) | {d} | {site} | {sky} | {lid} | {fo} | {dl} | {ul} | {i3} | {loss} | {out} | {p95} | {oai} | {v} |".format(
            t=s.get("trial_id"), d=(s.get("start_local") or "")[:16].replace("T", " "),
            site=f"{s.get('site_id') or ''} {s.get('site_name') or ''}".strip(),
            sky=_v(s.get("sky_open_ratio_pct")), lid=_v(s.get("lidar_open_fov_pct", s.get("lidar_open_above_25deg_pct"))), fo=_v(None if fo is None else f"{fo * 100:.1f}%"),
            dl=_v(s.get("download_multi_mbps")), ul=_v(s.get("upload_multi_mbps")),
            i3=_v(s.get("image_up_3MB_s")), loss=_v(s.get("gw_loss_pct")),
            out=_v(s.get("dish_outage_per10min_s")), p95=_v(s.get("gw_rtt_p95_ms")),
            oai=_v(s.get("openai_ttft_ms")), v=s.get("verdict")))
    L.append("\n列の定義と判定基準は [docs/DATA_DICTIONARY.md](../docs/DATA_DICTIONARY.md) を参照。")
    (RESULTS_DIR / "README.md").write_text("\n".join(L) + "\n", encoding="utf-8")
