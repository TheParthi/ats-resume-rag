"""
Keyword gap — which important JD keywords appear in the resume, and which don't.

ATS systems rank by keyword presence, so this is one of the most *objective* and
useful checks: we ask the LLM for the important hard keywords of a job, then check
each against the resume text with a plain substring match (fully explainable).
"""
from __future__ import annotations

import json
import re

from .llm import ask_llm

_SYS = (
    "You extract the most important HARD keywords (skills, tools, technologies, "
    "frameworks, certifications, methodologies) that an ATS would scan for in this "
    "job. Return concise keywords, not sentences. No soft skills, no fluff."
)


def _extract_keywords(jd_text: str, limit: int = 30) -> list[str]:
    prompt = (
        "List the most important ATS keywords from this job description as a JSON "
        'array of short strings (e.g. ["Python", "REST API", "PostgreSQL", "Docker"]). '
        "Return ONLY the JSON array.\n\nJOB DESCRIPTION:\n" + (jd_text or "")[:5000]
    )
    raw = ask_llm(prompt, system=_SYS, temperature=0.0)
    i, j = raw.find("["), raw.rfind("]")
    if i == -1 or j == -1 or j <= i:
        raise ValueError("no JSON array in reply")
    items = json.loads(raw[i : j + 1])
    out, seen = [], set()
    for it in items:
        s = str(it).strip()
        if s and s.lower() not in seen:
            seen.add(s.lower())
            out.append(s)
        if len(out) >= limit:
            break
    return out


def keyword_gap(resume_text: str, jd_text: str) -> dict:
    reslow = (resume_text or "").lower()
    keywords = _extract_keywords(jd_text)
    present, missing = [], []
    for kw in keywords:
        k = kw.lower()
        tokens = re.findall(r"[a-z0-9+#.]+", k)
        hit = k in reslow or (len(tokens) == 1 and tokens and tokens[0] in reslow)
        (present if hit else missing).append(kw)
    total = len(keywords) or 1
    return {
        "coverage_percent": round(100 * len(present) / total),
        "total": len(keywords),
        "present": present,
        "missing": missing,
    }
