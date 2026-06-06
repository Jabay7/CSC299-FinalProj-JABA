# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "anthropic",
#   "rich",
#   "fsrs",
# ]
# ///
"""StudyCard - terminal flashcard study tool powered by Claude."""

from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from anthropic import Anthropic, APIError
from fsrs import Card as _FSRSCard, Rating as _FSRSRating, Scheduler as _FSRSScheduler
from rich.align import Align
from rich.console import Console, Group
from rich.panel import Panel
from rich.prompt import Prompt
from rich.rule import Rule
from rich.table import Table
from rich.text import Text

import db as _db
import effects as _fx
import gamification as _gm
import themes as _themes

console = Console()
DECKS_DIR = Path(__file__).parent / "decks"
NOTES_DIR = Path(__file__).parent / "notes"
DB_PATH = Path(__file__).parent / "studycard.db"
MODEL = "claude-sonnet-4-20250514"


def apply_theme(name: str) -> None:
    """Update the module-level color tokens so all f-strings pick up the theme."""
    global PRIMARY, ACCENT, OK, WARN, BAD, DIM, GRADIENT
    t = _themes.THEMES[name]
    PRIMARY = t["primary"]
    ACCENT = t["accent"]
    OK = t["ok"]
    WARN = t["warn"]
    BAD = t["bad"]
    DIM = t["dim"]
    GRADIENT = t["gradient"]


def get_conn():
    """Open (and initialize on first call) the app's SQLite database, run
    one-shot migrations, and apply the user's saved theme."""
    if not hasattr(get_conn, "_conn"):
        conn = _db.connect(DB_PATH)
        _db.init_db(conn)
        _themes.ensure_theme_column(conn)
        imported = _db.migrate_legacy_json(conn, DECKS_DIR)
        if imported:
            console.print(f"[grey50]Migrated {imported} legacy JSON deck(s) -> studycard.db[/grey50]")
        apply_theme(_themes.get_theme_name(conn))
        get_conn._conn = conn
    return get_conn._conn

PRIMARY = "bright_cyan"
ACCENT = "bright_magenta"
OK = "bright_green"
WARN = "bright_yellow"
BAD = "bright_red"
DIM = "grey50"
GRADIENT = ["bright_cyan", "cyan", "bright_magenta", "magenta", "bright_blue"]

LOGO = r"""
   ____  _             _        ____              _
  / ___|| |_ _   _  __| |_   _ / ___|__ _ _ __ __| |
  \___ \| __| | | |/ _` | | | | |   / _` | '__/ _` |
   ___) | |_| |_| | (_| | |_| | |__| (_| | | | (_| |
  |____/ \__|\__,_|\__,_|\__, |\____\__,_|_|  \__,_|
                         |___/
"""


def gradient(text: str, colors: list[str]) -> Text:
    """Color each character along a list of colors."""
    out = Text()
    n = max(1, len(text) - 1)
    for i, ch in enumerate(text):
        c = colors[int(i * (len(colors) - 1) / n)] if len(colors) > 1 else colors[0]
        out.append(ch, style=f"bold {c}")
    return out


def banner(subtitle: str = "AI-powered flashcards for your notes") -> None:
    console.clear()
    logo_lines = LOGO.strip("\n").splitlines()
    group_items = [Align.center(gradient(line, GRADIENT)) for line in logo_lines]
    group_items.append(Align.center(Text(subtitle, style=f"italic {DIM}")))
    console.print(Group(*group_items))
    console.print(Rule(style=PRIMARY))
    console.print()


def hotkey_bar(items: list[tuple[str, str]]) -> None:
    """Render a footer bar of [key] label hints."""
    bar = Text()
    for i, (key, label) in enumerate(items):
        if i:
            bar.append("  •  ", style=DIM)
        bar.append("[", style=DIM)
        bar.append(key, style=f"bold {ACCENT}")
        bar.append("] ", style=DIM)
        bar.append(label, style="white")
    console.print()
    console.print(Align.center(bar))


def card_panel(content, title: str, border: str = PRIMARY, subtitle: str | None = None) -> Panel:
    return Panel(
        content,
        title=f"[bold {border}]{title}[/]",
        subtitle=f"[{DIM}]{subtitle}[/]" if subtitle else None,
        border_style=border,
        padding=(1, 3),
        expand=True,
    )


def toast(msg: str, kind: str = "info") -> None:
    colors = {"info": PRIMARY, "ok": OK, "warn": WARN, "bad": BAD}
    icons = {"info": "ℹ", "ok": "✓", "warn": "!", "bad": "✗"}
    color = colors.get(kind, PRIMARY)
    icon = icons.get(kind, "•")
    console.print(
        Panel(
            Text(f" {icon}  {msg}", style=f"bold {color}"),
            border_style=color,
            padding=(0, 2),
            expand=True,
        )
    )


def pause(prompt: str = "Press Enter to continue") -> None:
    console.print()
    Prompt.ask(f"[{DIM}]{prompt}[/{DIM}]", default="", show_default=False)


def get_user_notes() -> str:
    banner("Step 1 — Add your notes")

    instructions = Table.grid(padding=(0, 2))
    instructions.add_column(style=f"bold {ACCENT}", justify="right")
    instructions.add_column(style="white")
    instructions.add_row("Paste mode", "Paste freely, then type  DONE  on a blank line and press Enter")
    instructions.add_row("Also works", "done · end · finish · eof  (case-insensitive)")
    instructions.add_row("File mode",  "Type  :file <path-to-notes.txt>  on the first line")
    instructions.add_row("EOF key",    "Ctrl+Z then Enter (Windows) / Ctrl+D (Mac/Linux)")
    instructions.add_row("Cancel",     "Type  :cancel  on a blank line")

    console.print(card_panel(instructions, "How to enter notes", border=PRIMARY))
    console.print()
    console.print(Rule("[bold bright_cyan]  Begin pasting below — finish with DONE  [/bold bright_cyan]", style=PRIMARY))

    end_sentinels = {"done", "end", "finish", "eof", ":done", ":end"}

    lines: list[str] = []
    first = True
    while True:
        try:
            line = input()
        except EOFError:
            break
        except KeyboardInterrupt:
            console.print()
            toast("Input cancelled.", "warn")
            return ""

        stripped = line.strip()
        lowered = stripped.lower()

        if first and lowered.startswith(":file "):
            path = stripped[6:].strip().strip('"').strip("'")
            try:
                text = Path(path).read_text(encoding="utf-8")
                console.print()
                toast(f"Loaded {len(text)} characters from {path}", "ok")
                return text.strip()
            except OSError as e:
                console.print()
                toast(f"Could not read file: {e}", "bad")
                pause()
                return ""

        if lowered in end_sentinels:
            break
        if lowered == ":cancel":
            return ""

        lines.append(line)
        first = False

    text = "\n".join(lines).strip()
    console.print()
    if text:
        toast(f"Captured {len(text)} characters across {len(lines)} line(s).", "ok")
    else:
        toast("No notes captured.", "warn")
    return text


