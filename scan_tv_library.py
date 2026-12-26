"""
DAG: scan_tv_library
====================
Scans the TV library for new or modified video files, runs media and structure
checks (chapters, duration, max volume, subtitles, languages, and folder/file
naming compliance), caches file state in SQLite to skip unchanged files, and
logs structured JSONL records for downstream visualization/metrics ingestion.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from airflow.sdk import Param, dag, task

from media_helpers.config import (
    TV_ROOT,
    TV_SCAN_CACHE_DB,
    TV_SCAN_LOG_PATH,
    TV_SCAN_MAX_PARALLEL,
)
from media_helpers.tv_scan import scan_tv_library as run_tv_library_scan


@dag(
    dag_id="scan_tv_library",
    description=(
        "Scan TV library files for chapters, duration, max volume, subtitles, "
        "languages, and naming compliance, logging structured JSONL results."
    ),
    schedule=None,
    start_date=datetime(2025, 1, 1, tzinfo=timezone.utc),
    catchup=False,
    max_active_runs=1,
    default_args={
        "retries": 1,
        "retry_delay": timedelta(minutes=2),
    },
    params={
        "tv_root": Param(
            str(TV_ROOT),
            type="string",
            description="TV library root directory to scan.",
        ),
        "log_path": Param(
            str(TV_SCAN_LOG_PATH),
            type="string",
            description="Destination JSONL file for structured per-file check results.",
        ),
        "cache_db": Param(
            str(TV_SCAN_CACHE_DB),
            type="string",
            description="SQLite database tracking file size/mtime to skip unchanged files.",
        ),
        "max_parallel": Param(
            TV_SCAN_MAX_PARALLEL,
            type="integer",
            minimum=1,
            description="Maximum number of files to inspect concurrently.",
        ),
        "force_rescan": Param(
            False,
            type="boolean",
            description="Re-check all video files even if unchanged since the last scan.",
        ),
    },
    render_template_as_native_obj=True,
    tags=["media", "tv", "ffmpeg"],
)
def scan_tv_library_dag():
    @task
    def scan_tv_library(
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

    scan_tv_library(
        "{{ params.tv_root }}",
        "{{ params.log_path }}",
        "{{ params.cache_db }}",
        "{{ params.max_parallel }}",
        "{{ params.force_rescan }}",
    )


scan_tv_library_dag()
