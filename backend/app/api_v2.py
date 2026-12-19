"""
/v2: the same features as before, but taking and returning the shared ResumeDocument.

Every request is rebuilt from the document's own lines (models.rebuild), so nothing the browser
claims about skills, jobs or scores is trusted. Results say which scoring version and which AI
model produced them. The old endpoints keep working unchanged.
"""
from __future__ import annotations

import logging
import time

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, ConfigDict, Field

from . import features
from .cover_letter import cover_letter
from .interview import interview_prep
from .keyword_gap import keyword_gap
from .llm import LLMError, reset_used, used_models
from .matching import analyze
from .models import JobDocument, Requirement, ResumeDocument, build, details, rebuild
from .parsing import parse_safely
from .profile import classify
from .referral import referral_request
from .scoring import VERSION, score_resume
from .structured import StructuredResume, from_document, to_text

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
    title: str = Field(default="", max_length=200)
    company: str = Field(default="", max_length=200)
    location: str = Field(default="", max_length=200)


class MatchIn(ResumeIn):
    job: JobIn


class LetterIn(ResumeIn):
    job: JobIn | None = None
    tone: str = Field(default="professional", max_length=40)


class ReferralIn(ResumeIn):
    job: JobIn | None = None
    company: str = Field(min_length=1, max_length=120)
    role: str = Field(default="", max_length=120)
    channel: str = Field(default="email", pattern="^(email|linkedin)$")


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
                 warnings=r["warnings"], method=r.get("method", "text")).model_dump(by_alias=True)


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


@router.get("/scores/method")
def scores_method():
    """How every score is calculated: the checks, their points and the penalties."""
    from .scoring import METHOD
    return METHOD


@router.post("/scores")
def scores(req: ResumeIn):
    _check()
    start, doc = time.time(), rebuild(req.resume)
    reset_used()
    try:
        out = score_resume(doc.text(), use_llm=req.use_ai, warnings=[w.code for w in doc.warnings],
                           pages=doc.source.pages if doc.source.format == "pdf" else None, method=doc.source.method)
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
        out = analyze(doc.text(), req.job.text, use_llm=req.use_ai, ocr=doc.source.method == "ocr")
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


@router.post("/referrals")
def referrals(req: ReferralIn):
    """Referral Assist: a referral request to send yourself, roles to contact with search links, follow-ups.
    Nothing is looked up about other people and nothing is sent or stored."""
    _check()
    start, doc = time.time(), rebuild(req.resume)
    reset_used()
    try:
        out = referral_request(doc.text(), req.job.text if req.job else "", req.company.strip(), req.role.strip(),
                               req.channel, name=details(doc)["name"])
    except Exception as exc:  # noqa: BLE001
        raise _fail("The referral request", exc)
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


# --------------------------------------------------------------------------- #
# Phase 5: career stage, the builder's resume shape, re-scoring a built resume
# --------------------------------------------------------------------------- #
class ProfileIn(ResumeIn):
    confirmed_stage: str | None = Field(default=None, max_length=30)


class StructuredIn(_In):
    resume: StructuredResume
    job: JobIn | None = None


@router.post("/profile")
def profile(req: ProfileIn):
    _check()
    doc = rebuild(req.resume)
    from .resume.structure import analyze_text
    return classify(analyze_text(doc.text()), confirmed=req.confirmed_stage)


@router.post("/resumes/structured")
def structured(req: ResumeIn):
    """The uploaded resume laid out for the builder. Nothing is added; every value keeps its source lines."""
    _check()
    return {"resume": from_document(rebuild(req.resume)).model_dump()}


def structured_scores(resume: StructuredResume, job_text: str | None) -> dict:
    """Scores of a built resume, read back exactly as an uploaded file would be. Rules only: same input, same result."""
    text = to_text(resume)
    s = score_resume(text, use_llm=False)
    out = {"ats_compatibility": s["summary"]["ats_compatibility"], "resume_quality": s["summary"]["resume_quality"],
           "parsing": s["summary"]["parsing"], "categories": s["categories"], "text_lines": len(text.splitlines()),
           "version": s["version"], "weights_version": s["summary"]["weights_version"], "match": None}
    if job_text:
        m = analyze(text, job_text, use_llm=False)
        out["match"] = {"fit": m["fit_percent"], "must": m["must"], "nice": m["nice"], "counts": m["counts"]}
    return out


