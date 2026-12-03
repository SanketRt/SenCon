#!/usr/bin/env python3
"""
linkedin_xray_finder.py
-----------------------
Find seniors / alumni in your domain on LinkedIn WITHOUT scraping LinkedIn.

Instead of hitting LinkedIn (against their ToS, gets you banned, no public
people-search API), this does "X-ray search": it queries Google for LinkedIn's
PUBLIC profiles via a third-party SERP API, then parses, dedupes, and ranks the
results by how well they match your domain + seniority keywords.

This captures industry people, not just researchers -- complementing the
OpenAlex tool, which only sees people who've published papers.

Provider
========
Defaults to Serper.dev (cheapest, 2,500 free searches to start, clean JSON):
  - Sign up at https://serper.dev  -> copy your API key
  - export SERPER_API_KEY=your_key
The fetch layer is isolated in one function, so swapping in SerpApi / Brave /
DataForSEO is a ~10-line change.

Example
=======
  export SERPER_API_KEY=xxxx
  python linkedin_xray_finder.py \
      --universities "Stanford University,Massachusetts Institute of Technology" \
      --major "computer science,machine learning" \
      --seniority "senior,lead,principal,staff,PhD" \
      --location "United States" \
      --pages 2 \
      --output linkedin_people.csv

Offline self-test of the parsing + ranking (no key, no network):
  python linkedin_xray_finder.py --demo
"""

import argparse
import csv
import json
import os
import re
import sys
import time

import requests

SERPER_URL = "https://google.serper.dev/search"


# --------------------------------------------------------------------------- #
# Query building
# --------------------------------------------------------------------------- #
def or_group(terms):
    """('a','b c') -> '("a" OR "b c")'  -- quoted so multi-word terms stay intact."""
    quoted = [f'"{t.strip()}"' for t in terms if t.strip()]
    if not quoted:
        return ""
    return "(" + " OR ".join(quoted) + ")" if len(quoted) > 1 else quoted[0]


def build_queries(universities, majors, seniority, location):
    """One X-ray query per university for better recall."""
    major_g = or_group(majors)
    senior_g = or_group(seniority)
    loc = f'"{location}"' if location else ""
    queries = []
    for uni in universities:
        parts = ["site:linkedin.com/in", f'"{uni.strip()}"', major_g, senior_g, loc]
        q = " ".join(p for p in parts if p)
        queries.append((uni.strip(), q))
    return queries


# --------------------------------------------------------------------------- #
# SERP provider (swap this one function to change providers)
# --------------------------------------------------------------------------- #
def serper_search(query, page, api_key, gl="us", hl="en"):
    resp = requests.post(
        SERPER_URL,
        headers={"X-API-KEY": api_key, "Content-Type": "application/json"},
        data=json.dumps({"q": query, "num": 10, "page": page, "gl": gl, "hl": hl}),
        timeout=45,
    )
    if resp.status_code != 200:
        sys.stderr.write(f"  ! Serper {resp.status_code}: {resp.text[:200]}\n")
        return []
    return resp.json().get("organic", [])


# --------------------------------------------------------------------------- #
# Parsing LinkedIn SERP results
# --------------------------------------------------------------------------- #
PROFILE_RE = re.compile(r"linkedin\.com/in/", re.I)


def parse_result(item):
    """Pull name + headline out of a LinkedIn organic result, if it is one."""
    link = item.get("link", "")
    if not PROFILE_RE.search(link):
        return None  # skip company pages, posts, /pub/dir/, etc.
    title = item.get("title", "")
    snippet = item.get("snippet", "") or ""

    # Titles look like: "Jane Doe - Senior ML Engineer - Google | LinkedIn"
    clean = re.sub(r"\s*[\|·-]\s*LinkedIn\s*$", "", title).strip()
    bits = re.split(r"\s+[-–—]\s+", clean, maxsplit=1)
    name = bits[0].strip()
    headline = bits[1].strip() if len(bits) > 1 else ""
    # Normalise profile URL (drop tracking params / locale prefixes)
    url = link.split("?")[0].rstrip("/")
    return {"name": name, "headline": headline, "snippet": snippet, "url": url}


# --------------------------------------------------------------------------- #
# Scoring
# --------------------------------------------------------------------------- #
def score_person(rec, universities, majors, seniority):
    hay = (rec["name"] + " " + rec["headline"] + " " + rec["snippet"]).lower()
    uni_hits = sum(1 for u in universities if u.lower() in hay)
    major_hits = sum(1 for m in majors if m.lower() in hay)
    senior_hits = sum(1 for s in seniority if s.lower() in hay)
    rec["uni_match"] = uni_hits
    rec["major_match"] = major_hits
    rec["seniority_match"] = senior_hits
    # Domain relevance weighted highest; university confirmation next; seniority a nudge.
    rec["score"] = major_hits * 5 + uni_hits * 3 + senior_hits * 2
    return rec


