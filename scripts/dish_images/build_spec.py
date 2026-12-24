import json
import re
from pathlib import Path

HERE = Path(__file__).parent
DATA = HERE.parent.parent / "data"

MEAT = ["chicken", "mutton", "lamb", "fish", "prawn", "shrimp", "crab", "meat", "goat", "beef", "pork"]

# (base dish name) -> explicit search query override when the literal name
# alone returns poor/irrelevant results (Indian-restaurant-menu naming isn't
# always a great photo search term on its own).
QUERY_OVERRIDE = {
    "Veg Thali (Coastal)": "south indian vegetarian thali",
    "Grilled Chicken Bowl": "grilled chicken bowl meal",
    "Veg Dum Biryani": "vegetable dum biryani",
    "Millet Khichdi": "khichdi indian food",
    "Rava Upma": "upma indian breakfast",
    "Sprouts Chaat": "sprouts chaat indian",
    "Peanut Chikki": "peanut chikki sweet",
}


def norm(n: str) -> str:
    return re.sub(r"\s*\((Large|Regular|Special|Combo)\)\s*$", "", n).strip()


def main():
    dishes = json.loads((DATA / "dishes.json").read_text(encoding="utf-8"))
    rests = {r["id"]: r for r in json.loads((DATA / "restaurants.json").read_text(encoding="utf-8"))}

    base_veg: dict[str, str] = {}
    cuisine_combo: set[tuple[str, str]] = set()
    for d in dishes:
        b = norm(d["name"])
        base_veg[b] = d["veg_type"]
        r = rests.get(d["restaurant_id"])
        if r:
            cuisine_combo.add((r["cuisine"], d["veg_type"]))

    spec = []
    for base, veg in sorted(base_veg.items()):
        query = QUERY_OVERRIDE.get(base, f"{base} food")
        entry = {"key": base, "query": query}
        if veg == "veg":
            entry["exclude"] = MEAT
        elif veg == "nonveg":
            entry["require"] = MEAT
        spec.append(entry)

    # Cuisine-level fallbacks for any future/unmapped dish, keyed "fallback:<cuisine>:<veg_type>".
    for cuisine, veg in sorted(cuisine_combo):
        query = f"{cuisine} {('vegetarian' if veg == 'veg' else 'non-vegetarian' if veg == 'nonveg' else 'egg')} food"
        entry = {"key": f"fallback:{cuisine}:{veg}", "query": query}
        if veg == "veg":
            entry["exclude"] = MEAT
        elif veg == "nonveg":
            entry["require"] = MEAT
        spec.append(entry)

    (HERE / "spec.json").write_text(json.dumps(spec, indent=2), encoding="utf-8")
    print(f"{len(spec)} entries written to spec.json")


if __name__ == "__main__":
    main()
