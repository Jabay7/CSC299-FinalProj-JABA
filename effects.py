"""Optional animated effects via terminaltexteffects.

All effects are best-effort: if the terminal can't render the wide unicode TTE
uses, or the user disabled animations via STUDYCARD_NO_ANIM=1, we silently fall
back to a plain print.
"""
from __future__ import annotations

import os
import sys
from typing import Callable


def animations_disabled() -> bool:
    return bool(os.environ.get("STUDYCARD_NO_ANIM"))


def _ensure_utf8_stdout() -> None:
    """Try to flip Windows console to UTF-8 so TTE's box-drawing characters render."""
    if sys.platform == "win32":
        try:
            sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        except (AttributeError, ValueError, OSError):
            pass


_ensure_utf8_stdout()


def _run(effect_cls: Callable, text: str, configure: Callable | None = None) -> bool:
    """Run a TTE effect on `text`. Returns True if it rendered, False if skipped."""
    if animations_disabled() or not text.strip():
        print(text)
        return False
    try:
        from terminaltexteffects.engine.base_effect import BaseEffect  # noqa: F401
    except Exception:
        print(text)
        return False
    try:
        e = effect_cls(text)
        if configure is not None:
            configure(e)
        with e.terminal_output() as terminal:
            for frame in e:
                terminal.print(frame)
        return True
    except (UnicodeEncodeError, OSError, RuntimeError, Exception):
        # Any TTE failure — fall back so the user still sees the message.
        try:
            print(text)
        except UnicodeEncodeError:
            print(text.encode("ascii", errors="replace").decode("ascii"))
        return False


def splash(text: str) -> None:
    """Boot-time logo animation."""
    if animations_disabled():
        print(text)
        return
    try:
        from terminaltexteffects.effects import effect_beams
        _run(effect_beams.Beams, text)
    except Exception:
        print(text)


def celebrate(text: str) -> None:
    """Fireworks-style effect for big milestones (achievements, streak goals)."""
    if animations_disabled():
        print(text)
        return
    try:
        from terminaltexteffects.effects import effect_fireworks
        _run(effect_fireworks.Fireworks, text)
    except Exception:
        print(text)


def xp_pulse(text: str) -> None:
    """Subtle color-shift used after XP gains."""
    if animations_disabled():
        print(text)
        return
    try:
        from terminaltexteffects.effects import effect_colorshift
        _run(effect_colorshift.ColorShift, text)
    except Exception:
        print(text)


def matrix(text: str) -> None:
    """Matrix-style decode for the 'cards ready' transition."""
    if animations_disabled():
        print(text)
        return
    try:
        from terminaltexteffects.effects import effect_decrypt
        _run(effect_decrypt.Decrypt, text)
    except Exception:
        print(text)
