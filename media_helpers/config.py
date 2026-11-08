from pathlib import Path

from shared_utility.config import STORAGE_ROOT


TV_ROOT = STORAGE_ROOT / "tv"
BANDCAMP_STAGING_DIR = STORAGE_ROOT / "staging" / "music" / "bandcamp"
MUSIC_DIR = STORAGE_ROOT / "music"
BANDCAMP_COOKIE_PATH = Path("/opt/airflow/config/bc-cookie.txt")
CHAPTER_STAGING_DIR = STORAGE_ROOT / "staging"
CHAPTER_CACHE_DB = STORAGE_ROOT / "media_cache.db"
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
