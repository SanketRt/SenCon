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

## Notes

- The Network tab only finds public profiles that Google has indexed, so some people will be missing and some snippets may be out of date.
- `app.py` runs with `debug=True`, which is for local use only. To deploy it, turn debug off and run the app under gunicorn or a similar server.
