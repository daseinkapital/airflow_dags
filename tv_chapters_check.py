from __future__ import annotations

from prefect import flow, task

from media_helpers.chapter_scan import (
    scan_staging_media_parallel as run_staging_media_scan,
)


@task(name="scan_staging_media_parallel", retries=0)
def scan_staging_media_parallel() -> str:
    return run_staging_media_scan()


@flow(
    name="tv_chapters_check",
    description=(
        "Scan staged TV media, skip unstable files, "
        "check chapter metadata with ffprobe, and cache results in SQLite."
    ),
    log_prints=True,
)
def tv_chapters_check() -> str:
    return scan_staging_media_parallel()


if __name__ == "__main__":
    tv_chapters_check()
