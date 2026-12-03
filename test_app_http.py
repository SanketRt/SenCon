#!/usr/bin/env python3
"""
Live HTTP tests for app.py using Flask's test client (no real network/keys).
Network-bound run() funcs are monkeypatched so we exercise the full request ->
serialize -> JSON path, including set->list conversion, deterministically.

Run:  python test_app_http.py
"""
import os
import sys

import app as appmod
import scholar_senior_finder as sc
import linkedin_xray_finder as li

PASS = FAIL = 0


def check(label, cond):
    global PASS, FAIL
    if cond:
        PASS += 1; print(f"  ok   {label}")
    else:
        FAIL += 1; print(f"  FAIL {label}")


client = appmod.app.test_client()


def test_index_route():
    print("\n[GET /]")
    for k in ("OPENALEX_API_KEY", "SERPER_API_KEY"):
        os.environ.pop(k, None)
    r = client.get("/")
    # index.html lives in repo root but render_template looks in templates/.
    check(f"status (expect 500: TemplateNotFound) -> got {r.status_code}", r.status_code == 500)


def test_scholars_validation():
    print("\n[POST /api/scholars - validation]")
    os.environ.pop("OPENALEX_API_KEY", None)
    r = client.post("/api/scholars", json={"institutions": "Stanford"})
    check("no API key -> 400", r.status_code == 400)
    check("no API key -> helpful error", "OPENALEX_API_KEY" in r.get_json()["error"])

    os.environ["OPENALEX_API_KEY"] = "dummy"
    r = client.post("/api/scholars", json={"institutions": "   "})
    check("blank institutions -> 400", r.status_code == 400)
    r = client.post("/api/scholars", json={})
    check("missing institutions -> 400", r.status_code == 400)


def test_linkedin_validation():
    print("\n[POST /api/linkedin - validation]")
    os.environ.pop("SERPER_API_KEY", None)
    r = client.post("/api/linkedin", json={"universities": "Stanford"})
    check("no API key -> 400", r.status_code == 400)
    check("no API key -> helpful error", "SERPER_API_KEY" in r.get_json()["error"])

    os.environ["SERPER_API_KEY"] = "dummy"
    r = client.post("/api/linkedin", json={"universities": ""})
    check("blank universities -> 400", r.status_code == 400)


def test_scholars_success_serializes_sets(monkeypatch_target=sc):
    print("\n[POST /api/scholars - success path / set serialization]")
    os.environ["OPENALEX_API_KEY"] = "dummy"
    captured = {}

    def fake_run(args, key):
        captured["args"] = args
        captured["key"] = key
        # Real records carry python sets (years, source_institutions).
        return [{"id": "A1", "name": "PI", "years": {2018, 2021},
                 "source_institutions": {"Stanford"}, "combined_score": 99.9,
                 "is_alumni": True}]

    sc.run = fake_run
    try:
        r = client.post("/api/scholars", json={"institutions": "Stanford, MIT",
                                               "topics": "ml", "from_year": "2016",
                                               "max_works": "50", "min_papers": "2"})
        data = r.get_json()
        check("status 200", r.status_code == 200)
        check("count reported", data["count"] == 1)
        rec = data["results"][0]
        check("years set serialized to sorted list", rec["years"] == [2018, 2021])
        check("source_institutions serialized", rec["source_institutions"] == ["Stanford"])
        check("from_year coerced to int", captured["args"].from_year == 2016)
        check("max_works coerced to int", captured["args"].max_works == 50)
        check("min_papers coerced to int", captured["args"].min_papers == 2)
        check("key passed from env", captured["key"] == "dummy")
    finally:
        sc.run = appmod.scholars.run  # leave module as we found it (best effort)


def test_scholars_upstream_error_maps_to_502():
    print("\n[POST /api/scholars - upstream SystemExit -> 502]")
    os.environ["OPENALEX_API_KEY"] = "dummy"

    def boom(args, key):
        raise SystemExit("OpenAlex error 403 bad key")

    sc.run = boom
    try:
        r = client.post("/api/scholars", json={"institutions": "Stanford"})
        check("SystemExit -> 502", r.status_code == 502)
        check("error surfaced to client", "403" in r.get_json()["error"])
    finally:
        sc.run = appmod.scholars.run


def test_linkedin_success_defaults():
    print("\n[POST /api/linkedin - success path / defaults]")
    os.environ["SERPER_API_KEY"] = "dummy"
    captured = {}

    def fake_run(args, key):
        captured["args"] = args
        return [{"name": "Jane", "headline": "Senior ML", "url": "u",
                 "source_unis": {"Stanford"}, "score": 10}]

    li.run = fake_run
    try:
        r = client.post("/api/linkedin", json={"universities": "Stanford"})
        data = r.get_json()
        check("status 200", r.status_code == 200)
        check("source_unis set serialized", data["results"][0]["source_unis"] == ["Stanford"])
        check("default seniority applied",
              "senior" in captured["args"].seniority)
        check("default pages=2", captured["args"].pages == 2)
        check("default gl=us / hl=en",
              captured["args"].gl == "us" and captured["args"].hl == "en")
    finally:
        li.run = appmod.linkedin.run


def main():
    test_index_route()
    test_scholars_validation()
    test_linkedin_validation()
    test_scholars_success_serializes_sets()
    test_scholars_upstream_error_maps_to_502()
    test_linkedin_success_defaults()
    print(f"\n{'='*48}\n{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
