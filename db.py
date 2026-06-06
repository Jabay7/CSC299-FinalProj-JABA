"""SQLite persistence layer for StudyCard.

Card rows store scheduler-agnostic fields as columns; algorithm-specific state
(FSRS dict, SM-2 easiness/repetitions/interval) lives in `state_json` so we
don't need a schema migration whenever a scheduler grows a field.
"""
from __future__ import annotations

import json
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


SCHEMA = """
CREATE TABLE IF NOT EXISTS decks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT UNIQUE NOT NULL,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cards (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    deck_id       INTEGER NOT NULL REFERENCES decks(id) ON DELETE CASCADE,
    question      TEXT NOT NULL,
    answer        TEXT NOT NULL,
    scheduler     TEXT NOT NULL DEFAULT 'fsrs',
    state_json    TEXT NOT NULL DEFAULT '{}',
    due           TEXT,
    last_reviewed TEXT,
    reviews       INTEGER NOT NULL DEFAULT 0,
    correct       INTEGER NOT NULL DEFAULT 0,
    lapses        INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cards_deck ON cards(deck_id);
CREATE INDEX IF NOT EXISTS idx_cards_due  ON cards(due);

CREATE TABLE IF NOT EXISTS reviews (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    card_id      INTEGER NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
    deck_id      INTEGER NOT NULL REFERENCES decks(id) ON DELETE CASCADE,
    reviewed_at  TEXT NOT NULL,
    rating       INTEGER NOT NULL,
    duration_ms  INTEGER
);
CREATE INDEX IF NOT EXISTS idx_reviews_date ON reviews(reviewed_at);
CREATE INDEX IF NOT EXISTS idx_reviews_card ON reviews(card_id);

CREATE TABLE IF NOT EXISTS profile (
    id                    INTEGER PRIMARY KEY CHECK (id = 1),
    xp                    INTEGER NOT NULL DEFAULT 0,
    streak                INTEGER NOT NULL DEFAULT 0,
    longest_streak        INTEGER NOT NULL DEFAULT 0,
    last_studied_date     TEXT,
    freezes_remaining     INTEGER NOT NULL DEFAULT 1,
    freeze_refilled_week  TEXT,
    daily_goal            INTEGER NOT NULL DEFAULT 15,
    daily_goal_date       TEXT,
    daily_progress        INTEGER NOT NULL DEFAULT 0,
    league                TEXT NOT NULL DEFAULT 'Bronze',
    league_xp             INTEGER NOT NULL DEFAULT 0,
    league_week_start     TEXT,
    achievements_json     TEXT NOT NULL DEFAULT '[]'
);
"""

# Columns that live directly on the cards table; everything else in the card
# dict (e.g. fsrs state, easiness, repetitions, interval) is pickled into
# state_json.
_CARD_COLS = {
    "id", "deck_id", "question", "answer", "scheduler",
    "due", "last_reviewed", "reviews", "correct", "lapses", "created_at",
}


def connect(path: Path) -> sqlite3.Connection:
    """Open a connection with foreign keys + Row factory."""
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.execute(
        "INSERT OR IGNORE INTO profile (id) VALUES (1)"
    )
    conn.commit()


# ----- card serialization -----------------------------------------------------

def card_from_row(row: sqlite3.Row) -> dict:
    """Convert a cards-row into the in-memory card dict the app uses."""
    extra = json.loads(row["state_json"] or "{}")
    base = {
        "id": row["id"],
        "deck_id": row["deck_id"],
        "question": row["question"],
        "answer": row["answer"],
        "scheduler": row["scheduler"],
        "due": row["due"],
        "last_reviewed": row["last_reviewed"],
        "reviews": row["reviews"],
        "correct": row["correct"],
        "lapses": row["lapses"],
    }
    # extra wins so e.g. fsrs.due stays consistent — but row.due is authoritative.
    return {**extra, **base}


def card_to_columns(card: dict) -> dict:
    """Split a card dict into top-level columns + a JSON blob for the rest."""
    state = {k: v for k, v in card.items() if k not in _CARD_COLS and k != "deck_id"}
    return {
        "question": card["question"],
        "answer": card["answer"],
        "scheduler": card.get("scheduler", "fsrs"),
        "state_json": json.dumps(state),
        "due": card.get("due"),
        "last_reviewed": card.get("last_reviewed"),
        "reviews": int(card.get("reviews", 0)),
        "correct": int(card.get("correct", 0)),
        "lapses": int(card.get("lapses", 0)),
    }


# ----- deck CRUD --------------------------------------------------------------

def list_decks(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT id, name, created_at FROM decks ORDER BY name"
    ).fetchall()


