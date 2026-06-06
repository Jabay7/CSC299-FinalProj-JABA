# 📚 StudyCard

> A terminal flashcard study tool that turns your raw notes into spaced-repetition decks — with a gamified, fully themed TUI.

StudyCard takes notes you paste (or a `.txt` file), generates flashcards from them — using **Claude** if you have an API key, or a built-in offline generator if you don't — and then drills you on those cards using a real spaced-repetition scheduler (**FSRS**, with legacy **SM-2** support). Every review feeds an XP/streak/league/achievement system and a GitHub-style activity heatmap, so studying feels less like a chore and more like a game.

It runs entirely in your terminal, powered by [Rich](https://github.com/Textualize/rich) for the UI and [terminaltexteffects](https://github.com/ChrisBuilds/terminaltexteffects) for the animations.

---

## ✨ Features

### Card generation
- **AI generation (Claude):** if `ANTHROPIC_API_KEY` is set, your notes are sent to `claude-sonnet-4` which returns high-quality Q/A flashcards covering the key concepts.
- **Offline fallback generator:** no API key, no internet, no problem. A built-in parser segments your notes into sections (by headings, `Chapter N`, ALL-CAPS lines, trailing colons), then extracts:
  - **Definition cards** from `Term: meaning` / `X is Y` style lines
  - **Cloze (fill-in-the-blank) cards** from sentences, blanking the most salient term
  - It strips cruft (page numbers, dividers), dedupes, and tags cards by section.
- **Graceful degradation:** if an AI call fails mid-session, it automatically falls back to the offline generator so you're never stuck.
- **Notes are never lost:** every batch of notes you enter is auto-saved to `notes/notes_<timestamp>.txt` before anything else happens.

### Spaced repetition
- **FSRS scheduler** (the modern, accuracy-optimized algorithm) is the default for all new cards.
- **SM-2 scheduler** retained for backward compatibility with legacy decks.
- Four-grade reviewing: **1 Again · 2 Hard · 3 Good · 4 Easy**.
- **Due-only or full review:** when a deck has a mix, you choose whether to review just what's due or the whole deck.
- **"Again" requeue:** cards you fail come back later in the same session until you get them.
- **Leech detection:** cards you keep failing (≥4 lapses) get flagged 🐛 so you know what needs extra attention.

### Gamification
- **XP & levels:** 10 base XP per review, bonuses for Good/Easy answers, and a streak multiplier up to 2× at a 30-day streak. Levels follow a quadratic curve (`50·N²`).
- **Streaks with freeze protection:** miss a day and a ❄ freeze (max 2, refilled weekly) saves your streak.
- **Daily goal:** pick a preset (Casual 5 / Regular 15 / Serious 30 / Insane 50) or a custom number; progress resets each day.
- **Weekly leagues:** Bronze → Diamond (10 tiers), with weekly promotion/demotion based on XP earned that week.
- **13 achievements:** first review, 100/1,000 cards, 30/100-day streaks, 5 decks, perfect 20-card session, night-owl/early-bird, XP clubs, Diamond tier — each unlock fires a fireworks animation.

### Dashboard & insights
- Per-deck stats (cards, reviews, accuracy, due, leeches, last studied) and overall totals.
- **Player profile** card: level, XP ring, daily-goal bar, league, freezes, longest streak.
- **14-day review sparkline** + **26-week activity heatmap** (GitHub contribution style).
- **Leech table** listing the cards you forget most.

### Polish
- **5 color themes** — `cyberpunk`, `forest`, `sunset`, `ocean`, `mono` — re-skin the entire app instantly.
- **Animated effects** — beams boot splash, matrix decode on "cards ready", fireworks on achievements. All best-effort and skippable.
- **SQLite persistence** with a one-time auto-migration that imports any legacy `decks/*.json` files into the database.

---

## 🚀 Getting started

### Prerequisites
- **Python 3.10+**
- [**uv**](https://docs.astral.sh/uv/) (recommended — it handles the venv and dependencies for you)

### Install & run

```bash
# from the project root
uv run studycard.py
```

`uv` reads the dependencies declared in `pyproject.toml` (and the inline script header), creates the environment on first run, and launches the app.

> **Optional — enable AI generation.** Set your Anthropic API key before launching:
> ```bash
> # PowerShell
> $env:ANTHROPIC_API_KEY = "sk-ant-..."
> # bash/zsh
> export ANTHROPIC_API_KEY="sk-ant-..."
> ```
> Without it, StudyCard automatically uses the offline generator — the app is fully functional either way.

### Run the tests

```bash
uv run pytest        # 90 tests across db, fsrs, sm2, generation, gamification, stats, themes, effects
```

---

## 🕹️ How to use it

From the **main menu**:

| Key | Action | What it does |
|-----|--------|--------------|
| `1` | New flashcards from notes | Paste notes (or `:file <path>`), auto-generate a deck, study it |
| `2` | Load a saved deck | Pick a deck, review due-only or all cards |
| `3` | View progress | Full dashboard: stats, profile, heatmap, achievements, leeches |
| `4` | Set daily goal | Choose a preset or a custom cards/day target |
| `5` | Change theme | Re-skin the whole app |
| `6` | Quit | |

**Entering notes** (option 1):
- Paste freely, then type `DONE` (or `end` / `finish` / `eof`) on a blank line.
- Or load a file: type `:file C:\path\to\notes.txt` as the **first** line.
- Or end with the EOF key: `Ctrl+Z` then Enter (Windows) / `Ctrl+D` (Mac/Linux).
- `:cancel` to bail out.

**During review:** press Enter to reveal the answer, then grade `1`–`4`. Press `Q` any time to end the session early (your progress is saved card-by-card).

---

## ⚙️ Configuration

| Environment variable | Effect |
|----------------------|--------|
| `ANTHROPIC_API_KEY` | Enables Claude-powered card generation. Unset = offline generator. |
| `STUDYCARD_NO_ANIM=1` | Disables all animations (faster, better for slow terminals / SSH / screen readers). |

All other settings — theme, daily goal, XP, streaks, achievements, decks, cards, and review history — persist automatically in `studycard.db` (SQLite) next to the script.

---

## 🏗️ How it works (architecture)

```
studycard.py     Entry point + TUI: menus, note capture, review loop, dashboard
  ├── db.py          SQLite layer — decks, cards, reviews, profile; legacy-JSON migration
  ├── gamification.py XP, levels, streaks+freezes, daily goal, leagues, achievements, heatmap
  ├── themes.py      5 color palettes + per-profile theme persistence
  └── effects.py     Optional terminaltexteffects animations (all with safe fallbacks)
```

**Data model (SQLite):**
- `decks` → `cards` → `reviews` (foreign-keyed, cascade delete), plus a single-row `profile`.
- Cards store scheduler-agnostic fields as columns; algorithm-specific state (FSRS dict / SM-2 easiness, repetitions, interval) lives in a `state_json` blob — so adding a scheduler field never requires a schema migration.
- Every graded review is logged to `reviews`, which powers the streak, sparkline, and heatmap.

**Generation pipeline:** notes → auto-save → (Claude *or* segment → definition/cloze extraction) → dedupe/tag → save deck → review.

---

## 💡 Recommendations — get the most out of StudyCard

These are tips to study more efficiently and tweaks worth considering.

### Study smarter
1. **Review daily, even just a few cards.** The XP streak multiplier scales to **2× at 30 days** — consistency literally doubles your point gain, and the FSRS scheduler is built around regular short sessions, not cramming.
2. **Default to "due only" (`d`) reviews.** That's the whole point of spaced repetition — let the scheduler decide what you've nearly forgotten instead of re-drilling cards you already know.
3. **Grade honestly.** FSRS tunes each card's interval from your 1–4 grades. Pressing `3 Good` on something you barely recalled poisons the schedule; use `2 Hard`. The default grade is `3`, so don't just mash Enter.
4. **Hunt your leeches.** Check the 🐛 leech table on the dashboard (option 3). For any card with high lapses, rewrite the question to be more specific, or break one hard card into two simpler ones.
5. **Set a realistic daily goal.** A goal you hit every day keeps the streak alive; an aspirational one you miss breaks it. Start at **Regular (15)** and move up.

### Get better cards
6. **Feed it structured notes.** The offline generator shines on `Term: definition` lines and clear section headings (`Chapter 3:`, ALL-CAPS titles, markdown `##`). Bullet-y definition notes → far better cards than walls of prose.
7. **Use Claude for conceptual material.** For dense or narrative content where definitions aren't spelled out, set `ANTHROPIC_API_KEY` — Claude infers good Q/A pairs the regex extractor can't.
8. **Edit notes before pasting.** Strip slide footers and reading-assignment boilerplate; the cleaner the input, the less cruft in your deck.

### Tooling & quality-of-life
9. **`STUDYCARD_NO_ANIM=1` over SSH or on a slow terminal.** Skips the animations and makes everything instant.
10. **Your DB is your data — back it up.** `studycard.db` holds every deck and all your progress and is **git-ignored** by design. Copy it somewhere safe periodically, or export with `sqlite3 studycard.db .dump > backup.sql`.

### Worth adding next (the code is set up for these)
- **Delete/rename a deck from the menu.** `db.delete_deck()` already exists — it's just not wired to a hotkey yet.
- **Edit a card mid-review.** `db.update_card()` persists arbitrary card changes; a quick "edit this card" key would let you fix a bad AI/auto-generated card on the spot.
- **`duration_ms` is logged but unused** — you could surface average time-per-card on the dashboard.
- **A README badge / screenshot** for when this goes on GitHub.

---

## 📂 Project layout

```
finalproj/
├── studycard.py        # main app / entry point
├── db.py               # SQLite persistence
├── gamification.py     # XP, streaks, leagues, achievements
├── themes.py           # color themes
├── effects.py          # terminal animations
├── tests/              # 90 pytest tests
├── decks/legacy/       # archived JSON decks (auto-migrated into the DB)
├── pyproject.toml      # deps + pytest config
├── studycard.db        # your data (git-ignored)
└── notes/              # auto-saved note snapshots (git-ignored)
```

---

*Built with Python, Rich, FSRS, and the Anthropic SDK.*
