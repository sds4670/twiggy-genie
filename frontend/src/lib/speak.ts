/** Voice OUTPUT: reads Genie's reply aloud with the browser's native
 * SpeechSynthesis API (no new dependency, same family as VoiceButton.tsx's
 * SpeechRecognition input) -- feature-detected, a no-op where unsupported. */
export type GenieLanguage = 'en' | 'hi' | 'hinglish'

// Hinglish has no distinct TTS locale in browsers -- en-IN reads Latin-script
// Hindi words reasonably, so it shares English's locale rather than forcing hi-IN
// (which would mispronounce the English half of every mixed sentence).
export const SPEECH_LOCALE: Record<GenieLanguage, string> = { en: 'en-IN', hi: 'hi-IN', hinglish: 'en-IN' }

export function speechSynthesisSupported(): boolean {
  return typeof window !== 'undefined' && 'speechSynthesis' in window
}

function plainText(markdown: string): string {
  return markdown
    .replace(/\*\*(.+?)\*\*/g, '$1')
    .replace(/^[-*]\s+/gm, '')
    .replace(/[_#>`]/g, '')
    .trim()
}

function pickVoice(locale: string): SpeechSynthesisVoice | undefined {
  const voices = window.speechSynthesis.getVoices()
  return voices.find((v) => v.lang === locale) ?? voices.find((v) => v.lang.startsWith(locale.slice(0, 2)))
}

export function speak(
  text: string,
  opts: { language?: GenieLanguage; rate?: number; onStart?: () => void; onEnd?: () => void } = {},
): void {
  if (!speechSynthesisSupported() || !text.trim()) return
  window.speechSynthesis.cancel() // don't queue behind a previous turn's speech
  const utterance = new SpeechSynthesisUtterance(plainText(text))
  const locale = SPEECH_LOCALE[opts.language ?? 'en']
  utterance.lang = locale
  const voice = pickVoice(locale)
  if (voice) utterance.voice = voice
  utterance.rate = opts.rate ?? 1
  utterance.onstart = () => opts.onStart?.()
  utterance.onend = () => opts.onEnd?.()
  utterance.onerror = () => opts.onEnd?.()
  window.speechSynthesis.speak(utterance)
}

export function stopSpeaking(): void {
  if (speechSynthesisSupported()) window.speechSynthesis.cancel()
}