def save_notes(notes: str) -> Path:
    """Auto-save raw notes to a timestamped file so they're never lost."""
    NOTES_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = NOTES_DIR / f"notes_{stamp}.txt"
    path.write_text(notes, encoding="utf-8")
    return path


STOPWORDS = {
    "the", "a", "an", "and", "or", "but", "of", "in", "on", "at", "to", "for",
    "with", "by", "from", "as", "is", "are", "was", "were", "be", "been", "being",
    "this", "that", "these", "those", "it", "its", "if", "then", "so", "than",
    "which", "who", "whom", "what", "when", "where", "why", "how", "can", "may",
    "will", "would", "should", "could", "do", "does", "did", "has", "have", "had",
    "not", "no", "yes", "into", "about", "their", "they", "them", "we", "our",
    "you", "your", "i", "me", "my", "he", "she", "his", "her", "us",
}


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


CRUFT_PATTERNS = [
    re.compile(r"^\s*page\s+\d+\s*(of\s+\d+)?\s*$", re.IGNORECASE),
    re.compile(r"^\s*\d+\s*$"),                      # bare page numbers
    re.compile(r"^[-=_•·*]{3,}\s*$"),                # divider lines
    re.compile(r"^\s*chapter\s+\d+\s*$", re.IGNORECASE),  # bare "Chapter N" headers handled as section
]


def _is_cruft(line: str) -> bool:
    return any(p.match(line) for p in CRUFT_PATTERNS)


def _detect_heading(line: str) -> str | None:
    """Return the heading text if this line looks like a section header, else None."""
    s = line.strip()
    if not s or len(s) > 80:
        return None
    # Markdown headings
    m = re.match(r"^(#{1,6})\s+(.+?)\s*$", s)
    if m:
        return m.group(2).strip()
    # Lines like "Chapter 3: Cell Biology" or "Section 2 - Mitosis"
    m = re.match(r"^(?:chapter|section|part|unit|topic|module)\s+[\w\.]+\s*[:\-–—]?\s*(.*)$", s, re.IGNORECASE)
    if m:
        return s
    # ALL CAPS short line (likely a heading), letters > digits
    letters = sum(c.isalpha() for c in s)
    if letters >= 3 and s.upper() == s and len(s.split()) <= 8:
        return s.title()
    # Heading-only line: ends with a colon and nothing after it
    if s.endswith(":") and len(s) <= 60 and len(s[:-1].split()) <= 8 and not re.search(r"[.!?]", s[:-1]):
        return s[:-1].strip()
    return None


def _segment_notes(notes: str) -> list[tuple[str, list[str]]]:
    """Split notes into (section_title, lines) buckets."""
    sections: list[tuple[str, list[str]]] = []
    current_title = "General"
    current_lines: list[str] = []
    for raw in notes.splitlines():
        line = raw.rstrip()
        if not line.strip() or _is_cruft(line):
            current_lines.append("") if current_lines and current_lines[-1] else None
            continue
        heading = _detect_heading(line)
        if heading is not None:
            if current_lines:
                sections.append((current_title, current_lines))
            current_title = heading
            current_lines = []
            continue
        current_lines.append(line)
    if current_lines:
        sections.append((current_title, current_lines))
    if not sections:
        sections = [("General", notes.splitlines())]
    return sections


def _extract_section_cards(section_title: str, lines: list[str], limit: int) -> list[dict]:
    cards: list[dict] = []
    seen: set[str] = set()
    tag = f"[{section_title}] " if section_title and section_title.lower() != "general" else ""

    def add(q: str, a: str) -> None:
        q, a = _clean(q), _clean(a)
        if not q or not a or len(a) < 2 or len(a) > 400:
            return
        key = q.lower()
        if key in seen:
            return
        seen.add(key)
        cards.append(new_card(q, a))

    def_patterns = [
        re.compile(r"^\s*[-*•]?\s*(.+?)\s*[:\-–—]\s+(.{3,})$"),
        re.compile(r"^\s*(.+?)\s+(?:is|are|means|refers to|describes|denotes|equals)\s+(.{3,})$", re.IGNORECASE),
    ]

    # Pass 1: definition lines.
    for raw_line in lines:
        line = raw_line.strip().rstrip(".")
        if not line or len(line) < 4:
            continue
        for pat in def_patterns:
            m = pat.match(line)
            if m:
                term = _clean(m.group(1)).lstrip(" -•*0123456789.)")
                definition = _clean(m.group(2))
                if 1 <= len(term.split()) <= 8 and len(definition) >= 3:
                    add(f"{tag}What is {term}?", definition)
                    break
        if len(cards) >= limit:
            return cards

    # Pass 2: cloze deletions across sentences from this section.
    paragraph = " ".join(lines)
    sentences = re.split(r"(?<=[.!?])\s+", paragraph)
    for sent in sentences:
        sent = _clean(sent)
        if not (20 <= len(sent) <= 240):
            continue
        candidates = re.findall(r"\b([A-Z][a-zA-Z0-9]+(?:\s+[A-Z][a-zA-Z0-9]+){0,3})\b", sent)
        candidates = [c for c in candidates if c.split()[0].lower() not in STOPWORDS]
        if not candidates:
            tokens = [t for t in re.findall(r"[A-Za-z][A-Za-z\-]{5,}", sent)
                      if t.lower() not in STOPWORDS]
            if tokens:
                candidates = [max(tokens, key=len)]
        if not candidates:
            continue
        term = candidates[0]
        if sent.lower().startswith(term.lower()):
            continue
        blanked = re.sub(re.escape(term), "_____", sent, count=1)
        add(f"{tag}Fill in the blank: {blanked}", term)
        if len(cards) >= limit:
            return cards

    return cards


