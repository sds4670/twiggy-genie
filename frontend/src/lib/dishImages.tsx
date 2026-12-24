/**
 * Representative dish photographs for discovery cards.
 *
 * Every image under /images/dishes/ is openly licensed (CC0, public domain,
 * CC BY or CC BY-SA) and sourced from Wikimedia Commons -- see
 * /images/dishes/ATTRIBUTION.md for the full per-image source/author/license
 * record. They are representative category photos (e.g. "a masala dosa"),
 * not a photo of this specific restaurant's actual dish, which is why every
 * card using one is captioned "Representative image".
 *
 * Mapping (.imgscratch/build_frontend_assets.py generates dishImageManifest.json
 * from the sourcing run's manifest) is deterministic and three-tiered:
 *   1. dishes[normalized dish name]      -- an exact photo for that dish
 *   2. fallbacks[cuisine|veg_type]       -- a cuisine+diet-appropriate photo
 *   3. generic[veg_type]                 -- a diet-appropriate catch-all
 * Diet (veg/nonveg/egg) is always part of the key, so a vegetarian dish can
 * never fall back to a non-vegetarian photo.
 */
import { useState } from 'react'
import manifest from './dishImageManifest.json'

const MANIFEST = manifest as { dishes: Record<string, string>; fallbacks: Record<string, string>; generic: Record<string, string> }

export interface DishLike {
  name: string
  cuisine?: string | null
  veg_type?: string
}

/** Strips the dataset's known trailing qualifiers ("Chicken Biryani (Large)"
 * -> "chicken biryani") -- matches .imgscratch/build_spec.py's norm(). */
function normalizeDishName(name: string): string {
  return name.replace(/\s*\((Large|Regular|Special|Combo)\)\s*$/i, '').trim().toLowerCase()
}

function dietBucket(vegType?: string): string {
  return vegType === 'nonveg' || vegType === 'egg' ? vegType : 'veg'
}

function imagePathsFor(dish: DishLike): string[] {
  const diet = dietBucket(dish.veg_type)
  const paths: string[] = []
  const exact = MANIFEST.dishes[normalizeDishName(dish.name)]
  if (exact) paths.push(exact)
  if (dish.cuisine) {
    const cuisineFallback = MANIFEST.fallbacks[`${dish.cuisine.toLowerCase()}|${diet}`]
    if (cuisineFallback) paths.push(cuisineFallback)
  }
  const generic = MANIFEST.generic[diet]
  if (generic) paths.push(generic)
  return paths.map((f) => `/images/dishes/${f}`)
}

/** A real photo with a loading skeleton and a cascading-fallback error state
 * (exact dish -> cuisine+diet fallback -> generic diet fallback -> a plain
 * placeholder if every photo 404s) -- never a broken image icon. */
export function DishPhoto({ dish, className }: { dish: DishLike; className?: string }) {
  const candidates = imagePathsFor(dish)
  const [index, setIndex] = useState(0)
  const [loaded, setLoaded] = useState(false)

  if (candidates.length === 0 || index >= candidates.length) {
    return (
      <div
        className={`flex items-center justify-center bg-cream-100 text-xs text-neutral-400 ${className ?? ''}`}
        aria-label={`No photo available for ${dish.name}`}
      >
        No photo available
      </div>
    )
  }

  return (
    <div className={`relative overflow-hidden bg-cream-100 ${className ?? ''}`}>
      {!loaded && <div className="absolute inset-0 animate-pulse bg-neutral-200" />}
      <img
        key={candidates[index]}
        src={candidates[index]}
        alt={`Representative photo of ${dish.name}`}
        title="Representative image -- not an actual photo of this restaurant's dish"
        loading="lazy"
        decoding="async"
        onLoad={() => setLoaded(true)}
        onError={() => {
          setLoaded(false)
          setIndex((i) => i + 1)
        }}
        className={`h-full w-full object-cover transition-opacity duration-200 ${loaded ? 'opacity-100' : 'opacity-0'}`}
      />
    </div>
  )
}
