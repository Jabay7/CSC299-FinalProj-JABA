"""Tests for the SQLite persistence layer."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

import db
import studycard as sc


NOW = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "test.db")
    db.init_db(c)
    yield c
    c.close()


def test_init_creates_profile_row(conn):
    rows = conn.execute("SELECT * FROM profile").fetchall()
    assert len(rows) == 1
    assert rows[0]["xp"] == 0
    assert rows[0]["daily_goal"] == 15


def test_create_and_list_deck(conn):
    deck_id = db.create_deck(conn, "Biology")
    decks = db.list_decks(conn)
    assert len(decks) == 1
    assert decks[0]["name"] == "Biology"
    assert decks[0]["id"] == deck_id


def test_create_deck_auto_suffix_on_collision(conn):
    db.create_deck(conn, "Bio")
    second = db.create_deck(conn, "Bio")
    names = [d["name"] for d in db.list_decks(conn)]
    assert "Bio" in names and "Bio_2" in names
    assert second != names.index("Bio")


def test_add_and_get_cards_roundtrip(conn):
    deck_id = db.create_deck(conn, "T")
    cards = [sc.new_card("Q1", "A1"), sc.new_card("Q2", "A2", scheduler="sm2")]
    db.add_cards(conn, deck_id, cards)
    out = db.get_cards(conn, deck_id)
    assert len(out) == 2
    assert {c["question"] for c in out} == {"Q1", "Q2"}
    fsrs_card = next(c for c in out if c["scheduler"] == "fsrs")
    assert "fsrs" in fsrs_card  # state preserved
    assert fsrs_card["fsrs"]["state"] == 1  # Learning


def test_update_card_persists(conn):
    deck_id = db.create_deck(conn, "T")
    cards = [sc.new_card("Q", "A")]
    [cid] = db.add_cards(conn, deck_id, cards)
    cards[0]["id"] = cid
    sc.grade_card(cards[0], rating=3, now=NOW)
    db.update_card(conn, cards[0])
    reloaded = db.get_cards(conn, deck_id)[0]
    assert reloaded["reviews"] == 1
    assert reloaded["correct"] == 1
    assert reloaded["fsrs"]["stability"] is not None


def test_log_review_writes_row(conn):
    deck_id = db.create_deck(conn, "T")
    [cid] = db.add_cards(conn, deck_id, [sc.new_card("Q", "A")])
    db.log_review(conn, cid, deck_id, rating=3, reviewed_at=NOW)
    rows = conn.execute("SELECT * FROM reviews").fetchall()
    assert len(rows) == 1
    assert rows[0]["rating"] == 3
    assert rows[0]["card_id"] == cid


def test_delete_deck_cascades_cards_and_reviews(conn):
    deck_id = db.create_deck(conn, "T")
    [cid] = db.add_cards(conn, deck_id, [sc.new_card("Q", "A")])
    db.log_review(conn, cid, deck_id, rating=3, reviewed_at=NOW)
    db.delete_deck(conn, deck_id)
    assert db.get_cards(conn, deck_id) == []
    assert conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0] == 0


def test_reviews_per_day_returns_zero_padded_series(conn):
    deck_id = db.create_deck(conn, "T")
    [cid] = db.add_cards(conn, deck_id, [sc.new_card("Q", "A")])
    # 3 reviews on day 1, 1 on day 3, none on day 2.
    base = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
    for _ in range(3):
        db.log_review(conn, cid, deck_id, rating=3, reviewed_at=base)
    db.log_review(conn, cid, deck_id, rating=4, reviewed_at=base + timedelta(days=2))
    series = db.reviews_per_day(conn, days=3, end_date="2026-06-03")
    assert series == [3, 0, 1]


def test_reviews_per_day_empty_returns_zeros(conn):
    assert db.reviews_per_day(conn, days=5, end_date="2026-06-01") == [0, 0, 0, 0, 0]


def test_all_review_dates_returns_timestamps(conn):
    deck_id = db.create_deck(conn, "T")
    [cid] = db.add_cards(conn, deck_id, [sc.new_card("Q", "A")])
    db.log_review(conn, cid, deck_id, rating=3, reviewed_at=NOW)
    db.log_review(conn, cid, deck_id, rating=4, reviewed_at=NOW + timedelta(days=1))
    dates = db.all_review_dates(conn)
    assert len(dates) == 2


def test_migrate_legacy_json_imports_decks(tmp_path):
    decks_dir = tmp_path / "decks"
    decks_dir.mkdir()
    legacy = [
        {"question": "Q1", "answer": "A1", "easiness": 2.5,
         "repetitions": 1, "interval": 1},
        {"question": "Q2", "answer": "A2"},
    ]
    (decks_dir / "old_deck.json").write_text(json.dumps(legacy), encoding="utf-8")

    conn = db.connect(tmp_path / "out.db")
    db.init_db(conn)
    imported = db.migrate_legacy_json(conn, decks_dir)
    assert imported == 1
    decks = db.list_decks(conn)
    assert decks[0]["name"] == "old_deck"
    cards = db.get_cards(conn, decks[0]["id"])
    assert {c["question"] for c in cards} == {"Q1", "Q2"}
    # All legacy cards default to sm2.
    assert all(c["scheduler"] == "sm2" for c in cards)
    # JSON file was moved to legacy/.
    assert not (decks_dir / "old_deck.json").exists()
    assert (decks_dir / "legacy" / "old_deck.json").exists()


def test_migrate_legacy_json_noop_when_empty(tmp_path):
    decks_dir = tmp_path / "decks"
    decks_dir.mkdir()
    conn = db.connect(tmp_path / "out.db")
    db.init_db(conn)
    assert db.migrate_legacy_json(conn, decks_dir) == 0


def test_card_to_columns_separates_state_fields():
    card = sc.new_card("Q", "A")
    sc.grade_card(card, rating=3, now=NOW)
    cols = db.card_to_columns(card)
    # Scheduler-specific stuff went into state_json, not own columns.
    state = json.loads(cols["state_json"])
    assert "fsrs" in state
    assert cols["scheduler"] == "fsrs"
    assert cols["reviews"] == 1
