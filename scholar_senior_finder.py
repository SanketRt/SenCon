#!/usr/bin/env python3
"""
scholar_senior_finder.py
------------------------
Find senior researchers / alumni in your domain at reputed universities,
using the free OpenAlex API instead of scraping LinkedIn.

How it works
============
1. Resolve the university name(s) you care about to OpenAlex institution IDs.
2. Resolve your domain keywords to OpenAlex topic IDs (the "same major" signal).
3. Pull WORKS published under those institutions in those topics. Anyone who
   authored such a paper was AT that institution at that time -- this captures
   both current students/staff AND alumni who have since moved elsewhere.
4. Aggregate the author list, enrich each person (h-index, citations, ORCID,
   current institution), then score for seniority + topical relevance to you.
5. Output a ranked CSV + a console table of the top matches.

Setup
=====
As of 2026-02-13 OpenAlex requires a (free) API key.
  - Create an account at https://openalex.org
  - Copy your key from https://openalex.org/settings/api
  - Then either:  export OPENALEX_API_KEY=your_key
            or:   pass --api-key your_key

Example
=======
  export OPENALEX_API_KEY=xxxx
  python scholar_senior_finder.py \
      --institutions "Stanford University,Massachusetts Institute of Technology" \
      --topics "natural language processing,machine learning" \
      --from-year 2016 \
      --max-works 600 \
      --top 40 \
      --output seniors.csv

Run a no-network self-test of the ranking logic:
  python scholar_senior_finder.py --demo
"""

import argparse
import csv
import os
import sys
import time
from collections import defaultdict

import requests

API_BASE = "https://api.openalex.org"
SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "scholar-senior-finder/1.0 (mailto:you@example.com)"})


# --------------------------------------------------------------------------- #
# Low-level API helper
# --------------------------------------------------------------------------- #
def api_get(path, params, api_key, max_retries=4):
    """GET against OpenAlex with the api_key attached and basic 429/5xx backoff."""
    params = dict(params)
    if api_key:
        params["api_key"] = api_key
    url = f"{API_BASE}/{path.lstrip('/')}"
    for attempt in range(max_retries):
        resp = SESSION.get(url, params=params, timeout=60)
        if resp.status_code == 200:
            return resp.json()
        if resp.status_code in (429, 409, 500, 502, 503):
            wait = 2 ** attempt
            sys.stderr.write(f"  [rate/err {resp.status_code}] retrying in {wait}s...\n")
            time.sleep(wait)
            continue
        # Anything else (e.g. 403 bad key) is fatal and worth surfacing.
        raise SystemExit(f"OpenAlex error {resp.status_code} on {url}\n{resp.text[:400]}")
    raise SystemExit(f"Gave up after {max_retries} retries on {url}")


def short_id(openalex_url):
    """Turn 'https://openalex.org/A123' into 'A123'."""
    return openalex_url.rstrip("/").split("/")[-1] if openalex_url else ""


# --------------------------------------------------------------------------- #
# Resolution: names/keywords -> OpenAlex IDs
# --------------------------------------------------------------------------- #
def resolve_institution(name, api_key):
    data = api_get("institutions", {"search": name, "per_page": 1}, api_key)
    results = data.get("results", [])
    if not results:
        sys.stderr.write(f"  ! No institution match for '{name}'\n")
        return None
    inst = results[0]
    sys.stderr.write(f"  - '{name}' -> {inst['display_name']} ({short_id(inst['id'])})\n")
    return {"id": short_id(inst["id"]), "name": inst["display_name"]}


def resolve_topics(keywords, api_key):
    topics = []
    for kw in keywords:
        data = api_get("topics", {"search": kw, "per_page": 1}, api_key)
        results = data.get("results", [])
        if not results:
            sys.stderr.write(f"  ! No topic match for '{kw}'\n")
            continue
        t = results[0]
        field = (t.get("field") or {}).get("display_name", "?")
        topics.append({"id": short_id(t["id"]), "name": t["display_name"], "field": field})
        sys.stderr.write(f"  - '{kw}' -> {t['display_name']}  (field: {field})\n")
    return topics


