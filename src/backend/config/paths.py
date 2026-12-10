"""
All file and folder paths - derived from settings.py, do not edit by hand.

Two kinds of paths:
  * Project paths : inside this git repo (backend, frontend, logs)
  * Data paths    : inside KC_ROOT (private Excel inputs + season outputs)
"""

from pathlib import Path

from .settings import KC_ROOT, SEASON

# ===========================================================================
# PROJECT PATHS  (kc/src/backend/config/paths.py -> kc/)
# ===========================================================================

BACKEND_DIR   = Path(__file__).resolve().parents[1]      # kc/src/backend
REPO_DIR      = BACKEND_DIR.parents[1]                    # kc
FRONTEND_DIR  = REPO_DIR / "src" / "frontend"            # kc/src/frontend
SITE_DATA_DIR = FRONTEND_DIR / "src" / "data"           # JSON read by the site
LOG_DIR       = BACKEND_DIR / "logs"                       # git-ignored

# ===========================================================================
# DATA PATHS - inputs
# ===========================================================================

SEASON_FOLDER = KC_ROOT / SEASON

# Season-level inputs
EMPLOYEE_MASTER_PATH = SEASON_FOLDER / "employee_master.xlsx"
VOLUNTEER_PATH       = SEASON_FOLDER / "kc_volunteer_team.xlsx"

# Feedback file inside each session folder: SEASON_FOLDER / session_id / FEEDBACK_FILE
FEEDBACK_FILE = "feedback.xlsx"

# Every file matching this pattern in a session folder is one day of that
# session. Normal session: just attendance.xlsx. Multi-day decode-it: e.g.
# attendance_17nov.xlsx + attendance_19nov.xlsx (feedback.xlsx only once).
ATTENDANCE_FILE_PATTERN = "attendance*.xlsx"

# KC_ROOT level (all-time / cross-season data)
ALL_SESSIONS_PATH        = KC_ROOT / "all_session_details.xlsx"
PARTICIPANT_HISTORY_PATH = KC_ROOT / "all_participant_history.xlsx"

# ===========================================================================
# DATA PATHS - outputs  (folder created automatically if missing)
# ===========================================================================

OUTPUT_FOLDER = SEASON_FOLDER / "outputs"

# Excel
LEADERBOARD_EXCEL_PATH = OUTPUT_FOLDER / "Leaderboard.xlsx"
SESSION_SUMMARY_PATH   = OUTPUT_FOLDER / "Session_Summary.xlsx"
SCORE_TIMELINE_PATH    = OUTPUT_FOLDER / "Score_Timeline.xlsx"

# Everything the website shows, as Excel - only for checking the site numbers.
# Built from the same data as the site JSON, never read back by the pipeline.
WEBSITE_DATA_PATH      = OUTPUT_FOLDER / "Website_Data.xlsx"

# Sheet names inside Session_Summary.xlsx
SESSION_SUMMARY_SHEET   = "Session_Summary"
FEEDBACK_INSIGHTS_SHEET = "Feedback_Insights"

# Season standings. publish_site reads it for the site leaderboard, and the
# previous season's copy for last season's winners - so keep it.
LEADERBOARD_JSON_PATH = OUTPUT_FOLDER / "leaderboard.json"
