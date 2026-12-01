"""
Resume AI — FastAPI backend entry point.

This file starts the API. Right now it only proves the server is alive.
In the next step we add the real endpoints (parse a resume, score it).

Terms:
- FastAPI  = the Python library that turns functions into web endpoints.
- endpoint = a URL the frontend can call (e.g. GET /health).
- CORS     = a browser rule that must allow React (a different address) to call us.
"""

from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from .parsing import extract_text
from .llm import ask_llm, LLMError, key_configured, resolve_model, PROVIDER
from .matching import analyze

# Create the application object. `title`/`version` show up on the /docs page.
app = FastAPI(title="Resume AI", version="0.1.0")

# Allow the React dev server to call this backend from the browser.
# (Vite's default address is 5173; we'll tighten this before production.)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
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
