"""
Matching — the RAG step: compare a resume against a job description.

Pipeline (see analyze()):
  1. chunk the resume into clean lines/bullets,
  2. EXTRACT the real requirements from the JD with the LLM (robust to messy
     LinkedIn-style paste where line breaks are lost), falling back to a simple
     line split if the LLM is unavailable,
  3. embed everything locally (free — see embeddings.py),
  4. for each requirement, RETRIEVE the best-matching resume chunk(s),
  5. let the LLM judge each requirement from that retrieved evidence.

Embedding retrieval is local/free; the LLM is used twice total per analysis
(once to extract requirements, once to judge them all).
"""
from __future__ import annotations

import json
import re

from . import embeddings as emb
from .llm import ask_llm, LLMError

# Cosine thresholds (0-1) for the no-LLM provisional status only.
MATCHED_AT = 0.62
PARTIAL_AT = 0.56

_BULLET_CHARS = " \t-–—•*·●▪◦>|"


def chunk_resume(text: str) -> list[str]:
    """Split resume text into clean, meaningful lines (one 'fact' each)."""
    chunks = []
    for ln in re.split(r"[\n\r]+", text or ""):
        ln = ln.strip(_BULLET_CHARS)
        if len(ln) >= 8:
            chunks.append(ln)
    return chunks


def split_requirements(jd_text: str) -> list[str]:
    """Fallback: split a JD into lines when the LLM extractor can't run."""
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


def _extract_json_array(text: str):
    """Pull a JSON array out of the model's reply, tolerating stray text/fences."""
    i, j = text.find("["), text.rfind("]")
    if i == -1 or j == -1 or j <= i:
        raise ValueError("no JSON array in model reply")
    return json.loads(text[i : j + 1])


# --------------------------------------------------------------------------- #
# Step 2 — extract real requirements from a (possibly messy) job description
# --------------------------------------------------------------------------- #
_EXTRACT_SYSTEM = (
    "You read a job description and list the concrete requirements a candidate is "
    "actually evaluated on: specific skills, technologies, tools, qualifications and "
    "core responsibilities. IGNORE company name, location, stipend, salary, duration, "
    "perks, application instructions and marketing fluff. Split compound items into "
    "separate entries. Keep each item short and specific — a single skill or "
    "responsibility, at most ~8 words."
)


def extract_requirements(jd_text: str, limit: int = 25) -> list[str]:
    """Use the LLM to turn messy JD text into a clean list of atomic requirements."""
    prompt = (
        "Extract the requirements from the job description below as a JSON array of "
        'short strings (e.g. ["Python", "REST API design", "PostgreSQL", "Unit testing"]). '
        "Return ONLY the JSON array.\n\nJOB DESCRIPTION:\n" + (jd_text or "").strip()
    )
    items = _extract_json_array(ask_llm(prompt, system=_EXTRACT_SYSTEM, temperature=0.0))
    out: list[str] = []
    seen: set[str] = set()
    for it in items:
        s = str(it).strip(_BULLET_CHARS)
        key = s.lower()
        if len(s) >= 2 and key not in seen:
            seen.add(key)
            out.append(s)
        if len(out) >= limit:
            break
    if not out:
        raise ValueError("extraction returned no requirements")
    return out


# --------------------------------------------------------------------------- #
# Steps 3-4 — embed + retrieve evidence for each requirement
# --------------------------------------------------------------------------- #
def _retrieve(chunks: list[str], reqs: list[str], top_k: int) -> list[dict]:
    chunk_vecs = emb.embed(chunks)
    req_vecs = emb.embed(reqs)
    results = []
    for req, qv in zip(reqs, req_vecs):
        sims = emb.similarity(qv, chunk_vecs)
        order = sims.argsort()[::-1][:top_k]
        best = float(sims[order[0]])
        results.append({
            "requirement": req,
            "status": _status(best),
            "score": round(best, 3),
            "evidence": [
                {"text": chunks[i], "score": round(float(sims[i]), 3)} for i in order
            ],
        })
    return results


