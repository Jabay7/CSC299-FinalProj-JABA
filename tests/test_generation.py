"""Tests for the note-segmentation and flashcard-generation heuristics."""
from __future__ import annotations

import studycard as sc


def test_clean_collapses_whitespace():
    assert sc._clean("  hello   world\n\t!") == "hello world !"


def test_detect_heading_markdown():
    assert sc._detect_heading("# Biology") == "Biology"
    assert sc._detect_heading("### Cell Membrane") == "Cell Membrane"


def test_detect_heading_allcaps():
    # "CHAPTER ONE" matches the explicit chapter pattern and returns the line as-is.
    assert sc._detect_heading("CHAPTER ONE") is not None
    # A pure all-caps non-chapter line should be title-cased.
    assert sc._detect_heading("CELL BIOLOGY") == "Cell Biology"


def test_detect_heading_colon_only():
    assert sc._detect_heading("Definitions:") == "Definitions"


def test_detect_heading_rejects_long_sentence():
    long = "This is a long sentence that should not be detected as a heading."
    assert sc._detect_heading(long) is None


def test_is_cruft_page_numbers():
    assert sc._is_cruft("Page 12")
    assert sc._is_cruft("42")
    assert sc._is_cruft("----")
    assert not sc._is_cruft("Photosynthesis: makes sugar.")


def test_segment_notes_groups_by_heading():
    notes = """# Bio

Cell: unit of life.
DNA: genetic code.

# Chem

Atom: smallest unit of matter.
"""
    sections = sc._segment_notes(notes)
    titles = [t for t, _ in sections]
    assert "Bio" in titles and "Chem" in titles


def test_local_generate_definition_pattern():
    notes = "Photosynthesis: process of converting sunlight to energy."
    cards = sc.local_generate_flashcards(notes)
    assert any("Photosynthesis" in c["question"] for c in cards)
    assert any("sunlight" in c["answer"] for c in cards)


def test_local_generate_is_pattern():
    notes = "Mitochondria are the powerhouse of the cell."
    cards = sc.local_generate_flashcards(notes)
    assert len(cards) >= 1
    assert any("Mitochondria" in c["question"] for c in cards)


def test_local_generate_dedupes():
    notes = """Cell: unit of life.
Cell: unit of life.
Cell: unit of life.
"""
    cards = sc.local_generate_flashcards(notes)
    questions = [c["question"] for c in cards]
    assert len(questions) == len(set(questions))


def test_local_generate_respects_section_tags():
    notes = """# Biology
Gene: a unit of heredity.

# Chemistry
Atom: smallest unit of matter.
"""
    cards = sc.local_generate_flashcards(notes)
    bio = [c for c in cards if c["question"].startswith("[Biology]")]
    chem = [c for c in cards if c["question"].startswith("[Chemistry]")]
    assert bio and chem


def test_local_generate_caps_at_max():
    notes = "\n".join(f"Term{i}: definition number {i}." for i in range(500))
    cards = sc.local_generate_flashcards(notes, max_cards=10)
    assert len(cards) == 10


def test_local_generate_empty_notes_yields_empty():
    assert sc.local_generate_flashcards("") == []
    assert sc.local_generate_flashcards("   \n\n  ") == []
