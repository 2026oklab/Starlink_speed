"""Starlink user-terminal (dish) telemetry over the local gRPC API.

The dish exposes an unauthenticated gRPC service at 192.168.100.1:9200 on
the Starlink LAN. We use the community `starlink-grpc-core` package
(module ``starlink_grpc``), which discovers the protocol via reflection.
"""
from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .common import CsvLog, Phase, handover_phase, iso_local, log, write_json

try:
    import starlink_grpc  # type: ignore
except ImportError:  # pragma: no cover
    starlink_grpc = None

STATUS_FIELDS = [
    "unix", "time_local", "phase", "ho_phase_s", "ok", "error",
    "state", "pop_ping_latency_ms", "pop_ping_drop_rate",
    "downlink_throughput_bps", "uplink_throughput_bps",
    "fraction_obstructed", "currently_obstructed", "obstruction_duration", "obstruction_interval",
    "valid_s", "seconds_to_first_nonempty_slot", "is_snr_above_noise_floor",
    "direction_azimuth", "direction_elevation", "gps_ready", "gps_sats",
    "uptime", "alerts", "active_alerts", "software_update_state",
]

HISTORY_FIELDS = ["unix", "time_local", "counter", "pop_ping_latency_ms", "pop_ping_drop_rate",
                  "downlink_throughput_bps", "uplink_throughput_bps", "power_w", "ho_phase_s"]


def available() -> bool:
    return starlink_grpc is not None


class Dish:
    def __init__(self, target: str):
        self.target = target
        self.ctx = starlink_grpc.ChannelContext(target=target) if starlink_grpc else None
        self._lock = threading.Lock()  # gRPC channel shared between threads

    def close(self) -> None:
        if self.ctx:
            self.ctx.close()

    def status(self) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, bool]]:
        with self._lock:
            res = starlink_grpc.status_data(context=self.ctx)
        return res[0], res[1], res[2]

    def history_bulk(self, start: Optional[int]):
        with self._lock:
            return starlink_grpc.history_bulk_data(-1, start=start, context=self.ctx)

    def history_stats(self, samples: int):
        with self._lock:
            return starlink_grpc.history_stats(samples, context=self.ctx)

    def location(self) -> Dict[str, Any]:
        with self._lock:
            return starlink_grpc.location_data(context=self.ctx)

    def obstruction_map_raw(self):
        with self._lock:
            return starlink_grpc.get_obstruction_map(context=self.ctx)

    def reset_obstruction_map(self) -> None:
        with self._lock:
            starlink_grpc.reset_obstruction_map(context=self.ctx)


def device_info(dish: Dish) -> Dict[str, Any]:
    st, obs, alerts = dish.status()
    return {
        "dish_id": st.get("id"),
        "hardware_version": st.get("hardware_version"),
        "software_version": st.get("software_version"),
        "state": st.get("state"),
        "uptime_s": st.get("uptime"),
        "fraction_obstructed": st.get("fraction_obstructed"),
        "direction_azimuth": st.get("direction_azimuth"),
        "direction_elevation": st.get("direction_elevation"),
        "active_alerts": [k for k, v in alerts.items() if v],
    }


class DishLogger(threading.Thread):
    """Polls dish status every ~1 s and incrementally collects the dish's own
    1-Hz history buffer (which survives short gaps in our polling)."""

    def __init__(self, dish: Dish, status_out: CsvLog, history_out: CsvLog, phase: Phase,
                 stop: threading.Event, interval_s: float = 1.0, history_poll_s: float = 60):
        super().__init__(daemon=True, name="dish")
        self.dish = dish
        self.status_out = status_out
        self.history_out = history_out
        self.phase = phase
        self.stop_ev = stop
        self.interval = interval_s
        self.history_poll = history_poll_s
        self.last_counter: Optional[int] = None
        self.errors = 0
        self.samples = 0

    def run(self) -> None:
        nxt = time.time()
        next_hist = time.time()
        while not self.stop_ev.is_set():
            self._poll_status()
            if time.time() >= next_hist:
                self.poll_history()
                next_hist = time.time() + self.history_poll
            nxt += self.interval
            d = nxt - time.time()
            if d < -self.interval:
                nxt = time.time()
            elif d > 0:
                self.stop_ev.wait(d)
        self.poll_history()

    def _poll_status(self) -> None:
        ts = time.time()
        row: Dict[str, Any] = {"unix": round(ts, 3), "time_local": iso_local(ts),
                               "phase": self.phase.label, "ho_phase_s": round(handover_phase(ts), 2)}
        try:
            st, obs, alerts = self.dish.status()
            row.update({k: st.get(k) for k in STATUS_FIELDS if k in st})
            row["valid_s"] = obs.get("valid_s")
            row["active_alerts"] = ";".join(k.replace("alert_", "") for k, v in alerts.items() if v)
            row["ok"] = True
            self.samples += 1
        except Exception as e:  # noqa: BLE001 - keep logging whatever happens
            row["ok"] = False
            row["error"] = f"{e.__class__.__name__}: {str(e)[:120]}"
            self.errors += 1
            if self.errors in (1, 10, 100):
                log(f"  dish status error ({self.errors}): {row['error']}")
        self.status_out.write(row)

    def poll_history(self) -> None:
        try:
            general, bulk = self.dish.history_bulk(self.last_counter)
        except Exception as e:  # noqa: BLE001
            if self.errors < 3:
                log(f"  dish history error: {e.__class__.__name__}")
            return
        n = int(general.get("samples", 0))
        end = int(general.get("end_counter", 0))
        if n <= 0:
            return
        ts_end = time.time()
        rows: List[Dict[str, Any]] = []
        lat = bulk.get("pop_ping_latency_ms", [])
        for i in range(n):
            t = ts_end - (n - 1 - i)  # samples are 1 s apart, newest last
            rows.append({
                "unix": round(t, 1), "time_local": iso_local(t), "counter": end - (n - 1 - i),
                "pop_ping_latency_ms": lat[i] if i < len(lat) else None,
                "pop_ping_drop_rate": _idx(bulk, "pop_ping_drop_rate", i),
                "downlink_throughput_bps": _idx(bulk, "downlink_throughput_bps", i),
                "uplink_throughput_bps": _idx(bulk, "uplink_throughput_bps", i),
                "power_w": _idx(bulk, "power_w", i),
                "ho_phase_s": round(handover_phase(t), 1),
            })
        self.history_out.write_many(rows)
        self.last_counter = end


