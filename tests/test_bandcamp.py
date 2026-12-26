from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import MagicMock, patch

from media_helpers.bandcamp import discover_album_dirs, merge_album_into_music, run_bandcamp_sync


class BandcampTests(TestCase):
    def setUp(self):
        self.temporary_directory = TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.staging = self.root / "staging"
        self.music = self.root / "music"
        self.cookie = self.root / "bc-cookie.txt"
        self.staging.mkdir()
        self.cookie.touch()

    def tearDown(self):
        self.temporary_directory.cleanup()

    def test_album_discovery_filters_hidden_and_internal_directories(self):
        for name in (".hidden", "downloads", "music", "Artist - Album", "Second Album"):
            (self.staging / name).mkdir()
        (self.staging / "archive.zip").touch()

        albums = discover_album_dirs(self.staging)

        self.assertEqual(
            albums,
            [str(self.staging / "Artist - Album"), str(self.staging / "Second Album")],
        )

    def test_merge_moves_nested_files_and_replaces_existing_files(self):
        album = self.staging / "Artist - Album"
        (album / "disc").mkdir(parents=True)
        (album / "track.mp3").write_bytes(b"new")
        (album / "disc" / "track.mp3").write_bytes(b"nested")
        destination = self.music / album.name
        destination.mkdir(parents=True)
        (destination / "track.mp3").write_bytes(b"old")

        result = merge_album_into_music(album, self.music)

        self.assertEqual(result, str(destination))
        self.assertEqual((destination / "track.mp3").read_bytes(), b"new")
        self.assertEqual((destination / "disc" / "track.mp3").read_bytes(), b"nested")
        self.assertFalse(album.exists())

    @patch("media_helpers.bandcamp.subprocess.Popen")
    def test_sync_streams_output_and_returns_staging_directory(self, popen):
        process = MagicMock()
        process.stdout = ["downloaded\n"]
        process.wait.return_value = 0
        popen.return_value = process

        result = run_bandcamp_sync(self.cookie, self.staging, self.music)

        self.assertEqual(result, str(self.staging))
        self.assertTrue(self.music.is_dir())
        command = popen.call_args.args[0]
        self.assertEqual(command[0], "bandcampsync")
        self.assertIn(str(self.cookie), command)

    def test_sync_requires_cookie(self):
        self.cookie.unlink()

        with self.assertRaises(FileNotFoundError):
            run_bandcamp_sync(self.cookie, self.staging, self.music)

    @patch("media_helpers.bandcamp.subprocess.Popen")
    def test_sync_failure_raises_runtime_error(self, popen):
        process = MagicMock()
        process.stdout = []
        process.wait.return_value = 3
        popen.return_value = process

        with self.assertRaisesRegex(RuntimeError, "exit code 3"):
            run_bandcamp_sync(self.cookie, self.staging, self.music)

    def test_merge_and_sync_reject_same_staging_and_music_directory(self):
        album = self.music / "Artist - Album"
        album.mkdir(parents=True)
        track = album / "track.mp3"
        track.write_text("existing-track", encoding="utf-8")

        with self.assertRaisesRegex(ValueError, "into itself"):
            merge_album_into_music(album, self.music)
        self.assertEqual(track.read_text(encoding="utf-8"), "existing-track")

        with self.assertRaisesRegex(ValueError, "different directories"):
            run_bandcamp_sync(self.cookie, self.music, self.music)
