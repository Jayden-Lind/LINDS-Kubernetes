#!/usr/bin/env python3
"""Put each camera RAW file in a stack under its HIF or JPG twin in Immich.

The CronJob in immich-auto-stack.yaml runs this script. It uses only the
Python standard library.

A pair is two images of the same owner, in the same folder, with the same
file name except for the extension (upper and lower case are the same):
- one RAW file: NEF, DNG, ...
- one picture that the camera or an editor made: HIF, HEIF, HEIC, JPG, JPEG.

The picture becomes the cover of the stack (the primary asset). If a name has
more than one picture, the cover is the first in this order: HIF, HEIF, HEIC,
JPG, JPEG. Immich makes the first ID in POST /api/stacks the primary asset.

The script reads only the images that are not in a stack and that Immich added
in the last LOOKBACK_DAYS days. It does not touch a name with two RAW files,
no RAW file, or a file of another type (TIF, PSD, MPO edits). The log shows
these names. A file whose twin came more than LOOKBACK_DAYS days earlier is
not seen: a run with a large LOOKBACK_DAYS finds it.

Environment:
  IMMICH_URL      The Immich server. Default: http://immich-server:2283
  IMMICH_API_KEY  An API key with asset.read, asset.update and stack.create.
  LOOKBACK_DAYS   Default: 7. Use a large value (400) to read all images.
  DRY_RUN         "true": show the pairs, but do not make stacks.

The exit code is 1 if Immich refused a stack or the API did not answer.
"""
import json
import os
import posixpath
import sys
import time
import urllib.error
import urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone

# The order of the cover types. The first type in the list wins.
COVER = ["hif", "heif", "heic", "jpg", "jpeg"]
RAW = {"nef", "nrw", "dng", "cr2", "cr3", "arw", "raf", "orf", "rw2", "pef", "srw"}

FIELDS = ("id", "ownerId", "originalPath", "originalFileName", "visibility")

API = os.environ.get("IMMICH_URL", "http://immich-server:2283").rstrip("/") + "/api"
KEY = os.environ.get("IMMICH_API_KEY", "").strip()
LOOKBACK_DAYS = float(os.environ.get("LOOKBACK_DAYS", "7"))
DRY_RUN = os.environ.get("DRY_RUN", "").lower() in ("1", "true", "yes")


def log(msg):
    print(f"{datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ} {msg}", flush=True)


def api(method, path, body=None):
    """Send one request. Try again 3 times if the server is down or gives 5xx."""
    data = None if body is None else json.dumps(body).encode()
    for attempt in range(1, 5):
        req = urllib.request.Request(
            API + path, data=data, method=method,
            headers={"x-api-key": KEY, "Content-Type": "application/json",
                     "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as err:
            text = err.read()[:300].decode(errors="replace")
            if err.code < 500 or attempt == 4:
                raise RuntimeError(f"{method} {path}: HTTP {err.code}: {text}") from None
        except (urllib.error.URLError, TimeoutError, ConnectionError) as err:
            if attempt == 4:
                raise RuntimeError(f"{method} {path}: {err}") from None
        time.sleep(10 * attempt)
    raise AssertionError("not reached")


def unstacked_images(since):
    """All images that are not in a stack and that Immich added after `since`."""
    page = 1
    while page:
        res = api("POST", "/search/metadata", {
            "type": "IMAGE", "withStacked": False, "createdAfter": since,
            "order": "asc", "size": 1000, "page": page})["assets"]
        # Keep only what the script uses: a run over all images holds
        # 155,000 of them, and the full records need 400 MiB.
        for item in res["items"]:
            yield {k: item[k] for k in FIELDS}
        page = int(res["nextPage"]) if res.get("nextPage") else None


def main():
    if not KEY:
        log("IMMICH_API_KEY is empty")
        return 1
    since = (datetime.now(timezone.utc) - timedelta(days=LOOKBACK_DAYS)) \
        .isoformat(timespec="seconds").replace("+00:00", "Z")

    groups = defaultdict(list)
    count = 0
    for asset in unstacked_images(since):
        count += 1
        folder, name = posixpath.split(asset["originalPath"])
        stem, ext = posixpath.splitext(name)
        groups[(asset["ownerId"], folder, stem.lower())].append(
            (ext.lstrip(".").lower(), asset))
    log(f"{count} images not in a stack, added since {since}")

    pairs, skipped = [], 0
    for (_, folder, _), members in sorted(groups.items()):
        if len(members) < 2:
            continue
        exts = "+".join(sorted(e for e, _ in members))
        raws = [a for e, a in members if e in RAW]
        covers = sorted(((COVER.index(e), a) for e, a in members if e in COVER),
                        key=lambda c: c[0])
        if len(raws) == 1 and covers and len(members) == len(covers) + 1:
            cover = covers[0][1]
            if any(a["visibility"] != cover["visibility"] for _, a in members):
                log(f"skip {folder}/{cover['originalFileName']}: {exts}, not the same visibility")
                skipped += 1
                continue
            others = [a for _, a in covers[1:]] + raws
            pairs.append((cover, others))
        else:
            log(f"skip {folder}/{members[0][1]['originalFileName']}: {exts}")
            skipped += 1

    made = failed = 0
    for cover, others in pairs:
        names = ", ".join(a["originalFileName"] for a in others)
        if DRY_RUN:
            log(f"would stack {cover['originalPath']} (cover) with {names}")
            continue
        try:
            stack = api("POST", "/stacks", {"assetIds": [cover["id"]] + [a["id"] for a in others]})
        except RuntimeError as err:
            log(f"FAILED {cover['originalPath']}: {err}")
            failed += 1
            continue
        if stack.get("primaryAssetId") != cover["id"]:
            log(f"FAILED {cover['originalPath']}: the cover is {stack.get('primaryAssetId')}")
            failed += 1
            continue
        log(f"stacked {cover['originalPath']} (cover) with {names}")
        made += 1

    log(f"pairs {len(pairs)}, stacked {made}, failed {failed}, skipped {skipped}"
        + (" (dry run)" if DRY_RUN else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except RuntimeError as err:
        log(f"FAILED: {err}")
        sys.exit(1)
