"""Export public-safe Knowledge Club data for the website.

Reads KC source files and writes JSON into ``src/frontend/src/data/``:

* ``sessions.json``    - all-time session log (topic, program, season, category)
* ``leaderboard.json`` - current season standings (name, score, lastUpdated)
* ``last_season.json`` - previous season top 3 (name, score)
* ``scoring.json``     - point values from config/scoring_rules.py
* ``insights.json``    - per-session counts for the Insights charts
                         (attendees, participation %, feedback; no names)

Only names, scores, topics and per-session counts are exported. Emails
and individual attendance / feedback records never leave the KC folder.

Run standalone (from src/backend):  python -m publish.publish_site
Or from main.py:                    publish_site(logger)
"""

import json
import re
import subprocess
from datetime import date
from pathlib import Path
from typing import Optional

import pandas as pd

from config import (
    ALL_SESSIONS_PATH,
    ATTENDANCE_BANDS,
    AUTO_GIT_PUSH,
    CATEGORY_COLUMN,
    CONSECUTIVE_SESSION_BONUS,
    DECODE_PLACEHOLDER_TOPIC,
    DECODE_PRESENTATION_POOL,
    DECODE_SESSION_TYPE,
    DECODE_SPEAKER_EARNS_ATTENDANCE,
    EMPLOYEE_MASTER_PATH,
    FEEDBACK_POINTS,
    OPEN_MIC_POINTS,
    QUIZ_WINNER_POINTS,
    KC_ROOT,
    LEADERBOARD_JSON_PATH,
    PARTICIPANT_HISTORY_PATH,
    POSITIVE_RATINGS,
    PRESENTATION_POINTS,
    PUSH_BRANCH,
    REPO_DIR,
    SEASON,
    SEASON_FOLDER,
    SESSION_SUMMARY_PATH,
    SESSION_SUMMARY_SHEET,
    SESSION_TYPE_COLUMN,
    SITE_DATA_DIR,
    WINNERS_COUNT,
)
from config.categories import SITE_CATEGORIES, map_category
from core.attendance import session_start


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _clean(value) -> str:
    """Return a stripped string; NaN/None -> ''."""
    return "" if pd.isna(value) else str(value).strip()


def _split(value) -> list:
    """Split a comma-separated cell into stripped, non-empty parts."""
    return [part.strip() for part in _clean(value).split(",") if part.strip()]


def _season_number(value) -> Optional[int]:
    """'season_6' -> 6; blank -> None."""
    match = re.search(r"\d+", _clean(value))
    return int(match.group()) if match else None


def _write(name: str, payload: dict, logger) -> None:
    SITE_DATA_DIR.mkdir(parents=True, exist_ok=True)
    path = SITE_DATA_DIR / name
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    logger.info(f"Site data saved - {path.name}")


_MONTHS = [
    "January", "February", "March", "April", "May", "June", "July",
    "August", "September", "October", "November", "December",
]


def _run_date(day: Optional[date] = None) -> str:
    """Run date as '25 November 2026' (English month, independent of OS locale)."""
    day = day or date.today()
    return f"{day.day} {_MONTHS[day.month - 1]} {day.year}"


def _read_standings(path: Path) -> Optional[list]:
    """Read a KC leaderboard.json -> [{name, score}] sorted by score desc."""
    if not path.exists():
        return None
    rows = json.loads(path.read_text(encoding="utf-8")).get("data", [])
    standings = [
        {"name": str(r["name"]).strip(), "score": r["score"]}
        for r in rows
        if r.get("name") is not None and r.get("score") is not None
    ]
    return sorted(standings, key=lambda r: r["score"], reverse=True)


# ---------------------------------------------------------------------------
# Builders
# ---------------------------------------------------------------------------

def _build_sessions(logger) -> list:
    df = pd.read_excel(ALL_SESSIONS_PATH).rename(columns=str.strip)
    for col in (SESSION_TYPE_COLUMN, CATEGORY_COLUMN):
        if col not in df.columns:
            logger.warning(f"Column '{col}' missing in {ALL_SESSIONS_PATH.name}")
            df[col] = None

    sessions, unknown, mapped = [], set(), {}
    for rec in df.to_dict("records"):
        topic = _clean(rec.get("Topic"))
        if not topic:
            continue

        season = _season_number(rec.get("Season"))
        session_type = _clean(rec.get(SESSION_TYPE_COLUMN)).lower() or "regular"
        # Free-text labels -> one of the 5 site categories (None = no match)
        categories = []
        for label in _split(rec.get(CATEGORY_COLUMN)):
            category = map_category(label)
            categories.append(category)
            if category is None:
                unknown.add(label)
            elif category != label:
                mapped[label] = category
        if session_type != DECODE_SESSION_TYPE and not categories:
            logger.warning(f"No category for '{topic}' (season {season})")

        if session_type == DECODE_SESSION_TYPE:
            titles = [] if topic.lower() == DECODE_PLACEHOLDER_TOPIC else _split(topic)
            if titles and len(categories) != len(titles):
                logger.warning(
                    f"DECODE-IT season {season} {_clean(rec.get('Session_ID'))}: "
                    f"{len(titles)} topics but {len(categories)} categories"
                )
            sessions.append({
                "title": "DECODE-IT",
                "program": "decode-it",
                "season": season,
                "topics": [
                    {"title": t, "category": categories[i] if i < len(categories) else None}
                    for i, t in enumerate(titles)
                ],
            })
        else:
            sessions.append({
                "title": topic,
                "program": "tech-tuesdays",
                "season": season,
                "category": categories[0] if categories else None,
            })

    for label, category in sorted(mapped.items()):
        logger.info(f"Category mapped: '{label}' -> '{category}'")
    if unknown:
        logger.warning(
            f"Unmapped categories (not counted on site, add to config/categories.py): {sorted(unknown)}"
        )
    return sessions


