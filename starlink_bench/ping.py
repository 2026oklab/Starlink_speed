"""Latency probes that work without administrator rights.

* ``icmp`` on Windows uses the IcmpSendEcho API (the same one ping.exe uses),
  via ctypes, so no admin rights or extra packages are needed.
* ``icmp`` on Linux/macOS falls back to the system ``ping`` command.
* ``tcp`` measures the TCP three-way-handshake time to host:port. It works on
  every OS and through firewalls that drop ICMP.
"""
from __future__ import annotations

import os
import re
import socket
import struct
import subprocess
import threading
import time

from .common import CsvLog, Phase, handover_phase, iso_local, log

IS_WINDOWS = os.name == "nt"

PING_FIELDS = ["unix", "time_local", "label", "host", "method", "seq", "ok", "rtt_ms",
               "status", "phase", "ho_phase_s"]


if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    class _IP_OPTION_INFORMATION(ctypes.Structure):
        _fields_ = [("Ttl", ctypes.c_ubyte), ("Tos", ctypes.c_ubyte), ("Flags", ctypes.c_ubyte),
                    ("OptionsSize", ctypes.c_ubyte), ("OptionsData", ctypes.c_void_p)]

    class _ICMP_ECHO_REPLY(ctypes.Structure):
        _fields_ = [("Address", ctypes.c_ulong), ("Status", ctypes.c_ulong),
                    ("RoundTripTime", ctypes.c_ulong), ("DataSize", ctypes.c_ushort),
                    ("Reserved", ctypes.c_ushort), ("Data", ctypes.c_void_p),
                    ("Options", _IP_OPTION_INFORMATION)]

    _iphlpapi = ctypes.WinDLL("iphlpapi.dll", use_last_error=True)
    _iphlpapi.IcmpCreateFile.restype = wintypes.HANDLE
    _iphlpapi.IcmpCreateFile.argtypes = []
    _iphlpapi.IcmpCloseHandle.restype = wintypes.BOOL
    _iphlpapi.IcmpCloseHandle.argtypes = [wintypes.HANDLE]
    _iphlpapi.IcmpSendEcho.restype = wintypes.DWORD
    _iphlpapi.IcmpSendEcho.argtypes = [wintypes.HANDLE, ctypes.c_ulong, ctypes.c_void_p,
                                       wintypes.WORD, ctypes.c_void_p, ctypes.c_void_p,
                                       wintypes.DWORD, wintypes.DWORD]


