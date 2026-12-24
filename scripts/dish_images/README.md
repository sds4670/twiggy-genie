# Dish photo sourcing

One-off scripts used to source representative, openly-licensed dish photos
(Wikimedia Commons: CC0, public domain, CC BY or CC BY-SA only -- never NC or
ND, since images are resized/re-encoded) for the frontend's discovery cards.
Not part of the running app; run manually if the dish catalog changes.

1. `build_spec.py` -- reads `data/dishes.json` + `data/restaurants.json`,
   normalizes dish names (strips Large/Regular/Special/Combo), and writes
   `spec.json`: one search query per unique dish plus per-cuisine/diet
   fallback, with meat-word include/exclude filters so a vegetarian dish can
   never end up with a non-vegetarian photo.
2. `fetch_images.py` -- resolves each `spec.json` entry via Wikimedia
   Commons (REST search + classic imageinfo API), picks the first
   acceptably-licensed, decently-sized, diet-consistent candidate, converts
   it to WebP (capped at 960px, quality 78) into
   `frontend/public/images/dishes/`, and records everything in
   `manifest.json`. Safe to re-run -- skips files already on disk.
3. `build_frontend_assets.py` -- turns `manifest.json` into the two shipped
   artifacts: `frontend/src/lib/dishImageManifest.json` (the deterministic
   dish/cuisine/diet -> filename lookup the frontend imports) and
   `frontend/public/images/dishes/ATTRIBUTION.md` (title/author/license/
   source link for every image, served alongside the images themselves).
