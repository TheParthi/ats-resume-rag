"""Private-beta lock. Run ONCE on the server after the first start:
    sudo docker compose exec -T backend python - < deploy/beta_lock.py
Closes sign-ups (owner still signs in), switches Apollo off, and stops if any safety switch is wrong."""
from app.saas import settings as s
a = s.get("auth"); s.put("auth", {**a, "allow_signups": False}, None)
c = s.get("contact_intel"); s.put("contact_intel", {**c, "apollo_enabled": False}, None)
o = s.get("outreach"); assert o["send_enabled"] is False, "Gmail sending is ON: stop"
assert s.get("billing")["mode"] == "test" and s.get("ai_pool")["paid_allowed"] is False
assert not any(s.get("data_providers")["multi_account_confirmed"].values())
print({"signups": s.get("auth")["allow_signups"], "apollo": s.get("contact_intel")["apollo_enabled"],
       "gmail_send": o["send_enabled"], "billing": s.get("billing")["mode"], "paid_ai": s.get("ai_pool")["paid_allowed"],
       "extra_accounts": s.get("data_providers")["multi_account_confirmed"]})
