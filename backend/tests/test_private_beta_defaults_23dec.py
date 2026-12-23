"""23 Dec 2026: LANDED_PRIVATE_BETA=1 makes a fresh database start closed (sign-ups and Apollo off)."""
from app.saas import settings


def test_defaults_stay_open_without_the_variable(monkeypatch):
    monkeypatch.delenv("LANDED_PRIVATE_BETA", raising=False)
    assert settings.AuthConfig().allow_signups is True
    assert settings.ContactIntelConfig().apollo_enabled is True


def test_private_beta_starts_closed(monkeypatch):
    monkeypatch.setenv("LANDED_PRIVATE_BETA", "1")
    assert settings.AuthConfig().allow_signups is False
    assert settings.ContactIntelConfig().apollo_enabled is False


def test_a_saved_admin_choice_still_wins(monkeypatch):
    monkeypatch.setenv("LANDED_PRIVATE_BETA", "1")
    assert settings.AuthConfig(allow_signups=True).allow_signups is True
