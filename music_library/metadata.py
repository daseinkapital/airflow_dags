from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import musicbrainzngs

from .config import MUSICBRAINZ_MIN_INTERVAL, RELEASE_INCLUDES

UNTITLED_RE = re.compile(r'^(untitled|unknown)( album)?$')
PLACEHOLDER_ALBUMS = frozenset({
    '',
    'untitled',
    'untitled album',
    'unknown',
    'unknown album',
    'various artists',
    'compilation',
    'misc',
    'miscellaneous',
})
COMPILATION_OR_LIVE_RE = re.compile(
    r'\b(hits|best of|compilation|collection|various artists|soundtrack|singles|live)\b'
)
SECONDARY_TYPES_PENALIZED = frozenset({'compilation', 'live', 'soundtrack', 'remix', 'dj-mix'})

log = logging.getLogger(__name__)
_last_mb_request = 0.0


def _mb_throttle() -> None:
    global _last_mb_request
    if MUSICBRAINZ_MIN_INTERVAL <= 0:
        return
    now = time.monotonic()
    wait = MUSICBRAINZ_MIN_INTERVAL - (now - _last_mb_request)
    if wait > 0:
        time.sleep(wait)
    _last_mb_request = time.monotonic()


def normalize(value: str | None) -> str:
    return re.sub(r'\s+', ' ', value or '').strip().lower()


def title_key(value: str | None) -> str:
    return re.sub(r'[\W_]+', '', normalize(value))


def strip_year(album: str) -> str:
    return re.sub(r'\s*\(\d{4}\)\s*$', '', album).strip()


def parse_track_number(value: str | None) -> int | None:
    match = re.search(r'\d+', value or '')
    return int(match.group()) if match else None


def track_name(path: Path) -> str:
    return re.sub(r'^\d+(?:-\d+)?\s*-\s*', '', path.stem).strip() or path.stem


def safe_dirname(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*]', '_', name).strip(' .')


def is_untitled(album: str) -> bool:
    key = normalize(strip_year(album))
    return not key or bool(UNTITLED_RE.match(key))


def is_unresolved_album(album: str) -> bool:
    return normalize(strip_year(album)) in PLACEHOLDER_ALBUMS


def is_compilation_or_live(release: dict) -> bool:
    group = release.get('release-group') or {}
    secondary = {normalize(item) for item in group.get('secondary-type-list', [])}
    if secondary & SECONDARY_TYPES_PENALIZED:
        return True
    return bool(COMPILATION_OR_LIVE_RE.search(normalize(album_title(release))))


def prefer(items: list[dict], keep: Callable[[dict], bool]) -> list[dict]:
    return [item for item in items if keep(item)] or items


@dataclass
class AlbumInfo:
    artist: str
    album: str
    tracks: list[tuple[int, int, str]] | None = None
    release_id: str | None = None
    release_group_id: str | None = None

    def _ensure_tracks(self) -> list[tuple[int, int, str]]:
        if self.tracks is None:
            tracks, release_id, group_id = fetch_tracklist_with_ids(self.artist, self.album)
            self.tracks = tracks
            if release_id and not self.release_id:
                self.release_id = release_id
            if group_id and not self.release_group_id:
                self.release_group_id = group_id
        return self.tracks

    @property
    def is_multidisc(self) -> bool:
        tracks = self.tracks or []
        return len({disc for disc, _, _ in tracks}) > 1

    def track_position(self, title: str) -> tuple[int, int] | None:
        key = title_key(title)
        if not key:
            return None
        return next(((disc, number) for disc, number, name in self._ensure_tracks() if title_key(name) == key), None)

    def number_of(self, title: str) -> int | None:
        position = self.track_position(title)
        return position[1] if position is not None else None


def has_digital_media(release: dict) -> bool:
    return any('digital media' in str(medium.get('format') or '').lower() for medium in release.get('medium-list', []))


def album_title(release: dict) -> str:
    return release.get('release-group', {}).get('title') or release.get('title') or ''


def release_artist_matches(release: dict, artist: str) -> bool:
    expected = normalize(artist)
    if not expected:
        return True
    for credit in release.get('artist-credit') or []:
        if not isinstance(credit, dict):
            continue
        names = [
            normalize(credit.get('name')),
            normalize((credit.get('artist') or {}).get('name')),
        ]
        if any(name == expected for name in names if name):
            return True
    return False


def release_tracks(release: dict) -> list[tuple[int, int, str]]:
    tracks: list[tuple[int, int, str]] = []
    for index, medium in enumerate(release.get('medium-list', []), start=1):
        raw_position = str(medium.get('position', ''))
        disc = int(raw_position) if raw_position.isdigit() else index
        for track in medium.get('track-list', []):
            number = str(track.get('number', ''))
            if not number.isdigit():
                continue
            track_title = track.get('title')
            recording_title = (track.get('recording') or {}).get('title')
            seen_keys: set[str] = set()
            for title in (track_title, recording_title):
                key = title_key(title)
                if title and key and key not in seen_keys:
                    seen_keys.add(key)
                    tracks.append((disc, int(number), title))
    return tracks


