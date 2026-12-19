"""
Test setup shared by every test file.

- The accounts/usage database is a throw-away file per test run (never backend/data/landed.db).
- The older feature tests call endpoints many times as a guest, so for them guests get unlimited use.
  The SaaS tests (test_saas_*.py) set the allowances they test explicitly.
"""
import os
import tempfile

_tmp = tempfile.mkdtemp(prefix="landed-test-")
os.environ["LANDED_DB"] = os.path.join(_tmp, "landed.db")
os.environ.setdefault("APP_SECRET", "test-secret-not-used-anywhere-else")
os.environ.setdefault("COMPANY_INDEX", "0")
os.environ.setdefault("LANDED_RETENTION_AUTO", "0")   # retention tests call sweep() themselves

import pytest  # noqa: E402

from app.saas import db, settings  # noqa: E402


def unlimited_guests() -> None:
    tiers = settings.get("tiers")
    open_all = {f: {"enabled": True, "limit": None, "period": "day", "custom_days": None} for f in settings.FEATURES}
    settings.put("tiers", {"guest": open_all, "free": tiers["free"]}, None)


@pytest.fixture(autouse=True)
def _guests_unlimited_for_feature_tests(request):
    if "test_saas" not in request.node.module.__name__:
        unlimited_guests()
    yield
