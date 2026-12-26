from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path


def run_ffprobe(file_path: Path, *flags: str) -> dict:
    executable = shutil.which("ffprobe")
    if executable is None:
        raise FileNotFoundError("ffprobe not found on PATH")

    result = subprocess.run(
        [
            executable,
            "-v",
            "error",
            "-print_format",
            "json",
            *flags,
            str(file_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        error_text = (result.stderr or result.stdout).strip()
        raise RuntimeError(f"ffprobe failed for {file_path}: {error_text}")

    stdout = result.stdout.strip()
    if not stdout:
        return {}

    try:
        return json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"ffprobe returned invalid JSON for {file_path}: {exc}") from exc


def probe_media(file_path: Path) -> dict:
    return run_ffprobe(file_path, "-show_format", "-show_streams", "-show_chapters")


def has_chapters(file_path: Path) -> bool:
    return bool(run_ffprobe(file_path, "-show_chapters").get("chapters") or [])
