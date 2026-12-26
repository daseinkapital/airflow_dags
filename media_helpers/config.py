from pathlib import Path

from shared_utility.config import STORAGE_ROOT


TV_ROOT = STORAGE_ROOT / "tv"
BANDCAMP_STAGING_DIR = STORAGE_ROOT / "staging" / "music" / "bandcamp"
MUSIC_DIR = STORAGE_ROOT / "music"
BANDCAMP_COOKIE_PATH = Path("/opt/airflow/config/bc-cookie.txt")
CHAPTER_STAGING_DIR = STORAGE_ROOT / "staging"
CHAPTER_CACHE_DB = STORAGE_ROOT / "media_cache.db"
TV_SCAN_CACHE_DB = CHAPTER_CACHE_DB
TV_SCAN_LOG_PATH = STORAGE_ROOT / "logs" / "tv_library_scan.jsonl"
TV_SCAN_MAX_PARALLEL = 4
WRITE_STABILITY_SECONDS = 60
MEDIA_TYPE = "tv"

YOUTUBE_MUSIC_VIDEOS_DIR = STORAGE_ROOT / "music_videos"
YOUTUBE_ARCHIVE_FILENAME = ".yt-dlp-archive.txt"
YOUTUBE_DEFAULT_FORMAT = "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b"
YOUTUBE_OUTPUT_TEMPLATE = "%(title)s.%(ext)s"
YOUTUBE_PLAYLISTS: list[dict[str, str]] = [
    {
        "name": "music_videos",
        "playlist_url": "https://www.youtube.com/playlist?list=PLvTeecKVe6Or28HsvzEo2BbJmps0cHYw7",
        "output_dir": str(YOUTUBE_MUSIC_VIDEOS_DIR),
    },
]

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
TV_SCAN_VIDEO_SUFFIXES = TV_STRUCTURE_VIDEO_SUFFIXES | CHAPTER_SCAN_VIDEO_SUFFIXES