class Prober:
    """One probe target. ``probe()`` returns (ok, rtt_ms, status_text)."""

    def __init__(self, host: str, method: str = "icmp", port: int = 443, timeout_ms: int = 1000):
        self.host = host
        self.method = method
        self.port = port
        self.timeout_ms = timeout_ms
        self._ip = socket.gethostbyname(host)
        self._handle = None
        self._payload = b"starlink-bench-" + b"x" * 17  # 32 bytes like Windows ping
        if method == "icmp" and IS_WINDOWS:
            self._handle = _iphlpapi.IcmpCreateFile()
            if not self._handle or self._handle == wintypes.HANDLE(-1).value:
                raise OSError("IcmpCreateFile failed")
            self._dest = struct.unpack("=L", socket.inet_aton(self._ip))[0]
            self._reply_size = ctypes.sizeof(_ICMP_ECHO_REPLY) + len(self._payload) + 8 + 64
            self._reply_buf = ctypes.create_string_buffer(self._reply_size)
            self._req_buf = ctypes.create_string_buffer(self._payload, len(self._payload))

    def close(self) -> None:
        if self._handle:
            _iphlpapi.IcmpCloseHandle(self._handle)
            self._handle = None

    def probe(self):
        if self.method == "tcp":
            return self._probe_tcp()
        if IS_WINDOWS:
            return self._probe_icmp_win()
        return self._probe_icmp_cmd()

    def _probe_tcp(self):
        t0 = time.perf_counter()
        try:
            with socket.create_connection((self._ip, self.port), timeout=self.timeout_ms / 1000):
                rtt = (time.perf_counter() - t0) * 1000
            return True, rtt, "ok"
        except socket.timeout:
            return False, None, "timeout"
        except OSError as e:
            return False, None, f"error:{e.__class__.__name__}"

    def _probe_icmp_win(self):
        t0 = time.perf_counter()
        n = _iphlpapi.IcmpSendEcho(self._handle, self._dest, self._req_buf, len(self._payload),
                                   None, self._reply_buf, self._reply_size, self.timeout_ms)
        elapsed = (time.perf_counter() - t0) * 1000
        if n == 0:
            return False, None, "timeout"
        reply = _ICMP_ECHO_REPLY.from_buffer(self._reply_buf)
        if reply.Status != 0:
            return False, None, f"icmp_status_{reply.Status}"
        # RoundTripTime has 1 ms resolution; the wall-clock value is finer but
        # includes ~0.1 ms API overhead. Use wall-clock when they agree.
        rtt = float(reply.RoundTripTime)
        if abs(elapsed - rtt) < 1.5:
            rtt = elapsed
        return True, rtt, "ok"

    _RE_TIME = re.compile(r"time[=<]\s*([\d.]+)\s*ms")

    def _probe_icmp_cmd(self):
        wait = max(1, int(round(self.timeout_ms / 1000)))
        cmd = ["ping", "-c", "1", "-W", str(wait), self._ip]
        if os.uname().sysname == "Darwin":
            cmd = ["ping", "-c", "1", "-W", str(self.timeout_ms), self._ip]
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=wait + 2).stdout
        except (OSError, subprocess.TimeoutExpired):
            return False, None, "ping_cmd_failed"
        m = self._RE_TIME.search(out)
        if m:
            return True, float(m.group(1)), "ok"
        return False, None, "timeout"


class PingLogger(threading.Thread):
    """Probes one target at a fixed interval and appends results to a CSV."""

    def __init__(self, target: dict, timeout_ms: int, out: CsvLog, phase: Phase,
                 stop: threading.Event):
        super().__init__(daemon=True, name=f"ping-{target['label']}")
        self.t = target
        self.timeout_ms = int(target.get("timeout_ms", timeout_ms))
        self.out = out
        self.phase = phase
        self.stop_ev = stop
        self.sent = 0
        self.received = 0

    def run(self) -> None:
        interval = float(self.t.get("interval_s", 1.0))
        try:
            prober = Prober(self.t["host"], self.t.get("method", "icmp"),
                            int(self.t.get("port", 443)), min(self.timeout_ms, int(max(interval, 1.0) * 1000)))
        except OSError as e:
            log(f"  ping {self.t['label']} ({self.t['host']}): cannot start: {e}")
            return
        nxt = time.time()
        seq = 0
        try:
            while not self.stop_ev.is_set():
                ts = time.time()
                ok, rtt, status = prober.probe()
                seq += 1
                self.sent += 1
                self.received += int(ok)
                self.out.write({
                    "unix": round(ts, 3), "time_local": iso_local(ts), "label": self.t["label"],
                    "host": self.t["host"], "method": self.t.get("method", "icmp"), "seq": seq,
                    "ok": ok, "rtt_ms": None if rtt is None else round(rtt, 2), "status": status,
                    "phase": self.phase.label, "ho_phase_s": round(handover_phase(ts), 2),
                })
                nxt += interval
                d = nxt - time.time()
                if d < -interval:  # fell behind (e.g. timeouts); resync, do not burst
                    nxt = time.time()
                elif d > 0:
                    self.stop_ev.wait(d)
        finally:
            prober.close()


def quick_probe(host: str, method: str = "icmp", port: int = 443, n: int = 3):
    """Used by the environment check: returns (received, n, best_rtt)."""
    try:
        p = Prober(host, method, port, 1000)
    except OSError:
        return 0, n, None
    best, rec = None, 0
    try:
        for _ in range(n):
            ok, rtt, _ = p.probe()
            if ok:
                rec += 1
                best = rtt if best is None else min(best, rtt)
            time.sleep(0.2)
    finally:
        p.close()
    return rec, n, best
