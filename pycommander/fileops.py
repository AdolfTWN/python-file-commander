from __future__ import annotations

import os
import shutil
import tempfile
from .workflowdata import sync_file_state
import ctypes
from datetime import datetime
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from urllib.parse import quote


ConflictResolver = Callable[[Path, Path], str]
ProgressCallback = Callable[[int, int, str], None]


def filesystem_path(path: Path) -> str:
    """Return a Windows extended-length path for filesystem API calls."""
    raw = str(Path(path).absolute())
    if os.name != "nt" or raw.startswith("\\\\?\\"):
        return raw
    if raw.startswith("\\\\"):
        return "\\\\?\\UNC\\" + raw[2:]
    return "\\\\?\\" + raw


@dataclass
class OperationFailure:
    source: Path
    target: Path | None
    message: str
    diagnostic: dict = field(default_factory=dict)

    def safe_diagnostic(self):
        """Fixed categories/numeric codes only, never the path-bearing message."""
        reasons={'not_found','access_denied','network_recycle_unsupported','cancelled',
                 'shell_error','filesystem_error','operation_error'}
        kinds={'FileNotFoundError','PermissionError','OSError','FileExistsError',
               'NotADirectoryError','IsADirectoryError','TimeoutError','BlockingIOError'}
        result=dict(reason=self.diagnostic.get('reason') if self.diagnostic.get('reason') in reasons else 'operation_error')
        if self.diagnostic.get('error') in kinds:result['error']=self.diagnostic['error']
        for key in ('errno','winerror','shell_code'):
            if type(self.diagnostic.get(key)) is int:result[key]=self.diagnostic[key]
        if type(self.diagnostic.get('aborted')) is bool:result['aborted']=self.diagnostic['aborted']
        return result


def _operation_failure(source, target, exc):
    reason=('not_found' if isinstance(exc,FileNotFoundError) else
            'access_denied' if isinstance(exc,PermissionError) else
            'filesystem_error' if isinstance(exc,OSError) else 'operation_error')
    detail=dict(reason=reason,error=type(exc).__name__)
    for key in ('errno','winerror'):
        value=getattr(exc,key,None)
        if type(value) is int:detail[key]=value
    return OperationFailure(source,target,str(exc),detail)


@dataclass
class OperationResult:
    completed: list[Path] = field(default_factory=list)
    skipped: list[Path] = field(default_factory=list)
    failures: list[OperationFailure] = field(default_factory=list)

    @property
    def successful(self) -> bool:
        return not self.failures and not self.skipped


def unique_target(target: Path) -> Path:
    if not os.path.lexists(filesystem_path(target)):
        return target
    for number in range(2, 10000):
        candidate = target.with_name(f"{target.stem} ({number}){target.suffix}")
        if not os.path.lexists(filesystem_path(candidate)):
            return candidate
    raise FileExistsError(f"Cannot find an available name for {target.name}")


def _remove_existing(path: Path) -> None:
    if _is_junction(filesystem_path(path)):
        os.rmdir(filesystem_path(path))
    elif path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink()


def _is_junction(path: str) -> bool:
    is_junction = getattr(os.path, "isjunction", None)
    if is_junction is not None:
        return bool(is_junction(path))
    # Python 3.11 exposes reparse tags but has no os.path.isjunction.
    try:
        return getattr(os.lstat(path), "st_reparse_tag", 0) == 0xA0000003
    except OSError:
        return False


def _is_linklike(path: str) -> bool:
    """Treat symlinks and Windows junctions as leaf entries."""
    return os.path.islink(path) or _is_junction(path)


def _copy_or_move(source: Path, target: Path, move: bool) -> None:
    source_path, target_path = filesystem_path(source), filesystem_path(target)
    if move:
        shutil.move(source_path, target_path)
    elif os.path.isdir(source_path):
        shutil.copytree(source_path, target_path)
    else:
        shutil.copy2(source_path, target_path)


def _replace_transactional(source: Path, target: Path, move: bool) -> None:
    backup = unique_target(target.with_name(f".{target.name}.pfc-backup"))
    target.rename(backup)
    try:
        _copy_or_move(source, target, move)
    except (OSError, shutil.Error) as exc:
        recovery = None
        try:
            if os.path.lexists(filesystem_path(target)):
                if move:
                    # Cross-filesystem shutil.move copies then removes source
                    # children. A failure during removal can leave the ONLY
                    # remaining copy in target. Never delete it during rollback.
                    recovery = unique_target(target.with_name(f".{target.name}.pfc-failed-move"))
                    target.rename(recovery)
                else:
                    _remove_existing(target)
            backup.rename(target)
        except OSError as rollback_error:
            raise OSError(f"{exc}; rollback incomplete ({rollback_error}). "
                          f"Original destination backup: {backup}; "
                          f"move recovery: {recovery or target}") from exc
        if recovery is not None:
            raise OSError(f"{exc}; move recovery copy retained at {recovery}") from exc
        raise
    try:
        _remove_existing(backup)
    except OSError:
        pass  # The new item is valid; preserve the old backup rather than risking either copy.