def local_generate_flashcards(notes: str, max_cards: int = 200, per_section: int = 12) -> list[dict]:
    """Sort notes into sections and build flashcards from each — no API needed."""
    sections = _segment_notes(notes)
    all_cards: list[dict] = []
    for title, lines in sections:
        if not any(line.strip() for line in lines):
            continue
        section_cards = _extract_section_cards(title, lines, per_section)
        all_cards.extend(section_cards)
        if len(all_cards) >= max_cards:
            break
    return all_cards[:max_cards]


def generate_flashcards(notes: str) -> list[dict]:
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        raise RuntimeError("ANTHROPIC_API_KEY environment variable is not set.")

    client = Anthropic(api_key=api_key)
    system_prompt = (
        "You are a flashcard generator. Read the user's study notes and produce "
        "high-quality study flashcards that cover the key concepts. Respond with "
        "ONLY a valid JSON array of objects. Each object must have exactly two "
        'string fields: "question" and "answer". Do not include any markdown '
        "fences, prose, or explanation — just the raw JSON array."
    )

    with console.status(f"[{ACCENT}]Claude is crafting your flashcards...", spinner="dots"):
        message = client.messages.create(
            model=MODEL,
            max_tokens=4096,
            system=system_prompt,
            messages=[{"role": "user", "content": notes}],
        )

    raw = "".join(block.text for block in message.content if block.type == "text").strip()
    if raw.startswith("```"):
        raw = raw.strip("`")
        if raw.lower().startswith("json"):
            raw = raw[4:]
        raw = raw.strip()

    cards = json.loads(raw)
    if not isinstance(cards, list):
        raise ValueError("API did not return a JSON array.")
    cleaned: list[dict] = []
    for c in cards:
        if not isinstance(c, dict) or "question" not in c or "answer" not in c:
            raise ValueError("Card missing required fields.")
        cleaned.append(new_card(str(c["question"]), str(c["answer"])))
    return cleaned


def sm2_update(card: dict, quality: int, now: datetime | None = None) -> dict:
    """Apply the SM-2 spaced-repetition algorithm to a card.

    quality ∈ {0..5}. Mutates and returns the card with updated easiness,
    repetitions, interval (days), due (ISO timestamp), and last_reviewed.
    """
    if not 0 <= quality <= 5:
        raise ValueError("quality must be 0..5")
    now = now or datetime.now(timezone.utc)

    ef = float(card.get("easiness", 2.5))
    reps = int(card.get("repetitions", 0))
    interval = int(card.get("interval", 0))

    if quality < 3:
        reps = 0
        interval = 1
    else:
        reps += 1
        if reps == 1:
            interval = 1
        elif reps == 2:
            interval = 6
        else:
            interval = max(1, round(interval * ef))

    ef = ef + 0.1 - (5 - quality) * (0.08 + (5 - quality) * 0.02)
    ef = max(1.3, ef)

    card["easiness"] = round(ef, 3)
    card["repetitions"] = reps
    card["interval"] = interval
    card["last_reviewed"] = now.isoformat()
    card["due"] = (now + timedelta(days=interval)).isoformat()
    card["reviews"] = int(card.get("reviews", 0)) + 1
    if quality >= 3:
        card["correct"] = int(card.get("correct", 0)) + 1
    else:
        card["lapses"] = int(card.get("lapses", 0)) + 1
    return card


_FSRS = _FSRSScheduler()

DEFAULT_SCHEDULER = "fsrs"


def fsrs_init_state() -> dict:
    """Fresh FSRS card state (serializable)."""
    return _FSRSCard().to_dict()


def fsrs_update(card: dict, rating: int, now: datetime | None = None) -> dict:
    """Apply FSRS scheduling. rating ∈ {1=Again, 2=Hard, 3=Good, 4=Easy}."""
    if rating not in (1, 2, 3, 4):
        raise ValueError("rating must be 1..4")
    now = now or datetime.now(timezone.utc)
    state = card.get("fsrs") or fsrs_init_state()
    fsrs_card = _FSRSCard.from_dict(state)
    new_card, _log = _FSRS.review_card(fsrs_card, _FSRSRating(rating), review_datetime=now)
    card["fsrs"] = new_card.to_dict()
    card["due"] = new_card.due.isoformat()
    card["last_reviewed"] = now.isoformat()
    card["reviews"] = int(card.get("reviews", 0)) + 1
    if rating >= 3:
        card["correct"] = int(card.get("correct", 0)) + 1
    else:
        card["lapses"] = int(card.get("lapses", 0)) + 1
    return card


# Map review hotkeys (1..4) → SM-2 quality grades (0,3,4,5).
_SM2_QUALITY = {1: 0, 2: 3, 3: 4, 4: 5}


def grade_card(card: dict, rating: int, now: datetime | None = None) -> dict:
    """Dispatch to whichever scheduler the card is using. rating ∈ {1,2,3,4}."""
    scheduler = card.get("scheduler", "sm2")  # legacy decks default to SM-2
    if scheduler == "fsrs":
        return fsrs_update(card, rating, now=now)
    if rating not in _SM2_QUALITY:
        raise ValueError("rating must be 1..4")
    return sm2_update(card, _SM2_QUALITY[rating], now=now)


def new_card(question: str, answer: str, scheduler: str = DEFAULT_SCHEDULER) -> dict:
    """Build a fresh card with the requested scheduler's initial state."""
    card: dict = {"question": question, "answer": answer, "scheduler": scheduler}
    if scheduler == "fsrs":
        card["fsrs"] = fsrs_init_state()
        card["due"] = card["fsrs"]["due"]
    return card


LEECH_THRESHOLD = 4


def is_leech(card: dict, threshold: int = LEECH_THRESHOLD) -> bool:
    """A card is a 'leech' once it's been failed enough times to warrant attention."""
    return int(card.get("lapses", 0)) >= threshold


