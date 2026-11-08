from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import musicbrainzngs

from .config import RELEASE_INCLUDES

UNTITLED_RE = re.compile(r'^untitled( album)?$')
GENERIC_RE = re.compile(r'\b(hits|best of|compilation|collection|various artists|soundtrack|singles|live)\b')

log = logging.getLogger(__name__)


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
    return re.sub(r'^\d+\s*-\s*', '', path.stem).strip() or path.stem


def safe_dirname(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*]', '_', name).strip(' .')


def is_untitled(album: str) -> bool:
    return bool(UNTITLED_RE.match(normalize(album)))


def is_unresolved_album(album: str) -> bool:
    return is_untitled(album) or bool(GENERIC_RE.search(normalize(album)))


def prefer(items: list[dict], keep: Callable[[dict], bool]) -> list[dict]:
    return [item for item in items if keep(item)] or items


@dataclass
class AlbumInfo:
    artist: str
    album: str
    tracks: list[tuple[int, str]] | None = None

    def number_of(self, title: str) -> int | None:
        key = title_key(title)
        if not key:
            return None
        if self.tracks is None:
            self.tracks = fetch_tracklist(self.artist, self.album)
        return next((number for number, name in self.tracks if title_key(name) == key), None)


def has_digital_media(release: dict) -> bool:
    return any('digital media' in str(medium.get('format') or '').lower() for medium in release.get('medium-list', []))


def album_title(release: dict) -> str:
    return release.get('release-group', {}).get('title') or release.get('title') or ''


def release_tracks(release: dict) -> list[tuple[int, str]]:
    tracks = []
    for medium in release.get('medium-list', []):
        for track in medium.get('track-list', []):
            title = (track.get('recording') or {}).get('title')
            number = str(track.get('number', ''))
            if title and number.isdigit():
                tracks.append((int(number), title))
    return tracks


def fetch_release(release_id: str) -> dict | None:
    try:
        return musicbrainzngs.get_release_by_id(release_id, includes=RELEASE_INCLUDES)['release']
    except (musicbrainzngs.WebServiceError, KeyError):
        return None


def find_release(artist: str, *, album: str = '', track: str = '') -> dict | None:
    try:
        result = musicbrainzngs.search_releases(release=album or track, artist=artist, limit=10)
    except musicbrainzngs.WebServiceError:
        return None

    releases = prefer(result.get('release-list', []), has_digital_media)
    if not is_unresolved_album(album):
        releases = prefer(releases, lambda release: not is_unresolved_album(release.get('title', '')))

    query = normalize(album)
    if query:
        for matches in (lambda title: title == query, lambda title: query in title):
            for release in releases:
                if matches(normalize(release.get('title'))):
                    return release
    return releases[0] if releases else None


def fetch_tracklist(artist: str, album: str) -> list[tuple[int, str]]:
    if is_untitled(album):
        return []
    match = find_release(artist, album=album)
    release = fetch_release(match['id']) if match else None
    return release_tracks(release) if release else []


def release_from_recording(artist: str, track: str) -> dict | None:
    try:
        recordings = musicbrainzngs.search_recordings(artist=artist, recording=track, limit=25)
    except musicbrainzngs.WebServiceError:
        return None

    key = title_key(track)
    seen: set[str] = set()
    best, best_rank = None, None
    for recording in recordings.get('recording-list', []):
        for candidate in recording.get('release-list', []):
            release_id = candidate.get('id')
            if not release_id or release_id in seen:
                continue
            seen.add(release_id)

            release = fetch_release(release_id)
            if not release or not any(title_key(title) == key for _, title in release_tracks(release)):
                continue

            rank = (not has_digital_media(release), is_unresolved_album(album_title(release)))
            if rank == (False, False):
                return release
            if best is None or rank < best_rank:
                best, best_rank = release, rank
    return best


def info_from_release(release: dict, artist: str, folder: str) -> AlbumInfo | None:
    title = album_title(release)
    if not title:
        return None

    base = strip_year(folder)
    if normalize(title) == normalize(base):
        title = base

    credit = (release.get('artist-credit') or [{}])[0]
    mb_artist = credit.get('artist', {}).get('name', artist)
    return AlbumInfo(mb_artist, title, release_tracks(release))


def resolve_album(artist: str, folder: str, files: list[Path]) -> AlbumInfo | None:
    for path in files:
        track = track_name(path)
        log.info("Looking up '%s'", track)

        release = release_from_recording(artist, track)
        if release is None:
            match = find_release(artist, track=track)
            release = fetch_release(match['id']) if match else None
        if release is None:
            continue

        info = info_from_release(release, artist, folder)
        if info and info.number_of(track) is not None:
            log.info("Resolved to '%s'", info.album)
            return info
    return None
