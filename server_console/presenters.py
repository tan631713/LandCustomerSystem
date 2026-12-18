"""Turns raw facts into the words the pages show. No Tk here, so every rule
is unit-testable without a display."""

from __future__ import annotations

import datetime
import re
from pathlib import PureWindowsPath

WEEKDAYS = "一二三四五六日"
ROLE_NAMES = {"admin": "管理員", "editor": "編輯", "viewer": "檢視"}
BACKUP_OVERDUE_HOURS = 26
LOW_DISK_BYTES = 5 * 1024 ** 3
_STEP_LINE = re.compile(r"^\[\d+/\d+\]")
_REQUEST_LINE = re.compile(r'"(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS) ')

CATEGORY_LABELS = {
    "startup": "啟動", "backup": "備份", "login": "登入", "change": "修改", "request": "請求", "info": "一般",
}
LEVEL_LABELS = {"warning": "警告", "error": "錯誤"}


def long_date(moment: datetime.datetime) -> str:
    return f"{moment.year} 年 {moment.month} 月 {moment.day} 日 星期{WEEKDAYS[moment.weekday()]}"


def parse_time(value) -> datetime.datetime | None:
    if isinstance(value, datetime.datetime):
        moment = value
    else:
        try:
            moment = datetime.datetime.fromisoformat(str(value))
        except (TypeError, ValueError):
            return None
    if moment.tzinfo is None:
        moment = moment.astimezone()
    return moment.astimezone()


def _same_zone(moment: datetime.datetime, now: datetime.datetime):
    """Show *moment* in the zone of *now* (local time when *now* is naive)."""

    if now.tzinfo is None:
        now = now.astimezone()
    if moment.tzinfo is None:
        moment = moment.astimezone()
    return moment.astimezone(now.tzinfo), now


def when_text(moment: datetime.datetime | None, now: datetime.datetime) -> str:
    """今天 09:05 / 昨天 09:05 / 明天 03:00 / 12/16 14:20 / 2025/12/16."""

    if moment is None:
        return "—"
    moment, now = _same_zone(moment, now)
    days = (now.date() - moment.date()).days
    if days == 0:
        return f"今天 {moment:%H:%M}"
    if days == 1:
        return f"昨天 {moment:%H:%M}"
    if days == -1:
        return f"明天 {moment:%H:%M}"
    if moment.year == now.year:
        return f"{moment.month}/{moment.day} {moment:%H:%M}"
    return f"{moment.year}/{moment.month}/{moment.day}"


def short_time(moment: datetime.datetime, now: datetime.datetime) -> str:
    """HH:MM for today, M/D for older (list columns)."""

    moment, now = _same_zone(moment, now)
    if moment.date() == now.date():
        return f"{moment:%H:%M}"
    return f"{moment.month}/{moment.day}"


def uptime_text(started: datetime.datetime | None, now: datetime.datetime) -> str:
    if started is None:
        return ""
    seconds = max(0, int((now - started).total_seconds()))
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    minutes = rest // 60
    if days:
        return f"{days} 天 {hours} 小時"
    if hours:
        return f"{hours} 小時 {minutes} 分"
    return f"{max(1, minutes)} 分鐘"


def drive_text(path: str) -> str:
    drive = PureWindowsPath(str(path or "")).drive
    return f"{drive[0].upper()} 槽" if drive and drive[0].isalpha() else "磁碟"


def change_text(change: dict) -> str:
    """One readable line for an edit from console-overview."""

    actor = change.get("actor") or "（未知帳號）"
    land = change.get("land") or f"持分 #{change.get('record_id')}"
    if change.get("kind") == "save":
        return f"{actor}　{change.get('action') or '修改'}持分資料　{land}"
    field = change.get("field") or "欄位"
    if change.get("encrypted"):
        detail = f"{field}已修改（加密內容不顯示）"
    else:
        old = change.get("old") or "（空白）"
        new = change.get("new") or "（空白）"
        detail = f"{field}：{old} → {new}"
    return f"{actor}　{land}　{detail}"


def classify_line(text: str, level: str | None = None) -> tuple[str, str]:
    """(level, category) for a console/server output line."""

    if level is None:
        if text.startswith("INFO:"):
            level = "info"
        elif "WARNING" in text or text.startswith("警告"):
            level = "warning"
        elif "ERROR" in text or "Traceback" in text:
            level = "error"
        else:
            level = "info"
    if _REQUEST_LINE.search(text):
        category = "request"
    elif "備份" in text:
        category = "backup"
    elif (_STEP_LINE.match(text) or "正在啟動家中伺服器" in text or "Started server process" in text
          or "Uvicorn running" in text or "Application startup complete" in text):
        category = "startup"
    else:
        category = "info"
    return level, category


