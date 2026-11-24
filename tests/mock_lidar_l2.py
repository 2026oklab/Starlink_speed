"""Synthetic Unitree L2 for testing without hardware.

Ray-casts a small scene and sends real L2 UDP packets (point + IMU) to
127.0.0.1:6201, so `starlink_bench lidar ...` and `run` can be tested.

Scene (x = east, y = north, z = up, origin = dish centre):
  * ground 0.8 m below the dish
  * building to the north: x -10..6 m, y 8..20 m, 10 m high above the dish
  * tree canopy to the south-west: sphere at (-6, -5, 5), radius 2.5 m
  * dish plate 0.30 x 0.25 m facing azimuth 0 deg, elevation 65 deg
LiDAR (--mount dish_center, default): 8 cm above the centre of the plate,
its z axis = plate normal, x axis (seen from above) towards azimuth --heading.
LiDAR (--mount beside): 0.7 m east of and 0.35 m below the dish, x axis
towards azimuth --heading, rolled by --roll degrees.

  python tests/mock_lidar_l2.py [--mount dish_center|beside] [--heading 30] [--roll 3] [--seconds 0]
"""
from __future__ import annotations

import argparse
import math
import socket
import struct
import time

import numpy as np

PLATE_N = np.array([0.0, math.cos(math.radians(65)), math.sin(math.radians(65))])
PLATE_E1 = np.array([1.0, 0.0, 0.0])
PLATE_E2 = np.cross(PLATE_N, PLATE_E1)
LIDAR_POS = np.array([0.7, 0.0, -0.35])


def pose_on_dish(heading_deg: float) -> tuple:
    """(R LiDAR->world, position) for a LiDAR sitting on the plate centre."""
    z = PLATE_N
    h = np.array([math.sin(math.radians(heading_deg)), math.cos(math.radians(heading_deg)), 0.0])
    x = h - (h @ z) / z[2] * np.array([0.0, 0.0, 1.0])   # in the plate plane, horizontal projection = h
    x /= np.linalg.norm(x)
    return np.stack([x, np.cross(z, x), z], axis=1), PLATE_N * 0.08


def rot(heading_deg: float, roll_deg: float) -> np.ndarray:
    """LiDAR frame -> world (ENU)."""
    yaw = math.radians(90 - heading_deg)
    r = math.radians(roll_deg)
    rz = np.array([[math.cos(yaw), -math.sin(yaw), 0], [math.sin(yaw), math.cos(yaw), 0], [0, 0, 1]])
    rx = np.array([[1, 0, 0], [0, math.cos(r), -math.sin(r)], [0, math.sin(r), math.cos(r)]])
    return rz @ rx


def cast(o: np.ndarray, d: np.ndarray, max_r: float = 30.0, plate: bool = True) -> np.ndarray:
    """Ranges [m] along unit directions d (N,3) from origin o; inf = no hit."""
    t = np.full(len(d), np.inf)
    # ground z = -0.8
    with np.errstate(divide="ignore", invalid="ignore"):
        tg = (-0.8 - o[2]) / d[:, 2]
    t = np.where((tg > 0), np.minimum(t, tg), t)
    # building box (slab method)
    lo, hi = np.array([-10.0, 8.0, -0.8]), np.array([6.0, 20.0, 10.0])
    with np.errstate(divide="ignore", invalid="ignore"):
        t1, t2 = (lo - o) / d, (hi - o) / d
    tn = np.nanmax(np.minimum(t1, t2), axis=1)
    tf = np.nanmin(np.maximum(t1, t2), axis=1)
    hit = (tn <= tf) & (tf > 0)
    t = np.where(hit, np.minimum(t, np.maximum(tn, 0)), t)
    # tree canopy (sphere)
    c, rr = np.array([-6.0, -5.0, 5.0]), 2.5
    oc = o - c
    b = d @ oc
    disc = b ** 2 - (oc @ oc - rr ** 2)
    ts = -b - np.sqrt(np.maximum(disc, 0))
    t = np.where((disc > 0) & (ts > 0), np.minimum(t, ts), t)
    # dish plate
    with np.errstate(divide="ignore", invalid="ignore"):
        tp = -((o @ PLATE_N)) / (d @ PLATE_N)
    p = o + d * tp[:, None]
    inside = (np.abs(p @ PLATE_E1) < 0.15) & (np.abs(p @ PLATE_E2) < 0.125) & (tp > 0) & plate
    t = np.where(inside, np.minimum(t, tp), t)
    return np.where(t <= max_r, t, np.inf)


