# SenCon — find seniors & alumni in your field

A small Flask app with two finders. Neither scrapes LinkedIn.

- **Scholars:** finds researchers and alumni through [OpenAlex](https://openalex.org). Needs a free key.
- **Network:** finds public LinkedIn profiles through Google, using the [Serper](https://serper.dev) API (2,500 free searches), and ranks them by domain and seniority.

## Run

```bash
pip install -r requirements.txt
export OPENALEX_API_KEY=...   # https://openalex.org/settings/api
export SERPER_API_KEY=...     # https://serper.dev (Network tab only)
python app.py                 # http://localhost:5000
```

API keys stay on the server and never reach the browser.

Each finder also runs on its own from the command line. Use `--demo` to test it offline without a key:

```bash
python linkedin_xray_finder.py --demo
python scholar_senior_finder.py --demo
```

## No API keys: use it as a Claude skill

[`skills/senior-finder`](skills/senior-finder) runs the LinkedIn search inside Claude. Claude's own web search replaces Serper, and the skill keeps the app's query format and scoring. It works on a Claude Pro plan, with no keys.

- **Claude Code:** `cp -r skills/senior-finder ~/.claude/skills/`
- **claude.ai:** zip the `senior-finder` folder and upload it under Settings → Capabilities → Skills. Code execution must be turned on.

Then ask, for example: *"Find IIT Delhi alumni working in machine learning in India."*

The skill doesn't cover the Scholars tab, because OpenAlex needs a key.

## Notes

- The Network tab only finds public profiles that Google has indexed, so some people will be missing and some snippets may be out of date.
- `app.py` runs with `debug=True`, which is for local use only. To deploy it, turn debug off and run the app under gunicorn or a similar server.
