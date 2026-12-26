"""
DAG: sync_youtube_playlists
===========================
Daily incremental sync of configured YouTube playlists to server directories.
Seeds a per-folder yt-dlp download archive from existing `[video_id]` filenames
so newly downloaded MP4 files omit the YouTube video ID, walks each playlist in
reverse (newest bottom additions first) stopping at the first known video, and
skips downloading when no new videos are found.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from airflow.sdk import Param, dag, task

from media_helpers.config import YOUTUBE_PLAYLISTS
from media_helpers.youtube_playlist import (
    download_playlist_videos,
    plan_playlist_downloads,
)


@dag(
    dag_id="sync_youtube_playlists",
    description=(
        "Incrementally check configured YouTube playlists against server folders "
        "and download newly added videos as MP4 via yt-dlp."
    ),
    schedule="@daily",
    start_date=datetime(2025, 1, 1, tzinfo=timezone.utc),
    catchup=False,
    max_active_runs=1,
    default_args={
        "retries": 1,
        "retry_delay": timedelta(minutes=5),
    },
    params={
        "playlists": Param(
            YOUTUBE_PLAYLISTS,
            type="array",
            description=(
                "List of playlist targets ({name, playlist_url, output_dir}). "
                "Relative output_dir paths are resolved beneath STORAGE_ROOT."
            ),
        ),
        "dry_run": Param(
            False,
            type="boolean",
            description="Check playlists for new videos without modifying archives or downloading.",
        ),
    },
    render_template_as_native_obj=True,
    tags=["media", "youtube", "yt-dlp"],
)
def sync_youtube_playlists_dag():
    @task
    def check_playlists(
        playlists: list[dict[str, str]],
        dry_run: bool,
    ) -> list[dict]:
        return plan_playlist_downloads(
            playlists=playlists,
            dry_run=dry_run,
        )

    @task
    def download_playlist(plan: dict) -> dict:
        return download_playlist_videos(plan)

    plans = check_playlists(
        "{{ params.playlists }}",
        "{{ params.dry_run }}",
    )
    download_playlist.expand(plan=plans)


sync_youtube_playlists_dag()
