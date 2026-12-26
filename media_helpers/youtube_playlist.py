from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from media_helpers.config import (
    TV_SCAN_VIDEO_SUFFIXES,
    YOUTUBE_ARCHIVE_FILENAME,
    YOUTUBE_DEFAULT_FORMAT,
    YOUTUBE_OUTPUT_TEMPLATE,
)
from shared_utility.config import STORAGE_ROOT


YOUTUBE_VIDEO_SUFFIXES = TV_SCAN_VIDEO_SUFFIXES | frozenset({".flv"})
YOUTUBE_ID_IN_STEM_RE = re.compile(r"\[([A-Za-z0-9_-]{11})\]\s*$")
PLAYLIST_KEY_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
UNAVAILABLE_TITLES = frozenset({"[Private video]", "[Deleted video]"})
ALLOWED_YOUTUBE_HOSTS = frozenset(
    {
        "youtube.com",
        "www.youtube.com",
        "m.youtube.com",
        "music.youtube.com",
        "youtu.be",
    }
)


def validate_youtube_url(url: str) -> str:
    cleaned = str(url or "").strip()
    if not cleaned or cleaned.startswith("-"):
        raise ValueError(f"Invalid YouTube URL: {url!r}")
    parsed = urlparse(cleaned)
    hostname = (parsed.hostname or "").lower()
    if parsed.scheme not in {"http", "https"} or hostname not in ALLOWED_YOUTUBE_HOSTS:
        raise ValueError(
            f"Playlist URL must use http(s) on a YouTube host: {url!r}"
        )
    return cleaned


def resolve_output_dir(
    output_dir: str | Path,
    *,
    storage_root: Path = STORAGE_ROOT,
) -> Path:
    root = storage_root.resolve()
    path = Path(output_dir)
    candidate = path.resolve() if path.is_absolute() else (root / path).resolve()
    if not candidate.is_relative_to(root):
        raise ValueError(
            f"Output directory must stay within STORAGE_ROOT ({root}): {output_dir!r}"
        )
    return candidate


def extract_video_id_from_filename(filename: str) -> str | None:
    path = Path(filename)
    if path.suffix.lower() not in YOUTUBE_VIDEO_SUFFIXES:
        return None
    match = YOUTUBE_ID_IN_STEM_RE.search(path.stem)
    if match is None:
        return None
    return match.group(1)


def discover_disk_video_ids(output_dir: str | Path) -> set[str]:
    directory = Path(output_dir)
    if not directory.exists():
        return set()
    if not directory.is_dir():
        raise NotADirectoryError(f"Output path is not a directory: {directory}")

    discovered: set[str] = set()
    for entry in directory.iterdir():
        if not entry.is_file() or entry.name.startswith("."):
            continue
        video_id = extract_video_id_from_filename(entry.name)
        if video_id is not None:
            discovered.add(video_id)
    return discovered


def read_archive_ids(archive_path: str | Path) -> set[str]:
    archive = Path(archive_path)
    if not archive.exists():
        return set()

    ids: set[str] = set()
    for raw_line in archive.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) >= 2:
            ids.add(parts[1])
    return ids


def _append_archive_ids(
    archive_path: str | Path,
    video_ids: list[str],
) -> None:
    if not video_ids:
        return
    archive = Path(archive_path)
    archive.parent.mkdir(parents=True, exist_ok=True)
    needs_leading_newline = False
    if archive.exists() and archive.stat().st_size > 0:
        with archive.open("rb") as handle:
            handle.seek(-1, 2)
            needs_leading_newline = handle.read(1) != b"\n"

    with archive.open("a", encoding="utf-8") as handle:
        if needs_leading_newline:
            handle.write("\n")
        for video_id in video_ids:
            handle.write(f"youtube {video_id}\n")


def sync_archive_from_folder(
    output_dir: str | Path,
    archive_path: str | Path,
    *,
    dry_run: bool = False,
) -> set[str]:
    archive = Path(archive_path)
    archive_ids = read_archive_ids(archive)
    disk_ids = discover_disk_video_ids(output_dir)
    missing_from_archive = sorted(disk_ids - archive_ids)

    if missing_from_archive and not dry_run:
        _append_archive_ids(archive, missing_from_archive)

    return archive_ids | disk_ids


