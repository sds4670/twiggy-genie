import { Eye, EyeOff, RotateCcw } from 'lucide-react'
import { useState } from 'react'
import { ApiError, evalToken, getProfile, login, signup } from '../api'
import { useBackendHealth } from '../lib/useBackendHealth'
import type { User } from '../types'

// A Render free-tier cold start can make the very first login/guest request
// hit the proxy before the container is actually up (a 5xx, or the fetch
// itself failing) -- that is not a real auth failure, so it gets a few quiet
// retries with backoff instead of an immediate, confusing error. A genuine
// 4xx (wrong password, validation) is never retried; it surfaces right away.
function isLikelyColdStartError(err: unknown): boolean {
  if (err instanceof ApiError) return err.status === 0 || err.status >= 500
  return true // a non-ApiError here means fetch itself failed/timed out
}

async function withColdStartRetry<T>(fn: () => Promise<T>): Promise<T> {
  const maxAttempts = 4
  for (let attempt = 1; attempt <= maxAttempts; attempt++) {
    try {
      return await fn()
    } catch (err) {
      if (attempt === maxAttempts || !isLikelyColdStartError(err)) throw err
      await new Promise((resolve) => setTimeout(resolve, Math.min(2000 * attempt, 6000)))
    }
  }
  throw new Error('unreachable')
}

const FEATURES = [
  'Just tell Genie what you want -- no menus to dig through',
  'Built on the open MCP standard, the same one powering today\u2019s best AI assistants',
  'Your diet and allergies are checked by the server on every order, not just promised',
  'Order by typing, talking, or mixing English and Hindi -- whatever is easiest',
  'Every order needs your explicit OK before it goes out, with a confirmation you can trust',
]

// Genuine dataset counts (backend/app/seed.py, verified against the live DB),
// never invented -- this is the one thing a landing page must never fudge.
const STATS: { value: string; label: string }[] = [
  { value: '120', label: 'Restaurants' },
  { value: '3,000', label: 'Dishes' },
  { value: '6', label: 'Cities' },
]

function BrandPanel() {
  return (
    <div className="flex flex-col gap-6 bg-cream-100 px-6 py-8 sm:px-10 sm:py-10 lg:h-screen lg:w-[45%] lg:justify-center lg:overflow-y-auto lg:px-14 lg:py-16">
      <span className="font-display inline-flex w-fit items-center gap-2 text-2xl font-semibold tracking-tight text-neutral-900">
        twiggy
        <span className="rounded-full bg-orange-600 px-2 py-0.5 text-xs font-semibold text-white">Genie</span>
      </span>
      <div>
        <h1 className="font-display text-3xl font-semibold tracking-tight text-neutral-900 sm:text-4xl">
          Your cravings. Your rules.
        </h1>
        <p className="mt-3 max-w-md text-sm leading-relaxed text-neutral-600 sm:text-base">
          Tell Genie what you want to eat. Get personalized food recommendations that respect
          your diet, allergies, budget and delivery preferences.
        </p>
      </div>
      <div className="hidden overflow-hidden rounded-2xl shadow-[0_8px_24px_-8px_rgba(0,0,0,0.12)] sm:block">
        <img
          src="/images/hero-food.webp"
          alt="A spread of Indian dishes (AI-generated representative image)"
          className="aspect-[3/1] w-full object-cover"
        />
      </div>
      <ul className="space-y-2.5">
        {FEATURES.map((f) => (
          <li key={f} className="flex items-center gap-2.5 text-sm text-neutral-700">
            <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-emerald-100 text-emerald-700">
              &#10003;
            </span>
            {f}
          </li>
        ))}
      </ul>
      <dl className="grid grid-cols-3 gap-4 border-t border-neutral-200/70 pt-5">
        {STATS.map((s) => (
          <div key={s.label}>
            <dt className="font-display text-2xl font-semibold text-orange-600">{s.value}</dt>
            <dd className="text-xs text-neutral-500">{s.label}</dd>
          </div>
        ))}
      </dl>
    </div>
  )
}

