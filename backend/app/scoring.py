"""
Resume scoring — rate a resume on its own, with NO job description needed.

Design: a HYBRID score, like the better commercial tools.
  * Deterministic, transparent checks (never random): contact info, key sections,
    length, ATS readability. Each is a visible rule you can verify.
  * An AI content review (one LLM call) rates the harder, judgement-based axes —
    Impact & achievements and Writing quality — the way a strict recruiter would.
    This avoids naive regex mistakes (e.g. missing "Build"/"Wrote" as action verbs).

Scores are combined with fixed weights into an overall 0-100. No ATS tool shares a
single formula, so this number won't match any specific site — but every part of
it is explainable.
"""
from __future__ import annotations

import json
import re

from .llm import ask_llm, LLMError

EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
PHONE_RE = re.compile(r"\+?\d[\d\s().-]{7,}\d")

CORE_SECTIONS = {
    "summary": ["summary", "objective", "profile", "about"],
    "experience": ["experience", "employment", "work history", "intern"],
    "education": ["education", "academic", "b.e", "b.tech", "bachelor", "degree"],
    "skills": ["skills", "technologies", "tech stack", "technical"],
}

# Weights (must sum to 100). Deterministic 60, AI-reviewed 40.
WEIGHTS = {
    "Contact info": 15,
    "Key sections": 15,
    "Length": 10,
    "ATS readability": 20,
    "Impact & achievements": 25,  # AI-reviewed (regex fallback if LLM is down)
    "Writing quality": 15,  # AI-reviewed (skipped if LLM is down)
}

# Base + inflected action verbs (first word of a bullet) for the fallback only.
ACTION_VERBS = {
    "build", "built", "develop", "developed", "design", "designed", "lead", "led",
    "create", "created", "implement", "implemented", "manage", "managed", "improve",
    "improved", "launch", "launched", "deliver", "delivered", "automate", "automated",
    "optimize", "optimized", "reduce", "reduced", "increase", "increased", "write",
    "wrote", "ship", "shipped", "maintain", "maintained", "deploy", "deployed",
    "architect", "architected", "migrate", "migrated", "test", "tested", "engineer",
    "engineered", "integrate", "integrated", "own", "owned", "drive", "drove",
    "analyze", "analyzed", "collaborate", "mentored", "present", "research",
    "support", "supported", "scale", "scaled", "refactor", "debug", "debugged",
    "configure", "configured", "monitor", "monitored", "set", "wrote", "moved",
}


def _lines(text: str) -> list[str]:
    out = []
    for ln in re.split(r"[\n\r]+", text or ""):
        ln = ln.strip(" \t-–—•*·●▪◦>|")
        if ln:
            out.append(ln)
    return out


def _bullets(lines: list[str]) -> list[str]:
    return [l for l in lines if len(l.split()) >= 4]


# --------------------------------------------------------------------------- #
# Deterministic checks
# --------------------------------------------------------------------------- #
def _contact(text: str) -> dict:
    has_email = bool(EMAIL_RE.search(text))
    has_phone = bool(PHONE_RE.search(text))
    score = 100 if has_email and has_phone else 55 if has_email or has_phone else 0
    missing = [n for n, ok in [("email", has_email), ("phone", has_phone)] if not ok]
    return {"name": "Contact info", "score": score,
            "detail": "Email and phone present." if not missing
            else "Add your " + " and ".join(missing) + "."}


def _sections(low: str) -> dict:
    present = [n for n, kws in CORE_SECTIONS.items() if any(k in low for k in kws)]
    score = round(100 * len(present) / len(CORE_SECTIONS))
    absent = [n for n in CORE_SECTIONS if n not in present]
    return {"name": "Key sections", "score": score,
            "detail": "Has summary, experience, education and skills." if not absent
            else "Missing a clear " + ", ".join(absent) + " section."}


def _length(wc: int) -> dict:
    if 350 <= wc <= 900:
        return {"name": "Length", "score": 100, "detail": f"{wc} words — a healthy length."}
    if wc < 350:
        return {"name": "Length", "score": max(15, round(100 * wc / 350)),
                "detail": f"Only {wc} words — add more detail (aim 350–900)."}
    return {"name": "Length", "score": max(45, 100 - round((wc - 900) / 25)),
            "detail": f"{wc} words — a bit long; tighten toward 900."}


