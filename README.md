# Media Prefect Flows

Documentation for the self-hosted Prefect 3 flows in this repository. Additional flows will be added here as they are documented.

## Shared Configuration

All media paths are derived from `STORAGE_ROOT` (`shared_utility/config.py`), resolved in order from:

1. `STORAGE_ROOT` environment variable
2. `PREFECT_STORAGE_ROOT` environment variable
3. Default: `/opt/prefect/data/desktop/external`

Deployments, schedules, tags, and concurrency limits for all flows are declared in `prefect.yaml`:

```bash
prefect deploy --all
```

---

## Music Library Flows

### Spytify Music Library Promotion (`validate_music_library`)

- **Flow file:** `music_library_promotion.py`
- **Deployment:** `validate-music-library` (`prefect.yaml`)
- **Package:** `music_library/` (`config.py`, `pipeline.py`, `metadata.py`, `tracks.py`, `cover_art.py`, `promotion.py`)
- **Schedule:** Manual
- **Tags:** `music`, `spytify`
- **Default paths:**
  - Staging: `<STORAGE_ROOT>/staging/music/spytify`
  - Production: `<STORAGE_ROOT>/music/spytify`
- **Parameters:**
  - `music_stage_dir` (`string`): Staging root containing `<artist>/<album>/<track>.<ext>` directories.
  - `music_prod_dir` (`string`): Production destination root.
  - `dry_run` (`boolean`, default `False`): Preview tag, cover, rename, and promotion actions without modifying files.
  - `artist_limit` (`integer`, default `0`): Maximum number of artist directories to process (`0` = no limit).

#### Task Flow

`validate` -> `promote`

1. **`validate` (`music_library.validate_stage`)**
   Scans `<stage>/<artist>/<album>/` for audio files (`.mp3`, `.flac`, `.m4a`, `.mp4`, `.ogg`, `.opus`, `.aac`, `.wav`, `.wma`) and runs three steps per album:
   - **Album resolution (`metadata.py`, `pipeline.py`):**
     - Uses the folder name as-is whenever it is not a placeholder. Only placeholder names (`""`, `Untitled`, `Untitled Album`, `Unknown`, `Unknown Album`, `Various Artists`, `Compilation`, `Misc`, `Miscellaneous`, ignoring trailing `(YYYY)`) trigger resolution — real albums containing words like `live`, `hits`, `singles`, or `soundtrack` are left alone.
     - For placeholder folders, checks existing track `album` tags first:
       - If tracks have conflicting usable `album` tags, resolution is skipped and a validation error is recorded.
       - If tracks unanimously agree on a usable `album` tag (covering at least half the files), that tag is used without querying MusicBrainz.
       - Otherwise, queries MusicBrainz (throttled to 1 req/s) and accepts a candidate release only when the artist matches and **all** tracks in the folder match the release (using release track titles with recording-title fallback), preferring studio digital releases over compilations/live releases.
     - Renames/merges the staged album directory to the sanitized album name (rejecting empty or dot-only names and pre-checking for destination filename collisions to avoid partial moves).
   - **Track tag & filename sync (`tracks.py`):**
     - Preserves existing unambiguous `title`, `artist` (including featured artists), `album`, and `comment` tags.
     - Fills missing `artist` and `title` tags, normalizes `albumartist` when missing or comma-mismatched, and replaces missing/placeholder/unusable `album` tags.
     - Populates missing `tracknumber` (and `discnumber` for multi-disc releases) from MusicBrainz and tags tracks as recorded by Spytify (`encodedby=spytify`, plus `comment=recorded with spytify` if no comment exists).
     - Renames files to `NN - <title>.<ext>` (or `D-NN - <title>.<ext>` for multi-disc releases). Missing track numbers or filename collisions are recorded as errors.
   - **Cover art sync (`cover_art.py`):**
     - Ensures a `cover.jpg` sized to at most `300x300` exists in the album folder: reuses/resizes an existing `cover.{jpg,jpeg,png,webp}`, otherwise extracts embedded art from the audio files, otherwise downloads from iTunes or Cover Art Archive (reusing cached MusicBrainz release/release-group IDs).
     - Embeds `cover.jpg` into ID3, FLAC, and MP4 tracks, skipping files that already contain identical front cover art.

2. **`promote` (`music_library.promote_from_summary`)**
   - Promotes only albums with zero validation errors; failed albums remain in staging.
   - Rejects paths escaping the configured roots and refuses symlinks.
   - Merges each clean album tree into `<prod>/<artist>/<album>/` using atomic copy-and-replace per file (overwriting conflicting files while preserving production-only files), then removes moved source files and empty staging directories.
   - Raises `RuntimeError` after promoting clean albums if any validation or promotion errors occurred so the flow run alerts on failures.

---

### Bandcamp Processing (`process_bandcamp_files`)

- **Flow file:** `process_bandcamp_files.py`
- **Deployment:** `process-bandcamp-files` (`prefect.yaml`)
- **Helpers:** `media_helpers/bandcamp.py`, `media_helpers/config.py`
- **Schedule:** Hourly (`0 * * * *` UTC)
- **Paths:**
  - Cookie file: `BANDCAMP_COOKIE_PATH` env var (default `/opt/prefect/config/bc-cookie.txt`)
  - Staging: `<STORAGE_ROOT>/staging/music/bandcamp`
  - Destination: `<STORAGE_ROOT>/music`

#### Task Flow

`sync_bandcamp_downloads` -> `list_album_dirs` -> `move_album.map(...)`

1. **`sync_bandcamp_downloads` (`media_helpers.bandcamp.run_bandcamp_sync`)**
   - Ensures staging and destination directories exist and verifies the Bandcamp cookie file is present.
   - Executes `bandcampsync -c <cookie> -d <staging> -f mp3-320 -t <staging>`, streaming stdout/stderr to the task log and raising `RuntimeError` on a non-zero exit code.
