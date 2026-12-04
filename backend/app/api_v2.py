"""
/v2: the same features as before, but taking and returning the shared ResumeDocument.

Every request is rebuilt from the document's own lines (models.rebuild), so nothing the browser
claims about skills, jobs or scores is trusted. Results say which scoring version and which AI
model produced them. The old endpoints keep working unchanged.
"""
from __future__ import annotations

import logging
import time

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from pydantic import BaseModel, ConfigDict, Field

from . import features
from .cover_letter import cover_letter
from .interview import interview_prep
from .keyword_gap import keyword_gap
from .llm import LLMError, reset_used, used_models
from .matching import analyze
from .models import JobDocument, Requirement, ResumeDocument, build, details, rebuild
from .parsing import parse_safely
from .scoring import VERSION, score_resume

router = APIRouter(prefix="/v2")
log = logging.getLogger("uvicorn.error")
MAX_UPLOAD = 5 * 1024 * 1024
AI_DOWN = "The AI service is busy right now. Please try again in a minute."


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ResumeIn(_In):
    resume: ResumeDocument
    use_ai: bool = True


class JobIn(_In):
    text: str = Field(min_length=1, max_length=40_000)
    source: str = Field(default="pasted", pattern="^(pasted|landed-job)$")


class MatchIn(ResumeIn):
    job: JobIn


class LetterIn(ResumeIn):
    job: JobIn | None = None
    tone: str = Field(default="professional", max_length=40)


class TextIn(_In):
    text: str = Field(min_length=1, max_length=60_000)


def _check() -> None:
    if not features.enabled("v2_api"):
        raise HTTPException(status_code=404, detail="Not available.")


def _meta(start: float, ai: bool) -> dict:
    return {"version": VERSION, "models": used_models() if ai else [], "ms": round((time.time() - start) * 1000)}


def _fail(what: str, exc: Exception) -> HTTPException:
    log.warning("v2 %s failed: %s", what, type(exc).__name__)      # never the resume
    if isinstance(exc, LLMError):
        return HTTPException(status_code=503, detail=AI_DOWN)
    return HTTPException(status_code=500, detail=f"{what} isn't working right now. Please try again in a minute.")


@router.get("/features")
def get_features():
    return features.all_features()


@router.post("/resumes/parse")
def parse(file: UploadFile = File(...)):
    """File -> ResumeDocument. Read in an isolated process and never stored."""
    _check()
    data = file.file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(status_code=413, detail="This file is too big. Please upload a resume under 5 MB.")
    try:
        r = parse_safely(file.filename or "", data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:  # noqa: BLE001
        raise _fail("Reading resumes", exc)
    return build(r["text"], fmt=r["format"], filename=file.filename or "", pages=r["pages"], links=r["links"],
                 warnings=r["warnings"]).model_dump(by_alias=True)


@router.post("/resumes/from-text")
def from_text(req: TextIn):
    """Pasted text -> ResumeDocument (no file facts)."""
    _check()
    return build(req.text).model_dump(by_alias=True)


@router.post("/resumes/check")
def check(req: ResumeIn):
    """The server's own reading of a stored document, with corrections applied for display."""
    _check()
    doc = rebuild(req.resume)
    return {"resume": doc.model_dump(by_alias=True), "details": details(doc)}


@router.post("/scores")
def scores(req: ResumeIn):
    _check()
    start, doc = time.time(), rebuild(req.resume)
    reset_used()
    try:
        out = score_resume(doc.text(), use_llm=req.use_ai, warnings=[w.code for w in doc.warnings],
                           pages=doc.source.pages if doc.source.format == "pdf" else None)
    except Exception as exc:  # noqa: BLE001
        raise _fail("Scoring", exc)
    return out | _meta(start, req.use_ai)


def _job(job: JobIn, found: list[dict]) -> dict:
    reqs = [Requirement(text=q["requirement"][:200], priority=q["priority"], kind=q["kind"]) for q in found][:30]
    return JobDocument(text=job.text, source=job.source, requirements=reqs).model_dump(by_alias=True)


@router.post("/matches")
def matches(req: MatchIn):
    _check()
    start, doc = time.time(), rebuild(req.resume)
    reset_used()
    try:
        out = analyze(doc.text(), req.job.text, use_llm=req.use_ai)
    except Exception as exc:  # noqa: BLE001
        raise _fail("Job matching", exc)
    return out | {"job": _job(req.job, out["requirements"])} | _meta(start, req.use_ai)


@router.post("/keywords")
def keywords(req: MatchIn):
    _check()
    start, doc = time.time(), rebuild(req.resume)
    reset_used()
    try:
        return keyword_gap(doc.text(), req.job.text) | _meta(start, True)
    except Exception as exc:  # noqa: BLE001
        raise _fail("Keyword analysis", exc)


@router.post("/cover-letters")
def letters(req: LetterIn):
    _check()
    start, doc = time.time(), rebuild(req.resume)
    reset_used()
    try:
        out = cover_letter(doc.text(), req.job.text if req.job else "", req.tone, name=details(doc)["name"])
    except Exception as exc:  # noqa: BLE001
        raise _fail("The cover letter", exc)
    return out | _meta(start, True)


@router.post("/interviews")
def interviews(req: LetterIn):
    _check()
    start, doc = time.time(), rebuild(req.resume)
    reset_used()
    try:
        return interview_prep(doc.text(), req.job.text if req.job else "") | _meta(start, True)
    except Exception as exc:  # noqa: BLE001
        raise _fail("Interview preparation", exc)
