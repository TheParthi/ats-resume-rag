"""
Calibrates the two composite weights in app/score_weights.json on labelled better/worse pairs.

There is no public set of real resumes with real ATS outcomes, so the labels are constructed: each synthetic
corpus resume is paired with copies made worse in one known way, and the "better" one must score higher.

  ats_compatibility pairs (the reading gets harder):  headings removed · contact line removed ·
                                                      everything joined into one paragraph · dates removed
  resume_quality pairs (the content gets weaker):     numbers removed from bullets · bullets replaced by vague
                                                      duties ("Responsible for tasks") · half the bullets dropped

For each composite the weight of its first part is searched over 0.05..0.95 and the value with the best pairwise
ranking accuracy is kept (ties → the value closest to the current weight, so nothing moves without evidence).
Half the resumes tune, the other half test; both accuracies are printed. This calibrates the weights to these
constructed preferences only; it says nothing about any real ATS product.

Run:  venv/Scripts/python.exe -m tests.corpus.calibrate          (report only)
      venv/Scripts/python.exe -m tests.corpus.calibrate --write  (also save the chosen weights, new version id)
"""
from __future__ import annotations

import json
import os
import re
import sys

from app.parsing import extract_text
from app.scoring import WEIGHTS, score_resume

HERE = os.path.dirname(__file__)
WEIGHTS_FILE = os.path.join(HERE, "..", "..", "app", "score_weights.json")
_BUL = re.compile(r"^\s*[•\-*▪●]\s+")
_HEAD = re.compile(r"(?i)^\s*(summary|profile|experience|work experience|employment|skills|technical skills|education|projects|"
                   r"certifications|achievements|languages)\s*:?\s*$")
_DATE = re.compile(r"(?i)\b(?:(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s*)?(?:19|20)\d\d\b|\bpresent\b")


def worse_ats(text: str) -> dict[str, str]:
    lines = text.splitlines()
    return {
        "no_headings": "\n".join(l for l in lines if not _HEAD.match(l)),
        "no_contact": "\n".join(l for l in lines if not re.search(r"@|\+?\d[\d ]{8,}", l)),
        "one_paragraph": " ".join(l.strip() for l in lines if l.strip()),
        "no_dates": _DATE.sub("", text),
    }


def worse_quality(text: str) -> dict[str, str]:
    lines = text.splitlines()
    bullets = [i for i, l in enumerate(lines) if _BUL.match(l)]
    if len(bullets) < 2:
        return {}
    vague = list(lines)
    for i in bullets:
        vague[i] = "• Responsible for day to day tasks and other duties."
    half = [l for i, l in enumerate(lines) if i not in bullets[len(bullets) // 2:]]
    return {
        "no_numbers": "\n".join(re.sub(r"\d+(?:[.,]\d+)?\s*%?", "", l) if _BUL.match(l) else l for l in lines),
        "vague_bullets": "\n".join(vague),
        "half_bullets": "\n".join(half),
    }


def _cats(text: str) -> dict[str, float | None]:
    s = score_resume(text, use_llm=False)
    return {c["name"]: c["score"] for c in s["categories"]}


def _combo(c: dict, parts: list[str], w: float) -> float | None:
    a, b = c.get(parts[0]), c.get(parts[1])
    if a is None and b is None:
        return None
    if a is None or b is None:
        return a if b is None else b
    return w * a + (1 - w) * b


def _accuracy(pairs, parts, w) -> float | None:
    won = n = 0
    for good, bad in pairs:
        g, b = _combo(good, parts, w), _combo(bad, parts, w)
        if g is None or b is None:
            continue
        n += 1
        won += 1 if g > b else 0.5 if g == b else 0
    return won / n if n else None


def main(write: bool) -> dict:
    files = sorted(os.listdir(os.path.join(HERE, "files")))
    data = {"ats_compatibility": ([], []), "resume_quality": ([], [])}
    for k, name in enumerate(files):
        raw = open(os.path.join(HERE, "files", name), "rb").read()
        text = extract_text(name, raw)["text"]
        base = _cats(text)
        split = k % 2                                      # 0 = tune, 1 = test
        for bad in worse_ats(text).values():
            data["ats_compatibility"][split].append((base, _cats(bad)))
        for bad in worse_quality(text).values():
            data["resume_quality"][split].append((base, _cats(bad)))
    report, chosen = {}, dict(WEIGHTS)
    for comp, (tune, test) in data.items():
        parts = list(WEIGHTS[comp])
        cur = WEIGHTS[comp][parts[0]]
        grid = [round(x / 100, 2) for x in range(5, 96, 5)]
        scored = [(w, _accuracy(tune, parts, w)) for w in grid]
        best_acc = max(a for _, a in scored if a is not None)
        best = min((w for w, a in scored if a == best_acc), key=lambda w: abs(w - cur))
        report[comp] = {"parts": parts, "current": cur, "chosen": best, "pairs_tune": len(tune), "pairs_test": len(test),
                        "tune_accuracy_current": _accuracy(tune, parts, cur), "tune_accuracy_chosen": best_acc,
                        "test_accuracy_current": _accuracy(test, parts, cur), "test_accuracy_chosen": _accuracy(test, parts, best)}
        chosen[comp] = {parts[0]: best, parts[1]: round(1 - best, 2)}
    if write and any(r["chosen"] != r["current"] for r in report.values()):
        old = WEIGHTS["version"]
        chosen["version"] = old.rsplit("-", 1)[0] + "-" + str(int(old.rsplit("-", 1)[1]) + 1)
        with open(WEIGHTS_FILE, "w", encoding="utf-8") as f:
            json.dump(chosen, f, indent=1)
        report["written_version"] = chosen["version"]
    return report


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    out = main("--write" in sys.argv)
    print(json.dumps(out, indent=1))
    with open(os.path.join(HERE, "calibration_report.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)
