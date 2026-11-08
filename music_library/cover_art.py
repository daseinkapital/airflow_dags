from __future__ import annotations

import io
import json
from contextlib import suppress
from http.client import HTTPException
from pathlib import Path
from urllib.parse import quote_plus
from urllib.request import Request, urlopen

from mutagen import File
from mutagen.flac import FLAC, Picture
from mutagen.id3 import APIC, ID3FileType
from mutagen.mp4 import MP4, MP4Cover
from PIL import Image

from .config import COVER_ARCHIVE, COVER_NAMES, MAX_COVER_SIZE, USER_AGENT
from .metadata import AlbumInfo, find_release, normalize


def http_get(url: str, timeout: int = 30) -> bytes | None:
    try:
        with urlopen(Request(url, headers={'User-Agent': USER_AGENT}), timeout=timeout) as response:
            return response.read()
    except (OSError, ValueError, HTTPException):
        return None


def itunes_cover_url(artist: str, album: str) -> str | None:
    body = http_get(f'https://itunes.apple.com/search?term={quote_plus(f"{artist} {album}")}&entity=album&limit=5')
    if not body:
        return None
    try:
        results = json.loads(body).get('results', [])
    except ValueError:
        return None

    for result in results:
        if (normalize(result.get('artistName')) == normalize(artist)
                and normalize(result.get('collectionName')) == normalize(album)):
            art = result.get('artworkUrl100')
            return art.replace('100x100', '600x600') if art else None
    return None


def cover_urls(artist: str, album: str) -> list[str]:
    urls = []
    if url := itunes_cover_url(artist, album):
        urls.append(url)
    if release := find_release(artist, album=album):
        urls.append(f'{COVER_ARCHIVE}/release/{release["id"]}/front-500')
        if group_id := release.get('release-group', {}).get('id'):
            urls.append(f'{COVER_ARCHIVE}/release-group/{group_id}/front-500')
    return urls


def save_as_cover(data: bytes, dest: Path) -> None:
    with Image.open(io.BytesIO(data)) as image:
        image = image.convert('RGB')
    image.thumbnail((MAX_COVER_SIZE, MAX_COVER_SIZE), Image.Resampling.LANCZOS)
    image.save(dest, 'JPEG', quality=92)


def cover_fits(path: Path) -> bool:
    try:
        with Image.open(path) as image:
            return max(image.size) <= MAX_COVER_SIZE
    except OSError:
        return False


def ensure_cover(
    album_dir: Path,
    info: AlbumInfo,
    apply: bool,
    messages: list[str],
    errors: list[str],
) -> bool:
    cover = album_dir / 'cover.jpg'
    existing = next((path for path in (album_dir / name for name in COVER_NAMES) if path.exists()), None)

    if existing:
        if existing == cover and cover_fits(cover):
            return True
        if not apply:
            messages.append(f'would convert/resize {existing.name} to cover.jpg')
            return True
        try:
            save_as_cover(existing.read_bytes(), cover)
            if existing != cover:
                existing.unlink()
            messages.append('cover resized')
            return True
        except OSError:
            pass

    urls = cover_urls(info.artist, info.album)
    if not urls:
        errors.append('no cover art found')
        return False
    if not apply:
        messages.append(f'would download cover from {urls[0]}')
        return True

    for url in urls:
        data = http_get(url)
        if not data:
            continue
        with suppress(OSError):
            save_as_cover(data, cover)
            messages.append('cover downloaded')
            return True
    errors.append('cover download failed')
    return False


def embed_cover(audio_path: Path, jpeg: bytes) -> None:
    audio = File(audio_path)
    if isinstance(audio, ID3FileType):
        if audio.tags is None:
            audio.add_tags()
        audio.tags.delall('APIC')
        audio.tags.add(APIC(encoding=3, mime='image/jpeg', type=3, desc='cover', data=jpeg))
    elif isinstance(audio, FLAC):
        picture = Picture()
        picture.type = 3
        picture.mime = 'image/jpeg'
        picture.data = jpeg
        audio.clear_pictures()
        audio.add_picture(picture)
    elif isinstance(audio, MP4):
        audio['covr'] = [MP4Cover(jpeg, imageformat=MP4Cover.FORMAT_JPEG)]
    else:
        raise ValueError('embedding cover art is not supported for this format')
    audio.save()


def sync_cover(album_dir: Path, info: AlbumInfo, files: list[Path], apply: bool) -> tuple[list[str], list[str]]:
    messages: list[str] = []
    errors: list[str] = []
    if not ensure_cover(album_dir, info, apply, messages, errors):
        return messages, errors
    if not apply:
        messages.append(f'would embed cover.jpg in {len(files)} tracks')
        return messages, errors

    jpeg = (album_dir / 'cover.jpg').read_bytes()
    for path in files:
        try:
            embed_cover(path, jpeg)
        except Exception as exc:
            errors.append(f'{path.name}: could not embed cover art ({exc})')
    return messages, errors