def fetch_release(release_id: str) -> dict | None:
    try:
        _mb_throttle()
        return musicbrainzngs.get_release_by_id(release_id, includes=RELEASE_INCLUDES)['release']
    except (musicbrainzngs.WebServiceError, KeyError):
        return None


def find_release(artist: str, *, album: str = '', track: str = '') -> dict | None:
    try:
        _mb_throttle()
        result = musicbrainzngs.search_releases(release=album or track, artist=artist, limit=10)
    except musicbrainzngs.WebServiceError:
        return None

    releases = prefer(result.get('release-list', []), lambda r: release_artist_matches(r, artist))
    query = normalize(album)
    if query:
        exact_title = [r for r in releases if normalize(r.get('title')) == query]
        exact_group = [r for r in releases if normalize(album_title(r)) == query]
        if exact_title:
            releases = exact_title
        elif exact_group:
            releases = exact_group
        else:
            partial = [
                r for r in releases
                if query in normalize(r.get('title')) or query in normalize(album_title(r))
            ]
            if partial:
                releases = partial

    releases = prefer(releases, has_digital_media)
    if album and not COMPILATION_OR_LIVE_RE.search(query):
        releases = prefer(releases, lambda release: not is_compilation_or_live(release))
    return releases[0] if releases else None


def fetch_tracklist_with_ids(artist: str, album: str) -> tuple[list[tuple[int, int, str]], str | None, str | None]:
    if is_untitled(album):
        return [], None, None
    match = find_release(artist, album=album)
    if not match:
        return [], None, None
    release_id = match.get('id')
    release = fetch_release(release_id) if release_id else None
    if not release:
        return [], release_id, (match.get('release-group') or {}).get('id')
    group_id = (release.get('release-group') or {}).get('id') or (match.get('release-group') or {}).get('id')
    return release_tracks(release), release_id, group_id


def fetch_tracklist(artist: str, album: str) -> list[tuple[int, int, str]]:
    tracks, _, _ = fetch_tracklist_with_ids(artist, album)
    return tracks


def candidate_release_ids_for_track(artist: str, track: str) -> list[str]:
    ids: list[str] = []
    seen: set[str] = set()
    try:
        _mb_throttle()
        recordings = musicbrainzngs.search_recordings(artist=artist, recording=track, limit=25)
    except musicbrainzngs.WebServiceError:
        recordings = {}

    for recording in recordings.get('recording-list', []):
        for candidate in recording.get('release-list', []):
            release_id = candidate.get('id')
            if release_id and release_id not in seen:
                seen.add(release_id)
                ids.append(release_id)

    if not ids:
        match = find_release(artist, track=track)
        if match and match.get('id'):
            ids.append(match['id'])
    return ids


def info_from_release(release: dict, artist: str, folder: str) -> AlbumInfo | None:
    title = album_title(release)
    if not title:
        return None

    base = strip_year(folder)
    if normalize(title) == normalize(base):
        title = base

    credit = (release.get('artist-credit') or [{}])[0]
    mb_artist = credit.get('artist', {}).get('name', artist) if isinstance(credit, dict) else artist
    return AlbumInfo(
        artist=mb_artist,
        album=title,
        tracks=release_tracks(release),
        release_id=release.get('id'),
        release_group_id=(release.get('release-group') or {}).get('id'),
    )


def resolve_album(artist: str, folder: str, files: list[Path]) -> AlbumInfo | None:
    track_names = [track_name(path) for path in files]
    folder_keys = {key for name in track_names if (key := title_key(name))}
    if not folder_keys:
        return None

    seen: set[str] = set()
    best: dict | None = None
    best_rank: tuple | None = None

    for track in track_names[:3]:
        log.info("Looking up '%s'", track)
        for release_id in candidate_release_ids_for_track(artist, track):
            if release_id in seen:
                continue
            seen.add(release_id)

            release = fetch_release(release_id)
            if not release:
                continue

            tracks = release_tracks(release)
            release_keys = {title_key(name) for _, _, name in tracks}
            if not folder_keys.issubset(release_keys):
                continue

            if not release_artist_matches(release, artist):
                continue

            rank = (
                is_compilation_or_live(release),
                not has_digital_media(release),
            )
            if best is None or rank < best_rank:
                best, best_rank = release, rank
            if rank == (False, False):
                info = info_from_release(release, artist, folder)
                if info:
                    log.info("Resolved to '%s'", info.album)
                    return info

    if best is None:
        return None
    info = info_from_release(best, artist, folder)
    if info:
        log.info("Resolved to '%s'", info.album)
    return info