def _idx(d: Dict[str, Any], k: str, i: int):
    seq = d.get(k) or []
    return seq[i] if i < len(seq) else None


def save_end_of_trial(dish: Dish, out_dir: Path, trial_seconds: int) -> Dict[str, Any]:
    """Save obstruction map, history statistics and location at trial end."""
    result: Dict[str, Any] = {}
    # History statistics over the trial window (dish buffer is ~15 min max)
    try:
        groups = dish.history_stats(max(1, min(trial_seconds, 15 * 60)))
        names = ["general", "ping_drop", "ping_run_length", "ping_latency", "loaded_latency",
                 "usage", "power"]
        stats = {names[i] if i < len(names) else f"group{i}": g for i, g in enumerate(groups)}
        write_json(out_dir / "dish_history_stats.json", stats)
        result["history_stats"] = True
    except Exception as e:  # noqa: BLE001
        log(f"  dish history_stats failed: {e.__class__.__name__}")
    # Location (only if 'Allow access on local network' is enabled in the app)
    try:
        result["location"] = dish.location()
    except Exception:  # noqa: BLE001
        result["location"] = None
    # Obstruction map
    try:
        result["obstruction"] = save_obstruction_map(dish, out_dir)
    except Exception as e:  # noqa: BLE001
        log(f"  obstruction map failed: {e.__class__.__name__}: {e}")
    return result


def save_obstruction_map(dish: Dish, out_dir: Path) -> Dict[str, Any]:
    raw = dish.obstruction_map_raw()
    rows, cols = int(raw.num_rows), int(raw.num_cols)
    snr = list(raw.snr)
    meta: Dict[str, Any] = {"num_rows": rows, "num_cols": cols}
    for f in raw.DESCRIPTOR.fields:
        if f.name in ("snr", "num_rows", "num_cols"):
            continue
        try:
            v = getattr(raw, f.name)
            if f.enum_type is not None:
                v = f.enum_type.values_by_number[v].name
            meta[f.name] = v if isinstance(v, (int, float, str, bool)) else str(v)
        except Exception:  # noqa: BLE001
            pass
    # CSV grid (-1 = no data, 0..1 = signal quality, 1 = clear sky)
    with open(out_dir / "obstruction_map.csv", "w", encoding="utf-8", newline="") as f:
        for r in range(rows):
            f.write(",".join(f"{v:.3f}" for v in snr[r * cols:(r + 1) * cols]) + "\n")
    valid = [v for v in snr if v >= 0]
    clear = [v for v in valid if v >= 1.0]
    meta["valid_cells"] = len(valid)
    meta["clear_cells"] = len(clear)
    meta["dish_open_ratio"] = (len(clear) / len(valid)) if valid else None
    meta["note"] = ("dish_open_ratio = cells with snr>=1 / cells with data. The map fills in "
                    "slowly as satellites pass; a short trial gives a sparse map.")
    write_json(out_dir / "obstruction_map_meta.json", meta)
    _render_map_png(snr, rows, cols, out_dir / "obstruction_map.png")
    return meta


def _render_map_png(snr: List[float], rows: int, cols: int, path: Path) -> None:
    try:
        from PIL import Image
    except ImportError:
        return
    img = Image.new("RGB", (cols, rows), (40, 40, 40))
    px = img.load()
    for r in range(rows):
        for c in range(cols):
            v = snr[r * cols + c]
            if v < 0:
                continue  # no data: dark gray
            if v >= 1.0:
                px[c, r] = (255, 255, 255)  # clear
            else:
                px[c, r] = (220, int(60 + 120 * v), 60)  # obstructed (red-ish)
    img = img.resize((cols * 4, rows * 4), Image.NEAREST)
    img.save(path)
