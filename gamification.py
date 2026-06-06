"""Gamification layer: XP, streaks (with freeze protection), daily goal,
achievements, weekly leagues, and a heatmap query.

Everything is keyed off the `profile` row created by db.init_db and the
`reviews` table written to by studycard.review_deck.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timedelta, timezone


LEAGUES = [
    "Bronze", "Silver", "Gold", "Sapphire", "Ruby",
    "Emerald", "Amethyst", "Pearl", "Obsidian", "Diamond",
]
# Weekly XP needed to promote out of league[i]. Last entry effectively caps Diamond.
LEAGUE_PROMOTE_AT = [50, 100, 200, 400, 700, 1100, 1700, 2500, 3600, 10**9]
# Below this you get demoted from league[i]. Bronze can't go lower.
LEAGUE_DEMOTE_AT  = [-1, 20,  50, 100, 200,  350,  600, 1000, 1500, 2200]

DAILY_GOAL_PRESETS = [("Casual", 5), ("Regular", 15), ("Serious", 30), ("Insane", 50)]

MAX_FREEZES = 2

ACHIEVEMENTS: list[tuple[str, str, str]] = [
    ("first_steps",   "🌱 First Steps",   "Reviewed your first card"),
    ("scholar",       "🎓 Scholar",       "Reviewed 100 cards"),
    ("century",       "💯 Century",       "Reviewed 1,000 cards"),
    ("iron_will",     "🔥 Iron Will",     "Hit a 30-day streak"),
    ("unstoppable",   "⚡ Unstoppable",   "Hit a 100-day streak"),
    ("polyglot",      "🌍 Polyglot",      "Built 5 decks"),
    ("perfectionist", "🎯 Perfectionist", "100% on a 20+ card session"),
    ("night_owl",     "🦉 Night Owl",     "Reviewed after midnight"),
    ("early_bird",    "🐦 Early Bird",    "Reviewed before 6 AM"),
    ("xp_500",        "🥉 500 XP Club",   "Earned 500 lifetime XP"),
    ("xp_5000",       "🥈 5,000 XP Club", "Earned 5,000 lifetime XP"),
    ("xp_50000",      "🥇 50,000 XP Club","Earned 50,000 lifetime XP"),
    ("diamond",       "💎 Diamond Tier",  "Reached the Diamond league"),
]


# ----- helpers ----------------------------------------------------------------

def _monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _to_date(x: str | None) -> date | None:
    if not x:
        return None
    try:
        return date.fromisoformat(x[:10])
    except ValueError:
        return None


def get_profile(conn: sqlite3.Connection) -> dict:
    row = conn.execute("SELECT * FROM profile WHERE id = 1").fetchone()
    p = dict(row)
    p["achievements"] = json.loads(p.get("achievements_json") or "[]")
    return p


def _save_profile(conn: sqlite3.Connection, p: dict) -> None:
    conn.execute(
        """UPDATE profile SET
              xp = ?, streak = ?, longest_streak = ?, last_studied_date = ?,
              freezes_remaining = ?, freeze_refilled_week = ?,
              daily_goal = ?, daily_goal_date = ?, daily_progress = ?,
              league = ?, league_xp = ?, league_week_start = ?,
              achievements_json = ?
           WHERE id = 1""",
        (p["xp"], p["streak"], p["longest_streak"], p["last_studied_date"],
         p["freezes_remaining"], p["freeze_refilled_week"],
         p["daily_goal"], p["daily_goal_date"], p["daily_progress"],
         p["league"], p["league_xp"], p["league_week_start"],
         json.dumps(p.get("achievements", []))),
    )
    conn.commit()


# ----- XP ---------------------------------------------------------------------

def xp_for_rating(rating: int, streak: int) -> int:
    """10 base, bonus for correct/easy answers, streak multiplier up to 2x at 30d."""
    base = 10
    if rating >= 3:
        base += 5
    if rating == 4:
        base += 5
    multiplier = 1.0 + min(max(streak, 0), 30) / 30.0
    return int(round(base * multiplier))


def level_for_xp(xp: int) -> int:
    """Quadratic curve: level N requires 50 * N^2 XP."""
    n = 0
    while 50 * (n + 1) ** 2 <= xp:
        n += 1
    return n


def xp_to_next_level(xp: int) -> tuple[int, int]:
    """Returns (xp_into_current_level, xp_needed_for_next_level)."""
    lvl = level_for_xp(xp)
    floor = 50 * lvl ** 2
    ceiling = 50 * (lvl + 1) ** 2
    return xp - floor, ceiling - floor


# ----- streak + freeze --------------------------------------------------------

def _refill_freeze_if_new_week(p: dict, today: date) -> None:
    week = _monday(today).isoformat()
    if p.get("freeze_refilled_week") != week:
        p["freezes_remaining"] = min(MAX_FREEZES, int(p.get("freezes_remaining", 0)) + 1)
        p["freeze_refilled_week"] = week


def _apply_streak(p: dict, today: date) -> str:
    """Update streak based on last_studied_date. Returns one of:
    'first', 'same_day', 'continued', 'frozen', 'reset'."""
    last = _to_date(p.get("last_studied_date"))
    if last is None:
        p["streak"] = 1
        p["last_studied_date"] = today.isoformat()
        p["longest_streak"] = max(int(p.get("longest_streak", 0)), 1)
        return "first"
    if today == last:
        return "same_day"
    delta = (today - last).days
    if delta == 1:
        p["streak"] = int(p.get("streak", 0)) + 1
        outcome = "continued"
    elif delta == 2 and int(p.get("freezes_remaining", 0)) > 0:
        p["freezes_remaining"] -= 1
        p["streak"] = int(p.get("streak", 0)) + 1
        outcome = "frozen"
    else:
        p["streak"] = 1
        outcome = "reset"
    p["last_studied_date"] = today.isoformat()
    p["longest_streak"] = max(int(p.get("longest_streak", 0)), p["streak"])
    return outcome


# ----- daily goal -------------------------------------------------------------

def _reset_daily_if_needed(p: dict, today: date) -> None:
    if p.get("daily_goal_date") != today.isoformat():
        p["daily_goal_date"] = today.isoformat()
        p["daily_progress"] = 0


# ----- league -----------------------------------------------------------------

def _evaluate_league(p: dict, today: date) -> str | None:
    """Check if a new week started; if so, promote/demote based on last week's XP."""
    week = _monday(today).isoformat()
    last_week = p.get("league_week_start")
    if last_week is None:
        p["league_week_start"] = week
        return None
    if last_week == week:
        return None
    # Week rolled over — evaluate.
    idx = LEAGUES.index(p.get("league", "Bronze"))
    earned = int(p.get("league_xp", 0))
    result: str | None = None
    if earned >= LEAGUE_PROMOTE_AT[idx] and idx < len(LEAGUES) - 1:
        p["league"] = LEAGUES[idx + 1]
        result = "promoted"
    elif earned < LEAGUE_DEMOTE_AT[idx] and idx > 0:
        p["league"] = LEAGUES[idx - 1]
        result = "demoted"
    p["league_xp"] = 0
    p["league_week_start"] = week
    return result


