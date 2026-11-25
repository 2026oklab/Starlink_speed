"""Per-trial table + scatter plots: openness / satellites / outage vs throughput."""
import csv
import sys
from pathlib import Path

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(sys.argv[1])          # results/
OUT = Path(sys.argv[2])           # output dir
TRIALS = sys.argv[3:]
OUT.mkdir(parents=True, exist_ok=True)

summ = {r["trial_id"]: r for r in csv.DictReader(open(ROOT / "summary.csv", encoding="utf-8-sig"))}


def f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def outages(trial: Path):
    """Outage = run of consecutive seconds with dish PoP ping drop rate >= 1.0."""
    # conditions_1s.csv covers only the trial window (dish_history.csv also
    # holds ~15 min before the trial, e.g. while the LiDAR was being removed)
    rows = list(csv.DictReader(open(trial / "conditions_1s.csv", encoding="utf-8-sig")))
    drop = [f(r["dish_drop_rate"]) for r in rows]
    drop = [d for d in drop if d is not None]
    full = [d >= 0.999 for d in drop]
    runs, cur = [], 0
    for x in full:
        if x:
            cur += 1
        elif cur:
            runs.append(cur); cur = 0
    if cur:
        runs.append(cur)
    partial = sum(1 for d in drop if 0 < d < 0.999)
    return len(runs), sum(runs), max(runs) if runs else 0, partial, len(drop)


def sats(trial: Path):
    rows = list(csv.DictReader(open(trial / "satellites.csv", encoding="utf-8-sig")))
    g = lambda k: np.array([f(r[k]) for r in rows if f(r[k]) is not None])
    return {k: g(k) for k in ("n_vis", "n_fov", "n_fov_clear", "n_fov_clear_map", "frac_fov_clear")}


rows = []
for tid in TRIALS:
    s = summ[tid]
    tr = ROOT / "trials" / tid
    n_out, out_s, out_max, partial, nsec = outages(tr)
    st = sats(tr)
    rows.append({
        "trial_id": tid, "site_id": s["site_id"],
        "visual_open_pct": f(s["sky_open_ratio_pct"]),
        "lidar_open25_pct": f(s["lidar_open_above_25deg_pct"]),
        "lidar_open_fov_pct": f(s["lidar_open_fov_pct"]),
        "dishmap_open_pct": None if f(s["dish_open_ratio_map"]) is None else round(100 * f(s["dish_open_ratio_map"]), 1),
        "sat_vis_mean": round(st["n_vis"].mean(), 1),
        "sat_fov_mean": round(st["n_fov"].mean(), 1),
        "sat_clear_lidar_mean": round(st["n_fov_clear"].mean(), 1),
        "sat_clear_lidar_min": int(st["n_fov_clear"].min()),
        "sat_clear_map_mean": round(st["n_fov_clear_map"].mean(), 1),
        "outage_count": n_out, "outage_s": out_s, "outage_max_s": out_max,
        "outage_per10min_s": round(out_s / nsec * 600, 1),
        "partial_drop_s": partial, "seconds": nsec,
        "gw_loss_pct": f(s["gw_loss_pct"]),
        "dl_multi_mbps": f(s["download_multi_mbps"]), "ul_multi_mbps": f(s["upload_multi_mbps"]),
        "dl_single_mbps": f(s["download_single_mbps"]), "ul_single_mbps": f(s["upload_single_mbps"]),
        "dl_dip_mbps": f(s["download_multi_dip_mbps"]), "ul_dip_mbps": f(s["upload_multi_dip_mbps"]),
        "img3mb_up_s": f(s["image_up_3MB_s"]),
        "verdict": s["verdict"],
    })

cols = list(rows[0].keys())
with open(OUT / "comparison.csv", "w", newline="", encoding="utf-8-sig") as fh:
    w = csv.DictWriter(fh, fieldnames=cols); w.writeheader(); w.writerows(rows)
for r in rows:
    print(r)

# ---------------------------------------------------------------- plots
plt.rcParams["font.family"] = ["Yu Gothic", "Meiryo", "sans-serif"]
SITE_COL = {"P364005": "#2a78c8", "P2": "#e08a1e", "P3": "#c8352a"}
XS = [("lidar_open_fov_pct", "開空率: LiDAR アンテナ視野内 [%]"),
      ("sat_clear_lidar_mean", "衛星数: 視野内で遮蔽なし (LiDAR) 平均 [機]"),
      ("outage_s", "切断時間 (アンテナ完全断) 合計 [s]"),
      ("outage_count", "切断回数 [回]")]
