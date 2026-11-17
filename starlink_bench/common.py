"""Shared helpers: config, timestamps, thread-safe CSV writing, phase tracking."""
from __future__ import annotations

import copy
import csv
import datetime as _dt
import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

REPO_ROOT = Path(__file__).resolve().parent.parent
RESULTS_DIR = REPO_ROOT / "results"
TRIALS_DIR = RESULTS_DIR / "trials"
CONFIG_DIR = REPO_ROOT / "config"
SAMPLE_IMAGES_DIR = REPO_ROOT / "sample_images"
TOOLS_DIR = REPO_ROOT / "tools"

JST = _dt.timezone(_dt.timedelta(hours=9), "JST")


def now() -> float:
    return time.time()


def iso_utc(t: Optional[float] = None) -> str:
    t = time.time() if t is None else t
    return _dt.datetime.fromtimestamp(t, _dt.timezone.utc).isoformat(timespec="milliseconds")


def iso_local(t: Optional[float] = None) -> str:
    t = time.time() if t is None else t
    return _dt.datetime.fromtimestamp(t, JST).isoformat(timespec="milliseconds")


def deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def load_config(path: Optional[str] = None) -> Dict[str, Any]:
    with open(CONFIG_DIR / "default.json", encoding="utf-8") as f:
        cfg = json.load(f)
    local = CONFIG_DIR / "local.json"
    if local.exists():
        with open(local, encoding="utf-8") as f:
            cfg = deep_merge(cfg, json.load(f))
    if path:
        with open(path, encoding="utf-8") as f:
            cfg = deep_merge(cfg, json.load(f))
    return cfg


def slugify(text: str, fallback: str = "site") -> str:
    s = re.sub(r"[^A-Za-z0-9_-]+", "-", text.strip()).strip("-")
    return s[:40] or fallback


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, default=str)
    os.replace(tmp, path)


def read_json(path: Path, default: Any = None) -> Any:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


class CsvLog:
    """Append-only, thread-safe CSV writer that flushes every row.

    Data is flushed immediately so nothing is lost if the PC sleeps, the
    battery dies, or the script is interrupted in the field.
    """

    def __init__(self, path: Path, fields: List[str]):
        self.path = path
        self.fields = list(fields)
        self._lock = threading.Lock()
        path.parent.mkdir(parents=True, exist_ok=True)
        new = not path.exists() or path.stat().st_size == 0
        # utf-8-sig so Excel (Japanese Windows) opens it without mojibake
        self._f = open(path, "a", newline="", encoding="utf-8-sig" if new else "utf-8")
        self._w = csv.DictWriter(self._f, fieldnames=self.fields, extrasaction="ignore")
        if new:
            self._w.writeheader()
            self._f.flush()

    def write(self, row: Dict[str, Any]) -> None:
        clean = {k: _fmt(v) for k, v in row.items()}
        with self._lock:
            self._w.writerow(clean)
            self._f.flush()

    def write_many(self, rows: Iterable[Dict[str, Any]]) -> None:
        with self._lock:
            for row in rows:
                self._w.writerow({k: _fmt(v) for k, v in row.items()})
            self._f.flush()

    def close(self) -> None:
        with self._lock:
            try:
                self._f.close()
            except OSError:
                pass


def _fmt(v: Any) -> Any:
    if v is None:
        return ""
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, float):
        if v != v:  # NaN
            return ""
        return round(v, 4)
    if isinstance(v, (list, dict, tuple)):
        return json.dumps(v, ensure_ascii=False)
    return v


class Phase:
    """Holds the label of the currently running test step so background
    loggers (ping, dish status) can tag every sample with it."""

    def __init__(self, events: CsvLog):
        self._label = "init"
        self._lock = threading.Lock()
        self._events = events
        self._start = now()

    @property
    def label(self) -> str:
        with self._lock:
            return self._label

    def set(self, label: str, detail: str = "") -> None:
        t = now()
        with self._lock:
            prev, prev_start = self._label, self._start
            self._label, self._start = label, t
        self._events.write({"unix": t, "time_local": iso_local(t), "event": "phase_end",
                            "phase": prev, "detail": f"duration_s={t - prev_start:.1f}"})
        self._events.write({"unix": t, "time_local": iso_local(t), "event": "phase_start",
                            "phase": label, "detail": detail})

    def note(self, event: str, detail: str = "") -> None:
        t = now()
        self._events.write({"unix": t, "time_local": iso_local(t), "event": event,
                            "phase": self.label, "detail": detail})


EVENT_FIELDS = ["unix", "time_local", "event", "phase", "detail"]


def log(msg: str) -> None:
    print(f"[{_dt.datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


def sleep_until(t: float, stop: Optional[threading.Event] = None) -> bool:
    """Sleep until absolute time t. Returns False if stop was set."""
    while True:
        d = t - time.time()
        if d <= 0:
            return True
        if stop is not None:
            if stop.wait(min(d, 0.5)):
                return False
        else:
            time.sleep(min(d, 0.5))


def handover_phase(unix: float) -> float:
    """Seconds since the most recent Starlink 15-s reconfiguration boundary.

    Starlink reallocates satellites/beams on a global 15 s schedule at
    hh:mm:12, :27, :42 and :57 (UTC seconds). Returns 0.0 - 15.0.
    """
    return (unix - 12.0) % 15.0