def _study_dates_from_timestamps(timestamps) -> set:
    dates: set = set()
    for ts in timestamps:
        if not ts:
            continue
        try:
            dates.add(datetime.fromisoformat(ts).date())
        except ValueError:
            continue
    return dates


def compute_streak_from_dates(dates: set, now: datetime | None = None) -> int:
    """Pure function: count consecutive study days backwards from today/yesterday."""
    now = now or datetime.now(timezone.utc)
    today = now.date()
    if today in dates:
        cursor = today
    elif (today - timedelta(days=1)) in dates:
        cursor = today - timedelta(days=1)
    else:
        return 0
    streak = 0
    while cursor in dates:
        streak += 1
        cursor -= timedelta(days=1)
    return streak


def compute_streak(decks_dir_or_conn=None, now: datetime | None = None) -> int:
    """Streak across all study activity.

    Backward-compatible: accepts the old `Path(decks_dir)` argument (reads
    last_reviewed from JSON files for tests), but in normal app use pass
    nothing and we pull from the SQLite reviews table.
    """
    if isinstance(decks_dir_or_conn, Path):
        timestamps: list[str] = []
        for p in decks_dir_or_conn.glob("*.json"):
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if isinstance(data, list):
                for c in data:
                    if c.get("last_reviewed"):
                        timestamps.append(c["last_reviewed"])
        return compute_streak_from_dates(_study_dates_from_timestamps(timestamps), now=now)
    conn = decks_dir_or_conn or get_conn()
    return compute_streak_from_dates(
        _study_dates_from_timestamps(_db.all_review_dates(conn)), now=now
    )


def is_due(card: dict, now: datetime | None = None) -> bool:
    """True if the card has never been reviewed or its due date has passed."""
    now = now or datetime.now(timezone.utc)
    due_str = card.get("due")
    if not due_str:
        return True
    try:
        return datetime.fromisoformat(due_str) <= now
    except ValueError:
        return True


def write_deck(path: Path, cards: list[dict]) -> None:
    """Persist a deck back to its file (used after a review session)."""
    path.write_text(json.dumps(cards, indent=2), encoding="utf-8")


def progress_bar(done: int, total: int, width: int = 30) -> Text:
    filled = int(width * done / total) if total else 0
    bar = Text()
    bar.append("█" * filled, style=OK)
    bar.append("░" * (width - filled), style=DIM)
    bar.append(f"  {done}/{total}", style=f"bold {PRIMARY}")
    return bar


_SPARK = "▁▂▃▄▅▆▇█"


def sparkline(values: list[int], style: str | None = None) -> Text:
    """Unicode sparkline. Empty/all-zero series renders as flat dashes."""
    if not values:
        return Text("")
    mx = max(values)
    if mx == 0:
        return Text("─" * len(values), style=style or DIM)
    out = Text()
    for v in values:
        idx = int((v / mx) * (len(_SPARK) - 1))
        out.append(_SPARK[idx], style=style or OK)
    return out


def xp_ring(into: int, span: int, width: int = 20) -> Text:
    """Segmented XP-to-next-level ring with bullet markers."""
    filled = int(width * into / span) if span else 0
    out = Text()
    for i in range(width):
        out.append("●", style=ACCENT if i < filled else DIM)
    out.append(f"  {into}/{span}", style=f"bold {ACCENT}")
    return out


GRADE_LABELS = {"1": "Again", "2": "Hard", "3": "Good", "4": "Easy"}


def _stats_strip(session_xp: int, correct: int, seen: int, remaining: int,
                 streak: int) -> Text:
    """One-line strip rendered above every card during review."""
    pct = int(100 * correct / seen) if seen else 0
    strip = Text()
    strip.append("  XP: ", style=DIM); strip.append(f"+{session_xp}", style=f"bold {ACCENT}")
    strip.append("   Streak: ", style=DIM); strip.append(f"🔥 {streak}", style=f"bold {WARN}")
    strip.append("   Accuracy: ", style=DIM); strip.append(f"{pct}%", style=f"bold {OK}")
    strip.append("   Remaining: ", style=DIM); strip.append(str(remaining), style=f"bold {PRIMARY}")
    return strip


