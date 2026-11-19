"""Cache local das latências medidas por modelo (arquivo model_stats.json)."""

from __future__ import annotations

import json
import time
from pathlib import Path

from .config import DATA_DIR

STATS_PATH: Path = DATA_DIR / "model_stats.json"


def load_stats() -> dict[str, dict]:
    if not STATS_PATH.exists():
        return {}
    try:
        data = json.loads(STATS_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(k): v for k, v in data.items() if isinstance(v, dict)}


def save_stats(stats: dict[str, dict]) -> None:
    payload = json.dumps(stats, indent=2, ensure_ascii=False)
    tmp = STATS_PATH.with_suffix(".json.tmp")
    try:
        tmp.write_text(payload, encoding="utf-8")
        tmp.replace(STATS_PATH)
    except OSError:
        try:
            STATS_PATH.write_text(payload, encoding="utf-8")
        except OSError:
            pass


def latencies() -> dict[str, float]:
    result: dict[str, float] = {}
    for model, info in load_stats().items():
        value = info.get("latency_ms")
        if isinstance(value, (int, float)) and value > 0:
            result[model] = float(value)
    return result


def set_latencies(measured: dict[str, float]) -> None:
    if not measured:
        return
    stats = load_stats()
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S")
    for model, ms in measured.items():
        stats[model] = {"latency_ms": round(float(ms), 1), "measured_at": stamp}
    save_stats(stats)


def last_measured_at() -> str | None:
    stamps = [
        str(info.get("measured_at"))
        for info in load_stats().values()
        if info.get("measured_at")
    ]
    return max(stamps) if stamps else None