@router.post("/structured/scores")
def scores_of_structured(req: StructuredIn):
    _check()
    try:
        return structured_scores(req.resume, req.job.text if req.job else None)
    except Exception as exc:  # noqa: BLE001
        raise _fail("Scoring", exc)


class Answer(_In):
    requirement_id: str = Field(max_length=10)
    confirmed: bool
    detail: str = Field(default="", max_length=300)


class OptimizeIn(ResumeIn):
    job: JobIn | None = None
    answers: list[Answer] = Field(default_factory=list, max_length=30)
    max_iterations: int = Field(default=2, ge=1, le=3)


@router.post("/optimizations")
def optimize_start(req: OptimizeIn):
    """Starts a job-targeted optimisation and returns its id; progress comes from GET /v2/optimizations/{id}."""
    _check()
    from . import optimize
    try:
        from .saas.entitlements import job_hooks
        on_success, on_failure = job_hooks()
        jid = optimize.start(rebuild(req.resume), req.job.text if req.job else None,
                             [a.model_dump() for a in req.answers], req.max_iterations,
                             on_failure=on_failure, on_success=on_success)
    except RuntimeError:
        raise HTTPException(status_code=503, detail="Too many resumes are being optimised right now. Please try again in a minute.")
    return {"id": jid}


@router.get("/optimizations/{jid}")
def optimize_status(jid: str):
    _check()
    from . import optimize
    job = optimize.get(jid[:64])
    if not job:
        raise HTTPException(status_code=404, detail="This optimisation has expired. Please run it again.")
    return job


# --------------------------------------------------------------------------- #
# Export: editable Word file, and the check that any exported file kept the resume
# --------------------------------------------------------------------------- #
class DocxIn(_In):
    resume: StructuredResume
    style: dict = Field(default_factory=dict)


@router.post("/exports/docx")
def export_docx(req: DocxIn):
    """StructuredResume -> .docx (base64). The file is re-opened and compared with the resume before it is returned."""
    _check()
    import base64
    from pydantic import ValidationError
    from .export_docx import Style, build_docx, filename_for, validate_docx
    try:
        style = Style(**req.style)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=f"Design settings are out of range: {exc.errors()[0]['msg']}")
    try:
        data = build_docx(req.resume, style)
        check = validate_docx(data, req.resume, style)
    except Exception as exc:  # noqa: BLE001
        raise _fail("Word export", exc)
    return {"filename": filename_for(req.resume), "file_b64": base64.b64encode(data).decode("ascii"),
            "size": len(data), "validation": check}


@router.post("/exports/verify")
def export_verify(file: UploadFile = File(...), resume: str = Form(..., max_length=200_000)):
    """A downloaded PDF or DOCX, read back like an upload: is every line of the final resume in it, any blank pages,
    and the scores of what an ATS would actually read."""
    _check()
    import json
    from pydantic import ValidationError
    from .export_docx import compare
    try:
        final = StructuredResume.model_validate(json.loads(resume))
    except (ValueError, ValidationError):
        raise HTTPException(status_code=422, detail="The resume sent with the file isn't valid.")
    data = file.file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(status_code=413, detail="This file is too big. Please upload a resume under 5 MB.")
    try:
        r = parse_safely(file.filename or "", data, blank_pages=True)   # page walk stays in the limited process
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:  # noqa: BLE001
        raise _fail("Reading the export", exc)
    blank = 0
    pages = r.get("pages")
    if r["format"] == "pdf" and r.get("blank"):
        pages, blank = r["blank"]
    cmp = compare(final, r["text"])
    s = score_resume(r["text"], use_llm=False, method=r.get("method", "text"))
    scores = {"ats_compatibility": s["summary"]["ats_compatibility"], "resume_quality": s["summary"]["resume_quality"],
              "parsing": s["summary"]["parsing"], "categories": s["categories"],
              "text_lines": len(r["text"].splitlines()), "version": s["version"],
              "weights_version": s["summary"]["weights_version"], "match": None}
    return {"ok": cmp["ok"] and blank == 0, "format": r["format"], "pages": pages, "missing": cmp["missing"],
            "altered": cmp["altered"], "extra_pages_blank": blank, "scores": scores}
