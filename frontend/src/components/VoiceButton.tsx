import { useRef, useState } from 'react'

// Minimal surface of the Web Speech API this component needs -- not in
// lib.dom.d.ts, and only some browsers (Chrome/Edge) implement it.
interface SpeechRecognitionLike extends EventTarget {
  lang: string
  interimResults: boolean
  maxAlternatives: number
  start(): void
  stop(): void
  onresult: ((ev: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null
  onerror: (() => void) | null
  onend: (() => void) | null
}

function getSpeechRecognition(): (new () => SpeechRecognitionLike) | null {
  const w = window as unknown as Record<string, unknown>
  return (w.SpeechRecognition || w.webkitSpeechRecognition || null) as (new () => SpeechRecognitionLike) | null
}

/** Client-side only, no new dependency: fills the chat input from speech
 * instead of sending on its own, so the user can still edit before sending. */
export function VoiceButton({ disabled, onResult }: { disabled: boolean; onResult: (text: string) => void }) {
  const [listening, setListening] = useState(false)
  const recRef = useRef<SpeechRecognitionLike | null>(null)
  const Ctor = getSpeechRecognition()
  if (!Ctor) return null

  function toggle() {
    if (listening) {
      recRef.current?.stop()
      return
    }
    const rec = new Ctor!()
    rec.lang = 'en-IN'
    rec.interimResults = false
    rec.maxAlternatives = 1
    rec.onresult = (ev) => onResult(ev.results[0][0].transcript)
    rec.onend = () => setListening(false)
    rec.onerror = () => setListening(false)
    recRef.current = rec
    rec.start()
    setListening(true)
  }

  return (
    <button
      type="button"
      onClick={toggle}
      disabled={disabled}
      title={listening ? 'Stop listening' : 'Speak your order'}
      className={
        'flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-sm disabled:opacity-50 ' +
        (listening ? 'bg-orange-50 text-orange-600' : 'text-neutral-400 hover:text-neutral-600')
      }
    >
      {listening ? '\u25cf' : '\u{1F3A4}'}
    </button>
  )
}
