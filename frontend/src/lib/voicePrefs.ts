import type { GenieLanguage } from './speak'

export type LanguagePref = GenieLanguage | 'auto'

export interface VoicePrefs {
  language: LanguagePref
  voiceOutputOn: boolean
  rate: number
}

const KEY = 'genie_voice_prefs'
const DEFAULTS: VoicePrefs = { language: 'auto', voiceOutputOn: false, rate: 1 }

export function loadVoicePrefs(): VoicePrefs {
  if (typeof window === 'undefined') return DEFAULTS
  try {
    const raw = window.localStorage.getItem(KEY)
    if (!raw) return DEFAULTS
    return { ...DEFAULTS, ...JSON.parse(raw) }
  } catch {
    return DEFAULTS
  }
}

export function saveVoicePrefs(prefs: VoicePrefs): void {
  if (typeof window === 'undefined') return
  try {
    window.localStorage.setItem(KEY, JSON.stringify(prefs))
  } catch {
    // private browsing / storage quota -- preferences just won't persist
  }
}
