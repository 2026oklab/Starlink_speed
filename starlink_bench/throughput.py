"""HTTP throughput and image-transfer tests against Cloudflare's speed test
endpoints (``/__down?bytes=N`` and ``/__up``), which need no account.

* capacity tests: N parallel streams for a fixed duration (like speedtest)
* single-stream tests: what one app connection actually gets
* image tests: time to upload / download one photo of a given size on a fresh
  HTTPS connection (includes DNS + TCP + TLS), which is what an app such as
  the ChatGPT-based survey assistant experiences when sending a photo.
"""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests

from .common import CsvLog, iso_local

UA = "starlink-bench/1.0 (research measurement)"
TIMELINE_FIELDS = ["unix", "time_local", "test_id", "kind", "elapsed_s", "bytes_total", "mbps_interval"]

_RANDOM_BLOCK = os.urandom(1 << 20)  # 1 MiB incompressible block, reused


class _Counter:
    def __init__(self):
        self.n = 0
        self._lock = threading.Lock()

    def add(self, k: int) -> None:
        with self._lock:
            self.n += k

    @property
    def value(self) -> int:
        with self._lock:
            return self.n


class _UploadBody:
    """File-like upload body with a known length that counts bytes as they
    are read by the HTTP client (approximately as they are sent)."""

    def __init__(self, size: int, counter: Optional[_Counter] = None):
        self.size = size
        self.pos = 0
        self.counter = counter

    def __len__(self) -> int:
        return self.size

    def read(self, n: int = -1) -> bytes:
        remaining = self.size - self.pos
        if remaining <= 0:
            return b""
        if n is None or n < 0 or n > remaining:
            n = remaining
        n = min(n, 256 * 1024)
        off = self.pos % len(_RANDOM_BLOCK)
        chunk = (_RANDOM_BLOCK[off:] + _RANDOM_BLOCK)[:n] if off + n > len(_RANDOM_BLOCK) \
            else _RANDOM_BLOCK[off:off + n]
        self.pos += n
        if self.counter:
            self.counter.add(n)
        return chunk


def _session() -> requests.Session:
    s = requests.Session()
    s.headers["User-Agent"] = UA
    return s


def _server_tag(resp: requests.Response) -> str:
    ray = resp.headers.get("cf-ray", "")
    colo = ray.rsplit("-", 1)[-1] if "-" in ray else ""
    return colo or resp.headers.get("server", "")


class _Sampler(threading.Thread):
    def __init__(self, counter: _Counter, out: Optional[CsvLog], test_id: str, kind: str,
                 stop: threading.Event, t0: float, period: float = 0.25):
        super().__init__(daemon=True)
        self.counter, self.out, self.test_id, self.kind = counter, out, test_id, kind
        self.stop_ev, self.t0, self.period = stop, t0, period
        self.series: List[tuple] = []

    def run(self) -> None:
        last_b, last_t = 0, self.t0
        while not self.stop_ev.wait(self.period):
            self._sample(last_b, last_t)
            last_b, last_t = self.series[-1][1], self.series[-1][0]
        self._sample(last_b, last_t)

    def _sample(self, last_b: int, last_t: float) -> None:
        t, b = time.time(), self.counter.value
        dt = max(t - last_t, 1e-6)
        mbps = (b - last_b) * 8 / dt / 1e6
        self.series.append((t, b))
        if self.out:
            self.out.write({"unix": round(t, 3), "time_local": iso_local(t), "test_id": self.test_id,
                            "kind": self.kind, "elapsed_s": round(t - self.t0, 3),
                            "bytes_total": b, "mbps_interval": round(mbps, 3)})