def review_deck(deck: list[dict], deck_id: int | None = None, due_only: bool = False) -> None:
    """Interactive review session. Persists each grade to the DB if deck_id is set."""
    if not deck:
        toast("This deck is empty.", "warn")
        pause()
        return

    pool = [c for c in deck if (not due_only) or is_due(c)]
    if not pool:
        toast("Nothing is due right now — come back later!", "ok")
        pause()
        return

    queue = list(pool)
    again_queue: list[dict] = []
    total = len(queue)
    correct = 0
    seen = 0
    session_xp = 0
    session_streak = int(_gm.get_profile(get_conn())["streak"]) if deck_id is not None else 0
    quit_early = False
    now_session = datetime.now(timezone.utc)

    while queue or again_queue:
        if not queue:
            queue, again_queue = again_queue, []
        card = queue.pop(0)
        seen = (total + len(pool) - len(queue) - len(again_queue)) - (total - 1)
        position = total - len(queue) - len(again_queue)

        banner(f"Review  ·  {position}/{total}  ·  again: {len(again_queue)}")
        console.print(Align.center(progress_bar(correct, total)))
        console.print(Align.center(_stats_strip(
            session_xp, correct, max(1, seen), len(queue) + len(again_queue), session_streak,
        )))
        console.print()

        leech_tag = "  ·  🐛 LEECH" if is_leech(card) else ""
        sched_name = card.get("scheduler", "sm2").upper()
        if card.get("scheduler") == "fsrs" and card.get("fsrs"):
            stab = card["fsrs"].get("stability")
            diff = card["fsrs"].get("difficulty")
            sched_info = (f"FSRS  ·  stability: {stab:.1f}d  ·  difficulty: {diff:.1f}"
                          if stab is not None else "FSRS  ·  new")
        else:
            sched_info = f"SM-2  ·  reps: {card.get('repetitions', 0)}  ·  ease: {card.get('easiness', 2.5)}"
        console.print(card_panel(
            Align.center(Text(card["question"], style="bold white", justify="center")),
            title="❓  Question", border=PRIMARY,
            subtitle=f"{sched_info}  ·  lapses: {card.get('lapses', 0)}{leech_tag}",
        ))
        hotkey_bar([("Enter", "Reveal answer"), ("Q", "Quit session")])
        first = Prompt.ask(f"\n[{DIM}]Press Enter (or Q to quit)[/{DIM}]",
                           default="", show_default=False).strip().lower()
        if first == "q":
            queue.insert(0, card)  # don't lose it
            quit_early = True
            break

        # Small reveal transition — a subtle status flash before the answer panel.
        with console.status(f"[{ACCENT}]revealing...[/{ACCENT}]", spinner="dots"):
            import time as _time
            _time.sleep(0.18)

        console.print(card_panel(
            Align.center(Text(card["answer"], style="white", justify="center")),
            title="💡  Answer", border=ACCENT,
        ))
        hotkey_bar([
            ("1", "Again (forgot)"),
            ("2", "Hard"),
            ("3", "Good"),
            ("4", "Easy"),
            ("Q", "Quit"),
        ])

        choice = Prompt.ask(
            f"\n[{PRIMARY}]How well did you know it?[/{PRIMARY}]",
            choices=["1", "2", "3", "4", "q"], default="3", show_choices=False,
        ).lower()
        if choice == "q":
            queue.insert(0, card)
            quit_early = True
            break

        rating = int(choice)
        grade_card(card, rating, now=now_session)
        seen += 1
        if rating >= 3:
            correct += 1
        else:
            again_queue.append(card)

        # Persist this card + log the review + award XP/streak/achievements.
        if deck_id is not None and "id" in card:
            try:
                conn = get_conn()
                _db.update_card(conn, card)
                _db.log_review(conn, int(card["id"]), int(card.get("deck_id", deck_id)),
                               rating, now_session)
                event = _gm.award_review(conn, rating, when=now_session)
                session_xp += int(event["xp_gained"])
                session_streak = int(event["streak"])
                # Small inline XP pulse so feedback feels immediate.
                xp_msg = Text()
                xp_msg.append(f"  +{event['xp_gained']} XP", style=f"bold {ACCENT}")
                if event["streak_event"] == "continued":
                    xp_msg.append(f"   🔥 streak {event['streak']}!", style=f"bold {WARN}")
                elif event["streak_event"] == "frozen":
                    xp_msg.append("   ❄ freeze used", style=f"bold {PRIMARY}")
                elif event["streak_event"] == "first":
                    xp_msg.append("   🌱 streak started!", style=f"bold {OK}")
                console.print(Align.center(xp_msg))
                for ach_key in event["achievements_unlocked"]:
                    name, desc = _gm.achievement_meta(ach_key)
                    _fx.celebrate(f"Achievement unlocked!\n{name}\n{desc}")
                    toast(f"Achievement unlocked - {name}: {desc}", "ok")
            except Exception as e:
                toast(f"Could not save progress: {e}", "warn")

    # Award session-scoped achievements (e.g. perfectionist).
    session_unlocks: list[str] = []
    if deck_id is not None:
        try:
            session_unlocks = _gm.finalize_session(get_conn(), correct, total, when=now_session)
        except Exception:
            pass
    for ach_key in session_unlocks:
        name, desc = _gm.achievement_meta(ach_key)
        _fx.celebrate(f"Achievement unlocked!\n{name}\n{desc}")
        toast(f"Achievement unlocked - {name}: {desc}", "ok")

    banner("Session Summary")
    pct = int(100 * correct / total) if total else 0
    summary = Table.grid(padding=(0, 3))
    summary.add_column(style=f"bold {ACCENT}", justify="right")
    summary.add_column(style="bold white")
    summary.add_row("Cards reviewed", str(total))
    summary.add_row("Got right", f"[{OK}]{correct}[/{OK}]  ({pct}%)")
    summary.add_row("Need work", f"[{WARN}]{total - correct}[/{WARN}]")
    next_due = [c for c in deck if c.get("due")]
    if next_due:
        soonest = min(next_due, key=lambda c: c["due"])
        summary.add_row("Next review due", soonest["due"][:16].replace("T", " "))
    summary.add_row("Ended", "early ⏹" if quit_early else "complete 🎉")

    if deck_id is not None:
        p = _gm.get_profile(get_conn())
        lvl = _gm.level_for_xp(int(p["xp"]))
        into, span = _gm.xp_to_next_level(int(p["xp"]))
        summary.add_row("XP", f"[{ACCENT}]{p['xp']}[/{ACCENT}]  (lvl {lvl}: {into}/{span})")
        summary.add_row("Streak", f"🔥 {p['streak']} day(s)  ·  ❄ {p['freezes_remaining']} freeze(s)")
        summary.add_row("Daily goal",
                        f"{p['daily_progress']}/{p['daily_goal']} cards")
        summary.add_row("League", f"🏆 {p['league']}  (week XP: {p['league_xp']})")

    console.print(card_panel(Group(Align.center(progress_bar(correct, total)), Text(""), summary),
                             title="🏁  Session Complete", border=OK))
    pause("Press Enter to return to the main menu")


def save_deck(cards: list[dict], suggested: str | None = None) -> int:
    """Persist a new deck to the SQLite DB. Returns the new deck_id."""
    conn = get_conn()
    name = suggested or ("deck_" + datetime.now().strftime("%Y%m%d_%H%M%S"))
    name = "".join(c for c in name if c.isalnum() or c in " _-").strip().replace(" ", "_") or "deck"
    deck_id = _db.create_deck(conn, name)
    ids = _db.add_cards(conn, deck_id, cards)
    # Splice the DB IDs back into the in-memory cards so review_deck can persist updates.
    for c, cid in zip(cards, ids):
        c["id"] = cid
        c["deck_id"] = deck_id
    row = _db.get_deck(conn, deck_id)
    toast(f"Saved {len(cards)} card(s) → deck '{row['name']}' (#{deck_id})", "ok")
    return deck_id


