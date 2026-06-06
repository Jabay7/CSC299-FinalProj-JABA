"""Color themes for StudyCard. Each theme provides the same six color tokens
that the TUI uses everywhere, so picking a theme re-skins the whole app."""
from __future__ import annotations

import sqlite3


THEMES: dict[str, dict[str, str]] = {
    "cyberpunk": {
        "primary": "bright_cyan",
        "accent":  "bright_magenta",
        "ok":      "bright_green",
        "warn":    "bright_yellow",
        "bad":     "bright_red",
        "dim":     "grey50",
        "gradient": ["bright_cyan", "cyan", "bright_magenta", "magenta", "bright_blue"],
    },
    "forest": {
        "primary": "green",
        "accent":  "yellow",
        "ok":      "bright_green",
        "warn":    "bright_yellow",
        "bad":     "red",
        "dim":     "grey50",
        "gradient": ["green", "bright_green", "yellow", "bright_yellow", "green"],
    },
    "sunset": {
        "primary": "bright_yellow",
        "accent":  "bright_red",
        "ok":      "bright_green",
        "warn":    "yellow",
        "bad":     "red",
        "dim":     "grey50",
        "gradient": ["bright_yellow", "yellow", "bright_red", "red", "magenta"],
    },
    "ocean": {
        "primary": "bright_blue",
        "accent":  "bright_cyan",
        "ok":      "cyan",
        "warn":    "bright_yellow",
        "bad":     "bright_red",
        "dim":     "grey50",
        "gradient": ["bright_blue", "blue", "bright_cyan", "cyan", "bright_white"],
    },
    "mono": {
        "primary": "bright_white",
        "accent":  "white",
        "ok":      "bright_white",
        "warn":    "grey70",
        "bad":     "grey50",
        "dim":     "grey39",
        "gradient": ["bright_white", "white", "grey70", "grey50", "grey39"],
    },
}

DEFAULT_THEME = "cyberpunk"


def get_theme_name(conn: sqlite3.Connection) -> str:
    row = conn.execute("SELECT theme FROM profile WHERE id = 1").fetchone()
    if row is None or not row["theme"]:
        return DEFAULT_THEME
    name = row["theme"]
    return name if name in THEMES else DEFAULT_THEME


def get_theme(conn: sqlite3.Connection) -> dict[str, str]:
    return THEMES[get_theme_name(conn)]


def set_theme(conn: sqlite3.Connection, name: str) -> None:
    if name not in THEMES:
        raise ValueError(f"unknown theme: {name}")
    conn.execute("UPDATE profile SET theme = ? WHERE id = 1", (name,))
    conn.commit()


def ensure_theme_column(conn: sqlite3.Connection) -> None:
    """Idempotently add the `theme` column to the profile table (migration)."""
    cols = {row["name"] for row in conn.execute("PRAGMA table_info(profile)").fetchall()}
    if "theme" not in cols:
        conn.execute(f"ALTER TABLE profile ADD COLUMN theme TEXT NOT NULL DEFAULT '{DEFAULT_THEME}'")
        conn.commit()