def _playlist_watermark_path(output_dir: Path, playlist_url: str) -> Path:
    parsed = urlparse(playlist_url)
    list_values = parse_qs(parsed.query).get("list") or []
    candidate_key = list_values[0].strip() if list_values else ""
    if candidate_key and PLAYLIST_KEY_RE.match(candidate_key):
        key = candidate_key
    else:
        key = hashlib.sha256(playlist_url.encode("utf-8")).hexdigest()[:16]
    return output_dir / f".yt-dlp-watermark-{key}.txt"


def read_playlist_watermark_ids(
    output_dir: str | Path,
    playlist_url: str,
) -> set[str]:
    watermark_path = _playlist_watermark_path(Path(output_dir), playlist_url)
    if not watermark_path.exists():
        return set()
    return {
        line.strip()
        for line in watermark_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    }


def append_playlist_watermark_ids(
    output_dir: str | Path,
    playlist_url: str,
    video_ids: list[str],
) -> None:
    if not video_ids:
        return
    directory = Path(output_dir)
    directory.mkdir(parents=True, exist_ok=True)
    existing = read_playlist_watermark_ids(directory, playlist_url)
    ordered_new: list[str] = []
    seen_new: set[str] = set()
    for video_id in video_ids:
        cleaned = str(video_id or "").strip()
        if not cleaned or cleaned in existing or cleaned in seen_new:
            continue
        seen_new.add(cleaned)
        ordered_new.append(cleaned)
    if not ordered_new:
        return
    watermark_path = _playlist_watermark_path(directory, playlist_url)
    needs_leading_newline = False
    if watermark_path.exists() and watermark_path.stat().st_size > 0:
        with watermark_path.open("rb") as handle:
            handle.seek(-1, 2)
            needs_leading_newline = handle.read(1) != b"\n"
    with watermark_path.open("a", encoding="utf-8") as handle:
        if needs_leading_newline:
            handle.write("\n")
        for video_id in ordered_new:
            handle.write(f"{video_id}\n")


def _normalize_video_url(entry: dict[str, Any], video_id: str) -> str:
    for key in ("webpage_url", "url"):
        value = entry.get(key)
        if isinstance(value, str):
            try:
                return validate_youtube_url(value)
            except ValueError:
                continue
    return f"https://www.youtube.com/watch?v={video_id}"


def scan_playlist_updates(
    playlist_url: str,
    known_ids: set[str],
    *,
    watermark_ids: set[str] | None = None,
    ytdlp_bin: str = "yt-dlp",
) -> tuple[list[dict[str, str]], list[str]]:
    validated_url = validate_youtube_url(playlist_url)
    command = [
        ytdlp_bin,
        "--flat-playlist",
        "--dump-json",
        "--playlist-reverse",
        "--no-warnings",
        "--",
        validated_url,
    ]
    try:
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
    except FileNotFoundError as exc:
        raise FileNotFoundError(
            f"yt-dlp executable not found: {ytdlp_bin}"
        ) from exc

    stop_ids = watermark_ids or set()
    new_videos: list[dict[str, str]] = []
    seen_new_ids: set[str] = set()
    observed_ids: list[str] = []
    stopped_early = False

    if process.stdout is not None:
        for raw_line in process.stdout:
            line = raw_line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError as exc:
                process.terminate()
                process.wait()
                raise RuntimeError(
                    f"Invalid JSON from yt-dlp for {playlist_url}: {line}"
                ) from exc

            video_id = str(entry.get("id") or "").strip()
            if not video_id:
                continue

            title = str(entry.get("title") or "").strip()

            if stop_ids:
                if video_id in stop_ids:
                    stopped_early = True
                    break
                if title in UNAVAILABLE_TITLES:
                    continue
                observed_ids.append(video_id)
                if video_id in known_ids:
                    continue
            else:
                if video_id in known_ids:
                    observed_ids.append(video_id)
                    stopped_early = True
                    break
                if title in UNAVAILABLE_TITLES:
                    continue
                observed_ids.append(video_id)

            if video_id in seen_new_ids:
                continue
            seen_new_ids.add(video_id)

            new_videos.append(
                {
                    "id": video_id,
                    "title": title or video_id,
                    "url": _normalize_video_url(entry, video_id),
                }
            )

    if stopped_early:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        if process.stdout is not None:
            process.stdout.close()
        if process.stderr is not None:
            process.stderr.close()
    else:
        stderr_output = process.stderr.read() if process.stderr is not None else ""
        if process.stdout is not None:
            process.stdout.close()
        if process.stderr is not None:
            process.stderr.close()
        return_code = process.wait()
        if return_code != 0:
            detail = stderr_output.strip() or f"exit code {return_code}"
            raise RuntimeError(
                f"yt-dlp playlist check failed for {playlist_url}: {detail}"
            )

    new_videos.reverse()
    observed_ids.reverse()
    return new_videos, observed_ids


