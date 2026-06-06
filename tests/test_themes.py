"""Tests for the theme module."""
from __future__ import annotations

import pytest

import db
import themes


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    db.init_db(c)
    themes.ensure_theme_column(c)
    yield c
    c.close()


def test_default_theme(conn):
    assert themes.get_theme_name(conn) == themes.DEFAULT_THEME
    t = themes.get_theme(conn)
    assert {"primary", "accent", "ok", "warn", "bad", "dim", "gradient"} <= set(t)


def test_set_theme_persists(conn):
    themes.set_theme(conn, "forest")
    assert themes.get_theme_name(conn) == "forest"
    assert themes.get_theme(conn)["primary"] == "green"


def test_set_invalid_theme_raises(conn):
    with pytest.raises(ValueError):
        themes.set_theme(conn, "bogus")


def test_ensure_theme_column_idempotent(conn):
    themes.ensure_theme_column(conn)
    themes.ensure_theme_column(conn)
    assert themes.get_theme_name(conn) == themes.DEFAULT_THEME


def test_invalid_theme_in_db_falls_back_to_default(conn):
    conn.execute("UPDATE profile SET theme = 'nonsense' WHERE id = 1")
    conn.commit()
    assert themes.get_theme_name(conn) == themes.DEFAULT_THEME


def test_all_themes_have_required_keys():
    required = {"primary", "accent", "ok", "warn", "bad", "dim", "gradient"}
    for name, t in themes.THEMES.items():
        assert required <= set(t), f"theme {name!r} missing keys"
        assert len(t["gradient"]) >= 3
