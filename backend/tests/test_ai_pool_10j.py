"""10J: admin-managed AI key pool. Every provider answer is faked; no real AI call is made."""
import json
import threading
import time

import pytest

from app import llm
from app.saas import ai_pool, db, settings
from tests.saas_helpers import client_for, new_user, reset_settings

GK1, GK2, GM1, OA1 = "gsk_TESTkeyNumberOne000000001", "gsk_TESTkeyNumberTwo000000002", "AIzaTESTgeminiKey0000000003", "sk-TESTopenaiKey00000000004"


class R:
    def __init__(self, status, body=None, headers=None):
        self.status_code, self._b, self.headers = status, body or {}, headers or {}
        self.text = json.dumps(self._b)

    def json(self):
        return self._b


def ok_chat(text="hello", tin=11, tout=7):
    return R(200, {"choices": [{"message": {"content": text}}], "usage": {"prompt_tokens": tin, "completion_tokens": tout}})


def ok_gemini(text="hi"):
    return R(200, {"candidates": [{"content": {"parts": [{"text": text}]}}],
                   "usageMetadata": {"promptTokenCount": 5, "candidatesTokenCount": 3}})


class Fake:
    """Routes by the key in the request. `plan[key]` = list of responses (last one repeats)."""

    def __init__(self, plan):
        self.plan, self.calls = plan, []
        self.lock = threading.Lock()

    def post(self, url, headers=None, json=None, params=None, timeout=None):
        key = (headers or {}).get("Authorization", "").removeprefix("Bearer ") or (headers or {}).get("x-goog-api-key")
        with self.lock:
            self.calls.append({"url": url, "key": key, "model": (json or {}).get("model"), "params": params})
            seq = self.plan[key]
            return seq.pop(0) if len(seq) > 1 else seq[0]


@pytest.fixture
def pool(monkeypatch):
    reset_settings()
    with db.tx() as c:
        c.execute("DELETE FROM ai_usage")
        c.execute("DELETE FROM ai_keys")
    settings.put("ai_pool", {**settings.get("ai_pool"), "backoff_seconds": 0}, None)
    monkeypatch.setitem(llm.overrides, "enabled", True)
    ai_pool.install()
    yield
    with db.tx() as c:
        c.execute("DELETE FROM ai_usage")
        c.execute("DELETE FROM ai_keys")


def fake(monkeypatch, plan):
    f = Fake(plan)
    monkeypatch.setattr(llm.requests, "post", f.post)
    return f


def test_empty_pool_keeps_the_env_behaviour(pool, monkeypatch):
    assert ai_pool.pool.active() is False
    monkeypatch.setattr(llm, "_ask_groq", lambda *a: "from env path")
    assert llm.ask_llm("x") == "from env path"


def test_uses_a_key_and_records_measured_usage_without_text(pool, monkeypatch):
    kid = ai_pool.add_key("groq", "Groq Account 1", GK1)
    f = fake(monkeypatch, {GK1: [ok_chat("answer", 11, 7)]})
    assert llm.ask_llm("SECRET RESUME TEXT", system="sys") == "answer"
    u = db.one("SELECT * FROM ai_usage")
    assert (u["key_id"], u["state"], u["tokens_in"], u["tokens_out"], u["measured"]) == (kid, "ok", 11, 7, 1)
    assert "SECRET" not in json.dumps(dict(u)) and f.calls[0]["model"] == "openai/gpt-oss-120b"
    assert f.calls[0]["params"] is None                      # key never in a URL


def test_rate_limited_key_fails_over_to_the_next_and_cools_down(pool, monkeypatch):
    k1 = ai_pool.add_key("groq", "G1", GK1, priority=1)
    k2 = ai_pool.add_key("groq", "G2", GK2, priority=2)
    f = fake(monkeypatch, {GK1: [R(429, {"error": {"message": "slow down"}}, {"Retry-After": "120"})], GK2: [ok_chat("two")]})
    assert llm.ask_llm("q") == "two"
    k = db.one("SELECT * FROM ai_keys WHERE id = ?", (k1,))
    assert k["cooldown_until"] > time.time() + 100 and k["last_error"] == "rate_limited"
    assert db.scalar("SELECT fallback FROM ai_usage WHERE key_id = ? AND state = 'ok'", (k2,)) == 1
    llm.ask_llm("again")                                    # the cooling key is not picked again
    assert [c["key"] for c in f.calls] == [GK1, GK2, GK2]


def test_invalid_key_is_marked_and_never_retried(pool, monkeypatch):
    k1 = ai_pool.add_key("groq", "G1", GK1, priority=1)
    ai_pool.add_key("groq", "G2", GK2, priority=2)
    f = fake(monkeypatch, {GK1: [R(401, {"error": {"message": "Invalid API Key"}})], GK2: [ok_chat()]})
    llm.ask_llm("a")
    llm.ask_llm("b")
    assert db.scalar("SELECT status FROM ai_keys WHERE id = ?", (k1,)) == "invalid"
    assert [c["key"] for c in f.calls].count(GK1) == 1


