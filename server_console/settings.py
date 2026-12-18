"""console-settings.json: only the console options (no accounts or secrets).

Never store account names, passwords, or anything else here -- the spec is
explicit that this file holds only on/off options.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from server_console.paths import console_settings_path


@dataclass
class ConsoleSettings:
    auto_restart: bool = True
    auto_start_on_login: bool = False
    close_to_tray: bool = True


def load_settings(path: Path | None = None) -> ConsoleSettings:
    path = path or console_settings_path()
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return ConsoleSettings()
    if not isinstance(raw, dict):
        return ConsoleSettings()
    return ConsoleSettings(
        auto_restart=bool(raw.get("auto_restart", True)),
        auto_start_on_login=bool(raw.get("auto_start_on_login", False)),
        close_to_tray=bool(raw.get("close_to_tray", True)),
    )


def save_settings(settings: ConsoleSettings, path: Path | None = None) -> None:
    path = path or console_settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(asdict(settings), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    temporary.replace(path)