def find_new_playlist_videos(
    playlist_url: str,
    known_ids: set[str],
    *,
    watermark_ids: set[str] | None = None,
    ytdlp_bin: str = "yt-dlp",
) -> list[dict[str, str]]:
    new_videos, _ = scan_playlist_updates(
        playlist_url,
        known_ids,
        watermark_ids=watermark_ids,
        ytdlp_bin=ytdlp_bin,
    )
    return new_videos


def plan_playlist_downloads(
    playlists: Mapping[str, str],
    *,
    dry_run: bool = False,
    storage_root: Path = STORAGE_ROOT,
    ytdlp_bin: str = "yt-dlp",
) -> list[dict[str, Any]]:
    plans_by_dir: dict[Path, dict[str, Any]] = {}

    for raw_url, raw_output_dir in playlists.items():
        playlist_url = validate_youtube_url(raw_url)
        output_dir_value = str(raw_output_dir or "").strip()
        if not output_dir_value:
            raise ValueError(
                f"Each playlist mapping must have a non-empty playlist URL and folder: {raw_url!r} -> {raw_output_dir!r}"
            )

        output_dir = resolve_output_dir(output_dir_value, storage_root=storage_root)
        name = output_dir.name
        archive_path = output_dir / YOUTUBE_ARCHIVE_FILENAME

        known_ids = sync_archive_from_folder(
            output_dir,
            archive_path,
            dry_run=dry_run,
        )
        watermark_ids = read_playlist_watermark_ids(output_dir, playlist_url)
        new_videos, observed_ids = scan_playlist_updates(
            playlist_url,
            known_ids,
            watermark_ids=watermark_ids,
            ytdlp_bin=ytdlp_bin,
        )

        print(
            f"[{name}] Known videos: {len(known_ids)}, new videos to download: {len(new_videos)}"
        )
        if not new_videos:
            if observed_ids and not dry_run:
                append_playlist_watermark_ids(output_dir, playlist_url, observed_ids)
            continue

        if dry_run:
            for video in new_videos:
                print(f"[{name}] [dry_run] Would download: {video['title']} ({video['id']})")
            continue

        folder_plan = plans_by_dir.setdefault(
            output_dir,
            {
                "name": name,
                "output_dir": str(output_dir),
                "archive_path": str(archive_path),
                "playlists": [],
            },
        )
        folder_plan["playlists"].append(
            {
                "playlist_url": playlist_url,
                "observed_video_ids": observed_ids,
                "new_videos": new_videos,
            }
        )

    return list(plans_by_dir.values())


def _unique_destination_path(output_dir: Path, filename: str) -> Path:
    candidate = output_dir / filename
    if not candidate.exists():
        return candidate
    stem = candidate.stem
    suffix = candidate.suffix
    counter = 2
    while True:
        numbered = output_dir / f"{stem} ({counter}){suffix}"
        if not numbered.exists():
            return numbered
        counter += 1


