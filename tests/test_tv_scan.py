import json
import os
from pathlib import Path
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from media_helpers.tv_scan import (
    connect_scan_state,
    detect_audio_volume,
    inspect_video_file,
    parse_probe_metadata,
    scan_tv_library,
)


SAMPLE_PROBE = {
    "format": {"duration": "1345.6789"},
    "chapters": [{"id": 0}, {"id": 1}],
    "streams": [
        {"index": 0, "codec_type": "video", "codec_name": "h264"},
        {"index": 1, "codec_type": "audio", "codec_name": "aac", "tags": {"language": "eng"}},
        {"index": 2, "codec_type": "audio", "codec_name": "aac", "tags": {"language": "JPN"}},
        {
            "index": 3,
            "codec_type": "subtitle",
            "codec_name": "subrip",
            "tags": {"language": "eng", "title": "English"},
            "disposition": {"default": 1, "forced": 0},
        },
        {
            "index": 4,
            "codec_type": "subtitle",
            "codec_name": "ass",
            "tags": {},
            "disposition": {"default": 0, "forced": 1},
        },
    ],
}

SAMPLE_VOLUMEDETECT_STDERR = """
[Parsed_volumedetect_0 @ 0x123] n_samples: 100000
[Parsed_volumedetect_0 @ 0x123] mean_volume: -18.5 dB
[Parsed_volumedetect_0 @ 0x123] max_volume: -1.2 dB
"""


