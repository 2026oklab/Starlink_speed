"""Per-satellite time inside the dish FOV during the trial, as histograms per site.

Only the seconds of the trial itself are counted (passes that started before
the trial or ended after it are cut at the trial window; flagged in the CSV).
fov_s = seconds in the dish FOV (>= 25 deg elevation, <= 55 deg from the
boresight); clear_s = of those, seconds not behind a LiDAR obstacle (static
mask; unobserved sky counted as unblocked); longest_clear_s = longest run of
consecutive unblocked seconds in the FOV.

usage: python plot_fov_dwell.py <results dir> <out dir> <trial id> [<trial id> ...]
"""
import csv
import json
import sys
from pathlib import Path

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from starlink_bench import satellites as satmod  # noqa: E402

ROOT = Path(sys.argv[1])
OUT = Path(sys.argv[2])
TRIALS = sys.argv[3:]
BIN_S = 20
OUT.mkdir(parents=True, exist_ok=True)

plt.rcParams["font.family"] = ["Yu Gothic", "Meiryo", "WenQuanYi Zen Hei", "sans-serif"]
C_FOV = "#8f8d86"
C_CLEAR = "#2a78d6"
BG = "#fcfcfb"


def runs(mask):
    """(start, end_exclusive) index pairs of True runs."""
    d = np.diff(np.r_[0, mask.astype(int), 0])
    return list(zip(np.nonzero(d == 1)[0], np.nonzero(d == -1)[0]))


def passes(tid):
    tr = ROOT / "trials" / tid
    s = json.load(open(tr / "summary.json", encoding="utf-8-sig"))
    meta = json.load(open(tr / "metadata.json", encoding="utf-8-sig"))
    env = json.load(open(tr / "lidar_env.json", encoding="utf-8-sig"))
    cfg = json.load(open(ROOT.parent / "config" / "default.json", encoding="utf-8-sig"))
    tles = satmod.parse_tle((tr / "starlink_tle_used.tle").read_text(encoding="utf-8"))
    loc = (meta.get("dish_end") or {}).get("location") or {}
    lat = s.get("latitude") or loc.get("latitude")
    lon = s.get("longitude") or loc.get("longitude")
    t0, t1 = float(meta["start_unix"]), float(meta["end_unix"])
    lm = satmod.LidarMask(tr / "lidar_frames.npz", float(env.get("occupied_threshold", 0.25)))
    res = satmod.compute(tr, tles, t0, t1, float(lat), float(lon),
                         float(loc.get("altitude") or 0.0), cfg.get("satellites", {}),
                         (float(s["dish_azimuth"]), float(s["dish_elevation"])), lm, None)
    times = res["times"]
    out = []
    for i in range(len(res["az"])):
        fov = res["fov"][i]
        blk = res["blocked"][i]
        for a, b in runs(fov):
            out.append({"trial_id": tid, "site_id": meta["metadata"].get("site_id"),
                        "satellite": res["tles"][i][0].strip(),
                        "fov_start_unix": int(times[a]),
                        "fov_s": int(b - a), "clear_s": int((~blk[a:b]).sum()),
                        "blocked_s": int(blk[a:b].sum()),
                        "longest_clear_s": max([e - s for s, e in runs(~blk[a:b])], default=0),
                        "cut_at_trial_start": bool(a == 0), "cut_at_trial_end": bool(b == len(times))})
    return meta["metadata"].get("site_id"), out


data = [passes(t) for t in TRIALS]
rows = [r for _, ps in data for r in ps]
with open(OUT / "fov_dwell_passes.csv", "w", encoding="utf-8-sig", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0]))
    w.writeheader()
    w.writerows(rows)

vmax = max(r["fov_s"] for r in rows)
edges = np.arange(0, vmax + BIN_S, BIN_S)
ymax = 0
for _, ps in data:
    for k in ("fov_s", "longest_clear_s"):
        ymax = max(ymax, np.histogram([p[k] for p in ps], edges)[0].max())

fig, axes = plt.subplots(len(data), 1, figsize=(10, 3.4 * len(data)), sharex=True, facecolor=BG)
axes = np.atleast_1d(axes)
w = BIN_S * 0.42
centers = edges[:-1] + BIN_S / 2
summary = []
for ax, (site, ps) in zip(axes, data):
    fv = np.array([p["fov_s"] for p in ps])
    cl = np.array([p["longest_clear_s"] for p in ps])
    h_f = np.histogram(fv, edges)[0]
    h_c = np.histogram(cl, edges)[0]
    ax.bar(centers - w / 2, h_f, width=w, color=C_FOV, label="視野内にいた時間")
    ax.bar(centers + w / 2, h_c, width=w, color=C_CLEAR, label="障害物に隠れず連続して見えた最長時間")
    ax.axvline(np.median(fv), color=C_FOV, ls="--", lw=1.2)
    ax.axvline(np.median(cl), color=C_CLEAR, ls="--", lw=1.2)
    n0 = int((cl == 0).sum())
    ax.set_title(f"{site}:  視野内を通った衛星 {len(ps)} 機 / 視野内時間 中央値 {np.median(fv):.0f} 秒・"
                 f"連続して見えた時間 中央値 {np.median(cl):.0f} 秒 / 一度も見えなかった衛星 {n0} 機",
                 fontsize=10, loc="left")
    ax.set_ylabel("衛星の台数")
    ax.set_ylim(0, ymax * 1.12)
    ax.set_facecolor(BG)
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", color="#e3e1da", lw=0.6)
    ax.set_axisbelow(True)
    summary.append({"site_id": site, "n_sats": len(ps), "fov_median_s": float(np.median(fv)),
                    "fov_mean_s": round(float(fv.mean()), 1), "longest_clear_median_s": float(np.median(cl)),
                    "longest_clear_mean_s": round(float(cl.mean()), 1), "never_clear": n0,
                    "cut_by_trial_window": sum(p["cut_at_trial_start"] or p["cut_at_trial_end"] for p in ps)})
axes[0].legend(loc="upper right", fontsize=9, frameon=False)
axes[-1].set_xlabel(f"1 機あたりの時間 [秒]  ({BIN_S} 秒刻み, 破線 = 中央値)")
axes[-1].set_xticks(np.arange(0, vmax + 60, 60))
fig.suptitle("衛星ごとのアンテナ視野内の滞在時間 (測定時間内のみ, 指向から55°以内・仰角25°以上, 2026-11-25)",
             fontsize=12)
fig.tight_layout(rect=(0, 0, 1, 0.97))
fig.savefig(OUT / "fov_dwell_hist.png", dpi=130)
plt.close(fig)

with open(OUT / "fov_dwell_summary.csv", "w", encoding="utf-8-sig", newline="") as f:
    wr = csv.DictWriter(f, fieldnames=list(summary[0]))
    wr.writeheader()
    wr.writerows(summary)
for s in summary:
    print(s)
