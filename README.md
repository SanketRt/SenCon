# The Index — find seniors & alumni in your field

A small web app over two complementary, **LinkedIn-scraping-free** finders:

| Tab | Source | Good for | Cost |
|-----|--------|----------|------|
| **Scholars** | OpenAlex | Researchers (grad students → professors), deep data, alumni detection | Free key |
| **The Network** | Google via Serper SERP API | Industry people on LinkedIn public profiles | 2,500 free, then ~$0.30–1/1k |

Your API keys live in the server's environment and never reach the browser.

## Setup

```bash
cd webapp
python -m venv .venv && source .venv/bin/activate      # optional
pip install -r requirements.txt
```

Get the (free) keys:
- OpenAlex — make an account at https://openalex.org, copy the key from https://openalex.org/settings/api
- Serper — sign up at https://serper.dev

```bash
export OPENALEX_API_KEY=your_openalex_key
export SERPER_API_KEY=your_serper_key      # only needed for the Network tab
python app.py
```

Open http://localhost:5000. (If a key is missing, that tab still loads and tells you what to set.)

## Files
- `app.py` — Flask backend; wraps the two modules, holds keys, exposes `/api/scholars` and `/api/linkedin`.
- `templates/index.html` — the single-page frontend.
- `scholar_senior_finder.py` / `linkedin_xray_finder.py` — the core logic (also runnable as CLIs; `--demo` works offline).

## Notes & limits
- The Network tab only sees **public** LinkedIn profiles Google has indexed, so coverage is partial and snippets can be stale — treat it as a ranked shortlist, then click through to connect.
- Serper scrapes Google (against Google's ToS, under established legal precedent); you never touch LinkedIn's servers.
- `debug=True` is for local use only — turn it off before deploying anywhere public, and put the app behind a real WSGI server (e.g. gunicorn).
