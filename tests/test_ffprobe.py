import json
from pathlib import Path
from subprocess import CompletedProcess
from unittest import TestCase
from unittest.mock import patch

from media_helpers.ffprobe import has_chapters, probe_media, run_ffprobe


class FfprobeTests(TestCase):
    @patch("media_helpers.ffprobe.shutil.which", return_value=None)
    def test_missing_executable_raises_file_not_found(self, which):
        with self.assertRaises(FileNotFoundError):
            run_ffprobe(Path("episode.mkv"), "-show_chapters")

    @patch("media_helpers.ffprobe.subprocess.run")
    @patch("media_helpers.ffprobe.shutil.which", return_value="/usr/bin/ffprobe")
    def test_unsuccessful_probe_raises_runtime_error(self, which, run):
        run.return_value = CompletedProcess([], 1, "", "bad media")

        with self.assertRaisesRegex(RuntimeError, "bad media"):
            run_ffprobe(Path("episode.mkv"), "-show_chapters")

    @patch("media_helpers.ffprobe.subprocess.run")
    @patch("media_helpers.ffprobe.shutil.which", return_value="/usr/bin/ffprobe")
    def test_invalid_json_raises_runtime_error(self, which, run):
        run.return_value = CompletedProcess([], 0, "not-json", "")

        with self.assertRaisesRegex(RuntimeError, "invalid JSON"):
            run_ffprobe(Path("episode.mkv"), "-show_chapters")

    @patch("media_helpers.ffprobe.subprocess.run")
    @patch("media_helpers.ffprobe.shutil.which", return_value="/usr/bin/ffprobe")
    def test_empty_output_is_an_empty_payload(self, which, run):
        run.return_value = CompletedProcess([], 0, "", "")

        self.assertEqual(run_ffprobe(Path("episode.mkv"), "-show_chapters"), {})

    @patch("media_helpers.ffprobe.run_ffprobe")
    def test_has_chapters_reads_chapter_collection(self, run_ffprobe_mock):
        run_ffprobe_mock.return_value = {"chapters": [{"id": 1}]}

        self.assertTrue(has_chapters(Path("episode.mkv")))

        run_ffprobe_mock.return_value = json.loads('{"chapters": []}')
        self.assertFalse(has_chapters(Path("episode.mkv")))

    @patch("media_helpers.ffprobe.run_ffprobe", return_value={"format": {}, "streams": [], "chapters": []})
    def test_probe_media_requests_format_streams_and_chapters(self, run_ffprobe_mock):
        result = probe_media(Path("episode.mkv"))

        run_ffprobe_mock.assert_called_once_with(
            Path("episode.mkv"),
            "-show_format",
            "-show_streams",
            "-show_chapters",
        )
        self.assertEqual(result, {"format": {}, "streams": [], "chapters": []})
