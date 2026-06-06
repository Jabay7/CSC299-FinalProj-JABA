"""Tests for the gamification layer: XP, streaks, freezes, daily goal,
leagues, achievements, heatmap."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

import db
import gamification as gm
import studycard as sc


def _at(year, month, day, hour=12):
    return datetime(year, month, day, hour, 0, tzinfo=timezone.utc)


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "g.db")
    db.init_db(c)
    yield c
    c.close()


# ----- XP / levels -----------------------------------------------------------

def test_xp_for_rating_increases_with_rating():
    assert gm.xp_for_rating(1, streak=0) < gm.xp_for_rating(3, streak=0)
    assert gm.xp_for_rating(3, streak=0) < gm.xp_for_rating(4, streak=0)


def test_xp_streak_multiplier_caps_at_30_days():
    base = gm.xp_for_rating(3, streak=0)
    big = gm.xp_for_rating(3, streak=30)
    bigger = gm.xp_for_rating(3, streak=100)
    assert big == bigger == 2 * base


def test_level_curve():
    assert gm.level_for_xp(0) == 0
    assert gm.level_for_xp(49) == 0
    assert gm.level_for_xp(50) == 1
    assert gm.level_for_xp(200) == 2


# ----- streaks ---------------------------------------------------------------

def test_first_review_starts_streak_at_one(conn):
    ev = gm.award_review(conn, rating=3, when=_at(2026, 6, 1))
    assert ev["streak"] == 1
    assert ev["streak_event"] == "first"


def test_same_day_review_does_not_double_streak(conn):
    gm.award_review(conn, rating=3, when=_at(2026, 6, 1, 9))
    ev = gm.award_review(conn, rating=3, when=_at(2026, 6, 1, 18))
    assert ev["streak"] == 1
    assert ev["streak_event"] == "same_day"


def test_consecutive_days_extend_streak(conn):
    gm.award_review(conn, rating=3, when=_at(2026, 6, 1))
    ev = gm.award_review(conn, rating=3, when=_at(2026, 6, 2))
    assert ev["streak"] == 2
    assert ev["streak_event"] == "continued"


def test_missed_day_with_freeze_preserves_streak(conn):
    gm.award_review(conn, rating=3, when=_at(2026, 6, 1))
    # Profile starts with 1 freeze; first session refills to MAX_FREEZES=2.
    # Skip June 2; come back June 3 — one freeze auto-consumes.
    ev = gm.award_review(conn, rating=3, when=_at(2026, 6, 3))
    assert ev["streak"] == 2
    assert ev["streak_event"] == "frozen"
    assert ev["freezes_remaining"] == gm.MAX_FREEZES - 1


def test_missed_two_days_resets_streak(conn):
    gm.award_review(conn, rating=3, when=_at(2026, 6, 1))
    # Burn freezes (start of week refill takes us to MAX_FREEZES=2).
    for d in (3, 5):  # both 2-day gaps within the same week
        gm.award_review(conn, rating=3, when=_at(2026, 6, d))
    assert gm.get_profile(conn)["freezes_remaining"] == 0
    # Now a 3-day gap → no freeze can cover it → reset.
    ev = gm.award_review(conn, rating=3, when=_at(2026, 6, 7))  # still same week
    # Wait: 6/5 → 6/7 = 2 days → still a freeze gap, but no freezes left → reset.
    assert ev["streak"] == 1
    assert ev["streak_event"] == "reset"


def test_freeze_refills_on_new_week(conn):
    # Burn both freezes this week.
    gm.award_review(conn, rating=3, when=_at(2026, 6, 1))   # Mon — refill to 2
    gm.award_review(conn, rating=3, when=_at(2026, 6, 3))   # frozen → 1
    gm.award_review(conn, rating=3, when=_at(2026, 6, 5))   # frozen → 0
    assert gm.get_profile(conn)["freezes_remaining"] == 0
    # New week (next Monday). begin_session triggers the refill.
    gm.begin_session(conn, when=_at(2026, 6, 8))
    assert gm.get_profile(conn)["freezes_remaining"] >= 1


# ----- daily goal ------------------------------------------------------------

def test_daily_progress_resets_on_new_day(conn):
    gm.award_review(conn, rating=3, when=_at(2026, 6, 1))
    gm.award_review(conn, rating=3, when=_at(2026, 6, 1))
    assert gm.get_profile(conn)["daily_progress"] == 2
    gm.begin_session(conn, when=_at(2026, 6, 2))
    assert gm.get_profile(conn)["daily_progress"] == 0


def test_set_daily_goal(conn):
    gm.set_daily_goal(conn, 25)
    assert gm.get_profile(conn)["daily_goal"] == 25


# ----- league ----------------------------------------------------------------

def test_league_promotion_on_new_week(conn):
    gm.award_review(conn, rating=4, when=_at(2026, 6, 1))   # earn some XP
    # Force enough league_xp to clear Bronze (50).
    conn.execute("UPDATE profile SET league_xp = 80 WHERE id = 1")
    conn.commit()
    gm.begin_session(conn, when=_at(2026, 6, 8))  # next Monday
    p = gm.get_profile(conn)
    assert p["league"] == "Silver"
    assert p["league_xp"] == 0


def test_league_demotion_when_below_threshold(conn):
    conn.execute("UPDATE profile SET league = 'Silver', league_xp = 5, "
                 "league_week_start = '2026-06-01' WHERE id = 1")
    conn.commit()
    gm.begin_session(conn, when=_at(2026, 6, 8))
    p = gm.get_profile(conn)
    assert p["league"] == "Bronze"


# ----- achievements ----------------------------------------------------------

def test_first_review_unlocks_first_steps(conn):
    ev = gm.award_review(conn, rating=3, when=_at(2026, 6, 1))
    assert "first_steps" in ev["achievements_unlocked"]


def test_perfectionist_requires_20_correct_in_session(conn):
    # 19 correct in a "session" shouldn't unlock.
    unlocked = gm.finalize_session(conn, session_correct=19, session_total=19,
                                   when=_at(2026, 6, 1))
    assert "perfectionist" not in unlocked
    unlocked = gm.finalize_session(conn, session_correct=20, session_total=20,
                                   when=_at(2026, 6, 1))
    assert "perfectionist" in unlocked


def test_polyglot_requires_five_decks(conn):
    for i in range(4):
        db.create_deck(conn, f"d{i}")
    ev = gm.award_review(conn, rating=3, when=_at(2026, 6, 1))
    assert "polyglot" not in ev["achievements_unlocked"]
    db.create_deck(conn, "d4")
    ev = gm.award_review(conn, rating=3, when=_at(2026, 6, 2))
    assert "polyglot" in ev["achievements_unlocked"]


# ----- heatmap ---------------------------------------------------------------

def test_heatmap_dimensions(conn):
    grid = gm.heatmap(conn, weeks=12, now=_at(2026, 6, 1))
    assert len(grid) == 7
    assert all(len(row) == 12 for row in grid)


def test_heatmap_counts_reviews(conn):
    deck_id = db.create_deck(conn, "T")
    [cid] = db.add_cards(conn, deck_id, [sc.new_card("Q", "A")])
    when = _at(2026, 6, 1)
    db.log_review(conn, cid, deck_id, rating=3, reviewed_at=when)
    db.log_review(conn, cid, deck_id, rating=4, reviewed_at=when)
    grid = gm.heatmap(conn, weeks=4, now=_at(2026, 6, 5))
    assert sum(sum(row) for row in grid) == 2
