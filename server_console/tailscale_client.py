"""What the phone needs: this host's Tailscale name and whether Tailscale
Serve forwards HTTPS to the API (the phone reaches the server only that way;
see the project notes on iPhone + Tailscale Serve).

Read-only: runs `tailscale status --json` and `tailscale serve status --json`.
It never changes the Serve configuration.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

from server_console.process_manager import CREATE_NO_WINDOW, SERVER_PORT


def find_tailscale() -> str | None:
    found = shutil.which("tailscale") or shutil.which("tailscale.exe")
    if found:
        return found
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if base:
            candidate = Path(base) / "Tailscale" / "tailscale.exe"
            if candidate.is_file():
                return str(candidate)
    return None


def _run_json(executable: str, arguments: list[str]):
    try:
        result = subprocess.run(
            [executable, *arguments], capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=8, creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    try:
        return json.loads(result.stdout or "null")
    except (json.JSONDecodeError, ValueError):
        return None


def serve_targets(serve: dict | None) -> list[str]:
    """Every proxy target in `tailscale serve status --json` (Web handlers)."""

    targets = []
    for site in ((serve or {}).get("Web") or {}).values():
        for handler in ((site or {}).get("Handlers") or {}).values():
            proxy = (handler or {}).get("Proxy")
            if proxy:
                targets.append(str(proxy))
    return targets


def forwards_to_api(serve: dict | None, port: int = SERVER_PORT) -> bool:
    return any(f"127.0.0.1:{port}" in target or f"localhost:{port}" in target for target in serve_targets(serve))


def summarize(status: dict | None, serve: dict | None, installed: bool = True) -> dict:
    """{"installed", "online", "host", "dns_name", "mobile_url", "serve_on"}."""

    if not installed:
        return {"installed": False, "online": False, "host": "", "dns_name": "", "mobile_url": "", "serve_on": False}
    me = (status or {}).get("Self") or {}
    dns_name = str(me.get("DNSName") or "").rstrip(".")
    host = str(me.get("HostName") or (dns_name.split(".")[0] if dns_name else ""))
    online = bool(me.get("Online")) and str((status or {}).get("BackendState") or "Running") == "Running"
    serve_on = forwards_to_api(serve)
    return {
        "installed": True,
        "online": online,
        "host": host,
        "dns_name": dns_name,
        "mobile_url": f"https://{dns_name}/mobile/" if dns_name and serve_on else "",
        "serve_on": serve_on,
    }


def read_tailscale() -> dict:
    executable = find_tailscale()
    if not executable:
        return summarize(None, None, installed=False)
    return summarize(_run_json(executable, ["status", "--json"]), _run_json(executable, ["serve", "status", "--json"]))
