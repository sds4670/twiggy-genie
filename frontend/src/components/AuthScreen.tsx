import { useState } from 'react'
import { ApiError, evalToken, getProfile, login, signup } from '../api'
import type { User } from '../types'

const CITIES = ['Bengaluru', 'Mumbai', 'Delhi', 'Hyderabad', 'Chennai', 'Pune']
const DIETS = ['nonveg', 'veg', 'jain', 'eggetarian']

export function AuthScreen({ onAuth }: { onAuth: (token: string, user: User) => void }) {
  const [mode, setMode] = useState<'login' | 'signup'>('login')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [city, setCity] = useState(CITIES[0])
  const [diet, setDiet] = useState(DIETS[0])
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    setError(null)
    setBusy(true)
    try {
      const result =
        mode === 'login' ? await login({ email, password }) : await signup({ email, password, city, diet })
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
      const { token } = await evalToken({ city, diet })
      const user = await getProfile(token)
      onAuth(token, user)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Something went wrong')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-neutral-50 px-4">
      <div className="w-full max-w-sm rounded-xl border border-neutral-200 bg-white p-6 shadow-sm">
        <h1 className="mb-1 flex items-baseline gap-1.5">
          <span className="text-2xl font-bold tracking-tight text-neutral-900">twiggy</span>
          <span className="rounded-full bg-orange-600 px-1.5 py-0.5 text-[10px] font-semibold text-white">Genie</span>
        </h1>
        <p className="mb-5 text-sm text-neutral-500">Order food by chatting with Genie.</p>

        <div className="mb-4 flex rounded-lg bg-neutral-100 p-1 text-sm">
          <button
            className={`flex-1 rounded-md py-1.5 ${mode === 'login' ? 'bg-white shadow-sm' : 'text-neutral-500'}`}
            onClick={() => setMode('login')}
          >
            Log in
          </button>
          <button
            className={`flex-1 rounded-md py-1.5 ${mode === 'signup' ? 'bg-white shadow-sm' : 'text-neutral-500'}`}
            onClick={() => setMode('signup')}
          >
            Sign up
          </button>
        </div>

        <form onSubmit={submit} className="space-y-3">
          <input
            type="email"
            required
            placeholder="Email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            className="w-full rounded-lg border border-neutral-300 px-3 py-2 text-sm outline-none focus:border-orange-500"
          />
          <input
            type="password"
            required
            minLength={8}
            placeholder="Password (8+ chars)"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            className="w-full rounded-lg border border-neutral-300 px-3 py-2 text-sm outline-none focus:border-orange-500"
          />
          {mode === 'signup' && (
            <div className="flex gap-2">
              <select
                value={city}
                onChange={(e) => setCity(e.target.value)}
                className="w-1/2 rounded-lg border border-neutral-300 px-2 py-2 text-sm"
              >
                {CITIES.map((c) => (
                  <option key={c}>{c}</option>
                ))}
              </select>
              <select
                value={diet}
                onChange={(e) => setDiet(e.target.value)}
                className="w-1/2 rounded-lg border border-neutral-300 px-2 py-2 text-sm"
              >
                {DIETS.map((d) => (
                  <option key={d}>{d}</option>
                ))}
              </select>
            </div>
          )}
          {error && <p className="text-sm text-red-600">{error}</p>}
          <button
            type="submit"
            disabled={busy}
            className="w-full rounded-lg bg-orange-600 py-2 text-sm font-medium text-white disabled:opacity-50"
          >
            {mode === 'login' ? 'Log in' : 'Create account'}
          </button>
        </form>

        <div className="my-4 flex items-center gap-2 text-xs text-neutral-400">
          <div className="h-px flex-1 bg-neutral-200" />
          or
          <div className="h-px flex-1 bg-neutral-200" />
        </div>

        <div className="flex gap-2">
          <select
            value={city}
            onChange={(e) => setCity(e.target.value)}
            className="w-1/2 rounded-lg border border-neutral-300 px-2 py-2 text-sm"
          >
            {CITIES.map((c) => (
              <option key={c}>{c}</option>
            ))}
          </select>
          <button
            onClick={tryAsGuest}
            disabled={busy}
            className="w-1/2 rounded-lg border border-neutral-300 py-2 text-sm font-medium text-neutral-700 disabled:opacity-50"
          >
            Try as guest
          </button>
        </div>
      </div>
    </div>
  )
}
