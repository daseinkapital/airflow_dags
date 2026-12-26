import importlib.util
from pathlib import Path
from unittest import TestCase

from media_helpers.config import (
    BANDCAMP_STAGING_DIR,
    CHAPTER_CACHE_DB,
    CHAPTER_STAGING_DIR,
    MUSIC_DIR,
    TV_ROOT,
    TV_SCAN_CACHE_DB,
    TV_SCAN_LOG_PATH,
    YOUTUBE_MUSIC_VIDEOS_DIR,
)
from shared_utility.config import STORAGE_ROOT

config_path = Path(__file__).parents[1] / "music_library" / "config.py"
spec = importlib.util.spec_from_file_location("music_library_config", config_path)
music_config = importlib.util.module_from_spec(spec)
spec.loader.exec_module(music_config)


class StorageConfigTests(TestCase):
    def test_all_data_paths_are_beneath_storage_root(self):
        expected_paths = {
            TV_ROOT: STORAGE_ROOT / "tv",
            BANDCAMP_STAGING_DIR: STORAGE_ROOT / "staging" / "music" / "bandcamp",
            MUSIC_DIR: STORAGE_ROOT / "music",
            CHAPTER_STAGING_DIR: STORAGE_ROOT / "staging",
            CHAPTER_CACHE_DB: STORAGE_ROOT / "media_cache.db",
            TV_SCAN_CACHE_DB: STORAGE_ROOT / "media_cache.db",
            TV_SCAN_LOG_PATH: STORAGE_ROOT / "logs" / "tv_library_scan.jsonl",
            YOUTUBE_MUSIC_VIDEOS_DIR: STORAGE_ROOT / "music_videos",
            Path(music_config.MUSIC_STAGE_DIR): STORAGE_ROOT / "staging" / "music" / "spytify",
            Path(music_config.MUSIC_PROD_DIR): STORAGE_ROOT / "music" / "spytify",
        }

        for configured_path, expected_path in expected_paths.items():
            with self.subTest(configured_path=configured_path):
                self.assertEqual(configured_path, expected_path)
