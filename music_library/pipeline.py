from __future__ import annotations

import itertools
import logging
import shutil
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

import musicbrainzngs

from .config import (
    AUDIO_EXTENSIONS,
    MUSICBRAINZ_APP_NAME,
    MUSICBRAINZ_APP_VERSION,
    MUSICBRAINZ_CONTACT_URL,
)
from .cover_art import sync_cover
from .metadata import AlbumInfo, is_untitled, is_unresolved_album, resolve_album, safe_dirname
from .tracks import album_from_tags, has_conflicting_album_tags, sync_track

log = logging.getLogger(__name__)


@dataclass
class AlbumResult:
    album_dir: Path
    messages: list[str]
    errors: list[str]

    @property
    def clean(self) -> bool:
        return not self.errors


def list_audio_files(album_dir: Path) -> list[Path]:
    return sorted(
        (path for path in album_dir.iterdir() if path.suffix.lower() in AUDIO_EXTENSIONS and path.is_file()),
        key=lambda path: path.name.lower(),
    )


def move_album(src: Path, dest: Path) -> tuple[Path, list[str]]:
    if not dest.exists():
        src.rename(dest)
        return dest, []

    items = list(src.iterdir())
    errors = [
        f'{item.name}: not moved, already exists in {dest.name}'
        for item in items
        if (dest / item.name).exists()
    ]
    if errors:
        return src, errors

    for item in items:
        shutil.move(item, dest / item.name)
    with suppress(OSError):
        src.rmdir()
    return dest, []


def process_album(album_dir: Path, apply: bool) -> AlbumResult | None:
    files = list_audio_files(album_dir)
    if not files:
        return None

    messages: list[str] = []
    errors: list[str] = []
    artist, folder = album_dir.parent.name, album_dir.name
    info = AlbumInfo(artist, folder)
    resolved = False

    if is_unresolved_album(folder):
        if has_conflicting_album_tags(files):
            errors.append('conflicting album tags in unresolved folder; album left alone')
        else:
            tag_album = album_from_tags(files)
            if tag_album:
                info, resolved = AlbumInfo(artist, tag_album), True
            else:
                found = resolve_album(artist, folder, files)
                if found is None:
                    errors.append('could not resolve album via MusicBrainz; album tag left alone')
                else:
                    info, resolved = found, True

        if resolved:
            dirname = safe_dirname(info.album)
            if not dirname or dirname in {'.', '..'}:
                errors.append('resolved album name is not a valid directory name; album tag left alone')
                info = AlbumInfo(artist, folder)
                resolved = False
            else:
                dest = album_dir.parent / dirname
                if dest != album_dir:
                    messages.append(f'{"moved" if apply else "would move"} folder to "{dest.name}"')
                    if apply:
                        album_dir, move_errors = move_album(album_dir, dest)
                        errors += move_errors
                        files = list_audio_files(album_dir)

    for path in files:
        try:
            track_messages, track_errors = sync_track(path, info, resolved, apply)
            messages += track_messages
            errors += track_errors
        except Exception as exc:
            errors.append(f'{path.name}: skipped ({exc})')

    if apply:
        files = list_audio_files(album_dir)

    if not is_untitled(info.album):
        cover_messages, cover_errors = sync_cover(album_dir, info, files, apply)
        messages += cover_messages
        errors += cover_errors
    return AlbumResult(album_dir, messages, errors)


def subdirs(path: Path) -> list[Path]:
    return sorted(candidate for candidate in path.iterdir() if candidate.is_dir())


def validate_library(stage_dir: Path, apply: bool, artist_limit: int | None) -> list[AlbumResult]:
    results: list[AlbumResult] = []
    for artist_dir in itertools.islice(subdirs(stage_dir), artist_limit):
        log.info('Artist: %s', artist_dir.name)
        for album_dir in subdirs(artist_dir):
            log.info('Album: %s', album_dir.name)
            result = process_album(album_dir, apply)
            if result is None:
                continue
            for message in result.messages:
                log.info('%s', message)
            for error in result.errors:
                log.error('%s', error)
            results.append(result)
    return results


def validate_stage(stage_dir: str, dry_run: bool, artist_limit: int) -> dict:
    stage_path = Path(stage_dir).expanduser().resolve()
    if not stage_path.is_dir():
        raise ValueError(f'Not a directory: {stage_path}')

    limit = artist_limit if artist_limit > 0 else None
    musicbrainzngs.set_useragent(MUSICBRAINZ_APP_NAME, MUSICBRAINZ_APP_VERSION, MUSICBRAINZ_CONTACT_URL)
    results = validate_library(stage_path, apply=not dry_run, artist_limit=limit)

    clean_albums = []
    validation_errors = []
    for result in results:
        relative_path = result.album_dir.resolve().relative_to(stage_path)
        if result.clean:
            clean_albums.append(relative_path.as_posix())
        validation_errors += [f'{relative_path.as_posix()}: {error}' for error in result.errors]

    return {
        'stage_dir': str(stage_path),
        'clean_albums': clean_albums,
        'validation_errors': validation_errors,
        'processed_album_count': len(results),
        'clean_album_count': len(clean_albums),
    }
