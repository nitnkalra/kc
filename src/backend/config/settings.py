"""
The file you normally edit.

    New machine / local data instead of SharePoint -> USE_SHAREPOINT, KC_ROOT
    New season                                      -> SEASON

The rest of config/ (paths, points, site) builds on these values.
"""

from pathlib import Path

# Absolute path to the KC data folder (season folders + all_session_details.xlsx).
# When USE_SHAREPOINT = True the pipeline downloads files from SharePoint into
# a local cache (~/.kc/data/) and sets KC_ROOT to that cache automatically.
# When False, KC_ROOT points to your local copy (e.g. OneDrive sync or D:\).
USE_SHAREPOINT = True

KC_ROOT = (
    Path.home() / ".kc" / "data"
    if USE_SHAREPOINT
    else Path(r"D:\kc\INXITE-OUT PRIVATE LIMITED\KnowledgeClub - Documents\kc")
)

# Active season sub-folder name - change to "season_7", "season_8", etc.
SEASON = "season_6"