YS = [("dl_multi_mbps", "下り 並列 [Mbps]"), ("ul_multi_mbps", "上り 並列 [Mbps]"),
      ("img3mb_up_s", "3MB 写真 送信 [s]")]

fig, axes = plt.subplots(len(YS), len(XS), figsize=(17, 11.5), facecolor="white")
for j, (xk, xl) in enumerate(XS):
    for i, (yk, yl) in enumerate(YS):
        ax = axes[i, j]
        for r in rows:
            x, y = r[xk], r[yk]
            if x is None or y is None:
                continue
            ax.scatter(x, y, s=90, color=SITE_COL.get(r["site_id"], "grey"), edgecolor="white", zorder=3)
            # stack labels of points that share the same x so they do not overlap
            same = [q for q in rows if q[xk] == x and q[yk] is not None]
            k = sorted(same, key=lambda q: -q[yk]).index(r)
            ax.annotate(f"{r['site_id']} {r['trial_id'][9:11]}:{r['trial_id'][11:13]}", (x, y),
                        textcoords="offset points", xytext=(8, -4 - 11 * k if len(same) > 1 else -4),
                        fontsize=8, color="#444")
        ax.grid(alpha=0.3)
        if i == len(YS) - 1:
            ax.set_xlabel(xl)
        if j == 0:
            ax.set_ylabel(yl)
        ax.set_ylim(0, max(r[yk] or 0 for r in rows) * 1.2)
        xs = [r[xk] for r in rows if r[xk] is not None]
        pad = (max(xs) - min(xs)) * 0.2 or 1
        ax.set_xlim(min(xs) - pad, max(xs) + pad * 1.6)
fig.suptitle("通信速度と 開空率・衛星数・切断時間・切断回数 (2026-11-25, 有効 4 試行, 衛星位置は TLE+sgp4)", fontsize=14)
fig.tight_layout(rect=(0, 0, 1, 0.96))
fig.savefig(OUT / "speed_vs_conditions.png", dpi=110)

# per-site bar overview
fig, axes = plt.subplots(1, 4, figsize=(17, 4.6), facecolor="white")
labels = [f"{r['site_id']}\n{r['trial_id'][9:13]}" for r in rows]
cols_ = [SITE_COL.get(r["site_id"], "grey") for r in rows]
for ax, (k, t) in zip(axes, [("lidar_open_fov_pct", "開空率 LiDAR 視野内 [%]"),
                             ("sat_clear_lidar_mean", "遮蔽なし衛星数 平均 [機]"),
                             ("outage_s", "切断時間 [s]"), ("outage_count", "切断回数 [回]")]):
    v = [r[k] or 0 for r in rows]
    ax.bar(labels, v, color=cols_)
    for x, y in enumerate(v):
        ax.text(x, y, f"{y:g}", ha="center", va="bottom", fontsize=9)
    ax.set_title(t); ax.grid(axis="y", alpha=0.3)
fig.tight_layout()
fig.savefig(OUT / "conditions_by_trial.png", dpi=110)

# markdown table
H = ["試行", "地点", "目測開空率 %", "LiDAR 開空率 25°以上 %", "LiDAR 開空率 視野内 %", "障害物マップ 開空率 %",
     "視野内衛星 平均", "遮蔽なし衛星 (LiDAR) 平均/最小", "遮蔽なし衛星 (マップ) 平均",
     "切断回数", "切断時間 s", "最長切断 s", "パケットロス %",
     "下り 並列", "上り 並列", "下り 単一", "上り 単一", "3MB送信 s", "判定"]
def d(v):
    return "–" if v is None else f"{v:g}"
L = ["| " + " | ".join(H) + " |", "|" + "---|" * len(H)]
for r in rows:
    L.append("| " + " | ".join([r["trial_id"], r["site_id"], d(r["visual_open_pct"]), d(r["lidar_open25_pct"]),
        d(r["lidar_open_fov_pct"]), d(r["dishmap_open_pct"]), d(r["sat_fov_mean"]),
        f"{r['sat_clear_lidar_mean']:g} / {r['sat_clear_lidar_min']}", d(r["sat_clear_map_mean"]),
        d(r["outage_count"]), d(r["outage_s"]), d(r["outage_max_s"]), d(r["gw_loss_pct"]),
        d(r["dl_multi_mbps"]), d(r["ul_multi_mbps"]), d(r["dl_single_mbps"]), d(r["ul_single_mbps"]),
        d(r["img3mb_up_s"]), r["verdict"]]) + " |")
(OUT / "comparison_table.md").write_text("\n".join(L) + "\n", encoding="utf-8")
print("\n".join(L))
