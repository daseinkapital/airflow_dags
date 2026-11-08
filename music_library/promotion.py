from __future__ import annotations

import logging
import shutil
import tempfile
from contextlib import suppress
from pathlib import Path

log = logging.getLogger(__name__)


def child_path(root: Path, relative_path: Path) -> Path:
    if relative_path.is_absolute() or '..' in relative_path.parts:
        raise ValueError(f'Path must stay within its configured root: {relative_path}')
    root = root.resolve()
    path = (root / relative_path).resolve()
    path.relative_to(root)
    return path


def move_file(src: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and not dest.is_file():
        raise IsADirectoryError(f'Cannot replace non-file destination: {dest}')
    with tempfile.NamedTemporaryFile(dir=dest.parent, prefix=f'.{dest.name}.', delete=False) as temporary:
        temp_path = Path(temporary.name)
    try:
        shutil.copy2(src, temp_path)
        temp_path.replace(dest)
        src.unlink()
    finally:
        with suppress(OSError):
            temp_path.unlink()


def merge_album_tree(src: Path, dest: Path) -> None:
    if dest.exists() and not dest.is_dir():
        raise NotADirectoryError(f'Cannot merge album into non-directory destination: {dest}')
    dest.mkdir(parents=True, exist_ok=True)
    for item in sorted(src.iterdir(), key=lambda path: path.name.lower()):
        target = dest / item.name
        if item.is_symlink():
            raise ValueError(f'Refusing to move symbolic link: {item}')
        if item.is_dir():
            merge_album_tree(item, target)
        elif item.is_file():
            move_file(item, target)
        else:
            raise ValueError(f'Unsupported filesystem entry: {item}')
    src.rmdir()


def promote_albums(
    stage_dir: str,
    prod_dir: str,
    relative_paths: list[str],
    dry_run: bool,
) -> list[str]:
    stage_path = Path(stage_dir).expanduser().resolve()
    prod_path = Path(prod_dir).expanduser().resolve()
    errors = []
    for relative in relative_paths:
        try:
            relative_path = Path(relative)
            src = child_path(stage_path, relative_path)
            dest = child_path(prod_path, relative_path)
            if not src.is_dir():
                raise NotADirectoryError(f'Clean album is not a directory: {src}')
            if dry_run:
                log.info('Would promote: %s -> %s', src, dest)
                continue
            merge_album_tree(src, dest)
            with suppress(OSError):
                src.parent.rmdir()
            log.info('Promoted: %s -> %s', src, dest)
        except (OSError, ValueError) as exc:
            error = f'{relative}: promotion failed ({exc})'
            log.error(error)
            errors.append(error)
    return errors


def promote_from_summary(summary: dict, prod_dir: str, dry_run: bool) -> dict:
    promotion_errors = promote_albums(
        summary['stage_dir'],
        prod_dir,
        summary['clean_albums'],
        dry_run,
    )
    return {
        **summary,
        'prod_dir': str(Path(prod_dir).expanduser().resolve()),
        'promotion_errors': promotion_errors,
        'promoted_album_count': 0 if dry_run else len(summary['clean_albums']) - len(promotion_errors),
    }
