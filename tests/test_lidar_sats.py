"""Offline checks for the LiDAR decoders, sky grid, dish detection and the
satellite propagator. No hardware or network needed (the satellite part
uses a cached TLE file if present).

  python tests/test_lidar_sats.py
"""
from __future__ import annotations

import math
import struct
import sys
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from starlink_bench import lidar, satellites  # noqa: E402
import mock_lidar_l2 as mock  # noqa: E402


def test_crc():
    def bitwise(data, crc=0xFFFF):
        for b in data:
            tmp = b ^ (crc & 0xFF)
            tmp = (tmp ^ (tmp << 4)) & 0xFF
            crc = ((crc >> 8) ^ (tmp << 8) ^ (tmp << 3) ^ (tmp >> 4)) & 0xFFFF
        return crc
    data = bytes(range(256)) * 3
    assert lidar.crc_x25(data) == bitwise(data)


def _mav_frame(seq, msgid, payload):
    payload = payload.rstrip(b"\0") or b"\0"   # MAVLink v2 truncates trailing zeros
    hdr = bytes([len(payload), 0, 0, seq & 0xFF, 1, 1, msgid & 0xFF, 0, 0])
    crc = lidar.crc_x25(bytes([lidar._MAV_CRC_EXTRA[msgid]]), lidar.crc_x25(hdr + payload))
    return b"\xfd" + hdr + payload + struct.pack("<H", crc)


def test_l1_roundtrip():
    rng = np.random.default_rng(3)
    pid = 77
    h_start, h_step, v_start, v_span = 12.0, 1.5, -5.0, 0.8
    b_axis, theta, ksi = 7.0, 0.01, -0.02
    aux = bytearray(209)
    struct.pack_into("<4f", aux, 20, h_start, h_step, v_start, v_span)
    struct.pack_into("<3f", aux, 72, b_axis, theta, ksi)
    struct.pack_into("<HH", aux, 84, pid, 0)
    rng_mm = rng.integers(0, 20000, 120).astype(np.uint16)
    rng_mm[:5] = 0
    dist = struct.pack("<HHH", pid, 0, 240) + rng_mm.tobytes()
    imu = struct.pack("<10fH", 0, 0, 0, 1, 0, 0, 0, 0.1, 0.2, 9.8, 5)
    stream = _mav_frame(1, 17, bytes(aux)) + b"\x00junk" + _mav_frame(2, 16, dist) + _mav_frame(3, 19, imu)
    p = lidar.MavlinkParser()
    msgs = []
    for i in range(0, len(stream), 37):      # arrive in pieces
        msgs += p.feed(stream[i:i + 37])
    assert [m for m, _ in msgs] == [17, 16, 19], msgs
    got = lidar.decode_l1_pairs([msgs[0][1]], [msgs[1][1]])
    # scalar reference from the Unitree document
    ref = []
    st, ct, sk, ck = math.sin(theta), math.cos(theta), math.sin(ksi), math.cos(ksi)
    for j in range(120):
        if rng_mm[j] == 0:
            continue
        r = rng_mm[j] * 0.001
        a = math.radians(v_start + j * v_span)
        b = math.radians(h_start + j * h_step / 120)
        A = (-ct * sk + st * math.sin(a) * ck) * r + b_axis / 1000
        B = math.cos(a) * ck * r
        ref.append((math.cos(b) * A - math.sin(b) * B, math.sin(b) * A + math.cos(b) * B,
                    (st * sk + ct * math.sin(a) * ck) * r + 0.0445))
    assert np.allclose(got, np.array(ref), atol=1e-4)
    assert abs(struct.unpack_from("<f", msgs[2][1], 36)[0] - 9.8) < 1e-6


