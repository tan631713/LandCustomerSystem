"""Reads the console-overview facts (counts, accounts, recent edits) from
LandCustomerServer.exe and lists the backup files on disk.

An older LandCustomerServer.exe without the console-overview subcommand
answers with an error; the pages then show "—" instead of failing.
"""

from __future__ import annotations

import datetime
import shutil
from pathlib import Path

from server_console.admin_client import _run_subcommand

BACKUP_PREFIX = "land-customer-postgresql-"
LABEL_NAMES = {
    "auto": "自動", "console-manual": "手動", "manual": "手動", "pre-upgrade": "升級前",
    "pre-upgrade-repaired": "升級前", "pre-migration": "匯入前",
}


def console_overview() -> dict:
    return _run_subcommand("console-overview", None, timeout=60)


def backup_label(name: str) -> str:
    """land-customer-postgresql-<label>-YYYYMMDD-HHMMSS.zip -> 自動 / 手動 / ..."""

    stem = name[len(BACKUP_PREFIX):] if name.startswith(BACKUP_PREFIX) else name
    stem = stem[:-4] if stem.lower().endswith(".zip") else stem
    parts = stem.split("-")
    label = "-".join(parts[:-2]) if len(parts) > 2 else stem
    return LABEL_NAMES.get(label, label or "—")


def list_backup_files(directory) -> list[dict]:
    """Newest first: name, bytes, modified (aware local datetime), label."""

    root = Path(directory) if directory else None
    if root is None or not root.is_dir():
        return []
    items = []
    for path in root.glob(f"{BACKUP_PREFIX}*.zip"):
        try:
            stat = path.stat()
        except OSError:
            continue
        items.append({
            "name": path.name,
            "path": str(path),
            "bytes": stat.st_size,
            "modified": datetime.datetime.fromtimestamp(stat.st_mtime).astimezone(),
            "label": backup_label(path.name),
        })
    items.sort(key=lambda item: item["modified"], reverse=True)
    return items


def disk_free_bytes(directory) -> int | None:
    path = Path(directory) if directory else None
    while path is not None and not path.exists():
        parent = path.parent
        path = None if parent == path else parent
    if path is None:
        return None
    try:
        return shutil.disk_usage(path).free
    except OSError:
        return None


def format_bytes(value) -> str:
    if value is None:
        return "—"
    size = float(value)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.0f} {unit}" if unit in ("B", "KB") else f"{size:.1f} {unit}"
        size /= 1024
    return "—"
