"""Tests for the effects module — verifies graceful fallback when animations
are disabled, and that effect entrypoints don't raise on plain input."""
from __future__ import annotations

import effects


def test_animations_disabled_respects_env(monkeypatch):
    monkeypatch.delenv("STUDYCARD_NO_ANIM", raising=False)
    assert not effects.animations_disabled()
    monkeypatch.setenv("STUDYCARD_NO_ANIM", "1")
    assert effects.animations_disabled()


def test_splash_when_disabled_just_prints(monkeypatch, capsys):
    monkeypatch.setenv("STUDYCARD_NO_ANIM", "1")
    effects.splash("Hello")
    out = capsys.readouterr().out
    assert "Hello" in out


def test_celebrate_when_disabled_just_prints(monkeypatch, capsys):
    monkeypatch.setenv("STUDYCARD_NO_ANIM", "1")
    effects.celebrate("Wow!")
    assert "Wow!" in capsys.readouterr().out


def test_xp_pulse_when_disabled_just_prints(monkeypatch, capsys):
    monkeypatch.setenv("STUDYCARD_NO_ANIM", "1")
    effects.xp_pulse("+25 XP")
    assert "+25 XP" in capsys.readouterr().out


def test_matrix_when_disabled_just_prints(monkeypatch, capsys):
    monkeypatch.setenv("STUDYCARD_NO_ANIM", "1")
    effects.matrix("Loading...")
    assert "Loading..." in capsys.readouterr().out


def test_empty_text_doesnt_crash(monkeypatch):
    monkeypatch.setenv("STUDYCARD_NO_ANIM", "1")
    # Should not raise on empty/whitespace input.
    effects.splash("")
    effects.celebrate("   ")
