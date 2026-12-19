"""Append-only log of admin and security events (the database refuses UPDATE and DELETE on this table)."""
from __future__ import annotations

import json
import time

from . import db, keys


def record(action: str, actor: int | None = None, target: str | None = None, details: dict | None = None,
           ip: str | None = None, c=None) -> None:
    row = (time.time(), actor, action, target, json.dumps(details or {}, default=str)[:8000],
           keys.keyed("ip", ip) if ip else None)
    sql = "INSERT INTO audit_log (at, actor_user_id, action, target, details, ip_hash) VALUES (?,?,?,?,?,?)"
    if c is not None:
        c.execute(sql, row)
    else:
        with db.tx() as cx:
            cx.execute(sql, row)


def diff(before: dict, after: dict, prefix: str = "") -> dict:
    """Only what changed, as {path: [old, new]}."""
    out = {}
    for k in set(before) | set(after):
        a, b = before.get(k), after.get(k)
        if isinstance(a, dict) and isinstance(b, dict):
            out.update(diff(a, b, f"{prefix}{k}."))
        elif a != b:
            out[f"{prefix}{k}"] = [a, b]
    return out
