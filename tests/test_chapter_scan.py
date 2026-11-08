import os
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from media_helpers.chapter_scan import (
    connect_cache,
    ensure_cache_table,
    find_pending_files,
    process_single_file,
    upsert_cache_result,
)


class ChapterScanTests(TestCase):
    def setUp(self):
        self.temporary_directory = TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.staging = self.root / "staging"
        self.staging.mkdir()
        self.database = self.root / "cache.db"
        self.connection = connect_cache(self.database)
        ensure_cache_table(self.connection)

    def tearDown(self):
        self.connection.close()
        self.temporary_directory.cleanup()

    def create_file(self, name: str, content: bytes = b"video") -> Path:
        path = self.staging / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path

    def test_pending_files_filter_extensions_and_unstable_files(self):
        stable = self.create_file("stable.mkv")
        unstable = self.create_file("unstable.mp4")
        self.create_file("notes.txt")
        stable_mtime = stable.stat().st_mtime
        unstable_mtime = stable_mtime + 100
        os.utime(unstable, (unstable_mtime, unstable_mtime))

        pending = find_pending_files(
            self.staging,
            self.connection,
            media_type="tv",
            video_suffixes={".mkv", ".mp4"},
            stability_seconds=60,
            current_time=stable_mtime + 120,
        )

        self.assertEqual(pending, [str(stable.resolve())])

    def test_unchanged_cached_file_is_skipped_and_changed_file_is_selected(self):
        episode = self.create_file("episode.mkv")
        stat = episode.stat()
        upsert_cache_result(
            self.connection,
            media_type="tv",
            file_id=episode.name,
            source_path=str(episode.resolve()),
            file_size=stat.st_size,
            mtime=stat.st_mtime,
            has_chapters=True,
        )

        pending = find_pending_files(
            self.staging,
            self.connection,
            media_type="tv",
            video_suffixes={".mkv"},
            stability_seconds=60,
            current_time=stat.st_mtime + 120,
        )
        self.assertEqual(pending, [])

        episode.write_bytes(b"changed")
        changed_stat = episode.stat()
        pending = find_pending_files(
            self.staging,
            self.connection,
            media_type="tv",
            video_suffixes={".mkv"},
            stability_seconds=60,
            current_time=changed_stat.st_mtime + 120,
        )
        self.assertEqual(pending, [str(episode.resolve())])

    def test_upsert_replaces_cached_state(self):
        episode = self.create_file("episode.mkv")

        upsert_cache_result(self.connection, "tv", episode.name, str(episode), 5, 10.0, False)
        upsert_cache_result(self.connection, "tv", episode.name, str(episode), 7, 20.0, True)

        row = self.connection.execute(
            "SELECT file_size, mtime, has_chapters FROM media_metadata_cache WHERE media_type = ? AND id = ?",
            ("tv", episode.name),
        ).fetchone()
        self.assertEqual(row, (7, 20.0, 1))

    @patch("media_helpers.chapter_scan.has_chapters", return_value=True)
    def test_process_single_file_returns_cache_identity(self, has_chapters_mock):
        media_type, file_id, contains_chapters = process_single_file("folder/episode.mkv", "tv")

        self.assertEqual((media_type, file_id, contains_chapters), ("tv", "episode.mkv", True))

    def test_cache_schema_uses_media_type_and_id_as_primary_key(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.connection.execute(
                """
                INSERT INTO media_metadata_cache
                    (media_type, id, path, file_size, mtime, has_chapters)
                VALUES
                    ('tv', 'episode.mkv', '/first', 1, 1, 0),
                    ('tv', 'episode.mkv', '/second', 1, 1, 0)
                """
            )
