"""LiDAR record of the environment around the Starlink dish.

Reads the sensor directly (no ROS needed, works on Windows):
  * Unitree L2 : Ethernet/UDP. The L2 sends to 192.168.1.2:6201 by default,
                 so give the PC's wired adapter the static IP 192.168.1.2.
  * Unitree L1 : USB serial, MAVLink v2 at 2,000,000 baud (pyserial)
  * a point-cloud file (.pcd / .ply / .xyz / .csv / .npz), e.g. exported
    from ROS or CloudCompare  ->  ``import_cloud``

What is recorded:
  * gravity direction from the LiDAR IMU -> every cloud is levelled
  * the antenna angle. mount "dish_center" (default): the LiDAR sits at the
    centre of the dish plate, so its IMU-measured axis is the boresight.
    mount "beside": the plate is found by a plane fit near the LiDAR.
  * which part of the sky the (tilted) LiDAR cannot see; that part is left
    out of the openness metrics and counted as "unobserved"
  * a hemispherical grid (about 2 deg x 2 deg, equal-area-ish) seen from
    the dish centre; each second a bit per cell = "a LiDAR return in this
    direction". occupancy = fraction of seconds a cell was hit, so moving
    people/cars and rain give low values and walls/trunks give ~1.
  * per-second status (lidar_status.csv): points, IMU tilt and vibration,
    share of the sky above 25 deg that is blocked during the last 5 s
At the end: lidar_env.json (openness metrics, dish angle, horizon profile),
lidar_sky.csv / .png, lidar_frames.npz (per-second grid, for joining with
satellite positions) and a voxel-downsampled cloud lidar_cloud.ply.

Azimuths: the LiDAR has no compass. Its heading (compass bearing of its
x axis) comes from metadata `lidar_heading_deg`, or is derived by matching
the plate normal seen by the LiDAR with the azimuth reported by the dish.
Limitations: obstacles beyond the LiDAR range (about 30 m for dark
surfaces) count as open sky, and anything hidden behind the dish from the
LiDAR's point of view is not seen.
"""
from __future__ import annotations

import math
import socket
import struct
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from .common import CsvLog, Phase, handover_phase, iso_local, log, read_json, write_json

STATUS_FIELDS = ["unix", "time_local", "phase", "ho_phase_s", "packets", "points", "seq_gaps",
                 "imu_samples", "tilt_deg", "roll_deg", "pitch_deg", "acc_std_ms2", "gyro_max_dps",
                 "blocked25_win_pct", "blocked_fov_win_pct", "dirty_index", "apd_temp_c"]


# ===================================================================== sources
class Batch:
    """Whatever a source produced since the last read."""

    def __init__(self):
        self.pts: List[np.ndarray] = []          # (N,3) float32, LiDAR frame [m]
        self.acc: List[Tuple[float, float, float]] = []
        self.gyro: List[Tuple[float, float, float]] = []
        self.packets = 0
        self.seq_gaps = 0
        self.state: Dict[str, float] = {}

    def points(self) -> np.ndarray:
        return np.concatenate(self.pts) if self.pts else np.zeros((0, 3), np.float32)


# ---- Unitree L2 (unilidar_sdk2 protocol, unitree_lidar_protocol.h)
_L2_POINT_TYPE, _L2_IMU_TYPE = 102, 104
_L2_POINT_SIZE, _L2_IMU_SIZE = 1044, 80   # sizeof() of the packed C structs
_L2_DT = np.dtype({
    "names": ["ptype", "psize", "seq", "dirty", "apd_temp",
              "a_axis", "b_axis", "theta_bias", "alpha_bias", "beta", "xi", "range_bias", "range_scale",
              "h_start", "h_step", "scan_period", "range_min", "range_max", "angle_min", "angle_inc",
              "time_inc", "point_num", "ranges", "intens"],
    "formats": ["<u4", "<u4", "<u4", "<f4", "<f4"] + ["<f4"] * 8 + ["<f4"] * 8 +
               ["<u4", ("<u2", 300), ("u1", 300)],
    "offsets": [4, 8, 12, 36, 48] + [64 + 4 * i for i in range(8)] + [96 + 4 * i for i in range(8)] +
               [128, 132, 732],
    "itemsize": _L2_POINT_SIZE,
})
_L2_MAGIC = b"\x55\xaa\x05\x0a"


def decode_l2_points(buf: bytes) -> Tuple[np.ndarray, np.ndarray]:
    """Concatenated L2 point packets -> (xyz (N,3), seq per packet).
    Same maths as parseFromPacketToPointCloud() in unitree_lidar_utilities.h."""
    p = np.frombuffer(buf, dtype=_L2_DT)
    if p.size == 0:
        return np.zeros((0, 3), np.float32), np.zeros(0, np.uint32)
    j = np.arange(300)
    c = {k: p[k].astype(np.float64)[:, None] for k in
         ("a_axis", "b_axis", "theta_bias", "alpha_bias", "beta", "xi", "range_bias", "range_scale",
          "h_start", "h_step", "range_min", "range_max", "angle_min", "angle_inc")}
    ranges = p["ranges"].astype(np.float64)
    r = c["range_scale"] * (ranges + c["range_bias"])
    valid = (j[None, :] < p["point_num"][:, None]) & (ranges >= 1) & (r >= c["range_min"]) & (r <= c["range_max"])
    alpha = c["angle_min"] + c["alpha_bias"] + j * c["angle_inc"]
    theta = c["h_start"] + c["theta_bias"] + j * c["h_step"]
    sb, cb, sx, cx = np.sin(c["beta"]), np.cos(c["beta"]), np.sin(c["xi"]), np.cos(c["xi"])
    sa, ca, st, ct = np.sin(alpha), np.cos(alpha), np.sin(theta), np.cos(theta)
    A = (-cb * sx + sb * cx * sa) * r + c["b_axis"]
    B = ca * cx * r
    C = (sb * sx + cb * cx * sa) * r
    xyz = np.stack([ct * A - st * B, st * A + ct * B, C + c["a_axis"]], axis=-1)
    return xyz[valid].astype(np.float32), p["seq"]


class L2UdpSource:
    name = "unitree_l2"

    def __init__(self, local_ip: str = "0.0.0.0", local_port: int = 6201):
        self.addr = (local_ip, int(local_port))
        self.sock: Optional[socket.socket] = None
        self.last_seq: Optional[int] = None
        self.unknown: Dict[Tuple[int, int], int] = {}   # (type, size) of packets we do not decode

    def open(self) -> None:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8 << 20)
        s.bind(self.addr)
        s.settimeout(0.05)
        self.sock = s

    def close(self) -> None:
        if self.sock:
            self.sock.close()
            self.sock = None

    def read(self, budget_s: float = 0.1) -> Batch:
        b = Batch()
        pts_raw: List[bytes] = []
        end = time.time() + budget_s
        while time.time() < end:
            try:
                data = self.sock.recv(65535)
            except socket.timeout:
                continue
            except OSError:
                break
            # one datagram may carry one or several packets
            off = 0
            while off + 12 <= len(data):
                if data[off:off + 4] != _L2_MAGIC:
                    nxt = data.find(_L2_MAGIC, off + 1)
                    if nxt < 0:
                        break
                    off = nxt
                    continue
                ptype, psize = struct.unpack_from("<II", data, off + 4)
                if psize < 24 or off + psize > len(data):
                    break
                if ptype == _L2_POINT_TYPE and psize == _L2_POINT_SIZE:
                    pts_raw.append(data[off:off + psize])
                elif ptype == _L2_IMU_TYPE and psize >= _L2_IMU_SIZE:
                    v = struct.unpack_from("<10f", data, off + 28)
                    b.gyro.append(v[4:7])
                    b.acc.append(v[7:10])
                elif len(self.unknown) < 20:
                    self.unknown[(ptype, psize)] = self.unknown.get((ptype, psize), 0) + 1
                off += psize
        if pts_raw:
            xyz, seq = decode_l2_points(b"".join(pts_raw))
            b.pts.append(xyz)
            b.packets = len(pts_raw)
            for s in seq.tolist():
                if self.last_seq is not None and s > self.last_seq + 1:
                    b.seq_gaps += min(s - self.last_seq - 1, 1000)
                self.last_seq = s
            last = np.frombuffer(pts_raw[-1], dtype=_L2_DT)[0]
            b.state = {"dirty_index": float(last["dirty"]), "apd_temp_c": float(last["apd_temp"])}
        return b


