"""
KC config.

    settings.py       USE_SHAREPOINT, KC_ROOT, SEASON - the one you normally edit
    paths.py          input / output / repo paths, built from settings
    scoring_rules.py  point values (used by the pipeline and the site)
    data_format.py    Excel column and sheet names, bot email
    site.py           site publishing (auto git push, winners count)
    categories.py     free-text category -> site category
    sharepoint.py     SharePoint site / folder and Entra app IDs

The first five are re-exported here, so other modules just do
``from config import SEASON, ATTENDANCE_BANDS``. categories and sharepoint
are imported directly where they are needed.
"""

from .settings import *        # noqa: F401,F403
from .paths import *           # noqa: F401,F403
from .scoring_rules import *   # noqa: F401,F403
from .data_format import *     # noqa: F401,F403
from .site import *            # noqa: F401,F403
