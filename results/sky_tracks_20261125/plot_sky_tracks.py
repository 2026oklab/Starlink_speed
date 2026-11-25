"""Per-site sky plots: Starlink tracks during the trial, LiDAR obstacles, and
the parts of the tracks hidden by those obstacles inside the dish FOV.

usage: python plot_sky_tracks.py <results dir> <out dir> <trial id> [<trial id> ...]
"""
import csv
import json
import math
import sys
from pathlib import Path

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from starlink_bench import satellites as satmod  # noqa: E402

ROOT = Path(sys.argv[1])
OUT = Path(sys.argv[2])
TRIALS = sys.argv[3:]
OUT.mkdir(parents=True, exist_ok=True)

plt.rcParams["font.family"] = ["Yu Gothic", "Meiryo", "WenQuanYi Zen Hei", "sans-serif"]

C_OBST = "#3b3a37"      # LiDAR: blocked
C_PART = "#c9c7c0"      # LiDAR: partly blocked
C_UNSEEN = "#e7d9f2"    # LiDAR could not see
C_OUT = "#b8b6af"       # track outside dish FOV / below 25 deg
C_CLEAR = "#2a78d6"     # track in FOV, not blocked
C_BLK = "#e0402a"       # track in FOV, hidden by obstacle
C_FOV = "#1baf7a"
BG = "#fcfcfb"


def load(tid):
    tr = ROOT / "trials" / tid
    s = json.load(open(tr / "summary.json", encoding="utf-8-sig"))
    meta = json.load(open(tr / "metadata.json", encoding="utf-8-sig"))
    env = json.load(open(tr / "lidar_env.json", encoding="utf-8-sig"))
    cfg = json.load(open(ROOT.parent / "config" / "default.json", encoding="utf-8-sig"))
    scfg = cfg.get("satellites", {})
    tles = satmod.parse_tle((tr / "starlink_tle_used.tle").read_text(encoding="utf-8"))
    loc = (meta.get("dish_end") or {}).get("location") or {}
    lat = s.get("latitude") or loc.get("latitude")
    lon = s.get("longitude") or loc.get("longitude")
    h = loc.get("altitude") or 0.0
    bs = (float(s["dish_azimuth"]), float(s["dish_elevation"]))
    lm = satmod.LidarMask(tr / "lidar_frames.npz", float(env.get("occupied_threshold", 0.25)))
    res = satmod.compute(tr, tles, float(meta["start_unix"]), float(meta["end_unix"]),
                         float(lat), float(lon), float(h), scfg, bs, lm, None)
    return {"tid": tid, "site": meta["metadata"].get("site_id"), "site_name": meta["metadata"].get("site_name") or "",
            "env": env, "lm": lm, "res": res, "bs": bs, "fov_half": res["fov_half"],
            "min_el": res["min_el"]}


def draw_obstacles(ax, lm):
    g, occ, thr, hp = lm.grid, lm.occ, lm.threshold, lm.heading
    sel = g.cell_el >= 0
    unseen = sel & ~lm.obs
    for i in np.nonzero(sel & ((occ > 0.02) | unseen))[0]:
        a0 = (hp - g.cell_phi_lo[i] - g.cell_w[i]) % 360
        col = C_UNSEEN if unseen[i] else C_OBST if occ[i] >= thr else C_PART
        ax.bar(math.radians(a0 + g.cell_w[i] / 2), g.step, width=math.radians(g.cell_w[i]),
               bottom=90 - g.cell_el_hi[i], color=col, edgecolor="none", zorder=1)


def draw_fov(ax, bs, fov_half, min_el):
    b = satmod.unit_enu(np.array(bs[0]), np.array(bs[1]))
    e1 = np.cross(b, [0, 0, 1.0]); e1 /= np.linalg.norm(e1)
    e2 = np.cross(b, e1)
    t = np.linspace(0, 2 * np.pi, 361)
    c, sn = math.cos(math.radians(fov_half)), math.sin(math.radians(fov_half))
    v = c * b[None, :] + sn * (np.cos(t)[:, None] * e1 + np.sin(t)[:, None] * e2)
    az = np.degrees(np.arctan2(v[:, 0], v[:, 1])) % 360
    el = np.degrees(np.arcsin(np.clip(v[:, 2], -1, 1)))
    ax.plot(np.unwrap(np.radians(az)), 90 - np.maximum(el, 0), color=C_FOV, lw=1.4, ls="--", zorder=4)
    ax.plot(np.linspace(0, 2 * np.pi, 361), np.full(361, 90 - min_el), color=C_FOV, lw=0.9, ls=":", zorder=4)
    ax.scatter([math.radians(bs[0])], [90 - bs[1]], marker="*", s=200, color=C_FOV,
               edgecolor="white", zorder=6)


def seg_plot(ax, th, r, mask, **kw):
    y = np.where(mask, r, np.nan)
    ax.plot(th, y, **kw)


def style(ax):
    ax.set_theta_zero_location("N")
    ax.set_theta_direction(-1)
    ax.set_facecolor(BG)
    ax.set_ylim(0, 90)
    ax.set_yticks([30, 60, 90 - 25, 90])
    ax.set_yticklabels(["60°", "30°", "25°", "0°"], fontsize=7, color="#52514e")
    ax.set_xticks(np.radians([0, 45, 90, 135, 180, 225, 270, 315]))
    ax.set_xticklabels(["N", "NE", "E", "SE", "S", "SW", "W", "NW"], fontsize=9)
    ax.grid(color="#d8d6cf", lw=0.6)


