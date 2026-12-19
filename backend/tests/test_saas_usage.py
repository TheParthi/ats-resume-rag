"""Allowances: enforcement, owner changes, concurrency, retries, isolation, deletion."""
import calendar
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app import llm
from app.main import app
from app.saas import db, entitlements, settings
from app.saas.entitlements import Denied
from tests.saas_helpers import client_for, make_plan, new_user, reset_settings, set_allowance


@pytest.fixture(autouse=True)
def fresh():
    reset_settings()
    yield


def pdf(c, key=None):
    return c.post("/v2/exports/pdf", headers={"Idempotency-Key": key} if key else {})


def remaining(c, feature):
    return next(f for f in c.get("/me/usage").json()["features"] if f["feature"] == feature)


def test_free_limit_is_enforced_and_reports_the_reset():
    set_allowance("free", "export_pdf", 3, "month")
    c = client_for(new_user())
    assert [pdf(c).status_code for _ in range(3)] == [200, 200, 200]
    r = pdf(c)
    assert r.status_code == 402 and r.json()["code"] == "quota_exceeded"
    t = time.gmtime()
    nxt = (t.tm_year + (t.tm_mon == 12), t.tm_mon % 12 + 1)
    assert r.json()["resets_at"] == f"{nxt[0]:04d}-{nxt[1]:02d}-01T00:00:00Z"
    u = remaining(c, "export_pdf")
    assert (u["limit"], u["used"], u["remaining"]) == (3, 3, 0)


@pytest.mark.parametrize("n", [1, 5, 10])
def test_any_admin_chosen_number_works(n):
    set_allowance("free", "export_pdf", n, "week")
    c = client_for(new_user())
    codes = [pdf(c).status_code for _ in range(n + 1)]
    assert codes == [200] * n + [402]


def test_guests_are_asked_to_sign_in():
    set_allowance("guest", "export_pdf", 1, "day")
    g = TestClient(app, client=("203.0.113.9", 5000))
    assert pdf(g).status_code == 200
    r = pdf(g)
    assert r.status_code == 401 and r.json()["code"] == "sign_in_required"


def test_failed_requests_are_not_charged():
    set_allowance("free", "ats_analysis", 1, "month")
    c = client_for(new_user())
    assert c.post("/score", json={"resume_text": ""}).status_code == 400          # refused -> released, not charged
    assert remaining(c, "ats_analysis")["used"] == 0
    assert c.post("/score", json={"resume_text": "Python developer " * 20, "use_llm": False}).status_code == 200
    assert remaining(c, "ats_analysis")["used"] == 1


def test_owner_changes_apply_on_the_next_request():
    set_allowance("free", "export_pdf", 1)
    c = client_for(new_user())
    assert pdf(c).status_code == 200 and pdf(c).status_code == 402
    set_allowance("free", "export_pdf", 3)                       # raised: available at once
    assert pdf(c).status_code == 200
    set_allowance("free", "export_pdf", 1)                       # lowered below use: blocked, nothing taken back
    assert pdf(c).status_code == 402 and remaining(c, "export_pdf")["used"] == 2
    set_allowance("free", "export_pdf", None)                    # unlimited
    assert pdf(c).status_code == 200 and remaining(c, "export_pdf")["remaining"] is None
    set_allowance("free", "export_pdf", 5, enabled=False)        # switched off for this tier
    assert pdf(c).status_code == 403


def test_feature_switch_blocks_everyone_with_the_owners_message():
    feats = settings.get("features")
    settings.put("features", {**feats, "export_pdf": {"enabled": False, "message": "PDF is paused."}}, None)
    r = pdf(client_for(new_user()))
    assert r.status_code == 403 and r.json()["detail"] == "PDF is paused."
    assert TestClient(app).get("/config/public").json()["features"]["export_pdf"]["enabled"] is False


def test_parallel_requests_cannot_exceed_the_limit():
    set_allowance("free", "export_pdf", 3)
    u = new_user()
    clients = [client_for(u) for _ in range(20)]
    barrier = threading.Barrier(20)

    def hit(c):
        barrier.wait()
        return pdf(c).status_code

    with ThreadPoolExecutor(20) as ex:
        codes = list(ex.map(hit, clients))
    assert codes.count(200) == 3 and codes.count(402) == 17
    assert db.scalar("SELECT COUNT(*) FROM usage_events WHERE user_id=? AND status='committed'", (u["id"],)) == 3


