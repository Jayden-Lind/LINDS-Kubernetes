#!/usr/bin/env python3
"""The popular movies of one Prowlarr indexer, as a list for Radarr.

Radarr reads http://tracker-popular:8080/movies.json with a "StevenLu Custom"
import list. This program fills that list from Prowlarr: it asks one indexer
for its movie torrents with the most seeders, adds the seeders of all torrents
of the same movie, and gives the movies with the highest sums.

The indexer must give its results sorted by seeders. It is a second entry of
the private tracker in Prowlarr with that sort order (README.md).

SAFETY: Radarr deletes a movie that is on no list. An empty list from here
would delete the library. So this program never gives an empty or short list:
when it has no good list, the answer is HTTP 503, and Radarr then does not
clean the library.

Only the standard library is used.
"""

import datetime
import json
import logging
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PROWLARR_URL = os.environ.get("PROWLARR_URL", "http://prowlarr:9696").rstrip("/")
PROWLARR_API_KEY = os.environ.get("PROWLARR_API_KEY", "")
# The name of the indexer in Prowlarr.
INDEXER = os.environ.get("POPULAR_INDEXER", "")
# One search for each category. Each search gives one page of the indexer.
CATEGORIES = [c for c in os.environ.get("CATEGORIES", "2040,2045,2050,2080").split(",") if c]
# How many movies the list has.
TOP_N = int(os.environ.get("TOP_N", "50"))
# Only movies of this year and of the years before it, this many in total.
# 2 = this year and last year. 0 = movies of all years.
NEWEST_YEARS = int(os.environ.get("NEWEST_YEARS", "2"))
# A result with fewer movies than this is an error, not a list.
MIN_MOVIES = int(os.environ.get("MIN_MOVIES", "10"))
REFRESH_HOURS = float(os.environ.get("REFRESH_HOURS", "6"))
# The last good list is given for this long while Prowlarr or the tracker
# does not answer. After that the answer is HTTP 503.
MAX_STALE_HOURS = float(os.environ.get("MAX_STALE_HOURS", "72"))
PORT = int(os.environ.get("PORT", "8080"))

log = logging.getLogger("tracker-popular")

_lock = threading.Lock()
_state = {"movies": None, "updated": 0.0, "error": "no list yet"}

_YEAR = re.compile(r"(?<!\d)(19\d\d|20\d\d)(?!\d)")
_RESOLUTION = re.compile(r"(?i)(?<![a-z0-9])(2160p|1080p|1080i|720p|576p|480p)")


def prowlarr(path, **params):
    url = f"{PROWLARR_URL}/api/v1/{path}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(url, headers={"X-Api-Key": PROWLARR_API_KEY})
    with urllib.request.urlopen(request, timeout=120) as response:
        return json.load(response)


def title_and_year(release):
    """Split 'Some.Movie.2026.1080p.WEB.x265-GRP' into ('Some Movie', 2026)."""
    head = _RESOLUTION.split(release, maxsplit=1)[0]
    limit = datetime.date.today().year + 1
    years = [m for m in _YEAR.finditer(head) if int(m.group(1)) <= limit]
    # The year of the movie is the last one: "Blade Runner 2049 2017".
    years = [m for m in years if m.start() > 0] or years
    if not years:
        return None, None
    match = years[-1]
    title = re.sub(r"[._]+", " ", head[: match.start()]).strip(" -([")
    return title or None, int(match.group(1))


def build():
    indexers = [i for i in prowlarr("indexer") if i.get("name") == INDEXER]
    if not indexers:
        raise RuntimeError("Prowlarr has no indexer with the name in POPULAR_INDEXER")
    indexer_id = indexers[0]["id"]

    movies = {}
    for category in CATEGORIES:
        results = prowlarr(
            "search", query="", indexerIds=indexer_id, categories=category, type="search", limit=100, offset=0
        )
        log.info("category %s: %d torrents", category, len(results))
        for result in results:
            imdb = result.get("imdbId") or 0
            if not imdb:
                continue
            title, year = title_and_year(result.get("title") or "")
            if title is None:
                continue
            movie = movies.setdefault(imdb, {"title": title, "year": year, "seeders": 0, "torrents": 0, "ids": set()})
            if result.get("guid") in movie["ids"]:
                continue
            movie["ids"].add(result.get("guid"))
            movie["seeders"] += result.get("seeders") or 0
            movie["torrents"] += 1

    if NEWEST_YEARS > 0:
        oldest = datetime.date.today().year - NEWEST_YEARS + 1
        movies = {k: v for k, v in movies.items() if v["year"] >= oldest}
    ranked = sorted(movies.items(), key=lambda kv: -kv[1]["seeders"])[:TOP_N]
    if len(ranked) < MIN_MOVIES:
        raise RuntimeError(f"only {len(ranked)} movies, fewer than MIN_MOVIES={MIN_MOVIES}")
    return [
        {
            "title": v["title"],
            "imdb_id": f"tt{int(k):07d}",
            "year": v["year"],
            "seeders": v["seeders"],
            "torrents": v["torrents"],
        }
        for k, v in ranked
    ]


def refresh_forever():
    while True:
        try:
            movies = build()
            with _lock:
                _state.update(movies=movies, updated=time.time(), error=None)
            log.info("list updated: %d movies, first: %s", len(movies), movies[0]["title"])
            delay = REFRESH_HOURS * 3600
        except Exception as error:  # pylint: disable=broad-except
            # Never the URL: it does not hold the key, but keep the log plain.
            text = f"{type(error).__name__}: {error}"
            with _lock:
                _state["error"] = text
            log.warning("no new list: %s", text)
            delay = 600
        time.sleep(delay)


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body):
        data = json.dumps(body, indent=1).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):  # pylint: disable=invalid-name
        path = self.path.split("?", 1)[0]
        with _lock:
            movies, updated, error = _state["movies"], _state["updated"], _state["error"]
        age_hours = (time.time() - updated) / 3600 if updated else None
        good = movies is not None and age_hours is not None and age_hours <= MAX_STALE_HOURS

        if path == "/healthz":
            self._send(200, {"ok": True})
        elif path == "/movies.json":
            if good:
                # The format of https://github.com/sjlu/popular-movies.
                self._send(200, [{"title": m["title"], "imdb_id": m["imdb_id"], "poster_url": ""} for m in movies])
            else:
                self._send(503, {"error": error or "the list is too old"})
        elif path == "/":
            # For a person: the list with the numbers that made it.
            self._send(
                200 if good else 503,
                {"good": good, "age_hours": age_hours and round(age_hours, 1), "last_error": error, "movies": movies},
            )
        else:
            self._send(404, {"error": "not found"})

    def log_message(self, format, *args):  # pylint: disable=redefined-builtin
        if "/healthz" not in (args[0] if args else ""):
            log.info("%s %s", self.address_string(), format % args)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)
    if not PROWLARR_API_KEY or not INDEXER:
        log.error("PROWLARR_API_KEY and POPULAR_INDEXER are necessary")
        return 2
    threading.Thread(target=refresh_forever, daemon=True).start()
    ThreadingHTTPServer(("", PORT), Handler).serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
