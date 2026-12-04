"""A quick search must not wait for slow job sites, and must not fetch them twice."""
import time

from app import company_boards, jobs, jsearch


def test_quick_then_full(monkeypatch):
    calls = []

    def board(name, delay):
        def fetch(ctx):
            calls.append(name)
            time.sleep(delay)
            return [jobs._job(source=name, source_url="https://x.test", title=f"Python Developer {name}",
                              company=name, location="Chennai, India", remote=False, salary=None,
                              posted=None, url=f"https://x.test/{name}", tags=[], text="Python")]
        return fetch

    monkeypatch.setattr(jobs, "SOURCES", [("Fast", "u", board("Fast", 0), ()),
                                          ("Slow", "u", board("Slow", 1.0), ())])
    monkeypatch.setattr(jobs, "QUICK_WAIT", 0.3)
    monkeypatch.setattr(jobs, "parse_query", lambda q: {"keywords": "python developer", "location": None,
                                                        "remote": None, "level": None})
    monkeypatch.setattr(jsearch, "configured", lambda: False)
    monkeypatch.setattr(company_boards, "search_index", lambda *a: ([], []))

    board("warm-up", 0)(None)          # the first call compiles patterns, which takes a moment
    calls.clear()
    t = time.time()
    quick = jobs.search_jobs("python developer quicktest", quick=True)
    assert time.time() - t < 0.9
    assert quick["partial"] is True and [j["company"] for j in quick["jobs"]] == ["Fast"]

    full = jobs.search_jobs("python developer quicktest")
    assert full["partial"] is False and {j["company"] for j in full["jobs"]} == {"Fast", "Slow"}
    assert sorted(calls) == ["Fast", "Slow"]          # the background fetch was reused