# ---- Unitree L1 (MAVLink v2 over USB serial)
_MAV_LEN = {16: 246, 17: 209, 19: 42}          # payload length per msgid
_MAV_CRC_EXTRA = {16: 74, 17: 99, 19: 110}
_X25 = []
for _i in range(256):
    _c = _i
    for _ in range(8):
        _c = (_c >> 1) ^ 0x8408 if _c & 1 else _c >> 1
    _X25.append(_c)


def crc_x25(data: bytes, crc: int = 0xFFFF) -> int:
    for byte in data:
        crc = (crc >> 8) ^ _X25[(crc ^ byte) & 0xFF]
    return crc


def decode_l1_pairs(aux: List[bytes], dist: List[bytes]) -> np.ndarray:
    """Matched (auxiliary, distance) payloads -> xyz. Formula from
    HowToParsePointCloudAndIMUDataFromMavLinkMessages.md (unilidar_sdk)."""
    if not aux:
        return np.zeros((0, 3), np.float32)
    a = np.frombuffer(b"".join(aux), dtype=np.dtype({
        "names": ["h_start", "h_step", "v_start", "v_span", "b_axis", "theta", "ksi"],
        "formats": ["<f4"] * 7, "offsets": [20, 24, 28, 32, 72, 76, 80], "itemsize": 209}))
    d = np.frombuffer(b"".join(dist), dtype=np.dtype({
        "names": ["rng"], "formats": [("<u2", 120)], "offsets": [6], "itemsize": 246}))
    j = np.arange(120)
    f = {k: a[k].astype(np.float64)[:, None] for k in a.dtype.names}
    rng = d["rng"].astype(np.float64) * 0.001
    pitch = np.radians(f["v_start"] + j * f["v_span"])
    yaw = np.radians(f["h_start"] + j * f["h_step"] / 120.0)
    st, ct, sk, ck = np.sin(f["theta"]), np.cos(f["theta"]), np.sin(f["ksi"]), np.cos(f["ksi"])
    sa, ca, sb, cb = np.sin(pitch), np.cos(pitch), np.sin(yaw), np.cos(yaw)
    A = (-ct * sk + st * sa * ck) * rng + f["b_axis"] / 1000.0
    B = ca * ck * rng
    xyz = np.stack([cb * A - sb * B, sb * A + cb * B, (st * sk + ct * sa * ck) * rng + 0.0445], axis=-1)
    return xyz[d["rng"] > 0].astype(np.float32)


class MavlinkParser:
    def __init__(self):
        self.buf = bytearray()
        self.crc_bad = 0

    def feed(self, data: bytes) -> List[Tuple[int, bytes]]:
        self.buf += data
        buf, out, i, n = self.buf, [], 0, len(self.buf)
        while True:
            i = buf.find(b"\xfd", i)
            if i < 0:
                i = n
                break
            if n - i < 10:
                break
            plen, incompat = buf[i + 1], buf[i + 2]
            msgid = buf[i + 7] | (buf[i + 8] << 8) | (buf[i + 9] << 16)
            if msgid not in _MAV_LEN or plen > _MAV_LEN[msgid]:
                i += 1
                continue
            total = 12 + plen + (13 if incompat & 1 else 0)
            if n - i < total:
                break
            crc = crc_x25(bytes([_MAV_CRC_EXTRA[msgid]]), crc_x25(bytes(buf[i + 1:i + 10 + plen])))
            if crc != (buf[i + 10 + plen] | (buf[i + 11 + plen] << 8)):
                self.crc_bad += 1
                i += 1
                continue
            # MAVLink v2 drops trailing zero bytes of the payload
            out.append((msgid, bytes(buf[i + 10:i + 10 + plen]).ljust(_MAV_LEN[msgid], b"\0")))
            i += total
        del buf[:i]
        return out


class L1SerialSource:
    name = "unitree_l1"

    def __init__(self, port: Optional[str] = None, baud: int = 2000000):
        self.port, self.baud = port, int(baud)
        self.ser = None
        self.parser = MavlinkParser()
        self.pending_aux: Dict[int, bytes] = {}
        self.last_id: Optional[int] = None

    def open(self) -> None:
        import serial  # type: ignore
        port = self.port or find_l1_port()
        if not port:
            raise OSError("L1 のシリアルポートが見つかりません (config lidar.l1.port を設定)")
        self.port = port
        self.ser = serial.Serial(port, self.baud, timeout=0.05)
        self.ser.reset_input_buffer()

    def close(self) -> None:
        if self.ser:
            self.ser.close()
            self.ser = None

    def read(self, budget_s: float = 0.1) -> Batch:
        b = Batch()
        aux, dist = [], []
        end = time.time() + budget_s
        while time.time() < end:
            data = self.ser.read(max(1, self.ser.in_waiting or 1))
            if not data:
                continue
            for msgid, pl in self.parser.feed(data):
                if msgid == 17:
                    pid = struct.unpack_from("<H", pl, 84)[0]
                    self.pending_aux[pid] = pl
                    if len(self.pending_aux) > 64:
                        self.pending_aux.pop(next(iter(self.pending_aux)))
                    b.state = {"dirty_index": struct.unpack_from("<f", pl, 40)[0],
                               "apd_temp_c": struct.unpack_from("<f", pl, 36)[0]}
                elif msgid == 16:
                    pid = struct.unpack_from("<H", pl, 0)[0]
                    a = self.pending_aux.pop(pid, None)
                    if a is not None:
                        aux.append(a)
                        dist.append(pl)
                        if self.last_id is not None and (pid - self.last_id) % 65536 > 1:
                            b.seq_gaps += min((pid - self.last_id - 1) % 65536, 1000)
                        self.last_id = pid
                elif msgid == 19:
                    v = struct.unpack_from("<10f", pl, 0)
                    b.gyro.append(v[4:7])
                    b.acc.append(v[7:10])
        if aux:
            b.pts.append(decode_l1_pairs(aux, dist))
            b.packets = len(aux)
        return b


def find_l1_port() -> Optional[str]:
    """The L1 uses a CP210x USB-serial bridge (VID 10C4)."""
    try:
        from serial.tools import list_ports  # type: ignore
    except ImportError:
        return None
    for p in list_ports.comports():
        if p.vid == 0x10C4 or "CP210" in (p.description or ""):
            return p.device
    return None


def open_source(lcfg: Dict[str, Any], probe_s: float = 3.0) -> Tuple[Any, str]:
    """Open the configured sensor. model 'auto' tries L2 (UDP) then L1 (serial).
    Returns (source, message); source is None if no data arrived."""
    model = str(lcfg.get("model", "auto")).lower()
    tried = []
    order = ["l2", "l1"] if model == "auto" else [model]
    for m in order:
        try:
            if m == "l2":
                src = L2UdpSource(lcfg.get("l2", {}).get("local_ip", "0.0.0.0"),
                                  lcfg.get("l2", {}).get("local_port", 6201))
            elif m == "l1":
                src = L1SerialSource(lcfg.get("l1", {}).get("port"), lcfg.get("l1", {}).get("baud", 2000000))
            else:
                return None, f"unknown lidar model {m}"
            src.open()
        except Exception as e:  # noqa: BLE001
            tried.append(f"{m}: {e.__class__.__name__}: {str(e)[:80]}")
            continue
        end = time.time() + probe_s
        got = 0
        while time.time() < end and got < 200:
            got += sum(len(p) for p in src.read(0.2).pts)
        if got:
            return src, f"{src.name} OK"
        src.close()
        unk = getattr(src, "unknown", None)
        tried.append(f"{m}: 点群パケットを解釈できません (type,size)={sorted(unk)} — L2 の 3D モードか確認"
                     if unk else f"{m}: {probe_s:.0f} 秒間データなし")
    return None, " / ".join(tried)


# ====================================================================== geometry
def rotation_to_up(up: np.ndarray) -> np.ndarray:
    """Rotation R with R @ up = (0, 0, 1) whose new x axis is the horizontal
    projection of the LiDAR x axis, so the heading is simply the compass
    bearing the LiDAR x axis points to (also when the LiDAR is tilted)."""
    u = up / np.linalg.norm(up)
    xh = np.array([1.0, 0.0, 0.0]) - u[0] * u
    if np.linalg.norm(xh) > 0.1:
        xh /= np.linalg.norm(xh)
        return np.stack([xh, np.cross(u, xh), u])
    # x axis nearly vertical: smallest rotation instead
    z = np.array([0.0, 0.0, 1.0])
    v = np.cross(u, z)
    s, c = np.linalg.norm(v), float(np.dot(u, z))
    if s < 1e-9:
        return np.eye(3) if c > 0 else np.diag([1.0, -1.0, -1.0])
    k = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]]) / s
    return np.eye(3) + s * k + (1 - c) * (k @ k)


