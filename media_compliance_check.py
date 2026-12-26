"""
Flow: tv_library_structure_check
================================
Validates a TV library directory for the expected folder structure:

  Show Name (Year)/Season 0X/Show Name (Year) - SXXEXX[ - Episode Name].ext

Examples:
  The Office (2005)/Season 01/The Office (2005) - S01E01.mkv
  The Office (2005)/Season 01/The Office (2005) - S01E02 - Diversity Day.mkv
"""

from __future__ import annotations

from prefect import flow, get_run_logger, task

from media_helpers.config import TV_ROOT
from media_helpers.tv_structure import summarize_violations, validate_tv_directory


@task(name="check_tv_structure")
def check_tv_structure(tv_root: str) -> dict:
    log = get_run_logger()
    log.info("Checking TV library structure for directory: %s", tv_root)
    violations = validate_tv_directory(tv_root)

    if violations:
        summary = summarize_violations(violations)
        log.error(
            "TV library structure validation failed. Invalid paths:\n%s",
            summary,
        )
        raise RuntimeError(
            f"Found {len(violations)} invalid file/folder paths under {tv_root}:\n{summary}"
        )

    log.info("TV library structure validation passed for %s", tv_root)
    return {"tv_root": tv_root, "valid": True, "violation_count": 0}


@flow(
    name="tv_library_structure_check",
    description=(
        "Validate that each TV show follows "
        "Show Name (Year)/Season 0X/Show Name (Year) - SXXEXX naming conventions."
    ),
    log_prints=True,
)
def tv_library_structure_check(tv_root: str = str(TV_ROOT)) -> dict:
    return check_tv_structure(tv_root)


if __name__ == "__main__":
    tv_library_structure_check()
