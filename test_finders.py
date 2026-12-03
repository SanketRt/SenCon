#!/usr/bin/env python3
"""
Detailed offline tests for the two finder modules + the Flask glue.

Covers the pure logic (no network, no API keys) with edge cases:
  - linkedin_xray_finder: or_group / build_queries / parse_result / score_person
  - scholar_senior_finder: short_id / aggregate_authors / score_author
  - app.make_json_safe (set -> sorted list serialization)

Run:  python test_finders.py          (plain asserts, no pytest needed)
"""
import sys

import linkedin_xray_finder as li
import scholar_senior_finder as sc

PASS, FAIL = 0, 0


def check(label, cond):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok   {label}")
    else:
        FAIL += 1
        print(f"  FAIL {label}")


# ---------------------------------------------------------------- linkedin ---
def test_or_group():
    print("\n[linkedin.or_group]")
    check("empty list -> ''", li.or_group([]) == "")
    check("all-blank -> ''", li.or_group(["  ", ""]) == "")
    check("single term -> quoted, no parens", li.or_group(["a"]) == '"a"')
    check("two terms -> OR group", li.or_group(["a", "b"]) == '("a" OR "b")')
    check("multi-word term stays intact",
          li.or_group(["machine learning", "cs"]) == '("machine learning" OR "cs")')
    check("strips whitespace", li.or_group([" a ", " b "]) == '("a" OR "b")')


def test_build_queries():
    print("\n[linkedin.build_queries]")
    qs = li.build_queries(["Stanford"], ["ml"], ["senior"], "United States")
    check("one query per university", len(qs) == 1)
    uni, q = qs[0]
    check("returns (uni, query) tuple", uni == "Stanford")
    check("query targets /in", "site:linkedin.com/in" in q)
    check("quotes the university", '"Stanford"' in q)
    check("includes major", '"ml"' in q)
    check("includes seniority", '"senior"' in q)
    check("includes quoted location", '"United States"' in q)
    # no location / no major -> those parts simply absent, no stray empties
    _, q2 = li.build_queries(["MIT"], [], [], "")[0]
    check("no empty tokens when fields blank", "  " not in q2 and q2.strip() == q2)
    check("two unis -> two queries",
          len(li.build_queries(["A", "B"], [], [], "")) == 2)


def test_parse_result():
    print("\n[linkedin.parse_result]")
    r = li.parse_result({
        "title": "Jane Doe - Senior ML Engineer - Google | LinkedIn",
        "link": "https://www.linkedin.com/in/janedoe?trk=abc",
        "snippet": "Stanford. ML.",
    })
    check("name parsed", r["name"] == "Jane Doe")
    check("headline = everything after first dash", r["headline"] == "Senior ML Engineer - Google")
    check("strips query params from url", r["url"] == "https://www.linkedin.com/in/janedoe")

    check("company page -> None",
          li.parse_result({"title": "Acme | LinkedIn",
                           "link": "https://www.linkedin.com/company/acme"}) is None)
    check("/pub/dir -> None",
          li.parse_result({"link": "https://www.linkedin.com/pub/dir/john"}) is None)
    check("missing link -> None", li.parse_result({}) is None)

    em = li.parse_result({"title": "John Smith – PhD Student – Stanford | LinkedIn",
                          "link": "https://linkedin.com/in/johnsmith/"})
    check("em-dash separator handled", em["name"] == "John Smith")
    check("trailing slash trimmed from url", em["url"] == "https://linkedin.com/in/johnsmith")

    hy = li.parse_result({"title": "Mary-Jane Watson - Engineer | LinkedIn",
                          "link": "https://www.linkedin.com/in/mjw"})
    check("hyphenated NAME not split (needs surrounding spaces)", hy["name"] == "Mary-Jane Watson")

    only = li.parse_result({"title": "Solo Name | LinkedIn",
                            "link": "https://www.linkedin.com/in/solo"})
    check("name-only title -> empty headline", only["name"] == "Solo Name" and only["headline"] == "")


def test_score_person():
    print("\n[linkedin.score_person]")
    rec = {"name": "Jane", "headline": "Senior Machine Learning Engineer",
           "snippet": "Stanford University. NLP."}
    li.score_person(rec, ["Stanford University"], ["machine learning"], ["senior"])
    # major*5 + uni*3 + seniority*2 = 5 + 3 + 2
    check("score = major*5 + uni*3 + sr*2", rec["score"] == 10)
    check("case-insensitive matching", rec["major_match"] == 1 and rec["uni_match"] == 1)

    zero = {"name": "Sam", "headline": "Barista", "snippet": "Coffee."}
    li.score_person(zero, ["Stanford"], ["ml"], ["senior"])
    check("no term hits -> score 0", zero["score"] == 0)