class SkyGrid:
    """Elevation bands of `step` degrees; each band split into
    round(360/step*cos(el)) azimuth cells, so cells have similar solid angle.
    Azimuth here is the LiDAR-frame angle phi = atan2(y, x) (CCW from x)."""

    def __init__(self, step_deg: float = 2.0, el_min_deg: float = -10.0):
        self.step = float(step_deg)
        self.el_min = float(el_min_deg)
        self.el_lo = np.arange(self.el_min, 90.0, self.step)
        self.el_hi = np.minimum(self.el_lo + self.step, 90.0)
        elc = np.radians((self.el_lo + self.el_hi) / 2)
        self.n_az = np.maximum(4, np.round(360.0 / self.step * np.cos(elc))).astype(int)
        self.offset = np.concatenate([[0], np.cumsum(self.n_az)])
        self.size = int(self.offset[-1])
        band = np.repeat(np.arange(len(self.n_az)), self.n_az)
        k = np.arange(self.size) - self.offset[band]
        w = 360.0 / self.n_az[band]
        self.band = band
        self.cell_el_lo, self.cell_el_hi = self.el_lo[band], self.el_hi[band]
        self.cell_el = (self.cell_el_lo + self.cell_el_hi) / 2
        self.cell_phi_lo = k * w
        self.cell_phi = self.cell_phi_lo + w / 2
        self.cell_w = w
        # solid angle [sr] and area in an equidistant fisheye image (for
        # comparison with the photo-based sky_open_ratio_pct)
        lo, hi = np.radians(self.cell_el_lo), np.radians(self.cell_el_hi)
        self.solid = np.radians(w) * (np.sin(hi) - np.sin(lo))
        zlo, zhi = np.pi / 2 - hi, np.pi / 2 - lo
        self.fisheye = np.radians(w) * (zhi ** 2 - zlo ** 2) / 2

    def params(self) -> Dict[str, float]:
        return {"step_deg": self.step, "el_min_deg": self.el_min}

    def index(self, phi_deg: np.ndarray, el_deg: np.ndarray) -> np.ndarray:
        el = np.asarray(el_deg, dtype=np.float64)
        b = np.floor((el - self.el_min) / self.step).astype(int)
        ok = (b >= 0) & (el <= 90.0)
        b = np.clip(b, 0, len(self.n_az) - 1)
        k = np.floor((np.asarray(phi_deg) % 360.0) / 360.0 * self.n_az[b]).astype(int)
        k = np.minimum(k, self.n_az[b] - 1)
        return np.where(ok, self.offset[b] + k, -1)


def fit_plane(pts: np.ndarray) -> Tuple[np.ndarray, np.ndarray, float]:
    c = pts.mean(axis=0)
    _, s, vt = np.linalg.svd(pts - c, full_matrices=False)
    n = vt[2]
    return c, n, float(s[2] / math.sqrt(len(pts)))


def detect_dish(pts_lvl: np.ndarray, hint: Optional[np.ndarray] = None, seed: int = 1) -> Optional[Dict[str, Any]]:
    """Find the dish plate in a levelled cloud (LiDAR at the origin).

    RANSAC planes are peeled off the near points; a plane patch is accepted
    as the dish when it is 0.15-0.8 m across, tilted 3-75 deg and roughly
    flat. With `hint` (approx. plate centre) only points within 0.45 m of
    it are used."""
    rng = np.random.default_rng(seed)
    d = np.linalg.norm(pts_lvl, axis=1)
    if hint is not None:
        cand = pts_lvl[np.linalg.norm(pts_lvl - hint, axis=1) < 0.45]
    else:
        cand = pts_lvl[(d > 0.15) & (d < 2.5)]
    if len(cand) > 60000:
        cand = cand[rng.choice(len(cand), 60000, replace=False)]
    best = None
    for _ in range(6):
        if len(cand) < 100:
            break
        bi, bn = None, 0
        for _ in range(250):
            s = cand[rng.choice(len(cand), 3, replace=False)]
            n = np.cross(s[1] - s[0], s[2] - s[0])
            nn = np.linalg.norm(n)
            if nn < 1e-6:
                continue
            n /= nn
            inl = np.abs((cand - s[0]) @ n) < 0.025
            k = int(inl.sum())
            if k > bn:
                bi, bn = inl, k
        if bi is None or bn < 80:
            break
        plane = cand[bi]
        cand = cand[~bi]
        # keep the compact patch around the densest part of the plane
        centre = np.median(plane, axis=0)
        patch = plane[np.linalg.norm(plane - centre, axis=1) < 0.45]
        if len(patch) < 80:
            continue
        c, n, rms = fit_plane(patch)
        if n[2] < 0:
            n = -n
        tilt = math.degrees(math.acos(min(1.0, abs(n[2]))))
        q = patch - c
        e1 = np.cross(n, [0, 0, 1.0]) if tilt > 1 else np.array([1.0, 0, 0])
        e1 /= np.linalg.norm(e1)
        e2 = np.cross(n, e1)
        ext = [float(np.percentile(q @ e, 98) - np.percentile(q @ e, 2)) for e in (e1, e2)]
        ok = 3 <= tilt <= 75 and 0.15 <= max(ext) <= 0.8 and min(ext) >= 0.1 and rms < 0.03
        if ok and (best is None or len(patch) > best["inliers"]):
            best = {"center_lvl": c, "normal_lvl": n, "tilt_deg": tilt, "rms_m": rms,
                    "extent_m": [round(max(ext), 3), round(min(ext), 3)], "inliers": int(len(patch))}
    return best


# ===================================================================== recorder
class VoxelAccumulator:
    """Counts in how many seconds each voxel was hit (persistence)."""

    def __init__(self, size_m: float = 0.1, max_range_m: float = 60.0):
        self.size, self.max_range = size_m, max_range_m
        self.keys = np.zeros(0, np.int64)
        self.counts = np.zeros(0, np.float64)
        self.pending: List[np.ndarray] = []

    def add(self, pts: np.ndarray) -> None:
        if len(pts) == 0:
            return
        p = pts[np.linalg.norm(pts, axis=1) < self.max_range]
        q = np.floor(p / self.size).astype(np.int64) + (1 << 20)
        self.pending.append(np.unique((q[:, 0] << 42) | (q[:, 1] << 21) | q[:, 2]))
        if len(self.pending) >= 10:
            self.merge()

    def merge(self) -> None:
        if not self.pending:
            return
        ks = np.concatenate([self.keys] + self.pending)
        ws = np.concatenate([self.counts] + [np.ones(len(p)) for p in self.pending])
        self.keys, inv = np.unique(ks, return_inverse=True)
        self.counts = np.bincount(inv, weights=ws)
        self.pending = []

    def centres(self) -> Tuple[np.ndarray, np.ndarray]:
        self.merge()
        k = self.keys
        q = np.stack([(k >> 42) & 0x1FFFFF, (k >> 21) & 0x1FFFFF, k & 0x1FFFFF], axis=1) - (1 << 20)
        return (q + 0.5) * self.size, self.counts


