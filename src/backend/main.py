import sys

from config import SCORE_TIMELINE_PATH, USE_SHAREPOINT
from core.processor import process_season
from core.score_timeline import build_score_timeline
from publish.publish_site import publish_site
from utils.logger import get_logger


def main():

    logger = get_logger()
    logger.info("Process started")

    try:

        # Get the latest files from SharePoint first (off when USE_SHAREPOINT = False)
        if USE_SHAREPOINT:
            from utils.sharepoint_sync import pull
            pull(logger)

        # Scores -> Leaderboard.xlsx, Session_Summary.xlsx, leaderboard.json
        history_df = process_season(logger)

        build_score_timeline(history_df, logger)
        logger.info(f"Excel saved — {SCORE_TIMELINE_PATH.name}")

        # Site JSON + Website_Data.xlsx (same numbers, for checking)
        publish_site(logger)

        if USE_SHAREPOINT:
            from utils.sharepoint_sync import push
            push(logger)

        logger.info("Process completed successfully")

    except Exception as e:
        logger.error(str(e), exc_info=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
