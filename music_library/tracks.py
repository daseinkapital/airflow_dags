from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from mutagen import File

from .config import SPYTIFY, SPYTIFY_COMMENT
from .metadata import AlbumInfo, normalize, parse_track_number, safe_dirname, track_name


@dataclass
class Change:
    label: str
    old: str | None
    new: str
    tags: dict[str, str]


def read_tag(audio, key: str) -> str | None:
    values = audio.get(key)
    return str(values[0]) if values else None


def artist_needs_update(current: str | None, expected: str) -> bool:
    if not current:
        return True
    current_key, expected_key = normalize(current), normalize(expected)
    return current_key != expected_key and (',' in current_key or ',' in expected_key)


def sync_track(path: Path, info: AlbumInfo, set_album: bool, apply: bool) -> tuple[list[str], list[str]]:
    audio = File(path, easy=True)
    if audio is None:
        raise ValueError('unsupported audio format')

    title = track_name(path)
    track_tag = read_tag(audio, 'tracknumber')
    number = parse_track_number(track_tag)
    number_missing = number is None
    if number_missing:
        number = info.number_of(title)

    artist = read_tag(audio, 'artist') or read_tag(audio, 'albumartist')
    album = read_tag(audio, 'album')

    changes: list[Change] = []
    if artist_needs_update(artist, info.artist):
        changes.append(Change('artist', artist, info.artist, {'artist': info.artist, 'albumartist': info.artist}))
    if set_album and normalize(album) != normalize(info.album):
        changes.append(Change('album', album, info.album, {'album': info.album}))
    if number_missing and number is not None:
        changes.append(Change('track number', track_tag, str(number), {'tracknumber': str(number)}))
    if read_tag(audio, 'title') != title:
        changes.append(Change('title', read_tag(audio, 'title'), title, {'title': title}))
    if not any(normalize(read_tag(audio, key)) in {SPYTIFY, SPYTIFY_COMMENT} for key in ('encodedby', 'comment')):
        changes.append(Change('recording tag', None, SPYTIFY_COMMENT, {'encodedby': SPYTIFY, 'comment': SPYTIFY_COMMENT}))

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

    target = path.with_name(f'{number:02d} - {safe_dirname(title)}{path.suffix}')
    if target != path:
        if target.exists():
            errors.append(f'{path.name}: not renamed, {target.name} already exists')
        else:
            messages.append(f'{path.name}: {"renamed" if apply else "would rename"} to {target.name}')
            if apply:
                path.rename(target)
    return messages, errors
