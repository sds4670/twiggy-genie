/**
 * Dish "photos" without any external image fetch or invented stock photo:
 * each category renders as a Unicode emoji (rendered by the user's own OS/
 * browser font -- not a downloaded asset, so there is nothing to license,
 * cache or lazy-load; it is also instantly obvious it's not a real photo of
 * the specific dish). Category is matched from the dish's own real name/
 * cuisine (backend/app/services/search.py), never invented.
 *
 * Sources/licenses: all 10 symbols below are standard Unicode emoji
 * characters, public domain as code points (Unicode Consortium); no
 * third-party image, photo or illustration file is used anywhere in this
 * mapping.
 */

export interface DishLike {
  name: string
  cuisine?: string | null
}

const CATEGORY_STYLE: Record<string, { emoji: string; bg: string }> = {
  biryani: { emoji: '\u{1F35B}', bg: 'bg-amber-50' },
  dosa: { emoji: '\u{1FAD3}', bg: 'bg-yellow-50' },
  south_indian: { emoji: '\u{1F359}', bg: 'bg-orange-50' },
  noodles: { emoji: '\u{1F35C}', bg: 'bg-red-50' },
  roll: { emoji: '\u{1F32F}', bg: 'bg-lime-50' },
  dessert: { emoji: '\u{1F36E}', bg: 'bg-pink-50' },
  seafood: { emoji: '\u{1F990}', bg: 'bg-cyan-50' },
  healthy: { emoji: '\u{1F957}', bg: 'bg-emerald-50' },
  rice: { emoji: '\u{1F35A}', bg: 'bg-stone-50' },
  curry: { emoji: '\u{1F372}', bg: 'bg-orange-50' },
}

// Checked in order; first match wins. Covers the dataset's actual dish-name
// vocabulary (see data/dishes.json), not guessed keywords.
const KEYWORD_RULES: [RegExp, string][] = [
  [/\bbiryani\b/, 'biryani'],
  [/\bdosa\b/, 'dosa'],
  [/\b(idli|vada|sambar|medu|upma|rava)\b/, 'south_indian'],
  [/\b(noodles|manchurian|hakka|schezwan|chilli|kung pao|spring roll)\b/, 'noodles'],
  [/\b(roll|kathi|wrap|pav|pao|dabeli|bhel|chaat|puri|pani)\b/, 'roll'],
  [/\b(gulab jamun|rasmalai|custard|brownie|chocolate|ice cream|jamun|halwa|kheer)\b/, 'dessert'],
  [/\b(crab|prawn|fish|shrimp)\b/, 'seafood'],
  [/\b(salad|sprouts|quinoa|millet|khichdi)\b/, 'healthy'],
  [/\b(rice|thali)\b/, 'rice'],
]

const CUISINE_FALLBACK: Record<string, string> = {
  biryani: 'biryani',
  chinese: 'noodles',
  desserts: 'dessert',
  healthy: 'healthy',
  'north indian': 'curry',
  seafood: 'seafood',
  'south indian': 'south_indian',
  'street food': 'roll',
}

/** Strips the dataset's known trailing qualifiers ("Chicken Biryani (Large)"
 * -> "chicken biryani") before matching -- only for category lookup, never
 * for what's actually shown to the user. */
function normalizeDishName(name: string): string {
  return name
    .replace(/\s*\((Coastal|Combo|Large|Regular|Special)\)\s*$/i, '')
    .trim()
    .toLowerCase()
}

function dishCategory({ name, cuisine }: DishLike): string {
  const norm = normalizeDishName(name)
  for (const [re, category] of KEYWORD_RULES) {
    if (re.test(norm)) return category
  }
  if (cuisine) {
    const fallback = CUISINE_FALLBACK[cuisine.toLowerCase()]
    if (fallback) return fallback
  }
  return 'curry'
}

export function DishIllustration({ dish, className }: { dish: DishLike; className?: string }) {
  const { emoji, bg } = CATEGORY_STYLE[dishCategory(dish)]
  return (
    <div className={`flex items-center justify-center ${bg} ${className ?? ''}`} aria-hidden="true">
      <span className="text-4xl">{emoji}</span>
    </div>
  )
}