# --------------------------------------------------------------------------- #
# Orchestration
# --------------------------------------------------------------------------- #
def run(args, api_key):
    universities = [s.strip() for s in args.universities.split(",") if s.strip()]
    majors = [s.strip() for s in args.major.split(",") if s.strip()] if args.major else []
    seniority = [s.strip() for s in args.seniority.split(",") if s.strip()] if args.seniority else []

    queries = build_queries(universities, majors, seniority, args.location)
    total_calls = len(queries) * args.pages
    sys.stderr.write(f"Will run {len(queries)} queries x {args.pages} pages = "
                     f"{total_calls} SERP calls.\n")

    people = {}
    for uni, q in queries:
        sys.stderr.write(f"\n[{uni}]\n  {q}\n")
        for page in range(1, args.pages + 1):
            results = serper_search(q, page, api_key, gl=args.gl, hl=args.hl)
            sys.stderr.write(f"  page {page}: {len(results)} raw results\n")
            for item in results:
                rec = parse_result(item)
                if not rec:
                    continue
                key = rec["url"]
                if key in people:
                    people[key]["source_unis"].add(uni)
                else:
                    rec["source_unis"] = {uni}
                    people[key] = rec
            time.sleep(1.0)  # be gentle / stay within rate limits

    for rec in people.values():
        score_person(rec, universities, majors, seniority)

    ranked = sorted(people.values(), key=lambda r: r["score"], reverse=True)
    sys.stderr.write(f"\nFound {len(ranked)} unique public profiles.\n")
    return ranked


# --------------------------------------------------------------------------- #
# Output
# --------------------------------------------------------------------------- #
def write_csv(ranked, path):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["name", "headline", "score", "major_match", "uni_match",
                    "seniority_match", "source_universities", "profile_url", "snippet"])
        for r in ranked:
            w.writerow([r["name"], r["headline"], r["score"], r["major_match"],
                        r["uni_match"], r["seniority_match"],
                        "; ".join(sorted(r["source_unis"])), r["url"], r["snippet"]])


def print_table(ranked, top):
    print(f"\nTop {min(top, len(ranked))} profiles:\n")
    print(f"{'#':>3}  {'Name':<26} {'Headline':<42} {'Score':>5}")
    print("-" * 84)
    for i, r in enumerate(ranked[:top], 1):
        print(f"{i:>3}  {r['name'][:25]:<26} {r['headline'][:41]:<42} {r['score']:>5}")


# --------------------------------------------------------------------------- #
# Demo (no network/key) -- proves parsing + ranking work on realistic SERP JSON.
# --------------------------------------------------------------------------- #
def demo():
    fake = [
        {"title": "Jane Doe - Senior Machine Learning Engineer - Google | LinkedIn",
         "link": "https://www.linkedin.com/in/janedoe?trk=abc",
         "snippet": "Stanford University. Machine learning, NLP. San Francisco Bay Area."},
        {"title": "Acme Corp | LinkedIn",  # company page -> should be skipped
         "link": "https://www.linkedin.com/company/acme"},
        {"title": "John Smith – PhD Student – Stanford University | LinkedIn",
         "link": "https://linkedin.com/in/johnsmith/",
         "snippet": "Computer science PhD researching machine learning at Stanford."},
        {"title": "Sam Lee - Barista | LinkedIn",  # no domain/seniority match
         "link": "https://www.linkedin.com/in/samlee",
         "snippet": "Coffee enthusiast in Portland."},
    ]
    unis, majors, seniority = (["Stanford University"],
                               ["machine learning", "computer science"],
                               ["senior", "lead", "principal", "PhD"])
    parsed = [p for p in (parse_result(x) for x in fake) if p]
    for p in parsed:
        p["source_unis"] = {"Stanford University"}
        score_person(p, unis, majors, seniority)
    ranked = sorted(parsed, key=lambda r: r["score"], reverse=True)
    print_table(ranked, 10)
    assert len(parsed) == 3, "company page should be filtered out"
    assert ranked[-1]["name"] == "Sam Lee", "irrelevant profile ranks last"
    assert ranked[0]["score"] > ranked[-1]["score"], "strong matches outrank weak ones"
    assert ranked[-1]["score"] == 0, "no domain/uni/seniority terms -> zero"
    print("\nself-test passed: company page filtered out, profiles ranked by how many\n"
          "of your domain/university/seniority terms they match, irrelevant one last.")


# --------------------------------------------------------------------------- #
def main():
    p = argparse.ArgumentParser(description="X-ray search LinkedIn public profiles via a SERP API.")
    p.add_argument("--universities", help="Comma-separated university names")
    p.add_argument("--major", help="Comma-separated domain/major keywords")
    p.add_argument("--seniority", default="senior,lead,principal,staff,head,director,PhD",
                   help="Comma-separated seniority terms")
    p.add_argument("--location", default="", help="Optional location filter, e.g. 'United States'")
    p.add_argument("--pages", type=int, default=2, help="SERP pages per university (10 results/page)")
    p.add_argument("--gl", default="us", help="Google country code")
    p.add_argument("--hl", default="en", help="Google language code")
    p.add_argument("--top", type=int, default=30, help="How many to print")
    p.add_argument("--output", default="linkedin_people.csv", help="CSV output path")
    p.add_argument("--api-key", default=None, help="Serper API key (or set SERPER_API_KEY)")
    p.add_argument("--demo", action="store_true", help="Run offline self-test")
    args = p.parse_args()

    if args.demo:
        demo()
        return
    if not args.universities:
        p.error("--universities is required (or use --demo)")

    api_key = args.api_key or os.environ.get("SERPER_API_KEY")
    if not api_key:
        raise SystemExit("No API key. Get one free at https://serper.dev, then:\n"
                         "  export SERPER_API_KEY=your_key")

    ranked = run(args, api_key)
    write_csv(ranked, args.output)
    print_table(ranked, args.top)
    print(f"\nFull list ({len(ranked)} people) written to: {args.output}")


if __name__ == "__main__":
    main()
