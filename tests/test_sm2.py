"""Tests for the SM-2 spaced-repetition scheduler."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import studycard as sc


NOW = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


def make_card():
    return {"question": "Q?", "answer": "A."}


def test_first_correct_review_sets_interval_one_day():
    c = make_card()
    sc.sm2_update(c, quality=4, now=NOW)
    assert c["repetitions"] == 1
    assert c["interval"] == 1
    assert c["due"] == (NOW + timedelta(days=1)).isoformat()


def test_second_correct_review_sets_interval_six_days():
    c = make_card()
    sc.sm2_update(c, quality=4, now=NOW)
    sc.sm2_update(c, quality=4, now=NOW)
    assert c["repetitions"] == 2
    assert c["interval"] == 6


def test_third_correct_review_uses_easiness_multiplier():
    c = make_card()
    for _ in range(3):
        sc.sm2_update(c, quality=4, now=NOW)
    assert c["repetitions"] == 3
    # interval = round(6 * ef) ; ef ≈ 2.5 after three good reviews
    assert c["interval"] >= 13


def test_failure_resets_repetitions_and_interval():
    c = make_card()
    sc.sm2_update(c, quality=5, now=NOW)
    sc.sm2_update(c, quality=5, now=NOW)
    sc.sm2_update(c, quality=1, now=NOW)
    assert c["repetitions"] == 0
    assert c["interval"] == 1


def test_easiness_never_below_floor():
    c = make_card()
    for _ in range(20):
        sc.sm2_update(c, quality=0, now=NOW)
    assert c["easiness"] >= 1.3


def test_easiness_increases_for_easy_answers():
    c = make_card()
    sc.sm2_update(c, quality=5, now=NOW)
    assert c["easiness"] > 2.5


def test_quality_out_of_range_raises():
    c = make_card()
    import pytest
    with pytest.raises(ValueError):
        sc.sm2_update(c, quality=-1)
    with pytest.raises(ValueError):
        sc.sm2_update(c, quality=6)


def test_is_due_for_new_card():
    assert sc.is_due({"question": "x", "answer": "y"})


def test_is_due_respects_future_due_date():
    future = (NOW + timedelta(days=30)).isoformat()
    assert not sc.is_due({"due": future}, now=NOW)


def test_is_due_respects_past_due_date():
    past = (NOW - timedelta(days=1)).isoformat()
    assert sc.is_due({"due": past}, now=NOW)


def test_is_due_treats_corrupt_due_as_due():
    assert sc.is_due({"due": "not-a-date"}, now=NOW)


def test_review_count_tracks_total_and_correct():
    c = make_card()
    sc.sm2_update(c, quality=5, now=NOW)
    sc.sm2_update(c, quality=1, now=NOW)
    sc.sm2_update(c, quality=4, now=NOW)
    assert c["reviews"] == 3
    assert c["correct"] == 2
