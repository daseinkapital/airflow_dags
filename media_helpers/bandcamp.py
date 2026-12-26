from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path


def run_bandcamp_sync(
    cookie_path: str | Path,
    staging_dir: str | Path,
    music_dir: str | Path,
) -> str:
    cookie = Path(cookie_path)
    staging = Path(staging_dir)
    music = Path(music_dir)
    if staging.expanduser().resolve() == music.expanduser().resolve():
        raise ValueError(
            f"Bandcamp staging_dir and music_dir must be different directories: {staging}"
        )
    staging.mkdir(parents=True, exist_ok=True)
    music.mkdir(parents=True, exist_ok=True)

    if not cookie.exists():
        raise FileNotFoundError(f"Bandcamp cookie file not found: {cookie}")

    command = [
        "bandcampsync",
        "-c",
        str(cookie),
        "-d",
        str(staging),
        "-f",
        "mp3-320",
        "-t",
        str(staging),
    ]
    print(f"Running Bandcamp sync: {' '.join(command)}")
    process = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    if process.stdout is not None:
        for line in process.stdout:
            print(line, end="")

    return_code = process.wait()
    if return_code != 0:
        raise RuntimeError(f"bandcampsync failed with exit code {return_code}")
    return str(staging)


def discover_album_dirs(staging_dir: str | Path) -> list[str]:
    staging = Path(staging_dir)
    if not staging.exists():
        raise FileNotFoundError(
            f"Bandcamp staging directory does not exist: {staging_dir}"
        )

    return [
        str(child)
        for child in sorted(staging.iterdir())
        if child.is_dir()
        and not child.name.startswith(".")
        and child.name not in {"music", "downloads"}
    ]


def merge_album_into_music(
    album_dir: str | Path,
    music_dir: str | Path,
) -> str:
    source = Path(album_dir)
    if not source.is_dir():
        raise FileNotFoundError(f"Album directory not found: {album_dir}")

    music = Path(music_dir)
    music.mkdir(parents=True, exist_ok=True)
    destination = music / source.name
    if source.expanduser().resolve() == destination.expanduser().resolve():
        raise ValueError(
            f"Refusing to merge album directory into itself: {source}"
        )
    destination.mkdir(parents=True, exist_ok=True)

    for source_root, _, files in os.walk(source):
        source_root_path = Path(source_root)
        relative_root = source_root_path.relative_to(source)
        target_root = destination / relative_root
        target_root.mkdir(parents=True, exist_ok=True)

        for filename in files:
            source_file = source_root_path / filename
            destination_file = target_root / filename
            if destination_file.exists():
                print(f"Replacing existing file: {destination_file}")
                destination_file.unlink()
            shutil.move(str(source_file), str(destination_file))

    for path in sorted(source.rglob("*"), reverse=True):
        if path.is_file():
            path.unlink()
        elif path.is_dir():
            try:
                path.rmdir()
            except OSError:
                pass

    if source.exists():
        try:
            source.rmdir()
        except OSError:
            pass

    print(f"Moved album from {source} to {destination}")
    return str(destination)