def timed_transfer(base: str, direction: str, streams: int, duration_s: float, test_id: str,
                   timeline: Optional[CsvLog] = None, chunk_mb: float = 25.0) -> Dict[str, Any]:
    """Run ``streams`` parallel downloads/uploads for ``duration_s`` seconds."""
    counter = _Counter()
    stop = threading.Event()
    errors: List[str] = []
    servers: List[str] = []
    ttfb: List[float] = []
    # Uploads use small bodies so each POST finishes soon after the time limit
    # (bytes are counted only up to the limit, so the tail does not count).
    chunk = int(chunk_mb * 1e6) if direction == "down" else int(min(chunk_mb, 4) * 1e6)

    def worker():
        s = _session()
        while not stop.is_set():
            try:
                t_req = time.time()
                if direction == "down":
                    with s.get(f"{base}/__down", params={"bytes": chunk}, stream=True,
                               timeout=(10, 15)) as r:
                        r.raise_for_status()
                        servers.append(_server_tag(r))
                        first = True
                        for data in r.iter_content(64 * 1024):
                            if first:
                                ttfb.append(time.time() - t_req)
                                first = False
                            counter.add(len(data))
                            if stop.is_set():
                                break
                else:
                    r = s.post(f"{base}/__up", data=_UploadBody(chunk, counter),
                               headers={"Content-Type": "application/octet-stream"},
                               timeout=(10, 30))
                    r.raise_for_status()
                    servers.append(_server_tag(r))
            except Exception as e:  # noqa: BLE001
                if not stop.is_set():
                    errors.append(f"{e.__class__.__name__}: {str(e)[:100]}")
                    stop.wait(0.5)
        s.close()

    t0 = time.time()
    sampler = _Sampler(counter, timeline, test_id, f"{direction}_{streams}x", stop, t0)
    sampler.start()
    threads = [threading.Thread(target=worker, daemon=True) for _ in range(streams)]
    for th in threads:
        th.start()
    try:
        end = t0 + duration_s
        while time.time() < end:  # time.sleep stays responsive to Ctrl+C on Windows
            time.sleep(min(0.2, max(0.0, end - time.time())))
    finally:
        stop.set()
    t_end = time.time()
    bytes_at_end = counter.value
    for th in threads:
        th.join(timeout=10)
    sampler.join(timeout=2)

    elapsed = t_end - t0
    # Throughput excluding the first second (TCP slow start) when possible
    series = sampler.series
    steady = None
    if len(series) > 8:
        s0 = next((p for p in series if p[0] - t0 >= 1.0), None)
        if s0 and t_end - s0[0] > 1:
            steady = (bytes_at_end - s0[1]) * 8 / (t_end - s0[0]) / 1e6
    # 1-second sliding windows (4 x 250 ms samples): shows short dips such as
    # the ones at Starlink's 15-s reconfiguration, but smooths socket-buffer
    # bursts that make single 250 ms bins noisy for uploads.
    win = 4
    interval_mbps = [((series[i + win][1] - series[i][1]) * 8 /
                      max(series[i + win][0] - series[i][0], 1e-6) / 1e6)
                     for i in range(0, len(series) - win)
                     if series[i][0] - t0 >= 1.0 and series[i + win][0] <= t_end + 0.3]
    return {
        "test_id": test_id, "kind": f"{direction}load_{'multi' if streams > 1 else 'single'}",
        "streams": streams, "start_unix": t0, "duration_s": round(elapsed, 3),
        "bytes": bytes_at_end, "mbps": round(bytes_at_end * 8 / elapsed / 1e6, 3) if elapsed else None,
        "mbps_steady": round(steady, 3) if steady is not None else None,
        "mbps_min_1s": round(min(interval_mbps), 3) if interval_mbps else None,
        "mbps_max_1s": round(max(interval_mbps), 3) if interval_mbps else None,
        "ttfb_ms": round(min(ttfb) * 1000, 1) if ttfb else None,
        "server": max(set(servers), key=servers.count) if servers else None,
        "success": bytes_at_end > 0, "errors": len(errors),
        "error": errors[0] if errors else None,
    }


def image_transfer(base: str, direction: str, size_bytes: int, test_id: str,
                   payload: Optional[bytes] = None, label: str = "") -> Dict[str, Any]:
    """Send (or fetch) one image-sized object on a fresh connection and time it."""
    s = _session()
    t0 = time.time()
    t_first = None
    n = 0
    server = None
    try:
        if direction == "up":
            body = payload if payload is not None else _UploadBody(size_bytes)
            r = s.post(f"{base}/__up", data=body,
                       headers={"Content-Type": "image/jpeg" if payload else "application/octet-stream"},
                       timeout=(10, 120))
            r.raise_for_status()
            t_first = time.time()
            n = size_bytes
            server = _server_tag(r)
        else:
            with s.get(f"{base}/__down", params={"bytes": size_bytes}, stream=True,
                       timeout=(10, 120)) as r:
                r.raise_for_status()
                server = _server_tag(r)
                for data in r.iter_content(64 * 1024):
                    if t_first is None:
                        t_first = time.time()
                    n += len(data)
        dt = time.time() - t0
        return {"test_id": test_id, "kind": f"image_{direction}load" + ("_real" if payload else ""),
                "size_bytes": size_bytes, "label": label, "start_unix": t0,
                "duration_s": round(dt, 3), "bytes": n,
                "mbps": round(n * 8 / dt / 1e6, 3) if dt > 0 else None,
                "ttfb_ms": round((t_first - t0) * 1000, 1) if t_first else None,
                "server": server, "success": n >= size_bytes * 0.99, "error": None}
    except Exception as e:  # noqa: BLE001
        dt = time.time() - t0
        return {"test_id": test_id, "kind": f"image_{direction}load" + ("_real" if payload else ""),
                "size_bytes": size_bytes, "label": label, "start_unix": t0,
                "duration_s": round(dt, 3), "bytes": n, "mbps": None, "ttfb_ms": None,
                "server": server, "success": False, "error": f"{e.__class__.__name__}: {str(e)[:120]}"}
    finally:
        s.close()


def list_real_images(folder: Path, limit: int = 5) -> List[Path]:
    if not folder.exists():
        return []
    exts = {".jpg", ".jpeg", ".png", ".heic", ".webp"}
    files = sorted(p for p in folder.iterdir() if p.suffix.lower() in exts and p.is_file())
    return files[:limit]
