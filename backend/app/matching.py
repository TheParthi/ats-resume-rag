"""
Matching — the RAG step: compare a resume against a job description.

Given resume text and JD text, we:
  1. chunk the resume into clean lines/bullets,
  2. split the JD into individual requirements,
  3. embed everything (local, free — see embeddings.py),
  4. for each requirement, RETRIEVE the best-matching resume chunk(s) and turn
     the similarity score into a provisional status: MATCHED / PARTIAL / MISSING.

This produces a grounded, evidence-backed result with ZERO LLM calls. The score
thresholds are a rough first pass (the bge model's scores are compressed, so
unrelated text still sits near ~0.5). In the next step the LLM will read the
retrieved evidence and make the FINAL call — this module just finds the evidence.
"""
from __future__ import annotations

import json
import re

from . import embeddings as emb
from .llm import ask_llm, LLMError

# Cosine thresholds (0-1). Deliberately rough — the LLM judge refines them later.
MATCHED_AT = 0.62
PARTIAL_AT = 0.56

# Strip common bullet characters and whitespace from the ends of a line.
_BULLET_CHARS = " \t-–—•*·●▪◦>|"


def chunk_resume(text: str) -> list[str]:
    """Split resume text into clean, meaningful lines (one 'fact' each)."""
    chunks = []
    for ln in re.split(r"[\n\r]+", text or ""):
        ln = ln.strip(_BULLET_CHARS)
        if len(ln) >= 8:  # drop noise: blank lines, lone dashes, page numbers
            chunks.append(ln)
    return chunks


def split_requirements(jd_text: str) -> list[str]:
    """Split a job description into individual requirement lines."""
    reqs = []
    for ln in re.split(r"[\n\r]+", jd_text or ""):
        ln = ln.strip(_BULLET_CHARS)
        if len(ln) >= 4:
            reqs.append(ln)
    return reqs


def _status(score: float) -> str:
    if score >= MATCHED_AT:
        return "MATCHED"
    if score >= PARTIAL_AT:
        return "PARTIAL"
    return "MISSING"


def match(resume_text: str, jd_text: str, top_k: int = 2) -> dict:
    """
    Compare a resume against a JD and return a structured, grounded result.
    `top_k` = how many resume chunks to keep as evidence per requirement.
    """
    chunks = chunk_resume(resume_text)
    reqs = split_requirements(jd_text)

    if not chunks or not reqs:
        return {
            "fit_percent": 0,
            "counts": {"MATCHED": 0, "PARTIAL": 0, "MISSING": 0},
            "requirements": [],
            "note": "Resume or job description was empty after cleaning.",
        }

    chunk_vecs = emb.embed(chunks)  # one local pass over all resume chunks
    req_vecs = emb.embed(reqs)      # one local pass over all requirements

    results = []
    counts = {"MATCHED": 0, "PARTIAL": 0, "MISSING": 0}
    for req, qv in zip(reqs, req_vecs):
        sims = emb.similarity(qv, chunk_vecs)
        order = sims.argsort()[::-1][:top_k]  # indices of the best matches
        best = float(sims[order[0]])
        status = _status(best)
        counts[status] += 1
        results.append({
            "requirement": req,
            "status": status,
            "score": round(best, 3),
            "evidence": [
                {"text": chunks[i], "score": round(float(sims[i]), 3)} for i in order
            ],
        })

    return _summarize(results)


def _summarize(results: list[dict]) -> dict:
    """Roll a list of per-requirement results into counts + a fit %."""
    counts = {"MATCHED": 0, "PARTIAL": 0, "MISSING": 0}
    for r in results:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    total = len(results)
    earned = counts["MATCHED"] + 0.5 * counts["PARTIAL"]  # PARTIAL = half credit
    fit = round(100 * earned / total) if total else 0
    return {"fit_percent": fit, "counts": counts, "requirements": results}


# --------------------------------------------------------------------------- #
# Step 5 — the LLM judge: read the RETRIEVED evidence and decide the real status
# --------------------------------------------------------------------------- #
_JUDGE_SYSTEM = (
    "You are a strict ATS resume evaluator. For each job requirement you are "
    "given the most relevant lines retrieved from the candidate's resume. Decide, "
    "using ONLY that evidence, whether the requirement is:\n"
    "  MATCHED  - the evidence clearly shows this exact skill/technology.\n"
    "  PARTIAL  - the evidence shows a closely related but NOT identical skill "
    "(e.g. MySQL when PostgreSQL is required, or Docker when Kubernetes is required).\n"
    "  MISSING  - the evidence does not show it. Do NOT accept vaguely related tech, "
    "and do NOT be fooled by a shared word (e.g. 'Git' does not satisfy 'GitHub Actions CI/CD').\n"
    "Never invent experience the evidence does not state."
)


def _extract_json_array(text: str):
    """Pull a JSON array out of the model's reply, tolerating stray text/fences."""
    i, j = text.find("["), text.rfind("]")
    if i == -1 or j == -1 or j <= i:
        raise ValueError("no JSON array in model reply")
    return json.loads(text[i : j + 1])


def analyze(resume_text: str, jd_text: str, top_k: int = 2, use_llm: bool = True) -> dict:
    """
    Full Phase-2 match: RETRIEVE evidence locally, then (optionally) let the LLM
    judge each requirement from that evidence. One LLM call total for the whole JD.
    """
    base = match(resume_text, jd_text, top_k)
    base["judge"] = "embedding-threshold"
    if not use_llm or not base["requirements"]:
        return base

    # Build ONE prompt: every requirement + its retrieved evidence, numbered.
    blocks = []
    for n, r in enumerate(base["requirements"], start=1):
        evidence = " | ".join(e["text"] for e in r["evidence"]) or "(no relevant resume line found)"
        blocks.append(f'{n}. REQUIREMENT: {r["requirement"]}\n   RESUME EVIDENCE: {evidence}')
    prompt = (
        "Judge each requirement below. Return ONLY a JSON array, one object per "
        'item: {"n": <number>, "status": "MATCHED"|"PARTIAL"|"MISSING", '
        '"reason": "<one short sentence citing the evidence>"}.\n\n'
        + "\n\n".join(blocks)
    )

    try:
        raw = ask_llm(prompt, system=_JUDGE_SYSTEM, temperature=0.0)
        verdicts = {int(v["n"]): v for v in _extract_json_array(raw)}
    except (LLMError, ValueError, KeyError, json.JSONDecodeError) as exc:
        # If the LLM is down or returns junk, fall back to the retrieval result.
        base["llm_error"] = str(exc)
        return base

    # Merge the LLM's verdicts back onto each requirement (keep the evidence).
    for n, r in enumerate(base["requirements"], start=1):
        v = verdicts.get(n)
        if v and v.get("status") in ("MATCHED", "PARTIAL", "MISSING"):
            r["status"] = v["status"]
            r["reason"] = str(v.get("reason", "")).strip()

    refined = _summarize(base["requirements"])
    refined["judge"] = "llm"
    return refined
