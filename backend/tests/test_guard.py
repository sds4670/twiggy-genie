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