def test_l2_decode():
    rng = np.random.default_rng(4)
    prm = dict(a=0.01, b=0.02, tb=0.003, ab=-0.004, beta=0.05, xi=0.03, rb=2.0, rs=0.001)
    ranges = rng.integers(0, 30000, 300).astype(np.uint16)
    ranges[10:20] = 0
    hs, hst, amin, ainc = 1.0, 0.002, -0.2, 0.006
    hdr = b"\x55\xaa\x05\x0a" + struct.pack("<II", 102, 1044)
    body = (struct.pack("<IIII", 9, 1020, 0, 0) + struct.pack("<II7f", 0, 0, 0, 0, 0, 0, 0, 0, 0) +
            struct.pack("<8f", prm["a"], prm["b"], prm["tb"], prm["ab"], prm["beta"], prm["xi"], prm["rb"], prm["rs"]) +
            struct.pack("<8fI", hs, hst, 0.1, 0.05, 40.0, amin, ainc, 1e-5, 280) +
            ranges.tobytes() + bytes(300))
    pkt = hdr + body + bytes(12)
    assert len(pkt) == 1044
    xyz, seq = lidar.decode_l2_points(pkt)
    ref = []
    sb, cb, sx, cx = (math.sin(prm["beta"]), math.cos(prm["beta"]), math.sin(prm["xi"]), math.cos(prm["xi"]))
    for j in range(280):
        if ranges[j] < 1:
            continue
        r = prm["rs"] * (ranges[j] + prm["rb"])
        if r < 0.05 or r > 40:
            continue
        al = amin + prm["ab"] + j * ainc
        th = hs + prm["tb"] + j * hst
        A = (-cb * sx + sb * cx * math.sin(al)) * r + prm["b"]
        B = math.cos(al) * cx * r
        C = (sb * sx + cb * cx * math.sin(al)) * r
        ref.append((math.cos(th) * A - math.sin(th) * B, math.sin(th) * A + math.cos(th) * B, C + prm["a"]))
    assert seq.tolist() == [9]
    assert np.allclose(xyz, np.array(ref), atol=2e-4), np.abs(xyz - np.array(ref)).max()


def test_grid():
    g = lidar.SkyGrid(2.0, -10.0)
    idx = g.index(g.cell_phi, g.cell_el)
    assert (idx == np.arange(g.size)).all()
    assert abs(g.solid[g.cell_el >= 0].sum() - 2 * math.pi) < 1e-6
    assert g.index(np.array([10.0]), np.array([-20.0]))[0] == -1


def _scene_cloud(heading=30.0, roll=3.0, n=400000):
    """Static cloud of the mock scene in the LiDAR frame + its IMU 'up' vector."""
    R = mock.rot(heading, roll)
    rng = np.random.default_rng(5)
    v = rng.normal(size=(n, 3))
    v /= np.linalg.norm(v, axis=1, keepdims=True)
    r = mock.cast(mock.LIDAR_POS, v @ R.T)
    ok = np.isfinite(r)
    return (v[ok] * r[ok, None]).astype(np.float32), R.T @ np.array([0, 0, 1.0])


def test_import_scene():
    pts, up = _scene_cloud()
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "scene.npz"
        np.savez(f, xyz=pts)
        env = lidar.import_cloud(f, {"mount": "beside", "self_exclude_radius_m": 0.4}, Path(td) / "out", heading_deg=30.0,
                                 dish_az_deg=0.0, dish_el_deg=65.0, up=list(up))
        assert env["dish_found"], env
        assert abs(env["dish_tilt_deg"] - 25) < 2, env["dish_tilt_deg"]
        assert abs(env["dish_boresight_az_deg"] - 0) < 3 or abs(env["dish_boresight_az_deg"] - 360) < 3
        assert abs(env["lidar_tilt_deg"] - 3) < 0.5
        # ground truth: cast from the dish centre through every cell centre
        g = lidar.SkyGrid(2.0, -10.0)
        m = g.cell_el >= 25
        az = (30.0 - g.cell_phi) % 360
        d = satellites.unit_enu(az, g.cell_el)
        hit = np.isfinite(mock.cast(np.zeros(3), d, plate=False))
        truth = 100 * g.solid[m & ~hit].sum() / g.solid[m].sum()
        print(f"  open >25deg: lidar {env['lidar_open_above_25deg_pct']} %, truth {truth:.1f} %  "
              f"sectors {env['by_sector_above_25deg']}")
        assert abs(env["lidar_open_above_25deg_pct"] - truth) < 4
        assert env["by_sector_above_25deg"]["N"] < 50 and env["by_sector_above_25deg"]["SE"] > 95
        assert (Path(td) / "out" / "lidar_cloud.ply").exists()
        assert lidar.load_cloud_file(Path(td) / "out" / "lidar_cloud.ply").shape[0] > 1000