const CITIES = ['Bengaluru', 'Mumbai', 'Delhi', 'Hyderabad', 'Chennai', 'Pune']
const DIETS: { value: string; label: string }[] = [
  { value: 'nonveg', label: 'Non-vegetarian' },
  { value: 'veg', label: 'Vegetarian' },
  { value: 'eggetarian', label: 'Eggetarian' },
  { value: 'jain', label: 'Jain' },
]
// Canonical values Genie enforces (backend/app/services/constraints.py ALLERGENS) --
// shown with a friendlier label, but the value sent is always the real one.
const ALLERGENS: { value: string; label: string }[] = [
  { value: 'peanut', label: 'Peanut' },
  { value: 'tree_nut', label: 'Tree nut' },
  { value: 'dairy', label: 'Dairy' },
  { value: 'gluten', label: 'Gluten' },
  { value: 'soy', label: 'Soy' },
  { value: 'egg', label: 'Egg' },
  { value: 'shellfish', label: 'Shellfish' },
]

function FieldLabel({ children }: { children: React.ReactNode }) {
  return <label className="mb-1 block text-xs font-medium text-neutral-600">{children}</label>
}

const inputClass =
  'w-full rounded-xl border border-neutral-200 bg-white px-3.5 py-2.5 text-sm text-neutral-900 outline-none ' +
  'transition-colors placeholder:text-neutral-400 focus:border-orange-400 focus:ring-2 focus:ring-orange-100'