def create_deck(conn: sqlite3.Connection, name: str) -> int:
    """Create a deck, auto-suffixing the name if it collides."""
    base = name
    suffix = 2
    while True:
        try:
            cur = conn.execute(
                "INSERT INTO decks (name, created_at) VALUES (?, ?)",
                (name, datetime.now(timezone.utc).isoformat()),
            )
            conn.commit()
            return int(cur.lastrowid)
        except sqlite3.IntegrityError:
            name = f"{base}_{suffix}"
            suffix += 1


def delete_deck(conn: sqlite3.Connection, deck_id: int) -> None:
    conn.execute("DELETE FROM decks WHERE id = ?", (deck_id,))
    conn.commit()


def get_deck(conn: sqlite3.Connection, deck_id: int) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT id, name, created_at FROM decks WHERE id = ?", (deck_id,)
    ).fetchone()


# ----- card CRUD --------------------------------------------------------------

def add_cards(conn: sqlite3.Connection, deck_id: int, cards: list[dict]) -> list[int]:
    """Insert cards; returns the new card IDs in insertion order."""
    now = datetime.now(timezone.utc).isoformat()
    ids: list[int] = []
    for card in cards:
        cols = card_to_columns(card)
        cur = conn.execute(
            """INSERT INTO cards
               (deck_id, question, answer, scheduler, state_json,
                due, last_reviewed, reviews, correct, lapses, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (deck_id, cols["question"], cols["answer"], cols["scheduler"],
             cols["state_json"], cols["due"], cols["last_reviewed"],
             cols["reviews"], cols["correct"], cols["lapses"], now),
        )
        ids.append(int(cur.lastrowid))
    conn.commit()
    return ids


def get_cards(conn: sqlite3.Connection, deck_id: int) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM cards WHERE deck_id = ? ORDER BY id", (deck_id,)
    ).fetchall()
    return [card_from_row(r) for r in rows]


def update_card(conn: sqlite3.Connection, card: dict) -> None:
    """Persist a mutated card (must have an `id`)."""
    cols = card_to_columns(card)
    conn.execute(
        """UPDATE cards SET
              question = ?, answer = ?, scheduler = ?, state_json = ?,
              due = ?, last_reviewed = ?, reviews = ?, correct = ?, lapses = ?
           WHERE id = ?""",
        (cols["question"], cols["answer"], cols["scheduler"], cols["state_json"],
         cols["due"], cols["last_reviewed"], cols["reviews"], cols["correct"],
         cols["lapses"], int(card["id"])),
    )
    conn.commit()


# ----- review log -------------------------------------------------------------

def log_review(conn: sqlite3.Connection, card_id: int, deck_id: int,
               rating: int, reviewed_at: datetime,
               duration_ms: int | None = None) -> None:
    conn.execute(
        """INSERT INTO reviews (card_id, deck_id, reviewed_at, rating, duration_ms)
           VALUES (?, ?, ?, ?, ?)""",
        (card_id, deck_id, reviewed_at.isoformat(), int(rating), duration_ms),
    )
    conn.commit()


def all_review_dates(conn: sqlite3.Connection) -> list[str]:
    """All review timestamps (ISO) — used for the streak + heatmap."""
    return [r["reviewed_at"]
            for r in conn.execute("SELECT reviewed_at FROM reviews").fetchall()]


def reviews_per_day(conn: sqlite3.Connection, days: int = 14,
                    end_date: str | None = None) -> list[int]:
    """Returns a list of `days` ints — review counts per day ending on
    `end_date` (default = today). Oldest day first."""
    from datetime import date, datetime, timedelta, timezone
    end = (datetime.fromisoformat(end_date).date()
           if end_date else datetime.now(timezone.utc).date())
    start = end - timedelta(days=days - 1)
    rows = conn.execute(
        "SELECT date(reviewed_at) AS d, COUNT(*) AS n FROM reviews "
        "WHERE date(reviewed_at) >= ? GROUP BY d",
        (start.isoformat(),),
    ).fetchall()
    counts = {r["d"]: int(r["n"]) for r in rows}
    out: list[int] = []
    for i in range(days):
        d = start + timedelta(days=i)
        out.append(counts.get(d.isoformat(), 0))
    return out


# ----- legacy JSON migration --------------------------------------------------

def migrate_legacy_json(conn: sqlite3.Connection, decks_dir: Path) -> int:
    """One-time import of decks/*.json into the DB. Moves processed files to
    decks/legacy/. Returns the number of decks imported (0 if nothing to do)."""
    if not decks_dir.exists():
        return 0
    json_files = sorted(p for p in decks_dir.glob("*.json"))
    if not json_files:
        return 0
    legacy_dir = decks_dir / "legacy"
    legacy_dir.mkdir(exist_ok=True)
    imported = 0
    for path in json_files:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, list):
            continue
        deck_id = create_deck(conn, path.stem)
        # Ensure legacy cards have the right scheduler field set.
        for c in data:
            c.setdefault("scheduler", "sm2")
        add_cards(conn, deck_id, data)
        shutil.move(str(path), str(legacy_dir / path.name))
        imported += 1
    return imported