def load_deck() -> tuple[list[dict], int] | None:
    """Show a picker over decks in the DB; returns (cards, deck_id) or None."""
    banner("Load a Saved Deck")
    conn = get_conn()
    decks = _db.list_decks(conn)
    if not decks:
        toast("No saved decks yet. Generate some cards first!", "warn")
        pause()
        return None

    table = Table(
        show_header=True,
        header_style=f"bold {ACCENT}",
        border_style=PRIMARY,
        expand=True,
        padding=(0, 1),
    )
    table.add_column("#", justify="right", style=f"bold {PRIMARY}", width=4)
    table.add_column("Deck name", style="white")
    table.add_column("Cards", justify="right", style=OK)
    table.add_column("Due", justify="right", style=WARN)
    table.add_column("Mastery", justify="right", style=ACCENT)
    table.add_column("Leeches", justify="right", style=BAD)

    for i, d in enumerate(decks, 1):
        cards = _db.get_cards(conn, d["id"])
        cards_count = str(len(cards))
        due_count = str(sum(1 for c in cards if is_due(c)))
        leech_count = str(sum(1 for c in cards if is_leech(c)))
        total_reviews = sum(int(c.get("reviews", 0)) for c in cards)
        if total_reviews:
            total_correct = sum(int(c.get("correct", 0)) for c in cards)
            mastery = f"{int(100 * total_correct / total_reviews)}%"
        else:
            mastery = "—"
        table.add_row(str(i), d["name"], cards_count, due_count, mastery, leech_count)

    console.print(card_panel(table, title="📚  Your Decks", border=PRIMARY))
    hotkey_bar([("#", "Open deck"), ("B", "Back to menu")])

    choice = Prompt.ask(
        f"\n[{PRIMARY}]Pick a deck[/{PRIMARY}]", default="b"
    ).strip().lower()
    if choice in ("b", ""):
        return None
    try:
        idx = int(choice) - 1
        if not (0 <= idx < len(decks)):
            raise ValueError
    except ValueError:
        toast("Invalid selection.", "bad")
        pause()
        return None

    deck = decks[idx]
    cards = _db.get_cards(conn, deck["id"])
    toast(f"Loaded '{deck['name']}' with {len(cards)} card(s)", "ok")
    return cards, int(deck["id"])


