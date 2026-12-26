import io
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from mutagen.id3 import APIC, COMM, TALB, TIT2, TPE1, TPE2, TPOS, TRCK
from mutagen.mp3 import MP3
from PIL import Image

from music_library import config, cover_art, metadata, pipeline, promotion, tracks


def make_jpeg(size: tuple[int, int] = (200, 200), color: tuple[int, int, int] = (120, 40, 200)) -> bytes:
    buf = io.BytesIO()
    Image.new('RGB', size, color=color).save(buf, format='JPEG', quality=90)
    return buf.getvalue()


def create_mp3(path: Path, tags: dict[str, str] | None = None, cover: bytes | None = None) -> Path:
    # Minimal valid MPEG1 Layer3 silent frame (417 bytes at 128kbps 44.1kHz)
    frame = b'\xff\xfb\x90\x00' + b'\x00' * 413
    path.write_bytes(frame * 4)
    audio = MP3(path)
    audio.add_tags()
    id3_map = {
        'artist': TPE1,
        'albumartist': TPE2,
        'album': TALB,
        'title': TIT2,
        'tracknumber': TRCK,
        'discnumber': TPOS,
    }
    for key, value in (tags or {}).items():
        if key == 'comment':
            audio.tags.add(COMM(encoding=3, lang='eng', desc='', text=[value]))
        elif key in id3_map:
            audio.tags.add(id3_map[key](encoding=3, text=[value]))
    if cover is not None:
        audio.tags.add(APIC(encoding=3, mime='image/jpeg', type=3, desc='cover', data=cover))
    audio.save()
    return path


