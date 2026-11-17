"""Application-level tests: OpenAI vision round-trip (optional) and the Ookla
Speedtest CLI (optional)."""
from __future__ import annotations

import base64
import io
import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, Optional

import requests

from .common import TOOLS_DIR


# --------------------------------------------------------------- test image
def prepare_vision_image(src: Optional[Path], max_px: int, quality: int) -> bytes:
    """Resize a photo the way a phone app would before sending it to the API.
    If no photo is available, synthesise a textured 'scene' image."""
    from PIL import Image, ImageDraw, ImageFilter

    if src is not None:
        img = Image.open(src)
        img = img.convert("RGB")
    else:
        import random
        rnd = random.Random(42)
        img = Image.new("RGB", (1600, 1200), (120, 140, 160))
        d = ImageDraw.Draw(img)
        for _ in range(400):
            x, y = rnd.randint(0, 1600), rnd.randint(0, 1200)
            w, h = rnd.randint(10, 200), rnd.randint(10, 200)
            c = tuple(rnd.randint(40, 220) for _ in range(3))
            d.rectangle([x, y, x + w, y + h], fill=c)
        img = img.filter(ImageFilter.GaussianBlur(1))
    img.thumbnail((max_px, max_px))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    return buf.getvalue()


# ------------------------------------------------------------- OpenAI vision
def openai_vision(cfg: Dict[str, Any], jpeg: bytes, test_id: str) -> Dict[str, Any]:
    """Send one photo + prompt to the Chat Completions API with streaming and
    time: request upload, time to first token (TTFT) and total time."""
    key = os.environ.get("OPENAI_API_KEY")
    res: Dict[str, Any] = {"test_id": test_id, "kind": "openai_vision", "model": cfg.get("model"),
                           "size_bytes": len(jpeg), "start_unix": time.time(), "success": False}
    if not key:
        res["error"] = "OPENAI_API_KEY not set"
        return res
    body = {
        "model": cfg["model"],
        "stream": True,
        "stream_options": {"include_usage": True},
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": cfg["prompt"]},
            {"type": "image_url", "image_url": {
                "url": "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()}},
        ]}],
    }
    payload = json.dumps(body).encode()
    res["request_bytes"] = len(payload)
    t0 = time.time()
    t_headers = t_first = None
    text = []
    usage = None
    try:
        with requests.post(f"{cfg['base_url'].rstrip('/')}/chat/completions", data=payload,
                           headers={"Authorization": f"Bearer {key}",
                                    "Content-Type": "application/json"},
                           stream=True, timeout=(15, cfg.get("timeout_s", 90))) as r:
            t_headers = time.time()
            if r.status_code != 200:
                res["error"] = f"HTTP {r.status_code}: {r.text[:200]}"
                return res
            for line in r.iter_lines(decode_unicode=True):
                if not line or not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    ev = json.loads(data)
                except ValueError:
                    continue
                if ev.get("usage"):
                    usage = ev["usage"]
                for ch in ev.get("choices") or []:
                    delta = (ch.get("delta") or {}).get("content")
                    if delta:
                        if t_first is None:
                            t_first = time.time()
                        text.append(delta)
        t_end = time.time()
        res.update({
            "success": bool(text),
            "headers_ms": round((t_headers - t0) * 1000, 1) if t_headers else None,
            "ttft_ms": round((t_first - t0) * 1000, 1) if t_first else None,
            "duration_s": round(t_end - t0, 3),
            "output_chars": len("".join(text)),
            "output_text": "".join(text)[:300],
            "prompt_tokens": (usage or {}).get("prompt_tokens"),
            "completion_tokens": (usage or {}).get("completion_tokens"),
        })
    except Exception as e:  # noqa: BLE001
        res["error"] = f"{e.__class__.__name__}: {str(e)[:150]}"
        res["duration_s"] = round(time.time() - t0, 3)
    return res


# ------------------------------------------------------------------- Ookla
def find_speedtest() -> Optional[str]:
    for name in ("speedtest.exe", "speedtest"):
        p = TOOLS_DIR / name
        if p.exists():
            return str(p)
    return shutil.which("speedtest")


def ookla(test_id: str, timeout_s: int = 150) -> Dict[str, Any]:
    exe = find_speedtest()
    res: Dict[str, Any] = {"test_id": test_id, "kind": "ookla", "start_unix": time.time(),
                           "success": False}
    if not exe:
        res["error"] = "speedtest CLI not found"
        return res
    t0 = time.time()
    try:
        p = subprocess.run([exe, "--format=json", "--accept-license", "--accept-gdpr"],
                           capture_output=True, text=True, timeout=timeout_s)
        line = next((l for l in p.stdout.splitlines() if l.strip().startswith("{")
                     and '"type":"result"' in l.replace(" ", "")), None)
        if line is None:
            res["error"] = (p.stderr or p.stdout)[:200]
            return res
        j = json.loads(line)
        res.update({
            "success": True,
            "duration_s": round(time.time() - t0, 1),
            "download_mbps": round(j["download"]["bandwidth"] * 8 / 1e6, 3),
            "upload_mbps": round(j["upload"]["bandwidth"] * 8 / 1e6, 3),
            "ping_ms": j.get("ping", {}).get("latency"),
            "jitter_ms": j.get("ping", {}).get("jitter"),
            "download_latency_iqm_ms": (j["download"].get("latency") or {}).get("iqm"),
            "upload_latency_iqm_ms": (j["upload"].get("latency") or {}).get("iqm"),
            "packet_loss_pct": j.get("packetLoss"),
            "isp": j.get("isp"),
            "server": f"{j.get('server', {}).get('name')} ({j.get('server', {}).get('location')})",
            "result_url": (j.get("result") or {}).get("url"),
        })
    except Exception as e:  # noqa: BLE001
        res["error"] = f"{e.__class__.__name__}: {str(e)[:150]}"
    return res