# --------------------------------------------------------------------------- #
# Discovery: pull works, then aggregate the authors on them
# --------------------------------------------------------------------------- #
def fetch_works(inst_id, topic_ids, from_year, max_works, api_key):
    """Cursor-paginate works at an institution within the chosen topics."""
    filt = [f"institutions.id:{inst_id}"]
    if topic_ids:
        filt.append("topics.id:" + "|".join(topic_ids))  # OR across topics
    if from_year:
        filt.append(f"from_publication_date:{from_year}-01-01")

    params = {
        "filter": ",".join(filt),                       # comma = AND
        "select": "id,publication_year,cited_by_count,authorships,topics",
        "per_page": 200,
        "sort": "cited_by_count:desc",
        "cursor": "*",
    }
    works, cursor = [], "*"
    while cursor and len(works) < max_works:
        params["cursor"] = cursor
        data = api_get("works", params, api_key)
        batch = data.get("results", [])
        works.extend(batch)
        cursor = data.get("meta", {}).get("next_cursor")
        if not batch:
            break
        time.sleep(0.1)
    return works[:max_works]


def aggregate_authors(works, inst_id):
    """Collapse work authorships into one record per author."""
    authors = {}
    for w in works:
        year = w.get("publication_year")
        for a in w.get("authorships", []):
            person = a.get("author") or {}
            aid = short_id(person.get("id"))
            if not aid:
                continue
            rec = authors.setdefault(aid, {
                "id": aid,
                "name": person.get("display_name", ""),
                "orcid": person.get("orcid"),
                "matched_papers": 0,
                "last_author_count": 0,
                "first_author_count": 0,
                "years": set(),
                "affiliated_at_target": False,
                "sample_titles": [],
            })
            rec["matched_papers"] += 1
            if year:
                rec["years"].add(year)
            pos = a.get("author_position")
            if pos == "last":
                rec["last_author_count"] += 1
            elif pos == "first":
                rec["first_author_count"] += 1
            # Did THIS paper list the target institution for this author?
            if any(short_id(i.get("id")) == inst_id for i in a.get("institutions", [])):
                rec["affiliated_at_target"] = True
    return authors


def enrich_authors(author_ids, api_key, batch=50):
    """Pull full author objects (h-index, citations, current institution, topics)."""
    enriched = {}
    ids = list(author_ids)
    for i in range(0, len(ids), batch):
        chunk = ids[i:i + batch]
        data = api_get("authors", {
            "filter": "openalex:" + "|".join(chunk),
            "select": "id,display_name,orcid,works_count,cited_by_count,"
                      "summary_stats,last_known_institutions,topics",
            "per_page": batch,
        }, api_key)
        for a in data.get("results", []):
            aid = short_id(a["id"])
            stats = a.get("summary_stats") or {}
            insts = a.get("last_known_institutions") or []
            enriched[aid] = {
                "works_count": a.get("works_count", 0),
                "cited_by_count": a.get("cited_by_count", 0),
                "h_index": stats.get("h_index", 0) or 0,
                "current_institution": insts[0]["display_name"] if insts else "",
                "current_institution_id": short_id(insts[0]["id"]) if insts else "",
                "topic_ids": [short_id(t["id"]) for t in (a.get("topics") or [])[:10]],
                "topic_names": [t["display_name"] for t in (a.get("topics") or [])[:5]],
            }
        time.sleep(0.1)
    return enriched


# --------------------------------------------------------------------------- #
# Scoring
# --------------------------------------------------------------------------- #
def score_author(rec, user_topic_ids, target_inst_ids):
    """Two scores: seniority (how established) and relevance (how 'your domain')."""
    years = rec["years"]
    span = (max(years) - min(years) + 1) if years else 0
    last_ratio = rec["last_author_count"] / rec["matched_papers"] if rec["matched_papers"] else 0

    # Seniority: log-ish weighting so a few mega-cited people don't swamp everything.
    seniority = (
        rec.get("h_index", 0) * 3
        + (rec.get("cited_by_count", 0) ** 0.5)
        + rec.get("works_count", 0) * 0.2
        + last_ratio * 20            # PI / supervisor signal
        + span * 1.5                 # been around a while
    )

    # Relevance: topical overlap with YOUR topics + how many matched papers.
    cand_topics = set(rec.get("topic_ids", []))
    want = set(user_topic_ids)
    overlap = len(cand_topics & want)
    union = len(cand_topics | want) or 1
    relevance = (overlap / union) * 50 + rec["matched_papers"] * 2

    rec["years_active"] = span
    rec["seniority_score"] = round(seniority, 1)
    rec["relevance_score"] = round(relevance, 1)
    rec["combined_score"] = round(seniority + relevance, 1)
    rec["is_alumni"] = bool(
        rec.get("current_institution_id")
        and rec["current_institution_id"] not in target_inst_ids
    )
    return rec