def download_playlist_videos(
    plan: dict[str, Any],
    *,
    storage_root: Path = STORAGE_ROOT,
    ytdlp_bin: str = "yt-dlp",
) -> dict[str, Any]:
    name = str(plan.get("name") or "")
    output_dir = resolve_output_dir(plan["output_dir"], storage_root=storage_root)
    archive_path = output_dir / YOUTUBE_ARCHIVE_FILENAME

    playlist_entries: list[dict[str, Any]]
    if "playlists" in plan:
        playlist_entries = list(plan.get("playlists") or [])
    else:
        playlist_entries = [
            {
                "playlist_url": plan.get("playlist_url"),
                "observed_video_ids": plan.get("observed_video_ids") or [],
                "new_videos": plan.get("new_videos") or [],
            }
        ]

    total_queued = sum(len(entry.get("new_videos") or []) for entry in playlist_entries)
    if total_queued == 0:
        print(f"[{name}] No new videos to download; skipping.")
        return {
            "name": name,
            "output_dir": str(output_dir),
            "downloaded_count": 0,
            "video_ids": [],
        }

    output_dir.mkdir(parents=True, exist_ok=True)
    archive_path.parent.mkdir(parents=True, exist_ok=True)

    print(f"[{name}] Downloading new video(s) to {output_dir}")
    archived_ids = read_archive_ids(archive_path)
    downloaded_ids: list[str] = []
    errors: list[str] = []
    for entry in playlist_entries:
        entry_failed = False
        for video in entry.get("new_videos") or []:
            video_id = video["id"]
            if video_id in archived_ids:
                continue
            try:
                video_url = validate_youtube_url(video["url"])
                with tempfile.TemporaryDirectory(
                    prefix=".ytdlp-",
                    dir=output_dir,
                ) as temp_dir_name:
                    staging_dir = Path(temp_dir_name)
                    command = [
                        ytdlp_bin,
                        "-f",
                        YOUTUBE_DEFAULT_FORMAT,
                        "--merge-output-format",
                        "mp4",
                        "--remux-video",
                        "mp4",
                        "--no-playlist",
                        "-o",
                        str(staging_dir / YOUTUBE_OUTPUT_TEMPLATE),
                        "--",
                        video_url,
                    ]
                    try:
                        process = subprocess.Popen(
                            command,
                            stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT,
                            text=True,
                            bufsize=1,
                        )
                    except FileNotFoundError as exc:
                        raise FileNotFoundError(
                            f"yt-dlp executable not found: {ytdlp_bin}"
                        ) from exc

                    if process.stdout is not None:
                        for line in process.stdout:
                            print(line, end="")
                        process.stdout.close()

                    return_code = process.wait()
                    if return_code != 0:
                        raise RuntimeError(
                            f"yt-dlp download failed for {name} with exit code {return_code}"
                        )

                    staged_files = [
                        path for path in sorted(staging_dir.iterdir()) if path.is_file()
                    ]
                    if not staged_files:
                        raise RuntimeError(
                            f"yt-dlp produced no output file for {name} ({video_id})"
                        )

                    for downloaded_file in staged_files:
                        destination = _unique_destination_path(
                            output_dir,
                            downloaded_file.name,
                        )
                        shutil.move(str(downloaded_file), str(destination))

                _append_archive_ids(archive_path, [video_id])
                archived_ids.add(video_id)
                downloaded_ids.append(video_id)
            except FileNotFoundError:
                raise
            except (OSError, RuntimeError, ValueError) as exc:
                entry_failed = True
                message = f"{video_id}: {exc}"
                print(f"[{name}] Download error for {message}")
                errors.append(message)

        if not entry_failed:
            playlist_url = str(entry.get("playlist_url") or "").strip()
            observed_ids = list(entry.get("observed_video_ids") or [])
            if playlist_url and observed_ids:
                append_playlist_watermark_ids(output_dir, playlist_url, observed_ids)

    if errors:
        raise RuntimeError(
            f"yt-dlp download failed for {name} ({len(errors)} error(s)): "
            + "; ".join(errors)
        )

    return {
        "name": name,
        "output_dir": str(output_dir),
        "downloaded_count": len(downloaded_ids),
        "video_ids": downloaded_ids,
    }