def test_heading_auto():
    pts, up = _scene_cloud(heading=75.0, roll=-2.0)
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "scene.npz"
        np.savez(f, xyz=pts)
        env = lidar.import_cloud(f, {"mount": "beside"}, Path(td), heading_deg=None, dish_az_deg=0.0, dish_el_deg=65.0,
                                 up=list(up))
        h = env["heading_deg"]
        assert env["heading_source"].startswith("dish_plate")
        assert min(abs(h - 75), abs(h - 75 + 360), abs(h - 75 - 360)) < 3, h


def test_dish_center():
    """LiDAR on the plate: antenna angle from the IMU, heading from the dish azimuth,
    low sky on the far side outside the LiDAR's own field of view."""
    R, pos = mock.pose_on_dish(30.0)
    rng = np.random.default_rng(6)
    v = rng.normal(size=(600000, 3))
    v /= np.linalg.norm(v, axis=1, keepdims=True)
    v = v[v[:, 2] >= math.sin(math.radians(-6))]          # L2-like field of view (LiDAR frame)
    r = mock.cast(pos, v @ R.T)
    ok = np.isfinite(r)
    pts = (v[ok] * r[ok, None]).astype(np.float32)
    up = R.T @ np.array([0, 0, 1.0])
    cfg = {"mount": "dish_center", "fov_min_el_deg": -5}
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "scene.npz"
        np.savez(f, xyz=pts)
        env = lidar.import_cloud(f, cfg, Path(td), heading_deg=None, dish_az_deg=0.0, dish_el_deg=65.0, up=list(up))
        assert env["dish_method"] == "lidar_on_dish_imu"
        assert abs(env["dish_tilt_deg"] - 25) < 0.5 and abs(env["dish_boresight_el_deg"] - 65) < 0.5
        assert env["heading_source"] == "dish_axis_vs_reported_azimuth", env["heading_source"]
        assert abs(env["heading_deg"] - 30) < 1, env["heading_deg"]
        g = lidar.SkyGrid(2.0, -10.0)
        az = lidar.phi_to_compass(g.cell_phi, env["heading_deg"])
        d = satellites.unit_enu(az, g.cell_el)
        hit = np.isfinite(mock.cast(pos, d, plate=False))
        b = satellites.unit_enu(np.array(0.0), np.array(65.0))
        fov = (g.cell_el >= 25) & (np.degrees(np.arccos(np.clip(d @ b, -1, 1))) <= 55)
        truth = 100 * g.solid[fov & ~hit].sum() / g.solid[fov].sum()
        print(f"  dish_center: tilt {env['dish_tilt_deg']}, heading {env['heading_deg']}, open in FOV "
              f"{env['lidar_open_fov_pct']} % (truth {truth:.1f} %), unobserved sky {env['lidar_unobserved_sky_pct']} %")
        assert abs(env["lidar_open_fov_pct"] - truth) < 4
        assert env["lidar_unobserved_fov_pct"] == 0 and env["lidar_unobserved_sky_pct"] > 0


def test_sats():
    tle = satellites.latest_cached()
    if tle is None:
        print("  (no cached TLE: satellite test skipped; run `python -m starlink_bench sats --fetch`)")
        return
    tles = satellites.parse_tle(tle.read_text(encoding="utf-8"))
    ep = max(satellites.tle_epoch_unix(l1) for _, l1, _ in tles)
    t0 = ep + 600
    sel = satellites.select_visible(tles, t0, t0 + 120, 35.68, 139.77)
    times = np.arange(t0, t0 + 120, 10.0)
    p = satellites.Propagator(sel)
    az, el = satellites.azel(p.teme(times), times, 35.68, 139.77)
    n25 = (el >= 25).sum(axis=0)
    print(f"  {len(tles)} TLEs, {len(sel)} rise above horizon, {n25.min()}-{n25.max()} above 25 deg ({p.kind})")
    assert 3 <= n25.mean() <= 200
    if p.kind == "sgp4":
        satellites.SatrecArray, keep = None, satellites.SatrecArray
        try:
            q = satellites.Propagator(sel[:200])
            az2, el2 = satellites.azel(q.teme(times), times, 35.68, 139.77)
        finally:
            satellites.SatrecArray = keep
        m = (el[:200] > 20)
        d = np.degrees(np.arccos(np.clip(
            (satellites.unit_enu(az[:200], el[:200]) * satellites.unit_enu(az2, el2)).sum(-1), -1, 1)))[m]
        print(f"  J2 fallback vs SGP4: median {np.median(d):.2f} deg, p95 {np.percentile(d, 95):.2f} deg")
        assert np.median(d) < 2.0


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"ok {name}")
