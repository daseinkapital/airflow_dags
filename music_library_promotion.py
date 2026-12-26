from __future__ import annotations

from contextlib import contextmanager
import logging
from typing import Annotated

from prefect import flow, get_run_logger, task
from pydantic import Field

from music_library import promote_from_summary, validate_stage
from music_library.config import ARTIST_LIMIT, DRY_RUN, MUSIC_PROD_DIR, MUSIC_STAGE_DIR


class _PrefectRunLogHandler(logging.Handler):
    def __init__(self, run_logger: logging.LoggerAdapter) -> None:
        super().__init__(level=logging.INFO)
        self._run_logger = run_logger

    def emit(self, record: logging.LogRecord) -> None:
        self._run_logger.log(record.levelno, record.getMessage())


@contextmanager
def _forward_music_library_logs():
    run_logger = get_run_logger()
    logger = logging.getLogger("music_library")
    previous_level = logger.level
    handler = _PrefectRunLogHandler(run_logger)
    logger.addHandler(handler)
    if previous_level == logging.NOTSET or previous_level > logging.INFO:
        logger.setLevel(logging.INFO)
    try:
        yield
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous_level)


@task(name="validate")
def validate(stage_dir: str, dry_run: bool, artist_limit: int) -> dict:
    with _forward_music_library_logs():
        return validate_stage(stage_dir, dry_run, artist_limit)


@task(name="promote")
def promote(summary: dict, prod_dir: str, dry_run: bool) -> dict:
    with _forward_music_library_logs():
        result = promote_from_summary(summary, prod_dir, dry_run)
    validation_errors = result["validation_errors"]
    promotion_errors = result["promotion_errors"]
    if validation_errors or promotion_errors:
        raise RuntimeError(
            f"{len(validation_errors)} validation error(s); "
            f"{len(promotion_errors)} promotion error(s)"
        )
    return result


@flow(
    name="validate_music_library",
    description="Validate staged Spytify albums and promote clean albums to production.",
    log_prints=True,
)
def validate_music_library(
    music_stage_dir: str = MUSIC_STAGE_DIR,
    music_prod_dir: str = MUSIC_PROD_DIR,
    dry_run: bool = DRY_RUN,
    artist_limit: Annotated[int, Field(ge=0)] = ARTIST_LIMIT,
) -> dict:
    summary = validate(music_stage_dir, dry_run, artist_limit)
    return promote(summary, music_prod_dir, dry_run)


if __name__ == "__main__":
    validate_music_library()