def point_packet(seq: int, ranges_mm: np.ndarray, h_start: float, h_step: float, a_min: float, a_inc: float) -> bytes:
    hdr = b"\x55\xaa\x05\x0a" + struct.pack("<II", 102, 1044)
    info = struct.pack("<IIII", seq, 1020, int(time.time()), 0)
    state = struct.pack("<II7f", 0, 0, 0.01, 0, 0, 35.0, 0, 0, 30.0)
    param = struct.pack("<8f", 0, 0, 0, 0, 0, 0, 0, 0.001)
    line = struct.pack("<8fI", h_start, h_step, 0.1, 0.05, 40.0, a_min, a_inc, 1e-5, 300)
    body = info + state + param + line + ranges_mm.astype("<u2").tobytes() + bytes(300)
    pkt = hdr + body
    return pkt + struct.pack("<II", 0, 0) + b"\x00\x00\x00\xff"


def imu_packet(seq: int, acc: np.ndarray) -> bytes:
    hdr = b"\x55\xaa\x05\x0a" + struct.pack("<II", 104, 80)
    body = struct.pack("<IIII", seq, 56, int(time.time()), 0) + struct.pack("<4f3f3f", 0, 0, 0, 1, 0, 0, 0, *acc)
    return hdr + body + struct.pack("<II", 0, 0) + b"\x00\x00\x00\xff"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=6201)
    ap.add_argument("--heading", type=float, default=30.0)
    ap.add_argument("--roll", type=float, default=3.0, help="(beside only)")
    ap.add_argument("--mount", choices=["dish_center", "beside"], default="dish_center")
    ap.add_argument("--rate", type=int, default=200, help="point packets per second")
    ap.add_argument("--seconds", type=float, default=0, help="0 = run until Ctrl+C")
    a = ap.parse_args()
    if a.mount == "dish_center":
        R, pos = pose_on_dish(a.heading)
    else:
        R, pos = rot(a.heading, a.roll), LIDAR_POS
    g_lidar = R.T @ np.array([0, 0, 9.81])
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rng = np.random.default_rng(0)
    j = np.arange(300)
    seq = imu_seq = 0
    t0 = time.time()
    print(f"mock L2 -> {a.host}:{a.port} mount={a.mount} heading={a.heading}", flush=True)
    while a.seconds <= 0 or time.time() - t0 < a.seconds:
        tick = time.time()
        for _ in range(a.rate // 10):
            h_start = rng.uniform(0, 2 * math.pi)
            h_step = 0.0004
            a_inc = (math.pi / 2 + 0.1) / 300     # about -6 .. 90 deg like the L2
            a_min = -0.1 + rng.uniform(0, a_inc)
            al = a_min + j * a_inc
            th = h_start + j * h_step
            d_l = np.stack([-np.sin(th) * np.cos(al), np.cos(th) * np.cos(al), np.sin(al)], axis=1)
            r = cast(pos, d_l @ R.T)
            r = np.where(np.isfinite(r), r + rng.normal(0, 0.005, len(r)), 0)
            sock.sendto(point_packet(seq, np.round(r * 1000).clip(0, 65535), h_start, h_step, a_min, a_inc),
                        (a.host, a.port))
            seq += 1
        for _ in range(25):
            sock.sendto(imu_packet(imu_seq, g_lidar + rng.normal(0, 0.02, 3)), (a.host, a.port))
            imu_seq += 1
        time.sleep(max(0.0, 0.1 - (time.time() - tick)))


if __name__ == "__main__":
    main()
