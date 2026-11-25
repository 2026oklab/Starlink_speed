"""Per speed test (15 s each): throughput vs satellite visibility during the test.

For each test window the satellites are taken from the trial itself (positions
over the trial window only, LiDAR static mask, dish FOV = 55 deg from the
boresight and >= 25 deg elevation):
  clear_mean / clear_min   unblocked satellites in the FOV (mean / min over the window)
  clear_whole              satellites unblocked in the FOV for the whole window
  remain_best_s            at the window start, the longest time any currently
                           unblocked satellite stays unblocked (cut at trial end)
  remain_med_s             median of that remaining time over the unblocked satellites
  outage_s                 seconds with dish PoP ping drop rate >= 1 in the window

usage: python compare_speed_tests.py <results dir> <out dir> <trial id> [<trial id> ...]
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
OUT.mkdir(parents=True, exist_ok=True)

plt.rcParams["font.family"] = ["Yu Gothic", "Meiryo", "WenQuanYi Zen Hei", "sans-serif"]
BG = "#fcfcfb"
SITE_COL = {"P364005": "#2a78d6", "P2": "#1baf7a", "P3": "#e0402a"}
KINDS = [("download_multi", "下り 4並列"), ("download_single", "下り 単一"),
         ("upload_multi", "上り 4並列"), ("upload_single", "上り 単一")]


def f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def remaining(clear):
    """clear: (n_sat, n_t) bool -> seconds each sat stays clear from each time."""
    rem = np.zeros(clear.shape, int)
    run = np.zeros(clear.shape[0], int)
    for k in range(clear.shape[1] - 1, -1, -1):
        run = np.where(clear[:, k], run + 1, 0)
        rem[:, k] = run
    return rem


rows = []
for tid in TRIALS:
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
    res = satmod.compute(tr, tles, t0, t1, float(lat), float(lon), float(loc.get("altitude") or 0.0),
                         cfg.get("satellites", {}), (float(s["dish_azimuth"]), float(s["dish_elevation"])),
                         lm, None)
    times = res["times"]
    clear = res["fov"] & ~res["blocked"]
    rem = remaining(clear)
    cond = {int(float(r["unix"])): r for r in csv.DictReader(open(tr / "conditions_1s.csv", encoding="utf-8-sig"))}
    site = meta["metadata"].get("site_id")
    for t in csv.DictReader(open(tr / "tests_throughput.csv", encoding="utf-8-sig")):
        a = float(t["start_unix"])
        b = a + float(t["duration_s"])
        k = (times >= np.floor(a)) & (times < np.ceil(b))
        k0 = int(np.argmax(k))
        ncl = clear[:, k].sum(axis=0)
        now = clear[:, k0]
        drop = [f(cond[u]["dish_drop_rate"]) for u in range(int(a), int(np.ceil(b))) if u in cond]
        drop = [d for d in drop if d is not None]
        loss = [f(cond[u]["gw_loss"]) for u in range(int(a), int(np.ceil(b))) if u in cond]
        loss = [x for x in loss if x is not None]
        rows.append({
            "trial_id": tid, "site_id": site, "test_id": t["test_id"], "kind": t["kind"],
            "start_s": round(a - t0), "mbps": f(t["mbps"]), "mbps_steady": f(t["mbps_steady"]),
            "mbps_min_1s": f(t["mbps_min_1s"]),
            "clear_mean": round(float(ncl.mean()), 1), "clear_min": int(ncl.min()),
            "clear_whole": int(clear[:, k].all(axis=1).sum()),
            "remain_best_s": int(rem[now, k0].max()) if now.any() else 0,
            "remain_med_s": float(np.median(rem[now, k0])) if now.any() else 0.0,
            "remain_cut_at_trial_end": bool(now.any() and rem[now, k0].max() >= len(times) - k0),
            "outage_s": sum(1 for d in drop if d >= 0.999),
            "drop_mean_pct": round(100 * float(np.mean(drop)), 2) if drop else None,
            "gw_loss_pct": round(100 * float(np.mean(loss)), 2) if loss else None,
        })

cols = list(rows[0])
with open(OUT / "speed_tests_vs_visibility.csv", "w", encoding="utf-8-sig", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=cols)
    w.writeheader()
    w.writerows(rows)

H = ["地点", "試験", "開始 s", "速度 Mbps", "最低 1s Mbps", "遮蔽なし衛星 平均/最小", "15秒間見え続けた衛星",
     "最良衛星の残り連続 s", "残り連続 中央値 s", "通信断 s", "ドロップ %"]
with open(OUT / "speed_tests_vs_visibility.md", "w", encoding="utf-8") as fh:
    fh.write("| " + " | ".join(H) + " |\n|" + "---|" * len(H) + "\n")
    for r in rows:
        fh.write("| " + " | ".join(str(x) for x in [
            r["site_id"], r["test_id"], r["start_s"], r["mbps"], r["mbps_min_1s"],
            f"{r['clear_mean']} / {r['clear_min']}", r["clear_whole"],
            f"{r['remain_best_s']}{'+' if r['remain_cut_at_trial_end'] else ''}", r["remain_med_s"],
            r["outage_s"], r["drop_mean_pct"]]) + " |\n")

XS = [("clear_mean", "遮蔽なし衛星数 (試験中の平均)"),
      ("clear_whole", "15 秒間ずっと見え続けた衛星数"),
      ("remain_med_s", "試験開始時に見えている衛星の\n残り連続視認時間 中央値 [s]")]
fig, axes = plt.subplots(len(XS), len(KINDS), figsize=(16, 11), facecolor=BG)
for j, (kind, kname) in enumerate(KINDS):
    sub = [r for r in rows if r["kind"] == kind]
    for i, (xk, xname) in enumerate(XS):
        ax = axes[i, j]
        for r in sub:
            ax.scatter(r[xk], r["mbps"], s=60, color=SITE_COL.get(r["site_id"], "#777"),
                       edgecolor="white", zorder=3)
            ax.annotate(r["test_id"][-2:], (r[xk], r["mbps"]), xytext=(4, 3), textcoords="offset points",
                        fontsize=7, color="#52514e")
        x = np.array([r[xk] for r in sub], float)
        y = np.array([r["mbps"] for r in sub], float)
        if len(x) > 2 and x.std() > 0 and y.std() > 0:
            rr = np.corrcoef(x, y)[0, 1]
            ax.text(0.03, 0.04, f"r = {rr:+.2f}", transform=ax.transAxes, fontsize=9, color="#0b0b0b")
        ax.set_ylim(bottom=0)
        ax.set_facecolor(BG)
        ax.spines[["top", "right"]].set_visible(False)
        ax.grid(color="#e3e1da", lw=0.6)
        ax.set_axisbelow(True)
        if i == 0:
            ax.set_title(kname, fontsize=11)
        if j == 0:
            ax.set_ylabel("速度 [Mbps]")
        ax.set_xlabel(xname, fontsize=9)
handles = [plt.Line2D([], [], marker="o", ls="", ms=8, color=c, label=k) for k, c in SITE_COL.items()]
fig.legend(handles=handles, loc="upper right", ncol=3, frameon=False, fontsize=10)
fig.suptitle("速度試験ごとの速度と衛星の見え方 (各 15 秒, 3 地点 × 8 試験, 点の横の r0/r1 = 1 周目/2 周目)",
             fontsize=13, x=0.02, ha="left")
fig.tight_layout(rect=(0, 0, 1, 0.95))
fig.savefig(OUT / "speed_tests_vs_visibility.png", dpi=120)
plt.close(fig)
for r in rows:
    print(r["site_id"], r["test_id"], r["mbps"], r["clear_mean"], r["clear_min"], r["clear_whole"],
          r["remain_best_s"], r["remain_med_s"], r["outage_s"])
