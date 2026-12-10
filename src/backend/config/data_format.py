"""
Input data format - column names, sheet names and special values that the
Excel input files must use. Change here if a source file format changes.
"""

# ---------------------------------------------------------------------------
# all_session_details.xlsx
# ---------------------------------------------------------------------------

# Column that identifies session type.
# If column is missing or value is blank -> defaults to "regular".
SESSION_TYPE_COLUMN = "Session_Type"

# Decode-it only - comma-separated emails (same style as the Email column).
# Leave blank when there was no Open Mic / Quiz. Ignored (with a warning)
# on regular sessions. Columns are optional - missing column = no points.
OPEN_MIC_EMAIL_COLUMN    = "OpenMic_Email"       # all Open Mic participants
QUIZ_WINNER_EMAIL_COLUMN = "Quiz_Winner_Email"   # quiz 1st position

# ---------------------------------------------------------------------------
# kc_volunteer_team.xlsx
# ---------------------------------------------------------------------------

VOLUNTEER_TRACKER_SHEET = "session_activity_tracker"
VOLUNTEER_DETAILS_SHEET = "volunteer_details"

# ---------------------------------------------------------------------------
# feedback.xlsx
# ---------------------------------------------------------------------------

FEEDBACK_RATING_COLUMN   = "How would you rate today's session overall?"
POSITIVE_RATINGS         = ["excellent", "very good"]
FEEDBACK_CATEGORY_COLUMN = "What did you like most about the session?"

# Anonymous feedback detection - emails matching any of these markers are
# treated as unidentifiable. No points for them, but they still count in
# Session_Summary and the site's feedback chart.
ANONYMOUS_EMAIL_MARKERS = ["anonymous", "anonymous@", ""]

# ---------------------------------------------------------------------------
# attendance.xlsx - KC bot / system account
# Session start/end are derived from this account's join/leave times.
# ---------------------------------------------------------------------------

BOT_EMAIL = "knowledge_club@inxiteout.ai"
