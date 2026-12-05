"""Agreement between the matcher and the labels in match_pairs.py.
python -m tests.corpus.match_eval [ai]"""
from __future__ import annotations

import sys

from app.matching import analyze
from tests.corpus.match_pairs import PAIRS

AS_LABEL = {"MATCHED": "met", "PARTIAL": "partly", "UNVERIFIED": "partly", "MISSING": "not"}


def evaluate(use_llm: bool = False) -> tuple[float, list]:
    agree, total, wrong = 0, 0, []
    for k, (resume, jd, labels) in enumerate(PAIRS):
        found = {q["requirement"].lower(): q["status"] for q in analyze(resume, jd, use_llm=use_llm)["requirements"]}
        for need, want in labels.items():
            got = found.get(need.lower())
            if got is None:                                # named a little differently, e.g. "ICU" for "ICU experience"
                words = set(need.lower().split())
                got = next((s for n, s in found.items() if set(n.split()) <= words or words <= set(n.split())), None)
            got_label = AS_LABEL.get(got, "not found")
            total += 1
            if got_label == want:
                agree += 1
            else:
                wrong.append((k, need, want, got_label))
    return agree / total, wrong


if __name__ == "__main__":
    share, wrong = evaluate("ai" in sys.argv[1:])
    print(f"agreement {share:.1%} ({len(wrong)} disagreements)")
    for w in wrong:
        print("  pair", *w)
