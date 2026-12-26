from __future__ import annotations

from pathlib import Path

from prefect import flow, task, unmapped

from media_helpers.bandcamp import (
    discover_album_dirs,
    merge_album_into_music,
    run_bandcamp_sync,
)
from media_helpers.config import BANDCAMP_COOKIE_PATH, BANDCAMP_STAGING_DIR, MUSIC_DIR


@task(name="sync_bandcamp_downloads")
def sync_bandcamp_downloads(
    cookie_path: str = str(BANDCAMP_COOKIE_PATH),
    staging_dir: str = str(BANDCAMP_STAGING_DIR),
    music_dir: str = str(MUSIC_DIR),
) -> str:
    return run_bandcamp_sync(
        cookie_path,
        staging_dir,
        music_dir,
    )


@task(name="list_album_dirs")
def list_album_dirs(staging_dir: str) -> list[str]:
    return discover_album_dirs(staging_dir)


@task(name="move_album")
def move_album(album_dir: str, music_dir: str = str(MUSIC_DIR)) -> str:
    return merge_album_into_music(album_dir, music_dir)


@flow(
    name="process_bandcamp_files",
    description="Sync Bandcamp purchases into staging and merge downloaded albums into the music library.",
    log_prints=True,
)
def process_bandcamp_files(
    cookie_path: str = str(BANDCAMP_COOKIE_PATH),
    staging_dir: str = str(BANDCAMP_STAGING_DIR),
    music_dir: str = str(MUSIC_DIR),
) -> list[str]:
    if Path(staging_dir).expanduser().resolve() == Path(music_dir).expanduser().resolve():
        raise ValueError(
            f"staging_dir and music_dir must be different directories: {staging_dir}"
        )
    synced_dir = sync_bandcamp_downloads(
        cookie_path=cookie_path,
        staging_dir=staging_dir,
        music_dir=music_dir,
    )
    album_dirs = list_album_dirs(synced_dir)
    if not album_dirs:
        return []
    return move_album.map(album_dirs, music_dir=unmapped(music_dir)).result()


if __name__ == "__main__":
    process_bandcamp_files()
