"""
Counters for the admin panel: requests, AI calls and tokens, failures, quota refusals, daily activity.
Kept in memory and written to the database every 30 seconds (one small write instead of one per
request). A crash loses at most the last 30 seconds of counters, never money or usage (those are written
immediately by entitlements.py and billing.py). Recent request latencies are kept in memory only
("since the last restart").
"""
from __future__ import annotations

import collections
import os
import logging
import threading
import time

from . import db

log = logging.getLogger("uvicorn.error")
_lock = threading.Lock()
_counts: dict[tuple[str, str, str], list] = {}
_active: set[tuple[str, int]] = set()
_written_active: set[tuple[str, int]] = set()
_latency: dict[str, collections.deque] = collections.defaultdict(lambda: collections.deque(maxlen=500))
STARTED = time.time()
_thread: threading.Thread | None = None
_stop = threading.Event()


def day(ts: float | None = None) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(time.time() if ts is None else ts))


def incr(name: str, dim: str = "", count: int = 1, total: float = 0.0) -> None:
    key = (day(), name, dim[:120])
    with _lock:
        v = _counts.setdefault(key, [0, 0.0])
        v[0] += count
        v[1] += total


def latency(group: str, ms: float) -> None:
    with _lock:
        _latency[group].append(ms)


def active(user_id: int) -> None:
    key = (day(), user_id)
    with _lock:
        if key not in _written_active:
            _active.add(key)


def latency_summary() -> dict:
    with _lock:
        data = {g: sorted(q) for g, q in _latency.items()}
    out = {}
    for g, xs in data.items():
        if xs:
            out[g] = {"n": len(xs), "p50_ms": round(xs[len(xs) // 2]), "p95_ms": round(xs[min(len(xs) - 1, int(len(xs) * 0.95))]),
                      "max_ms": round(xs[-1])}
    return out


def flush() -> None:
    with _lock:
        counts, act = dict(_counts), set(_active)
        _counts.clear()
        _active.clear()
        _written_active.update(act)
        if len(_written_active) > 50_000:
            today = day()
            _written_active.intersection_update({k for k in _written_active if k[0] == today})
    if not counts and not act:
        return
    try:
        with db.tx() as c:
            c.executemany("INSERT INTO metrics (day, name, dim, count, total) VALUES (?,?,?,?,?) "
                          "ON CONFLICT(day, name, dim) DO UPDATE SET count = count + excluded.count, total = total + excluded.total",
                          [(d, n, dim, v[0], v[1]) for (d, n, dim), v in counts.items()])
            c.executemany("INSERT OR IGNORE INTO activity (day, user_id) VALUES (?,?)", list(act))
    except Exception as exc:  # noqa: BLE001 - counters must never break the site
        log.warning("metrics flush failed: %s", type(exc).__name__)
        with _lock:
            for k, v in counts.items():
                cur = _counts.setdefault(k, [0, 0.0])
                cur[0] += v[0]
                cur[1] += v[1]
            _active.update(act)
            _written_active.difference_update(act)


def _loop() -> None:
    from . import entitlements, events
    last_prune = 0.0
    while not _stop.wait(30):
        flush()
        try:
            events.sweep_expired()
        except Exception as exc:  # noqa: BLE001
            log.warning("expiry sweep failed: %s", type(exc).__name__)
        if os.environ.get("LANDED_RETENTION_AUTO", "1") != "0":
            try:
                from . import retention
                if retention.due():
                    retention.sweep()
            except Exception as exc:  # noqa: BLE001
                log.warning("retention scheduling failed: %s", type(exc).__name__)
        if os.environ.get("LANDED_INTEL_AUTO", os.environ.get("LANDED_RETENTION_AUTO", "1")) != "0":
            try:
                from . import intel                       # Phase 9: weekly in-app summary + action list refresh
                if intel.digest_due():
                    intel.run_digests()
            except Exception as exc:  # noqa: BLE001
                log.warning("intel scheduling failed: %s", type(exc).__name__)
        if time.time() - last_prune > 3600:
            last_prune = time.time()
            try:
                entitlements.prune()
            except Exception as exc:  # noqa: BLE001
                log.warning("prune failed: %s", type(exc).__name__)


def start() -> None:
    global _thread
    if _thread is None:
        _stop.clear()
        _thread = threading.Thread(target=_loop, daemon=True, name="metrics")
        _thread.start()


def stop() -> None:
    global _thread
    _stop.set()
    flush()
    _thread = None