def tidy_request(text: str) -> str:
    """'INFO:     1.2.3.4:5 - "GET /x HTTP/1.1" 200 OK' -> '1.2.3.4  GET /x  200 OK'."""

    match = re.match(r'^(?:INFO:\s+)?([\d.:a-fA-F\[\]]+?)(?::\d+)? - "(\w+) (\S+) HTTP/[\d.]+" (.*)$', text.strip())
    if not match:
        return text
    host, method, path, result = match.groups()
    return f"{host}  {method} {path}  {result}"


def tag_label(level: str, category: str) -> str:
    return LEVEL_LABELS.get(level) or CATEGORY_LABELS.get(category, "一般")


def matches_filter(entry, chip: str, search: str) -> bool:
    """entry = (moment, level, category, text)."""

    _moment, level, category, text = entry
    if chip in ("error", "warning") and level != chip:
        return False
    if chip not in ("all", "error", "warning") and category != chip:
        return False
    return not search or search.lower() in text.lower()


def backup_state(latest: datetime.datetime | None, count: int, now: datetime.datetime) -> tuple[str, str]:
    """(level, text) for the 備份 row on 總覽."""

    if latest is None:
        return "bad", "還沒有任何備份"
    age_hours = (now - latest).total_seconds() / 3600
    text = f"{when_text(latest, now)} · 共 {count} 份"
    if age_hours > BACKUP_OVERDUE_HOURS:
        return "warn", f"超過 1 天沒備份（上次 {when_text(latest, now)}）"
    return "good", text


def next_backup_text(latest: datetime.datetime | None, running: bool, now: datetime.datetime) -> str:
    if not running:
        return "伺服器啟動時會自動檢查並備份"
    if latest is None:
        return "幾分鐘內自動備份"
    due = latest + datetime.timedelta(hours=24)
    if due <= now:
        return "幾分鐘內自動備份"
    return f"約 {when_text(due, now)}（伺服器開著時每天自動備份一次）"


def phone_reach(tailscale: dict | None, running: bool) -> tuple[str, str, str]:
    if not running:
        return "none", "伺服器未啟動", ""
    if tailscale is None:
        return "none", "檢查中…", ""
    if not tailscale.get("installed"):
        return "bad", "這台主機沒有安裝 Tailscale", ""
    if not tailscale.get("online"):
        return "bad", "Tailscale 離線", "請打開 Tailscale 並登入"
    if not tailscale.get("serve_on"):
        return "warn", "Tailscale Serve 沒開", "手機會連不到"
    return "good", "可連線", "Tailscale"


def laptop_reach(netbird_ip: str, running: bool) -> tuple[str, str, str]:
    if not running:
        return "none", "伺服器未啟動", ""
    if not netbird_ip:
        return "warn", "沒有 NetBird IP", "筆電可能連不到"
    return "good", "可連線", "NetBird"


def database_reach(service: str | None, state: str | None) -> tuple[str, str, str]:
    if service is None and state is None:
        return "none", "檢查中…", ""
    if not service:
        return "bad", "沒有安裝 PostgreSQL", ""
    if state == "Running":
        return "good", "正常", service
    names = {"Stopped": "已停止", "Starting": "啟動中", "Stopping": "停止中", "Paused": "已暫停"}
    return "bad", names.get(state, state or "沒有回應"), service


def attention_items(log_entries, backup_level: str, backup_text: str, phone_level: str, phone_text: str,
                    free_bytes, now: datetime.datetime) -> list[tuple[str, str, str]]:
    """(when, text, level) newest first: today's warnings/errors plus the
    standing problems (backup overdue, Tailscale Serve off, low disk)."""

    items = []
    if backup_level in ("warn", "bad"):
        items.append(("—", backup_text, "warn" if backup_level == "warn" else "bad"))
    if phone_level in ("warn", "bad"):
        items.append(("—", f"手機：{phone_text}", phone_level))
    if free_bytes is not None and free_bytes < LOW_DISK_BYTES:
        items.append(("—", f"備份磁碟只剩 {free_bytes / 1024 ** 3:.1f} GB", "warn"))
    today = [entry for entry in log_entries if entry[1] in ("warning", "error") and entry[0].date() == now.date()]
    for moment, level, _category, text in reversed(today):
        items.append((f"{moment:%H:%M}", text, "bad" if level == "error" else "warn"))
    return items
