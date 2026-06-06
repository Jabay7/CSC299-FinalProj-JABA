"""Tests for the FSRS scheduler wrapper + grade_card dispatcher."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

import studycard as sc


NOW = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)


def test_new_card_defaults_to_fsrs():
    c = sc.new_card("Q?", "A.")
    assert c["scheduler"] == "fsrs"
    assert "fsrs" in c
    assert c["fsrs"]["stability"] is None  # untouched
    assert "due" in c


def test_new_card_can_be_sm2():
    c = sc.new_card("Q?", "A.", scheduler="sm2")
    assert c["scheduler"] == "sm2"
    assert "fsrs" not in c


def test_fsrs_update_invalid_rating_raises():
    c = sc.new_card("Q?", "A.")
    with pytest.raises(ValueError):
        sc.fsrs_update(c, rating=0, now=NOW)
    with pytest.raises(ValueError):
        sc.fsrs_update(c, rating=5, now=NOW)


def test_fsrs_update_sets_due_and_state():
    c = sc.new_card("Q?", "A.")
    sc.fsrs_update(c, rating=3, now=NOW)
    assert c["fsrs"]["stability"] is not None
    assert c["fsrs"]["difficulty"] is not None
    assert c["last_reviewed"] == NOW.isoformat()
    # due is after now (some learning step)
    assert datetime.fromisoformat(c["due"]) >= NOW


def test_fsrs_easy_gives_longer_interval_than_good():
    a = sc.new_card("Q?", "A.")
    b = sc.new_card("Q?", "A.")
    sc.fsrs_update(a, rating=3, now=NOW)
    sc.fsrs_update(b, rating=4, now=NOW)
    assert datetime.fromisoformat(b["due"]) >= datetime.fromisoformat(a["due"])


def test_fsrs_again_increments_lapses_and_not_correct():
    c = sc.new_card("Q?", "A.")
    sc.fsrs_update(c, rating=3, now=NOW)  # one good
    sc.fsrs_update(c, rating=1, now=NOW)  # then forget
    assert c["lapses"] == 1
    assert c["correct"] == 1
    assert c["reviews"] == 2


def test_grade_card_dispatches_fsrs():
    c = sc.new_card("Q?", "A.", scheduler="fsrs")
    sc.grade_card(c, rating=3, now=NOW)
    assert c["fsrs"]["last_review"] is not None


def test_grade_card_dispatches_sm2():
    c = sc.new_card("Q?", "A.", scheduler="sm2")
    sc.grade_card(c, rating=3, now=NOW)  # rating 3 → SM-2 quality 4
    assert c["repetitions"] == 1
    assert c["interval"] == 1


def test_grade_card_legacy_card_without_scheduler_uses_sm2():
    legacy = {"question": "Q", "answer": "A", "easiness": 2.5, "repetitions": 0, "interval": 0}
    sc.grade_card(legacy, rating=3, now=NOW)
    assert legacy["repetitions"] == 1
    # No FSRS state added.
    assert "fsrs" not in legacy


def test_grade_card_rating_out_of_range_raises():
    c = sc.new_card("Q?", "A.", scheduler="sm2")
    with pytest.raises(ValueError):
        sc.grade_card(c, rating=0, now=NOW)
    with pytest.raises(ValueError):
        sc.grade_card(c, rating=5, now=NOW)


def test_is_due_works_on_fsrs_card():
    c = sc.new_card("Q?", "A.")
    sc.fsrs_update(c, rating=4, now=NOW)
    # Easy on a brand-new card → due far in the future
    assert not sc.is_due(c, now=NOW)
    future = datetime.fromisoformat(c["due"]) + timedelta(days=1)
    assert sc.is_due(c, now=future)
