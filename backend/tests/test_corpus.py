"""Extraction quality on the 40 synthetic resumes (tests/corpus). The thresholds are the measured
results of 4 December 2026, so any drop fails the build. Synthetic resumes are easier than real ones."""
import pytest

from tests.corpus.evaluate import evaluate

BASELINE = {"name": 1.0, "email": 1.0, "phone": 1.0, "city": 1.0, "degree_level": 1.0, "sections": 1.0,
            "jobs (company + dates)": 1.0, "job dates": 1.0, "skills": 1.0}


@pytest.fixture(scope="module")
def report():
    return evaluate()[0]


@pytest.mark.parametrize("field", BASELINE)
def test_no_drop_in_extraction(report, field):
    assert report[field]["f1"] >= BASELINE[field] - 1e-9, report[field]


# Phase 2: scans (text recognition) and real two-column layouts. Measured 4 Dec 2026: every field 1.0
# on this set, and 99.4-100% of facts on an unseen set generated with another seed.
HARD_BASELINE = {f: 1.0 for f in BASELINE}


@pytest.fixture(scope="module")
def hard_report():
    return evaluate("hard")[0]


@pytest.mark.parametrize("field", HARD_BASELINE)
def test_no_drop_on_scans_and_columns(hard_report, field):
    assert hard_report[field]["f1"] >= HARD_BASELINE[field] - 1e-9, hard_report[field]
