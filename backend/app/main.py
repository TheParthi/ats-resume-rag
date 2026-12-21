"""
Resume AI — FastAPI backend entry point.

This file starts the API. Right now it only proves the server is alive.
In the next step we add the real endpoints (parse a resume, score it).

Terms:
- FastAPI  = the Python library that turns functions into web endpoints.
- endpoint = a URL the frontend can call (e.g. GET /health).
- CORS     = a browser rule that must allow React (a different address) to call us.
"""

import logging
import os
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, UploadFile, File, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from .parsing import parse_safely
from .resume.structure import analyze_text, overview
from .llm import ask_llm, LLMError, key_configured, resolve_model, PROVIDER
from .matching import analyze
from .scoring import score_resume
from .keyword_gap import keyword_gap
from .cover_letter import cover_letter
from .interview import interview_prep
from .stories import get_stories
from .news import get_news
from .jobs import search_jobs, summarize_job
from .careerjet import set_end_user as careerjet_end_user
from .company_boards import ensure_started as ensure_company_index
from .job_recommend import recommend, check_status
from .limits import UsageLimitMiddleware, enabled as limits_enabled
from .api_v2 import router as v2_router
from .saas import wiring as saas

@asynccontextmanager
async def lifespan(_app: FastAPI):
    """On startup: begin indexing company career boards in a background thread
    (returns immediately — searches use whatever is indexed so far)."""
    if os.environ.get("COMPANY_INDEX", "1") != "0":  # 0 = skip (automated build checks)
        # In the background: loading the saved job list must not delay the first visitors.
        threading.Thread(target=ensure_company_index, daemon=True).start()
    saas.startup()       # accounts, allowances and admin settings (SQLite in backend/data)
    yield
    saas.shutdown()


# Create the application object. `title`/`version` show up on the /docs page.
# On the public site the API's own documentation pages are off.
_docs = {"docs_url": None, "redoc_url": None, "openapi_url": None} if limits_enabled() else {}
app = FastAPI(title="Resume AI", version="0.1.0", lifespan=lifespan, **_docs)
log = logging.getLogger("uvicorn.error")

# Longest accepted texts. A resume has under 10,000 characters; a job description under 15,000.
RESUME_MAX, JD_MAX = 60_000, 40_000
AI_DOWN = "The AI service is busy right now. Please try again in a minute."


def _failed(what: str, exc: Exception) -> HTTPException:
    """Plain message for the visitor; the details go to the server log (never the resume)."""
    log.warning("%s failed: %s", what, type(exc).__name__)
    if isinstance(exc, LLMError):
        return HTTPException(status_code=503, detail=AI_DOWN)
    return HTTPException(status_code=500, detail=f"{what} isn't working right now. Please try again in a minute.")

# Accounts, allowances, payments and /admin: the gate sits inside the rate limiter and CORS.
saas.install(app)

# Public site only (RATE_LIMITS=1). Added before CORS so a "too many requests" answer
# still carries the headers the browser needs to show it.
if limits_enabled():
    app.add_middleware(UsageLimitMiddleware)

@app.exception_handler(RequestValidationError)
async def invalid_request(_request: Request, exc: RequestValidationError):
    """One readable sentence instead of FastAPI's technical list."""
    kinds = {e.get("type") for e in exc.errors()}
    text = "This text is too long. Please shorten it and try again." if "string_too_long" in kinds else "This request isn't valid."
    return JSONResponse(status_code=422, content={"detail": text})


app.include_router(v2_router)

# Allow the React dev server to call this backend from the browser.
# (Vite's default address is 5173; we'll tighten this before production.)
DEV_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173",
               "http://localhost:5174", "http://localhost:4174"]   # dev server / preview on this computer


def cors_origins() -> list[str]:
    """Hosted site(s) from ALLOWED_ORIGINS (comma-separated). The localhost dev origins are allowed only while the site
    itself is not served over HTTPS (APP_BASE_URL), so a staging or production server never trusts a page on localhost."""
    hosted = [o.strip().rstrip("/") for o in os.environ.get("ALLOWED_ORIGINS", "").split(",") if o.strip()]
    public = os.environ.get("APP_BASE_URL", "").strip().lower().startswith("https://")
    return hosted if public else DEV_ORIGINS + hosted


app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins(),
    allow_methods=["*"],
    allow_headers=["*"],
    allow_credentials=True,     # the sign-in cookie, when the site and the API are on different ports locally
)


@app.get("/")
def root():
    """A friendly message at the base URL."""
    return {"name": "Resume AI", "status": "running", "docs": "/docs"}


