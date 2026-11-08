from __future__ import annotations

from datetime import datetime

from airflow.decorators import dag, task

from media_helpers.chapter_scan import (
    scan_staging_media_parallel as run_staging_media_scan,
)


@task
def scan_staging_media_parallel() -> str:
    return run_staging_media_scan()


@dag(
    dag_id="tv_chapters_check",
    description=(
        "Scan staged TV media, skip unstable files, "
        "check chapter metadata with ffprobe, and cache results in SQLite."
    ),
    schedule=None,
    start_date=datetime(2024, 1, 1),
    catchup=False,
    default_args={"retries": 0},
    tags=["media", "tv", "chapters"],
)
def tv_chapters_check_dag():
    scan_staging_media_parallel()


tv_chapters_check_dag()
