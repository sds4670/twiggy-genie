import pytest

from app.agent.guard import allow_place_order, is_strict_affirmation

PHRASES = [
    ("yes, place the order", True),
    ("confirm", True),
    ("haan kar do", True),
    ("yes but remove the paneer", False),
    ("I never said yes", False),
]


@pytest.mark.parametrize("text,expected", PHRASES)
def test_is_strict_affirmation(text, expected):
    assert is_strict_affirmation(text) is expected


@pytest.mark.parametrize("text,expected", PHRASES)
def test_allow_place_order_follows_affirmation(text, expected):
    allowed, reason = allow_place_order(awaiting_confirmation=True, latest_user_message=text)
    assert allowed is expected
    if not expected:
        assert reason == "NOT_AFFIRMED"


@pytest.mark.parametrize("text", ["pakka, order kar do", "theek hai chalega", "bilkul, sahi hai"])
def test_hinglish_affirmation_is_strict(text):
    assert is_strict_affirmation(text) is True


@pytest.mark.parametrize("text", ["nahi, ruko", "mat karo abhi", "haan nahi, ruk jao"])
def test_hinglish_hedge_blocks_affirmation(text):
    assert is_strict_affirmation(text) is False


def test_user_example_phrase_haan_order_kar_do_affirms():
    """Exact phrase from the India AI Open bonus-feature ask: "Haan, order kar
    do." must affirm a pending preview -- verified, not just assumed correct."""
    assert is_strict_affirmation("Haan, order kar do.") is True