# ----- achievements -----------------------------------------------------------

def _unlock_achievements(p: dict, conn: sqlite3.Connection,
                         session_correct: int | None,
                         session_total: int | None,
                         when: datetime) -> list[str]:
    unlocked = set(p.get("achievements", []))
    newly: list[str] = []

    def grant(key: str) -> None:
        if key not in unlocked:
            unlocked.add(key)
            newly.append(key)

    total_reviews = conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0]
    deck_count = conn.execute("SELECT COUNT(*) FROM decks").fetchone()[0]

    # A first review is signalled by last_studied_date being set (which happens
    # in _apply_streak) — works whether or not the reviews row has been logged yet.
    if total_reviews >= 1 or p.get("last_studied_date"):
        grant("first_steps")
    if total_reviews >= 100:
        grant("scholar")
    if total_reviews >= 1000:
        grant("century")
    if int(p.get("streak", 0)) >= 30:
        grant("iron_will")
    if int(p.get("streak", 0)) >= 100:
        grant("unstoppable")
    if deck_count >= 5:
        grant("polyglot")
    if (session_total is not None and session_total >= 20
            and session_correct == session_total):
        grant("perfectionist")
    hour = when.astimezone().hour
    if hour < 1:
        grant("night_owl")
    if hour < 6:
        grant("early_bird")
    if int(p.get("xp", 0)) >= 500:
        grant("xp_500")
    if int(p.get("xp", 0)) >= 5000:
        grant("xp_5000")
    if int(p.get("xp", 0)) >= 50000:
        grant("xp_50000")
    if p.get("league") == "Diamond":
        grant("diamond")

    p["achievements"] = sorted(unlocked)
    return newly