def test_parallel_reservations_directly_in_the_ledger():
    set_allowance("free", "optimization", 5)
    ident = entitlements.for_user(new_user())
    ok, refused = [], []

    def one(i):
        try:
            ok.append(entitlements.reserve(ident, "optimization", f"key-{i:04d}-abc", "h"))
        except Denied:
            refused.append(i)

    with ThreadPoolExecutor(32) as ex:
        list(ex.map(one, range(100)))
    assert len(ok) == 5 and len(refused) == 95


def test_a_retry_with_the_same_key_is_not_charged_twice_and_not_run_again():
    set_allowance("free", "export_pdf", 2)
    c = client_for(new_user())
    assert pdf(c, "retry-key-0001").status_code == 200
    for _ in range(3):
        r = pdf(c, "retry-key-0001")                                # a retry after success: not run, not charged
        assert r.status_code == 409 and r.json()["code"] == "already_processed"
    assert remaining(c, "export_pdf")["used"] == 1


def test_a_replayed_key_never_runs_paid_ai_work_again(monkeypatch):
    """Phase 3 security review F2: replays used to re-execute the endpoint, so one paid use bought four runs."""
    from app import main as main_mod
    runs = []
    monkeypatch.setattr(main_mod, "score_resume", lambda *a, **k: runs.append(1) or {"summary": {}, "categories": []})
    set_allowance("free", "ats_analysis", 1)
    c = client_for(new_user())
    h = {"Idempotency-Key": "ai-replay-0001"}
    body = {"resume_text": "Python developer " * 20, "use_llm": True}
    codes = [c.post("/score", json=body, headers=h).status_code for _ in range(4)]
    assert codes == [200, 409, 409, 409] and len(runs) == 1


def test_a_failed_attempt_can_be_retried_with_the_same_key(monkeypatch):
    from app import main as main_mod
    set_allowance("free", "ats_analysis", 1)
    c = client_for(new_user())
    h = {"Idempotency-Key": "retry-after-fail-01"}
    body = {"resume_text": "Python developer " * 20, "use_llm": False}
    real = main_mod.score_resume
    monkeypatch.setattr(main_mod, "score_resume", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("down")))
    assert c.post("/score", json=body, headers=h).status_code == 500
    monkeypatch.setattr(main_mod, "score_resume", real)
    assert c.post("/score", json=body, headers=h).status_code == 200


def test_same_key_with_a_different_body_is_refused():
    set_allowance("free", "ats_analysis", 5)
    c = client_for(new_user())
    h = {"Idempotency-Key": "same-key-0002"}
    assert c.post("/score", json={"resume_text": "Python developer " * 20, "use_llm": False}, headers=h).status_code == 200
    r = c.post("/score", json={"resume_text": "Java developer " * 20, "use_llm": False}, headers=h)
    assert r.status_code == 422 and r.json()["code"] == "idempotency_conflict"


def test_a_duplicate_while_the_first_is_running_is_refused():
    set_allowance("free", "optimization", 5)
    ident = entitlements.for_user(new_user())
    entitlements.reserve(ident, "optimization", "dup-key-0003", "h")
    with pytest.raises(Denied) as e:
        entitlements.reserve(ident, "optimization", "dup-key-0003", "h")
    assert e.value.status == 409 and e.value.code == "in_progress"


def test_users_are_counted_separately():
    set_allowance("free", "export_pdf", 1)
    a, b = client_for(new_user()), client_for(new_user())
    assert pdf(a).status_code == 200 and pdf(a).status_code == 402
    assert pdf(b).status_code == 200
    assert remaining(b, "export_pdf")["used"] == 1


def test_signed_in_users_and_guests_on_the_same_ip_are_separate():
    set_allowance("free", "export_pdf", 1)
    set_allowance("guest", "export_pdf", 1, "day")
    g = TestClient(app)
    assert pdf(g).status_code == 200
    assert pdf(client_for(new_user())).status_code == 200


def test_deleting_the_account_does_not_reset_the_free_allowance():
    set_allowance("free", "export_pdf", 2)
    u = new_user()
    c = client_for(u)
    assert pdf(c).status_code == 200 and pdf(c).status_code == 200
    assert c.post("/me/delete", json={"confirm": "DELETE MY ACCOUNT"}).status_code == 200
    row = db.one("SELECT * FROM users WHERE id=?", (u["id"],))
    assert row["status"] == "deleted" and row["email"] is None and row["google_sub"] is None
    again = new_user(sub=u["google_sub"])                         # signs up again with the same Google account
    assert again["id"] != u["id"]
    assert pdf(client_for(again)).status_code == 402


def test_delete_needs_the_exact_confirmation():
    c = client_for(new_user())
    assert c.post("/me/delete", json={"confirm": "yes"}).status_code == 422


