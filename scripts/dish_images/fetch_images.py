"""One-off sourcing script (not part of the shipped app): finds CC-licensed
food photos on Wikimedia Commons, picks one per dish/fallback entry,
downloads + converts to WebP, and writes a manifest. Run manually, not in CI.

Commons' own search (action=query&list/generator=search, the "cirrus"
backend) returns cirrussearch-too-busy-error from this environment's shared
egress IP, so this uses the newer REST v1 search endpoint instead (a
different backend, not rate-limited the same way) to find candidate file
titles, then the classic action API's prop=imageinfo (by explicit title,
not a search) to get license/url/size -- that endpoint isn't cirrus either.
"""
import io
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image

HERE = Path(__file__).parent
OUT = HERE.parent.parent / "frontend" / "public" / "images" / "dishes"
OUT.mkdir(parents=True, exist_ok=True)

UA = "TwiggyGenieHackathonBot/1.0 (+https://github.com/sds4670/twiggy-genie)"
# Never NC (non-commercial) or ND (no-derivatives, and we resize/convert format).
ALLOWED_LICENSE_PREFIXES = ("cc0", "public domain", "pdm", "cc by ", "cc by-sa ", "cc by 2", "cc by 3", "cc by 4")

MEAT_WORDS = ("chicken", "mutton", "lamb", "fish", "prawn", "shrimp", "crab", "meat", "goat", "beef", "pork")


def _get(url: str, tries: int = 4):
    for attempt in range(tries):
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=25) as resp:
                return json.loads(resp.read())
        except Exception as e:
            wait = 15 * (attempt + 1)
            print(f"  ! {e}, waiting {wait}s...", file=sys.stderr)
            time.sleep(wait)
    return None


def _get_bytes(url: str, tries: int = 3) -> bytes | None:
    for attempt in range(tries):
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.read()
        except Exception as e:
            wait = 10 * (attempt + 1)
            print(f"  ! download {e}, waiting {wait}s...", file=sys.stderr)
            time.sleep(wait)
    return None


def search_file_titles(query: str, limit: int = 8) -> list[str]:
    qs = urllib.parse.urlencode({"q": query, "limit": limit})
    data = _get(f"https://commons.wikimedia.org/w/rest.php/v1/search/page?{qs}")
    if not data:
        return []
    return [p["title"] for p in data.get("pages", []) if p["title"].startswith("File:")
            and not p["title"].lower().endswith((".svg", ".pdf", ".ogv", ".webm", ".gif"))]


def imageinfo_for(titles: list[str]) -> dict:
    if not titles:
        return {}
    qs = urllib.parse.urlencode({
        "action": "query", "titles": "|".join(titles), "prop": "imageinfo",
        "iiprop": "url|size|extmetadata|mime", "iiurlwidth": "960", "format": "json",
    })
    data = _get(f"https://commons.wikimedia.org/w/api.php?{qs}")
    if not data:
        return {}
    pages = data.get("query", {}).get("pages", {})
    out = {}
    for p in pages.values():
        info = (p.get("imageinfo") or [None])[0]
        if info:
            out[p["title"]] = info
    return out


def license_ok(info: dict) -> bool:
    name = (info.get("extmetadata", {}).get("LicenseShortName", {}).get("value") or "").strip().lower()
    return any(name.startswith(p) for p in ALLOWED_LICENSE_PREFIXES)


def save_webp(raw_bytes: bytes, slug: str) -> str | None:
    try:
        im = Image.open(io.BytesIO(raw_bytes)).convert("RGB")
    except Exception as e:
        print(f"  ! bad image data: {e}", file=sys.stderr)
        return None
    im.thumbnail((960, 960))
    fname = f"{slug}.webp"
    im.save(OUT / fname, "WEBP", quality=78, method=6)
    return fname


def fetch_one(key: str, query: str, exclude_words=(), require_words=()):
    slug = re.sub(r"[^a-z0-9]+", "-", key.lower()).strip("-")
    titles = search_file_titles(query)
    if not titles:
        print(f"[{key}] NO CANDIDATES for query {query!r}")
        return None
    infos = imageinfo_for(titles)
    for title, info in infos.items():
        if not license_ok(info):
            continue
        w, h = info.get("width") or 0, info.get("height") or 0
        if w < 500 or h < 350:
            continue
        hay = f"{title} {info.get('extmetadata', {}).get('ObjectName', {}).get('value', '')} {info.get('extmetadata', {}).get('ImageDescription', {}).get('value', '')}".lower()
        if any(w_ in hay for w_ in exclude_words):
            continue
        if require_words and not any(w_ in hay for w_ in require_words):
            continue
        thumb = info.get("thumburl") or info.get("url")
        raw = _get_bytes(thumb)
        if not raw or len(raw) < 5000:
            continue
        fname = save_webp(raw, slug)
        if not fname:
            continue
        meta = info.get("extmetadata", {})
        entry = {
            "key": key, "file": fname, "query": query, "title": title,
            "artist": re.sub(r"<[^>]+>", "", meta.get("Artist", {}).get("value", "")).strip(),
            "license": meta.get("LicenseShortName", {}).get("value"),
            "license_url": meta.get("LicenseUrl", {}).get("value"),
            "source": info.get("descriptionurl"),
            "provider": "Wikimedia Commons",
        }
        print(f"[{key}] OK -> {fname}  ({title!r}, {entry['license']})")
        return entry
    print(f"[{key}] no acceptable candidate among {len(titles)} results")
    return None


def main():
    spec = json.loads((HERE / "spec.json").read_text(encoding="utf-8"))
    manifest_path = HERE / "manifest.json"
    existing = {}
    if manifest_path.exists():
        existing = {e["key"]: e for e in json.loads(manifest_path.read_text(encoding="utf-8"))}
    manifest = []
    for item in spec:
        key = item["key"]
        if key in existing and (OUT / existing[key]["file"]).exists():
            manifest.append(existing[key])
            print(f"[{key}] already have {existing[key]['file']}, skipping")
            continue
        entry = fetch_one(key, item["query"], tuple(item.get("exclude", [])), tuple(item.get("require", [])))
        if entry:
            manifest.append(entry)
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")  # save progress each step
        time.sleep(2.5)
    print(f"\n{len(manifest)}/{len(spec)} sourced.")
    missing = [i["key"] for i in spec if i["key"] not in {m["key"] for m in manifest}]
    if missing:
        print("MISSING:", missing)


if __name__ == "__main__":
    main()