def _publish_sync_file(source, target, original, previous):
    # F9 never calls copytree, rmtree or the recursive replacement transaction.
    # A file rename cannot replace a directory, even after the last type check.
    def check():
        if (sync_file_state(source) != original or
                sync_file_state(target, missing_ok=True) != previous):
            raise OSError("File changed during sync. Compare again.")
    check()
    with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".pfc-sync-", delete=False) as staging:
        temporary = Path(staging.name)
    try:
        shutil.copyfile(source, temporary)
        shutil.copystat(source, temporary)
        check()
        if previous is not None:
            os.replace(temporary, target)
        elif os.name == "nt":
            temporary.rename(target)  # Windows refuses to overwrite on rename.
        else:
            os.link(temporary, target)  # Atomic no-clobber for new files.
    finally:
        temporary.unlink(missing_ok=True)


def transfer_items(items: list[Path], destination: Path, move: bool = False,
                   resolve_conflict: ConflictResolver | None = None,
                   continue_on_error: bool = True, *, sync_only=False) -> OperationResult:
    if not sync_only:
        destination.mkdir(parents=True, exist_ok=True)
    result = OperationResult()
    for index, source in enumerate(items):
        target = destination / source.name
        try:
            if sync_only:
                original = sync_file_state(source)
                previous = sync_file_state(target, missing_ok=True)
                destination.mkdir(parents=True, exist_ok=True)
            source_resolved, target_resolved = source.resolve(), target.resolve()
            replace = False
            if source.is_dir() and source_resolved in target_resolved.parents:
                raise OSError("A folder cannot be copied or moved into itself.")
            if (previous is not None if sync_only else os.path.lexists(filesystem_path(target))):
                action = resolve_conflict(source, target) if resolve_conflict else "replace"
                if action == "cancel":
                    result.skipped.extend(items[index:])
                    break
                if action == "skip":
                    result.skipped.append(source)
                    continue
                if action == "keep_both":
                    target = unique_target(target)
                elif action == "replace":
                    if source_resolved == target_resolved:
                        raise OSError("Source and destination are the same item. Choose Keep Both or Skip.")
                    replace = True
                else:
                    raise ValueError(f"Unknown conflict action: {action}")
            if sync_only:
                _publish_sync_file(source, target, original, previous if replace else None)
            elif replace:
                if source.is_dir() != target.is_dir():
                    raise OSError("Cannot replace a folder with a file or a file with a folder.")
                _replace_transactional(source, target, move)
            else:
                _copy_or_move(source, target, move)
            result.completed.append(source)
        except (OSError, shutil.Error, ValueError) as exc:
            result.failures.append(_operation_failure(source, target, exc))
            if not continue_on_error:
                result.skipped.extend(items[index + 1:])
                break
    return result


def copy_items(items: list[Path], destination: Path,
               resolve_conflict: ConflictResolver | None = None,
               continue_on_error: bool = True, *, sync_only=False) -> OperationResult:
    return transfer_items(items, destination, move=False, resolve_conflict=resolve_conflict,
                          continue_on_error=continue_on_error, sync_only=sync_only)


def move_items(items: list[Path], destination: Path,
               resolve_conflict: ConflictResolver | None = None,
               continue_on_error: bool = True) -> OperationResult:
    return transfer_items(items, destination, move=True, resolve_conflict=resolve_conflict,
                          continue_on_error=continue_on_error)


def _count_delete_entries(path: Path) -> int:
    """Count a deletion tree without following links or Windows junctions."""
    filesystem = filesystem_path(path)
    if not os.path.isdir(filesystem) or _is_linklike(filesystem):
        return 1
    total = 1
    with os.scandir(filesystem) as entries:
        for entry in entries:
            child = Path(entry.path)
            if entry.is_dir(follow_symlinks=False):
                total += _count_delete_entries(child)
            else:
                total += 1
    return total


def _remove_with_progress(path: Path, removed: Callable[[Path], None]) -> None:
    """Delete a tree bottom-up and report each removed filesystem entry."""
    filesystem = filesystem_path(path)
    if os.path.isdir(filesystem) and not _is_linklike(filesystem):
        with os.scandir(filesystem) as entries:
            children = [Path(entry.path) for entry in entries]
        for child in children:
            _remove_with_progress(child, removed)
        os.rmdir(filesystem)
    elif _is_junction(filesystem):
        os.rmdir(filesystem)
    else:
        os.unlink(filesystem)
    removed(path)


def delete_items(items: list[Path], continue_on_error: bool = True,
                 progress: ProgressCallback | None = None) -> OperationResult:
    result = OperationResult()
    total = 0
    if progress:
        for item in items:
            progress(0, 0, item.name)
            try:
                total += _count_delete_entries(item)
            except OSError:
                total += 1
        progress(0, total, "")
    completed_entries = 0
    for index, item in enumerate(items):
        try:
            if progress:
                def removed(path: Path) -> None:
                    nonlocal completed_entries
                    completed_entries += 1
                    progress(completed_entries, total, path.name)
                _remove_with_progress(item, removed)
            else:
                _remove_existing(item)
            result.completed.append(item)
        except OSError as exc:
            result.failures.append(_operation_failure(item, None, exc))
            if not continue_on_error:
                result.skipped.extend(items[index + 1:])
                break
    return result