@app.get("/health")
def health():
    """
    A tiny 'is the server up?' check. Front-ends and hosting platforms
    ping an endpoint like this to confirm the backend is alive.
    """
    return {"status": "ok"}


@app.get("/stories")
def stories():
    """
    Career Stories: a free, credited feed of career/job-search articles from
    dev.to plus a daily resume tip. It refreshes once per UTC day and never
    errors out — if dev.to is unreachable it still returns today's tip.
    """
    return get_stories()


class JobSearchRequest(BaseModel):
    """Body for POST /jobs/search. `resume_text` (optional) usually comes from /parse."""
    query: str = Field(max_length=300)
    resume_text: str | None = Field(default=None, max_length=RESUME_MAX)
    remote_only: bool = False
    limit: int = 40
    quick: bool = False   # answer in ~3 s with what's ready (reply says "partial")


@app.post("/jobs/search")
def jobs_search(req: JobSearchRequest, request: Request):
    """
    Live job search across free job boards (Remotive, Arbeitnow, Jobicy, RemoteOK,
    Himalayas, The Muse, HN Who's Hiring; Adzuna/Jooble/Careerjet if keys are set). If a
    resume is given, jobs get a 0-100 match from local embeddings. Never errors:
    failed boards are listed in "sources" with ok=false.
    """
    # Careerjet's API requires the searching user's IP + browser user agent (only these).
    careerjet_end_user(request.client.host if request.client else None,
                       request.headers.get("user-agent"))
    return search_jobs(req.query, req.resume_text, req.remote_only, req.limit, quick=req.quick)


class JobSummaryRequest(BaseModel):
    """Body for POST /jobs/summarize. `id` comes from a /jobs/search result."""
    id: str
    resume_text: str | None = Field(default=None, max_length=RESUME_MAX)


@app.post("/jobs/summarize")
def jobs_summarize(req: JobSummaryRequest):
    """
    Full description + AI summary of one job from a recent search (ids stay valid
    for 12 hours). With resume_text it also returns a deterministic "fit": which
    must-have / tech-stack items appear in the resume. Always 200; problems are
    reported as ok=false + error (unknown/expired id, AI unavailable).
    """
    return summarize_job(req.id, req.resume_text)


class JobRecommendRequest(BaseModel):
    """Body for POST /jobs/recommend."""
    resume_text: str = Field(max_length=RESUME_MAX)
    location: str | None = None
    refresh: bool = False
    stage: str | None = Field(default=None, max_length=30)   # the person's answer to the stage question


@app.post("/jobs/recommend")
def jobs_recommend(req: JobRecommendRequest):
    """
    Jobs picked for a resume: target titles (one AI call) + skills (deterministic), a
    search per title, then strong / good / stretch buckets by skill fit. Cached 24 h per
    resume + location (refresh=true bypasses). Always 200; problems come back as ok=false.
    """
    from .recommend_stage import arrange
    out = recommend(req.resume_text, req.location, req.refresh)
    return arrange(out, req.resume_text, req.stage) if out.get("ok") else {**out, "sections": []}


class JobStatusItem(BaseModel):
    id: str | None = None
    url: str


class JobStatusRequest(BaseModel):
    """Body for POST /jobs/status (at most 30 jobs are checked)."""
    jobs: list[JobStatusItem]


@app.post("/jobs/status")
def jobs_status(req: JobStatusRequest):
    """Is each posting still open? open / closed / unknown with a reason. Always 200."""
    return check_status([j.model_dump() for j in req.jobs[:30]])


# Reject files larger than this many bytes (5 MB is plenty for a resume).
MAX_UPLOAD_BYTES = 5 * 1024 * 1024


@app.post("/parse")
def parse_resume(file: UploadFile = File(...)):
    """
    Read an uploaded resume (PDF / DOCX / TXT): its text, what was found in it, and warnings
    about anything that can't be read reliably. The file is read in a separate, limited process
    and never saved.
    """
    data = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="This file is too big. Please upload a resume under 5 MB.")
    try:
        result = parse_safely(file.filename or "", data)
    except ValueError as exc:                              # written for the visitor
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:  # noqa: BLE001
        raise _failed("Reading resumes", exc)
    details = overview(analyze_text(result["text"], result["links"]))
    result["warnings"] += details.pop("warnings")
    return {**result, "details": details}


class MatchRequest(BaseModel):
    """Body for POST /match. `resume_text` usually comes from /parse."""
    resume_text: str = Field(max_length=RESUME_MAX)
    jd_text: str = Field(max_length=JD_MAX)
    use_llm: bool = True  # false = plain rules only


