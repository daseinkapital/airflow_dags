import ast
import importlib
import sys
import types
from pathlib import Path
from unittest import TestCase, skipUnless
from unittest.mock import MagicMock, patch

try:
    import prefect
    from prefect.testing.utilities import prefect_test_harness

    HAS_PREFECT = True
except ModuleNotFoundError:
    HAS_PREFECT = False

REPO_ROOT = Path(__file__).parents[1]

FLOW_ENTRYPOINTS = {
    "media_compliance_check.py": "tv_library_structure_check",
    "music_library_promotion.py": "validate_music_library",
    "process_bandcamp_files.py": "process_bandcamp_files",
    "scan_tv_library.py": "scan_tv_library",
    "sync_youtube_playlists.py": "sync_youtube_playlists",
    "tv_chapters_check.py": "tv_chapters_check",
}


class PrefectMigrationStaticTests(TestCase):
    def test_no_flow_module_imports_airflow(self):
        for filename in FLOW_ENTRYPOINTS:
            source = (REPO_ROOT / filename).read_text(encoding="utf-8")
            tree = ast.parse(source, filename=filename)
            imported_roots: set[str] = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        imported_roots.add(alias.name.split(".")[0])
                elif isinstance(node, ast.ImportFrom) and node.module:
                    imported_roots.add(node.module.split(".")[0])

            with self.subTest(filename=filename):
                self.assertNotIn("airflow", imported_roots)
                self.assertIn("prefect", imported_roots)

    def test_prefect_yaml_declares_all_six_flow_entrypoints(self):
        content = (REPO_ROOT / "prefect.yaml").read_text(encoding="utf-8")
        self.assertIn("prefect.deployments.steps.git_clone:", content)
        for filename, flow_name in FLOW_ENTRYPOINTS.items():
            entrypoint = f"entrypoint: {filename}:{flow_name}"
            with self.subTest(entrypoint=entrypoint):
                self.assertIn(entrypoint, content)