def panel(ax, d, mode):
    style(ax)
    draw_obstacles(ax, d["lm"])
    res = d["res"]
    blk = res["blocked"]
    for i in range(len(res["az"])):
        el, az, fov = res["el"][i], res["az"][i], res["fov"][i]
        up = el >= 0
        if up.sum() < 2:
            continue
        th = np.unwrap(np.radians(az))
        r = 90 - el
        b = blk[i] & fov
        clear = fov & ~blk[i]
        if mode == "all":
            seg_plot(ax, th, r, up & ~fov, color=C_OUT, lw=0.8, alpha=0.8, zorder=2)
            seg_plot(ax, th, r, clear | np.r_[clear[1:], False], color=C_CLEAR, lw=1.3, zorder=3)
        seg_plot(ax, th, r, b | np.r_[b[1:], False], color=C_BLK, lw=2.2, zorder=5)
        if mode == "blocked" and b.any():
            seg_plot(ax, th, r, up & ~b, color=C_OUT, lw=0.6, alpha=0.5, zorder=2)
    draw_fov(ax, d["bs"], d["fov_half"], d["min_el"])


def stats(d):
    res = d["res"]
    fov, blk = res["fov"], res["blocked"]
    in_fov = fov.any(axis=1)
    hidden = (fov & blk).any(axis=1)
    sat_sec_fov = int(fov.sum())
    sat_sec_blk = int((fov & blk).sum())
    return {"trial_id": d["tid"], "site_id": d["site"],
            "duration_s": len(res["times"]),
            "sats_in_fov": int(in_fov.sum()), "sats_hidden_some_time": int(hidden.sum()),
            "sats_hidden_whole_fov_time": int((in_fov & ~(fov & ~blk).any(axis=1)).sum()),
            "sat_seconds_in_fov": sat_sec_fov, "sat_seconds_hidden": sat_sec_blk,
            "hidden_share_pct": round(100 * sat_sec_blk / sat_sec_fov, 1) if sat_sec_fov else None,
            "lidar_open_fov_pct": d["env"].get("lidar_open_fov_pct")}


LEGEND = [Patch(color=C_OBST, label="LiDAR 障害物"), Patch(color=C_PART, label="LiDAR 一部遮蔽"),
          Patch(color=C_UNSEEN, label="LiDAR 未観測"),
          Line2D([], [], color=C_OUT, lw=1, label="軌道 (アンテナ視野外 / 仰角25°未満)"),
          Line2D([], [], color=C_CLEAR, lw=1.5, label="軌道 (視野内・遮蔽なし)"),
          Line2D([], [], color=C_BLK, lw=2.2, label="軌道 (視野内・障害物に隠れている)"),
          Line2D([], [], color=C_FOV, lw=1.4, ls="--", label="アンテナ視野 (指向から55°)"),
          Line2D([], [], color=C_FOV, lw=0.9, ls=":", label="仰角25°"),
          Line2D([], [], marker="*", color=C_FOV, ls="", ms=11, label="アンテナ指向")]

data = [load(t) for t in TRIALS]
rows = [stats(d) for d in data]

# one figure per site: all tracks | hidden tracks only
for d, st in zip(data, rows):
    fig, axes = plt.subplots(1, 2, figsize=(13, 7.4), subplot_kw={"projection": "polar"}, facecolor=BG)
    panel(axes[0], d, "all")
    panel(axes[1], d, "blocked")
    axes[0].set_title("全軌道と LiDAR 障害物", fontsize=11, pad=16)
    axes[1].set_title(f"障害物に隠れている軌道 (視野内衛星 {st['sats_in_fov']} 機中 "
                      f"{st['sats_hidden_some_time']} 機)", fontsize=11, pad=16)
    name = f" {d['site_name']}" if d["site_name"] else ""
    fig.suptitle(f"地点 {d['site']}{name}  —  試行 {d['tid']} ({st['duration_s']} 秒間の軌跡)\n"
                 f"LiDAR 視野内開空率 {st['lidar_open_fov_pct']} %  /  視野内の衛星・秒のうち隠れていた割合 "
                 f"{st['hidden_share_pct']} %", fontsize=12)
    fig.legend(handles=LEGEND, loc="lower center", ncol=5, fontsize=8.5, frameon=False)
    fig.subplots_adjust(left=0.03, right=0.97, top=0.84, bottom=0.12, wspace=0.15)
    fig.savefig(OUT / f"sky_tracks_{d['site']}.png", dpi=130)
    plt.close(fig)

# overview: all sites side by side
fig, axes = plt.subplots(1, len(data), figsize=(6.2 * len(data), 7.2), subplot_kw={"projection": "polar"},
                         facecolor=BG)
axes = np.atleast_1d(axes)
for ax, d, st in zip(axes, data, rows):
    panel(ax, d, "all")
    ax.set_title(f"{d['site']}  視野内開空率 {st['lidar_open_fov_pct']} %\n"
                 f"隠れた衛星 {st['sats_hidden_some_time']}/{st['sats_in_fov']} 機, "
                 f"衛星・秒 {st['hidden_share_pct']} %", fontsize=11, pad=16)
fig.suptitle("地点別: Starlink 衛星の軌跡と LiDAR 障害物 (北が上・東が右, 中心=天頂, 2026-11-25)", fontsize=13)
fig.legend(handles=LEGEND, loc="lower center", ncol=5, fontsize=9, frameon=False)
fig.subplots_adjust(left=0.02, right=0.98, top=0.82, bottom=0.12, wspace=0.12)
fig.savefig(OUT / "sky_tracks_all_sites.png", dpi=120)
plt.close(fig)

with open(OUT / "sky_tracks_stats.csv", "w", encoding="utf-8-sig", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0]))
    w.writeheader()
    w.writerows(rows)
for r in rows:
    print(r)