def _summarize(results: list[dict]) -> dict:
    """Roll per-requirement results into counts + a fit %."""
    counts = {"MATCHED": 0, "PARTIAL": 0, "MISSING": 0}
    for r in results:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    total = len(results)
    earned = counts["MATCHED"] + 0.5 * counts["PARTIAL"]  # PARTIAL = half credit
    fit = round(100 * earned / total) if total else 0
    return {"fit_percent": fit, "counts": counts, "requirements": results}


def match(resume_text: str, jd_text: str, top_k: int = 2) -> dict:
    """No-LLM retrieval using naive line-split requirements (debug / fallback)."""
    chunks = chunk_resume(resume_text)
    reqs = split_requirements(jd_text)
    if not chunks or not reqs:
        return {"fit_percent": 0, "counts": {"MATCHED": 0, "PARTIAL": 0, "MISSING": 0},
                "requirements": [], "judge": "none"}
    out = _summarize(_retrieve(chunks, reqs, top_k))
    out["judge"] = "embedding-threshold"
    return out


# --------------------------------------------------------------------------- #
# Step 5 — the LLM judge + the full pipeline
# --------------------------------------------------------------------------- #
_JUDGE_SYSTEM = (
    "You are a strict ATS resume evaluator. For each job requirement you are given "
    "the most relevant lines retrieved from the candidate's resume. Decide, using "
    "ONLY that evidence, whether the requirement is:\n"
    "  MATCHED  - the evidence clearly shows this exact skill/technology.\n"
    "  PARTIAL  - the evidence shows a closely related but NOT identical skill "
    "(e.g. MySQL when PostgreSQL is required, or Docker when Kubernetes is required).\n"
    "  MISSING  - the evidence does not show it. Do NOT accept vaguely related tech, "
    "and do NOT be fooled by a shared word (e.g. 'Git' does not satisfy 'GitHub Actions CI/CD').\n"
    "Never invent experience the evidence does not state."
)


def analyze(resume_text: str, jd_text: str, top_k: int = 2, use_llm: bool = True) -> dict:
    """Full Phase-2 match: extract → retrieve → judge. Two LLM calls total."""
    chunks = chunk_resume(resume_text)

    # Step 2: requirements — LLM extraction with a line-split fallback.
    reqs: list[str] = []
    source = "lines"
    if use_llm:
        try:
            reqs = extract_requirements(jd_text)
            source = "llm"
        except (LLMError, ValueError, KeyError, json.JSONDecodeError):
            reqs = []
    if not reqs:
        reqs = split_requirements(jd_text)
        source = "lines"

    if not chunks or not reqs:
        return {"fit_percent": 0, "counts": {"MATCHED": 0, "PARTIAL": 0, "MISSING": 0},
                "requirements": [], "judge": "none", "requirements_source": source,
                "note": "Resume or job description was empty after cleaning."}

    results = _retrieve(chunks, reqs, top_k)
    base = _summarize(results)
    base["judge"] = "embedding-threshold"
    base["requirements_source"] = source
    if not use_llm:
        return base

    # Step 5: one judge call for the whole JD.
    blocks = []
    for n, r in enumerate(results, start=1):
        evidence = " | ".join(e["text"] for e in r["evidence"]) or "(no relevant resume line found)"
        blocks.append(f'{n}. REQUIREMENT: {r["requirement"]}\n   RESUME EVIDENCE: {evidence}')
    prompt = (
        "Judge each requirement below. Return ONLY a JSON array, one object per item: "
        '{"n": <number>, "status": "MATCHED"|"PARTIAL"|"MISSING", '
        '"reason": "<one short sentence citing the evidence>"}.\n\n'
        + "\n\n".join(blocks)
    )
    try:
        raw = ask_llm(prompt, system=_JUDGE_SYSTEM, temperature=0.0)
        verdicts = {int(v["n"]): v for v in _extract_json_array(raw)}
    except (LLMError, ValueError, KeyError, json.JSONDecodeError) as exc:
        base["llm_error"] = str(exc)
        return base

    for n, r in enumerate(results, start=1):
        v = verdicts.get(n)
        if v and v.get("status") in ("MATCHED", "PARTIAL", "MISSING"):
            r["status"] = v["status"]
            r["reason"] = str(v.get("reason", "")).strip()

    refined = _summarize(results)
    refined["judge"] = "llm"
    refined["requirements_source"] = source
    return refined
