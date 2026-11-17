"""Estimate sky openness (開空率) from an upward-looking fisheye (全天) photo.

Method (standard hemispherical-photo approach):
  1. find the circular image area (auto, or --cx/--cy/--radius)
  2. classify sky pixels by thresholding the blue channel (Otsu), or a fixed
     --threshold
  3. assume an equidistant fisheye (zenith angle proportional to radius)
     covering --fov degrees (default 180)
Outputs several definitions so they can be compared:
  * sky_open_ratio_pct      : sky area / circle area in the photo (common
                              "開空率" definition in forestry/surveying)
  * sky_open_solid_angle_pct: weighted by true solid angle
  * open_above_25deg_pct    : openness in the region above 25° elevation
                              (Starlink terminals only use satellites above
                              roughly 25° elevation)
  * by_sector / by_elevation: openness per 45° azimuth sector and band
An overlay PNG is written so a person can check the sky/obstacle split.
ALWAYS check the overlay: bright buildings or white snow can be mistaken for
sky; adjust --threshold if needed.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Dict, Optional

import numpy as np

from .common import read_json, write_json


def otsu(values: np.ndarray) -> float:
    hist, edges = np.histogram(values, bins=256, range=(0, 256))
    hist = hist.astype(float)
    w0 = np.cumsum(hist)
    w1 = w0[-1] - w0
    m = np.cumsum(hist * np.arange(256))
    mu0 = m / np.maximum(w0, 1)
    mu1 = (m[-1] - m) / np.maximum(w1, 1)
    between = w0 * w1 * (mu0 - mu1) ** 2
    return float(np.argmax(between))


def find_circle(gray: np.ndarray):
    h, w = gray.shape
    mask = gray > 25
    rows = np.where(mask.mean(axis=1) > 0.01)[0]
    cols = np.where(mask.mean(axis=0) > 0.01)[0]
    if rows.size and cols.size:
        y0, y1, x0, x1 = rows[0], rows[-1], cols[0], cols[-1]
        bw, bh = x1 - x0, y1 - y0
        # A black frame around the circle exists only if the lit area is
        # clearly smaller than the frame in both directions.
        if bw < 0.97 * w or bh < 0.97 * h:
            return (x0 + x1) / 2, (y0 + y1) / 2, max(bw, bh) / 2
    return w / 2, h / 2, min(w, h) / 2


def analyze_photo(path: Path, cx: Optional[float] = None, cy: Optional[float] = None,
                  radius: Optional[float] = None, fov: float = 180.0,
                  threshold: Optional[float] = None, north_deg: float = 0.0,
                  max_px: int = 1600) -> Dict[str, Any]:
    from PIL import Image, ImageDraw, ImageOps

    img = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    scale = 1.0
    if max(img.size) > max_px:
        scale = max_px / max(img.size)
        img = img.resize((int(img.width * scale), int(img.height * scale)), Image.LANCZOS)
    a = np.asarray(img).astype(np.float32)
    gray = a.mean(axis=2)
    h, w = gray.shape
    acx, acy, ar = find_circle(gray)
    cx = acx if cx is None else cx * scale
    cy = acy if cy is None else cy * scale
    R = ar if radius is None else radius * scale

    yy, xx = np.mgrid[0:h, 0:w]
    dx, dy = xx - cx, yy - cy
    r = np.hypot(dx, dy)
    inside = r <= R
    blue = a[:, :, 2]
    thr = otsu(blue[inside]) if threshold is None else float(threshold)
    sky = (blue > thr) & inside

    theta = (r / R) * math.radians(fov / 2)            # zenith angle
    elev = 90 - np.degrees(theta)
    with np.errstate(divide="ignore", invalid="ignore"):
        wgt = np.where(theta > 0, np.sin(theta) / np.maximum(theta, 1e-9), 1.0)
    # azimuth: 0 = north (image up unless --north-deg), clockwise
    az = (np.degrees(np.arctan2(dx, -dy)) - north_deg) % 360

    def ratio(m):
        n = (inside & m).sum()
        return round(100 * float((sky & m).sum()) / float(n), 1) if n else None

    hemi = inside & (elev >= 0)
    res: Dict[str, Any] = {
        "photo": path.name, "threshold_blue": round(thr, 1), "fov_deg": fov,
        "circle": {"cx": round(cx / scale, 1), "cy": round(cy / scale, 1), "radius": round(R / scale, 1)},
        "sky_open_ratio_pct": ratio(hemi),
        "sky_open_solid_angle_pct": round(100 * float((wgt * (sky & hemi)).sum() / (wgt * hemi).sum()), 1),
        "open_above_25deg_pct": ratio(elev >= 25),
        "open_above_40deg_pct": ratio(elev >= 40),
        "by_elevation": {f"{lo}-{hi}deg": ratio((elev >= lo) & (elev < hi))
                         for lo, hi in ((0, 25), (25, 45), (45, 65), (65, 91))},
        "by_sector": {name: ratio((az >= i * 45 - 22.5) & (az < i * 45 + 22.5) if i else
                                  ((az >= 337.5) | (az < 22.5)))
                      for i, name in enumerate(["N", "NE", "E", "SE", "S", "SW", "W", "NW"])},
        "projection": "equidistant (assumed)",
        "note": "Check the overlay image. Adjust --threshold if sky/obstacles are misclassified.",
    }

    # overlay
    ov = a.copy()
    ov[sky] = ov[sky] * 0.5 + np.array([60, 200, 255]) * 0.5
    obst = inside & ~sky
    ov[obst] = ov[obst] * 0.5 + np.array([235, 80, 50]) * 0.5
    ov[~inside] *= 0.3
    out = Image.fromarray(ov.clip(0, 255).astype(np.uint8))
    d = ImageDraw.Draw(out)
    for e in (25, 45, 65):
        rr = R * (90 - e) / (fov / 2)
        d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], outline=(255, 255, 255), width=2)
        d.text((cx + 4, cy - rr + 2), f"{e} deg", fill=(255, 255, 255))
    d.ellipse([cx - R, cy - R, cx + R, cy + R], outline=(255, 255, 0), width=2)
    nx = cx + R * math.sin(math.radians(north_deg))
    ny = cy - R * math.cos(math.radians(north_deg))
    d.line([cx, cy, nx, ny], fill=(255, 255, 0), width=2)
    d.text((nx + 4, ny + 4), "N", fill=(255, 255, 0))
    d.text((10, 10), f"sky {res['sky_open_ratio_pct']}%  (>25deg: {res['open_above_25deg_pct']}%)  thr={thr:.0f}",
           fill=(255, 255, 255))
    res["_overlay"] = out
    return res


def run_cli(args) -> Dict[str, Any]:
    path = Path(args.photo)
    res = analyze_photo(path, args.cx, args.cy, args.radius, args.fov, args.threshold, args.north_deg)
    overlay = res.pop("_overlay")
    out_dir = Path(args.trial) if args.trial else path.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    ov_path = out_dir / f"sky_{path.stem}_overlay.png"
    overlay.thumbnail((900, 900))
    overlay.save(ov_path)
    res["overlay"] = ov_path.name
    write_json(out_dir / f"sky_{path.stem}.json", res)
    print(f"開空率 (写真面積比)      : {res['sky_open_ratio_pct']} %")
    print(f"開空率 (立体角重み)      : {res['sky_open_solid_angle_pct']} %")
    print(f"仰角25°以上の開空率      : {res['open_above_25deg_pct']} %")
    print(f"方位別                   : {res['by_sector']}")
    print(f"判定画像 (必ず目視確認)  : {ov_path}")
    if args.trial:
        mpath = out_dir / "metadata.json"
        meta = read_json(mpath)
        if meta is not None:
            md = meta.setdefault("metadata", {})
            meta.setdefault("sky_photo_analysis", {})[path.name] = res
            if md.get("sky_open_ratio_pct") in (None, "") or args.set:
                md["sky_open_ratio_pct"] = res["sky_open_ratio_pct"]
                md["sky_open_method"] = "fisheye_photo_auto"
                print("-> metadata.json の sky_open_ratio_pct を更新しました")
            write_json(mpath, meta)
            from . import analyze
            analyze.analyze_trial(out_dir, plots=False)
            analyze.aggregate()
    return res