def _build_scoring() -> dict:
    """Point values for the site (points table + calculator).

    Single source of truth = config/scoring_rules.py. Never edit
    scoring.json by hand - it is overwritten on every run.
    """
    bands = sorted(ATTENDANCE_BANDS.items(), key=lambda kv: kv[0], reverse=True)
    return {
        "attendanceBands": [[threshold, points] for threshold, points in bands],
        "feedback": FEEDBACK_POINTS,
        "presentation": PRESENTATION_POINTS,
        "decodePool": DECODE_PRESENTATION_POOL,
        "decodeSpeakerEarnsAttendance": DECODE_SPEAKER_EARNS_ATTENDANCE,
        "openMic": OPEN_MIC_POINTS,
        "quizWinner": QUIZ_WINNER_POINTS,
        "consecutiveBonus": CONSECUTIVE_SESSION_BONUS,
    }


def _int_or_none(value) -> Optional[int]:
    return None if value is None or pd.isna(value) else int(value)


def _build_insights(current: Optional[int], logger) -> dict:
    """Per-session counts for the site Insights charts (all seasons).

    Sources (per season folder, used only if present):
      date       - KC bot join in the session attendance file(s) (day 1)
      attendees  - outputs/Session_Summary.xlsx, else all_participant_history
      feedback   - outputs/Session_Summary.xlsx (0 responses -> null)
      headcount  - employee_master.xlsx -> participation % = attendees / headcount
    Only counts are exported - no names or emails.
    """
    summary_rel = SESSION_SUMMARY_PATH.relative_to(SEASON_FOLDER)
    employees_rel = EMPLOYEE_MASTER_PATH.relative_to(SEASON_FOLDER)

    history_counts: dict = {}
    if PARTICIPANT_HISTORY_PATH.exists():
        hist = pd.read_excel(PARTICIPANT_HISTORY_PATH).rename(columns=str.strip)
        hist["Session_Date"] = pd.to_datetime(hist["Session_Date"], errors="coerce").dt.date
        history_counts = hist.dropna(subset=["Session_Date"]).groupby("Session_Date")["Email"].nunique().to_dict()

    summaries: dict = {}   # season -> {session_id: row} (None = file missing)
    headcounts: dict = {}  # season -> int (None = file missing)

    def summary_for(season: str):
        if season not in summaries:
            path = KC_ROOT / season / summary_rel
            summaries[season] = None
            if path.exists():
                s = pd.read_excel(path, sheet_name=SESSION_SUMMARY_SHEET)
                s["Session_ID"] = s["Session_ID"].astype(str).str.strip()
                summaries[season] = s.set_index("Session_ID").to_dict("index")
        return summaries[season]

    def headcount_for(season: str):
        if season not in headcounts:
            path = KC_ROOT / season / employees_rel
            headcounts[season] = len(pd.read_excel(path)) if path.exists() else None
        return headcounts[season]

    df = pd.read_excel(ALL_SESSIONS_PATH).rename(columns=str.strip)
    rows, no_date, no_summary, no_headcount = [], [], set(), set()
    for rec in df.to_dict("records"):
        season, sid = _clean(rec.get("Season")), _clean(rec.get("Session_ID"))
        if not season or not sid:
            continue
        start = session_start(KC_ROOT / season / sid)
        if start is None:
            no_date.append(f"{season}/{sid}")
            continue
        is_decode = _clean(rec.get(SESSION_TYPE_COLUMN)).lower() == DECODE_SESSION_TYPE

        summary = summary_for(season)
        row = (summary or {}).get(sid)
        if summary is None:
            no_summary.add(season)
        attendees = _int_or_none(row.get("Attendees")) if row else None
        if attendees is None:
            attendees = history_counts.get(start.date())
        feedback = _int_or_none(row.get("Feedback_Count")) if row else None
        positive = _int_or_none(row.get("Positive_Feedback_Count")) if row else None
        if not feedback:          # no feedback form / 0 responses -> not plotted
            feedback = positive = None

        headcount = headcount_for(season)
        if not headcount:
            no_headcount.add(season)
        rate = round(attendees / headcount * 100, 1) if attendees and headcount else None

        rows.append({
            "date": start.date().isoformat(),
            "season": _season_number(season),
            "program": "decode-it" if is_decode else "tech-tuesdays",
            "title": "DECODE-IT" if is_decode else _clean(rec.get("Topic")),
            "attendees": attendees,
            "participationRate": rate,
            "feedback": feedback,
            "positiveFeedback": positive,
        })

    if no_date:
        logger.warning(f"Insights: no attendance/KC bot date for {len(no_date)} session(s), not charted: {no_date}")
    if no_summary:
        logger.warning(f"Insights: Session_Summary.xlsx missing for {sorted(no_summary)} - feedback not charted for those seasons")
    if no_headcount:
        logger.warning(f"Insights: employee_master.xlsx missing for {sorted(no_headcount)} - participation % not charted")
    logger.info(f"Insights: {len(rows)} session(s) charted")

    return {
        "currentSeason": current,
        "positiveRatings": [r.title() for r in POSITIVE_RATINGS],
        "sessions": sorted(rows, key=lambda r: r["date"]),
    }


