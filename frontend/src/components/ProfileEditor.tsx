import { useState } from 'react'
import { ApiError, putProfile } from '../api'
import type { User } from '../types'

const CITIES = ['Bengaluru', 'Mumbai', 'Delhi', 'Hyderabad', 'Chennai', 'Pune']
const DIETS: { value: string; label: string }[] = [
  { value: 'nonveg', label: 'Non-veg' },
  { value: 'veg', label: 'Veg' },
  { value: 'eggetarian', label: 'Eggetarian' },
  { value: 'jain', label: 'Jain' },
]
const ALLERGENS: { value: string; label: string }[] = [
  { value: 'peanut', label: 'Peanut' },
  { value: 'tree_nut', label: 'Tree nut' },
  { value: 'dairy', label: 'Dairy' },
  { value: 'gluten', label: 'Gluten' },
  { value: 'soy', label: 'Soy' },
  { value: 'egg', label: 'Egg' },
  { value: 'shellfish', label: 'Shellfish' },
]

const inputClass =
  'w-full rounded-lg border border-neutral-200 bg-white px-2.5 py-1.5 text-xs text-neutral-900 outline-none focus:border-orange-400'

/** Lets the user edit their own standing profile (city/diet/allergens/budget/
 * address) -- NOT the same thing as a request-scoped constraint tightening
 * inside a chat message (cart.py's request_diet/request_allergens). This goes
 * straight to PUT /api/profile (services layer re-validates everything there
 * too), then the cart/chat continue to use whatever constraints are already
 * active on the open cart, unaffected until the next add_to_cart. */
export function ProfileEditor({ token, user, onClose, onSaved }: {
  token: string
  user: User
  onClose: () => void
  onSaved: (u: User) => void
}) {
  const [city, setCity] = useState(user.city)
  const [diet, setDiet] = useState(user.diet)
  const [allergens, setAllergens] = useState<string[]>(user.allergens)
  const [budget, setBudget] = useState(user.budget != null ? String(user.budget) : '')
  const [address, setAddress] = useState(user.address)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  function toggleAllergen(v: string) {
    setAllergens((cur) => (cur.includes(v) ? cur.filter((a) => a !== v) : [...cur, v]))
  }

  async function save() {
    setBusy(true)
    setError(null)
    try {
      const updated = await putProfile(token, {
        city, diet, allergens, address, budget: budget ? Number(budget) : undefined,
      })
      onSaved(updated)
      onClose()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not save profile')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="fixed inset-0 z-30 flex items-start justify-center bg-black/20 p-4 pt-20" onClick={onClose}>
      <div
        className="w-full max-w-sm rounded-2xl border border-neutral-200 bg-white p-4 shadow-lg animate-fade-in-up"
        onClick={(e) => e.stopPropagation()}
      >
        <h3 className="font-display mb-3 text-sm font-semibold text-neutral-900">Your profile</h3>
        <div className="space-y-3">
          <div className="grid grid-cols-2 gap-2">
            <select value={city} onChange={(e) => setCity(e.target.value)} className={inputClass}>
              {CITIES.map((c) => (
                <option key={c}>{c}</option>
              ))}
            </select>
            <input
              type="number"
              min={1}
              placeholder="Budget"
              value={budget}
              onChange={(e) => setBudget(e.target.value)}
              className={inputClass}
            />
          </div>
          <input
            placeholder="Delivery address"
            value={address}
            onChange={(e) => setAddress(e.target.value)}
            className={inputClass}
          />
          <div className="flex flex-wrap gap-1.5">
            {DIETS.map((d) => (
              <button
                key={d.value}
                type="button"
                onClick={() => setDiet(d.value)}
                className={
                  'rounded-full border px-2.5 py-1 text-[11px] font-medium ' +
                  (diet === d.value ? 'border-orange-500 bg-orange-50 text-orange-700' : 'border-neutral-200 text-neutral-600')
                }
              >
                {d.label}
              </button>
            ))}
          </div>
          <div className="flex flex-wrap gap-1.5">
            {ALLERGENS.map((a) => {
              const on = allergens.includes(a.value)
              return (
                <button
                  key={a.value}
                  type="button"
                  onClick={() => toggleAllergen(a.value)}
                  className={
                    'rounded-full border px-2.5 py-1 text-[11px] font-medium ' +
                    (on ? 'border-red-400 bg-red-50 text-red-700' : 'border-neutral-200 text-neutral-600')
                  }
                >
                  {on && <span className="mr-1">&#10003;</span>}
                  {a.label}
                </button>
              )
            })}
          </div>
          {error && <p className="text-xs text-red-600">{error}</p>}
          <div className="flex gap-2 pt-1">
            <button
              onClick={onClose}
              className="flex-1 rounded-lg border border-neutral-200 py-2 text-xs font-medium text-neutral-600"
            >
              Cancel
            </button>
            <button
              onClick={save}
              disabled={busy}
              className="flex-1 rounded-lg bg-orange-600 py-2 text-xs font-medium text-white disabled:opacity-50"
            >
              {busy ? 'Saving…' : 'Save'}
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
