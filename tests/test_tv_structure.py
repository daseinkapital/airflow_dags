from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from media_helpers.tv_structure import summarize_violations, validate_tv_directory


class TvStructureTests(TestCase):
    def setUp(self):
        self.temporary_directory = TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)

    def tearDown(self):
        self.temporary_directory.cleanup()

    def create_episode(self, relative_path: str) -> Path:
        path = self.root / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
        return path

    def test_valid_library_has_no_violations(self):
        self.create_episode("The Office (2005)/Season 01/The Office (2005) - S01E01 - Pilot.mkv")

        self.assertEqual(validate_tv_directory(self.root), [])

    def test_invalid_directories_and_mismatched_episode_are_reported(self):
        self.create_episode("The Office/Series 01/Parks and Recreation (2009) - S01E01.mkv")

        violations = validate_tv_directory(self.root)

        self.assertEqual(len(violations), 4)
        self.assertTrue(any("root-level directory" in violation for violation in violations))
        self.assertTrue(any("season directory" in violation for violation in violations))
        self.assertTrue(any("folder 'The Office'" in violation for violation in violations))
        self.assertTrue(any("season folder 'Series 01'" in violation for violation in violations))

    def test_episode_identity_must_match_show_directory(self):
        self.create_episode("The Office (2005)/Season 01/Parks and Recreation (2009) - S01E01.mkv")

        violations = validate_tv_directory(self.root)

        self.assertEqual(len(violations), 2)
        self.assertTrue(any("show name" in violation for violation in violations))
        self.assertTrue(any("file year" in violation for violation in violations))

    def test_episode_season_must_match_season_directory(self):
        self.create_episode("The Office (2005)/Season 01/The Office (2005) - S02E01.mkv")

        violations = validate_tv_directory(self.root)

        self.assertEqual(len(violations), 1)
        self.assertIn("S02", violations[0])
        self.assertIn("Season 01", violations[0])

    def test_missing_root_raises_file_not_found(self):
        with self.assertRaises(FileNotFoundError):
            validate_tv_directory(self.root / "missing")

    def test_non_directory_root_raises_not_a_directory(self):
        path = self.root / "file"
        path.touch()

        with self.assertRaises(NotADirectoryError):
            validate_tv_directory(path)

    def test_summary_limits_displayed_violations(self):
        summary = summarize_violations(["one", "two", "three"], limit=2)

        self.assertEqual(summary, "- one\n- two\n- ... and 1 more invalid paths")
