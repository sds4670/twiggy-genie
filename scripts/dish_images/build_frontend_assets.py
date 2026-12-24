"""Turns .imgscratch/manifest.json (the sourcing run's raw record) into the two
shipped artifacts: the deterministic lookup map the frontend imports, and a
human-readable attribution file served alongside the images."""
import json
from pathlib import Path

HERE = Path(__file__).parent
FRONTEND = HERE.parent.parent / "frontend"

manifest = json.loads((HERE / "manifest.json").read_text(encoding="utf-8"))

dishes: dict[str, str] = {}
fallbacks: dict[str, str] = {}
generic: dict[str, str] = {}

for e in manifest:
    key = e["key"]
    if key.startswith("fallback:"):
        _, cuisine, veg = key.split(":")
        fallbacks[f"{cuisine.lower()}|{veg}"] = e["file"]
    elif key.startswith("generic:"):
        generic[key.split(":")[1]] = e["file"]
    else:
        dishes[key.lower()] = e["file"]

lookup = {"dishes": dishes, "fallbacks": fallbacks, "generic": generic}
(FRONTEND / "src" / "lib" / "dishImageManifest.json").write_text(
    json.dumps(lookup, indent=2, ensure_ascii=False), encoding="utf-8")

lines = [
    "# Dish photo attribution",
    "",
    "Representative food photographs used on dish/discovery cards. All are",
    "openly licensed (CC0, public domain, CC BY or CC BY-SA) and sourced from",
    "Wikimedia Commons; resized and re-encoded to WebP for this app. These are",
    "representative category photos, not photos of the specific restaurant's",
    "actual dish.",
    "",
    "| Local file | Dish / category | Source title | Author | License |",
    "|---|---|---|---|---|",
]
for e in sorted(manifest, key=lambda e: e["file"]):
    author = e.get("artist") or "(unspecified -- see source page)"
    lines.append(
        f"| `{e['file']}` | {e['key']} | [{e['title']}]({e['source']}) | {author} | "
        f"[{e['license']}]({e.get('license_url', '')}) |"
    )
(FRONTEND / "public" / "images" / "dishes" / "ATTRIBUTION.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

print(f"dishes={len(dishes)} fallbacks={len(fallbacks)} generic={len(generic)}")
