from __future__ import annotations

import os
import re
from pathlib import Path

from .config import TV_STRUCTURE_VIDEO_SUFFIXES


SHOW_DIR_RE = re.compile(r"^(?P<show>.+?) \((?P<year>\d{4})\)$")
SEASON_DIR_RE = re.compile(r"^Season (?P<season>\d{2})$")
EPISODE_FILE_RE = re.compile(
    r"^(?P<show>.+?) \((?P<year>\d{4})\) - S(?P<season>\d{2})E(?P<episode>\d{2})(?: - (?P<name>.+?))?(?P<ext>\.[A-Za-z0-9]+)$"
)


def validate_show_dir(name: str) -> tuple[str | None, str | None]:
    match = SHOW_DIR_RE.fullmatch(name)
    if not match:
        return None, None
    return match.group("show"), match.group("year")


def validate_episode_path(path: Path, root: Path) -> list[str]:
    relative = path.relative_to(root)
    parts = relative.parts
    violations: list[str] = []

    if len(parts) != 3:
        violations.append(
            f"{relative}: expected '<Show Name (Year)>/<Season 0X>/<Show Name (Year)> - SXXEXX[ - Episode Name].ext'"
        )
        return violations

    show_dir, season_dir, episode_name = parts
    show_name, show_year = validate_show_dir(show_dir)
    if show_name is None:
        violations.append(
            f"{relative}: folder '{show_dir}' is not in the format 'Show Name (Year)'"
        )

    season_match = SEASON_DIR_RE.fullmatch(season_dir)
    if not season_match:
        violations.append(
            f"{relative}: season folder '{season_dir}' is not in the format 'Season 0X'"
        )

    file_match = EPISODE_FILE_RE.fullmatch(episode_name)
    if not file_match:
        violations.append(
            f"{relative}: episode filename '{episode_name}' is not in the format 'Show Name (Year) - SXXEXX[ - Episode Name].ext'"
        )
        return violations

    if show_name is not None:
        if file_match.group("show") != show_name:
            violations.append(
                f"{relative}: episode file show name '{file_match.group('show')}' does not match folder show '{show_name}'"
            )
        if file_match.group("year") != show_year:
            violations.append(
                f"{relative}: episode file year '{file_match.group('year')}' does not match folder year '{show_year}'"
            )

    if season_match is not None and file_match.group("season") != season_match.group("season"):
        violations.append(
            f"{relative}: episode file season 'S{file_match.group('season')}' does not match folder '{season_dir}'"
        )

    if Path(episode_name).suffix.lower() not in TV_STRUCTURE_VIDEO_SUFFIXES:
        violations.append(
            f"{relative}: unsupported extension '{Path(episode_name).suffix}'"
        )

    return violations


def validate_tv_directory(root_dir: str | Path) -> list[str]:
    root_path = Path(root_dir)
    if not root_path.exists():
        raise FileNotFoundError(f"TV root does not exist: {root_dir}")
    if not root_path.is_dir():
        raise NotADirectoryError(f"TV root is not a directory: {root_dir}")

    violations: list[str] = []
    for current_root, dirnames, filenames in os.walk(root_path):
        current_path = Path(current_root)
        dirnames.sort()
        for dirname in sorted(dirnames):
            directory = current_path / dirname
            relative = directory.relative_to(root_path)
            if len(relative.parts) == 1:
                if validate_show_dir(dirname)[0] is None:
                    violations.append(
                        f"{relative}: root-level directory is not in the format 'Show Name (Year)'"
                    )
            elif len(relative.parts) == 2:
                if not SEASON_DIR_RE.fullmatch(dirname):
                    violations.append(
                        f"{relative}: season directory is not in the format 'Season 0X'"
                    )

        for filename in sorted(filenames):
            file_path = current_path / filename
            if file_path.suffix.lower() not in TV_STRUCTURE_VIDEO_SUFFIXES:
                continue
            violations.extend(validate_episode_path(file_path, root_path))

    return violations


def summarize_violations(violations: list[str], limit: int = 50) -> str:
    displayed = violations[:limit]
    if len(violations) > limit:
        displayed.append(f"... and {len(violations) - limit} more invalid paths")
    return "\n".join(f"- {item}" for item in displayed)