2. **`list_album_dirs` (`media_helpers.bandcamp.discover_album_dirs`)**
   - Lists sorted top-level directories under `<STORAGE_ROOT>/staging/music/bandcamp`, excluding hidden directories (starting with `.`) and internal directories (`music`, `downloads`).
3. **`move_album` (`media_helpers.bandcamp.merge_album_into_music`)**
   - Dynamically mapped across each discovered album directory.
   - Recursively moves all files from `<staging>/<album>/` into `<STORAGE_ROOT>/music/<album>/`, replacing any existing file at the same relative path while preserving unrelated files in the destination.
   - Cleans up emptied subdirectories and the staged album directory after moving.

---

## TV Library Flows

### TV Library Scan (`scan_tv_library`)

- **Flow file:** `scan_tv_library.py`
- **Deployment:** `scan-tv-library` (`prefect.yaml`)
- **Helpers:** `media_helpers/tv_scan.py`, `media_helpers/ffprobe.py`, `media_helpers/tv_structure.py`, `media_helpers/config.py`
- **Schedule:** Manual
- **Tags:** `media`, `tv`, `ffmpeg`
- **Default paths:**
  - TV root: `<STORAGE_ROOT>/tv`
  - JSONL log: `<STORAGE_ROOT>/logs/tv_library_scan.jsonl`
  - State DB: `<STORAGE_ROOT>/media_cache.db` (`tv_library_scan_state` table)
- **Parameters:**
  - `tv_root` (`string`): TV library directory to scan.
  - `log_path` (`string`): Destination JSONL file for structured per-file check records.
  - `cache_db` (`string`): SQLite database storing `(relative_path, file_size, mtime)` to skip unchanged files.
  - `max_parallel` (`integer`, default `4`): Maximum number of files inspected concurrently.
  - `force_rescan` (`boolean`, default `False`): Re-check all files even if unchanged since the last scan.

#### Checks & Output

Skips files modified within 60 seconds (write-stability window) and files whose `(file_size, mtime)` match the SQLite state table, prunes deleted/moved paths from state, and appends one JSON object per inspected file to `log_path`:

- **Chapters:** `has_chapters`, `chapter_count` (via `ffprobe`)
- **Duration:** `duration_seconds` (via `ffprobe`)
- **Max volume:** `max_volume_db`, `mean_volume_db` (via `ffmpeg -af volumedetect`, audio-only)
- **Subtitles:** `has_subtitles`, `subtitle_languages`, `subtitles` (`index`, `language`, `codec`, `title`, `default`, `forced`)
- **Languages:** `audio_languages` (ISO language codes, defaulting missing tags to `"und"`)
- **Naming compliance:** `structure_valid`, `structure_violations` validating `<Show Name (Year)>/Season <##>/<Show Name (Year)> - S##E##[ - <Episode Title>].ext`

---

## YouTube Flows

### YouTube Playlist Sync (`sync_youtube_playlists`)

- **Flow file:** `sync_youtube_playlists.py`
- **Deployment:** `sync-youtube-playlists` (`prefect.yaml`)
- **Helpers:** `media_helpers/youtube_playlist.py`, `media_helpers/config.py`
- **Schedule:** Daily (`0 0 * * *` UTC)
- **Tags:** `media`, `youtube`, `yt-dlp`
- **Default mappings (`YOUTUBE_PLAYLIST_MAPPINGS` in `media_helpers/config.py`):**
  - `https://www.youtube.com/playlist?list=PLvTeecKVe6Or28HsvzEo2BbJmps0cHYw7` -> `music_videos` (`<STORAGE_ROOT>/music_videos`)
  - Add more playlists by adding `"playlist_url": "folder"` entries to `YOUTUBE_PLAYLIST_MAPPINGS` or via the `playlists` flow parameter.
- **Parameters:**
  - `playlists` (`object`, optional): Mapping of `playlist_url -> folder` (defaults to `YOUTUBE_PLAYLIST_MAPPINGS`). Folder paths must stay within `STORAGE_ROOT` (relative paths resolve beneath `STORAGE_ROOT`).
  - `dry_run` (`boolean`, default `False`): Check playlists for new videos without updating archives or downloading.

#### Task Flow

`check_playlists` -> `download_playlist.map(...)`

1. **`check_playlists` (`media_helpers.youtube_playlist.plan_playlist_downloads`)**
   - Reads `<output_dir>/.yt-dlp-archive.txt` and scans existing video files for legacy trailing `[VIDEO_ID]` markers, seeding any discovered disk IDs into the archive so future downloads can omit the video ID from filenames.
   - Runs `yt-dlp --flat-playlist --dump-json --playlist-reverse` to inspect each playlist from the bottom (newest additions) upward and terminates immediately upon hitting that playlist's watermark (`.yt-dlp-watermark-<list_id>.txt`) — or the first known video ID on initial bootstrap — while skipping videos already in the shared folder archive so multiple playlists can safely target the same folder.
   - Emits download plans only for playlists with new videos (returning `[]` when up to date or in `dry_run` mode so the downstream download task is skipped).
2. **`download_playlist` (`media_helpers.youtube_playlist.download_playlist_videos`)**
   - Dynamically mapped across playlists with new videos; skipped automatically when no new videos exist.
   - Downloads each newly discovered video into a per-video staging directory as MP4 (`bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b` with `--merge-output-format mp4 --remux-video mp4`) using `%(title)s.%(ext)s`, moves it into `<output_dir>` (disambiguating same-title collisions as `Title (2).mp4`), and updates `.yt-dlp-archive.txt` and the playlist watermark only after files are in place.

---

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```
