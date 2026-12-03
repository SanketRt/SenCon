#!/usr/bin/env python3
"""Build LinkedIn X-ray queries and rank web-search results. Stdlib only.

  rank.py queries --universities "IIT Delhi,Stanford University" --major "machine learning"
  rank.py rank results.json --universities ... --major ... [--seniority ...] [--csv out.csv] [--top 30]

results.json: [{"title": ..., "url": ..., "snippet": ..., "university": ...}, ...]
"""
import argparse, csv, json, re, sys

DEFAULT_SENIORITY = "senior,lead,principal,staff,head,director,PhD"
PROFILE_RE = re.compile(r"linkedin\.com/in/", re.I)


def split(s):
    return [t.strip() for t in (s or "").split(",") if t.strip()]


def or_group(terms):
    q = [f'"{t}"' for t in terms]
    return "" if not q else q[0] if len(q) == 1 else "(" + " OR ".join(q) + ")"


def build_queries(unis, majors, seniority, location):
    loc = f'"{location}"' if location else ""
    return [(u, " ".join(p for p in ["site:linkedin.com/in", f'"{u}"', or_group(majors), or_group(seniority), loc] if p))
            for u in unis]


def parse(item):
    link = item.get("url") or item.get("link") or ""
    if not PROFILE_RE.search(link):
        return None
    clean = re.sub(r"\s*[\|·-]\s*LinkedIn\s*$", "", item.get("title", "")).strip()
    bits = re.split(r"\s+[-–—]\s+", clean, maxsplit=1)
    url = re.sub(r"^https?://[a-z]{2,3}\.linkedin", "https://www.linkedin", link.split("?")[0].rstrip("/"))
    return {"name": bits[0].strip(), "headline": bits[1].strip() if len(bits) > 1 else "",
            "snippet": item.get("snippet") or "", "url": url}


def score(r, unis, majors, seniority):
    hay = f"{r['name']} {r['headline']} {r['snippet']}".lower()
    r["major_match"] = sum(m.lower() in hay for m in majors)
    r["uni_match"] = sum(u.lower() in hay for u in unis)
    r["seniority_match"] = sum(s.lower() in hay for s in seniority)
    r["score"] = r["major_match"] * 5 + r["uni_match"] * 3 + r["seniority_match"] * 2
    return r


def rank(items, unis, majors, seniority):
    people = {}
    for it in items:
        r = parse(it)
        if not r:
            continue
        src = it.get("university")
        if r["url"] in people:
            p = people[r["url"]]
            if len(r["snippet"]) > len(p["snippet"]):
                p["snippet"] = r["snippet"]
            if src:
                p["source_unis"].add(src)
        else:
            r["source_unis"] = {src} if src else set()
            people[r["url"]] = r
    return sorted((score(p, unis, majors, seniority) for p in people.values()), key=lambda r: -r["score"])


def cell(s):
    return s.replace("|", "/").replace("\n", " ")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("cmd", choices=["queries", "rank"])
    p.add_argument("results", nargs="?", help="JSON file of search results, or - for stdin")
    p.add_argument("--universities", required=True)
    p.add_argument("--major", default="")
    p.add_argument("--seniority", default=DEFAULT_SENIORITY)
    p.add_argument("--location", default="")
    p.add_argument("--top", type=int, default=30)
    p.add_argument("--csv")
    a = p.parse_args()
    unis, majors, seniority = split(a.universities), split(a.major), split(a.seniority)

    if a.cmd == "queries":
        for u, q in build_queries(unis, majors, seniority, a.location):
            print(f"{u}\t{q}")
        return
    if not a.results:
        p.error("rank needs a results file (or - for stdin)")
    items = json.load(sys.stdin if a.results == "-" else open(a.results, encoding="utf-8"))
    ranked = rank(items, unis, majors, seniority)

    print(f"{len(ranked)} unique public profiles\n")
    print("| # | Name | Headline | Score | Profile |\n|---|---|---|---|---|")
    for i, r in enumerate(ranked[:a.top], 1):
        print(f"| {i} | {cell(r['name'])} | {cell(r['headline'])} | {r['score']} | {r['url']} |")
    if a.csv:
        with open(a.csv, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["name", "headline", "score", "major_match", "uni_match", "seniority_match",
                        "source_universities", "profile_url", "snippet"])
            for r in ranked:
                w.writerow([r["name"], r["headline"], r["score"], r["major_match"], r["uni_match"],
                            r["seniority_match"], "; ".join(sorted(r["source_unis"])), r["url"], r["snippet"]])
        print(f"\nCSV: {a.csv}")


if __name__ == "__main__":
    main()
