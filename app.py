#!/usr/bin/env python3
"""
app.py -- web backend for the senior/alumni finder.

Wraps the two CLI modules you already have:
  - scholar_senior_finder.py  (OpenAlex: researchers, free, deep data)
  - linkedin_xray_finder.py   (Serper X-ray: broad industry/alumni coverage)

Keys are read from the environment so they never reach the browser:
  export OPENALEX_API_KEY=...
  export SERPER_API_KEY=...

Run:
  pip install -r requirements.txt
  python app.py
  # open http://localhost:5000
"""

import os
from types import SimpleNamespace

from flask import Flask, jsonify, render_template, request

import scholar_senior_finder as scholars
import linkedin_xray_finder as linkedin

app = Flask(__name__)


def make_json_safe(obj):
    """Recursively convert sets -> sorted lists so results serialize to JSON."""
    if isinstance(obj, dict):
        return {k: make_json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (set, frozenset)):
        return sorted(make_json_safe(x) for x in obj)
    if isinstance(obj, (list, tuple)):
        return [make_json_safe(x) for x in obj]
    return obj


@app.route("/")
def index():
    # Tell the page which providers are configured so it can warn up front.
    return render_template(
        "index.html",
        has_openalex=bool(os.environ.get("OPENALEX_API_KEY")),
        has_serper=bool(os.environ.get("SERPER_API_KEY")),
    )


@app.route("/api/scholars", methods=["POST"])
def api_scholars():
    key = os.environ.get("OPENALEX_API_KEY")
    if not key:
        return jsonify(error="OPENALEX_API_KEY is not set on the server. "
                             "Get a free key at https://openalex.org/settings/api"), 400
    d = request.get_json(force=True) or {}
    if not (d.get("institutions") or "").strip():
        return jsonify(error="Please enter at least one university."), 400

    args = SimpleNamespace(
        institutions=d.get("institutions", ""),
        topics=d.get("topics", ""),
        from_year=int(d["from_year"]) if d.get("from_year") else None,
        max_works=int(d.get("max_works") or 400),
        min_papers=int(d.get("min_papers") or 1),
    )
    try:
        ranked = scholars.run(args, key)
    except SystemExit as e:        # the modules raise SystemExit on API errors
        return jsonify(error=str(e)), 502
    return jsonify(count=len(ranked), results=make_json_safe(ranked))


@app.route("/api/linkedin", methods=["POST"])
def api_linkedin():
    key = os.environ.get("SERPER_API_KEY")
    if not key:
        return jsonify(error="SERPER_API_KEY is not set on the server. "
                             "Get a free key at https://serper.dev"), 400
    d = request.get_json(force=True) or {}
    if not (d.get("universities") or "").strip():
        return jsonify(error="Please enter at least one university."), 400

    args = SimpleNamespace(
        universities=d.get("universities", ""),
        major=d.get("major", ""),
        seniority=d.get("seniority") or "senior,lead,principal,staff,head,director,PhD",
        location=d.get("location", ""),
        pages=int(d.get("pages") or 2),
        gl=d.get("gl") or "us",
        hl=d.get("hl") or "en",
    )
    try:
        ranked = linkedin.run(args, key)
    except SystemExit as e:
        return jsonify(error=str(e)), 502
    return jsonify(count=len(ranked), results=make_json_safe(ranked))


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
