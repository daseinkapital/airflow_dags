from __future__ import annotations

from datetime import datetime

from airflow.sdk import dag, task

from media_helpers.bandcamp import (
    discover_album_dirs,
    merge_album_into_music,
    run_bandcamp_sync,
)
from media_helpers.config import BANDCAMP_COOKIE_PATH, BANDCAMP_STAGING_DIR, MUSIC_DIR


@dag(start_date=datetime(2026, 1, 1), schedule="@hourly")
def process_bandcamp_files():
    @task
    def sync_bandcamp_downloads() -> str:
        return run_bandcamp_sync(
            BANDCAMP_COOKIE_PATH,
            BANDCAMP_STAGING_DIR,
            MUSIC_DIR,
        )

    @task
    def list_album_dirs(staging_dir: str) -> list[str]:
        return discover_album_dirs(staging_dir)

    @task
    def move_album(album_dir: str) -> str:
        return merge_album_into_music(album_dir, MUSIC_DIR)

    sync_task = sync_bandcamp_downloads()
    album_dirs = list_album_dirs(sync_task)
    moved_albums = move_album.expand(album_dir=album_dirs)

    sync_task >> album_dirs >> moved_albums


process_bandcamp_files()