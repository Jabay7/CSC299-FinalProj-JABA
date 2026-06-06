"""Tests for leech detection, streak calculation, and lapse tracking."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import studycard as sc


NOW = datetime(2026, 5, 30, 12, 0, tzinfo=timezone.utc)


def test_lapses_increment_only_on_failure():
    c = {"question": "Q", "answer": "A"}
    sc.sm2_update(c, quality=5, now=NOW)
    assert c.get("lapses", 0) == 0
    sc.sm2_update(c, quality=1, now=NOW)
    sc.sm2_update(c, quality=2, now=NOW)
    assert c["lapses"] == 2
    sc.sm2_update(c, quality=4, now=NOW)
    assert c["lapses"] == 2


def test_is_leech_threshold():
    assert not sc.is_leech({})
    assert not sc.is_leech({"lapses": 3})
    assert sc.is_leech({"lapses": 4})
    assert sc.is_leech({"lapses": 10})


def test_is_leech_custom_threshold():
    assert sc.is_leech({"lapses": 2}, threshold=2)
    assert not sc.is_leech({"lapses": 1}, threshold=2)


def _write_deck(path, cards):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cards), encoding="utf-8")


def test_streak_zero_when_no_decks(tmp_path):
    assert sc.compute_streak(tmp_path, now=NOW) == 0


def test_streak_zero_when_no_recent_study(tmp_path):
    old = (NOW - timedelta(days=10)).isoformat()
    _write_deck(tmp_path / "d.json", [{"question": "x", "answer": "y", "last_reviewed": old}])
    assert sc.compute_streak(tmp_path, now=NOW) == 0


def test_streak_counts_today(tmp_path):
    today = NOW.isoformat()
    _write_deck(tmp_path / "d.json", [{"question": "x", "answer": "y", "last_reviewed": today}])
    assert sc.compute_streak(tmp_path, now=NOW) == 1


def test_streak_counts_consecutive_days(tmp_path):
    cards = [
        {"question": f"q{i}", "answer": "a",
         "last_reviewed": (NOW - timedelta(days=i)).isoformat()}
        for i in range(5)
    ]
    _write_deck(tmp_path / "d.json", cards)
    assert sc.compute_streak(tmp_path, now=NOW) == 5


def test_streak_breaks_on_gap(tmp_path):
    cards = [
        {"question": "q1", "answer": "a", "last_reviewed": NOW.isoformat()},
        {"question": "q2", "answer": "a",
         "last_reviewed": (NOW - timedelta(days=1)).isoformat()},
        # gap on day 2
        {"question": "q3", "answer": "a",
         "last_reviewed": (NOW - timedelta(days=3)).isoformat()},
    ]
    _write_deck(tmp_path / "d.json", cards)
    assert sc.compute_streak(tmp_path, now=NOW) == 2


def test_streak_falls_back_to_yesterday(tmp_path):
    yesterday = (NOW - timedelta(days=1)).isoformat()
    two_ago = (NOW - timedelta(days=2)).isoformat()
    _write_deck(tmp_path / "d.json", [
        {"question": "q1", "answer": "a", "last_reviewed": yesterday},
        {"question": "q2", "answer": "a", "last_reviewed": two_ago},
    ])
    assert sc.compute_streak(tmp_path, now=NOW) == 2


def test_streak_ignores_corrupt_timestamps(tmp_path):
    _write_deck(tmp_path / "d.json", [
        {"question": "q", "answer": "a", "last_reviewed": "not-a-date"},
        {"question": "q2", "answer": "a", "last_reviewed": NOW.isoformat()},
    ])
    assert sc.compute_streak(tmp_path, now=NOW) == 1


def test_streak_aggregates_across_multiple_decks(tmp_path):
    _write_deck(tmp_path / "a.json", [
        {"question": "q", "answer": "a", "last_reviewed": NOW.isoformat()},
    ])
    _write_deck(tmp_path / "b.json", [
        {"question": "q", "answer": "a",
         "last_reviewed": (NOW - timedelta(days=1)).isoformat()},
    ])
    assert sc.compute_streak(tmp_path, now=NOW) == 2