# --------------------------------------------------------------------------- #
# Orchestration
# --------------------------------------------------------------------------- #
def run(args, api_key):
    inst_names = [s.strip() for s in args.institutions.split(",") if s.strip()]
    topic_kws = [s.strip() for s in args.topics.split(",") if s.strip()] if args.topics else []

    sys.stderr.write("Resolving institutions...\n")
    institutions = [r for r in (resolve_institution(n, api_key) for n in inst_names) if r]
    sys.stderr.write("Resolving topics...\n")
    topics = resolve_topics(topic_kws, api_key) if topic_kws else []
    topic_ids = [t["id"] for t in topics]

    if not institutions:
        raise SystemExit("No institutions resolved -- check the names.")

    merged = {}
    for inst in institutions:
        sys.stderr.write(f"Fetching works for {inst['name']}...\n")
        works = fetch_works(inst["id"], topic_ids, args.from_year, args.max_works, api_key)
        sys.stderr.write(f"  {len(works)} works -> aggregating authors...\n")
        for aid, rec in aggregate_authors(works, inst["id"]).items():
            if aid in merged:
                m = merged[aid]
                m["matched_papers"] += rec["matched_papers"]
                m["last_author_count"] += rec["last_author_count"]
                m["first_author_count"] += rec["first_author_count"]
                m["years"] |= rec["years"]
                m["affiliated_at_target"] |= rec["affiliated_at_target"]
                m.setdefault("source_institutions", set()).add(inst["name"])
            else:
                rec["source_institutions"] = {inst["name"]}
                merged[aid] = rec

    # Drop people with only a single incidental paper unless user wants everyone.
    candidates = {a: r for a, r in merged.items() if r["matched_papers"] >= args.min_papers}
    sys.stderr.write(f"Enriching {len(candidates)} candidate authors...\n")
    enriched = enrich_authors(candidates.keys(), api_key)
    target_inst_ids = {inst["id"] for inst in institutions}
    for aid, rec in candidates.items():
        rec.update(enriched.get(aid, {}))
        score_author(rec, topic_ids, target_inst_ids)

    ranked = sorted(candidates.values(), key=lambda r: r["combined_score"], reverse=True)
    return ranked


# --------------------------------------------------------------------------- #
# Output
# --------------------------------------------------------------------------- #
COLUMNS = [
    "name", "current_institution", "is_alumni", "matched_papers",
    "last_author_count", "years_active", "h_index", "cited_by_count",
    "works_count", "seniority_score", "relevance_score", "combined_score",
    "orcid", "topic_names", "source_institutions",
]


def write_csv(ranked, path):
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(COLUMNS + ["openalex_url"])
        for r in ranked:
            writer.writerow([
                r.get("name", ""), r.get("current_institution", ""),
                r.get("is_alumni", ""), r.get("matched_papers", 0),
                r.get("last_author_count", 0), r.get("years_active", 0),
                r.get("h_index", 0), r.get("cited_by_count", 0),
                r.get("works_count", 0), r.get("seniority_score", 0),
                r.get("relevance_score", 0), r.get("combined_score", 0),
                r.get("orcid", "") or "",
                "; ".join(r.get("topic_names", [])),
                "; ".join(sorted(r.get("source_institutions", []))),
                f"https://openalex.org/{r['id']}",
            ])


def print_table(ranked, top):
    print(f"\nTop {min(top, len(ranked))} matches:\n")
    print(f"{'#':>3}  {'Name':<28} {'Now at':<26} {'Alum':<5} "
          f"{'Pap':>4} {'h':>4} {'Cites':>7}  Score")
    print("-" * 100)
    for i, r in enumerate(ranked[:top], 1):
        print(f"{i:>3}  {r.get('name','')[:27]:<28} "
              f"{r.get('current_institution','')[:25]:<26} "
              f"{'yes' if r.get('is_alumni') else '-':<5} "
              f"{r.get('matched_papers',0):>4} {r.get('h_index',0):>4} "
              f"{r.get('cited_by_count',0):>7}  {r.get('combined_score',0)}")