@app.post("/match")
def match_resume(req: MatchRequest):
    """
    Phase 2: compare a resume against a job description and return each
    requirement as MATCHED / PARTIAL / MISSING, with evidence and (if use_llm)
    an LLM-written reason. Embedding retrieval is local/free; the LLM judge is
    ONE call for the whole JD.
    """
    if not req.resume_text.strip() or not req.jd_text.strip():
        raise HTTPException(status_code=400, detail="Both resume_text and jd_text are required.")
    try:
        return analyze(req.resume_text, req.jd_text, use_llm=req.use_llm)
    except Exception as exc:  # noqa: BLE001 - surface failures cleanly to the UI
        raise _failed("Job matching", exc)


class ScoreRequest(BaseModel):
    """Body for POST /score. `resume_text` usually comes from /parse."""
    resume_text: str = Field(max_length=RESUME_MAX)
    use_llm: bool = True  # false = no writing suggestions (the scores are the same)
    warnings: list[str] | None = Field(default=None, max_length=30)  # codes /parse gave for the file
    pages: int | None = None


@app.post("/score")
def score_resume_endpoint(req: ScoreRequest):
    """
    Score a resume on its own — NO job description required. Returns an overall
    ATS score plus a transparent per-category breakdown (contact, sections,
    length, impact, ATS readability) and, if use_llm, a few AI suggestions.
    """
    if not req.resume_text.strip():
        raise HTTPException(status_code=400, detail="resume_text is required.")
    try:
        return score_resume(req.resume_text, use_llm=req.use_llm, warnings=req.warnings, pages=req.pages)
    except Exception as exc:  # noqa: BLE001
        raise _failed("Scoring", exc)


class KeywordRequest(BaseModel):
    resume_text: str = Field(max_length=RESUME_MAX)
    jd_text: str = Field(max_length=JD_MAX)


@app.post("/keywords")
def keywords_endpoint(req: KeywordRequest):
    """Keyword-gap: which important JD keywords are present/missing in the resume."""
    if not req.resume_text.strip() or not req.jd_text.strip():
        raise HTTPException(status_code=400, detail="resume_text and jd_text are required.")
    try:
        return keyword_gap(req.resume_text, req.jd_text)
    except Exception as exc:  # noqa: BLE001
        raise _failed("Keyword analysis", exc)


class CoverLetterRequest(BaseModel):
    resume_text: str = Field(max_length=RESUME_MAX)
    jd_text: str = Field(default="", max_length=JD_MAX)
    tone: str = Field(default="professional", max_length=40)


@app.post("/cover-letter")
def cover_letter_endpoint(req: CoverLetterRequest):
    """Generate a tailored cover letter from the resume (+ optional JD)."""
    if not req.resume_text.strip():
        raise HTTPException(status_code=400, detail="resume_text is required.")
    try:
        return cover_letter(req.resume_text, req.jd_text, req.tone)
    except Exception as exc:  # noqa: BLE001
        raise _failed("The cover letter", exc)


class InterviewRequest(BaseModel):
    resume_text: str = Field(max_length=RESUME_MAX)
    jd_text: str = Field(default="", max_length=JD_MAX)


@app.post("/interview")
def interview_endpoint(req: InterviewRequest):
    """Generate tailored interview questions from the resume (+ optional JD)."""
    if not req.resume_text.strip():
        raise HTTPException(status_code=400, detail="resume_text is required.")
    try:
        return interview_prep(req.resume_text, req.jd_text)
    except Exception as exc:  # noqa: BLE001
        raise _failed("Interview preparation", exc)


@app.get("/llm/status", include_in_schema=False)
def llm_status():
    """
    Cheap config check (no AI call, no cost): is a key present and which model
    would we use? Use this first to confirm your .env is set up correctly.
    """
    if limits_enabled():
        raise HTTPException(status_code=404)
    info = {"provider": PROVIDER, "key_configured": key_configured()}
    if info["key_configured"]:
        try:
            info["model"] = resolve_model()
        except LLMError as exc:
            info["model_error"] = str(exc)
    return info


@app.get("/llm/ping")
def llm_ping():
    """
    Real end-to-end test: sends a tiny prompt to Gemini using your key and
    returns its reply. A successful 'pong' proves the whole AI path works.
    """
    if limits_enabled():
        raise HTTPException(status_code=404)
    try:
        reply = ask_llm("Reply with exactly one word: pong")
        return {"ok": True, "model": resolve_model(), "reply": reply}
    except LLMError as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@app.get("/news")
def news(location: str | None = None, refresh: bool = False):
    """Pulse: live job-market + tech news and discussions (cached 45 min per location). Always 200."""
    return get_news(location, refresh)
