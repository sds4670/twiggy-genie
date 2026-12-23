/** Voice OUTPUT: reads Genie's reply aloud with the browser's native
 * SpeechSynthesis API (no new dependency, same family as VoiceButton.tsx's
 * SpeechRecognition input) -- feature-detected, a no-op where unsupported. */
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

export function speak(text: string): void {
  if (!speechSynthesisSupported() || !text.trim()) return
  window.speechSynthesis.cancel() // don't queue behind a previous turn's speech
  const utterance = new SpeechSynthesisUtterance(plainText(text))
  utterance.lang = 'en-IN'
  utterance.rate = 1
  window.speechSynthesis.speak(utterance)
}

export function stopSpeaking(): void {
  if (speechSynthesisSupported()) window.speechSynthesis.cancel()
}
