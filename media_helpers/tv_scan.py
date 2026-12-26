from __future__ import annotations

import json
import logging
import os
import re
import shutil
import sqlite3
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

from .config import (
    TV_ROOT,
    TV_SCAN_CACHE_DB,
    TV_SCAN_LOG_PATH,
    TV_SCAN_MAX_PARALLEL,
    TV_SCAN_VIDEO_SUFFIXES,
    WRITE_STABILITY_SECONDS,
)
from .ffprobe import probe_media
from .tv_structure import validate_episode_path

log = logging.getLogger(__name__)

MAX_VOLUME_RE = re.compile(r"max_volume:\s*(-?\d+(?:\.\d+)?)\s*dB")
MEAN_VOLUME_RE = re.compile(r"mean_volume:\s*(-?\d+(?:\.\d+)?)\s*dB")


def connect_scan_state(db_path: str | Path) -> sqlite3.Connection:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA journal_mode=WAL;")
    connection.execute("PRAGMA synchronous=NORMAL;")
    connection.execute("PRAGMA temp_store=MEMORY;")
    return connection


def ensure_scan_state_table(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS tv_library_scan_state (
            tv_root TEXT NOT NULL,
            relative_path TEXT NOT NULL,
            file_size INTEGER NOT NULL,
            mtime REAL NOT NULL,
            checked_at TEXT NOT NULL,
            result_json TEXT NOT NULL,
            PRIMARY KEY (tv_root, relative_path)
        )
        """
    )
    connection.commit()


def upsert_scan_state(
    connection: sqlite3.Connection,
    tv_root: str,
    relative_path: str,
    file_size: int,
    mtime: float,
    checked_at: str,
    result: dict,
) -> None:
    connection.execute(
        """
        INSERT INTO tv_library_scan_state (
            tv_root,
            relative_path,
            file_size,
            mtime,
            checked_at,
            result_json
        )
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(tv_root, relative_path) DO UPDATE SET
            file_size = excluded.file_size,
            mtime = excluded.mtime,
            checked_at = excluded.checked_at,
            result_json = excluded.result_json
        """,
        (
            tv_root,
            relative_path,
            file_size,
            mtime,
            checked_at,
            json.dumps(result, sort_keys=True),
        ),
    )
    connection.commit()


def delete_scan_state(
    connection: sqlite3.Connection,
    tv_root: str,
    relative_path: str,
) -> None:
    connection.execute(
        "DELETE FROM tv_library_scan_state WHERE tv_root = ? AND relative_path = ?",
        (tv_root, relative_path),
    )
    connection.commit()


def prune_missing_state(
    connection: sqlite3.Connection,
    tv_root: str,
    existing_relative_paths: set[str],
) -> int:
    rows = connection.execute(
        "SELECT relative_path FROM tv_library_scan_state WHERE tv_root = ?",
        (tv_root,),
    ).fetchall()
    stale = [row[0] for row in rows if row[0] not in existing_relative_paths]
    if not stale:
        return 0
    connection.executemany(
        "DELETE FROM tv_library_scan_state WHERE tv_root = ? AND relative_path = ?",
        [(tv_root, path) for path in stale],
    )
    connection.commit()
    return len(stale)


def _normalize_language(tags: dict | None) -> str:
    if not isinstance(tags, dict):
        return "und"
    raw = tags.get("language") or tags.get("LANGUAGE")
    if not isinstance(raw, str) or not raw.strip():
        return "und"
    return raw.strip().lower()


def parse_probe_metadata(probe_data: dict) -> dict:
    chapters = probe_data.get("chapters") or []
    fmt = probe_data.get("format") or {}
    streams = probe_data.get("streams") or []

    duration_raw = fmt.get("duration")
    duration_seconds: float | None = None
    if duration_raw not in (None, ""):
        try:
            duration_seconds = round(float(duration_raw), 3)
        except (TypeError, ValueError):
            duration_seconds = None

    audio_languages: set[str] = set()
    subtitle_languages: set[str] = set()
    subtitles: list[dict] = []
    has_audio = False

    for stream in streams:
        codec_type = stream.get("codec_type")
        tags = stream.get("tags") or {}
        disposition = stream.get("disposition") or {}

        if codec_type == "audio":
            has_audio = True
            audio_languages.add(_normalize_language(tags))
        elif codec_type == "subtitle":
            lang = _normalize_language(tags)
            subtitle_languages.add(lang)
            subtitles.append(
                {
                    "index": stream.get("index"),
                    "language": lang,
                    "codec": stream.get("codec_name"),
                    "title": tags.get("title") if isinstance(tags, dict) else None,
                    "default": bool(disposition.get("default")),
                    "forced": bool(disposition.get("forced")),
                }
            )

    return {
        "has_chapters": len(chapters) > 0,
        "chapter_count": len(chapters),
        "duration_seconds": duration_seconds,
        "has_audio": has_audio,
        "audio_languages": sorted(audio_languages),
        "has_subtitles": len(subtitles) > 0,
        "subtitle_languages": sorted(subtitle_languages),
        "subtitles": subtitles,
    }


def detect_audio_volume(file_path: Path) -> tuple[float | None, float | None]:
    executable = shutil.which("ffmpeg")
    if executable is None:
        raise FileNotFoundError("ffmpeg not found on PATH")

    result = subprocess.run(
        [
            executable,
            "-xerror",
            "-hide_banner",
            "-nostats",
            "-vn",
            "-sn",
            "-dn",
            "-i",
            str(file_path),
            "-map",
            "0:a",
            "-af",
            "volumedetect",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        error_text = (result.stderr or result.stdout).strip()
        raise RuntimeError(f"ffmpeg volumedetect failed for {file_path}: {error_text}")

    output = result.stderr or ""
    max_matches = MAX_VOLUME_RE.findall(output)
    mean_matches = MEAN_VOLUME_RE.findall(output)
    max_volume = max((float(v) for v in max_matches), default=None)
    mean_volume = max((float(v) for v in mean_matches), default=None)
    return max_volume, mean_volume


def _extract_path_context(relative_path: Path) -> tuple[str | None, str | None]:
    parts = relative_path.parts
    show = parts[0] if len(parts) >= 2 else None
    season = parts[1] if len(parts) >= 3 else None
    return show, season


def inspect_video_file(file_path: Path, tv_root: Path) -> dict:
    stat = file_path.stat()
    relative = file_path.relative_to(tv_root)
    relative_posix = relative.as_posix()
    show, season = _extract_path_context(relative)
    checked_at = datetime.now(timezone.utc).isoformat()

    structure_violations = validate_episode_path(file_path, tv_root)
    probe_data = probe_media(file_path)
    meta = parse_probe_metadata(probe_data)

    max_volume_db: float | None = None
    mean_volume_db: float | None = None
    if meta["has_audio"]:
        max_volume_db, mean_volume_db = detect_audio_volume(file_path)

    return {
        "event": "tv_file_check",
        "status": "ok",
        "error": None,
        "checked_at": checked_at,
        "relative_path": relative_posix,
        "show": show,
        "season": season,
        "file_size": stat.st_size,
        "mtime": stat.st_mtime,
        "has_chapters": meta["has_chapters"],
        "chapter_count": meta["chapter_count"],
        "duration_seconds": meta["duration_seconds"],
        "max_volume_db": max_volume_db,
        "mean_volume_db": mean_volume_db,
        "has_subtitles": meta["has_subtitles"],
        "subtitle_languages": meta["subtitle_languages"],
        "subtitles": meta["subtitles"],
        "audio_languages": meta["audio_languages"],
        "structure_valid": len(structure_violations) == 0,
        "structure_violations": structure_violations,
    }


def _build_error_record(file_path: Path, tv_root: Path, error: str) -> dict:
    relative = file_path.relative_to(tv_root)
    show, season = _extract_path_context(relative)
    try:
        stat = file_path.stat()
        file_size: int | None = stat.st_size
        mtime: float | None = stat.st_mtime
    except OSError:
        file_size = None
        mtime = None

    return {
        "event": "tv_file_check",
        "status": "error",
        "error": error,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "relative_path": relative.as_posix(),
        "show": show,
        "season": season,
        "file_size": file_size,
        "mtime": mtime,
    }


def _raise_walk_error(exc: OSError) -> None:
    raise exc


def discover_pending_tv_files(
    tv_root: str | Path,
    connection: sqlite3.Connection,
    video_suffixes: set[str] | frozenset[str] = TV_SCAN_VIDEO_SUFFIXES,
    stability_seconds: int = WRITE_STABILITY_SECONDS,
    force_rescan: bool = False,
    current_time: float | None = None,
) -> tuple[list[Path], set[str], int, int]:
    root = Path(tv_root)
    if not root.exists():
        raise FileNotFoundError(f"TV root does not exist: {tv_root}")
    if not root.is_dir():
        raise NotADirectoryError(f"TV root is not a directory: {tv_root}")

    tv_root_key = str(root.resolve())
    now = time.time() if current_time is None else current_time
    pending: list[Path] = []
    discovered_rel_paths: set[str] = set()
    skipped_unchanged = 0
    skipped_unstable = 0

    for current_root, dirnames, filenames in os.walk(root, onerror=_raise_walk_error):
        dirnames.sort()
        current_path = Path(current_root)
        for filename in sorted(filenames):
            file_path = current_path / filename
            if not file_path.is_file():
                continue
            if file_path.suffix.lower() not in video_suffixes:
                continue

            rel_posix = file_path.relative_to(root).as_posix()
            discovered_rel_paths.add(rel_posix)

            stat = file_path.stat()
            if (now - stat.st_mtime) < stability_seconds:
                skipped_unstable += 1
                continue

            if not force_rescan:
                row = connection.execute(
                    "SELECT file_size, mtime FROM tv_library_scan_state WHERE tv_root = ? AND relative_path = ?",
                    (tv_root_key, rel_posix),
                ).fetchone()
                if row is not None and row[0] == stat.st_size and row[1] == stat.st_mtime:
                    skipped_unchanged += 1
                    continue

            pending.append(file_path)

    return pending, discovered_rel_paths, skipped_unchanged, skipped_unstable


def append_jsonl_record(log_path: Path, record: dict) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, sort_keys=True) + "\n")


def scan_tv_library(
    tv_root: str | Path = TV_ROOT,
    log_path: str | Path = TV_SCAN_LOG_PATH,
    cache_db: str | Path = TV_SCAN_CACHE_DB,
    video_suffixes: set[str] | frozenset[str] = TV_SCAN_VIDEO_SUFFIXES,
    stability_seconds: int = WRITE_STABILITY_SECONDS,
    max_parallel: int = TV_SCAN_MAX_PARALLEL,
    force_rescan: bool = False,
    current_time: float | None = None,
) -> dict:
    root = Path(tv_root)
    tv_root_key = str(root.resolve())
    jsonl_path = Path(log_path)
    connection = connect_scan_state(cache_db)

    try:
        ensure_scan_state_table(connection)
        pending, discovered_rel_paths, skipped_unchanged, skipped_unstable = (
            discover_pending_tv_files(
                root,
                connection,
                video_suffixes=video_suffixes,
                stability_seconds=stability_seconds,
                force_rescan=force_rescan,
                current_time=current_time,
            )
        )
        pruned = prune_missing_state(connection, tv_root_key, discovered_rel_paths)

        counts = {
            "scanned": 0,
            "skipped_unchanged": skipped_unchanged,
            "skipped_unstable": skipped_unstable,
            "pruned": pruned,
            "structure_invalid": 0,
            "error": 0,
        }

        if pending:
            workers = max(1, min(int(max_parallel), len(pending)))
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = {
                    pool.submit(inspect_video_file, file_path, root): file_path
                    for file_path in pending
                }
                for future in as_completed(futures):
                    file_path = futures[future]
                    try:
                        record = future.result()
                    except Exception as exc:
                        counts["error"] += 1
                        error_record = _build_error_record(file_path, root, str(exc))
                        delete_scan_state(connection, tv_root_key, error_record["relative_path"])
                        append_jsonl_record(jsonl_path, error_record)
                        log.error(json.dumps(error_record, sort_keys=True))
                        continue

                    append_jsonl_record(jsonl_path, record)
                    upsert_scan_state(
                        connection,
                        tv_root_key,
                        record["relative_path"],
                        record["file_size"],
                        record["mtime"],
                        record["checked_at"],
                        record,
                    )
                    counts["scanned"] += 1
                    if not record["structure_valid"]:
                        counts["structure_invalid"] += 1
    finally:
        connection.close()

    summary = {
        "event": "tv_scan_complete",
        "tv_root": str(root),
        "log_path": str(jsonl_path),
        **counts,
    }
    log.info(json.dumps(summary, sort_keys=True))

    if counts["error"] > 0:
        raise RuntimeError(
            f"TV library scan finished with {counts['error']} file error(s); see {jsonl_path}"
        )

    return summary
