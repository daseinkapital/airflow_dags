"""
Flow: scan_tv_library
=====================
Scans the TV library for new or modified video files, runs media and structure
checks (chapters, duration, max volume, subtitles, languages, and folder/file
naming compliance), caches file state in SQLite to skip unchanged files, and
logs structured JSONL records for downstream visualization/metrics ingestion.
"""

from __future__ import annotations

from typing import Annotated

from prefect import flow, task
from pydantic import Field

from media_helpers.config import (
    TV_ROOT,
    TV_SCAN_CACHE_DB,
    TV_SCAN_LOG_PATH,
    TV_SCAN_MAX_PARALLEL,
)
from media_helpers.tv_scan import scan_tv_library as run_tv_library_scan


@task(name="scan_tv_library", retries=1, retry_delay_seconds=120)
def scan_tv_library_task(
    tv_root: str,
    log_path: str,
    cache_db: str,
    max_parallel: int,
    force_rescan: bool,
) -> dict:
    return run_tv_library_scan(
        tv_root=tv_root,
        log_path=log_path,
        cache_db=cache_db,
        max_parallel=max_parallel,
        force_rescan=force_rescan,
    )


@flow(
    name="scan_tv_library",
    description=(
        "Scan TV library files for chapters, duration, max volume, subtitles, "
        "languages, and naming compliance, logging structured JSONL results."
    ),
    log_prints=True,
)
def scan_tv_library(
    tv_root: str = str(TV_ROOT),
    log_path: str = str(TV_SCAN_LOG_PATH),
    cache_db: str = str(TV_SCAN_CACHE_DB),
    max_parallel: Annotated[int, Field(ge=1)] = TV_SCAN_MAX_PARALLEL,
    force_rescan: bool = False,
) -> dict:
    return scan_tv_library_task(
        tv_root=tv_root,
        log_path=log_path,
        cache_db=cache_db,
        max_parallel=max_parallel,
        force_rescan=force_rescan,
    )


if __name__ == "__main__":
    scan_tv_library()