class _SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [("hwnd", ctypes.c_void_p), ("wFunc", ctypes.c_uint),
                ("pFrom", ctypes.c_wchar_p), ("pTo", ctypes.c_wchar_p),
                ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", ctypes.c_int),
                ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", ctypes.c_wchar_p)]


def recycle_items(items: list[Path], continue_on_error: bool = True,
                  progress: ProgressCallback | None = None) -> OperationResult:
    result = OperationResult()
    if os.name != "nt":
        trash_root = Path.home() / ".local" / "share" / "Trash"
        files_root, info_root = trash_root / "files", trash_root / "info"
        files_root.mkdir(parents=True, exist_ok=True)
        info_root.mkdir(parents=True, exist_ok=True)
        for index, item in enumerate(items):
            target = None
            try:
                if progress:
                    progress(0, 0, item.name)
                original = Path(os.path.abspath(item))
                target = unique_target(files_root / item.name)
                shutil.move(str(item), str(target))
                info = info_root / f"{target.name}.trashinfo"
                info.write_text(
                    "[Trash Info]\n"
                    f"Path={quote(str(original), safe='/')}\n"
                    f"DeletionDate={datetime.now():%Y-%m-%dT%H:%M:%S}\n",
                    encoding="utf-8")
                result.completed.append(item)
                if progress:
                    progress(index + 1, len(items), item.name)
            except (OSError, shutil.Error) as exc:
                if target is not None and os.path.lexists(target) and not os.path.lexists(item):
                    try:
                        shutil.move(str(target), str(item))
                    except (OSError, shutil.Error):
                        pass
                result.failures.append(_operation_failure(item, None, exc))
                if not continue_on_error:
                    result.skipped.extend(items[index + 1:])
                    break
        return result
    shell32 = ctypes.windll.shell32
    kernel32 = ctypes.windll.kernel32
    kernel32.GetDriveTypeW.argtypes = [ctypes.c_wchar_p]
    kernel32.GetDriveTypeW.restype = ctypes.c_uint
    shell32.SHFileOperationW.argtypes = [ctypes.POINTER(_SHFILEOPSTRUCTW)]
    shell32.SHFileOperationW.restype = ctypes.c_int
    for index, item in enumerate(items):
        if progress:
            progress(0, 0, item.name)
        if str(item).startswith("\\\\") or (item.anchor and kernel32.GetDriveTypeW(str(item.anchor)) == 4):
            result.failures.append(OperationFailure(
                item, None, "Network locations do not provide a safe Windows Recycle Bin. Use Shift+Del explicitly.",
                dict(reason='network_recycle_unsupported')))
            if not continue_on_error:
                result.skipped.extend(items[index + 1:])
                break
            continue
        operation = _SHFILEOPSTRUCTW(None, 3, os.path.abspath(item) + "\0\0", None,
                                     0x40 | 0x10 | 0x04 | 0x400, 0, None, None)
        code = shell32.SHFileOperationW(ctypes.byref(operation))
        if code == 0 and not operation.fAnyOperationsAborted:
            result.completed.append(item)
            if progress:
                progress(index + 1, len(items), item.name)
        else:
            message = "Recycle operation was cancelled." if operation.fAnyOperationsAborted else f"Windows error 0x{code:04X}"
            result.failures.append(OperationFailure(item, None, message,
                dict(reason='cancelled' if operation.fAnyOperationsAborted else 'shell_error',
                     shell_code=code,aborted=bool(operation.fAnyOperationsAborted))))
            if not continue_on_error:
                result.skipped.extend(items[index + 1:])
                break
    return result


def format_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return str(size)


def compact_file_size(size: int) -> str:
    """File-list size: integer half-up rounding, retaining 1024-based units."""
    divisor = 1
    for unit in ("B", "kB", "MB", "GB", "TB"):
        rounded = (int(size) * 2 + divisor) // (2 * divisor)
        if rounded < 1024 or unit == "TB":
            return f"{rounded} {unit}"
        divisor *= 1024


def roots() -> list[Path]:
    if os.name != "nt":
        return [Path("/")]
    return [Path(f"{letter}:\\") for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" if Path(f"{letter}:\\").exists()]


def is_system(path: Path) -> bool:
    """Return whether Windows marks a path with the SYSTEM attribute."""
    if os.name != "nt":
        return False
    attributes = ctypes.windll.kernel32.GetFileAttributesW(str(path))
    return attributes not in (-1, 0xFFFFFFFF) and bool(attributes & 0x4)


def is_hidden(path: Path) -> bool:
    """Include Windows HIDDEN attributes as well as portable dot-file names."""
    if path.name.startswith('.'):
        return True
    if os.name != 'nt':
        return False
    attributes = ctypes.windll.kernel32.GetFileAttributesW(str(path))
    return attributes not in (-1, 0xffffffff) and bool(attributes & 2)