export function AuthScreen({ onAuth }: { onAuth: (token: string, user: User) => void }) {
  const [mode, setMode] = useState<'login' | 'signup' | 'guest'>('login')
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [city, setCity] = useState(CITIES[0])
  const [address, setAddress] = useState('')
  const [diet, setDiet] = useState(DIETS[0].value)
  const [allergens, setAllergens] = useState<string[]>([])
  const [budget, setBudget] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [showPassword, setShowPassword] = useState(false)
  // Render's free tier can sleep the backend after inactivity; a first request
  // can then take 20-30s to wake it. Rather than let a long silent spinner look
  // broken, say so honestly once it's been running a few seconds.
  const [slow, setSlow] = useState(false)
  const { status: backendStatus, retry: retryBackendHealth } = useBackendHealth()
  const waking = slow || backendStatus === 'slow' || backendStatus === 'timed_out'

  function withSlowHint<T>(fn: () => Promise<T>): Promise<T> {
    setSlow(false)
    const timer = setTimeout(() => setSlow(true), 4000)
    return fn().finally(() => {
      clearTimeout(timer)
      setSlow(false)
    })
  }

  function toggleAllergen(v: string) {
    setAllergens((cur) => (cur.includes(v) ? cur.filter((a) => a !== v) : [...cur, v]))
  }

  const sharedProfile = {
    city,
    diet,
    allergens,
    address,
    budget: budget ? Number(budget) : undefined,
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    setError(null)
    setBusy(true)
    try {
      const result = await withSlowHint(() =>
        withColdStartRetry(() =>
          mode === 'login'
            ? login({ email, password })
            : signup({ email, password, name, ...sharedProfile }),
        ),
      )
      onAuth(result.token, result.user)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Something went wrong')
    } finally {
      setBusy(false)
    }
  }

  async function tryAsGuest() {
    setError(null)
    setBusy(true)
    try {
      const { token } = await withSlowHint(() => withColdStartRetry(() => evalToken(sharedProfile)))
      const user = await getProfile(token)
      onAuth(token, user)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Something went wrong')
    } finally {
      setBusy(false)
    }
  }

  const showProfileFields = mode === 'signup' || mode === 'guest'
  const RIGHT_HEADING: Record<typeof mode, { title: string; sub: string }> = {
    login: { title: 'Welcome back', sub: 'Sign in to start ordering with Genie.' },
    signup: { title: 'Create your account', sub: 'A few quick details so Genie can order safely for you.' },
    guest: { title: 'Try it without an account', sub: 'A fully isolated session -- nothing to clean up afterwards.' },
  }
  const heading = RIGHT_HEADING[mode]

  return (
    <div className="flex min-h-screen flex-col bg-cream-50 lg:flex-row">
      <BrandPanel />
      <div className="flex flex-1 items-center justify-center px-4 py-10 lg:w-[55%]">
        <div className="w-full max-w-md">
          {(backendStatus === 'slow' || backendStatus === 'timed_out') && (
            <div
              role="status"
              className="mb-4 flex items-center gap-2.5 rounded-xl border border-neutral-200 bg-white px-3.5 py-2.5 text-xs text-neutral-600 shadow-sm"
            >
              <span className="relative flex h-2 w-2 shrink-0">
                <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-orange-400 opacity-75" />
                <span className="relative inline-flex h-2 w-2 rounded-full bg-orange-500" />
              </span>
              {backendStatus === 'timed_out' ? (
                <>
                  <span className="flex-1">
                    This is taking longer than expected to reach our free-tier server.
                  </span>
                  <button
                    type="button"
                    onClick={retryBackendHealth}
                    className="flex shrink-0 items-center gap-1 rounded-full border border-neutral-300 px-2.5 py-1 font-medium text-neutral-700 hover:border-neutral-400"
                  >
                    <RotateCcw size={12} /> Retry
                  </button>
                </>
              ) : (
                <span>Genie is getting ready -- feel free to look around while we wake up the server.</span>
              )}
            </div>
          )}
          <div className="mb-6">
            <h2 className="font-display text-2xl font-semibold tracking-tight text-neutral-900">{heading.title}</h2>
            <p className="mt-1.5 text-sm text-neutral-500">{heading.sub}</p>
          </div>

          <div className="rounded-2xl border border-neutral-200/70 bg-white p-6 shadow-[0_1px_3px_rgba(0,0,0,0.04),0_8px_24px_-8px_rgba(0,0,0,0.08)]">
            {mode !== 'guest' && (
              <button
                type="button"
                onClick={() => setMode('guest')}
                className="mb-4 flex w-full items-center justify-between rounded-xl border border-orange-200 bg-orange-50 px-4 py-2.5 text-left text-sm font-medium text-orange-700 transition-colors hover:border-orange-300"
              >
                Explore Genie &mdash; no account required
                <span aria-hidden="true">&rarr;</span>
              </button>
            )}
            <div className="mb-5 flex rounded-xl bg-neutral-100 p-1 text-sm">
              {(['login', 'signup'] as const).map((m) => (
                <button
                  key={m}
                  type="button"
                  onClick={() => setMode(m)}
                  className={
                    'flex-1 rounded-lg py-1.5 font-medium capitalize transition-colors ' +
                    (mode === m ? 'bg-white text-neutral-900 shadow-sm' : 'text-neutral-500 hover:text-neutral-700')
                  }
                >
                  {m}
                </button>
              ))}
            </div>

            <form onSubmit={mode === 'guest' ? (e) => e.preventDefault() : submit} className="space-y-4">
              {mode !== 'guest' && (
                <div className="space-y-3">
                  {mode === 'signup' && (
                    <div>
                      <FieldLabel>Name</FieldLabel>
                      <input
                        placeholder="What should Genie call you?"
                        value={name}
                        onChange={(e) => setName(e.target.value)}
                        className={inputClass}
                      />
                    </div>
                  )}
                  <div>
                    <FieldLabel>Email</FieldLabel>
                    <input
                      type="email"
                      required
                      placeholder="you@example.com"
                      value={email}
                      onChange={(e) => setEmail(e.target.value)}
                      className={inputClass}
                    />
                  </div>
                  <div>
                    <FieldLabel>Password</FieldLabel>
                    <div className="relative">
                      <input
                        type={showPassword ? 'text' : 'password'}
                        required
                        minLength={8}
                        placeholder="8+ characters"
                        value={password}
                        onChange={(e) => setPassword(e.target.value)}
                        className={`${inputClass} pr-10`}
                      />
                      <button
                        type="button"
                        onClick={() => setShowPassword((v) => !v)}
                        aria-label={showPassword ? 'Hide password' : 'Show password'}
                        className="absolute inset-y-0 right-0 flex w-9 items-center justify-center text-neutral-400 hover:text-neutral-600"
                      >
                        {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
                      </button>
                    </div>
                  </div>
                </div>
              )}

              {showProfileFields && (
                <div className="space-y-3 border-t border-neutral-100 pt-4">
                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <FieldLabel>City</FieldLabel>
                      <select value={city} onChange={(e) => setCity(e.target.value)} className={inputClass}>
                        {CITIES.map((c) => (
                          <option key={c}>{c}</option>
                        ))}
                      </select>
                    </div>
                    <div>
                      <FieldLabel>Budget (optional)</FieldLabel>
                      <input
                        type="number"
                        min={1}
                        placeholder="e.g. 400"
                        value={budget}
                        onChange={(e) => setBudget(e.target.value)}
                        className={inputClass}
                      />
                    </div>
                  </div>
                  <div>
                    <FieldLabel>Delivery address (optional)</FieldLabel>
                    <input
                      placeholder="Flat, street, landmark"
                      value={address}
                      onChange={(e) => setAddress(e.target.value)}
                      className={inputClass}
                    />
                  </div>
                  <div>
                    <FieldLabel>Diet</FieldLabel>
                    <div className="flex flex-wrap gap-1.5">
                      {DIETS.map((d) => (
                        <button
                          key={d.value}
                          type="button"
                          onClick={() => setDiet(d.value)}
                          className={
                            'rounded-full border px-3 py-1.5 text-xs font-medium transition-colors ' +
                            (diet === d.value
                              ? 'border-orange-500 bg-orange-50 text-orange-700'
                              : 'border-neutral-200 text-neutral-600 hover:border-neutral-300')
                          }
                        >
                          {d.label}
                        </button>
                      ))}
                    </div>
                  </div>
                  <div>
                    <FieldLabel>Allergies Genie must always avoid</FieldLabel>
                    <div className="flex flex-wrap gap-1.5">
                      {ALLERGENS.map((a) => {
                        const on = allergens.includes(a.value)
                        return (
                          <button
                            key={a.value}
                            type="button"
                            onClick={() => toggleAllergen(a.value)}
                            aria-pressed={on}
                            className={
                              'rounded-full border px-3 py-1.5 text-xs font-medium transition-colors ' +
                              (on
                                ? 'border-red-400 bg-red-50 text-red-700'
                                : 'border-neutral-200 text-neutral-600 hover:border-neutral-300')
                            }
                          >
                            {on && <span className="mr-1">&#10003;</span>}
                            {a.label}
                          </button>
                        )
                      })}
                    </div>
                  </div>
                  <p className="rounded-lg bg-cream-100 px-3 py-2 text-[11px] leading-relaxed text-neutral-600">
                    Genie treats your diet and allergies as hard limits, checked in code every time, not just
                    something it tries to remember -- it can only make them stricter later, never looser, and
                    it re-checks them again right before any order is placed.
                  </p>
                </div>
              )}

              {error && <p className="text-sm text-red-600">{error}</p>}
              {waking && (
                <p className="rounded-lg bg-cream-100 px-3 py-2 text-[11px] leading-relaxed text-neutral-500">
                  Still working -- our free-tier server can take 20-30s to wake up if it's been idle.
                </p>
              )}

              {mode === 'guest' ? (
                <button
                  type="button"
                  onClick={tryAsGuest}
                  disabled={busy}
                  className="w-full rounded-xl bg-neutral-900 py-2.5 text-sm font-medium text-white transition-opacity hover:opacity-90 disabled:opacity-50"
                >
                  {busy ? (waking ? 'Waking up the server…' : 'Setting up your guest session…') : 'Continue as guest'}
                </button>
              ) : (
                <button
                  type="submit"
                  disabled={busy}
                  className="w-full rounded-xl bg-orange-600 py-2.5 text-sm font-medium text-white transition-opacity hover:opacity-90 disabled:opacity-50"
                >
                  {busy ? (waking ? 'Waking up the server…' : 'Please wait…') : mode === 'login' ? 'Log in' : 'Create account'}
                </button>
              )}
            </form>
          </div>
          <p className="mt-4 text-center text-xs text-neutral-500">
            Guest sessions are fully isolated and perfect for a quick look around.
          </p>
        </div>
      </div>
    </div>
  )
}
