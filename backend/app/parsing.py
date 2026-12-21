"""
Uploaded file -> text, with warnings about anything that could not be read reliably.

extract_text() does the reading. parse_safely() does the same in a separate process with a
time and memory limit: the website uses that one, so a harmful or very heavy file can't slow
down or stop the site for everyone else.
"""
from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
import threading
from pathlib import Path

MAX_CHARS = 60_000             # about 10,000 words; a resume has under 2,000
TIME_LIMIT = 60                # seconds; a scanned PDF needs text recognition (about 10-20 s)
MEMORY_LIMIT = 700 * 1024 * 1024
_workers = threading.BoundedSemaphore(2)

UNSUPPORTED = "Please upload a PDF, DOCX or TXT file."


def _kind(filename: str, data: bytes) -> str:
    """The real type, from the content. The name only decides between text and unknown."""
    if not data:
        raise ValueError("The uploaded file is empty.")
    if data[:1024].find(b"%PDF-") != -1:
        return "pdf"
    if data[:2] == b"PK":
        return "docx"
    if data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        raise ValueError("This is an old or protected Word file. Open it in Word, remove any password, "
                         "and save it as DOCX.")
    if str(filename).lower().endswith((".txt", ".text", ".md")):
        return "txt"
    if str(filename).lower().endswith((".pdf", ".docx")):
        raise ValueError("This file is damaged and can't be opened. Please save it again and retry.")
    raise ValueError(f"This file type isn't supported. {UNSUPPORTED}")


def _decode(data: bytes) -> str:
    for bom, enc in ((b"\xef\xbb\xbf", "utf-8-sig"), (b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16")):
        if data.startswith(bom):
            return data.decode(enc, errors="replace")
    sample = data[:400]
    if len(sample) >= 8 and sample[1::2].count(0) > 0.6 * len(sample[1::2]):
        return data.decode("utf-16-le", errors="replace")
    if len(sample) >= 8 and sample[0::2].count(0) > 0.6 * len(sample[0::2]):
        return data.decode("utf-16-be", errors="replace")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


_LIGATURES = str.maketrans({"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl",
                            " ": " ", "​": "", "﻿": "", "­": ""})


def _clean(line: str) -> str:
    line = line.translate(_LIGATURES)
    line = re.sub(r"^[●▪◦‣⁃➢]\s*", "• ", line)
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f-]", "", line).rstrip()


def extract_text(filename: str, data: bytes) -> dict:
    """Text plus metadata and warnings. Raises ValueError with a message for the visitor."""
    kind = _kind(filename, data)
    try:
        if kind == "pdf":
            from .resume.pdf_reader import read_pdf
            doc = read_pdf(data)
        elif kind == "docx":
            from .resume.docx_reader import read_docx
            doc = read_docx(data)
    except ValueError:
        raise
    except Exception as exc:  # noqa: BLE001 - any other failure inside a broken file
        raise ValueError(f"This {'PDF' if kind == 'pdf' else 'Word file'} is damaged and can't be read. "
                         "Please save it again and retry.") from exc
    if kind == "txt":
        doc = {"lines": [[{"text": t, "where": "body"} for t in _decode(data).splitlines()]],
               "pages": None, "hidden": [], "links": [], "warnings": [], "pictures": 0}

    text = "\n\n".join("\n".join(_clean(l["text"]) for l in page) for page in doc["lines"])
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    warnings = list(doc["warnings"])
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS]
        warnings.append(("too_long", "The document is very long, so only the first part was read."))
    hidden = [t for t in doc["hidden"] if len(re.sub(r"\W", "", t)) >= 3]
    if hidden:
        warnings.append(("hidden_text", "The file contains text people can't see. It was ignored: "
                         f"“{' '.join(hidden)[:90]}”"))
    words = text.split()
    needs_ocr = kind == "pdf" and len(words) < 30 and doc["pictures"] > 0
    method = "text"
    if needs_ocr:
        try:
            from .resume.ocr import read_scanned
            scan = read_scanned(data)
            ocr_text = "\n\n".join("\n".join(_clean(l["text"]) for l in page) for page in scan["lines"]).strip()
        except Exception:  # noqa: BLE001 - recognition failing must not lose the upload
            scan, ocr_text = None, ""
        if len(ocr_text.split()) >= 30:
            text, words, method, needs_ocr = ocr_text[:MAX_CHARS], ocr_text.split(), "ocr", False
            warnings = [w for w in warnings if w[0] != "two_columns"] + scan["warnings"]
        else:
            warnings.append(("scanned", "This PDF is a picture of a resume and its text couldn't be read clearly. "
                             "Upload a PDF or DOCX saved from Word or Google Docs."))
    elif len(words) < 30 and not any(c == "damaged" for c, _ in warnings):
        warnings.append(("little_text", "Very little text was found in this file."))
    return {
        "filename": filename,
        "format": kind,
        "pages": doc["pages"],
        "char_count": len(text),
        "word_count": len(words),
        "needs_ocr": needs_ocr,
        "method": method,
        "text": text,
        "links": list(dict.fromkeys(doc["links"]))[:20],
        "warnings": [{"code": c, "message": m} for c, m in warnings],
    }


# --------------------------------------------------------------------------- #
# Isolated reading
# --------------------------------------------------------------------------- #
def _limit_memory() -> None:                               # runs in the child (Linux only)
    import resource
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY_LIMIT, MEMORY_LIMIT))


def parse_safely(filename: str, data: bytes, blank_pages: bool = False) -> dict:
    """extract_text() in its own process, stopped if it takes too long or too much memory.
    blank_pages=True also counts blank PDF pages there (result["blank"] = [pages, blank]): walking pages and
    drawings is unbounded work that must never run inside the web process."""
    _kind(filename, data)                                  # cheap refusals need no process
    if not _workers.acquire(timeout=TIME_LIMIT):
        raise ValueError("The site is busy reading other resumes. Please try again in a minute.")
    try:
        done = subprocess.run(
            [sys.executable, "-m", "app.parsing"], capture_output=True, timeout=TIME_LIMIT,
            input=json.dumps({"name": str(filename)[:200], "data": base64.b64encode(data).decode(),
                              "blank_pages": bool(blank_pages)}).encode(),
            cwd=Path(__file__).resolve().parent.parent,
            # One math thread: numpy's OpenBLAS reserves memory per CPU core, and on a 16-core machine that alone
            # exceeds MEMORY_LIMIT, so every upload failed as "too complex" (found on local Docker staging, 10D).
            env={**os.environ, "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"},
            preexec_fn=None if os.name == "nt" else _limit_memory)
        out = json.loads(done.stdout.decode("utf-8")) if done.returncode == 0 else {}
    except (subprocess.TimeoutExpired, ValueError):
        out = {}
    finally:
        _workers.release()
    if "error" in out:
        raise ValueError(out["error"])
    if "ok" not in out:
        raise ValueError("This file is too complex to read. Please save it again as a simple PDF or DOCX.")
    return out["ok"]


if __name__ == "__main__":
    job = json.loads(sys.stdin.buffer.read())
    try:
        import fitz
        fitz.TOOLS.mupdf_display_errors(False)
        raw = base64.b64decode(job["data"])
        result = {"ok": extract_text(job["name"], raw)}
        if job.get("blank_pages") and result["ok"].get("format") == "pdf":
            from .export_docx import blank_pdf_pages
            result["ok"]["blank"] = list(blank_pdf_pages(raw))
    except ValueError as exc:
        result = {"error": str(exc)}
    sys.stdout.buffer.write(json.dumps(result).encode("utf-8"))