# --------------------------------------------------------------------------- #
# Demo / self-test (no network) -- proves the aggregation + scoring logic.
# --------------------------------------------------------------------------- #
def demo():
    fake_works = [
        {"publication_year": 2018, "cited_by_count": 100, "authorships": [
            {"author_position": "first", "author": {"id": "https://openalex.org/A1",
             "display_name": "Junior Student", "orcid": None},
             "institutions": [{"id": "https://openalex.org/ITARGET"}]},
            {"author_position": "last", "author": {"id": "https://openalex.org/A2",
             "display_name": "Senior PI", "orcid": "https://orcid.org/x"},
             "institutions": [{"id": "https://openalex.org/ITARGET"}]},
        ]},
        {"publication_year": 2021, "cited_by_count": 40, "authorships": [
            {"author_position": "last", "author": {"id": "https://openalex.org/A2",
             "display_name": "Senior PI", "orcid": "https://orcid.org/x"},
             "institutions": [{"id": "https://openalex.org/ITARGET"}]},
        ]},
    ]
    agg = aggregate_authors(fake_works, "ITARGET")
    # Pretend enrichment came back from the API:
    agg["A2"].update({"h_index": 45, "cited_by_count": 9000, "works_count": 180,
                      "current_institution": "Some Other Univ", "current_institution_id": "IOTHER",
                      "topic_ids": ["T1", "T2"], "topic_names": ["NLP"]})
    agg["A1"].update({"h_index": 3, "cited_by_count": 120, "works_count": 4,
                      "current_institution": "Target University", "current_institution_id": "ITARGET",
                      "topic_ids": ["T1"], "topic_names": ["NLP"]})
    for r in agg.values():
        r.setdefault("source_institutions", {"Target University"})
        score_author(r, ["T1", "T2"], {"ITARGET"})
    ranked = sorted(agg.values(), key=lambda r: r["combined_score"], reverse=True)
    print_table(ranked, 10)
    assert ranked[0]["name"] == "Senior PI", "Senior PI should rank first"
    assert ranked[0]["is_alumni"] is True, "PI moved on -> flagged as alumni"
    print("\nself-test passed: senior PI ranked above the junior student,\n"
          "and the person who moved institutions is flagged as alumni.")


# --------------------------------------------------------------------------- #
def main():
    p = argparse.ArgumentParser(description="Find senior researchers/alumni in your domain via OpenAlex.")
    p.add_argument("--institutions", help="Comma-separated university names")
    p.add_argument("--topics", help="Comma-separated domain keywords (your 'major')")
    p.add_argument("--from-year", type=int, default=None, help="Only consider works since this year")
    p.add_argument("--max-works", type=int, default=400, help="Max works to scan per institution")
    p.add_argument("--min-papers", type=int, default=1, help="Min matched papers to keep a person")
    p.add_argument("--top", type=int, default=30, help="How many to print")
    p.add_argument("--output", default="seniors.csv", help="CSV output path")
    p.add_argument("--api-key", default=None, help="OpenAlex API key (or set OPENALEX_API_KEY)")
    p.add_argument("--demo", action="store_true", help="Run offline self-test of the logic")
    args = p.parse_args()

    if args.demo:
        demo()
        return

    if not args.institutions:
        p.error("--institutions is required (or use --demo)")

    api_key = args.api_key or os.environ.get("OPENALEX_API_KEY")
    if not api_key:
        raise SystemExit(
            "No API key. Since 2026-02-13 OpenAlex needs one (it's free).\n"
            "Get it at https://openalex.org/settings/api, then:\n"
            "  export OPENALEX_API_KEY=your_key")

    ranked = run(args, api_key)
    write_csv(ranked, args.output)
    print_table(ranked, args.top)
    print(f"\nFull ranked list ({len(ranked)} people) written to: {args.output}")


if __name__ == "__main__":
    main()
