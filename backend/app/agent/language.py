"""Deterministic language detection and persistence for Genie's replies (CLAUDE.md:
business/behavioral rules are code, not prompt guesswork). Only grammatical markers
(Hindi function words, Devanagari script, explicit switch phrases) decide the language
-- never city names, restaurant names or Indian dish names, which appear in English,
Hindi and Hinglish conversations alike and would otherwise bias every Indian-food order
towards Hindi/Hinglish regardless of what language the user is actually writing in."""
import re

_DEVANAGARI = re.compile(r"[\u0900-\u097F]")

_SWITCH_TO = {
    "en": ("english mein", "english me", "in english", "speak english", "switch to english",
           "reply in english", "english please"),
    "hi": ("hindi mein", "hindi me", "hindi mai", "in hindi", "speak hindi", "switch to hindi",
           "reply in hindi", "hindi please"),
    "hinglish": ("hinglish mein", "hinglish me", "in hinglish", "switch to hinglish",
                 "reply in hinglish", "hinglish please"),
}

# Hindi/Hinglish function words and particles -- grammar, not nouns, so ordering a
# "paneer tikka" or a restaurant called "Delhi Darbar" never counts as a language switch.
_HINGLISH_MARKERS = {
    "hai", "hain", "kya", "kyu", "kyun", "mujhe", "chahiye", "kar", "karo", "kardo",
    "kijiye", "nahi", "nahin", "haan", "bhai", "yaar", "acha", "accha", "theek", "thik",
    "bhejo", "bhej", "dedo", "mat", "ruko", "pakka", "chalega", "wala", "wali",
    "mera", "meri", "mere", "tumhe", "aap", "aapka", "kitna", "kitne", "kab", "kaha", "kahan",
    "abhi", "jaldi", "zara", "thoda", "bahut", "humko", "hamein", "bata", "batao",
}

_ENGLISH_MARKERS = {
    "the", "is", "are", "want", "please", "order", "show", "give", "need", "would",
    "could", "can", "menu", "cart", "what", "where", "when", "how", "yes", "no", "this",
    "that", "and", "with", "for", "have", "like", "get", "place", "add",
}

_LANGUAGE_INSTRUCTION = {
    "en": "Respond in English.",
    "hi": "Respond in Hindi, written in Devanagari script.",
    "hinglish": "Respond in Hinglish (a natural Hindi-English mix, written in Latin script), "
                "the way the user is writing.",
}

VALID_LANGUAGES = frozenset(_LANGUAGE_INSTRUCTION)


def detect_switch_request(text: str) -> str | None:
    """Explicit "switch to X" / "reply in X" phrasing -- highest priority signal."""
    lowered = text.lower()
    for lang, phrases in _SWITCH_TO.items():
        if any(p in lowered for p in phrases):
            return lang
    return None


def detect_message_language(text: str) -> str | None:
    """Best-effort per-message language from grammar markers only. Returns None when
    the message is too short/ambiguous to tell (a single dish name, "ok", "haan" alone)
    -- callers should keep the previously active language in that case, not reset it."""
    switch = detect_switch_request(text)
    if switch:
        return switch
    if _DEVANAGARI.search(text):
        return "hi"
    words = set(re.findall(r"[a-zA-Z']+", text.lower()))
    if not words:
        return None
    if words & _HINGLISH_MARKERS:
        return "hinglish"
    if words & _ENGLISH_MARKERS:
        return "en"
    return None


def resolve_language(latest_user_text: str, *, requested: str | None, previous: str | None) -> str:
    """requested (an explicit frontend language picker) wins outright. Otherwise an
    explicit in-text switch request wins. Otherwise use the current message's detected
    language; if that's ambiguous, keep the previous turn's language; with neither,
    default to English."""
    if requested in VALID_LANGUAGES:
        return requested
    detected = detect_message_language(latest_user_text)
    if detected:
        return detected
    return previous if previous in VALID_LANGUAGES else "en"


def language_system_message(language: str) -> str:
    return _LANGUAGE_INSTRUCTION.get(language, _LANGUAGE_INSTRUCTION["en"])
