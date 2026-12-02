"""
Cover letter generator — a tailored letter from the resume (+ optional JD).

Grounded in the resume's real facts; the system prompt forbids inventing
experience. Returns plain, ATS-friendly text the UI can show and let the user copy.
"""
from __future__ import annotations

from .llm import ask_llm

_SYS = (
    "You are an expert career writer. Write a concise, specific, professional cover "
    "letter using ONLY facts present in the candidate's resume — never invent roles, "
    "skills or numbers. Keep it to three short paragraphs, warm but professional, in "
    "plain ATS-friendly text (no markdown, no placeholders like [Company])."
)


def cover_letter(resume_text: str, jd_text: str = "", tone: str = "professional") -> dict:
    jd_block = f"\n\nJOB DESCRIPTION:\n{jd_text[:3000]}" if jd_text.strip() else ""
    prompt = (
        f"Write a tailored cover letter. Desired tone: {tone}. Draw on the real "
        "details in the resume and align them to the job. Keep it under 280 words."
        f"\n\nRESUME:\n{resume_text[:4000]}{jd_block}"
    )
    return {"cover_letter": ask_llm(prompt, system=_SYS, temperature=0.5)}
