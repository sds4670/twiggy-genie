"""Code-level guard for place_order (CLAUDE.md #8: enforced here, never by the prompt).
Pure functions, no LLM calls -- this is the only part of the agent with unit tests."""
import re

_AFFIRM = re.compile(
    r"\b(yes|yep|yeah|yup|confirm(?:ed)?|place (?:it|the order)|go ahead|do it|"
    r"haan|kar do|kardo|theek hai)\b", re.IGNORECASE)
_HEDGE = re.compile(
    r"\bbut\b|\bno\b|\bnot\b|\bnever\b|\bwait\b|\bremove\b|\bchange\b|\binstead\b|"
    r"\bactually\b|\?\s*$", re.IGNORECASE)


def is_strict_affirmation(text: str) -> bool:
    """True only for a clean affirmation with no hedge, edit request, or question
    anywhere in the message. "yes but remove X" and "I never said yes" are both False."""
    if not text or not text.strip():
        return False
    if _HEDGE.search(text):
        return False
    return bool(_AFFIRM.search(text))


def allow_place_order(*, awaiting_confirmation: bool, latest_user_message: str,
                      high_value_ack_needed: bool = False, high_value_acked: bool = False) -> tuple[bool, str]:
    """(allowed, reason). `awaiting_confirmation` is reset to False by the tools node on
    every cart mutation (CLAUDE.md: "any cart change invalidates it"), so a stale preview
    never reaches here. High-value orders need a second, separate affirmation (reason
    HIGH_VALUE_NOT_ACKED on the first one; the caller then flips high_value_acked)."""
    if not awaiting_confirmation:
        return False, "NO_PREVIEW"
    if not is_strict_affirmation(latest_user_message):
        return False, "NOT_AFFIRMED"
    if high_value_ack_needed and not high_value_acked:
        return False, "HIGH_VALUE_NOT_ACKED"
    return True, "OK"
