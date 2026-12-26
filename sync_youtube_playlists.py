"""
Flow: sync_youtube_playlists
============================
Daily incremental sync of configured YouTube playlists to server directories.
Seeds a per-folder yt-dlp download archive from existing `[video_id]` filenames
so newly downloaded MP4 files omit the YouTube video ID, walks each playlist in
reverse (newest bottom additions first) stopping at the first known video, and
skips downloading when no new videos are found.
"""

from __future__ import annotations

from prefect import flow, task

from media_helpers.config import YOUTUBE_PLAYLIST_MAPPINGS
from media_helpers.youtube_playlist import (
    download_playlist_videos,
    plan_playlist_downloads,
)


@task(name="check_playlists", retries=1, retry_delay_seconds=300)
def check_playlists(
    playlists: dict[str, str],
    dry_run: bool,
) -> list[dict]:
    return plan_playlist_downloads(
        playlists=playlists,
        dry_run=dry_run,
    )


@task(name="download_playlist", retries=1, retry_delay_seconds=300)
def download_playlist(plan: dict) -> dict:
    return download_playlist_videos(plan)


@flow(
    name="sync_youtube_playlists",
    description=(
        "Incrementally check configured YouTube playlists against server folders "
        "and download newly added videos as MP4 via yt-dlp."
    ),
    log_prints=True,
)
def sync_youtube_playlists(
    playlists: dict[str, str] | None = None,
    dry_run: bool = False,
) -> list[dict]:
    resolved_playlists = (
        dict(YOUTUBE_PLAYLIST_MAPPINGS) if playlists is None else playlists
    )
    plans = check_playlists(resolved_playlists, dry_run)
    if not plans:
        return []
    return download_playlist.map(plans).result()


if __name__ == "__main__":
    sync_youtube_playlists()
