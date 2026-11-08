import os
from pathlib import Path


STORAGE_ROOT = Path(
    os.getenv("STORAGE_ROOT")
    or os.getenv("AIRFLOW_VAR_STORAGE_ROOT")
    or "/opt/airflow/data/desktop/external"
)
TV_ROOT = STORAGE_ROOT / "tv"
BANDCAMP_STAGING_DIR = STORAGE_ROOT / "staging" / "music" / "bandcamp"
MUSIC_DIR = STORAGE_ROOT / "music"
BANDCAMP_COOKIE_PATH = Path("/opt/airflow/config/bc-cookie.txt")
CHAPTER_STAGING_DIR = Path("/opt/airflow/data/staging")
CHAPTER_CACHE_DB = Path("/opt/airflow/data/media_cache.db")
WRITE_STABILITY_SECONDS = 60
MEDIA_TYPE = "tv"

TV_STRUCTURE_VIDEO_SUFFIXES = frozenset(
    {
        ".avi",
        ".m4v",
        ".mkv",
        ".mov",
        ".mp4",
        ".mpeg",
        ".mpg",
        ".ts",
        ".webm",
        ".wmv",
    }
)
CHAPTER_SCAN_VIDEO_SUFFIXES = frozenset(
    {
        ".mkv",
        ".mp4",
        ".m4v",
        ".mov",
        ".avi",
        ".ts",
        ".m2ts",
        ".wmv",
        ".webm",
    }
)