def _ats_readability(wc: int, lines: list[str], bullets: list[str]) -> dict:
    if wc < 40:
        return {"name": "ATS readability", "score": 20,
                "detail": "Very little text extracted — may be a scanned image or heavy graphics (bad for ATS)."}
    blob = any(len(l.split()) > 80 for l in lines)
    score = 100 - (25 if blob else 0) - (15 if len(bullets) < 3 else 0)
    detail = "Clean, text-based and bullet-structured." if score >= 90 else \
        "Use more short bullet points and avoid large text blocks."
    return {"name": "ATS readability", "score": max(score, 0), "detail": detail}


def _impact_fallback(bullets: list[str]) -> dict:
    n = max(len(bullets), 1)
    action = sum(1 for b in bullets if re.sub(r"[^a-z]", "", b.split()[0].lower()) in ACTION_VERBS)
    quant = sum(1 for b in bullets if re.search(r"\d", b))
    score = round(100 * (0.5 * min(action / n / 0.5, 1) + 0.5 * min(quant / n / 0.35, 1)))
    return {"name": "Impact & achievements", "score": score,
            "detail": f"{action}/{len(bullets)} bullets lead with an action verb, {quant} include numbers."}


# --------------------------------------------------------------------------- #
# AI content review (Impact + Writing quality)
# --------------------------------------------------------------------------- #
_REVIEW_SYSTEM = (
    "You are a strict ATS resume reviewer. Rate the resume on two axes from 0-100, "
    "being critical — most real resumes land 55-80, reserve 90+ for excellent ones. "
    "impact = how consistently bullets lead with strong action verbs AND quantify "
    "results/outcomes. writing = grammar, spelling, clarity, consistency and avoiding "
    "repetition. Also give 4-6 specific, actionable improvement suggestions. Judge only "
    "the actual text; never invent experience."
)


def _ai_review(text: str) -> dict:
    prompt = (
        "Review this resume. Return ONLY a JSON object of the form "
        '{"impact": {"score": <0-100>, "note": "<one sentence>"}, '
        '"writing": {"score": <0-100>, "note": "<one sentence>"}, '
        '"suggestions": ["<short tip>", ...]}.\n\nRESUME:\n' + text[:5000]
    )
    raw = ask_llm(prompt, system=_REVIEW_SYSTEM, temperature=0.2)
    i, j = raw.find("{"), raw.rfind("}")
    if i == -1 or j == -1 or j <= i:
        raise ValueError("no JSON object in reply")
    return json.loads(raw[i : j + 1])


def _clamp(v) -> int:
    try:
        return max(0, min(100, int(round(float(v)))))
    except (TypeError, ValueError):
        return 0


# --------------------------------------------------------------------------- #
# Public entry point
# --------------------------------------------------------------------------- #
def score_resume(text: str, use_llm: bool = True) -> dict:
    text = text or ""
    low = text.lower()
    wc = len(re.findall(r"[A-Za-z']+", text))
    lines = _lines(text)
    bullets = _bullets(lines)

    cats = [_contact(text), _sections(low), _length(wc), _ats_readability(wc, lines, bullets)]
    suggestions: list[str] = []
    llm_error = None

    if use_llm and wc >= 40:
        try:
            review = _ai_review(text)
            imp = review.get("impact", {})
            wri = review.get("writing", {})
            cats.append({"name": "Impact & achievements", "score": _clamp(imp.get("score")),
                         "detail": str(imp.get("note", "")).strip() or "Rated by AI review.",
                         "ai": True})
            cats.append({"name": "Writing quality", "score": _clamp(wri.get("score")),
                         "detail": str(wri.get("note", "")).strip() or "Rated by AI review.",
                         "ai": True})
            suggestions = [str(s).strip() for s in review.get("suggestions", []) if str(s).strip()][:6]
        except (LLMError, ValueError, KeyError, json.JSONDecodeError) as exc:
            llm_error = str(exc)

    if not any(c["name"] == "Impact & achievements" for c in cats):
        cats.append(_impact_fallback(bullets))  # LLM off/failed → regex impact only

    # Overall = weighted average over whatever categories we produced.
    total_w = sum(WEIGHTS[c["name"]] for c in cats if c["name"] in WEIGHTS)
    overall = round(sum(c["score"] * WEIGHTS[c["name"]] for c in cats if c["name"] in WEIGHTS) / total_w)

    result = {"ats_score": overall, "word_count": wc, "categories": cats,
              "suggestions": suggestions}
    if llm_error:
        result["llm_error"] = llm_error
    return result