def show_dashboard() -> None:
    """Aggregate stats across every saved deck, plus daily-study streak."""
    banner("Progress Dashboard")
    conn = get_conn()
    decks = _db.list_decks(conn)
    if not decks:
        toast("No decks yet — generate some flashcards first!", "warn")
        pause()
        return

    streak = compute_streak(conn)

    table = Table(show_header=True, header_style=f"bold {ACCENT}",
                  border_style=PRIMARY, expand=True, padding=(0, 1))
    table.add_column("Deck", style="white")
    table.add_column("Cards", justify="right", style=OK)
    table.add_column("Reviews", justify="right", style=PRIMARY)
    table.add_column("Accuracy", justify="right", style=ACCENT)
    table.add_column("Due", justify="right", style=WARN)
    table.add_column("Leeches", justify="right", style=BAD)
    table.add_column("Last", justify="right", style=DIM)

    totals = {"cards": 0, "reviews": 0, "correct": 0, "due": 0, "leeches": 0}
    leech_cards: list[tuple[str, dict]] = []

    for d in decks:
        cards = _db.get_cards(conn, d["id"])
        n = len(cards)
        reviews = sum(int(c.get("reviews", 0)) for c in cards)
        correct = sum(int(c.get("correct", 0)) for c in cards)
        due = sum(1 for c in cards if is_due(c))
        deck_leeches = [c for c in cards if is_leech(c)]
        acc = f"{int(100 * correct / reviews)}%" if reviews else "—"
        last_dates = [c.get("last_reviewed") for c in cards if c.get("last_reviewed")]
        last = max(last_dates)[:10] if last_dates else "—"
        table.add_row(d["name"], str(n), str(reviews), acc, str(due),
                      str(len(deck_leeches)), last)
        totals["cards"] += n
        totals["reviews"] += reviews
        totals["correct"] += correct
        totals["due"] += due
        totals["leeches"] += len(deck_leeches)
        leech_cards.extend((d["name"], c) for c in deck_leeches)

    overall_acc = (f"{int(100 * totals['correct'] / totals['reviews'])}%"
                   if totals["reviews"] else "—")
    streak_icon = "🔥" if streak >= 3 else ("✨" if streak else "·")

    summary = Table.grid(padding=(0, 3))
    summary.add_column(style=f"bold {ACCENT}", justify="right")
    summary.add_column(style="bold white")
    summary.add_row("Daily streak", f"{streak_icon} {streak} day(s)")
    summary.add_row("Total cards", str(totals["cards"]))
    summary.add_row("Total reviews", str(totals["reviews"]))
    summary.add_row("Overall accuracy", overall_acc)
    summary.add_row("Due now", str(totals["due"]))
    summary.add_row("Leeches", str(totals["leeches"]))

    console.print(card_panel(table, title="📚  Per-Deck Stats", border=PRIMARY))
    console.print()
    console.print(card_panel(summary, title="📈  Overall", border=OK))

    # --- Gamification block ------------------------------------------------
    p = _gm.get_profile(conn)
    lvl = _gm.level_for_xp(int(p["xp"]))
    into, span = _gm.xp_to_next_level(int(p["xp"]))

    bar_width = 24
    daily = p["daily_progress"]
    goal = p["daily_goal"]
    daily_done = min(daily, goal)
    dbar_filled = int(bar_width * daily_done / goal) if goal else 0
    daily_bar = Text()
    daily_bar.append("█" * dbar_filled, style=OK)
    daily_bar.append("░" * (bar_width - dbar_filled), style=DIM)
    daily_bar.append(f"  {daily}/{goal}", style=f"bold {OK}")

    # 14-day spark of reviews — a quick "am I keeping up?" signal.
    spark_values = _db.reviews_per_day(conn, days=14)
    spark = sparkline(spark_values, style=ACCENT)
    spark.append(f"  ({sum(spark_values)} reviews/14d)", style=DIM)

    gm_grid = Table.grid(padding=(0, 3))
    gm_grid.add_column(style=f"bold {ACCENT}", justify="right")
    gm_grid.add_column(style="bold white")
    gm_grid.add_row("Level", f"{lvl}  ({p['xp']} total XP)")
    gm_grid.add_row("Progress", xp_ring(into, span, width=20))
    gm_grid.add_row("Today", daily_bar)
    gm_grid.add_row("Last 14 days", spark)
    gm_grid.add_row("League", f"🏆 {p['league']}  ·  week: {p['league_xp']} XP")
    gm_grid.add_row("Freezes", f"❄ {p['freezes_remaining']}/{_gm.MAX_FREEZES}")
    gm_grid.add_row("Longest streak", f"{p['longest_streak']} day(s)")

    console.print()
    console.print(card_panel(gm_grid, title="🎮  Player Profile", border=ACCENT))

    # --- Heatmap -----------------------------------------------------------
    weeks = 26
    grid = _gm.heatmap(conn, weeks=weeks)
    heat = Text()
    palette_styles = [DIM, "green", "bright_green", OK, "bold bright_green"]
    today = datetime.now(timezone.utc).date()
    end_monday = today - timedelta(days=today.weekday())
    start_monday = end_monday - timedelta(weeks=weeks - 1)
    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
              "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    # Month label row: print the abbreviation on the column where the month starts.
    month_row = Text()
    last_month = None
    for w in range(weeks):
        mon_date = start_monday + timedelta(weeks=w)
        if mon_date.month != last_month:
            month_row.append(months[mon_date.month - 1], style=f"bold {DIM}")
            last_month = mon_date.month
        else:
            month_row.append("  ", style=DIM)
        month_row.append(" ", style=DIM)
    heat.append_text(month_row)
    heat.append("\n")

    weekday_labels = ["Mon", "   ", "Wed", "   ", "Fri", "   ", "Sun"]
    for dow in range(7):
        heat.append(f"{weekday_labels[dow]} ", style=DIM)
        for w in range(weeks):
            n = grid[dow][w]
            if n == 0:
                style = DIM; ch = "·"
            else:
                idx = min(len(palette_styles) - 1, (n - 1) // 3 + 1)
                style = palette_styles[idx]
                ch = "■"
            heat.append(ch + " ", style=style)
        heat.append("\n")

    # Legend
    legend = Text("    less ", style=DIM)
    for s in palette_styles:
        legend.append("■ ", style=s)
    legend.append("more", style=DIM)
    heat.append_text(legend)

    console.print()
    console.print(card_panel(heat, title=f"📅  Activity — last {weeks} weeks", border=OK))

    # --- Achievements ------------------------------------------------------
    unlocked = set(p.get("achievements", []))
    ach_grid = Table.grid(padding=(0, 2))
    ach_grid.add_column(style="white")
    ach_grid.add_column(style=DIM)
    for key, name, desc in _gm.ACHIEVEMENTS:
        if key in unlocked:
            ach_grid.add_row(f"[bold {OK}]{name}[/]", desc)
        else:
            ach_grid.add_row(f"[{DIM}]🔒 {name}[/]", desc)
    earned = sum(1 for k, *_ in _gm.ACHIEVEMENTS if k in unlocked)
    console.print()
    console.print(card_panel(
        ach_grid,
        title=f"🏅  Achievements  ·  {earned}/{len(_gm.ACHIEVEMENTS)}",
        border=PRIMARY,
    ))

    if leech_cards:
        leech_table = Table(show_header=True, header_style=f"bold {BAD}",
                            border_style=BAD, expand=True, padding=(0, 1))
        leech_table.add_column("Deck", style=DIM)
        leech_table.add_column("Question", style="white")
        leech_table.add_column("Lapses", justify="right", style=BAD)
        for deck_name, c in leech_cards[:10]:
            q = c.get("question", "")
            if len(q) > 70:
                q = q[:67] + "..."
            leech_table.add_row(deck_name, q, str(c.get("lapses", 0)))
        extra = f" (+{len(leech_cards) - 10} more)" if len(leech_cards) > 10 else ""
        console.print()
        console.print(card_panel(leech_table,
                                 title=f"🐛  Leeches — cards you keep forgetting{extra}",
                                 border=BAD))

    pause()


def main_menu() -> None:
    while True:
        banner()

        has_key = bool(os.environ.get("ANTHROPIC_API_KEY"))
        engine = "Claude AI" if has_key else "built-in generator"

        menu = Table.grid(padding=(0, 3))
        menu.add_column(justify="center", style=f"bold {ACCENT}")
        menu.add_column(style="bold white")
        menu.add_column(style=DIM)
        # Time-based ticks: refill freeze, reset daily, settle league.
        _gm.begin_session(get_conn())
        p = _gm.get_profile(get_conn())
        lvl = _gm.level_for_xp(int(p["xp"]))
        streak = int(p["streak"])
        streak_label = (f"🔥 {streak}-day streak  ·  ❄ {p['freezes_remaining']}"
                        if streak >= 3
                        else f"✨ {streak}-day streak" if streak
                        else "Start a streak today!")

        player_chip = (f"  Lvl {lvl}  ·  {p['xp']} XP  ·  🏆 {p['league']}  ·  "
                       f"{p['daily_progress']}/{p['daily_goal']} today")
        console.print(Align.center(Text(player_chip, style=f"bold {ACCENT}")))
        console.print()

        theme_name = _themes.get_theme_name(get_conn())
        menu.add_row("1", "New flashcards from notes", f"Paste notes -> auto-generate cards ({engine})")
        menu.add_row("2", "Load a saved deck",         "Review a deck you've saved before")
        menu.add_row("3", "View progress",             streak_label)
        menu.add_row("4", "Set daily goal",            f"Current: {p['daily_goal']} cards/day")
        menu.add_row("5", "Change theme",              f"Current: {theme_name}")
        menu.add_row("6", "Quit",                      "See you soon!")

        console.print(card_panel(menu, title="✨  Main Menu", border=PRIMARY))
        hotkey_bar([("1", "New"), ("2", "Load"), ("3", "Stats"),
                    ("4", "Goal"), ("5", "Theme"), ("6", "Quit")])

        choice = Prompt.ask(
            f"\n[{PRIMARY}]Choose an option[/{PRIMARY}]",
            choices=["1", "2", "3", "4", "5", "6", "n", "l", "s", "g", "t", "q"],
            default="1",
            show_choices=False,
        ).lower()

        if choice in ("1", "n"):
            notes = get_user_notes()
            if not notes:
                toast("No notes provided. Returning to menu.", "warn")
                pause()
                continue

            notes_path = save_notes(notes)
            toast(f"Notes saved → notes/{notes_path.name}", "ok")

            cards: list[dict] = []
            if has_key:
                try:
                    cards = generate_flashcards(notes)
                except Exception as e:
                    toast(f"AI generation failed ({type(e).__name__}): {e}. Falling back to built-in generator.", "warn")
                    cards = []

            if not cards:
                with console.status(f"[{ACCENT}]Sorting your notes and building flashcards...", spinner="dots"):
                    cards = local_generate_flashcards(notes)

            if not cards:
                toast("Couldn't extract any flashcards from those notes. Try adding more detail or definition-style lines like 'Term: meaning'.", "bad")
                pause()
                continue

            _fx.matrix(f"=== Cards Ready: {len(cards)} ===")
            banner("Cards Ready!")
            # Section breakdown from card tags.
            section_counts: dict[str, int] = {}
            for c in cards:
                m = re.match(r"^\[(.+?)\]\s", c["question"])
                key = m.group(1) if m else "General"
                section_counts[key] = section_counts.get(key, 0) + 1

            stats = Table.grid(padding=(0, 3))
            stats.add_column(style=f"bold {ACCENT}")
            stats.add_column(style="bold white", justify="right")
            for sect, count in sorted(section_counts.items(), key=lambda x: -x[1]):
                stats.add_row(sect, str(count))
            console.print(card_panel(
                Group(
                    Align.center(Text(f"{len(cards)} cards across {len(section_counts)} section(s)",
                                      style=f"bold {OK}")),
                    Text(""),
                    stats,
                ),
                title="📊  Deck Summary", border=OK,
            ))
            pause("Press Enter to start studying")

            deck_id = save_deck(cards, suggested=notes_path.stem.replace("notes_", "deck_"))
            review_deck(cards, deck_id=deck_id)

        elif choice in ("2", "l"):
            loaded = load_deck()
            if loaded is not None:
                cards, deck_id = loaded
                due_count = sum(1 for c in cards if is_due(c))
                mode = "d"
                if due_count and due_count < len(cards):
                    mode = Prompt.ask(
                        f"\n[{PRIMARY}]{due_count} due / {len(cards)} total — review (d)ue or (a)ll?[/{PRIMARY}]",
                        choices=["d", "a"], default="d",
                    ).lower()
                review_deck(cards, deck_id=deck_id, due_only=(mode == "d"))

        elif choice in ("3", "s"):
            show_dashboard()

        elif choice in ("4", "g"):
            banner("Set Daily Goal")
            preset_grid = Table.grid(padding=(0, 3))
            preset_grid.add_column(style=f"bold {ACCENT}", justify="right")
            preset_grid.add_column(style="bold white")
            preset_grid.add_column(style=DIM)
            for i, (name, n) in enumerate(_gm.DAILY_GOAL_PRESETS, 1):
                preset_grid.add_row(str(i), name, f"{n} cards/day")
            preset_grid.add_row("c", "Custom", "Type any number")
            console.print(card_panel(preset_grid, title="🎯  Daily Goal", border=PRIMARY))
            pick = Prompt.ask(
                f"\n[{PRIMARY}]Pick a preset (or 'c' for custom)[/{PRIMARY}]",
                choices=[str(i) for i in range(1, len(_gm.DAILY_GOAL_PRESETS) + 1)] + ["c", "b"],
                default="b", show_choices=False,
            ).lower()
            if pick == "c":
                raw = Prompt.ask(f"[{PRIMARY}]Cards per day[/{PRIMARY}]", default="15")
                try:
                    _gm.set_daily_goal(get_conn(), int(raw))
                    toast(f"Daily goal set to {int(raw)} cards.", "ok")
                except ValueError:
                    toast("Not a number — keeping previous goal.", "warn")
            elif pick != "b":
                _, n = _gm.DAILY_GOAL_PRESETS[int(pick) - 1]
                _gm.set_daily_goal(get_conn(), n)
                toast(f"Daily goal set to {n} cards.", "ok")
            pause()

        elif choice in ("5", "t"):
            banner("Choose a Theme")
            theme_grid = Table.grid(padding=(0, 3))
            theme_grid.add_column(style=f"bold {ACCENT}", justify="right")
            theme_grid.add_column(style="bold white")
            theme_grid.add_column()
            names = list(_themes.THEMES.keys())
            for i, name in enumerate(names, 1):
                t = _themes.THEMES[name]
                swatch = Text()
                for color in [t["primary"], t["accent"], t["ok"], t["warn"], t["bad"]]:
                    swatch.append("██", style=color)
                    swatch.append(" ")
                theme_grid.add_row(str(i), name, swatch)
            console.print(card_panel(theme_grid, title="🎨  Themes", border=PRIMARY))
            pick = Prompt.ask(
                f"\n[{PRIMARY}]Pick a theme[/{PRIMARY}]",
                choices=[str(i) for i in range(1, len(names) + 1)] + ["b"],
                default="b", show_choices=False,
            ).lower()
            if pick != "b":
                chosen = names[int(pick) - 1]
                _themes.set_theme(get_conn(), chosen)
                apply_theme(chosen)
                toast(f"Theme set to '{chosen}'.", "ok")
                pause()

        elif choice in ("6", "q"):
            banner("Goodbye!")
            console.print(Align.center(Text("Happy studying! 📚✨", style=f"bold {OK}")))
            console.print()
            return


if __name__ == "__main__":
    try:
        # Boot splash — TTE animates the logo. Falls back to plain banner
        # silently if the terminal can't render it.
        console.clear()
        _fx.splash(LOGO)
        main_menu()
    except KeyboardInterrupt:
        console.print(f"\n[{DIM}]Interrupted. Goodbye![/{DIM}]")
        sys.exit(0)
