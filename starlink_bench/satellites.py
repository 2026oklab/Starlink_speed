"""Starlink satellite geometry for a trial.

Positions come from CelesTrak's Starlink TLEs (cached in cache/tle/, not
committed) propagated with SGP4 (`sgp4` package). If `sgp4` is missing a
simple J2 mean-element propagator is used instead (about 1-2 deg error
for a fresh TLE; marked as `propagator=j2_fallback`).

For every second of the trial we compute the azimuth / elevation of all
satellites above the horizon at the dish position and classify those that
the dish could use (elevation >= 25 deg and inside the dish field of view
around its boresight) as clear or blocked according to
  * the LiDAR sky mask (static occupancy and the per-second frames), and
  * the dish's own obstruction map.
The TLE lines of the satellites that were visible are saved in the trial
(starlink_tle_used.tle) so the computation can be repeated later.

Note: Starlink does not tell which satellite actually serves the dish, so
these are "how many usable / clear satellites were available" metrics.
"""
from __future__ import annotations

import math
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from .common import REPO_ROOT, log

TLE_CACHE = REPO_ROOT / "cache" / "tle"
MU = 398600.4418          # km^3/s^2
RE = 6378.137             # km (WGS84)
J2 = 1.08262668e-3
F_WGS = 1 / 298.257223563

try:
    from sgp4.api import SatrecArray, Satrec  # type: ignore
except ImportError:  # pragma: no cover
    SatrecArray = Satrec = None


# ------------------------------------------------------------------- TLE files
def fetch_tle(url: str, max_age_h: float = 12.0, timeout: float = 30.0) -> Optional[Path]:
    """Download the Starlink TLE set unless a cache file is newer than max_age_h."""
    TLE_CACHE.mkdir(parents=True, exist_ok=True)
    newest = latest_cached()
    if newest is not None and time.time() - newest.stat().st_mtime < max_age_h * 3600:
        return newest
    try:
        import requests
        r = requests.get(url, timeout=timeout, headers={"User-Agent": "starlink_bench"})
        r.raise_for_status()
        text = r.text
        if text.count("\n1 ") < 100:
            raise ValueError("unexpected TLE response")
        p = TLE_CACHE / time.strftime("starlink_%Y%m%d_%H%M.tle", time.gmtime())
        p.write_text(text, encoding="utf-8")
        return p
    except Exception as e:  # noqa: BLE001
        log(f"  TLE の取得に失敗 ({e.__class__.__name__}: {str(e)[:80]})" +
            (f" -> キャッシュ {newest.name} を使用" if newest else ""))
        return newest


def latest_cached(near_unix: Optional[float] = None) -> Optional[Path]:
    files = sorted(TLE_CACHE.glob("starlink_*.tle")) if TLE_CACHE.exists() else []
    if not files:
        return None
    if near_unix is None:
        return files[-1]
    return min(files, key=lambda p: abs(p.stat().st_mtime - near_unix))


def parse_tle(text: str) -> List[Tuple[str, str, str]]:
    lines = [l.rstrip() for l in text.splitlines() if l.strip()]
    out, i = [], 0
    while i < len(lines):
        if lines[i].startswith("1 ") and i + 1 < len(lines) and lines[i + 1].startswith("2 "):
            out.append(("", lines[i], lines[i + 1]))
            i += 2
        elif i + 2 < len(lines) and lines[i + 1].startswith("1 ") and lines[i + 2].startswith("2 "):
            out.append((lines[i].strip(), lines[i + 1], lines[i + 2]))
            i += 3
        else:
            i += 1
    return out


def tle_epoch_unix(l1: str) -> float:
    yy = int(l1[18:20])
    doy = float(l1[20:32])
    year = 2000 + yy if yy < 57 else 1900 + yy
    return (_days_from_civil(year, 1, 1) + doy - 1) * 86400.0


def _days_from_civil(y: int, m: int, d: int) -> int:
    y -= m <= 2
    era = y // 400
    yoe = y - era * 400
    doy = (153 * (m + (-3 if m > 2 else 9)) + 2) // 5 + d - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe - 719468


def mean_altitude_km(l2: str) -> float:
    n = float(l2[52:63]) * 2 * math.pi / 86400.0
    return (MU / n ** 2) ** (1 / 3) - RE