# ----------------------------------------------------------------- scholar ---
def test_short_id():
    print("\n[scholar.short_id]")
    check("extracts trailing id", sc.short_id("https://openalex.org/A123") == "A123")
    check("tolerates trailing slash", sc.short_id("https://openalex.org/A123/") == "A123")
    check("None -> ''", sc.short_id(None) == "")
    check("empty -> ''", sc.short_id("") == "")


def test_aggregate_authors():
    print("\n[scholar.aggregate_authors]")
    works = [
        {"publication_year": 2018, "authorships": [
            {"author_position": "first",
             "author": {"id": "https://openalex.org/A1", "display_name": "Stu"},
             "institutions": [{"id": "https://openalex.org/ITARGET"}]},
            {"author_position": "last",
             "author": {"id": "https://openalex.org/A2", "display_name": "PI"},
             "institutions": [{"id": "https://openalex.org/IOTHER"}]},
        ]},
        {"publication_year": 2021, "authorships": [
            {"author_position": "last",
             "author": {"id": "https://openalex.org/A2", "display_name": "PI"},
             "institutions": [{"id": "https://openalex.org/ITARGET"}]},
            {"author_position": "middle",
             "author": {"id": None}},  # no id -> must be skipped
        ]},
    ]
    agg = sc.aggregate_authors(works, "ITARGET")
    check("authors without id skipped", set(agg) == {"A1", "A2"})
    check("A2 papers summed across works", agg["A2"]["matched_papers"] == 2)
    check("A2 last-author counted twice", agg["A2"]["last_author_count"] == 2)
    check("A2 years accumulated as set", agg["A2"]["years"] == {2018, 2021})
    check("A2 affiliated_at_target (true on 2021 paper)", agg["A2"]["affiliated_at_target"] is True)
    check("A1 first-author counted", agg["A1"]["first_author_count"] == 1)
    check("A1 affiliated_at_target", agg["A1"]["affiliated_at_target"] is True)


def test_score_author():
    print("\n[scholar.score_author]")
    rec = {"matched_papers": 2, "last_author_count": 2, "first_author_count": 0,
           "years": {2018, 2021}, "h_index": 45, "cited_by_count": 9000,
           "works_count": 180, "topic_ids": ["T1", "T2"]}
    sc.score_author(rec, ["T1", "T2"], {"ITARGET"})
    check("years_active spans inclusive range", rec["years_active"] == 4)  # 2021-2018+1
    check("seniority score computed", rec["seniority_score"] > 0)
    check("perfect topic overlap -> relevance includes 50", rec["relevance_score"] >= 50)
    check("combined = seniority + relevance",
          rec["combined_score"] == round(rec["seniority_score"] + rec["relevance_score"], 1))

    # alumni logic: current institution differs from every target -> alumnus
    alum = dict(rec, current_institution_id="IOTHER")
    sc.score_author(alum, ["T1"], {"ITARGET"})
    check("moved away -> is_alumni True", alum["is_alumni"] is True)
    stay = dict(rec, current_institution_id="ITARGET")
    sc.score_author(stay, ["T1"], {"ITARGET"})
    check("still at target -> is_alumni False", stay["is_alumni"] is False)
    unknown = dict(rec)
    unknown.pop("current_institution_id", None)
    sc.score_author(unknown, ["T1"], {"ITARGET"})
    check("unknown current institution -> not flagged alumni", unknown["is_alumni"] is False)

    empty = {"matched_papers": 0, "last_author_count": 0, "first_author_count": 0,
             "years": set()}
    sc.score_author(empty, [], set())  # must not ZeroDivisionError
    check("empty record scores without crashing", empty["years_active"] == 0)


# --------------------------------------------------------------------- app ---
def test_make_json_safe():
    print("\n[app.make_json_safe]")
    try:
        import app
    except Exception as e:  # pragma: no cover
        check(f"import app ({e})", False)
        return
    out = app.make_json_safe({"years": {2021, 2018}, "src": {"b", "a"},
                              "nested": [{"s": {3, 1, 2}}], "n": 5, "txt": "x"})
    check("set -> sorted list", out["years"] == [2018, 2021])
    check("string set -> sorted list", out["src"] == ["a", "b"])
    check("recurses into lists/dicts", out["nested"] == [{"s": [1, 2, 3]}])
    check("scalars untouched", out["n"] == 5 and out["txt"] == "x")
    import json
    json.dumps(out)  # would raise if anything non-serializable slipped through
    check("result is JSON-serializable", True)


def main():
    for fn in [test_or_group, test_build_queries, test_parse_result, test_score_person,
               test_short_id, test_aggregate_authors, test_score_author, test_make_json_safe]:
        fn()
    print(f"\n{'='*48}\n{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