def test_disabled_and_exhausted_keys_are_skipped(pool, monkeypatch):
    k1 = ai_pool.add_key("groq", "G1", GK1, priority=1)
    ai_pool.add_key("groq", "G2", GK2, priority=2, daily_requests=1)
    ai_pool.update_key(k1, {"status": "disabled"})
    f = fake(monkeypatch, {GK1: [ok_chat()], GK2: [ok_chat()]})
    llm.ask_llm("one")
    with pytest.raises(llm.LLMError, match="No AI key is available"):
        llm.ask_llm("two")                                  # G2's daily limit (1) is used, G1 is off
    assert [c["key"] for c in f.calls] == [GK2]


def test_falls_back_to_another_provider_then_stops(pool, monkeypatch):
    ai_pool.add_key("groq", "G1", GK1)
    ai_pool.add_key("gemini", "Gem1", GM1)
    f = fake(monkeypatch, {GK1: [R(503, {})], GM1: [ok_gemini("from gemini")]})
    assert llm.ask_llm("q") == "from gemini"
    assert f.calls[1]["url"].endswith(":generateContent") and f.calls[1]["key"] == GM1
    assert "gemini/gemini-2.5-flash (fallback)" in llm.used_models()


def test_attempts_are_bounded_when_everything_fails(pool, monkeypatch):
    for i in range(8):
        ai_pool.add_key("groq", f"G{i}", f"gsk_TESTkeyBounded00000000{i:02d}")
    settings.put("ai_pool", {**settings.get("ai_pool"), "max_attempts": 3, "backoff_seconds": 0}, None)
    f = fake(monkeypatch, {f"gsk_TESTkeyBounded00000000{i:02d}": [R(500, {})] for i in range(8)})
    with pytest.raises(llm.LLMError, match="busy or unavailable"):
        llm.ask_llm("q")
    assert len(f.calls) == 3


def test_openai_is_never_used_unless_paid_ai_is_configured(pool, monkeypatch):
    ai_pool.add_key("openai", "OpenAI API 1", OA1)
    f = fake(monkeypatch, {OA1: [ok_chat()]})
    with pytest.raises(llm.LLMError):
        llm.ask_llm("q")
    assert f.calls == []
    conf = settings.get("ai_pool")
    conf["paid_allowed"] = True
    conf["providers"]["openai"].update(enabled=True, model="gpt-test", monthly_budget=1.0,
                                       price_input_per_million=1.0, price_output_per_million=2.0)
    settings.put("ai_pool", conf, None)
    assert llm.ask_llm("q") == "hello" and f.calls[0]["url"] == "https://api.openai.com/v1/chat/completions"
    cost = db.scalar("SELECT est_cost FROM ai_usage WHERE provider = 'openai'")
    assert cost == pytest.approx((11 * 1.0 + 7 * 2.0) / 1e6)


def test_openai_budget_cap_blocks_further_calls(pool, monkeypatch):
    ai_pool.add_key("openai", "OpenAI API 1", OA1)
    conf = settings.get("ai_pool")
    conf["paid_allowed"] = True
    conf["providers"]["openai"].update(enabled=True, model="gpt-test", monthly_budget=0.00002,
                                       price_input_per_million=1.0, price_output_per_million=1.0)
    settings.put("ai_pool", conf, None)
    fake(monkeypatch, {OA1: [ok_chat("x", 10, 10)]})
    llm.ask_llm("first")                                   # spends ~0.00002
    with pytest.raises(llm.LLMError):
        llm.ask_llm("second")


