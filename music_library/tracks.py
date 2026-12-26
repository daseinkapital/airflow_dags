from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from mutagen import File

from .config import SPYTIFY, SPYTIFY_COMMENT
from .metadata import (
    AlbumInfo,
    is_unresolved_album,
    normalize,
    parse_track_number,
    safe_dirname,
    track_name,
)


@dataclass
class Change:
    label: str
    old: str | None
    new: str
    tags: dict[str, str]


def read_tag(audio, key: str) -> str | None:
    values = audio.get(key)
    return str(values[0]).strip() if values and str(values[0]).strip() else None


def is_usable_album_tag(album: str | None) -> bool:
    return bool(album) and not is_unresolved_album(album) and safe_dirname(album) not in {'', '.', '..'}


def _valid_album_tags(files: list[Path]) -> list[str]:
    resolved_tags: list[str] = []
    for path in files:
        try:
            audio = File(path, easy=True)
        except Exception:
            continue
        if audio is None:
            continue
        album = read_tag(audio, 'album')
        if is_usable_album_tag(album):
            resolved_tags.append(album)
    return resolved_tags


def has_conflicting_album_tags(files: list[Path]) -> bool:
    return len({normalize(tag) for tag in _valid_album_tags(files)}) > 1


def album_from_tags(files: list[Path]) -> str | None:
    resolved_tags = _valid_album_tags(files)
    if not resolved_tags:
        return None
    normalized = {normalize(tag) for tag in resolved_tags}
    if len(normalized) == 1 and len(resolved_tags) * 2 >= len(files):
        return resolved_tags[0]
    return None


def artist_needs_update(current: str | None, expected: str) -> bool:
    if not current:
        return True
    current_key, expected_key = normalize(current), normalize(expected)
    return current_key != expected_key and (',' in current_key or ',' in expected_key)


def sync_track(path: Path, info: AlbumInfo, set_album: bool, apply: bool) -> tuple[list[str], list[str]]:
    audio = File(path, easy=True)
    if audio is None:
        raise ValueError('unsupported audio format')

    filename_title = track_name(path)
    existing_title = read_tag(audio, 'title')
    title = existing_title or filename_title

    track_tag = read_tag(audio, 'tracknumber')
    number = parse_track_number(track_tag)
    disc_tag = read_tag(audio, 'discnumber')
    disc = parse_track_number(disc_tag)
    number_missing = number is None
    disc_missing = disc is None
    if number_missing:
        position = info.track_position(title)
        if position is None and filename_title != title:
            position = info.track_position(filename_title)
        if position is not None:
            resolved_disc, number = position
            if disc_missing:
                disc = resolved_disc

    artist = read_tag(audio, 'artist')
    albumartist = read_tag(audio, 'albumartist')
    album = read_tag(audio, 'album')

    changes: list[Change] = []
    if not artist:
        changes.append(Change('artist', artist, info.artist, {'artist': info.artist}))
    if artist_needs_update(albumartist, info.artist):
        changes.append(Change('albumartist', albumartist, info.artist, {'albumartist': info.artist}))

    if is_usable_album_tag(info.album) and not is_usable_album_tag(album):
        changes.append(Change('album', album, info.album, {'album': info.album}))

    if number_missing and number is not None:
        changes.append(Change('track number', track_tag, str(number), {'tracknumber': str(number)}))
    if disc_missing and disc is not None and info.is_multidisc:
        changes.append(Change('disc number', disc_tag, str(disc), {'discnumber': str(disc)}))
    if not existing_title:
        changes.append(Change('title', existing_title, title, {'title': title}))

    has_spytify_tag = any(
        normalize(read_tag(audio, key)) in {SPYTIFY, SPYTIFY_COMMENT}
        for key in ('encodedby', 'comment')
    )
    if not has_spytify_tag:
        recording_tags = {'encodedby': SPYTIFY}
        if not read_tag(audio, 'comment'):
            recording_tags['comment'] = SPYTIFY_COMMENT
        changes.append(Change('recording tag', None, SPYTIFY_COMMENT, recording_tags))

    if apply and changes:
        for change in changes:
            for key, value in change.tags.items():
                with suppress(KeyError):
                    audio[key] = [value]
        audio.save()

    verb = 'updated' if apply else 'would update'
    messages = [f'{path.name}: {verb} {change.label} ({change.old or "missing"} -> {change.new})' for change in changes]
    errors: list[str] = []

    if number is None:
        errors.append(f'{path.name}: no track number in tags or on MusicBrainz; left unnumbered')
        return messages, errors

    use_disc_prefix = disc is not None and (info.is_multidisc or disc > 1)
    prefix = f'{disc}-{number:02d}' if use_disc_prefix else f'{number:02d}'
    target = path.with_name(f'{prefix} - {safe_dirname(title)}{path.suffix}')
    if target != path:
        if target.exists():
            errors.append(f'{path.name}: not renamed, {target.name} already exists')
        else:
            messages.append(f'{path.name}: {"renamed" if apply else "would rename"} to {target.name}')
            if apply:
                path.rename(target)
    return messages, errors