# ------------------------------------------------------------------ propagation
def _jd(unix: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    day = np.floor(unix / 86400.0)
    return 2440587.5 + day, (unix - day * 86400.0) / 86400.0


def gmst_rad(unix: np.ndarray) -> np.ndarray:
    jd, fr = _jd(unix)
    t = (jd - 2451545.0 + fr) / 36525.0
    g = (67310.54841 + (876600.0 * 3600 + 8640184.812866) * t + 0.093104 * t ** 2 - 6.2e-6 * t ** 3)
    return np.radians((g % 86400.0) / 240.0)


class Propagator:
    def __init__(self, tles: List[Tuple[str, str, str]]):
        self.tles = tles
        self.kind = "sgp4" if SatrecArray is not None else "j2_fallback"
        if self.kind == "sgp4":
            self.arr = SatrecArray([Satrec.twoline2rv(l1, l2) for _, l1, l2 in tles])
        else:
            self._init_j2()

    def teme(self, unix: np.ndarray) -> np.ndarray:
        """Positions (n_sat, n_t, 3) [km] in TEME (NaN where propagation failed)."""
        unix = np.atleast_1d(np.asarray(unix, float))
        if self.kind == "sgp4":
            jd, fr = _jd(unix)
            e, r, _ = self.arr.sgp4(jd, fr)
            r = np.asarray(r, float)
            r[np.asarray(e) != 0] = np.nan
            return r
        return self._j2(unix)

    # --- J2 secular mean-element propagation (fallback)
    def _init_j2(self) -> None:
        f = lambda l, a, b: np.array([float(x[a:b]) for x in l])  # noqa: E731
        l1 = [t[1] for t in self.tles]
        l2 = [t[2] for t in self.tles]
        self.ep = np.array([tle_epoch_unix(x) for x in l1])
        self.ndot = f(l1, 33, 43) * 2 * math.pi / 86400.0 ** 2     # rad/s^2 (TLE gives ndot/2 in rev/day^2)
        self.inc = np.radians(f(l2, 8, 16))
        self.raan = np.radians(f(l2, 17, 25))
        self.ecc = np.array([float("0." + x[26:33].strip()) for x in l2])
        self.argp = np.radians(f(l2, 34, 42))
        self.m0 = np.radians(f(l2, 43, 51))
        self.n = f(l2, 52, 63) * 2 * math.pi / 86400.0
        self.a = (MU / self.n ** 2) ** (1 / 3)
        p = self.a * (1 - self.ecc ** 2)
        k = 1.5 * J2 * (RE / p) ** 2 * self.n
        si2 = np.sin(self.inc) ** 2
        self.draan = -k * np.cos(self.inc)
        self.dargp = k * (2 - 2.5 * si2)
        self.dm = self.n + k * np.sqrt(1 - self.ecc ** 2) * (1 - 1.5 * si2)

    def _j2(self, unix: np.ndarray) -> np.ndarray:
        dt = unix[None, :] - self.ep[:, None]
        c = lambda v: v[:, None]  # noqa: E731
        M = c(self.m0) + c(self.dm) * dt + c(self.ndot) * dt ** 2
        e = c(self.ecc)
        E = M.copy()
        for _ in range(6):
            E = E - (E - e * np.sin(E) - M) / (1 - e * np.cos(E))
        nu = 2 * np.arctan2(np.sqrt(1 + e) * np.sin(E / 2), np.sqrt(1 - e) * np.cos(E / 2))
        r = c(self.a) * (1 - e * np.cos(E))
        u = c(self.argp) + c(self.dargp) * dt + nu
        O = c(self.raan) + c(self.draan) * dt
        i = c(self.inc)
        x = r * (np.cos(O) * np.cos(u) - np.sin(O) * np.sin(u) * np.cos(i))
        y = r * (np.sin(O) * np.cos(u) + np.cos(O) * np.sin(u) * np.cos(i))
        z = r * np.sin(u) * np.sin(i)
        return np.stack([x, y, z], axis=-1)


def observer_ecef(lat: float, lon: float, h_m: float = 0.0) -> np.ndarray:
    la, lo = math.radians(lat), math.radians(lon)
    e2 = F_WGS * (2 - F_WGS)
    N = RE / math.sqrt(1 - e2 * math.sin(la) ** 2)
    h = h_m / 1000.0
    return np.array([(N + h) * math.cos(la) * math.cos(lo), (N + h) * math.cos(la) * math.sin(lo),
                     (N * (1 - e2) + h) * math.sin(la)])


def azel(r_teme: np.ndarray, unix: np.ndarray, lat: float, lon: float, h_m: float = 0.0
         ) -> Tuple[np.ndarray, np.ndarray]:
    """TEME positions (n_sat, n_t, 3) -> azimuth, elevation [deg] (n_sat, n_t)."""
    g = gmst_rad(np.asarray(unix, float))[None, :]
    x, y, z = r_teme[..., 0], r_teme[..., 1], r_teme[..., 2]
    xe = np.cos(g) * x + np.sin(g) * y
    ye = -np.sin(g) * x + np.cos(g) * y
    o = observer_ecef(lat, lon, h_m)
    dx, dy, dz = xe - o[0], ye - o[1], z - o[2]
    la, lo = math.radians(lat), math.radians(lon)
    e = -math.sin(lo) * dx + math.cos(lo) * dy
    n = -math.sin(la) * math.cos(lo) * dx - math.sin(la) * math.sin(lo) * dy + math.cos(la) * dz
    u = math.cos(la) * math.cos(lo) * dx + math.cos(la) * math.sin(lo) * dy + math.sin(la) * dz
    rng = np.sqrt(dx ** 2 + dy ** 2 + dz ** 2)
    return np.degrees(np.arctan2(e, n)) % 360.0, np.degrees(np.arcsin(np.clip(u / rng, -1, 1)))


def select_visible(tles: List[Tuple[str, str, str]], t0: float, t1: float, lat: float, lon: float,
                   h_m: float = 0.0, min_alt_km: float = 330.0, max_alt_km: float = 620.0
                   ) -> List[Tuple[str, str, str]]:
    """Satellites in the operational altitude band that rise above 0 deg during [t0, t1]."""
    cand = [t for t in tles if min_alt_km <= mean_altitude_km(t[2]) <= max_alt_km]
    if not cand:
        return []
    coarse = np.arange(t0 - 60, t1 + 121, 60.0)
    keep = np.zeros(len(cand), bool)
    for i in range(0, len(cand), 2000):
        part = cand[i:i + 2000]
        _, el = azel(Propagator(part).teme(coarse), coarse, lat, lon, h_m)
        # a LEO satellite moves < 4 deg/min in elevation seen from the ground; -10 deg margin
        keep[i:i + len(part)] = np.nanmax(np.nan_to_num(el, nan=-90), axis=1) > -10
    return [t for t, k in zip(cand, keep) if k]


# ---------------------------------------------------------------- classification
def unit_enu(az_deg: np.ndarray, el_deg: np.ndarray) -> np.ndarray:
    a, e = np.radians(az_deg), np.radians(el_deg)
    return np.stack([np.cos(e) * np.sin(a), np.cos(e) * np.cos(a), np.sin(e)], axis=-1)


class LidarMask:
    """Looks up LiDAR occupancy for compass directions (from lidar_frames.npz)."""

    def __init__(self, npz_path: Path, threshold: float):
        from .lidar import SkyGrid
        z = np.load(npz_path)
        self.grid = SkyGrid(float(z["step_deg"]), float(z["el_min_deg"]))
        n = int(z["ncells"])
        self.t = z["t"]
        self.frames = np.unpackbits(z["bits"], axis=1)[:, :n].astype(bool) if len(z["t"]) else \
            np.zeros((0, n), bool)
        self.occ = self.frames.mean(axis=0) if len(self.frames) else np.zeros(n)
        self.obs = z["observed"].astype(bool) if "observed" in z.files else np.ones(n, bool)
        self.threshold = threshold
        h = float(z["heading_deg"])
        self.heading = None if math.isnan(h) else h

    def cells(self, az: np.ndarray, el: np.ndarray) -> np.ndarray:
        from .lidar import compass_to_phi
        return self.grid.index(compass_to_phi(az, self.heading), el)

    def blocked_static(self, az: np.ndarray, el: np.ndarray) -> np.ndarray:
        idx = self.cells(az, el)
        return np.where(idx >= 0, self.occ[np.maximum(idx, 0)] >= self.threshold, False)

    def unobserved(self, az: np.ndarray, el: np.ndarray) -> np.ndarray:
        """Directions the LiDAR could not see (outside its own field of view)."""
        idx = self.cells(az, el)
        return np.where(idx >= 0, ~self.obs[np.maximum(idx, 0)], True)

    def blocked_at(self, az: np.ndarray, el: np.ndarray, unix: np.ndarray, window_s: int = 2) -> np.ndarray:
        """Hit in the per-second frames within +-window_s of each time (dynamic obstacles)."""
        if len(self.t) == 0:
            return np.zeros(np.shape(az), bool)
        idx = self.cells(az, el)
        k = np.clip(np.searchsorted(self.t, unix), 0, len(self.t) - 1)
        out = np.zeros(np.shape(az), bool)
        for d in range(-window_s, window_s + 1):
            kk = np.clip(k + d, 0, len(self.t) - 1)
            near = np.abs(self.t[kk] - unix) <= window_s + 0.5
            out |= near & (idx >= 0) & self.frames[kk, np.maximum(idx, 0)]
        return out


class DishMap:
    """The dish's obstruction map: centre = zenith, north up; the radius is
    max_theta_deg of zenith angle. Values: -1 no data, <1 obstructed, 1 clear."""

    def __init__(self, csv_path: Path, meta: Dict[str, Any], east_right: bool = True,
                 max_theta_deg: Optional[float] = None):
        self.snr = np.loadtxt(csv_path, delimiter=",", ndmin=2)
        self.rows, self.cols = self.snr.shape
        mt = max_theta_deg or meta.get("max_theta_deg") or 90.0
        try:
            self.max_theta = float(mt)
        except (TypeError, ValueError):
            self.max_theta = 90.0
        self.sign = 1.0 if east_right else -1.0

    def value(self, az: np.ndarray, el: np.ndarray) -> np.ndarray:
        rpx = (90.0 - np.asarray(el)) / self.max_theta * (self.cols / 2)
        a = np.radians(az)
        c = np.floor(self.cols / 2 + self.sign * rpx * np.sin(a)).astype(int)
        r = np.floor(self.rows / 2 - rpx * np.cos(a)).astype(int)
        ok = (c >= 0) & (c < self.cols) & (r >= 0) & (r < self.rows)
        return np.where(ok, self.snr[np.clip(r, 0, self.rows - 1), np.clip(c, 0, self.cols - 1)], -1.0)


SAT_FIELDS = ["unix", "time_local", "ho_phase_s", "slot", "n_up", "n_vis", "n_fov", "n_fov_clear",
              "n_fov_blocked", "n_fov_unobserved", "n_fov_clear_dyn", "n_fov_clear_map", "n_fov_blocked_map", "frac_fov_clear",
              "best_clear_el_deg", "max_el_deg", "mean_off_boresight_deg"]


def compute(trial: Path, tles: List[Tuple[str, str, str]], t0: float, t1: float, lat: float, lon: float,
            h_m: float, scfg: Dict[str, Any], boresight: Optional[Tuple[float, float]],
            lidar: Optional[LidarMask], dmap: Optional[DishMap]) -> Dict[str, Any]:
    """Per-second satellite availability -> rows (dicts) + track arrays."""
    from .common import handover_phase, iso_local
    times = np.arange(math.floor(t0), math.ceil(t1) + 1, 1.0)
    prop = Propagator(tles)
    az, el = azel(prop.teme(times), times, lat, lon, h_m)
    el = np.nan_to_num(el, nan=-90.0)
    min_el = float(scfg.get("min_elevation_deg", 25))
    fov_half = float(scfg.get("dish_fov_half_deg", 55))
    vis = el >= min_el
    if boresight is not None:
        b = unit_enu(np.array(boresight[0]), np.array(boresight[1]))
        off = np.degrees(np.arccos(np.clip(unit_enu(az, el) @ b, -1, 1)))
        fov = vis & (off <= fov_half)
    else:
        off = np.full(el.shape, np.nan)
        fov = vis
    T = np.broadcast_to(times[None, :], el.shape)
    blk = lidar.blocked_static(az, el) if lidar is not None and lidar.heading is not None else None
    dyn = lidar.blocked_at(az, el, T) if lidar is not None and lidar.heading is not None else None
    unob = lidar.unobserved(az, el) if blk is not None else None
    mv = dmap.value(az, el) if dmap is not None else None
    rows = []
    for k, t in enumerate(times):
        f = fov[:, k]
        row: Dict[str, Any] = {"unix": t, "time_local": iso_local(t), "ho_phase_s": round(handover_phase(t), 1),
                               "slot": int((t - 12) // 15), "n_up": int((el[:, k] > 0).sum()),
                               "n_vis": int(vis[:, k].sum()), "n_fov": int(f.sum()),
                               "max_el_deg": round(float(el[:, k].max()), 1) if len(el) else None}
        if f.any() and boresight is not None:
            row["mean_off_boresight_deg"] = round(float(np.mean(off[f, k])), 1)
        if blk is not None:
            seen = f & ~unob[:, k]
            clear = seen & ~blk[:, k]
            row["n_fov_clear"] = int(clear.sum())
            row["n_fov_blocked"] = int((seen & blk[:, k]).sum())
            row["n_fov_unobserved"] = int((f & unob[:, k]).sum())
            row["n_fov_clear_dyn"] = int((clear & ~dyn[:, k]).sum())
            row["frac_fov_clear"] = round(float(clear.sum()) / seen.sum(), 3) if seen.any() else None
            row["best_clear_el_deg"] = round(float(el[clear, k].max()), 1) if clear.any() else None
        if mv is not None:
            row["n_fov_clear_map"] = int((f & (mv[:, k] >= 1.0)).sum())
            row["n_fov_blocked_map"] = int((f & (mv[:, k] >= 0) & (mv[:, k] < 1.0)).sum())
        rows.append(row)
    used = np.nonzero((el > 0).any(axis=1))[0]
    return {"rows": rows, "times": times, "az": az[used], "el": el[used], "fov": fov[used],
            "blocked": None if blk is None else (blk & ~unob)[used], "tles": [tles[i] for i in used],
            "propagator": prop.kind, "min_el": min_el, "fov_half": fov_half}


def save_tle_subset(path: Path, tles: List[Tuple[str, str, str]]) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for name, l1, l2 in tles:
            if name:
                f.write(name + "\n")
            f.write(l1 + "\n" + l2 + "\n")