@skipUnless(HAS_PREFECT, "prefect is not installed")
class PrefectFlowsExecutionTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls._harness = prefect_test_harness()
        cls._harness.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls._harness.__exit__(None, None, None)

    def test_tv_library_structure_check_flow(self):
        import media_compliance_check

        with patch.object(
            media_compliance_check,
            "validate_tv_directory",
            return_value=[],
        ) as validate_mock:
            result = media_compliance_check.tv_library_structure_check(tv_root="/tmp/tv")
            self.assertEqual(
                result,
                {"tv_root": "/tmp/tv", "valid": True, "violation_count": 0},
            )
            validate_mock.assert_called_once_with("/tmp/tv")

        with patch.object(
            media_compliance_check,
            "validate_tv_directory",
            return_value=[("/tmp/tv/bad.mkv", "invalid path")],
        ):
            with self.assertRaisesRegex(RuntimeError, "1 invalid file/folder paths"):
                media_compliance_check.tv_library_structure_check(tv_root="/tmp/tv")

    def test_validate_music_library_flow(self):
        import logging

        def fake_validate_stage(stage_dir, dry_run, artist_limit):
            logging.getLogger("music_library.pipeline").info("Preview: Artist - Album")
            return {"albums": []}

        fake_music_library = types.ModuleType("music_library")
        fake_music_library.__path__ = []
        fake_music_library.validate_stage = MagicMock(side_effect=fake_validate_stage)
        fake_music_library.promote_from_summary = MagicMock(
            return_value={"validation_errors": [], "promotion_errors": [], "promoted": 1}
        )
        fake_music_config = types.ModuleType("music_library.config")
        fake_music_config.ARTIST_LIMIT = 0
        fake_music_config.DRY_RUN = False
        fake_music_config.MUSIC_STAGE_DIR = "/tmp/default_stage"
        fake_music_config.MUSIC_PROD_DIR = "/tmp/default_prod"

        with patch.dict(
            sys.modules,
            {
                "music_library": fake_music_library,
                "music_library.config": fake_music_config,
            },
        ):
            sys.modules.pop("music_library_promotion", None)
            mod = importlib.import_module("music_library_promotion")

            captured_logs: list[tuple[int, str]] = []
            mock_run_logger = MagicMock()
            mock_run_logger.log.side_effect = lambda lvl, msg: captured_logs.append((lvl, msg))
            with patch.object(mod, "get_run_logger", return_value=mock_run_logger):
                result = mod.validate_music_library(
                    music_stage_dir="/tmp/stage",
                    music_prod_dir="/tmp/prod",
                    dry_run=True,
                    artist_limit=2,
                )
            self.assertEqual(result["promoted"], 1)
            self.assertIn((logging.INFO, "Preview: Artist - Album"), captured_logs)
            fake_music_library.validate_stage.assert_called_once_with("/tmp/stage", True, 2)
            fake_music_library.promote_from_summary.assert_called_once_with(
                {"albums": []},
                "/tmp/prod",
                True,
            )

            fake_music_library.promote_from_summary.return_value = {
                "validation_errors": ["bad tag"],
                "promotion_errors": [],
            }
            with self.assertRaisesRegex(RuntimeError, "1 validation error"):
                mod.validate_music_library(
                    music_stage_dir="/tmp/stage",
                    music_prod_dir="/tmp/prod",
                )

            with self.assertRaises(Exception):
                mod.validate_music_library(artist_limit=-1)

            sys.modules.pop("music_library_promotion", None)

    def test_process_bandcamp_files_flow(self):
        import process_bandcamp_files

        with patch.object(
            process_bandcamp_files,
            "run_bandcamp_sync",
            return_value="/tmp/staging",
        ), patch.object(
            process_bandcamp_files,
            "discover_album_dirs",
            return_value=["/tmp/staging/Album A", "/tmp/staging/Album B"],
        ), patch.object(
            process_bandcamp_files,
            "merge_album_into_music",
            side_effect=lambda album_dir, music_dir: f"{music_dir}/{Path(album_dir).name}",
        ) as merge_mock:
            result = process_bandcamp_files.process_bandcamp_files(
                cookie_path="/tmp/cookie.txt",
                staging_dir="/tmp/staging",
                music_dir="/tmp/music",
            )
            self.assertEqual(result, ["/tmp/music/Album A", "/tmp/music/Album B"])
            self.assertEqual(merge_mock.call_count, 2)

        with patch.object(
            process_bandcamp_files,
            "run_bandcamp_sync",
            return_value="/tmp/staging",
        ), patch.object(
            process_bandcamp_files,
            "discover_album_dirs",
            return_value=[],
        ), patch.object(
            process_bandcamp_files,
            "merge_album_into_music",
        ) as merge_mock:
            result = process_bandcamp_files.process_bandcamp_files()
            self.assertEqual(result, [])
            merge_mock.assert_not_called()

    def test_scan_tv_library_flow(self):
        import scan_tv_library

        with patch.object(
            scan_tv_library,
            "run_tv_library_scan",
            return_value={"scanned": 3},
        ) as scan_mock:
            result = scan_tv_library.scan_tv_library(
                tv_root="/tmp/tv",
                log_path="/tmp/scan.jsonl",
                cache_db="/tmp/cache.db",
                max_parallel=2,
                force_rescan=True,
            )
            self.assertEqual(result, {"scanned": 3})
            scan_mock.assert_called_once_with(
                tv_root="/tmp/tv",
                log_path="/tmp/scan.jsonl",
                cache_db="/tmp/cache.db",
                max_parallel=2,
                force_rescan=True,
            )

        with self.assertRaises(Exception):
            scan_tv_library.scan_tv_library(max_parallel=0)

    def test_sync_youtube_playlists_flow(self):
        import sync_youtube_playlists
        from media_helpers.config import YOUTUBE_PLAYLIST_MAPPINGS

        with patch.object(
            sync_youtube_playlists,
            "plan_playlist_downloads",
            return_value=[],
        ) as plan_mock, patch.object(
            sync_youtube_playlists,
            "download_playlist_videos",
        ) as download_mock:
            result = sync_youtube_playlists.sync_youtube_playlists(dry_run=True)
            self.assertEqual(result, [])
            plan_mock.assert_called_once_with(
                playlists=YOUTUBE_PLAYLIST_MAPPINGS,
                dry_run=True,
            )
            download_mock.assert_not_called()

        plans = [
            {"name": "music_videos", "output_dir": "/tmp/mv", "playlists": []},
        ]
        with patch.object(
            sync_youtube_playlists,
            "plan_playlist_downloads",
            return_value=plans,
        ), patch.object(
            sync_youtube_playlists,
            "download_playlist_videos",
            return_value={"name": "music_videos", "downloaded_count": 2},
        ) as download_mock:
            result = sync_youtube_playlists.sync_youtube_playlists(
                playlists={"https://www.youtube.com/playlist?list=PL123": "music_videos"},
            )
            self.assertEqual(result, [{"name": "music_videos", "downloaded_count": 2}])
            download_mock.assert_called_once_with(plans[0])

    def test_tv_chapters_check_flow(self):
        import tv_chapters_check

        with patch.object(
            tv_chapters_check,
            "run_staging_media_scan",
            return_value="done",
        ) as scan_mock:
            result = tv_chapters_check.tv_chapters_check()
            self.assertEqual(result, "done")
            scan_mock.assert_called_once_with()
