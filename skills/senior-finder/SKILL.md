---
name: senior-finder
description: Find seniors, alumni and senior professionals from given universities in a given field, using web search over public LinkedIn profiles, then rank them by field, university and seniority match. Use when the user asks to find seniors, alumni, mentors or people to reach out to from a college or university in a domain (e.g. "find IIT Delhi alumni working in ML", "seniors from my college in quant finance"). No API keys needed.
---

# Senior finder

Use web search to find public LinkedIn profiles of people who match a university, a field and a seniority level, then rank them. It needs no API keys. Read only search results, and never open linkedin.com pages directly.

## 1. Get the inputs

Ask only for what the user hasn't given:
- **Universities:** one or more, by full name. Also use common short forms, e.g. "Indian Institute of Technology Delhi" and "IIT Delhi".
- **Field:** keywords for the domain, e.g. `machine learning, computer vision`.
- **Seniority:** optional. The default is `senior, lead, principal, staff, head, director, PhD`.
- **Location:** optional.
- **How many people:** the default is the top 20.

## 2. Build the queries

```bash
python3 scripts/rank.py queries --universities "IIT Delhi,Stanford University" --major "machine learning,computer vision" [--seniority "..."] [--location "India"]
```

Each output line is `university<TAB>query`, for example `site:linkedin.com/in "IIT Delhi" ("machine learning" OR "computer vision") ("senior" OR "lead" ...)`.

## 3. Search

Run each query with the web search tool. Search engines often drop some of the operators, so if a query returns few `linkedin.com/in/` results, also try:
- fewer OR terms: one field keyword and one seniority term at a time
- the query without quotes, or with the university's short form
- `"<university>" "<field keyword>" linkedin`

Plan on 2–5 searches per university. Keep only results whose URL contains `linkedin.com/in/`, which drops company pages, posts and directories.

## 4. Rank

Write every kept result to `results.json`, copying the title, URL and snippet exactly as the search returned them:

```json
[{"title": "Jane Doe - Senior ML Engineer - Google | LinkedIn", "url": "https://www.linkedin.com/in/janedoe", "snippet": "IIT Delhi ... machine learning ...", "university": "IIT Delhi"}]
```

Then run:

```bash
python3 scripts/rank.py rank results.json --universities "..." --major "..." [--seniority "..."] [--top 20] [--csv people.csv]
```

The script removes duplicates by profile URL and scores each person as `5 × field hits + 3 × university hits + 2 × seniority hits`, counting matches in the name, headline and snippet. It prints a Markdown table. If you can't run Python, apply the same score by hand.

## 5. Report

- Show the ranked table with each person's name, headline and a profile link. Add one line on why the top matches rank high.
- Leave out people whose snippet doesn't show the university, unless the user asks for them.
- Say plainly that the results only include public profiles a search engine has indexed, so coverage is partial and headlines may be out of date. The user should check each profile before reaching out.
- Report only what the search results show. Don't look for emails, phone numbers or other contact details, and don't guess them.
