"""On/off switches for new behaviour, read from .env (FEATURE_<NAME>=0 or 1). All on by default."""
import os

DEFAULTS = {"v2_api": True}


def enabled(name: str) -> bool:
    raw = os.environ.get(f"FEATURE_{name.upper()}")
    return DEFAULTS.get(name, False) if raw is None else raw.strip() not in ("0", "false", "off", "")


def all_features() -> dict:
    return {k: enabled(k) for k in DEFAULTS}
