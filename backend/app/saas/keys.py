"""
The server's own secret, used only for keyed hashes (identities, IP addresses, request fingerprints).
APP_SECRET in .env wins; otherwise one is created once in backend/data/app_secret.key (git-ignored,
inside the server's data volume). It never leaves the server.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import threading

from . import db

_secret: bytes | None = None
_lock = threading.Lock()


def secret() -> bytes:
    global _secret
    if _secret is None:
        with _lock:
            if _secret is None:
                env = os.environ.get("APP_SECRET", "").strip()
                if env:
                    _secret = env.encode()
                else:
                    f = db.DATA_DIR / "app_secret.key"
                    if not f.exists():
                        f.parent.mkdir(parents=True, exist_ok=True)
                        f.write_text(secrets.token_urlsafe(48))
                        try:
                            os.chmod(f, 0o600)
                        except OSError:
                            pass
                    _secret = f.read_text().strip().encode()
    return _secret


def keyed(kind: str, value: str) -> str:
    """Stable, non-reversible id for a value (same input -> same output on this server only)."""
    return hmac.new(secret(), f"{kind}:{value}".encode(), hashlib.sha256).hexdigest()[:40]


def token_hash(token: str) -> str:
    """Sessions and OAuth states are stored as hashes: a copy of the database cannot be used to sign in."""
    return hashlib.sha256(token.encode()).hexdigest()


def same(a: str | None, b: str | None) -> bool:
    return bool(a) and bool(b) and hmac.compare_digest(str(a), str(b))
