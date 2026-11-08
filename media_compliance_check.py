"""
DAG: tv_library_structure_check
==============================
Validates a TV library directory for the expected folder structure:

  Show Name (Year)/Season 0X/Show Name (Year) - SXXEXX[ - Episode Name].ext

Examples:
  The Office (2005)/Season 01/The Office (2005) - S01E01.mkv
  The Office (2005)/Season 01/The Office (2005) - S01E02 - Diversity Day.mkv
"""

from __future__ import annotations

import logging
from datetime import datetime

from airflow.exceptions import AirflowException
from airflow.sdk import Param, dag, task

from media_helpers.config import TV_ROOT
from media_helpers.tv_structure import summarize_violations, validate_tv_directory

log = logging.getLogger(__name__)


@dag(
    dag_id="tv_library_structure_check",
    description="Validate that each TV show follows Show Name (Year)/Season 0X/Show Name (Year) - SXXEXX naming conventions.",
    schedule=None,
    start_date=datetime(2024, 1, 1),
    catchup=False,
    max_active_runs=1,
    params={
        "tv_root": Param(
            str(TV_ROOT),
            type="string",
            description="TV folder containing every show in the format Show Name (Year). Set TV_ROOT or AIRFLOW_VAR_TV_ROOT. The mounted storage root can be changed via STORAGE_ROOT.",
        )
    },
    tags=["tv", "media", "compliance"],
)
def tv_library_structure_check():
    @task
    def check_tv_structure(tv_root: str) -> dict:
        log.info("Checking TV library structure for directory: %s", tv_root)
        try:
            violations = validate_tv_directory(tv_root)
        except (FileNotFoundError, NotADirectoryError) as exc:
            raise AirflowException(str(exc)) from exc

        if violations:
            summary = summarize_violations(violations)
            log.error(
                "TV library structure validation failed. Invalid paths:\n%s",
                summary,
            )
            raise AirflowException(
                f"Found {len(violations)} invalid file/folder paths under {tv_root}:\n{summary}"
            )

        log.info("TV library structure validation passed for %s", tv_root)
        return {"tv_root": tv_root, "valid": True, "violation_count": 0}

    check_tv_structure("{{ params.tv_root }}")


tv_library_structure_check()
