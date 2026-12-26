import { Mic, MicOff } from 'lucide-react'
import { useRef, useState } from 'react'
import { SPEECH_LOCALE, type GenieLanguage } from '../lib/speak'

// Minimal surface of the Web Speech API this component needs -- not in
// lib.dom.d.ts, and only some browsers (Chrome/Edge) implement it.
interface SpeechRecognitionLike extends EventTarget {
  lang: string
  interimResults: boolean
  maxAlternatives: number
  start(): void
  stop(): void
  onresult: ((ev: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null
  onerror: ((ev: { error: string }) => void) | null
  onend: (() => void) | null
}

function getSpeechRecognition(): (new () => SpeechRecognitionLike) | null {
  const w = window as unknown as Record<string, unknown>
  return (w.SpeechRecognition || w.webkitSpeechRecognition || null) as (new () => SpeechRecognitionLike) | null
}

/** Client-side only, no new dependency: fills the chat input from speech
 * instead of sending on its own, so the user can still edit before sending. */
export function VoiceButton({
  disabled,
  onResult,
  language,
}: {
  disabled: boolean
  onResult: (text: string) => void
  language: GenieLanguage
}) {
  const [listening, setListening] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const recRef = useRef<SpeechRecognitionLike | null>(null)
  const Ctor = getSpeechRecognition()

  if (!Ctor) {
    return (
      <span
        title="Voice input isn't supported in this browser -- try Chrome or Edge, or type instead"
        className="flex h-9 w-9 shrink-0 items-center justify-center text-neutral-300"
      >
        <MicOff size={18} />
      </span>
    )
  }

  function toggle() {
    setError(null)
    if (listening) {
      recRef.current?.stop()
      return
    }
    const rec = new Ctor!()
    rec.lang = SPEECH_LOCALE[language]
    rec.interimResults = false
    rec.maxAlternatives = 1
    rec.onresult = (ev) => onResult(ev.results[0][0].transcript)
    rec.onend = () => setListening(false)
    rec.onerror = (ev) => {
      setListening(false)
      setError(
        ev.error === 'not-allowed' || ev.error === 'permission-denied' || ev.error === 'service-not-allowed'
          ? 'Microphone access was denied -- allow it in your browser settings to use voice input.'
          : 'Voice input failed -- please try again or type instead.',
      )
    }
    recRef.current = rec
    try {
      rec.start()
      setListening(true)
    } catch {
      setError('Could not start the microphone.')
    }
  }

  return (
    <div className="relative flex shrink-0 items-center">
      <button
        type="button"
        onClick={toggle}
        disabled={disabled}
        aria-pressed={listening}
        title={listening ? 'Stop listening' : 'Speak your order'}
        className={
          'flex h-9 w-9 shrink-0 items-center justify-center rounded-full disabled:opacity-50 ' +
          (listening ? 'bg-orange-50 text-orange-600' : 'text-neutral-400 hover:text-neutral-600')
        }
      >
        <Mic size={18} />
      </button>
      {listening && (
        <span className="absolute -top-5 left-1/2 -translate-x-1/2 whitespace-nowrap text-[10px] font-medium text-orange-500">
          Listening&hellip;
        </span>
      )}
      {error && (
        <span
          role="alert"
          className="absolute top-full left-1/2 z-10 mt-1 w-40 -translate-x-1/2 rounded-md bg-neutral-900 px-2 py-1 text-[10px] text-white shadow-lg"
        >
          {error}
        </span>
      )}
    </div>
  )
}