# ----- public API used by the TUI ---------------------------------------------

def begin_session(conn: sqlite3.Connection, when: datetime | None = None) -> dict:
    """Refresh time-based profile state (week roll, freeze refill, daily reset).
    Returns the latest profile dict plus a 'league_event' key when relevant."""
    when = when or datetime.now(timezone.utc)
    today = when.date()
    p = get_profile(conn)
    _refill_freeze_if_new_week(p, today)
    _reset_daily_if_needed(p, today)
    league_event = _evaluate_league(p, today)
    _save_profile(conn, p)
    p["league_event"] = league_event
    return p


def award_review(conn: sqlite3.Connection, rating: int,
                 when: datetime | None = None) -> dict:
    """Apply XP/streak/daily/league updates for one card review.
    Returns {xp_gained, streak, streak_event, achievements_unlocked}."""
    when = when or datetime.now(timezone.utc)
    today = when.date()
    p = get_profile(conn)

    _refill_freeze_if_new_week(p, today)
    _reset_daily_if_needed(p, today)
    _evaluate_league(p, today)
    streak_event = _apply_streak(p, today)
    gained = xp_for_rating(rating, p["streak"])
    p["xp"] = int(p.get("xp", 0)) + gained
    p["league_xp"] = int(p.get("league_xp", 0)) + gained
    p["daily_progress"] = int(p.get("daily_progress", 0)) + 1

    newly = _unlock_achievements(p, conn, None, None, when)
    _save_profile(conn, p)
    return {
        "xp_gained": gained,
        "xp_total": p["xp"],
        "streak": p["streak"],
        "streak_event": streak_event,
        "freezes_remaining": p["freezes_remaining"],
        "daily_progress": p["daily_progress"],
        "daily_goal": p["daily_goal"],
        "league": p["league"],
        "achievements_unlocked": newly,
    }


def finalize_session(conn: sqlite3.Connection,
                     session_correct: int, session_total: int,
                     when: datetime | None = None) -> list[str]:
    """Called once at end of a review session to award session-scoped achievements."""
    when = when or datetime.now(timezone.utc)
    p = get_profile(conn)
    newly = _unlock_achievements(p, conn, session_correct, session_total, when)
    _save_profile(conn, p)
    return newly


def set_daily_goal(conn: sqlite3.Connection, goal: int) -> None:
    conn.execute("UPDATE profile SET daily_goal = ? WHERE id = 1", (max(1, int(goal)),))
    conn.commit()


# ----- heatmap ----------------------------------------------------------------

def heatmap(conn: sqlite3.Connection, weeks: int = 26,
            now: datetime | None = None) -> list[list[int]]:
    """7×weeks grid (rows = Mon..Sun, cols = oldest..newest week) of review counts."""
    now = now or datetime.now(timezone.utc)
    today = now.date()
    end_monday = _monday(today)
    start_monday = end_monday - timedelta(weeks=weeks - 1)
    counts: dict[date, int] = {}
    rows = conn.execute(
        "SELECT date(reviewed_at) AS d, COUNT(*) AS n FROM reviews "
        "WHERE date(reviewed_at) >= ? GROUP BY d",
        (start_monday.isoformat(),),
    ).fetchall()
    for r in rows:
        d = _to_date(r["d"])
        if d:
            counts[d] = int(r["n"])
    grid = [[0] * weeks for _ in range(7)]
    for w in range(weeks):
        for dow in range(7):
            day = start_monday + timedelta(weeks=w, days=dow)
            if day <= today:
                grid[dow][w] = counts.get(day, 0)
    return grid


def achievement_meta(key: str) -> tuple[str, str]:
    for k, name, desc in ACHIEVEMENTS:
        if k == key:
            return name, desc
    return key, ""
