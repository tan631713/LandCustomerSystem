"""Main window, 方案 C: navy left rail with seven pages (plain tkinter, see ui_theme.py).

ConsoleApp keeps the server lifecycle exactly as before (start / stop /
auto-restart / management actions); only the layout and what is shown
changed. Page widgets live in ui_pages.py.
"""

from __future__ import annotations

import datetime
import os
import re
import subprocess
import threading
import time
import tkinter as tk
import webbrowser
from tkinter import messagebox

from server_console import admin_client, backup_client, overview_client, presenters, tailscale_client
from server_console.diagnostics import DiagnosticsReader
from server_console.process_manager import ProcessManager
from server_console.services import PortMonitor, PostgresServiceMonitor, port_owner_pid
from server_console.settings import ConsoleSettings, load_settings, save_settings
from server_console.state import (
    AUTO_RESTART_MAX_ATTEMPTS,
    AUTO_RESTART_WINDOW_SECONDS,
    STEP_COUNT,
    compute_display_state,
    step_log_line,
)
from server_console.ui_pages import PAGE_TITLES, Pages
from server_console.ui_sidebar import Sidebar
from server_console.ui_theme import WINDOW_BG, init_scale, px

try:
    from server_console.logging_setup import build_logger
except Exception:  # pragma: no cover - logging must never block the UI
    build_logger = None

CONSOLE_VERSION = "v1.10.0"
_PS1_STEP_HEADER = re.compile(r"^\[\d+/\d+\]")
_SERVER_PID = re.compile(r"Started server process \[(\d+)\]")

RUNNING_STATUSES = ("running", "no_accounts")
LOG_LIMIT = 5000
OVERVIEW_SECONDS = 60
TAILSCALE_SECONDS = 60
BACKUP_FILES_SECONDS = 60
AUTO_BACKUP_CHECK_SECONDS = 15 * 60


