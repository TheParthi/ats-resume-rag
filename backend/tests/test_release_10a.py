"""Phase 10A release-protection checks."""
import pathlib

from app import main


def test_dev_origins_only_when_not_https(monkeypatch):
    monkeypatch.setenv("ALLOWED_ORIGINS", "https://staging.example.org")
    monkeypatch.setenv("APP_BASE_URL", "https://staging.example.org")
    assert main.cors_origins() == ["https://staging.example.org"]
    monkeypatch.setenv("APP_BASE_URL", "http://localhost:5173")
    assert "http://localhost:5173" in main.cors_origins() and "https://staging.example.org" in main.cors_origins()
    monkeypatch.delenv("APP_BASE_URL")
    assert "http://localhost:5173" in main.cors_origins()


def test_caddy_sends_browser_protections():
    caddy = (pathlib.Path(main.__file__).resolve().parents[2] / "frontend" / "Caddyfile").read_text(encoding="utf-8")
    for h in ("X-Content-Type-Options nosniff", "X-Frame-Options DENY", "Referrer-Policy", "Strict-Transport-Security",
              "Permissions-Policy", "max_size 10MB"):
        assert h in caddy, h


def test_rate_limits_on_in_the_server_compose_file():
    compose = (pathlib.Path(main.__file__).resolve().parents[2] / "docker-compose.yml").read_text(encoding="utf-8")
    assert 'RATE_LIMITS: "1"' in compose


def test_resume_parser_child_runs_with_one_math_thread(monkeypatch):
    """10D: OpenBLAS reserves memory per CPU core; with many cores the child hit MEMORY_LIMIT and every upload failed."""
    import subprocess
    from app import parsing
    seen = {}

    class Done:
        returncode, stdout = 0, b'{"ok": {"text": "x"}}'

    def fake_run(*a, **kw):
        seen.update(kw.get("env") or {})
        return Done()

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(parsing, "_kind", lambda *a: None)
    assert parsing.parse_safely("r.pdf", b"%PDF-1.4") == {"text": "x"}
    assert seen.get("OPENBLAS_NUM_THREADS") == "1" and seen.get("OMP_NUM_THREADS") == "1"