class Recorder:
    """Turns a stream of LiDAR batches into per-second sky-grid frames."""

    def __init__(self, lcfg: Dict[str, Any], source_name: str = ""):
        self.cfg = lcfg
        self.source_name = source_name
        self.grid = SkyGrid(lcfg.get("grid_step_deg", 2.0), lcfg.get("el_min_deg", -10.0))
        self.prescan_s = float(lcfg.get("prescan_s", 8))
        self.mount = str(lcfg.get("mount", "dish_center"))
        self.exclude = float(lcfg.get("self_exclude_radius_m", 0.3))
        self.fov_min = fov_min_for(lcfg, source_name)
        self.obs = np.ones(self.grid.size, bool)
        self.max_range = float(lcfg.get("max_range_m", 60.0))
        self.vox = VoxelAccumulator(float(lcfg.get("cloud_voxel_m", 0.1)), self.max_range)
        self.window: deque = deque(maxlen=max(1, int(lcfg.get("window_s", 5))))
        self.t_start: Optional[float] = None
        self.ready = False
        self.pre: List[Tuple[float, np.ndarray]] = []
        self.near: List[np.ndarray] = []
        self.acc_all: List[np.ndarray] = []
        self.R = np.eye(3)
        self.up = None
        self.origin_lidar = np.zeros(3)
        self.origin_lvl = np.zeros(3)
        self.dish: Optional[Dict[str, Any]] = None
        self.boresight_lvl: Optional[np.ndarray] = None
        self.frames_t: List[float] = []
        self.frames: List[np.ndarray] = []
        self.points_total = 0
        self.max_range_seen = 0.0
        self._sec: Dict[str, Any] = self._new_sec()
        self.mask25 = self.grid.cell_el >= 25.0
        self.maskfov: Optional[np.ndarray] = None
        # (heading_deg, dish azimuth, dish elevation) when both are known
        # during the trial; used for the live "blocked in FOV" column
        self.boresight_hint: Optional[Tuple[float, float, float]] = None

    @staticmethod
    def _new_sec() -> Dict[str, Any]:
        return {"pts": [], "acc": [], "gyro": [], "packets": 0, "seq_gaps": 0, "state": {}}

    def add(self, b: Batch) -> None:
        if self.t_start is None:
            self.t_start = time.time()
        s = self._sec
        s["pts"] += b.pts
        s["acc"] += b.acc
        s["gyro"] += b.gyro
        s["packets"] += b.packets
        s["seq_gaps"] += b.seq_gaps
        s["state"].update(b.state)

    def end_second(self, t: float) -> Dict[str, Any]:
        s, self._sec = self._sec, self._new_sec()
        pts = np.concatenate(s["pts"]) if s["pts"] else np.zeros((0, 3), np.float32)
        acc = np.asarray(s["acc"], dtype=np.float64).reshape(-1, 3)
        gyro = np.asarray(s["gyro"], dtype=np.float64).reshape(-1, 3)
        self.points_total += len(pts)
        if len(pts):
            self.max_range_seen = max(self.max_range_seen, float(np.linalg.norm(pts, axis=1).max()))
        self.vox.add(pts)
        if len(acc):
            self.acc_all.append(acc)
        row: Dict[str, Any] = {"packets": s["packets"], "points": len(pts), "seq_gaps": s["seq_gaps"],
                               "imu_samples": len(acc)}
        row.update({k: round(v, 3) for k, v in s["state"].items()})
        if len(acc):
            m = acc.mean(axis=0)
            u = m / np.linalg.norm(m)
            row["tilt_deg"] = round(math.degrees(math.acos(max(-1.0, min(1.0, u[2])))), 2)
            row["roll_deg"] = round(math.degrees(math.atan2(u[1], u[2])), 2)
            row["pitch_deg"] = round(math.degrees(math.atan2(-u[0], math.hypot(u[1], u[2]))), 2)
            row["acc_std_ms2"] = round(float(np.linalg.norm(acc.std(axis=0))), 4)
        if len(gyro):
            row["gyro_max_dps"] = round(math.degrees(float(np.linalg.norm(gyro, axis=1).max())), 3)
        if not self.ready:
            self.pre.append((t, pts))
            d = np.linalg.norm(pts, axis=1)
            self.near.append(pts[d < 3.0])
            if self.t_start is not None and t - self.t_start >= self.prescan_s:
                self._init_geometry()
                for tt, pp in self.pre:
                    self._frame(tt, pp)
                self.pre = []
        else:
            self._frame(t, pts)
        if self.ready and self.window:
            win = np.any(np.stack(self.window), axis=0)
            row["blocked25_win_pct"] = round(100 * float((self.grid.solid * (win & self.mask25)).sum()
                                                         / self.grid.solid[self.mask25].sum()), 2)
            if self.maskfov is not None and self.maskfov.any():
                row["blocked_fov_win_pct"] = round(100 * float((self.grid.solid * (win & self.maskfov)).sum()
                                                               / self.grid.solid[self.maskfov].sum()), 2)
        return row

    def _init_geometry(self) -> None:
        acc = np.concatenate(self.acc_all) if self.acc_all else np.zeros((0, 3))
        if len(acc) >= 10:
            self.up = acc.mean(axis=0) / np.linalg.norm(acc.mean(axis=0))
            self.up_source = "imu"
        else:
            self.up = np.array([0.0, 0.0, 1.0])
            self.up_source = "assumed_level"
        self.R = rotation_to_up(self.up)
        self.obs = observable_cells(self.grid, self.R, self.fov_min)
        self.mask25 = (self.grid.cell_el >= 25.0) & self.obs
        near = np.concatenate(self.near) if self.near else np.zeros((0, 3))
        self.near = []
        off = self.cfg.get("origin_offset_m")
        hint = self.cfg.get("dish_hint_m")
        if off is not None:
            self.origin_lidar = np.asarray(off, dtype=float)
        if self.mount == "dish_center":
            # LiDAR sits on the plate: its (tilted) axis is the dish boresight,
            # measured by the IMU; the plate itself is below the LiDAR's view
            ax = np.asarray(self.cfg.get("boresight_axis_lidar") or [0.0, 0.0, 1.0], float)
            n = self.R @ (ax / np.linalg.norm(ax))
            self.dish = {"center_lvl": self.R @ self.origin_lidar, "normal_lvl": n,
                         "tilt_deg": math.degrees(math.acos(max(-1.0, min(1.0, n[2])))),
                         "method": "lidar_on_dish_imu"}
        elif len(near) >= 100:
            self.dish = detect_dish(near @ self.R.T, None if hint is None else self.R @ np.asarray(hint, float))
            if self.dish is not None:
                self.dish["method"] = "plane_fit"
        if self.dish is not None:
            self.boresight_lvl = self.dish["normal_lvl"]
            if off is None and self.mount != "dish_center" and str(self.cfg.get("origin", "dish")) == "dish":
                self.origin_lidar = self.R.T @ self.dish["center_lvl"]
        self.origin_lvl = self.R @ self.origin_lidar
        if self.boresight_hint is not None and self.mount != "dish_center":
            hd, az, el = self.boresight_hint
            ph, e = math.radians(float(compass_to_phi(az, hd))), math.radians(el)
            self.set_boresight(np.array([math.cos(e) * math.cos(ph), math.cos(e) * math.sin(ph), math.sin(e)]))
        else:
            self.set_boresight(self.boresight_lvl)
        self.ready = True

    def set_boresight(self, b_lvl: Optional[np.ndarray], fov_half_deg: Optional[float] = None) -> None:
        if b_lvl is None:
            self.maskfov = None
            return
        fov = fov_half_deg if fov_half_deg is not None else float(self.cfg.get("dish_fov_half_deg", 55))
        self.maskfov = self.mask25 & (cell_angle_to(self.grid, b_lvl) <= fov)

    def _frame(self, t: float, pts: np.ndarray) -> None:
        bits = np.zeros(self.grid.size, bool)
        if len(pts):
            p = pts @ self.R.T - self.origin_lvl
            r = np.linalg.norm(p, axis=1)
            keep = (r > self.exclude) & (r < self.max_range)
            p, r = p[keep], r[keep]
            el = np.degrees(np.arcsin(np.clip(p[:, 2] / np.maximum(r, 1e-9), -1, 1)))
            phi = np.degrees(np.arctan2(p[:, 1], p[:, 0]))
            idx = self.grid.index(phi, el)
            bits[idx[idx >= 0]] = True
        self.frames_t.append(t)
        self.frames.append(bits)
        self.window.append(bits)

    def finish(self) -> None:
        if not self.ready:
            self._init_geometry()
            for tt, pp in self.pre:
                self._frame(tt, pp)
            self.pre = []


def cell_angle_to(grid: SkyGrid, v_lvl: np.ndarray) -> np.ndarray:
    """Angle [deg] between each cell centre direction and vector v (levelled LiDAR frame)."""
    el, ph = np.radians(grid.cell_el), np.radians(grid.cell_phi)
    d = np.stack([np.cos(el) * np.cos(ph), np.cos(el) * np.sin(ph), np.sin(el)], axis=1)
    v = v_lvl / np.linalg.norm(v_lvl)
    return np.degrees(np.arccos(np.clip(d @ v, -1, 1)))


def fov_min_for(lcfg: Dict[str, Any], source_name: str) -> Optional[float]:
    """Lowest elevation the sensor sees in its own frame [deg] (None = no limit)."""
    v = lcfg.get("fov_min_el_deg")
    if isinstance(v, dict):
        v = v.get(source_name.replace("unitree_", ""))
    return None if v is None else float(v)


def observable_cells(grid: SkyGrid, R: np.ndarray, fov_min: Optional[float]) -> np.ndarray:
    """Cells inside the LiDAR's own vertical field of view. A tilted LiDAR
    (e.g. on the dish plate) cannot see the low sky on the far side."""
    if fov_min is None:
        return np.ones(grid.size, bool)
    el, ph = np.radians(grid.cell_el), np.radians(grid.cell_phi)
    d = np.stack([np.cos(el) * np.cos(ph), np.cos(el) * np.sin(ph), np.sin(el)], axis=1)
    el_l = np.degrees(np.arcsin(np.clip(d @ R[:, 2], -1, 1)))   # (R^T d)_z
    return el_l >= fov_min + 1.0


