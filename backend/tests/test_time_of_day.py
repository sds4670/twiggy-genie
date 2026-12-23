from datetime import datetime, timezone

from app.services.time_of_day import current_ist_meal_slot, meal_slot_boost


def test_morning_ist_is_breakfast():
    # 03:00 UTC == 08:30 IST
    assert current_ist_meal_slot(datetime(2026, 1, 1, 3, 0, tzinfo=timezone.utc)) == "breakfast"


def test_afternoon_ist_is_lunch():
    # 07:00 UTC == 12:30 IST
    assert current_ist_meal_slot(datetime(2026, 1, 1, 7, 0, tzinfo=timezone.utc)) == "lunch"


def test_evening_ist_is_snack():
    # 12:00 UTC == 17:30 IST
    assert current_ist_meal_slot(datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)) == "snack"


def test_night_ist_is_dinner():
    # 15:00 UTC == 20:30 IST
    assert current_ist_meal_slot(datetime(2026, 1, 1, 15, 0, tzinfo=timezone.utc)) == "dinner"


def test_late_night_falls_back_to_lunch():
    # 20:00 UTC == 01:30 IST
    assert current_ist_meal_slot(datetime(2026, 1, 1, 20, 0, tzinfo=timezone.utc)) == "lunch"


def test_boost_matches_breakfast_dish_name():
    assert meal_slot_boost("breakfast", "South Indian", "Masala Dosa") == 1.0


def test_boost_is_zero_for_unrelated_dish():
    assert meal_slot_boost("breakfast", "Chinese", "Kung Pao Chicken") == 0.0


def test_boost_never_negative_for_unknown_slot():
    assert meal_slot_boost("brunch", "South Indian", "Masala Dosa") == 0.0