def test_concurrent_requests_cannot_pass_a_key_limit(pool, monkeypatch):
    ai_pool.add_key("groq", "G1", GK1, monthly_requests=3)
    f = Fake({GK1: [ok_chat()]})

    def slow(*a, **k):
        time.sleep(0.05)
        return f.post(*a, **k)
    monkeypatch.setattr(llm.requests, "post", slow)
    out = []

    def run():
        try:
            out.append(llm.ask_llm("q"))
        except llm.LLMError:
            out.append("refused")
    ts = [threading.Thread(target=run) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert out.count("hello") == 3 and out.count("refused") == 5 and len(f.calls) == 3


def test_monthly_limit_resets_next_month(pool, monkeypatch):
    kid = ai_pool.add_key("groq", "G1", GK1, monthly_requests=1)
    fake(monkeypatch, {GK1: [ok_chat()]})
    llm.ask_llm("q")
    with pytest.raises(llm.LLMError):
        llm.ask_llm("q")
    with db.tx() as c:
        c.execute("UPDATE ai_usage SET created_at = ? WHERE key_id = ?", (ai_pool._month_start() - 3600, kid))
    assert llm.ask_llm("q") == "hello"


def test_selection_policies(pool, monkeypatch):
    ai_pool.add_key("groq", "A", GK1, priority=1)
    ai_pool.add_key("groq", "B", GK2, priority=2)
    f = fake(monkeypatch, {GK1: [ok_chat()], GK2: [ok_chat()]})
    for _ in range(3):
        llm.ask_llm("q")
    assert [c["key"] for c in f.calls] == [GK1] * 3          # priority
    settings.put("ai_pool", {**settings.get("ai_pool"), "selection": "least_used"}, None)
    llm.ask_llm("q")
    assert f.calls[-1]["key"] == GK2                         # B has fewer requests this month
    settings.put("ai_pool", {**settings.get("ai_pool"), "selection": "round_robin"}, None)
    keys = []
    for _ in range(4):
        llm.ask_llm("q")
        keys.append(f.calls[-1]["key"])
    assert set(keys) == {GK1, GK2}


def test_feature_route_and_user_limit(pool, monkeypatch):
    ai_pool.add_key("groq", "G1", GK1)
    ai_pool.add_key("gemini", "Gem", GM1)
    conf = settings.get("ai_pool")
    conf["feature_routes"] = {"cover_letter": {"provider": "gemini", "model": "gemini-x"}}
    conf["user_daily_requests"] = 1
    settings.put("ai_pool", conf, None)
    f = fake(monkeypatch, {GK1: [ok_chat()], GM1: [ok_gemini()]})
    tok = llm.call_context.set({"feature": "cover_letter", "user_id": 77, "owner": False})
    try:
        llm.ask_llm("q")
        assert "gemini-x:generateContent" in f.calls[0]["url"]
        with pytest.raises(llm.LLMError, match="today's AI limit"):
            llm.ask_llm("q")
    finally:
        llm.call_context.reset(tok)


def test_admin_api_is_owner_only_and_never_returns_the_secret(pool, monkeypatch):
    o = new_user()
    monkeypatch.setenv("OWNER_GOOGLE_SUB", o["google_sub"])
    admin = client_for(o, admin=True)
    r = admin.post("/admin/ai/keys", json={"provider": "groq", "label": "Groq Account 1", "secret": GK1})
    assert r.status_code == 200, r.text
    kid = r.json()["key"]["id"]
    body = admin.get("/admin/ai").text + admin.get("/admin/ai/usage").text + r.text
    assert GK1 not in body and GK1[:-4] not in body and "••••0001" in body
    assert admin.patch(f"/admin/ai/keys/{kid}", json={"status": "disabled"}).json()["key"]["status"] == "disabled"
    assert admin.patch(f"/admin/ai/keys/{kid}", json={"secret": GK2}).json()["key"]["masked"] == "••••0002"
    stored = db.one("SELECT secret_enc FROM ai_keys WHERE id = ?", (kid,))["secret_enc"]
    assert GK2 not in stored and ai_pool._dec(stored) == GK2               # encrypted at rest
    member = client_for(new_user(), admin=True)                             # admin cookie but not the owner
    assert member.get("/admin/ai").status_code == 403
    assert member.post("/admin/ai/keys", json={"provider": "groq", "label": "x", "secret": GK1}).status_code == 403
    assert client_for(new_user()).get("/admin/ai").status_code in (401, 403)
    assert admin.delete(f"/admin/ai/keys/{kid}").status_code == 200
    gone = db.one("SELECT * FROM ai_keys WHERE id = ?", (kid,))
    assert gone["status"] == "deleted" and gone["secret_enc"] == "" and gone["last4"] == ""
    audit = db.all_("SELECT action, details FROM audit_log WHERE target = ?", (f"ai_key:{kid}",))
    assert {"ai_key_added", "ai_key_changed", "ai_key_deleted"} <= {a["action"] for a in audit}
    assert GK1 not in json.dumps([dict(a) for a in audit]) and GK2 not in json.dumps([dict(a) for a in audit])


def test_admin_test_button_is_explicit_and_mocked(pool, monkeypatch):
    o = new_user()
    monkeypatch.setenv("OWNER_GOOGLE_SUB", o["google_sub"])
    admin = client_for(o, admin=True)
    kid = admin.post("/admin/ai/keys", json={"provider": "groq", "label": "G", "secret": GK1}).json()["key"]["id"]
    f = fake(monkeypatch, {GK1: [ok_chat("OK")]})
    admin.get("/admin/ai")
    assert f.calls == []                                     # opening the page calls nothing
    assert admin.post(f"/admin/ai/keys/{kid}/test").json()["ok"] is True and len(f.calls) == 1


def test_errors_never_contain_the_key(pool, monkeypatch, caplog):
    ai_pool.add_key("groq", "G1", GK1)
    fake(monkeypatch, {GK1: [R(500, {"error": {"message": "boom"}})]})
    with pytest.raises(llm.LLMError) as e:
        llm.ask_llm("q")
    assert GK1 not in str(e.value) and GK1 not in caplog.text