class MetadataResolutionTests(TestCase):
    def test_unambiguous_album_names_are_not_unresolved(self):
        unambiguous = [
            'Live Through This',
            'Live at Folsom Prison',
            'Greatest Hits',
            'The Singles Collection',
            'Original Motion Picture Soundtrack',
            'Best of Bowie',
            'Hits to the Head',
            'Singles',
            'In Rainbows',
        ]
        for album in unambiguous:
            with self.subTest(album=album):
                self.assertFalse(metadata.is_unresolved_album(album))

    def test_placeholder_album_names_are_unresolved(self):
        placeholders = [
            '',
            'Untitled',
            'Untitled Album',
            'Unknown',
            'Unknown Album',
            'Untitled (2024)',
            'Compilation',
            'Various Artists',
            'Misc',
        ]
        for album in placeholders:
            with self.subTest(album=album):
                self.assertTrue(metadata.is_unresolved_album(album))

    def test_release_includes_release_groups(self):
        self.assertIn('release-groups', config.RELEASE_INCLUDES)

    def test_release_tracks_preserves_disc_numbers(self):
        release = {
            'medium-list': [
                {
                    'position': '1',
                    'track-list': [
                        {'number': '1', 'recording': {'title': 'Intro'}},
                        {'number': '2', 'recording': {'title': 'Opening'}},
                    ],
                },
                {
                    'position': '2',
                    'track-list': [
                        {'number': '1', 'recording': {'title': 'Second Act'}},
                    ],
                },
            ],
        }
        info = metadata.AlbumInfo('Artist', 'Double Album', metadata.release_tracks(release))
        self.assertTrue(info.is_multidisc)
        self.assertEqual(info.track_position('Intro'), (1, 1))
        self.assertEqual(info.track_position('Second Act'), (2, 1))
        self.assertEqual(info.number_of('Second Act'), 1)

    @patch('music_library.metadata._mb_throttle')
    @patch('music_library.metadata.musicbrainzngs.get_release_by_id')
    @patch('music_library.metadata.musicbrainzngs.search_recordings')
    def test_resolve_album_scores_multitrack_overlap_and_artist(self, search_recordings, get_release, _throttle):
        search_recordings.return_value = {
            'recording-list': [
                {
                    'release-list': [
                        {'id': 'wrong-artist'},
                        {'id': 'single-overlap'},
                        {'id': 'compilation-release'},
                        {'id': 'studio-release'},
                    ]
                }
            ]
        }
        releases = {
            'wrong-artist': {
                'id': 'wrong-artist',
                'title': 'Wrong Artist Album',
                'artist-credit': [{'artist': {'name': 'Other Band'}}],
                'release-group': {'id': 'rg-wrong', 'title': 'Wrong Artist Album'},
                'medium-list': [
                    {
                        'position': '1',
                        'format': 'Digital Media',
                        'track-list': [
                            {'number': '1', 'recording': {'title': 'Song A'}},
                            {'number': '2', 'recording': {'title': 'Song B'}},
                            {'number': '3', 'recording': {'title': 'Song C'}},
                        ],
                    }
                ],
            },
            'single-overlap': {
                'id': 'single-overlap',
                'title': 'Song A (Single)',
                'artist-credit': [{'artist': {'name': 'The Band'}}],
                'release-group': {'id': 'rg-single', 'title': 'Song A (Single)'},
                'medium-list': [
                    {
                        'position': '1',
                        'format': 'Digital Media',
                        'track-list': [{'number': '1', 'recording': {'title': 'Song A'}}],
                    }
                ],
            },
            'compilation-release': {
                'id': 'compilation-release',
                'title': 'Greatest Hits',
                'artist-credit': [{'artist': {'name': 'The Band'}}],
                'release-group': {
                    'id': 'rg-comp',
                    'title': 'Greatest Hits',
                    'secondary-type-list': ['Compilation'],
                },
                'medium-list': [
                    {
                        'position': '1',
                        'format': 'Digital Media',
                        'track-list': [
                            {'number': '1', 'recording': {'title': 'Song A'}},
                            {'number': '2', 'recording': {'title': 'Song B'}},
                            {'number': '3', 'recording': {'title': 'Song C'}},
                        ],
                    }
                ],
            },
            'studio-release': {
                'id': 'studio-release',
                'title': 'Real Studio Album',
                'artist-credit': [{'artist': {'name': 'The Band'}}],
                'release-group': {'id': 'rg-studio', 'title': 'Real Studio Album'},
                'medium-list': [
                    {
                        'position': '1',
                        'format': 'Digital Media',
                        'track-list': [
                            {'number': '1', 'recording': {'title': 'Song A'}},
                            {'number': '2', 'recording': {'title': 'Song B'}},
                            {'number': '3', 'recording': {'title': 'Song C'}},
                        ],
                    }
                ],
            },
        }
        get_release.side_effect = lambda release_id, includes=None: {'release': releases[release_id]}

        files = [Path('Song A.mp3'), Path('Song B.mp3'), Path('Song C.mp3')]
        info = metadata.resolve_album('The Band', 'Untitled', files)

        self.assertIsNotNone(info)
        self.assertEqual(info.album, 'Real Studio Album')
        self.assertEqual(info.release_id, 'studio-release')
        self.assertEqual(info.release_group_id, 'rg-studio')

    @patch('music_library.metadata._mb_throttle')
    @patch('music_library.metadata.musicbrainzngs.get_release_by_id')
    @patch('music_library.metadata.musicbrainzngs.search_recordings')
    def test_resolve_album_rejects_partial_overlap_multitrack_folder(self, search_recordings, get_release, _throttle):
        search_recordings.return_value = {'recording-list': [{'release-list': [{'id': 'rel-1'}]}]}
        get_release.return_value = {
            'release': {
                'id': 'rel-1',
                'title': 'Half Matching Album',
                'artist-credit': [{'artist': {'name': 'The Band'}}],
                'release-group': {'id': 'rg-1', 'title': 'Half Matching Album'},
                'medium-list': [
                    {
                        'position': '1',
                        'format': 'Digital Media',
                        'track-list': [
                            {'number': '1', 'recording': {'title': 'Song A'}},
                            {'number': '2', 'recording': {'title': 'Song B'}},
                        ],
                    }
                ],
            }
        }

        files = [Path('Song A.mp3'), Path('Song B.mp3'), Path('Song C.mp3'), Path('Song D.mp3')]
        info = metadata.resolve_album('The Band', 'Untitled', files)
        self.assertIsNone(info)

    @patch('music_library.metadata._mb_throttle')
    @patch('music_library.metadata.musicbrainzngs.search_releases')
    def test_find_release_preserves_exact_compilation_match_without_keyword(self, search_releases, _throttle):
        search_releases.return_value = {
            'release-list': [
                {
                    'id': 'rel-studio',
                    'title': 'The Queen Is Dead',
                    'artist-credit': [{'artist': {'name': 'The Smiths'}}],
                    'release-group': {'id': 'rg-studio', 'title': 'The Queen Is Dead'},
                    'medium-list': [{'format': 'Digital Media'}],
                },
                {
                    'id': 'rel-comp',
                    'title': 'Hatful of Hollow',
                    'artist-credit': [{'artist': {'name': 'The Smiths'}}],
                    'release-group': {
                        'id': 'rg-comp',
                        'title': 'Hatful of Hollow',
                        'secondary-type-list': ['Compilation'],
                    },
                    'medium-list': [{'format': 'Digital Media'}],
                },
            ]
        }

        match = metadata.find_release('The Smiths', album='Hatful of Hollow')
        self.assertIsNotNone(match)
        self.assertEqual(match['id'], 'rel-comp')

    @patch('music_library.metadata._mb_throttle')
    @patch('music_library.metadata.musicbrainzngs.search_releases')
    def test_find_release_prefers_exact_edition_title_over_release_group_match(self, search_releases, _throttle):
        search_releases.return_value = {
            'release-list': [
                {
                    'id': 'rel-deluxe',
                    'title': 'Kid A (Deluxe Edition)',
                    'artist-credit': [{'artist': {'name': 'Radiohead'}}],
                    'release-group': {'id': 'rg-kida', 'title': 'Kid A'},
                    'medium-list': [{'format': 'Digital Media'}],
                },
                {
                    'id': 'rel-standard',
                    'title': 'Kid A',
                    'artist-credit': [{'artist': {'name': 'Radiohead'}}],
                    'release-group': {'id': 'rg-kida', 'title': 'Kid A'},
                    'medium-list': [{'format': 'Digital Media'}],
                },
            ]
        }

        match = metadata.find_release('Radiohead', album='Kid A')
        self.assertIsNotNone(match)
        self.assertEqual(match['id'], 'rel-standard')

    def test_release_tracks_prefers_release_track_title_and_falls_back_to_recording(self):
        release = {
            'medium-list': [
                {
                    'position': '1',
                    'track-list': [
                        {
                            'number': '1',
                            'title': 'Opening (Album Version)',
                            'recording': {'title': 'Opening'},
                        },
                        {
                            'number': '2',
                            'recording': {'title': 'Opening'},
                        },
                    ],
                },
            ],
        }
        info = metadata.AlbumInfo('Artist', 'Album', metadata.release_tracks(release))
        self.assertEqual(info.track_position('Opening (Album Version)'), (1, 1))
        self.assertEqual(info.track_position('Opening'), (1, 2))