def dir_to_azel(v_lvl: np.ndarray) -> Tuple[float, float]:
    """(phi [deg, LiDAR frame], elevation [deg]) of a levelled vector."""
    return (math.degrees(math.atan2(v_lvl[1], v_lvl[0])) % 360,
            math.degrees(math.asin(max(-1.0, min(1.0, v_lvl[2] / np.linalg.norm(v_lvl))))))


def phi_to_compass(phi_deg, heading_deg: float):
    """LiDAR-frame angle (CCW from x) -> compass azimuth (CW from north)."""
    return (heading_deg - np.asarray(phi_deg)) % 360.0


def compass_to_phi(az_deg, heading_deg: float):
    return (heading_deg - np.asarray(az_deg)) % 360.0


# ===================================================================== logging
class LidarLogger(threading.Thread):
    """Background logger used during a trial (and by `lidar scan`)."""

    def __init__(self, source, recorder: Recorder, out: Optional[CsvLog], phase: Optional[Phase],
                 stop: threading.Event):
        super().__init__(daemon=True, name="lidar")
        self.src, self.rec, self.out, self.phase, self.stop_ev = source, recorder, out, phase, stop
        self.seconds = 0
        self.error: Optional[str] = None

    def run(self) -> None:
        nxt = math.floor(time.time()) + 1.0
        try:
            while not self.stop_ev.is_set():
                self.rec.add(self.src.read(min(0.1, max(0.01, nxt - time.time()))))
                if time.time() >= nxt:
                    row = self.rec.end_second(nxt - 0.5)
                    self.seconds += 1
                    if self.out is not None:
                        row.update({"unix": round(nxt - 0.5, 1), "time_local": iso_local(nxt - 0.5),
                                    "phase": self.phase.label if self.phase else "scan",
                                    "ho_phase_s": round(handover_phase(nxt - 0.5), 1)})
                        self.out.write(row)
                    nxt += 1.0
                    if time.time() > nxt + 2:  # fell behind (PC busy): resync
                        nxt = math.floor(time.time()) + 1.0
        except Exception as e:  # noqa: BLE001
            self.error = f"{e.__class__.__name__}: {str(e)[:150]}"
            log(f"  LiDAR エラー: {self.error}")
        finally:
            self.rec.finish()
            try:
                self.src.close()
            except Exception:  # noqa: BLE001
                pass


