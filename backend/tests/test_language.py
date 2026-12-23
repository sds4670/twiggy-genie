from app.agent.language import detect_message_language, language_system_message, resolve_language


def test_plain_english_detected_as_english():
    assert detect_message_language("I want to order a pizza please") == "en"


def test_hinglish_function_words_detected_as_hinglish():
    assert detect_message_language("mujhe ek veg thali chahiye") == "hinglish"


def test_devanagari_text_detected_as_hindi():
    assert detect_message_language("मुझे एक पिज़्ज़ा चाहिए") == "hi"


def test_indian_dish_and_city_names_alone_do_not_imply_hindi():
    # Regression: "Paneer Tikka" / "Hyderabad Biryani House" are English sentences
    # about Indian food, not Hinglish -- CLAUDE.md-adjacent rule: never infer
    # language from catalogue nouns, only from actual grammar markers.
    assert detect_message_language("show me the Paneer Tikka from Hyderabad Biryani House") == "en"


def test_single_dish_name_is_ambiguous():
    assert detect_message_language("Paneer Tikka") is None


def test_bare_affirmation_is_ambiguous():
    assert detect_message_language("haan") == "hinglish"  # explicit Hindi/Hinglish marker word
    assert detect_message_language("ok") is None


def test_explicit_switch_request_wins_over_detection():
    assert detect_message_language("please switch to hindi now") == "hi"


def test_resolve_language_defaults_to_english_with_no_history():
    assert resolve_language("ok", requested=None, previous=None) == "en"


def test_resolve_language_preserves_previous_on_ambiguous_message():
    assert resolve_language("ok", requested=None, previous="hinglish") == "hinglish"


def test_resolve_language_frontend_picker_wins_outright():
    assert resolve_language("mujhe chahiye", requested="en", previous="hinglish") == "en"


def test_resolve_language_switches_on_explicit_request_even_with_history():
    assert resolve_language("switch to hinglish please", requested=None, previous="en") == "hinglish"


def test_resolve_language_detects_new_message_language_over_stale_history():
    assert resolve_language("mujhe veg thali chahiye", requested=None, previous="en") == "hinglish"


def test_language_system_message_covers_all_languages():
    assert "English" in language_system_message("en")
    assert "Hindi" in language_system_message("hi")
    assert "Hinglish" in language_system_message("hinglish")
    assert language_system_message("unknown") == language_system_message("en")