class TrackSyncTests(TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_preserves_unambiguous_title_artist_album_and_comment(self):
        mp3 = create_mp3(
            self.dir / "01 - What's Up_.mp3",
            tags={
                'artist': 'Primary Artist, Guest Star',
                'albumartist': 'Primary Artist, Guest Star',
                'album': 'Live Through This',
                'title': "What's Up?",
                'tracknumber': '1',
                'comment': 'My custom note',
            },
        )
        info = metadata.AlbumInfo('Primary Artist', 'Live Through This')

        messages, errors = tracks.sync_track(mp3, info, set_album=False, apply=True)

        self.assertEqual(errors, [])
        reloaded = tracks.File(mp3, easy=True)
        self.assertEqual(tracks.read_tag(reloaded, 'title'), "What's Up?")
        self.assertEqual(tracks.read_tag(reloaded, 'artist'), 'Primary Artist, Guest Star')
        self.assertEqual(tracks.read_tag(reloaded, 'albumartist'), 'Primary Artist')
        self.assertEqual(tracks.read_tag(reloaded, 'album'), 'Live Through This')
        self.assertEqual(tracks.read_tag(reloaded, 'encodedby'), 'spytify')
        self.assertEqual(MP3(mp3).tags.getall('COMM')[0].text, ['My custom note'])
        self.assertTrue(any('albumartist' in msg for msg in messages))

    def test_fills_missing_album_tag_from_unambiguous_folder(self):
        mp3 = create_mp3(
            self.dir / '01 - Track One.mp3',
            tags={'artist': 'Band', 'albumartist': 'Band', 'tracknumber': '1', 'title': 'Track One'},
        )
        info = metadata.AlbumInfo('Band', 'Real Album')

        _, errors = tracks.sync_track(mp3, info, set_album=False, apply=True)

        self.assertEqual(errors, [])
        reloaded = tracks.File(mp3, easy=True)
        self.assertEqual(tracks.read_tag(reloaded, 'album'), 'Real Album')

    def test_sync_track_preserves_valid_album_tag_even_when_set_album_true(self):
        mp3 = create_mp3(
            self.dir / '01 - Track One.mp3',
            tags={
                'artist': 'Band',
                'albumartist': 'Band',
                'album': 'Existing Valid Album',
                'tracknumber': '1',
                'title': 'Track One',
            },
        )
        info = metadata.AlbumInfo('Band', 'Different Resolved Album')

        _, errors = tracks.sync_track(mp3, info, set_album=True, apply=True)

        self.assertEqual(errors, [])
        reloaded = tracks.File(mp3, easy=True)
        self.assertEqual(tracks.read_tag(reloaded, 'album'), 'Existing Valid Album')

    def test_sync_track_replaces_dot_only_album_tag_with_resolved_album(self):
        mp3 = create_mp3(
            self.dir / '01 - Track One.mp3',
            tags={
                'artist': 'Band',
                'albumartist': 'Band',
                'album': '...',
                'tracknumber': '1',
                'title': 'Track One',
            },
        )
        info = metadata.AlbumInfo('Band', 'Real Album')

        _, errors = tracks.sync_track(mp3, info, set_album=True, apply=True)

        self.assertEqual(errors, [])
        reloaded = tracks.File(mp3, easy=True)
        self.assertEqual(tracks.read_tag(reloaded, 'album'), 'Real Album')

    def test_multidisc_filenames_include_disc_prefix(self):
        mp3 = create_mp3(
            self.dir / 'Second Act.mp3',
            tags={'artist': 'Band', 'albumartist': 'Band', 'album': 'Double Album'},
        )
        info = metadata.AlbumInfo(
            'Band',
            'Double Album',
            tracks=[(1, 1, 'First Act'), (2, 1, 'Second Act')],
        )

        _, errors = tracks.sync_track(mp3, info, set_album=False, apply=True)

        self.assertEqual(errors, [])
        expected = self.dir / '2-01 - Second Act.mp3'
        self.assertTrue(expected.is_file())
        reloaded = tracks.File(expected, easy=True)
        self.assertEqual(tracks.read_tag(reloaded, 'discnumber'), '2')
        self.assertEqual(tracks.read_tag(reloaded, 'tracknumber'), '1')

    def test_album_from_tags_returns_unanimous_non_placeholder(self):
        t1 = create_mp3(self.dir / 'a.mp3', tags={'album': 'Live at Red Rocks'})
        t2 = create_mp3(self.dir / 'b.mp3', tags={'album': 'Live at Red Rocks'})
        self.assertEqual(tracks.album_from_tags([t1, t2]), 'Live at Red Rocks')

    def test_album_from_tags_ignores_placeholders_and_disagreements(self):
        t1 = create_mp3(self.dir / 'a.mp3', tags={'album': 'Untitled'})
        t2 = create_mp3(self.dir / 'b.mp3', tags={'album': 'Untitled'})
        self.assertIsNone(tracks.album_from_tags([t1, t2]))

        t3 = create_mp3(self.dir / 'c.mp3', tags={'album': 'Album A'})
        t4 = create_mp3(self.dir / 'd.mp3', tags={'album': 'Album B'})
        self.assertIsNone(tracks.album_from_tags([t3, t4]))


class CoverArtTests(TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    @patch('music_library.cover_art.cover_urls')
    def test_extracts_embedded_cover_before_downloading(self, cover_urls):
        jpeg = make_jpeg((400, 400))
        mp3 = create_mp3(self.dir / '01 - Song.mp3', tags={'title': 'Song'}, cover=jpeg)
        info = metadata.AlbumInfo('Artist', 'Album')

        messages, errors = cover_art.sync_cover(self.dir, info, [mp3], apply=True)

        self.assertEqual(errors, [])
        self.assertIn('cover extracted from track', messages)
        self.assertTrue((self.dir / 'cover.jpg').is_file())
        self.assertTrue(cover_art.cover_fits(self.dir / 'cover.jpg'))
        cover_urls.assert_not_called()

    @patch('music_library.cover_art.find_release')
    @patch('music_library.cover_art.itunes_cover_url', return_value=None)
    def test_cover_urls_reuses_cached_release_ids(self, _itunes, find_release):
        info = metadata.AlbumInfo('Artist', 'Album', release_id='rel-123', release_group_id='rg-456')

        urls = cover_art.cover_urls(info)

        find_release.assert_not_called()
        self.assertEqual(
            urls,
            [
                f'{config.COVER_ARCHIVE}/release/rel-123/front-500',
                f'{config.COVER_ARCHIVE}/release-group/rg-456/front-500',
            ],
        )

    def test_embed_cover_skips_when_already_identical(self):
        jpeg = make_jpeg((200, 200))
        mp3 = create_mp3(self.dir / '01 - Song.mp3', cover=jpeg)

        self.assertFalse(cover_art.embed_cover(mp3, jpeg))
        different = make_jpeg((200, 200), color=(10, 200, 10))
        self.assertTrue(cover_art.embed_cover(mp3, different))


class PipelineAndPromotionTests(TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.stage = self.root / 'stage'
        self.prod = self.root / 'prod'
        self.stage.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def create_album(self, relative: str, files: dict[str, bytes] | None = None, root: Path | None = None) -> Path:
        album = (root or self.stage) / relative
        album.mkdir(parents=True, exist_ok=True)
        for name, content in (files or {'track.mp3': b'audio'}).items():
            path = album / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        return album

    @patch('music_library.pipeline.sync_cover', return_value=([], []))
    @patch('music_library.pipeline.sync_track', return_value=([], []))
    @patch('music_library.pipeline.resolve_album')
    def test_unambiguous_live_album_skips_resolution(self, resolve_album, sync_track, _sync_cover):
        album = self.create_album('Hole/Live Through This')

        result = pipeline.process_album(album, apply=True)

        self.assertIsNotNone(result)
        self.assertTrue(result.clean)
        resolve_album.assert_not_called()
        _, call_info, call_set_album, _ = sync_track.call_args.args
        self.assertEqual(call_info.album, 'Live Through This')
        self.assertFalse(call_set_album)

    @patch('music_library.pipeline.sync_cover', return_value=([], []))
    @patch('music_library.pipeline.sync_track', return_value=([], []))
    @patch('music_library.pipeline.resolve_album')
    def test_untitled_folder_uses_existing_album_tags_before_musicbrainz(self, resolve_album, sync_track, _sync_cover):
        album = self.stage / 'Artist' / 'Untitled'
        album.mkdir(parents=True)
        create_mp3(album / '01 - Song.mp3', tags={'album': 'Tagged Album', 'title': 'Song', 'tracknumber': '1'})

        result = pipeline.process_album(album, apply=True)

        self.assertIsNotNone(result)
        self.assertTrue(result.clean)
        resolve_album.assert_not_called()
        self.assertEqual(result.album_dir.name, 'Tagged Album')
        self.assertTrue((self.stage / 'Artist' / 'Tagged Album' / '01 - Song.mp3').is_file())

    def test_move_album_does_not_partially_move_on_collision(self):
        src = self.create_album('Artist/Untitled', {'a.mp3': b'new-a', 'b.mp3': b'new-b'})
        dest = self.create_album('Artist/Target', {'a.mp3': b'old-a'})

        resulting_dir, errors = pipeline.move_album(src, dest)

        self.assertEqual(resulting_dir, src)
        self.assertEqual(len(errors), 1)
        self.assertTrue((src / 'a.mp3').is_file())
        self.assertTrue((src / 'b.mp3').is_file())
        self.assertFalse((dest / 'b.mp3').exists())

    @patch('music_library.pipeline.sync_cover', return_value=([], []))
    @patch('music_library.pipeline.sync_track', return_value=([], []))
    @patch('music_library.pipeline.resolve_album', return_value=metadata.AlbumInfo('Artist', '...'))
    def test_dot_only_resolved_album_name_does_not_target_artist_dir(self, _resolve, _sync_track, _sync_cover):
        album = self.stage / 'Artist' / 'Untitled'
        album.mkdir(parents=True)
        create_mp3(album / '01 - Song.mp3', tags={'album': '...', 'title': 'Song', 'tracknumber': '1'})

        result = pipeline.process_album(album, apply=True)

        self.assertIsNotNone(result)
        self.assertFalse(result.clean)
        self.assertEqual(result.album_dir, album)
        self.assertTrue((album / '01 - Song.mp3').is_file())
        self.assertFalse((self.stage / 'Artist' / '01 - Song.mp3').exists())

    @patch('music_library.pipeline.sync_cover', return_value=([], []))
    @patch('music_library.pipeline.resolve_album')
    def test_conflicting_album_tags_in_unresolved_folder_are_not_overwritten(self, resolve_album, _sync_cover):
        album = self.stage / 'Artist' / 'Unknown'
        album.mkdir(parents=True)
        t1 = create_mp3(
            album / '01 - First.mp3',
            tags={'artist': 'Artist', 'albumartist': 'Artist', 'album': 'Album A', 'title': 'First', 'tracknumber': '1'},
        )
        t2 = create_mp3(
            album / '02 - Second.mp3',
            tags={'artist': 'Artist', 'albumartist': 'Artist', 'album': 'Album B', 'title': 'Second', 'tracknumber': '2'},
        )

        result = pipeline.process_album(album, apply=True)

        self.assertIsNotNone(result)
        self.assertFalse(result.clean)
        resolve_album.assert_not_called()
        self.assertEqual(tracks.read_tag(tracks.File(t1, easy=True), 'album'), 'Album A')
        self.assertEqual(tracks.read_tag(tracks.File(t2, easy=True), 'album'), 'Album B')

    @patch('music_library.pipeline.validate_library')
    @patch('music_library.pipeline.musicbrainzngs.set_useragent')
    def test_validate_stage_serializes_only_clean_album_paths(self, set_useragent, validate_library):
        clean = self.create_album('Artist/Clean')
        failed = self.create_album('Artist/Failed')
        validate_library.return_value = [
            pipeline.AlbumResult(clean, ['updated'], []),
            pipeline.AlbumResult(failed, [], ['cover failed']),
        ]

        summary = pipeline.validate_stage(str(self.stage), dry_run=False, artist_limit=0)

        self.assertEqual(summary['clean_albums'], ['Artist/Clean'])
        self.assertEqual(summary['validation_errors'], ['Artist/Failed: cover failed'])
        self.assertEqual(summary['processed_album_count'], 2)
        self.assertEqual(summary['clean_album_count'], 1)
        set_useragent.assert_called_once()

    def test_promote_overwrites_conflicts_and_preserves_production_only_files(self):
        relative = 'Artist/Album'
        self.create_album(relative, {'track.mp3': b'new', 'art/booklet.txt': b'booklet'})
        self.create_album(relative, {'track.mp3': b'old', 'legacy.mp3': b'legacy'}, self.prod)

        errors = promotion.promote_albums(str(self.stage), str(self.prod), [relative], dry_run=False)

        self.assertEqual(errors, [])
        self.assertEqual((self.prod / relative / 'track.mp3').read_bytes(), b'new')
        self.assertEqual((self.prod / relative / 'legacy.mp3').read_bytes(), b'legacy')
        self.assertEqual((self.prod / relative / 'art/booklet.txt').read_bytes(), b'booklet')
        self.assertFalse((self.stage / 'Artist').exists())

    def test_parent_traversal_is_rejected(self):
        outside = self.root / 'outside'
        outside.mkdir()

        errors = promotion.promote_albums(str(self.stage), str(self.prod), ['../outside'], dry_run=False)

        self.assertEqual(len(errors), 1)
        self.assertTrue(outside.is_dir())
        self.assertFalse(self.prod.exists())