class TvScanTests(TestCase):
    def setUp(self):
        self.temp_dir = TemporaryDirectory()
        self.base = Path(self.temp_dir.name)
        self.tv_root = self.base / "tv"
        self.tv_root.mkdir()
        self.log_path = self.base / "logs" / "tv_library_scan.jsonl"
        self.cache_db = self.base / "media_cache.db"

    def tearDown(self):
        self.temp_dir.cleanup()

    def create_video(self, relative_path: str, content: bytes = b"video", mtime: float = 1_000.0) -> Path:
        path = self.tv_root / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        os.utime(path, (mtime, mtime))
        return path

    def test_parse_probe_metadata_extracts_chapters_duration_languages_and_subtitles(self):
        meta = parse_probe_metadata(SAMPLE_PROBE)

        self.assertTrue(meta["has_chapters"])
        self.assertEqual(meta["chapter_count"], 2)
        self.assertEqual(meta["duration_seconds"], 1345.679)
        self.assertTrue(meta["has_audio"])
        self.assertEqual(meta["audio_languages"], ["eng", "jpn"])
        self.assertTrue(meta["has_subtitles"])
        self.assertEqual(meta["subtitle_languages"], ["eng", "und"])
        self.assertEqual(len(meta["subtitles"]), 2)
        self.assertEqual(
            meta["subtitles"][0],
            {
                "index": 3,
                "language": "eng",
                "codec": "subrip",
                "title": "English",
                "default": True,
                "forced": False,
            },
        )
        self.assertEqual(meta["subtitles"][1]["language"], "und")
        self.assertTrue(meta["subtitles"][1]["forced"])

    @patch("media_helpers.tv_scan.subprocess.run")
    @patch("media_helpers.tv_scan.shutil.which", return_value="/usr/bin/ffmpeg")
    def test_detect_audio_volume_parses_max_and_mean_db(self, which, run):
        run.return_value = CompletedProcess([], 0, "", SAMPLE_VOLUMEDETECT_STDERR)

        max_db, mean_db = detect_audio_volume(Path("episode.mkv"))

        self.assertEqual(max_db, -1.2)
        self.assertEqual(mean_db, -18.5)
        cmd = run.call_args[0][0]
        self.assertIn("-xerror", cmd)
        self.assertIn("-map", cmd)
        self.assertIn("0:a", cmd)

    @patch("media_helpers.tv_scan.subprocess.run")
    @patch("media_helpers.tv_scan.shutil.which", return_value="/usr/bin/ffmpeg")
    def test_detect_audio_volume_uses_peak_across_all_audio_tracks(self, which, run):
        multi_track_stderr = (
            "[Parsed_volumedetect_0 @ 0x1] mean_volume: -22.0 dB\n"
            "[Parsed_volumedetect_0 @ 0x1] max_volume: -6.5 dB\n"
            "[Parsed_volumedetect_0 @ 0x2] mean_volume: -14.0 dB\n"
            "[Parsed_volumedetect_0 @ 0x2] max_volume: -0.4 dB\n"
        )
        run.return_value = CompletedProcess([], 0, "", multi_track_stderr)

        max_db, mean_db = detect_audio_volume(Path("episode.mkv"))

        self.assertEqual(max_db, -0.4)
        self.assertEqual(mean_db, -14.0)

    @patch("media_helpers.tv_scan.shutil.which", return_value=None)
    def test_detect_audio_volume_raises_when_ffmpeg_missing(self, which):
        with self.assertRaises(FileNotFoundError):
            detect_audio_volume(Path("episode.mkv"))

    @patch("media_helpers.tv_scan.subprocess.run")
    @patch("media_helpers.tv_scan.shutil.which", return_value="/usr/bin/ffmpeg")
    def test_detect_audio_volume_raises_on_ffmpeg_failure(self, which, run):
        run.return_value = CompletedProcess([], 1, "", "broken audio")

        with self.assertRaisesRegex(RuntimeError, "broken audio"):
            detect_audio_volume(Path("episode.mkv"))

    @patch("media_helpers.tv_scan.detect_audio_volume")
    @patch("media_helpers.tv_scan.probe_media")
    def test_inspect_video_file_skips_volume_when_no_audio_stream(self, probe_mock, volume_mock):
        probe_mock.return_value = {
            "format": {"duration": "60.0"},
            "chapters": [],
            "streams": [{"index": 0, "codec_type": "video", "codec_name": "h264"}],
        }
        ep = self.create_video("BadShow/Season 1/bad_episode.mkv")

        record = inspect_video_file(ep, self.tv_root)

        volume_mock.assert_not_called()
        self.assertIsNone(record["max_volume_db"])
        self.assertFalse(record["has_chapters"])
        self.assertFalse(record["has_subtitles"])
        self.assertEqual(record["audio_languages"], [])
        self.assertFalse(record["structure_valid"])
        self.assertGreater(len(record["structure_violations"]), 0)

    @patch("media_helpers.tv_scan.detect_audio_volume", return_value=(-1.2, -18.5))
    @patch("media_helpers.tv_scan.probe_media", return_value=SAMPLE_PROBE)
    def test_scan_logs_jsonl_skips_unchanged_and_rescans_modified(self, probe_mock, volume_mock):
        ep = self.create_video(
            "The Office (2005)/Season 01/The Office (2005) - S01E01 - Pilot.mkv",
            content=b"original",
            mtime=1_000.0,
        )
        unstable = self.create_video(
            "The Office (2005)/Season 01/The Office (2005) - S01E02 - Diversity Day.mkv",
            content=b"writing",
            mtime=1_980.0,
        )

        first = scan_tv_library(
            tv_root=self.tv_root,
            log_path=self.log_path,
            cache_db=self.cache_db,
            stability_seconds=60,
            current_time=2_000.0,
        )
        self.assertEqual(first["scanned"], 1)
        self.assertEqual(first["skipped_unchanged"], 0)
        self.assertEqual(first["skipped_unstable"], 1)
        self.assertEqual(first["structure_invalid"], 0)
        self.assertEqual(first["error"], 0)

        lines = [json.loads(line) for line in self.log_path.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]["event"], "tv_file_check")
        self.assertEqual(lines[0]["show"], "The Office (2005)")
        self.assertEqual(lines[0]["season"], "Season 01")
        self.assertTrue(lines[0]["structure_valid"])
        self.assertEqual(lines[0]["max_volume_db"], -1.2)
        self.assertEqual(lines[0]["audio_languages"], ["eng", "jpn"])
        self.assertEqual(lines[0]["subtitle_languages"], ["eng", "und"])

        # Second run with unchanged ep and now-stable second episode
        second = scan_tv_library(
            tv_root=self.tv_root,
            log_path=self.log_path,
            cache_db=self.cache_db,
            stability_seconds=60,
            current_time=2_100.0,
        )
        self.assertEqual(second["scanned"], 1)
        self.assertEqual(second["skipped_unchanged"], 1)
        self.assertEqual(second["skipped_unstable"], 0)

        # Modify first episode and delete second -> rescan first, prune second
        ep.write_bytes(b"updated-bytes")
        os.utime(ep, (2_200.0, 2_200.0))
        unstable.unlink()

        third = scan_tv_library(
            tv_root=self.tv_root,
            log_path=self.log_path,
            cache_db=self.cache_db,
            stability_seconds=60,
            current_time=2_300.0,
        )
        self.assertEqual(third["scanned"], 1)
        self.assertEqual(third["skipped_unchanged"], 0)
        self.assertEqual(third["pruned"], 1)

        conn = connect_scan_state(self.cache_db)
        try:
            rows = conn.execute("SELECT relative_path FROM tv_library_scan_state").fetchall()
        finally:
            conn.close()
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0][0].endswith("S01E01 - Pilot.mkv"))

        # force_rescan re-checks unchanged file
        fourth = scan_tv_library(
            tv_root=self.tv_root,
            log_path=self.log_path,
            cache_db=self.cache_db,
            stability_seconds=60,
            force_rescan=True,
            current_time=2_400.0,
        )
        self.assertEqual(fourth["scanned"], 1)
        self.assertEqual(fourth["skipped_unchanged"], 0)

    @patch("media_helpers.tv_scan.detect_audio_volume", return_value=(-2.0, -16.0))
    @patch("media_helpers.tv_scan.probe_media")
    def test_scan_logs_errors_and_raises_after_processing_other_files(self, probe_mock, volume_mock):
        self.create_video("The Office (2005)/Season 01/The Office (2005) - S01E01.mkv", mtime=1_000.0)
        self.create_video("The Office (2005)/Season 01/The Office (2005) - S01E02.mkv", mtime=1_000.0)

        def side_effect(path: Path):
            if "S01E01" in path.name:
                raise RuntimeError("corrupt file")
            return SAMPLE_PROBE

        probe_mock.side_effect = side_effect

        with self.assertRaisesRegex(RuntimeError, "1 file error"):
            scan_tv_library(
                tv_root=self.tv_root,
                log_path=self.log_path,
                cache_db=self.cache_db,
                stability_seconds=60,
                max_parallel=1,
                current_time=2_000.0,
            )

        records = [json.loads(line) for line in self.log_path.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(records), 2)
        statuses = {rec["relative_path"].split("/")[-1]: rec["status"] for rec in records}
        self.assertEqual(statuses["The Office (2005) - S01E01.mkv"], "error")
        self.assertEqual(statuses["The Office (2005) - S01E02.mkv"], "ok")

        # Only the successful file is cached; errored file will retry next run
        conn = connect_scan_state(self.cache_db)
        try:
            rows = conn.execute("SELECT relative_path FROM tv_library_scan_state").fetchall()
        finally:
            conn.close()
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0][0].endswith("S01E02.mkv"))

    @patch("media_helpers.tv_scan.detect_audio_volume", return_value=(-1.2, -18.5))
    @patch("media_helpers.tv_scan.probe_media", return_value=SAMPLE_PROBE)
    def test_scan_state_is_isolated_per_tv_root(self, probe_mock, volume_mock):
        other_root = self.base / "tv_other"
        other_root.mkdir()
        rel = "The Office (2005)/Season 01/The Office (2005) - S01E01.mkv"
        self.create_video(rel, content=b"same", mtime=1_000.0)
        other_ep = other_root / rel
        other_ep.parent.mkdir(parents=True, exist_ok=True)
        other_ep.write_bytes(b"same")
        os.utime(other_ep, (1_000.0, 1_000.0))

        first = scan_tv_library(
            tv_root=self.tv_root,
            log_path=self.log_path,
            cache_db=self.cache_db,
            stability_seconds=60,
            current_time=2_000.0,
        )
        second = scan_tv_library(
            tv_root=other_root,
            log_path=self.log_path,
            cache_db=self.cache_db,
            stability_seconds=60,
            current_time=2_000.0,
        )
        self.assertEqual(first["scanned"], 1)
        self.assertEqual(second["scanned"], 1)
        self.assertEqual(second["pruned"], 0)
        self.assertEqual(second["skipped_unchanged"], 0)

        # Original root's cache was not pruned by scanning other_root
        third = scan_tv_library(
            tv_root=self.tv_root,
            log_path=self.log_path,
            cache_db=self.cache_db,
            stability_seconds=60,
            current_time=2_000.0,
        )
        self.assertEqual(third["scanned"], 0)
        self.assertEqual(third["skipped_unchanged"], 1)

    @patch("media_helpers.tv_scan.detect_audio_volume", return_value=(-1.2, -18.5))
    @patch("media_helpers.tv_scan.probe_media", return_value=SAMPLE_PROBE)
    def test_unreadable_directory_raises_without_pruning_cache(self, probe_mock, volume_mock):
        self.create_video("The Office (2005)/Season 01/The Office (2005) - S01E01.mkv", mtime=1_000.0)
        scan_tv_library(
            tv_root=self.tv_root,
            log_path=self.log_path,
            cache_db=self.cache_db,
            stability_seconds=60,
            current_time=2_000.0,
        )

        def fake_walk(path, onerror=None):
            if onerror is not None:
                onerror(PermissionError("permission denied"))
            return iter([])

        with patch("media_helpers.tv_scan.os.walk", side_effect=fake_walk):
            with self.assertRaises(PermissionError):
                scan_tv_library(
                    tv_root=self.tv_root,
                    log_path=self.log_path,
                    cache_db=self.cache_db,
                    stability_seconds=60,
                    current_time=2_100.0,
                )

        conn = connect_scan_state(self.cache_db)
        try:
            rows = conn.execute("SELECT relative_path FROM tv_library_scan_state").fetchall()
        finally:
            conn.close()
        self.assertEqual(len(rows), 1)

    @patch("media_helpers.tv_scan.detect_audio_volume", return_value=(-1.2, -18.5))
    @patch("media_helpers.tv_scan.probe_media")
    def test_failed_force_rescan_evicts_cached_entry_for_next_retry(self, probe_mock, volume_mock):
        probe_mock.return_value = SAMPLE_PROBE
        self.create_video("The Office (2005)/Season 01/The Office (2005) - S01E01.mkv", mtime=1_000.0)

        scan_tv_library(
            tv_root=self.tv_root,
            log_path=self.log_path,
            cache_db=self.cache_db,
            stability_seconds=60,
            current_time=2_000.0,
        )

        # Force rescan fails on unchanged file -> must evict cached success
        probe_mock.side_effect = RuntimeError("transient read error")
        with self.assertRaisesRegex(RuntimeError, "1 file error"):
            scan_tv_library(
                tv_root=self.tv_root,
                log_path=self.log_path,
                cache_db=self.cache_db,
                stability_seconds=60,
                force_rescan=True,
                current_time=2_100.0,
            )

        # Next regular scan must retry the file rather than skipping it
        probe_mock.side_effect = None
        probe_mock.return_value = SAMPLE_PROBE
        retry = scan_tv_library(
            tv_root=self.tv_root,
            log_path=self.log_path,
            cache_db=self.cache_db,
            stability_seconds=60,
            force_rescan=False,
            current_time=2_200.0,
        )
        self.assertEqual(retry["scanned"], 1)
        self.assertEqual(retry["skipped_unchanged"], 0)
