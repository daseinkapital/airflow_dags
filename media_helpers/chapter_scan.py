from __future__ import annotations

import os
import sqlite3
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

from .config import (
    CHAPTER_CACHE_DB,
    CHAPTER_SCAN_VIDEO_SUFFIXES,
    CHAPTER_STAGING_DIR,
    MEDIA_TYPE,
    WRITE_STABILITY_SECONDS,
)
from .ffprobe import has_chapters


def connect_cache(db_path: str | Path) -> sqlite3.Connection:
    connection = sqlite3.connect(db_path)
    connection.execute("PRAGMA journal_mode=WAL;")
    connection.execute("PRAGMA synchronous=NORMAL;")
    connection.execute("PRAGMA temp_store=MEMORY;")
    return connection


def ensure_cache_table(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS media_metadata_cache (
            media_type TEXT NOT NULL,
            id TEXT NOT NULL,
            path TEXT NOT NULL,
            file_size INTEGER NOT NULL,
            mtime REAL NOT NULL,
            has_chapters INTEGER NOT NULL,
            checked_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (media_type, id)
        )
        """
    )
    connection.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_media_metadata_cache_tv_state
        ON media_metadata_cache (media_type, file_size, mtime)
        """
    )
    connection.commit()


def find_pending_files(
    staging_dir: str | Path,
    connection: sqlite3.Connection,
    media_type: str,
    video_suffixes: set[str] | frozenset[str],
    stability_seconds: int,
    current_time: float | None = None,
) -> list[str]:
    staging = Path(staging_dir)
    now = time.time() if current_time is None else current_time
    files_to_process: list[str] = []

    for file_path in sorted(staging.rglob("*")):
        if not file_path.is_file():
            continue
        if file_path.suffix.lower() not in video_suffixes:
            continue

        stat = file_path.stat()
        if (now - stat.st_mtime) < stability_seconds:
            continue

        row = connection.execute(
            "SELECT file_size, mtime FROM media_metadata_cache WHERE media_type = ? AND id = ?",
            (media_type, file_path.name),
        ).fetchone()
        if row is None or row[0] != stat.st_size or row[1] != stat.st_mtime:
            files_to_process.append(str(file_path.resolve()))

    return files_to_process


def process_single_file(
    file_path_str: str,
    media_type: str = MEDIA_TYPE,
) -> tuple[str, str, bool]:
    file_path = Path(file_path_str)
    return media_type, file_path.name, has_chapters(file_path)


def upsert_cache_result(
    connection: sqlite3.Connection,
    media_type: str,
    file_id: str,
    source_path: str,
    file_size: int,
    mtime: float,
    has_chapters: bool,
) -> None:
    connection.execute(
        """
        INSERT INTO media_metadata_cache (
            media_type,
            id,
            path,
            file_size,
            mtime,
            has_chapters,
            checked_at
        )
        VALUES (?, ?, ?, ?, ?, ?, datetime('now'))
        ON CONFLICT(media_type, id) DO UPDATE SET
            path = excluded.path,
            file_size = excluded.file_size,
            mtime = excluded.mtime,
            has_chapters = excluded.has_chapters,
            checked_at = excluded.checked_at
        """,
        (
            media_type,
            file_id,
            source_path,
            file_size,
            mtime,
            int(has_chapters),
        ),
    )
    connection.commit()


def scan_staging_media_parallel(
    staging_dir: str | Path = CHAPTER_STAGING_DIR,
    cache_db: str | Path = CHAPTER_CACHE_DB,
    media_type: str = MEDIA_TYPE,
    video_suffixes: set[str] | frozenset[str] = CHAPTER_SCAN_VIDEO_SUFFIXES,
    stability_seconds: int = WRITE_STABILITY_SECONDS,
) -> str:
    staging = Path(staging_dir)
    staging.mkdir(parents=True, exist_ok=True)

    connection = connect_cache(cache_db)
    try:
        ensure_cache_table(connection)
        files_to_process = find_pending_files(
            staging,
            connection,
            media_type,
            video_suffixes,
            stability_seconds,
        )
    finally:
        connection.close()

    if not files_to_process:
        return "No new files to process."

    max_workers = max(1, min(len(files_to_process), os.cpu_count() or 1))
    print(
        f"Processing {len(files_to_process)} files in parallel with {max_workers} workers..."
    )

    with ProcessPoolExecutor(max_workers=max_workers) as executor:
        futures = {
            executor.submit(process_single_file, file_path, media_type): file_path
            for file_path in files_to_process
        }
        write_connection = connect_cache(cache_db)
        try:
            for future in as_completed(futures):
                source_path = futures[future]
                try:
                    result_media_type, file_id, contains_chapters = future.result()
                    stat = Path(source_path).stat()
                    upsert_cache_result(
                        write_connection,
                        result_media_type,
                        file_id,
                        source_path,
                        stat.st_size,
                        stat.st_mtime,
                        contains_chapters,
                    )
                except Exception as exc:
                    print(f"Failed to process {source_path}: {exc}")
        finally:
            write_connection.close()

    return f"Processed {len(files_to_process)} files."