# ==================================================================== finalize
def finalize(rec: Recorder, out_dir: Path, heading_deg: Optional[float] = None,
             dish_az_deg: Optional[float] = None, dish_el_deg: Optional[float] = None,
             extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Compute openness metrics and write lidar_env.json, lidar_frames.npz,
    lidar_sky.csv/png and lidar_cloud.ply."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    rec.finish()
    g, cfg = rec.grid, rec.cfg
    frames = np.stack(rec.frames) if rec.frames else np.zeros((0, g.size), bool)
    env: Dict[str, Any] = {"source": rec.source_name, "seconds": len(rec.frames_t),
                           "points_total": rec.points_total, "max_range_seen_m": round(rec.max_range_seen, 1),
                           "grid": g.params(), "occupied_threshold": float(cfg.get("occupied_threshold", 0.25)),
                           "self_exclude_radius_m": rec.exclude}
    env.update(extra or {})
    up = rec.up if rec.up is not None else np.array([0, 0, 1.0])
    env["lidar_up_vector"] = [round(float(v), 5) for v in up]
    env["lidar_up_source"] = getattr(rec, "up_source", "assumed_level")
    env["lidar_tilt_deg"] = round(math.degrees(math.acos(max(-1.0, min(1.0, up[2])))), 2)
    env["mount"] = rec.mount
    env["origin"] = "origin_offset_m" if cfg.get("origin_offset_m") is not None else (
        "lidar_on_dish" if rec.mount == "dish_center" else
        "dish_centre" if rec.dish is not None and str(cfg.get("origin", "dish")) == "dish" else "lidar")
    env["origin_lidar_xyz_m"] = [round(float(v), 3) for v in rec.origin_lidar]

    # ---- dish plate and heading
    phi_dish = None
    if rec.dish is not None:
        d = rec.dish
        phi_dish, el_dish = dir_to_azel(d["normal_lvl"])
        env["dish_found"] = True
        env.update({"dish_method": d.get("method", "plane_fit"), "dish_tilt_deg": round(d["tilt_deg"], 2),
                    "dish_boresight_el_deg": round(el_dish, 2), "dish_boresight_phi_deg": round(phi_dish, 2),
                    "dish_center_lidar_xyz_m": [round(float(v), 3) for v in rec.R.T @ d["center_lvl"]]})
        if d.get("rms_m") is not None:
            env.update({"dish_plane_rms_mm": round(d["rms_m"] * 1000, 2), "dish_extent_m": d["extent_m"],
                        "dish_inliers": d["inliers"]})
        if dish_el_deg is not None:
            env["dish_el_lidar_minus_reported_deg"] = round(el_dish - dish_el_deg, 2)
    else:
        env["dish_found"] = False
    if heading_deg is not None:
        env["heading_deg"], env["heading_source"] = float(heading_deg) % 360, "metadata"
    elif phi_dish is not None and dish_az_deg is not None and env.get("dish_tilt_deg", 0) >= 5:
        env["heading_deg"] = round((dish_az_deg + phi_dish) % 360, 2)
        env["heading_source"] = ("dish_axis_vs_reported_azimuth" if rec.mount == "dish_center"
                                 else "dish_plate_vs_reported_azimuth")
    else:
        env["heading_deg"], env["heading_source"] = None, "unknown (azimuths are LiDAR-frame)"
    heading = env["heading_deg"]
    if phi_dish is not None and heading is not None:
        env["dish_boresight_az_deg"] = round(float(phi_to_compass(phi_dish, heading)), 2)

    # boresight used for the "within dish field of view" metrics
    b_lvl, b_src = None, None
    if dish_az_deg is not None and dish_el_deg is not None and heading is not None:
        ph = math.radians(float(compass_to_phi(dish_az_deg, heading)))
        e = math.radians(dish_el_deg)
        b_lvl, b_src = np.array([math.cos(e) * math.cos(ph), math.cos(e) * math.sin(ph), math.sin(e)]), "dish_reported"
    elif rec.boresight_lvl is not None:
        b_lvl, b_src = rec.boresight_lvl, ("lidar_axis_imu" if rec.mount == "dish_center" else "lidar_plate")
    fov_half = float(cfg.get("dish_fov_half_deg", 55))
    env["boresight_source"] = b_src
    env["dish_fov_half_deg"] = fov_half

    # ---- occupancy and openness
    if len(frames):
        occ = frames.mean(axis=0)
    else:
        occ = np.zeros(g.size)
    thr = env["occupied_threshold"]
    blocked = occ >= thr
    porous = (occ > 0.02) & ~blocked
    obs = observable_cells(g, rec.R, rec.fov_min)

    def open_pct(mask, w=g.solid):
        mask = mask & obs   # sky the LiDAR cannot see is left out
        tot = float(w[mask].sum())
        return round(100 * float(w[mask & ~blocked].sum()) / tot, 1) if tot > 0 else None

    el_c = g.cell_el  # band centres; with 2-deg bands, ">= 25" includes the 24-26 band
    above, a25 = el_c >= 0, el_c >= 25
    env["lidar_open_sky_pct"] = open_pct(above)
    env["lidar_open_ratio_pct"] = open_pct(above, g.fisheye)
    env["lidar_open_above_25deg_pct"] = open_pct(a25)
    env["lidar_open_above_40deg_pct"] = open_pct(el_c >= 40)
    env["lidar_porous_above_25deg_pct"] = round(100 * float(g.solid[porous & a25].sum() / g.solid[a25].sum()), 1)
    env["lidar_fov_min_el_deg"] = rec.fov_min
    env["lidar_unobserved_sky_pct"] = round(100 * float(g.solid[above & ~obs].sum() / g.solid[above].sum()), 1)
    env["lidar_unobserved_above_25deg_pct"] = round(100 * float(g.solid[a25 & ~obs].sum() / g.solid[a25].sum()), 1)
    env["by_elevation"] = {f"{lo}-{hi}deg": open_pct((el_c >= lo) & (el_c < hi))
                           for lo, hi in ((0, 25), (25, 45), (45, 65), (65, 91))}
    az = phi_to_compass(g.cell_phi, heading) if heading is not None else g.cell_phi
    env["sector_frame"] = "compass" if heading is not None else "lidar_phi"
    names = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"] if heading is not None else \
        [f"phi{i * 45}" for i in range(8)]
    env["by_sector_above_25deg"] = {
        n: open_pct(a25 & ((az - i * 45 + 22.5) % 360 < 45)) for i, n in enumerate(names)}
    if b_lvl is not None:
        fov = a25 & (cell_angle_to(g, b_lvl) <= fov_half)
        env["lidar_open_fov_pct"] = open_pct(fov)
        env["lidar_unobserved_fov_pct"] = round(100 * float(g.solid[fov & ~obs].sum() / g.solid[fov].sum()), 1)
    # horizon profile: highest blocked elevation per 10 deg of azimuth
    prof = []
    for k in range(36):
        m = blocked & above & ((az - k * 10) % 360 < 10)
        prof.append(round(float(g.cell_el_hi[m].max()), 0) if m.any() else 0.0)
    env["horizon_profile_deg"] = prof
    env["horizon_profile_note"] = (f"max blocked elevation per 10-deg sector starting at "
                                   f"{'north, clockwise' if heading is not None else 'LiDAR x axis, CCW'}")

    # nearest obstacle per 45-deg sector (persistent voxels above 10 deg)
    vc, vn = rec.vox.centres()
    nsec = max(1, len(rec.frames_t))
    if len(vc):
        p = vc @ rec.R.T - rec.origin_lvl
        r = np.linalg.norm(p, axis=1)
        el = np.degrees(np.arcsin(np.clip(p[:, 2] / np.maximum(r, 1e-9), -1, 1)))
        ph = np.degrees(np.arctan2(p[:, 1], p[:, 0])) % 360
        vaz = phi_to_compass(ph, heading) if heading is not None else ph
        keep = (r > rec.exclude) & (el >= 10) & (vn / nsec >= min(thr, 0.5))
        hd = np.hypot(p[:, 0], p[:, 1])
        env["nearest_obstacle_m"] = {
            n: (round(float(hd[keep & ((vaz - i * 45 + 22.5) % 360 < 45)].min()), 1)
                if (keep & ((vaz - i * 45 + 22.5) % 360 < 45)).any() else None)
            for i, n in enumerate(names)}

    # ---- files
    np.savez_compressed(
        out_dir / "lidar_frames.npz", t=np.asarray(rec.frames_t, float),
        bits=np.packbits(frames, axis=1) if len(frames) else np.zeros((0, (g.size + 7) // 8), np.uint8),
        ncells=g.size, step_deg=g.step, el_min_deg=g.el_min, R=rec.R, origin_lvl=rec.origin_lvl,
        observed=obs.astype(np.uint8),
        heading_deg=np.nan if heading is None else heading,
        boresight_lvl=np.full(3, np.nan) if b_lvl is None else b_lvl)
    with open(out_dir / "lidar_sky.csv", "w", encoding="utf-8-sig", newline="") as f:
        f.write("el_lo_deg,el_hi_deg,phi_lo_deg,phi_width_deg,az_center_deg,occupancy,blocked,observed\n")
        for i in range(g.size):
            f.write(f"{g.cell_el_lo[i]:g},{g.cell_el_hi[i]:g},{g.cell_phi_lo[i]:.3f},{g.cell_w[i]:.3f},"
                    f"{'' if heading is None else f'{az[i]:.2f}'},{occ[i]:.3f},{int(blocked[i])},{int(obs[i])}\n")
    if cfg.get("save_cloud", True) and len(vc):
        _write_ply(out_dir / "lidar_cloud.ply", vc, vn / nsec, rec.R, rec.origin_lvl, heading)
        env["cloud_file"] = "lidar_cloud.ply"
        env["cloud_frame"] = ("x=east y=north z=up, origin=sky-grid origin" if heading is not None
                              else "levelled LiDAR frame (z=up), origin=sky-grid origin")
    try:
        plot_sky(out_dir / "lidar_sky.png", g, occ, thr, heading, b_lvl, fov_half, env, obs=obs)
    except Exception as e:  # noqa: BLE001
        log(f"  lidar plot error: {e.__class__.__name__}: {e}")
    write_json(out_dir / "lidar_env.json", env)
    return env


def _write_ply(path: Path, vc: np.ndarray, persist: np.ndarray, R: np.ndarray, origin_lvl: np.ndarray,
               heading: Optional[float]) -> None:
    p = vc @ R.T - origin_lvl
    if heading is not None:
        # levelled LiDAR (x fwd, y left) -> ENU: rotate by (90 - heading)
        a = math.radians(90.0 - heading)
        ca, sa = math.cos(a), math.sin(a)
        p = np.stack([ca * p[:, 0] - sa * p[:, 1], sa * p[:, 0] + ca * p[:, 1], p[:, 2]], axis=1)
    arr = np.zeros(len(p), dtype=[("x", "<f4"), ("y", "<f4"), ("z", "<f4"), ("persistence", "<f4")])
    arr["x"], arr["y"], arr["z"] = p[:, 0], p[:, 1], p[:, 2]
    arr["persistence"] = np.minimum(persist, 1.0)
    head = ("ply\nformat binary_little_endian 1.0\ncomment starlink_bench lidar environment\n"
            f"element vertex {len(arr)}\nproperty float x\nproperty float y\nproperty float z\n"
            "property float persistence\nend_header\n")
    with open(path, "wb") as f:
        f.write(head.encode("ascii"))
        f.write(arr.tobytes())


def plot_sky(path: Path, g: SkyGrid, occ: np.ndarray, thr: float, heading: Optional[float],
             b_lvl: Optional[np.ndarray], fov_half: float, env: Dict[str, Any],
             tracks: Optional[List[Tuple[np.ndarray, np.ndarray, np.ndarray]]] = None,
             title: Optional[str] = None, obs: Optional[np.ndarray] = None) -> None:
    """Polar sky plot (north up, east right, centre = zenith).
    tracks: list of (az_deg, el_deg, blocked_bool) arrays per satellite."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Wedge

    fig = plt.figure(figsize=(6.4, 6.4), facecolor="#fcfcfb")
    ax = fig.add_subplot(111, projection="polar")
    ax.set_theta_zero_location("N")
    ax.set_theta_direction(-1)
    ax.set_facecolor("#fcfcfb")
    hp = 0.0 if heading is None else heading  # unknown heading: LiDAR x axis drawn at the top
    sel = g.cell_el >= 0
    unseen = sel & ~obs if obs is not None else np.zeros(g.size, bool)
    for i in np.nonzero(sel & ((occ > 0.02) | unseen))[0]:
        a0 = (hp - g.cell_phi_lo[i] - g.cell_w[i]) % 360
        col = "#e7d9f2" if unseen[i] else "#3b3a37" if occ[i] >= thr else "#b9b7b0"
        ax.bar(math.radians(a0 + g.cell_w[i] / 2), g.step, width=math.radians(g.cell_w[i]),
               bottom=90 - g.cell_el_hi[i], color=col, edgecolor="none", alpha=0.9)
    if tracks:
        for a, e, blk in tracks:
            th = np.radians(a)
            ax.plot(th, 90 - e, color="#2a78d6", lw=0.8, alpha=0.7)
            if blk.any():
                ax.scatter(th[blk], 90 - e[blk], s=3, color="#eb6834", zorder=3)
    if b_lvl is not None:
        ph, el = dir_to_azel(b_lvl)
        az = float(phi_to_compass(ph, hp))
        ax.scatter([math.radians(az)], [90 - el], marker="*", s=160, color="#1baf7a", zorder=4,
                   edgecolor="white")
        # FOV cone outline
        ring = []
        bv = b_lvl / np.linalg.norm(b_lvl)
        e1 = np.cross(bv, [0, 0, 1.0])
        e1 = e1 / np.linalg.norm(e1) if np.linalg.norm(e1) > 1e-6 else np.array([1.0, 0, 0])
        e2 = np.cross(bv, e1)
        for t in np.linspace(0, 2 * np.pi, 181):
            v = math.cos(math.radians(fov_half)) * bv + math.sin(math.radians(fov_half)) * (
                math.cos(t) * e1 + math.sin(t) * e2)
            p, e = dir_to_azel(v)
            a = float(phi_to_compass(p, hp))
            ring.append((math.radians(a), 90 - max(e, -1)))
        ax.plot([r[0] for r in ring], [r[1] for r in ring], color="#1baf7a", lw=1.2, ls="--")
    ax.set_ylim(0, 90)
    ax.set_yticks([25, 45, 65, 90])
    ax.set_yticklabels(["65°", "45°", "25°", "0°"], fontsize=7, color="#52514e")
    ax.plot(np.linspace(0, 2 * np.pi, 361), np.full(361, 65), color="#eb6834", lw=0.8, ls=":")
    ax.set_xticks(np.radians([0, 90, 180, 270]))
    ax.set_xticklabels(["N", "E", "S", "W"] if heading is not None else
                       ["LiDAR +x", "-y", "-x", "+y"], fontsize=8)
    t = title or "LiDAR sky mask (dark = blocked, grey = partly, lilac = not seen, dotted = 25° elev.)"
    sub = (f"open >25°: {env.get('lidar_open_above_25deg_pct')}%  open in dish FOV: "
           f"{env.get('lidar_open_fov_pct', '–')}%")
    ax.set_title(f"{t}\n{sub}", fontsize=9, color="#0b0b0b", pad=14)
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


# ===================================================================== files
def load_cloud_file(path: Path) -> np.ndarray:
    path = Path(path)
    ext = path.suffix.lower()
    if ext == ".npz":
        z = np.load(path)
        key = "xyz" if "xyz" in z else z.files[0]
        return np.asarray(z[key], np.float32)[:, :3]
    if ext == ".pcd":
        return _load_pcd(path)
    if ext == ".ply":
        return _load_ply(path)
    rows = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            parts = line.replace(",", " ").replace(";", " ").split()
            try:
                rows.append([float(v) for v in parts[:3]])
            except (ValueError, IndexError):
                continue
    return np.asarray([r for r in rows if len(r) == 3], np.float32)


def _load_pcd(path: Path) -> np.ndarray:
    with open(path, "rb") as f:
        hdr: Dict[str, List[str]] = {}
        while True:
            line = f.readline()
            if not line:
                raise ValueError("PCD header not terminated")
            parts = line.decode("ascii", "replace").strip().split()
            if parts and not parts[0].startswith("#"):
                hdr[parts[0].upper()] = parts[1:]
            if parts and parts[0].upper() == "DATA":
                break
        fields, sizes, types = hdr["FIELDS"], [int(s) for s in hdr["SIZE"]], hdr["TYPE"]
        counts = [int(c) for c in hdr.get("COUNT", ["1"] * len(fields))]
        n = int(hdr["POINTS"][0])
        mode = hdr["DATA"][0].lower()
        if mode == "ascii":
            a = np.loadtxt(f, ndmin=2)
            cols = np.cumsum([0] + counts)
            return a[:, [cols[fields.index(k)] for k in "xyz"]].astype(np.float32)
        if mode != "binary":
            raise ValueError("PCD binary_compressed は未対応です (CloudCompare 等で binary か ascii に変換)")
        dt = np.dtype([(fn, f"<{t.lower()}{s}", (c,)) if c > 1 else (fn, f"<{t.lower()}{s}")
                       for fn, s, t, c in zip(fields, sizes, types, counts)])
        a = np.frombuffer(f.read(n * dt.itemsize), dtype=dt, count=n)
        return np.stack([a["x"], a["y"], a["z"]], axis=1).astype(np.float32)


_PLY_TYPES = {"char": "i1", "uchar": "u1", "short": "i2", "ushort": "u2", "int": "i4", "uint": "u4",
              "float": "f4", "double": "f8", "int8": "i1", "uint8": "u1", "int16": "i2", "uint16": "u2",
              "int32": "i4", "uint32": "u4", "float32": "f4", "float64": "f8"}


def _load_ply(path: Path) -> np.ndarray:
    with open(path, "rb") as f:
        fmt, n, props, in_vertex = None, 0, [], False
        while True:
            line = f.readline().decode("ascii", "replace").strip()
            p = line.split()
            if not p:
                continue
            if p[0] == "format":
                fmt = p[1]
            elif p[0] == "element":
                in_vertex = p[1] == "vertex"
                if in_vertex:
                    n = int(p[2])
            elif p[0] == "property" and in_vertex:
                if p[1] == "list":
                    raise ValueError("PLY vertex list properties are not supported")
                props.append((p[2], _PLY_TYPES[p[1]]))
            elif p[0] == "end_header":
                break
        if fmt == "ascii":
            a = np.loadtxt(f, max_rows=n, ndmin=2)
            names = [k for k, _ in props]
            return a[:, [names.index(k) for k in "xyz"]].astype(np.float32)
        end = "<" if fmt == "binary_little_endian" else ">"
        dt = np.dtype([(k, end + t) for k, t in props])
        a = np.frombuffer(f.read(n * dt.itemsize), dtype=dt, count=n)
        return np.stack([a["x"], a["y"], a["z"]], axis=1).astype(np.float32)


def import_cloud(path: Path, lcfg: Dict[str, Any], out_dir: Path, heading_deg: Optional[float] = None,
                 dish_az_deg: Optional[float] = None, dish_el_deg: Optional[float] = None,
                 up: Optional[List[float]] = None) -> Dict[str, Any]:
    """Build the sky record from a single (static) point cloud file. The
    cloud is assumed to be levelled (z up) unless `up` is given."""
    pts = load_cloud_file(path)
    cfg = dict(lcfg)
    cfg["prescan_s"] = 0
    rec = Recorder(cfg, source_name=f"file:{Path(path).name}")
    if up is not None:
        n = max(1, len(pts) // 500)
        rec.acc_all = [np.tile(np.asarray(up, float), (max(10, n), 1))]
    rec.t_start = 0.0
    b = Batch()
    b.pts.append(pts)
    rec.add(b)
    rec.end_second(0.0)
    env = finalize(rec, out_dir, heading_deg, dish_az_deg, dish_el_deg,
                   extra={"note": "single static cloud: occupancy is 0/1 per cell"})
    if up is None:
        env["lidar_up_source"] = "file_assumed_levelled"
        write_json(Path(out_dir) / "lidar_env.json", env)
    return env


def rebuild_from_frames(trial: Path, lcfg: Dict[str, Any], heading_deg: Optional[float],
                        dish_az_deg: Optional[float], dish_el_deg: Optional[float]) -> Dict[str, Any]:
    """Recompute lidar_env.json from lidar_frames.npz, e.g. after the heading
    was added to metadata.json. The point cloud file is left as it is."""
    trial = Path(trial)
    old = read_json(trial / "lidar_env.json", {}) or {}
    z = np.load(trial / "lidar_frames.npz")
    cfg = dict(lcfg, grid_step_deg=float(z["step_deg"]), el_min_deg=float(z["el_min_deg"]), save_cloud=False,
               occupied_threshold=old.get("occupied_threshold", lcfg.get("occupied_threshold", 0.25)),
               self_exclude_radius_m=old.get("self_exclude_radius_m", lcfg.get("self_exclude_radius_m", 0.3)),
               mount=old.get("mount", "beside"), fov_min_el_deg=old.get("lidar_fov_min_el_deg"))
    rec = Recorder(cfg, old.get("source", ""))
    n = int(z["ncells"])
    rec.frames_t = [float(t) for t in z["t"]]
    rec.frames = list(np.unpackbits(z["bits"], axis=1)[:, :n].astype(bool)) if len(z["t"]) else []
    rec.R, rec.origin_lvl = z["R"], z["origin_lvl"]
    rec.origin_lidar = rec.R.T @ rec.origin_lvl
    rec.up = rec.R.T @ np.array([0.0, 0.0, 1.0])
    rec.up_source = old.get("lidar_up_source", "unknown")
    rec.points_total, rec.max_range_seen = old.get("points_total", 0), old.get("max_range_seen_m", 0.0)
    rec.ready = True
    if old.get("dish_found"):
        ph, el = math.radians(old["dish_boresight_phi_deg"]), math.radians(old["dish_boresight_el_deg"])
        rec.dish = {"normal_lvl": np.array([math.cos(el) * math.cos(ph), math.cos(el) * math.sin(ph), math.sin(el)]),
                    "center_lvl": rec.R @ np.asarray(old["dish_center_lidar_xyz_m"], float),
                    "tilt_deg": old["dish_tilt_deg"], "method": old.get("dish_method", "plane_fit")}
        if old.get("dish_plane_rms_mm") is not None:
            rec.dish.update({"rms_m": old["dish_plane_rms_mm"] / 1000, "extent_m": old["dish_extent_m"],
                             "inliers": old["dish_inliers"]})
        rec.boresight_lvl = rec.dish["normal_lvl"]
    keep = {k: v for k, v in old.items()
            if k in ("note", "lidar_position", "cloud_file", "cloud_frame", "captured") or k.startswith("scan_")}
    if "cloud_frame" in keep and old.get("heading_deg") is None:
        keep["cloud_frame"] = "levelled LiDAR frame (z=up), origin=sky-grid origin"
    env = finalize(rec, trial, heading_deg, dish_az_deg, dish_el_deg, extra=keep)
    env["rebuilt_from_frames"] = True
    write_json(trial / "lidar_env.json", env)
    return env


def lidar_config(cfg: Dict[str, Any]) -> Dict[str, Any]:
    """config['lidar'] plus the dish field of view from config['satellites']."""
    lcfg = dict(cfg.get("lidar", {}))
    lcfg.setdefault("dish_fov_half_deg", cfg.get("satellites", {}).get("dish_fov_half_deg", 55))
    return lcfg


# ======================================================================== CLI
def dish_reported_direction(trial_or_dir: Optional[Path]) -> Tuple[Optional[float], Optional[float]]:
    """Median dish azimuth/elevation from a trial's dish_status.csv."""
    if trial_or_dir is None:
        return None, None
    p = Path(trial_or_dir) / "dish_status.csv"
    if not p.exists():
        return None, None
    import csv
    az, el = [], []
    with open(p, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            try:
                az.append(float(r["direction_azimuth"]))
                el.append(float(r["direction_elevation"]))
            except (KeyError, TypeError, ValueError):
                pass
    if not az:
        return None, None
    # circular median-ish: mean of unit vectors
    a = math.degrees(math.atan2(np.mean(np.sin(np.radians(az))), np.mean(np.cos(np.radians(az))))) % 360
    return round(a, 2), round(float(np.median(el)), 2)


def heading_from_meta(trial: Optional[Path], override: Optional[float] = None) -> Optional[float]:
    if override is not None:
        return float(override)
    if trial is None:
        return None
    md = (read_json(Path(trial) / "metadata.json", {}) or {}).get("metadata", {})
    v = md.get("lidar_heading_deg")
    try:
        return None if v in (None, "") else float(v)
    except (TypeError, ValueError):
        return None


SCANS_DIR = Path(__file__).resolve().parent.parent / "results" / "lidar_scans"
SCAN_FILES = ("lidar_env.json", "lidar_frames.npz", "lidar_sky.csv", "lidar_sky.png", "lidar_cloud.ply")


def _dish_now(cfg: Dict[str, Any]) -> Dict[str, Any]:
    """Dish pointing and location right now (for a scan done before the trial)."""
    from . import dish as dishmod
    if not dishmod.available():
        return {}
    d = dishmod.Dish(cfg.get("dish_grpc_target", "192.168.100.1:9200"))
    out: Dict[str, Any] = {}
    try:
        info = dishmod.device_info(d)
        out = {"dish_azimuth": info.get("direction_azimuth"), "dish_elevation": info.get("direction_elevation"),
               "dish_id": info.get("dish_id")}
        try:
            out["location"] = d.location()
        except Exception:  # noqa: BLE001
            pass
    except Exception as e:  # noqa: BLE001
        out = {"error": f"{e.__class__.__name__}"}
    finally:
        d.close()
    return out


def scan_cli(args, cfg: Dict[str, Any]) -> int:
    """Sky scan with the LiDAR on the dish, done BEFORE the speed trial (the
    LiDAR is then removed so it does not cover the antenna). `run` attaches
    the newest scan of the same site automatically."""
    from .common import slugify
    lcfg = cfg.get("lidar", {})
    site = getattr(args, "site_id", None)
    if not site and not args.trial and not args.out:
        try:
            site = input("地点ID (計測と同じID, 例 A01): ").strip()
        except EOFError:
            site = ""
    src, msg = open_source(lcfg)
    if src is None:
        print(f"LiDAR からデータを受信できません: {msg}")
        return 1
    stamp = time.strftime("%Y%m%d_%H%M%S")
    out = Path(args.trial) if args.trial else Path(args.out) if args.out else \
        SCANS_DIR / f"{stamp}_{slugify(site or 'site')}"
    out.mkdir(parents=True, exist_ok=True)
    dish_before = _dish_now(cfg)
    rec = Recorder(lcfg, src.name)
    stop = threading.Event()
    status = CsvLog(out / ("lidar_scan_status.csv"), STATUS_FIELDS)
    th = LidarLogger(src, rec, status, None, stop)
    t0 = time.time()
    print(f"{src.name}: {args.seconds:.0f} 秒間スキャンします。アンテナと LiDAR に触れず、周りに立たないでください...")
    th.start()
    try:
        t_end = time.time() + args.seconds
        while time.time() < t_end and th.is_alive():
            time.sleep(1)
            print(f"  {th.seconds:3d} s  points={rec.points_total}", end="\r", flush=True)
    except KeyboardInterrupt:
        pass
    stop.set()
    th.join(timeout=10)
    status.close()
    t1 = time.time()
    print()
    if args.trial:
        az, el = dish_reported_direction(Path(args.trial))
    else:
        az, el = dish_before.get("dish_azimuth"), dish_before.get("dish_elevation")
    scan = {"scan_site_id": site or None, "scan_start_unix": t0, "scan_start_local": iso_local(t0),
            "scan_end_unix": t1, "scan_dish_azimuth": az, "scan_dish_elevation": el,
            "scan_dish_location": dish_before.get("location"), "scan_dish_error": dish_before.get("error")}
    env = finalize(rec, out, heading_from_meta(Path(args.trial) if args.trial else None, args.heading_deg),
                   az, el, extra=scan)
    write_json(out / "lidar_scan_meta.json", dict(scan, source=src.name, seconds=env.get("seconds"),
                                                 mount=env.get("mount"), dish_tilt_deg=env.get("dish_tilt_deg")))
    print_env(env)
    print(f"保存: {out}")
    if az is None:
        print("  (アンテナの方位が取れなかったため、LiDAR の方位は計測時にアンテナから取得して決めます)")
    if not args.trial:
        print("\n>>> アンテナを動かさないように LiDAR を外してから、run_trial.bat で速度計測をしてください。")
        print(">>> 同じ地点IDで計測すると、このスキャンが自動で試行に取り込まれます。")
    return 0


def find_scan(site_id: str, max_age_h: float = 3.0, now: Optional[float] = None) -> Optional[Path]:
    """Newest pre-trial scan of this site taken within max_age_h."""
    from .common import slugify
    now = time.time() if now is None else now
    best, best_t = None, -1.0
    for d in SCANS_DIR.glob(f"*_{slugify(str(site_id))}") if SCANS_DIR.exists() else []:
        m = read_json(d / "lidar_scan_meta.json", {}) or {}
        t = m.get("scan_end_unix") or 0
        if (d / "lidar_frames.npz").exists() and 0 <= now - t <= max_age_h * 3600 and t > best_t:
            best, best_t = d, t
    return best


def attach_scan(scan_dir: Path, trial: Path) -> Dict[str, Any]:
    """Copy a pre-trial scan into the trial folder (analysis then resolves the
    heading with the dish azimuth of the trial if the scan had none)."""
    import shutil
    scan_dir, trial = Path(scan_dir), Path(trial)
    for f in SCAN_FILES + ("lidar_scan_status.csv", "lidar_scan_meta.json"):
        if (scan_dir / f).exists():
            shutil.copy2(scan_dir / f, trial / f)
    env = read_json(trial / "lidar_env.json", {}) or {}
    env["scan_dir"] = scan_dir.name
    env["captured"] = "pre_trial_scan"
    write_json(trial / "lidar_env.json", env)
    return env


def print_env(env: Dict[str, Any]) -> None:
    keys = [("seconds", "スキャン秒数"), ("points_total", "点数"), ("lidar_tilt_deg", "LiDAR の傾き (deg)"),
            ("mount", "設置"), ("dish_found", "アンテナ面の検出"), ("dish_tilt_deg", "アンテナ面の傾き (deg)"),
            ("dish_boresight_el_deg", "アンテナ指向 仰角 (deg)"), ("dish_boresight_az_deg", "アンテナ指向 方位 (deg)"),
            ("heading_deg", "LiDAR x軸の方位 (deg)"), ("heading_source", "方位の決め方"),
            ("lidar_open_sky_pct", "開空率 LiDAR 立体角 (%)"), ("lidar_open_ratio_pct", "開空率 LiDAR 魚眼面積 (%)"),
            ("lidar_open_above_25deg_pct", "仰角25°以上の開空率 (%)"),
            ("lidar_open_fov_pct", "アンテナ視野内の開空率 (%)"),
            ("lidar_unobserved_above_25deg_pct", "LiDAR 視野外 (25°以上, %)"), ("max_range_seen_m", "最大測距 (m)")]
    for k, label in keys:
        if env.get(k) is not None:
            print(f"  {label:26s}: {env[k]}")
    if env.get("by_sector_above_25deg"):
        print(f"  {'方位別 (25°以上)':26s}: {env['by_sector_above_25deg']}")
