from __future__ import annotations

from typing import Annotated

from prefect import flow, task
from pydantic import Field

from music_library import promote_from_summary, validate_stage
from music_library.config import ARTIST_LIMIT, DRY_RUN, MUSIC_PROD_DIR, MUSIC_STAGE_DIR


@task(name="validate")
def validate(stage_dir: str, dry_run: bool, artist_limit: int) -> dict:
    return validate_stage(stage_dir, dry_run, artist_limit)


@task(name="promote")
def promote(summary: dict, prod_dir: str, dry_run: bool) -> dict:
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
