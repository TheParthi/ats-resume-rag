"""
Reads every test resume with the real reader and compares the result with the correct answers.
python -m tests.corpus.evaluate   prints precision, recall and F1 per field.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from app.models import build
from app.parsing import extract_text
from app.resume.structure import analyze_text
from app.skills import listed_skills

HERE = Path(__file__).parent


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s or "")


def actual(path: Path) -> dict:
    r = extract_text(path.name, path.read_bytes())
    doc = build(r["text"], fmt=r["format"], links=r["links"], warnings=r["warnings"], method=r.get("method", "text"))
    res = analyze_text(r["text"])
    v = lambda k: doc.contact[k].value if doc.contact.get(k) else ""
    return {"name": v("name"), "email": v("email"), "phone": v("phone"), "city": v("location").split(",")[0],
            "jobs": [{"company": j.company, "start": j.start, "end": j.end} for j in doc.experience],
            "skills": sorted(listed_skills(res)), "degree_level": max((e.level for e in doc.education), default=0),
            "sections": sorted(set(doc.section_order))}


def compare(want: dict, got: dict) -> dict:
    """Per field: (true positives, false positives, false negatives)."""
    out = {}
    for f in ("name", "email", "city"):
        w, g = want[f].lower(), got[f].lower()
        out[f] = (int(bool(w) and w == g), int(bool(g) and w != g), int(bool(w) and w != g))
    w, g = _digits(want["phone"]), _digits(got["phone"])
    out["phone"] = (int(bool(w) and w == g), int(bool(g) and w != g), int(bool(w) and w != g))
    out["degree_level"] = (int(want["degree_level"] == got["degree_level"]), int(want["degree_level"] != got["degree_level"]),
                           int(want["degree_level"] != got["degree_level"]))
    for f in ("skills", "sections"):
        w, g = set(want[f]), set(got[f])
        out[f] = (len(w & g), len(g - w), len(w - g))
    key = lambda j: (j["company"].lower(), j["start"], j["end"])
    w, g = {key(j) for j in want["jobs"]}, {key(j) for j in got["jobs"]}
    out["jobs (company + dates)"] = (len(w & g), len(g - w), len(w - g))
    w, g = {(j["start"], j["end"]) for j in want["jobs"]}, {(j["start"], j["end"]) for j in got["jobs"]}
    out["job dates"] = (len(w & g), len(g - w), len(w - g))
    return out


SETS = {"main": ("expected.json", "files"), "hard": ("expected_hard.json", "files_hard")}


def evaluate(which: str = "main", layouts: set[str] | None = None) -> tuple[dict, list]:
    answers, folder = SETS[which]
    truth = json.loads((HERE / answers).read_text(encoding="utf-8"))
    totals: dict[str, list[int]] = {}
    misses = []
    for name, want in truth.items():
        if layouts and want["layout"] not in layouts:
            continue
        got = actual(HERE / folder / name)
        for field, (tp, fp, fn) in compare(want, got).items():
            t = totals.setdefault(field, [0, 0, 0])
            t[0] += tp; t[1] += fp; t[2] += fn
            if fp or fn:
                misses.append((name, field))
    report = {}
    for field, (tp, fp, fn) in totals.items():
        p = tp / (tp + fp) if tp + fp else 1.0
        r = tp / (tp + fn) if tp + fn else 1.0
        report[field] = {"precision": round(p, 3), "recall": round(r, 3), "f1": round(2 * p * r / (p + r) if p + r else 0, 3),
                         "tp": tp, "fp": fp, "fn": fn}
    return report, misses


if __name__ == "__main__":
    import sys
    which = sys.argv[1] if len(sys.argv) > 1 else "main"
    only = set(sys.argv[2].split(",")) if len(sys.argv) > 2 else None
    rep, miss = evaluate(which, only)
    for f, m in rep.items():
        print(f"{f:24} precision {m['precision']:.3f}  recall {m['recall']:.3f}  F1 {m['f1']:.3f}  (tp {m['tp']}, fp {m['fp']}, fn {m['fn']})")
    print(len(miss), "field errors:", miss[:30])
