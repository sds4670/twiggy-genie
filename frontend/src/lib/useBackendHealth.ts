import { useEffect, useRef, useState } from 'react'
import { checkHealth } from '../api'

export type BackendStatus = 'checking' | 'slow' | 'ready' | 'timed_out'

// Render's free tier sleeps the backend after inactivity; the first request
// after that can take ~20-30s while the container wakes up. Polling the
// cheap, unauthenticated /health endpoint with bounded backoff -- starting
// the moment the app loads, not when the user clicks something -- lets the
// landing page show an honest "waking up" status instead of a silent wait
// or a confusing error on someone's first login/guest attempt.
const SLOW_AFTER_MS = 4000 // only bother the user if it's taking a noticeable while
const TIMEOUT_AFTER_MS = 45000 // offer a manual retry past this point
const BACKOFF_START_MS = 1500
const BACKOFF_MAX_MS = 6000
const REQUEST_TIMEOUT_MS = 10000

/** Polls /health with bounded backoff from mount until it succeeds, times
 * out, or the caller asks for a retry. No fake progress -- just a coarse
 * checking/slow/ready/timed_out status a caller can show a plain message for. */
export function useBackendHealth() {
  const [status, setStatus] = useState<BackendStatus>('checking')
  const generationRef = useRef(0)

  function start() {
    const generation = (generationRef.current += 1)
    const startedAt = Date.now()
    setStatus('checking')

    async function attempt() {
      if (generationRef.current !== generation) return
      const controller = new AbortController()
      const abortTimer = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS)
      const ok = await checkHealth(controller.signal)
      clearTimeout(abortTimer)
      if (generationRef.current !== generation) return

      if (ok) {
        setStatus('ready')
        return
      }
      const elapsed = Date.now() - startedAt
      if (elapsed >= TIMEOUT_AFTER_MS) {
        setStatus('timed_out')
        return
      }
      setStatus(elapsed >= SLOW_AFTER_MS ? 'slow' : 'checking')
      const attemptIndex = Math.floor(elapsed / BACKOFF_START_MS)
      const delay = Math.min(BACKOFF_START_MS * 2 ** attemptIndex, BACKOFF_MAX_MS)
      setTimeout(attempt, delay)
    }

    void attempt()
  }

  useEffect(() => {
    start()
    return () => {
      generationRef.current += 1 // cancel any in-flight polling from this instance
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  return { status, retry: start }
}
