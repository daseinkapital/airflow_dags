from __future__ import annotations

from datetime import datetime, timezone

from airflow.sdk import Param, dag, task

from music_library import promote_from_summary, validate_stage
from music_library.config import ARTIST_LIMIT, DRY_RUN, MUSIC_PROD_DIR, MUSIC_STAGE_DIR


@dag(
    dag_id='validate_music_library',
    description='Validate staged Spytify albums and promote clean albums to production.',
    schedule=None,
    start_date=datetime(2025, 1, 1, tzinfo=timezone.utc),
    catchup=False,
    params={
        'music_stage_dir': Param(MUSIC_STAGE_DIR, type='string'),
        'music_prod_dir': Param(MUSIC_PROD_DIR, type='string'),
        'dry_run': Param(DRY_RUN, type='boolean'),
        'artist_limit': Param(ARTIST_LIMIT, type='integer', minimum=0),
    },
    render_template_as_native_obj=True,
    tags=['music', 'spytify'],
)
def validate_music_library():
    @task
    def validate(stage_dir: str, dry_run: bool, artist_limit: int) -> dict:
        return validate_stage(stage_dir, dry_run, artist_limit)

    @task
    def promote(summary: dict, prod_dir: str, dry_run: bool) -> dict:
        result = promote_from_summary(summary, prod_dir, dry_run)
        validation_errors = result['validation_errors']
        promotion_errors = result['promotion_errors']
        if validation_errors or promotion_errors:
            raise RuntimeError(
                f'{len(validation_errors)} validation error(s); '
                f'{len(promotion_errors)} promotion error(s)'
            )
        return result

    summary = validate(
        '{{ params.music_stage_dir }}',
        '{{ params.dry_run }}',
        '{{ params.artist_limit }}',
    )
    promote(
        summary,
        '{{ params.music_prod_dir }}',
        '{{ params.dry_run }}',
    )


validate_music_library()
