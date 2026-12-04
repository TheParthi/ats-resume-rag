"""
Interview prep — likely interview questions tailored to the resume (+ optional JD).

Returns a mix of technical and behavioral questions, each with a one-line tip,
grounded in the candidate's actual experience.
"""
from __future__ import annotations

import json

from .llm import ask_llm
from .resume.structure import safe_text

_SYS = (
    "You are a senior technical interviewer. Produce realistic interview questions "
    "tailored to THIS candidate's resume (and the job if given). Mix technical and "
    "behavioral questions, and base technical ones on technologies the resume actually "
    "mentions. Give a short, practical tip for answering each."
)


def interview_prep(resume_text: str, jd_text: str = "") -> dict:
    jd_block = f"\n\nJOB DESCRIPTION:\n{safe_text(jd_text, 4000)}" if jd_text.strip() else ""
    prompt = (
        "Generate 8-10 interview questions. Return ONLY a JSON array of objects "
        '{"question": "...", "type": "technical"|"behavioral", "tip": "..."}.'
        f"\n\nRESUME:\n{safe_text(resume_text, 5000)}{jd_block}"
    )
    raw = ask_llm(prompt, system=_SYS, temperature=0.4)
    i, j = raw.find("["), raw.rfind("]")
    if i == -1 or j == -1 or j <= i:
        raise ValueError("no JSON array in reply")
    items = json.loads(raw[i : j + 1])
    questions = []
    for it in items:
        if isinstance(it, dict) and str(it.get("question", "")).strip():
            questions.append({
                "question": str(it["question"]).strip(),
                "type": "behavioral" if str(it.get("type", "")).lower().startswith("beh") else "technical",
                "tip": str(it.get("tip", "")).strip(),
            })
    return {"questions": questions[:10]}
