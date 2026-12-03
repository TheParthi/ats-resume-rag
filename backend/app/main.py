"""
Resume AI — FastAPI backend entry point.

This file starts the API. Right now it only proves the server is alive.
In the next step we add the real endpoints (parse a resume, score it).

Terms:
- FastAPI  = the Python library that turns functions into web endpoints.
- endpoint = a URL the frontend can call (e.g. GET /health).
- CORS     = a browser rule that must allow React (a different address) to call us.
"""

import os
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, UploadFile, File, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from .parsing import extract_text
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

@asynccontextmanager
async def lifespan(_app: FastAPI):
    """On startup: begin indexing company career boards in a background thread
    (returns immediately — searches use whatever is indexed so far)."""
    if os.environ.get("COMPANY_INDEX", "1") != "0":  # 0 = skip (automated build checks)
        # In the background: loading the saved job list must not delay the first visitors.
        threading.Thread(target=ensure_company_index, daemon=True).start()
    yield


# Create the application object. `title`/`version` show up on the /docs page.
app = FastAPI(title="Resume AI", version="0.1.0", lifespan=lifespan)

# Public site only (RATE_LIMITS=1). Added before CORS so a "too many requests" answer
# still carries the headers the browser needs to show it.
if limits_enabled():
    app.add_middleware(UsageLimitMiddleware)

# Allow the React dev server to call this backend from the browser.
# (Vite's default address is 5173; we'll tighten this before production.)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        # Hosted website(s), comma-separated, e.g. ALLOWED_ORIGINS=https://landed.vercel.app
        *[o.strip().rstrip("/") for o in os.environ.get("ALLOWED_ORIGINS", "").split(",") if o.strip()],
    ],
    allow_methods=["*"],
    allow_headers=["*"],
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
    query: str
    resume_text: str | None = None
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
    resume_text: str | None = None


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
    resume_text: str
    location: str | None = None
    refresh: bool = False


@app.post("/jobs/recommend")
def jobs_recommend(req: JobRecommendRequest):
    """
    Jobs picked for a resume: target titles (one AI call) + skills (deterministic), a
    search per title, then strong / good / stretch buckets by skill fit. Cached 24 h per
    resume + location (refresh=true bypasses). Always 200; problems come back as ok=false.
    """
    return recommend(req.resume_text, req.location, req.refresh)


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
async def parse_resume(file: UploadFile = File(...)):
    """
    Accept an uploaded resume (PDF / DOCX / TXT) and return its extracted text
    plus metadata. This is Phase 1: everything else is built on this text.

    `UploadFile` is FastAPI's type for a file sent from a form/the browser.
    """
    data = await file.read()  # read the whole file into memory (resumes are small)

    if len(data) == 0:
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=400, detail="File too large (max 5 MB).")

    try:
        result = extract_text(file.filename, data)
    except ValueError as exc:
        # Unsupported type → 400 Bad Request with a clear message for the UI.
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:  # noqa: BLE001 - surface parsing failures cleanly
        raise HTTPException(status_code=422, detail=f"Could not read the file: {exc}")

    return result


class MatchRequest(BaseModel):
    """Body for POST /match. `resume_text` usually comes from /parse."""
    resume_text: str
    jd_text: str
    use_llm: bool = True  # set false to see the raw retrieval result (no LLM call)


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
        raise HTTPException(status_code=500, detail=f"Match failed: {exc}")


class ScoreRequest(BaseModel):
    """Body for POST /score. `resume_text` usually comes from /parse."""
    resume_text: str
    use_llm: bool = True  # set false to skip the AI suggestions (scores are still exact)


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
        return score_resume(req.resume_text, use_llm=req.use_llm)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"Scoring failed: {exc}")


class KeywordRequest(BaseModel):
    resume_text: str
    jd_text: str


@app.post("/keywords")
def keywords_endpoint(req: KeywordRequest):
    """Keyword-gap: which important JD keywords are present/missing in the resume."""
    if not req.resume_text.strip() or not req.jd_text.strip():
        raise HTTPException(status_code=400, detail="resume_text and jd_text are required.")
    try:
        return keyword_gap(req.resume_text, req.jd_text)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"Keyword analysis failed: {exc}")


class CoverLetterRequest(BaseModel):
    resume_text: str
    jd_text: str = ""
    tone: str = "professional"


@app.post("/cover-letter")
def cover_letter_endpoint(req: CoverLetterRequest):
    """Generate a tailored cover letter from the resume (+ optional JD)."""
    if not req.resume_text.strip():
        raise HTTPException(status_code=400, detail="resume_text is required.")
    try:
        return cover_letter(req.resume_text, req.jd_text, req.tone)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"Cover letter failed: {exc}")


class InterviewRequest(BaseModel):
    resume_text: str
    jd_text: str = ""


@app.post("/interview")
def interview_endpoint(req: InterviewRequest):
    """Generate tailored interview questions from the resume (+ optional JD)."""
    if not req.resume_text.strip():
        raise HTTPException(status_code=400, detail="resume_text is required.")
    try:
        return interview_prep(req.resume_text, req.jd_text)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"Interview prep failed: {exc}")


@app.get("/llm/status")
def llm_status():
    """
    Cheap config check (no AI call, no cost): is a key present and which model
    would we use? Use this first to confirm your .env is set up correctly.
    """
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
    try:
        reply = ask_llm("Reply with exactly one word: pong")
        return {"ok": True, "model": resolve_model(), "reply": reply}
    except LLMError as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@app.get("/news")
def news(location: str | None = None, refresh: bool = False):
    """Pulse: live job-market + tech news and discussions (cached 45 min per location). Always 200."""
    return get_news(location, refresh)
