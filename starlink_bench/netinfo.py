"""Connection-level details: HTTPS latency breakdown, Wi-Fi link state,
clock offset (SNTP), and PC information."""
from __future__ import annotations

import os
import platform
import socket
import ssl
import struct
import subprocess
import threading
import time
from typing import Any, Dict, List

from .common import CsvLog, Phase, iso_local, log

IS_WINDOWS = os.name == "nt"


# ---------------------------------------------------------------- HTTPS timing
def https_timing(host: str, path: str = "/", port: int = 443, timeout: float = 10.0) -> Dict[str, Any]:
    """Break one HTTPS request into DNS / TCP connect / TLS handshake / TTFB.

    These are the fixed costs every app request pays before any data flows,
    and on a satellite link they dominate small requests (e.g. chat turns).
    """
    res: Dict[str, Any] = {"host": host, "success": False}
    t0 = time.perf_counter()
    try:
        infos = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
        t_dns = time.perf_counter()
        ip = infos[0][4][0]
        res["ip"] = ip
        sock = socket.create_connection((ip, port), timeout=timeout)
        t_tcp = time.perf_counter()
        ctx = ssl.create_default_context()
        ss = ctx.wrap_socket(sock, server_hostname=host)
        t_tls = time.perf_counter()
        req = (f"HEAD {path} HTTP/1.1\r\nHost: {host}\r\nUser-Agent: starlink-bench/1.0\r\n"
               f"Accept: */*\r\nConnection: close\r\n\r\n").encode()
        ss.sendall(req)
        first = ss.recv(1)
        t_fb = time.perf_counter()
        rest = b""
        try:
            ss.settimeout(2)
            rest = ss.recv(64)
        except OSError:
            pass
        ss.close()
        status = (first + rest).split(b"\r\n", 1)[0].decode(errors="replace")
        res.update({
            "dns_ms": round((t_dns - t0) * 1000, 1),
            "tcp_ms": round((t_tcp - t_dns) * 1000, 1),
            "tls_ms": round((t_tls - t_tcp) * 1000, 1),
            "ttfb_ms": round((t_fb - t_tls) * 1000, 1),
            "total_ms": round((t_fb - t0) * 1000, 1),
            "tls_version": ss.version() if hasattr(ss, "version") else None,
            "http_status": status[:40], "success": bool(first),
        })
    except Exception as e:  # noqa: BLE001
        res["error"] = f"{e.__class__.__name__}: {str(e)[:120]}"
        res["total_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    return res


# ---------------------------------------------------------------------- Wi-Fi
_WIFI_KEYS = {
    # normalized: (English label, Japanese label)
    "state": ("State", "状態"),
    "ssid": ("SSID", "SSID"),
    "bssid": ("BSSID", "BSSID"),
    "radio_type": ("Radio type", "無線の種類"),
    "band": ("Band", "バンド"),
    "channel": ("Channel", "チャネル"),
    "rx_mbps": ("Receive rate (Mbps)", "受信速度 (Mbps)"),
    "tx_mbps": ("Transmit rate (Mbps)", "送信速度 (Mbps)"),
    "signal_pct": ("Signal", "シグナル"),
    "rssi": ("Rssi", "Rssi"),
    "authentication": ("Authentication", "認証"),
}
WIFI_FIELDS = ["unix", "time_local", "phase", "state", "ssid", "bssid", "radio_type", "band",
               "channel", "rx_mbps", "tx_mbps", "signal_pct", "rssi", "error"]


def wifi_status() -> Dict[str, Any]:
    if not IS_WINDOWS:
        return {"error": "wifi status only implemented for Windows"}
    try:
        out = subprocess.run(["netsh", "wlan", "show", "interfaces"], capture_output=True,
                             timeout=10, encoding="oem", errors="replace").stdout
    except Exception as e:  # noqa: BLE001
        return {"error": f"netsh failed: {e.__class__.__name__}"}
    raw: Dict[str, str] = {}
    for line in out.splitlines():
        if " : " not in line and ":" not in line:
            continue
        k, _, v = line.partition(":")
        k, v = k.strip(), v.strip()
        if k and k not in raw:
            raw[k] = v
    res: Dict[str, Any] = {}
    for norm, labels in _WIFI_KEYS.items():
        for lab in labels:
            # BSSID line is "BSSID" or "AP BSSID" depending on Windows build
            hit = next((raw[k] for k in raw if k == lab or k.endswith(" " + lab)), None)
            if hit is not None:
                res[norm] = hit
                break
    if "signal_pct" in res:
        res["signal_pct"] = res["signal_pct"].replace("%", "").strip()
    if not res:
        msg = " ".join(out.split())[:200]
        res["error"] = msg or "no wireless interface info (location permission? wired?)"
    return res


class WifiLogger(threading.Thread):
    def __init__(self, out: CsvLog, phase: Phase, stop: threading.Event, period: float = 5):
        super().__init__(daemon=True, name="wifi")
        self.out, self.phase, self.stop_ev, self.period = out, phase, stop, period

    def run(self) -> None:
        if not IS_WINDOWS:
            return
        while not self.stop_ev.is_set():
            ts = time.time()
            row = {"unix": round(ts, 3), "time_local": iso_local(ts), "phase": self.phase.label}
            row.update(wifi_status())
            self.out.write(row)
            self.stop_ev.wait(self.period)


# ----------------------------------------------------------------------- SNTP
def sntp_offset(servers: List[str], timeout: float = 2.0) -> Dict[str, Any]:
    """Clock offset of this PC vs an NTP server (positive = PC is behind).

    The 15-second Starlink handover analysis folds data by wall-clock second,
    so the PC clock should be within ~0.2 s. Run `w32tm /resync` if not.
    """
    for server in servers:
        try:
            addr = socket.getaddrinfo(server, 123, socket.AF_INET, socket.SOCK_DGRAM)[0][4]
            pkt = b"\x1b" + 47 * b"\0"
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.settimeout(timeout)
                t1 = time.time()
                s.sendto(pkt, addr)
                data, _ = s.recvfrom(48)
                t4 = time.time()
            if len(data) < 48:
                continue
            def ts(off):
                sec, frac = struct.unpack("!II", data[off:off + 8])
                return sec - 2208988800 + frac / 2 ** 32
            t2, t3 = ts(32), ts(40)
            offset = ((t2 - t1) + (t3 - t4)) / 2
            delay = (t4 - t1) - (t3 - t2)
            return {"server": server, "offset_s": round(offset, 4), "delay_s": round(delay, 4)}
        except Exception:  # noqa: BLE001
            continue
    return {"server": None, "offset_s": None, "error": "no NTP server reachable"}


# -------------------------------------------------------------------- PC info
def pc_info() -> Dict[str, Any]:
    info = {
        "os": platform.platform(),
        "python": platform.python_version(),
        "machine": platform.machine(),
    }
    if IS_WINDOWS:
        try:
            out = subprocess.run(["powershell", "-NoProfile", "-Command",
                                  "(Get-NetAdapter | Where-Object Status -eq 'Up' | "
                                  "Select-Object -ExpandProperty InterfaceDescription) -join '; '"],
                                 capture_output=True, timeout=15, encoding="oem",
                                 errors="replace").stdout.strip()
            info["active_adapters"] = out
        except Exception:  # noqa: BLE001
            pass
    return info


def power_info() -> Dict[str, Any]:
    """Laptop battery state (power-saving modes can throttle Wi-Fi)."""
    if not IS_WINDOWS:
        return {}
    try:
        import ctypes

        class SYSTEM_POWER_STATUS(ctypes.Structure):
            _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                        ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                        ("BatteryLifeTime", ctypes.c_ulong), ("BatteryFullLifeTime", ctypes.c_ulong)]
        st = SYSTEM_POWER_STATUS()
        if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(st)):
            return {"pc_ac_power": {0: False, 1: True}.get(st.ACLineStatus),
                    "pc_battery_pct": None if st.BatteryLifePercent == 255 else st.BatteryLifePercent,
                    "pc_battery_saver": bool(st.SystemStatusFlag)}
    except Exception:  # noqa: BLE001
        pass
    return {}


def prevent_sleep(enable: bool) -> None:
    """Keep Windows from sleeping / turning off during a trial."""
    if not IS_WINDOWS:
        return
    try:
        import ctypes
        ES_CONTINUOUS, ES_SYSTEM_REQUIRED, ES_DISPLAY_REQUIRED = 0x80000000, 0x1, 0x2
        flags = ES_CONTINUOUS | (ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED if enable else 0)
        ctypes.windll.kernel32.SetThreadExecutionState(flags)
    except Exception:  # noqa: BLE001
        log("  (could not change sleep setting)")
