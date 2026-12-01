"""
Attendance file helpers - shared by core/processor.py, core/score_timeline.py
and reports/charts.py so every module agrees on a session's files and date.

A session folder can hold one attendance file per day (pattern
ATTENDANCE_FILE_PATTERN in config/paths.py):
    session_07/attendance.xlsx                          -> normal session
    session_07/attendance_17nov.xlsx + _19nov.xlsx      -> multi-day session
Session date = earliest KC bot 'First Join' across all its files (day 1).
"""

from pathlib import Path

import pandas as pd

from config import ATTENDANCE_FILE_PATTERN, BOT_EMAIL


def attendance_files(session_folder: Path) -> list:
    """All attendance files of a session (one per day), sorted by name.

    Excel lock files (~$attendance.xlsx) are ignored.
    """
    return sorted(
        p for p in Path(session_folder).glob(ATTENDANCE_FILE_PATTERN)
        if not p.name.startswith("~$")
    )


def read_attendance(path: Path) -> pd.DataFrame:
    """Read one attendance file: headers stripped, Email lower-cased."""
    df = pd.read_excel(path)
    df = df.rename(columns=str.strip)
    df["Email"] = df["Email"].astype(str).str.lower().str.strip()
    return df


def bot_times(df: pd.DataFrame):
    """(start, end) from the KC bot row, or None if missing / unparseable."""
    bot = df[df["Email"] == BOT_EMAIL]
    if bot.empty:
        return None
    try:
        return (
            pd.to_datetime(bot.iloc[0]["First Join"]),
            pd.to_datetime(bot.iloc[0]["Last Leave"]),
        )
    except (ValueError, TypeError, KeyError):
        return None


def session_start(session_folder: Path):
    """Session start = earliest bot join across all day files, or None."""
    starts = []
    for path in attendance_files(session_folder):
        times = bot_times(read_attendance(path))
        if times is not None:
            starts.append(times[0])
    return min(starts) if starts else None
