from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import MagicMock, patch

from media_helpers.config import YOUTUBE_ARCHIVE_FILENAME, YOUTUBE_DEFAULT_FORMAT
from media_helpers.youtube_playlist import (
    append_playlist_watermark_ids,
    discover_disk_video_ids,
    download_playlist_videos,
    extract_video_id_from_filename,
    find_new_playlist_videos,
    plan_playlist_downloads,
    read_playlist_watermark_ids,
    scan_playlist_updates,
    sync_archive_from_folder,
)


def _jsonl_lines(entries: list[dict]) -> list[str]:
    return [json.dumps(entry) + "\n" for entry in entries]


class YoutubePlaylistTests(TestCase):
    def setUp(self):
        self.temporary_directory = TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.output_dir = self.root / "music_videos"
        self.output_dir.mkdir()
        self.archive_path = self.output_dir / YOUTUBE_ARCHIVE_FILENAME

    def tearDown(self):
        self.temporary_directory.cleanup()

    def test_extract_video_id_from_filename_matches_trailing_ytdlp_id(self):
        self.assertEqual(
            extract_video_id_from_filename("Artist - Track [dQw4w9WgXcQ].mp4"),
            "dQw4w9WgXcQ",
        )
        self.assertEqual(
            extract_video_id_from_filename(
                "Artist - Track [Official HD] [abc_123-XYZ].mkv"
            ),
            "abc_123-XYZ",
        )
        self.assertIsNone(extract_video_id_from_filename("Clean Title.mp4"))
        self.assertIsNone(
            extract_video_id_from_filename("Notes [dQw4w9WgXcQ].txt")
        )

    def test_discover_disk_video_ids_handles_missing_and_non_directory(self):
        missing = self.root / "does_not_exist"
        self.assertEqual(discover_disk_video_ids(missing), set())

        not_a_dir = self.root / "file.mp4"
        not_a_dir.touch()
        with self.assertRaises(NotADirectoryError):
            discover_disk_video_ids(not_a_dir)

    def test_sync_archive_seeds_disk_ids_and_preserves_existing_entries(self):
        (self.output_dir / "Song A [aaaaaaaaaaa].mp4").touch()
        (self.output_dir / "Song B [bbbbbbbbbbb].webm").touch()
        (self.output_dir / "Clean Song.mp4").touch()
        (self.output_dir / ".hidden [ccccccccccc].mp4").touch()
        self.archive_path.write_text("youtube ddddddddddd", encoding="utf-8")

        known_ids = sync_archive_from_folder(self.output_dir, self.archive_path)

        self.assertEqual(
            known_ids,
            {"aaaaaaaaaaa", "bbbbbbbbbbb", "ddddddddddd"},
        )
        lines = self.archive_path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(
            lines,
            [
                "youtube ddddddddddd",
                "youtube aaaaaaaaaaa",
                "youtube bbbbbbbbbbb",
            ],
        )

    def test_sync_archive_dry_run_does_not_write_file(self):
        (self.output_dir / "Song A [aaaaaaaaaaa].mp4").touch()

        known_ids = sync_archive_from_folder(
            self.output_dir,
            self.archive_path,
            dry_run=True,
        )

        self.assertEqual(known_ids, {"aaaaaaaaaaa"})
        self.assertFalse(self.archive_path.exists())

    @patch("media_helpers.youtube_playlist.subprocess.Popen")
    def test_find_new_playlist_videos_stops_at_first_known_id(self, popen):
        consumed = []

        def stream():
            entries = [
                {"id": "new00000002", "title": "Newest Video"},
                {"id": "priv0000001", "title": "[Private video]"},
                {"id": "new00000001", "title": "Second Newest"},
                {"id": "known000001", "title": "Already Downloaded"},
                {"id": "older000001", "title": "Should Never Be Read"},
            ]
            for line in _jsonl_lines(entries):
                consumed.append(line)
                yield line

        process = MagicMock()
        process.stdout = MagicMock()
        process.stdout.__iter__.side_effect = lambda: stream()
        process.stderr = MagicMock()
        process.wait.return_value = -15
        popen.return_value = process

        new_videos = find_new_playlist_videos(
            "https://www.youtube.com/playlist?list=PLtest",
            {"known000001"},
        )

        self.assertEqual(
            new_videos,
            [
                {
                    "id": "new00000001",
                    "title": "Second Newest",
                    "url": "https://www.youtube.com/watch?v=new00000001",
                },
                {
                    "id": "new00000002",
                    "title": "Newest Video",
                    "url": "https://www.youtube.com/watch?v=new00000002",
                },
            ],
        )
        self.assertEqual(len(consumed), 4)
        process.terminate.assert_called_once()
        command = popen.call_args.args[0]
        self.assertIn("--flat-playlist", command)
        self.assertIn("--playlist-reverse", command)

    @patch("media_helpers.youtube_playlist.subprocess.Popen")
    def test_find_new_playlist_videos_returns_empty_when_up_to_date(self, popen):
        process = MagicMock()
        process.stdout = MagicMock()
        process.stdout.__iter__.return_value = iter(
            _jsonl_lines(
                [
                    {"id": "known000001", "title": "Latest Already On Disk"},
                    {"id": "older000001", "title": "Older"},
                ]
            )
        )
        process.stderr = MagicMock()
        process.wait.return_value = 0
        popen.return_value = process

        new_videos = find_new_playlist_videos(
            "https://www.youtube.com/playlist?list=PLtest",
            {"known000001"},
        )

        self.assertEqual(new_videos, [])
        process.terminate.assert_called_once()

    @patch("media_helpers.youtube_playlist.subprocess.Popen")
    def test_find_new_playlist_videos_raises_on_ytdlp_error(self, popen):
        process = MagicMock()
        process.stdout = MagicMock()
        process.stdout.__iter__.return_value = iter([])
        process.stderr = MagicMock()
        process.stderr.read.return_value = "ERROR: Unable to download webpage"
        process.wait.return_value = 1
        popen.return_value = process

        with self.assertRaisesRegex(RuntimeError, "Unable to download webpage"):
            find_new_playlist_videos(
                "https://www.youtube.com/playlist?list=PLbad",
                set(),
            )

    @patch("media_helpers.youtube_playlist.scan_playlist_updates")
    def test_plan_playlist_downloads_skips_up_to_date_and_resolves_relative_dir(
        self,
        mock_scan,
    ):
        mock_scan.side_effect = [
            ([], ["known000001"]),
            (
                [
                    {
                        "id": "new00000001",
                        "title": "New Video",
                        "url": "https://www.youtube.com/watch?v=new00000001",
                    }
                ],
                ["new00000001"],
            ),
        ]

        plans = plan_playlist_downloads(
            {
                "https://www.youtube.com/playlist?list=PL1": str(self.output_dir),
                "https://www.youtube.com/playlist?list=PL2": "custom_videos",
            },
            storage_root=self.root,
        )

        self.assertEqual(len(plans), 1)
        self.assertEqual(plans[0]["name"], "custom_videos")
        self.assertEqual(plans[0]["output_dir"], str(self.root / "custom_videos"))
        self.assertEqual(
            plans[0]["archive_path"],
            str(self.root / "custom_videos" / YOUTUBE_ARCHIVE_FILENAME),
        )
        self.assertEqual(
            read_playlist_watermark_ids(
                self.output_dir,
                "https://www.youtube.com/playlist?list=PL1",
            ),
            {"known000001"},
        )

    @patch("media_helpers.youtube_playlist.subprocess.Popen")
    def test_shared_folder_playlist_does_not_stop_on_other_playlists_video(
        self,
        popen,
    ):
        playlist_b = "https://www.youtube.com/playlist?list=PLsharedB"
        append_playlist_watermark_ids(
            self.output_dir,
            playlist_b,
            ["b_older0001", "b_old000001"],
        )
        self.archive_path.write_text(
            "youtube a_vid000001\nyoutube b_old000001\n",
            encoding="utf-8",
        )

        consumed = []

        def stream():
            entries = [
                {"id": "a_vid000001", "title": "Already From Playlist A"},
                {"id": "b_new000001", "title": "New Video In Playlist B"},
                {"id": "b_old000001", "title": "Playlist B Watermark"},
                {"id": "b_ancient01", "title": "Should Never Be Read"},
            ]
            for line in _jsonl_lines(entries):
                consumed.append(line)
                yield line

        process = MagicMock()
        process.stdout = MagicMock()
        process.stdout.__iter__.side_effect = lambda: stream()
        process.stderr = MagicMock()
        process.wait.return_value = -15
        popen.return_value = process

        plans = plan_playlist_downloads(
            {playlist_b: str(self.output_dir)},
            storage_root=self.root,
        )

        self.assertEqual(len(plans), 1)
        self.assertEqual(len(plans[0]["playlists"]), 1)
        self.assertEqual(
            [v["id"] for v in plans[0]["playlists"][0]["new_videos"]],
            ["b_new000001"],
        )
        self.assertEqual(
            plans[0]["playlists"][0]["observed_video_ids"],
            ["b_new000001", "a_vid000001"],
        )
        self.assertEqual(len(consumed), 3)
        # Watermark must not advance until download_playlist_videos succeeds.
        self.assertEqual(
            read_playlist_watermark_ids(self.output_dir, playlist_b),
            {"b_older0001", "b_old000001"},
        )

    @patch("media_helpers.youtube_playlist.subprocess.Popen")
    @patch("media_helpers.youtube_playlist.scan_playlist_updates")
    def test_shared_folder_playlists_grouped_into_single_plan_and_deduplicated(
        self,
        mock_scan,
        popen,
    ):
        playlist_a = "https://www.youtube.com/playlist?list=PLsharedA"
        playlist_b = "https://www.youtube.com/playlist?list=PLsharedB"
        shared_video = {
            "id": "shared00001",
            "title": "Shared Video",
            "url": "https://www.youtube.com/watch?v=shared00001",
        }
        mock_scan.side_effect = [
            ([shared_video], ["shared00001"]),
            ([shared_video], ["shared00001"]),
        ]

        plans = plan_playlist_downloads(
            {
                playlist_a: str(self.output_dir),
                playlist_b: str(self.output_dir),
            },
            storage_root=self.root,
        )

        self.assertEqual(len(plans), 1)
        self.assertEqual(len(plans[0]["playlists"]), 2)

        def fake_popen(command, **_kwargs):
            output_arg = command[command.index("-o") + 1]
            staging_dir = Path(output_arg).parent
            (staging_dir / "Shared Video.mp4").write_bytes(b"shared")
            process = MagicMock()
            process.stdout = MagicMock()
            process.stdout.__iter__.return_value = iter([])
            process.wait.return_value = 0
            return process

        popen.side_effect = fake_popen

        result = download_playlist_videos(plans[0], storage_root=self.root)

        self.assertEqual(popen.call_count, 1)
        self.assertEqual(result["downloaded_count"], 1)
        self.assertEqual(result["video_ids"], ["shared00001"])
        self.assertEqual(
            read_playlist_watermark_ids(self.output_dir, playlist_a),
            {"shared00001"},
        )
        self.assertEqual(
            read_playlist_watermark_ids(self.output_dir, playlist_b),
            {"shared00001"},
        )

    @patch("media_helpers.youtube_playlist.subprocess.Popen")
    def test_deleted_latest_watermark_still_stops_at_earlier_seen_video(
        self,
        popen,
    ):
        playlist = "https://www.youtube.com/playlist?list=PLdel"
        append_playlist_watermark_ids(
            self.output_dir,
            playlist,
            ["older_seen1", "deleted_tip"],
        )

        consumed = []

        def stream():
            entries = [
                {"id": "brand_new01", "title": "Brand New"},
                {"id": "older_seen1", "title": "Earlier Seen Video"},
                {"id": "ancient0001", "title": "Should Never Be Read"},
            ]
            for line in _jsonl_lines(entries):
                consumed.append(line)
                yield line

        process = MagicMock()
        process.stdout = MagicMock()
        process.stdout.__iter__.side_effect = lambda: stream()
        process.stderr = MagicMock()
        process.wait.return_value = -15
        popen.return_value = process

        new_videos, observed = scan_playlist_updates(
            playlist,
            {"older_seen1", "deleted_tip"},
            watermark_ids=read_playlist_watermark_ids(self.output_dir, playlist),
        )

        self.assertEqual([v["id"] for v in new_videos], ["brand_new01"])
        self.assertEqual(observed, ["brand_new01"])
        self.assertEqual(len(consumed), 2)

    @patch("media_helpers.youtube_playlist.scan_playlist_updates")
    def test_plan_playlist_downloads_dry_run_returns_empty_plans(self, mock_scan):
        mock_scan.return_value = (
            [
                {
                    "id": "new00000001",
                    "title": "New Video",
                    "url": "https://www.youtube.com/watch?v=new00000001",
                }
            ],
            ["new00000001"],
        )

        plans = plan_playlist_downloads(
            {"https://www.youtube.com/playlist?list=PL1": str(self.output_dir)},
            dry_run=True,
            storage_root=self.root,
        )

        self.assertEqual(plans, [])

    def test_plan_playlist_downloads_rejects_empty_url_or_folder(self):
        with self.assertRaises(ValueError):
            plan_playlist_downloads({"": "music_videos"}, storage_root=self.root)
        with self.assertRaises(ValueError):
            plan_playlist_downloads(
                {"https://www.youtube.com/playlist?list=PL1": ""},
                storage_root=self.root,
            )

    def test_plan_playlist_downloads_rejects_folders_outside_storage_root(self):
        for bad_folder in ("../outside", "/etc/cron.d"):
            with self.subTest(bad_folder=bad_folder):
                with self.assertRaises(ValueError):
                    plan_playlist_downloads(
                        {"https://www.youtube.com/playlist?list=PL1": bad_folder},
                        storage_root=self.root,
                    )

    def test_find_new_playlist_videos_rejects_options_and_non_youtube_hosts(self):
        for bad_url in (
            "--exec=touch /tmp/pwned",
            "-f best",
            "http://169.254.169.254/latest/meta-data/",
            "https://evil.example/playlist?list=PL1",
            "file:///etc/passwd",
        ):
            with self.subTest(bad_url=bad_url):
                with self.assertRaises(ValueError):
                    find_new_playlist_videos(bad_url, set())

    @patch("media_helpers.youtube_playlist.subprocess.Popen")
    def test_download_playlist_videos_uses_mp4_archive_and_clean_filename(
        self,
        popen,
    ):
        def fake_popen(command, **_kwargs):
            output_arg = command[command.index("-o") + 1]
            staging_dir = Path(output_arg).parent
            (staging_dir / "New Video.mp4").write_bytes(b"video-data")
            process = MagicMock()
            process.stdout = MagicMock()
            process.stdout.__iter__.return_value = iter(["[download] 100%\n"])
            process.wait.return_value = 0
            return process

        popen.side_effect = fake_popen

        plan = {
            "name": "music_videos",
            "playlist_url": "https://www.youtube.com/playlist?list=PL1",
            "output_dir": str(self.output_dir),
            "archive_path": str(self.archive_path),
            "new_videos": [
                {
                    "id": "new00000001",
                    "title": "New Video",
                    "url": "https://www.youtube.com/watch?v=new00000001",
                }
            ],
        }

        result = download_playlist_videos(plan, storage_root=self.root)

        self.assertEqual(result["downloaded_count"], 1)
        self.assertEqual(result["video_ids"], ["new00000001"])
        self.assertEqual(
            (self.output_dir / "New Video.mp4").read_bytes(),
            b"video-data",
        )
        self.assertEqual(
            self.archive_path.read_text(encoding="utf-8").splitlines(),
            ["youtube new00000001"],
        )
        command = popen.call_args.args[0]
        self.assertEqual(command[0], "yt-dlp")
        self.assertNotIn("--download-archive", command)
        self.assertIn(YOUTUBE_DEFAULT_FORMAT, command)
        self.assertIn("--merge-output-format", command)
        self.assertIn("--remux-video", command)
        self.assertIn("mp4", command)
        self.assertIn("--no-playlist", command)
        output_arg = command[command.index("-o") + 1]
        self.assertTrue(output_arg.endswith("/%(title)s.%(ext)s"))
        self.assertNotIn("%(id)s", output_arg)
        self.assertEqual(command[-1], "https://www.youtube.com/watch?v=new00000001")

    @patch("media_helpers.youtube_playlist.shutil.move", side_effect=OSError("disk full"))
    @patch("media_helpers.youtube_playlist.subprocess.Popen")
    def test_download_playlist_videos_does_not_archive_when_move_fails(
        self,
        popen,
        _mock_move,
    ):
        def fake_popen(command, **_kwargs):
            output_arg = command[command.index("-o") + 1]
            staging_dir = Path(output_arg).parent
            (staging_dir / "New Video.mp4").write_bytes(b"video-data")
            process = MagicMock()
            process.stdout = MagicMock()
            process.stdout.__iter__.return_value = iter([])
            process.wait.return_value = 0
            return process

        popen.side_effect = fake_popen

        plan = {
            "name": "music_videos",
            "output_dir": str(self.output_dir),
            "new_videos": [
                {
                    "id": "fail0000001",
                    "title": "New Video",
                    "url": "https://www.youtube.com/watch?v=fail0000001",
                }
            ],
        }

        with self.assertRaisesRegex(RuntimeError, "disk full"):
            download_playlist_videos(plan, storage_root=self.root)

        self.assertFalse(self.archive_path.exists())

    @patch("media_helpers.youtube_playlist.subprocess.Popen")
    def test_download_failure_in_one_playlist_does_not_block_sibling_playlist(
        self,
        popen,
    ):
        playlist_a = "https://www.youtube.com/playlist?list=PLfailA"
        playlist_b = "https://www.youtube.com/playlist?list=PLokB"

        def fake_popen(command, **_kwargs):
            url = command[-1]
            output_arg = command[command.index("-o") + 1]
            staging_dir = Path(output_arg).parent
            process = MagicMock()
            process.stdout = MagicMock()
            process.stdout.__iter__.return_value = iter([])
            if url.endswith("fail0000001"):
                process.wait.return_value = 1
            else:
                (staging_dir / "Good Video.mp4").write_bytes(b"ok")
                process.wait.return_value = 0
            return process

        popen.side_effect = fake_popen

        plan = {
            "name": "music_videos",
            "output_dir": str(self.output_dir),
            "playlists": [
                {
                    "playlist_url": playlist_a,
                    "observed_video_ids": ["fail0000001"],
                    "new_videos": [
                        {
                            "id": "fail0000001",
                            "title": "Bad Video",
                            "url": "https://www.youtube.com/watch?v=fail0000001",
                        }
                    ],
                },
                {
                    "playlist_url": playlist_b,
                    "observed_video_ids": ["good0000001"],
                    "new_videos": [
                        {
                            "id": "good0000001",
                            "title": "Good Video",
                            "url": "https://www.youtube.com/watch?v=good0000001",
                        }
                    ],
                },
            ],
        }

        with self.assertRaisesRegex(RuntimeError, "1 error"):
            download_playlist_videos(plan, storage_root=self.root)

        self.assertEqual(
            (self.output_dir / "Good Video.mp4").read_bytes(),
            b"ok",
        )
        self.assertEqual(
            read_playlist_watermark_ids(self.output_dir, playlist_a),
            set(),
        )
        self.assertEqual(
            read_playlist_watermark_ids(self.output_dir, playlist_b),
            {"good0000001"},
        )

    @patch("media_helpers.youtube_playlist.subprocess.Popen")
    def test_download_playlist_videos_disambiguates_same_title_collisions(
        self,
        popen,
    ):
        (self.output_dir / "Duplicate Title.mp4").write_bytes(b"existing")
        payloads = iter([b"second", b"third"])

        def fake_popen(command, **_kwargs):
            output_arg = command[command.index("-o") + 1]
            staging_dir = Path(output_arg).parent
            (staging_dir / "Duplicate Title.mp4").write_bytes(next(payloads))
            process = MagicMock()
            process.stdout = MagicMock()
            process.stdout.__iter__.return_value = iter([])
            process.wait.return_value = 0
            return process

        popen.side_effect = fake_popen

        plan = {
            "name": "music_videos",
            "output_dir": str(self.output_dir),
            "new_videos": [
                {
                    "id": "dup00000001",
                    "title": "Duplicate Title",
                    "url": "https://www.youtube.com/watch?v=dup00000001",
                },
                {
                    "id": "dup00000002",
                    "title": "Duplicate Title",
                    "url": "https://www.youtube.com/watch?v=dup00000002",
                },
            ],
        }

        result = download_playlist_videos(plan, storage_root=self.root)

        self.assertEqual(result["downloaded_count"], 2)
        self.assertEqual(
            (self.output_dir / "Duplicate Title.mp4").read_bytes(),
            b"existing",
        )
        self.assertEqual(
            (self.output_dir / "Duplicate Title (2).mp4").read_bytes(),
            b"second",
        )
        self.assertEqual(
            (self.output_dir / "Duplicate Title (3).mp4").read_bytes(),
            b"third",
        )

    @patch("media_helpers.youtube_playlist.subprocess.Popen")
    def test_download_playlist_videos_raises_on_failure(self, popen):
        process = MagicMock()
        process.stdout = MagicMock()
        process.stdout.__iter__.return_value = iter([])
        process.wait.return_value = 2
        popen.return_value = process

        plan = {
            "name": "music_videos",
            "output_dir": str(self.output_dir),
            "archive_path": str(self.archive_path),
            "new_videos": [
                {
                    "id": "new00000001",
                    "title": "New Video",
                    "url": "https://www.youtube.com/watch?v=new00000001",
                }
            ],
        }

        with self.assertRaisesRegex(RuntimeError, "exit code 2"):
            download_playlist_videos(plan, storage_root=self.root)