def _build_last_season(current: int) -> Optional[dict]:
    """Top 3 from the previous season's leaderboard.json, if available."""
    relative = LEADERBOARD_JSON_PATH.relative_to(KC_ROOT / SEASON)
    previous = current - 1
    standings = _read_standings(KC_ROOT / f"season_{previous}" / relative)
    if not standings:
        return None
    return {"season": previous, "winners": standings[:WINNERS_COUNT]}


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def publish_site(logger) -> None:
    if not SITE_DATA_DIR.parent.exists():
        logger.warning(f"Landing page not found at {SITE_DATA_DIR.parent} - skipped")
        return

    current = _season_number(SEASON)

    _write("scoring.json", _build_scoring(), logger)

    sessions = _build_sessions(logger)

    _write("sessions.json", {
        "currentSeason": current,
        "categories": SITE_CATEGORIES,
        "sessions": sessions,
    }, logger)

    this_season = [s for s in sessions if s["season"] == current]
    logger.info(
        f"Site sessions - all time: {len(sessions)} "
        f"(Tech Tuesdays {sum(s['program'] == 'tech-tuesdays' for s in sessions)}, "
        f"DECODE-IT {sum(s['program'] == 'decode-it' for s in sessions)}) | "
        f"season {current}: {len(this_season)}"
    )

    _write("insights.json", _build_insights(current, logger), logger)

    standings = _read_standings(LEADERBOARD_JSON_PATH)
    if standings is None:
        logger.warning(f"{LEADERBOARD_JSON_PATH.name} not found - leaderboard not updated")
    else:
        _write("leaderboard.json", {
            "title": "Season Standings",
            "lastUpdated": _run_date(),
            "data": standings,
        }, logger)

    last = _build_last_season(current) if current else None
    if last is None:
        logger.warning("Previous season leaderboard not found - winners not updated")
    else:
        _write("last_season.json", last, logger)

    if AUTO_GIT_PUSH:
        _git_push(logger)


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args], cwd=REPO_DIR, capture_output=True, text=True, check=False
    )


def _git_push(logger) -> None:
    """Stage only the site JSON; commit and push if anything changed."""
    try:
        if _git("rev-parse", "--is-inside-work-tree").returncode != 0:
            logger.warning(f"{REPO_DIR} is not a git repo - auto push skipped")
            return
        branch = _git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
        if branch != PUSH_BRANCH:
            logger.warning(
                f"On branch '{branch}', not '{PUSH_BRANCH}' - auto push skipped. "
                f"Run 'git checkout {PUSH_BRANCH}' and re-run to publish."
            )
            return
        data_glob = SITE_DATA_DIR.relative_to(REPO_DIR).as_posix() + "/*.json"
        _git("add", "--", data_glob)
        if _git("diff", "--cached", "--quiet", "--", data_glob).returncode == 0:
            logger.info("Site data unchanged - nothing to push")
            return
        commit = _git("commit", "-m", f"site: update data ({SEASON})", "--", data_glob)
        if commit.returncode != 0:
            logger.warning(f"git commit failed: {commit.stderr.strip()}")
            return
        push = _git("push")
        if push.returncode != 0:
            logger.warning(f"git push failed: {push.stderr.strip()}")
            return
        logger.info(
            f"Site data pushed to '{PUSH_BRANCH}' - merge {PUSH_BRANCH} -> qa -> main to go live"
        )
    except FileNotFoundError:
        logger.warning("git not installed / not on PATH - auto push skipped")


if __name__ == "__main__":
    from utils.logger import get_logger

    publish_site(get_logger())