def test_paid_plan_allowance_is_separate_and_bounded_by_the_term():
    set_allowance("free", "export_pdf", 1)
    plan = make_plan(allowances={"export_pdf": {"enabled": True, "limit": 2, "period": "term", "custom_days": None}})
    u = new_user()
    c = client_for(u)
    assert pdf(c).status_code == 200 and pdf(c).status_code == 402
    now = time.time()
    with db.tx() as cx:
        cx.execute("INSERT INTO subscriptions (user_id, plan_id, status, starts_at, ends_at, created_at) VALUES (?,?,'active',?,?,?)",
                   (u["id"], plan["id"], now - 1, now + 30 * 86400, now))
    assert [pdf(c).status_code for _ in range(3)] == [200, 200, 402]
    info = remaining(c, "export_pdf")
    assert info["source"] == plan["name"] and info["limit"] == 2
    usage = c.get("/me/usage").json()
    assert usage["plan"]["code"] == plan["code"]
    # features the plan doesn't list keep the free allowance
    assert remaining(c, "cover_letter")["source"] == "Free"


def test_periods():
    t = calendar.timegm((2026, 12, 31, 23, 0, 0))                  # Thursday
    assert entitlements.window("day", None, t, 0) == (calendar.timegm((2026, 12, 31, 0, 0, 0)), calendar.timegm((2027, 1, 1, 0, 0, 0)))
    assert entitlements.window("month", None, t, 0)[1] == calendar.timegm((2027, 1, 1, 0, 0, 0))
    assert entitlements.window("week", None, t, 0)[0] == calendar.timegm((2026, 12, 28, 0, 0, 0))   # Monday
    assert entitlements.window("lifetime", None, t, 0) == (0.0, None)
    anchor = t - 10 * 86400
    assert entitlements.window("custom", 7, t, anchor) == (anchor + 7 * 86400, anchor + 14 * 86400)


def test_custom_period_validation():
    with pytest.raises(ValueError):
        set_allowance("free", "export_pdf", 3, "custom")             # custom needs custom_days
    with pytest.raises(ValueError):
        set_allowance("free", "export_pdf", 3, "term")               # term is only for paid plans
    with pytest.raises(ValueError):
        set_allowance("free", "export_pdf", -1)


def test_owner_can_give_uses_back():
    set_allowance("free", "export_pdf", 1)
    u = new_user()
    c = client_for(u)
    assert pdf(c).status_code == 200 and pdf(c).status_code == 402
    assert entitlements.waive(entitlements.for_user(u), "export_pdf") == 1
    assert pdf(c).status_code == 200


def test_a_failed_optimisation_gives_the_use_back(monkeypatch):
    from app import optimize
    set_allowance("free", "optimization", 1)
    monkeypatch.setattr(optimize, "run", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    u = new_user()
    c = client_for(u)
    from tests.test_api_v2 import doc as doc_for  # a real resume document
    r = c.post("/v2/optimizations", json={"resume": doc_for(), "use_ai": False})
    assert r.status_code == 200
    for _ in range(50):
        if c.get(f"/v2/optimizations/{r.json()['id']}").json()["state"] != "running":
            break
        time.sleep(0.05)
    time.sleep(0.1)
    assert remaining(c, "optimization")["used"] == 0


def test_maintenance_mode_blocks_features_but_not_sign_in_or_the_owner(monkeypatch):
    owner = new_user()
    monkeypatch.setenv("OWNER_GOOGLE_SUB", owner["google_sub"])
    settings.put("maintenance", {"enabled": True, "message": "Back soon."}, None)
    r = pdf(client_for(new_user()))
    assert r.status_code == 503 and r.json()["detail"] == "Back soon."
    assert TestClient(app).get("/health").status_code == 200
    assert TestClient(app).get("/config/public").json()["maintenance"]["enabled"] is True
    assert pdf(client_for(owner)).status_code == 200


def test_ai_switch_and_provider_override_reach_the_ai_layer():
    settings.put("ai", {**settings.get("ai"), "enabled": False}, None)
    with pytest.raises(llm.LLMError):
        llm.ask_llm("hello")
    settings.put("ai", {**settings.get("ai"), "enabled": True, "primary": "gemini", "groq_model": "custom-model"}, None)
    assert llm.overrides["primary"] == "gemini" and llm.model_name("groq") == "custom-model"


def test_rate_limit_settings_reach_the_limiter():
    from app import limits
    rl = settings.get("rate_limits")
    settings.put("rate_limits", {**rl, "ai": {"per_visitor_10min": 2, "site_per_day": 5}}, None)
    assert limits.shared.limits["ai"] == (2, 5)