class ConsoleApp:
    def __init__(self, root: tk.Tk, *, auto_start: bool = False):
        self.root = root
        init_scale(root)
        root.title("Land Customer System 伺服器控制台")
        root.geometry(f"{px(1040)}x{px(860)}")
        root.minsize(px(860), px(600))
        root.configure(bg=WINDOW_BG)

        self.process = ProcessManager()
        self.diagnostics = DiagnosticsReader()
        self.settings: ConsoleSettings = load_settings()
        self.logger = build_logger() if build_logger else None
        self.services = PostgresServiceMonitor()
        self.services.start()
        self.port_monitor = PortMonitor(lambda: ProcessManager.is_port_open(timeout=0.5))
        self.port_monitor.start()

        self._is_stopping = False
        self._busy = False
        self._auto_backup_running = False
        self._starting_at: float | None = None
        self._started_wall: datetime.datetime | None = None
        self._user_requested_stop = False
        self._restart_timestamps: list[float] = []
        self._shown_tray_hint = False
        self._last_status = "not_started"
        self._last_display = None
        self._last_diagnostics: dict = {}
        self._server_pid: int | None = None
        self._pid_lookup_running = False
        self._step_snapshot: dict[int, str] | None = None
        # (aware datetime, level, category, text)
        self._log_lines: list[tuple[datetime.datetime, str, str, str]] = []
        self._db_log_entries: list[tuple[datetime.datetime, str, str, str]] = []
        self._connection_values: dict[str, str] = {}
        self.admin_info: dict = {"account_count": None, "admins": []}
        self._admin_refreshing = False
        self._admin_refreshed_at = 0.0
        self.backup_info: dict = {}
        self.backup_files: list[dict] = []
        self.disk_free: int | None = None
        self._backup_refreshing = False
        self._backup_refreshed_at = 0.0
        self.overview: dict | None = None
        self.overview_error = ""
        self._overview_refreshing = False
        self._overview_refreshed_at = 0.0
        self.tailscale: dict | None = None
        self._tailscale_refreshing = False
        self._tailscale_refreshed_at = 0.0
        self._auto_backup_checked_at = time.monotonic()
        self.tray = None

        self._build()
        root.protocol("WM_DELETE_WINDOW", self._on_close_button)
        root.bind_all("<MouseWheel>", self._on_mousewheel)
        self._poll()
        self.root.after(800, lambda: self.refresh_admin_info(force=True))
        self.refresh_backup_info(force=True)
        self.refresh_tailscale(force=True)

        if auto_start:
            self.root.after(500, self.start_server)

    # ================================================================ layout
    def _build(self) -> None:
        self.root.grid_columnconfigure(1, weight=1)
        self.root.grid_rowconfigure(0, weight=1)
        self.sidebar = Sidebar(self.root, self.show_page)
        self.sidebar.grid(row=0, column=0, sticky="ns")
        self.pages = Pages(self.root, self)
        self.pages.grid(row=0, column=1, sticky="nsew")
        self.sidebar.set_footer([f"控制台 {CONSOLE_VERSION}"])
        self.current_page = None
        self.show_page("overview")

    def show_page(self, key: str) -> None:
        if key == self.current_page:
            return
        self.current_page = key
        self.sidebar.set_active(key)
        self.pages.show(key)
        if key in ("accounts", "migration"):
            self.pages.ensure_forms()
            self.refresh_admin_info(force=True)
        if key in ("overview", "accounts", "log"):
            self.refresh_overview()
        if key in ("backup", "overview"):
            self.refresh_backup_info()
        if key in ("connection", "overview"):
            self.refresh_tailscale()

    def _on_mousewheel(self, event) -> None:
        widget = self.root.winfo_containing(event.x_root, event.y_root)
        if widget is None:
            return
        node = widget
        while node is not None:
            if node is self.pages.log_text:
                return
            node = getattr(node, "master", None)
        scroller = self.pages.scroller(self.current_page)
        if scroller is not None and scroller.contains(widget):
            scroller.scroll(event.delta)

    # ================================================================ settings
    def set_setting(self, key: str, value: bool) -> None:
        if key == "auto_start_on_login":
            try:
                from server_console import autostart

                autostart.set_enabled(value)
            except Exception as exc:  # noqa: BLE001 - shown to the user
                messagebox.showerror("登入後自動啟動", f"無法變更 Windows 啟動設定：{exc}")
                return
        setattr(self.settings, key, value)
        save_settings(self.settings)
        self.pages.render_settings()

    def autostart_enabled(self) -> bool | None:
        try:
            from server_console import autostart

            return autostart.is_enabled()
        except Exception:  # noqa: BLE001 - not on Windows
            return None

    # ================================================================== logging
    def append_log(self, text: str, level: str | None = None) -> None:
        level, category = presenters.classify_line(text, level)
        if category == "request":
            text = presenters.tidy_request(text)
        moment = datetime.datetime.now().astimezone()
        entry = (moment, level, category, text)
        self._log_lines.append(entry)
        if len(self._log_lines) > LOG_LIMIT:
            del self._log_lines[: len(self._log_lines) - LOG_LIMIT]
        if self.logger:
            self.logger.info(text)
        self.pages.log_appended(entry)

    def log_entries(self) -> list[tuple[datetime.datetime, str, str, str]]:
        return sorted(self._log_lines + self._db_log_entries, key=lambda entry: entry[0])

    def copy_all_logs(self) -> None:
        lines = [
            f"{moment:%m-%d %H:%M:%S}  {presenters.tag_label(level, category)}  {text}"
            for moment, level, category, text in self.pages.visible_log_entries()
        ]
        self.copy_text("\n".join(lines))

    def open_log_folder(self) -> None:
        from server_console.paths import console_log_directory

        self.open_folder(console_log_directory())

    # ============================================================== small helpers
    def copy_text(self, value: str) -> None:
        if value:
            self.root.clipboard_clear()
            self.root.clipboard_append(value)

    def open_folder(self, path) -> None:
        try:
            path.mkdir(parents=True, exist_ok=True)
            os.startfile(str(path))  # noqa: S606 - opening a local folder, not a downloaded file
        except (OSError, AttributeError) as exc:
            messagebox.showerror("開啟資料夾", f"無法開啟資料夾：{exc}")

    def show_in_folder(self, file_path: str) -> None:
        try:
            subprocess.Popen(["explorer", "/select,", str(file_path)])  # noqa: S603,S607 - local file
        except OSError as exc:
            messagebox.showerror("在資料夾中顯示", f"無法開啟檔案總管：{exc}")

    def _run_job(self, work, done) -> None:
        """Run blocking `work()` off the Tk thread; call `done(result)` back on it."""

        box: dict = {}

        def target():
            try:
                box["value"] = work()
            except Exception as exc:  # noqa: BLE001 - surfaced to the user by `done`
                box["value"] = {"status": "error", "message": str(exc)}

        thread = threading.Thread(target=target, daemon=True)
        thread.start()

        def check():
            if thread.is_alive():
                self.root.after(100, check)
            else:
                done(box.get("value"))

        self.root.after(100, check)

    @property
    def account_count(self):
        return self.admin_info.get("account_count")

    @property
    def is_running(self) -> bool:
        return self._last_display is not None and self._last_display.status in RUNNING_STATUSES

    # ================================================================= actions
    def on_start_clicked(self) -> None:
        if self._last_display is not None and self._last_display.status == "error" and self.process.is_alive():
            self.restart_server()
        else:
            self.start_server()

    def start_server(self) -> None:
        if self.process.is_alive() or ProcessManager.is_port_open(timeout=0.5):
            owner = port_owner_pid()
            hint = f"占用程式 PID：{owner}。" if owner else ""
            messagebox.showinfo("家中伺服器控制台", f"伺服器可能已在執行，或有其他程式占用 8732。{hint}")
            return
        self._user_requested_stop = False
        self._starting_at = time.monotonic()
        self._started_wall = datetime.datetime.now().astimezone()
        self._server_pid = None
        self.append_log("[控制台] 正在啟動家中伺服器...")
        self.process.start_runtime()

    def stop_server(self, *, ask_confirm: bool = True, then=None) -> None:
        if ask_confirm and not messagebox.askyesno(
            "停止家中伺服器", "停止後手機與公司筆電會斷線，確定要停止嗎？"
        ):
            return
        self._user_requested_stop = True
        self._is_stopping = True
        self.append_log("[控制台] 正在停止家中伺服器...")
        fallback_pid = self.diagnostics.last_known.get("process_id")

        def done(_result):
            self._is_stopping = False
            self._started_wall = None
            self.append_log("[控制台] 家中伺服器已停止。")
            if then:
                then()

        self._run_job(lambda: {"stopped": self.process.stop(fallback_pid=fallback_pid)}, done)

    def restart_server(self) -> None:
        self.stop_server(ask_confirm=False, then=self.start_server)

    def backup_now(self) -> None:
        if self._busy or self._auto_backup_running:
            return
        self._busy = True
        self.pages.set_backup_busy(True)
        self.append_log("[控制台] 正在建立立即備份...")

        def done(result):
            self._busy = False
            self.pages.set_backup_busy(False)
            result = result or {}
            if result.get("status") == "ok":
                self.append_log("[控制台] 立即備份完成。")
                messagebox.showinfo("立即備份", "備份已完成。")
            else:
                message = result.get("message") or "備份失敗，請查看日誌。"
                self.append_log(f"[控制台] 立即備份失敗：{message}", "error")
                messagebox.showerror("立即備份失敗", message)
            self.refresh_backup_info(force=True)

        self._run_job(backup_client.backup_now, done)

    def _auto_backup_tick(self) -> None:
        """While the server keeps running for days the start-up backup step
        never runs again, so the console asks for the daily one itself."""

        if time.monotonic() - self._auto_backup_checked_at < AUTO_BACKUP_CHECK_SECONDS:
            return
        if self._busy or self._auto_backup_running or not self.is_running:
            return
        latest = presenters.parse_time(self.backup_info.get("latest_backup_at"))
        now = datetime.datetime.now().astimezone()
        self._auto_backup_checked_at = time.monotonic()
        if latest is not None and (now - latest).total_seconds() < 24 * 3600:
            return
        self._auto_backup_running = True
        self.pages.set_backup_busy(True)
        self.append_log("[控制台] 超過 24 小時沒有備份，開始每日自動備份...")

        def done(result):
            self._auto_backup_running = False
            self.pages.set_backup_busy(False)
            result = result or {}
            if result.get("status") == "ok":
                if result.get("skipped"):
                    self.append_log("[控制台] 24 小時內已有備份，略過自動備份。")
                else:
                    self.append_log("[控制台] 每日自動備份完成。")
            else:
                message = result.get("message") or "請查看日誌。"
                self.append_log(f"[控制台] 每日自動備份失敗：{message}", "error")
                if self.tray:
                    self.tray.notify("家中伺服器控制台", "每日自動備份失敗，請打開控制台查看。")
            self.refresh_backup_info(force=True)

        self._run_job(backup_client.backup_if_due, done)

    def backup_folder(self):
        from pathlib import Path

        from server_console.paths import backup_directory

        configured = self.backup_info.get("backup_directory")
        return Path(configured) if configured else backup_directory()

    def open_backup_folder(self) -> None:
        self.open_folder(self.backup_folder())

    def open_mobile_page(self) -> None:
        url = self.mobile_url() or self._connection_values.get("api_url", "")
        if url:
            webbrowser.open(url)

    def mobile_url(self) -> str:
        return (self.tailscale or {}).get("mobile_url", "") if self.is_running else ""

    def run_management_action(self, action, *, title, success_title, on_done=None) -> None:
        """Stop the server (if running) -> run `action()` -> start it again, always,
        regardless of outcome. Runs off the Tk thread so the window stays alive."""

        if self._busy:
            return
        self._busy = True
        was_running = self.process.is_alive() or ProcessManager.is_port_open(timeout=0.5)
        fallback_pid = self.diagnostics.last_known.get("process_id")
        if was_running:
            self._user_requested_stop = True
            self._is_stopping = True
            self.append_log(f"[控制台] 執行「{title}」前先停止伺服器...")
        else:
            self.append_log(f"[控制台] 執行「{title}」...")

        def work():
            if was_running:
                self.process.stop(fallback_pid=fallback_pid)
            return action()

        def done(result):
            self._busy = False
            self._is_stopping = False
            result = result or {"status": "error", "message": "沒有取得結果。"}
            ok = result.get("status") == "ok"
            message = result.get("message") or ("已完成。" if ok else "發生錯誤。")
            self.append_log(f"[控制台] {title}{'完成' if ok else '失敗'}：{message}", "info" if ok else "error")
            if on_done:
                on_done(result)
            self.refresh_admin_info(force=True)
            self.append_log("[控制台] 管理功能執行完畢，重新啟動伺服器...")
            self._user_requested_stop = False
            self.start_server()
            (messagebox.showinfo if ok else messagebox.showerror)(success_title if ok else f"{title}失敗", message)

        self._run_job(work, done)

    # ============================================================ data refresh
    def refresh_admin_info(self, force: bool = False) -> None:
        if self._admin_refreshing or self._busy:
            return
        if not force and time.monotonic() - self._admin_refreshed_at < 60:
            return
        self._admin_refreshing = True

        def done(result):
            self._admin_refreshing = False
            self._admin_refreshed_at = time.monotonic()
            if isinstance(result, dict) and result.get("status") == "ok":
                self.admin_info = {
                    "account_count": result.get("account_count"),
                    "admins": list(result.get("admins") or []),
                }

        self._run_job(admin_client.list_admins, done)

    def refresh_backup_info(self, force: bool = False) -> None:
        if self._backup_refreshing:
            return
        if not force and time.monotonic() - self._backup_refreshed_at < BACKUP_FILES_SECONDS:
            return
        self._backup_refreshing = True

        def work():
            status = backup_client.backup_status()
            directory = status.get("backup_directory") if isinstance(status, dict) else None
            directory = directory or str(self.backup_folder())
            return {
                "status": status,
                "files": overview_client.list_backup_files(directory),
                "free": overview_client.disk_free_bytes(directory),
            }

        def done(result):
            self._backup_refreshing = False
            self._backup_refreshed_at = time.monotonic()
            if not isinstance(result, dict) or "files" not in result:
                return
            status = result.get("status")
            if isinstance(status, dict) and status.get("status") in ("ok", "warning"):
                self.backup_info = status
            self.backup_files = result["files"]
            self.disk_free = result["free"]
            self.pages.render_backup()
            self.pages.render_overview()

        self._run_job(work, done)

    def refresh_overview(self, force: bool = False) -> None:
        if self._overview_refreshing or self._busy:
            return
        if not self.is_running:
            return
        if not force and time.monotonic() - self._overview_refreshed_at < OVERVIEW_SECONDS:
            return
        self._overview_refreshing = True

        def done(result):
            self._overview_refreshing = False
            self._overview_refreshed_at = time.monotonic()
            if isinstance(result, dict) and result.get("status") == "ok":
                self.overview = result
                self.overview_error = ""
                self._db_log_entries = self._entries_from_overview(result)
            else:
                message = (result or {}).get("message") if isinstance(result, dict) else ""
                self.overview_error = message or "讀不到伺服器資料。"
            self.pages.render_overview()
            self.pages.render_accounts()
            self.pages.render_settings()
            self.pages.rerender_log()

        self._run_job(overview_client.console_overview, done)

    @staticmethod
    def _entries_from_overview(overview: dict) -> list[tuple[datetime.datetime, str, str, str]]:
        entries = []
        for change in overview.get("changes") or []:
            moment = presenters.parse_time(change.get("at"))
            if moment is not None:
                entries.append((moment, "info", "change", presenters.change_text(change)))
        for user in overview.get("users") or []:
            moment = presenters.parse_time(user.get("last_login_at"))
            if moment is not None:
                entries.append((moment, "info", "login", f"{user.get('username')}　最後一次登入"))
        return entries

    def refresh_tailscale(self, force: bool = False) -> None:
        if self._tailscale_refreshing:
            return
        if not force and time.monotonic() - self._tailscale_refreshed_at < TAILSCALE_SECONDS:
            return
        self._tailscale_refreshing = True

        def done(result):
            self._tailscale_refreshing = False
            self._tailscale_refreshed_at = time.monotonic()
            if isinstance(result, dict) and "installed" in result:
                self.tailscale = result
            self.pages.render_connection()
            self.pages.render_overview()

        self._run_job(tailscale_client.read_tailscale, done)

    # =============================================================== polling
    def _poll(self) -> None:
        try:
            self._drain_process_output()
            self._update_state()
        finally:
            self.root.after(1000, self._poll)

    def _drain_process_output(self) -> None:
        while True:
            try:
                line = self.process.output_queue.get_nowait()
            except Exception:  # noqa: BLE001 - queue.Empty
                break
            if line is None or not line.strip():
                continue
            if _PS1_STEP_HEADER.match(line):
                continue  # 步驟燈號由診斷檔的 steps 產生，避免日誌重複
            match = _SERVER_PID.search(line)
            if match:
                self._server_pid = int(match.group(1))
            self.append_log(line)

    def _update_state(self) -> None:
        diagnostics = self.diagnostics.read()
        self._last_diagnostics = diagnostics
        process_alive = self.process.is_alive()
        port_open = bool(self.port_monitor.is_open())
        startup_elapsed = time.monotonic() - self._starting_at if self._starting_at is not None else None
        display = compute_display_state(
            diagnostics, process_alive=process_alive, port_open=port_open,
            is_stopping=self._is_stopping, startup_elapsed_seconds=startup_elapsed,
            started_at=self._started_wall,
        )
        if display.status in RUNNING_STATUSES:
            self._starting_at = None
            if self._server_pid is None and not self._pid_lookup_running:
                self._pid_lookup_running = True

                def found(result):
                    self._pid_lookup_running = False
                    if isinstance(result, dict) and result.get("pid"):
                        self._server_pid = result["pid"]

                self._run_job(lambda: {"pid": port_owner_pid()}, found)
        else:
            self._server_pid = None

        previous = self._last_status
        self._last_display = display
        running = display.status in RUNNING_STATUSES
        self._connection_values = {
            key: (str(diagnostics.get(key) or "") if running else "")
            for key in ("api_url", "certificate_url", "certificate_sha256", "netbird_ip")
        }
        self._log_step_transitions(display)
        self.pages.render_state(display, diagnostics, process_alive)
        self._render_sidebar(display, diagnostics)
        if display.status == "no_accounts" and previous != "no_accounts":
            self.append_log("資料庫尚無帳號：請建立第一個管理員，或匯入遷移包。", "warning")
            self.show_page("accounts")
        if display.status in RUNNING_STATUSES and previous not in RUNNING_STATUSES:
            self.refresh_overview(force=True)
            self.refresh_tailscale(force=True)
            self.refresh_backup_info(force=True)
        self._handle_unexpected_stop(display.status)
        if not self._busy:
            self.refresh_admin_info()
            self.refresh_backup_info()
            self.refresh_overview()
            self.refresh_tailscale()
            self._auto_backup_tick()
        self._last_status = display.status
        if self.tray:
            self.tray.set_status(display.status)

    def started_at(self, diagnostics: dict) -> datetime.datetime | None:
        if self._started_wall is not None:
            return self._started_wall
        return presenters.parse_time(diagnostics.get("checked_at")) if self.is_running else None

    def _render_sidebar(self, display, diagnostics) -> None:
        now = datetime.datetime.now().astimezone()
        status = display.status
        if status in RUNNING_STATUSES:
            uptime = presenters.uptime_text(self.started_at(diagnostics), now)
            subtitle = f"已運作 {uptime}" if uptime else "連線正常"
            title = "運作中" if status == "running" else "尚無帳號"
        elif status == "starting":
            title, subtitle = "啟動中", f"第 {display.current_step or 1}/{STEP_COUNT} 步"
        elif status == "error":
            title, subtitle = "錯誤", display.title.replace("錯誤：", "")
        elif status == "stopping":
            title, subtitle = "停止中", ""
        else:
            title, subtitle = "未啟動", "手機和筆電連不到"
        self.sidebar.set_status(status, title, subtitle)
        problems = sum(
            1 for moment, level, _category, _text in self._log_lines
            if level in ("warning", "error") and moment.date() == now.date()
        )
        self.sidebar.set_badge("log", problems)
        version = (self.overview or {}).get("server_version")
        footer = [f"伺服器 v{version}" if version else "伺服器 —", f"控制台 {CONSOLE_VERSION}"]
        if self._server_pid and status in RUNNING_STATUSES:
            footer.append(f"PID {self._server_pid} · :8732")
        self.sidebar.set_footer(footer)

    def _log_step_transitions(self, display) -> None:
        current = {step.n: step.status for step in display.steps}
        if display.status in ("not_started", "stopping"):
            self._step_snapshot = dict(current)
            return
        if self._step_snapshot is None:
            self._step_snapshot = dict(current)
            return
        for step in display.steps:
            if self._step_snapshot.get(step.n) != step.status:
                if step.n == STEP_COUNT and step.status == "done":
                    continue
                entry = step_log_line(step)
                if entry:
                    self.append_log(entry[1], entry[0])
        self._step_snapshot = dict(current)

    def effective_account_count(self, diagnostics):
        if self.is_running and diagnostics.get("account_count") is not None:
            return diagnostics.get("account_count")
        return self.admin_info.get("account_count")

    # ====================================================== auto-restart on stop
    def _handle_unexpected_stop(self, status: str) -> None:
        was_running = self._last_status in RUNNING_STATUSES
        stopped_unexpectedly = was_running and status in ("error", "not_started") and not self._user_requested_stop
        if not stopped_unexpectedly:
            return
        if self.tray:
            self.tray.notify("家中伺服器控制台", "伺服器意外停止。")
        if not self.settings.auto_restart:
            return
        now = time.monotonic()
        self._restart_timestamps = [t for t in self._restart_timestamps if now - t < AUTO_RESTART_WINDOW_SECONDS]
        if len(self._restart_timestamps) >= AUTO_RESTART_MAX_ATTEMPTS:
            self.append_log("[控制台] 10 分鐘內已自動重啟 3 次，停止重試。", "error")
            if self.tray:
                self.tray.notify("家中伺服器控制台", "自動重啟已達上限，請手動檢查。")
            return
        self._restart_timestamps.append(now)
        self.append_log("[控制台] 偵測到伺服器意外停止，將自動重新啟動。", "warning")
        self.root.after(1000, self.start_server)

    # =========================================================== window / tray
    def _on_close_button(self) -> None:
        if not self.settings.close_to_tray or self.tray is None:
            self.exit_application()
            return
        self.root.withdraw()
        if not self._shown_tray_hint:
            self._shown_tray_hint = True
            self.tray.notify(
                "家中伺服器控制台", "控制台已縮到系統匣，伺服器仍在背景執行。點兩下圖示可再打開。"
            )

    def show_window(self) -> None:
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def exit_application(self) -> None:
        def finish():
            if self.tray:
                self.tray.stop()
            self.root.after(200, self.root.destroy)

        if self.process.is_alive() or ProcessManager.is_port_open(timeout=0.5):
            if messagebox.askyesno("結束控制台", "是否同時停止家中伺服器？選「否」會保留伺服器繼續執行。"):
                self.stop_server(ask_confirm=False, then=finish)
                return
        finish()


__all__ = ["ConsoleApp", "PAGE_TITLES", "CONSOLE_VERSION"]
