"""The seven pages of 方案 C and the header above them.

Pages only draw what ConsoleApp (ui_main.py) knows; every action calls back
into the app. Rendering is idempotent and cheap, so the app can call the
render_* methods whenever its data changes.
"""

from __future__ import annotations

import datetime
import tkinter as tk
from tkinter import ttk

from server_console import presenters
from server_console.overview_client import BACKUP_PREFIX
from server_console.state import STEP_COUNT
from server_console.ui_cards import (
    ChipBar, DataPanel, KeyValuePanel, ListPanel, ReachPanel, StepListPanel, TablePanel, TimelinePanel,
    TogglePanel, qr_photo,
)
from server_console.ui_panels import StatusBar, StepsPanel
from server_console.ui_theme import (
    BORDER, BROWN, CARD_BG, FONT_MONO, GREEN, RED, TEXT, TEXT_MUTED, TEXT_SECONDARY, WINDOW_BG, px,
    scaled_font,
)
from server_console.ui_widgets import Box, CanvasButton, Label, PageScroller, RoundedEntry, RoundedFrame

PAGE_TITLES = {
    "overview": ("總覽", ""),
    "connection": ("連線與 QR", "手機和筆電怎麼連到這台主機"),
    "backup": ("備份", "伺服器開著時每天自動備份一次，保留最近 30 份"),
    "accounts": ("帳號", "手機和筆電登入用的帳號"),
    "migration": ("遷移匯入", "把單機版或舊主機的資料搬進來"),
    "log": ("日誌", "控制台、伺服器與資料修改紀錄"),
    "settings": ("設定", ""),
}
LOG_CHIPS = (
    ("all", "全部"), ("error", "錯誤"), ("warning", "警告"), ("change", "資料修改"),
    ("login", "登入"), ("backup", "備份"), ("startup", "啟動"),
)
TAILSCALE_SERVE_COMMAND = "tailscale serve --bg https+insecure://127.0.0.1:8732"
RESTORE_NOTE = "還原會覆蓋目前的資料，所以控制台不提供一鍵還原。需要還原時，請先記下要用哪一份備份再處理。"
QR_SIDE = 150
MAX_BACKUP_ROWS = 10
RUNNING = ("running", "no_accounts")


class Pages(Box):
    def __init__(self, master, app):
        super().__init__(master, bg=WINDOW_BG)
        self.app = app
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        self._build_header()
        self.holder = Box(self, bg=WINDOW_BG)
        self.holder.grid(row=1, column=0, sticky="nsew")
        self.holder.grid_columnconfigure(0, weight=1)
        self.holder.grid_rowconfigure(0, weight=1)
        self._frames: dict[str, tk.Widget] = {}
        self._scrollers: dict[str, PageScroller] = {}
        self._signatures: dict[str, object] = {}
        self._display = None
        self._qr_cache: dict[str, object] = {}
        self.forms = None
        self._log_chip = "all"
        self._log_search = tk.StringVar()
        self._copied_timers: dict[str, str] = {}
        builders = {
            "overview": self._build_overview, "connection": self._build_connection, "backup": self._build_backup,
            "accounts": self._build_accounts, "migration": self._build_migration, "log": self._build_log,
            "settings": self._build_settings,
        }
        for key, build in builders.items():
            if key == "log":
                frame = Box(self.holder, bg=WINDOW_BG)
                build(frame)
            else:
                scroller = PageScroller(self.holder, background=WINDOW_BG)
                scroller.content.grid_columnconfigure(0, weight=1)
                build(scroller.content)
                self._scrollers[key] = scroller
                frame = scroller
            self._frames[key] = frame
        self.render_settings()

    # ================================================================ header
    def _build_header(self) -> None:
        header = Box(self, bg=WINDOW_BG)
        header.grid(row=0, column=0, sticky="ew", padx=28, pady=(20, 0))
        header.grid_columnconfigure(2, weight=1)
        self.title_label = Label(header, "", 22, "bold", bg=WINDOW_BG)
        self.title_label.grid(row=0, column=0, sticky="w")
        self.subtitle_label = Label(header, "", 13, color=TEXT_SECONDARY, bg=WINDOW_BG)
        self.subtitle_label.grid(row=0, column=1, sticky="w", padx=(12, 0), pady=(6, 0))
        actions = Box(header, bg=WINDOW_BG)
        actions.grid(row=0, column=3, sticky="e")
        app = self.app
        self.start_button = CanvasButton(actions, "啟動", app.on_start_clicked, "green", "play", height=36,
                                         font_size=13.5, texts=("重新啟動",), backdrop=WINDOW_BG)
        self.restart_button = CanvasButton(actions, "重新啟動", app.restart_server, "gray", "restart", height=36,
                                           font_size=13.5, backdrop=WINDOW_BG)
        self.stop_button = CanvasButton(actions, "停止", app.stop_server, "gray", "stop", height=36,
                                        font_size=13.5, backdrop=WINDOW_BG)
        self.mobile_button = CanvasButton(actions, "開啟手機網頁", app.open_mobile_page, "navy", height=36,
                                          font_size=13.5, backdrop=WINDOW_BG)
        self._action_buttons = (self.start_button, self.restart_button, self.stop_button, self.mobile_button)

    def _layout_actions(self, running: bool) -> None:
        wanted = (self.restart_button, self.stop_button, self.mobile_button) if running else (
            self.start_button, self.mobile_button)
        if self._signatures.get("actions") == wanted:
            return
        self._signatures["actions"] = wanted
        for button in self._action_buttons:
            button.pack_forget()
        for index, button in enumerate(wanted):
            button.pack(side="left", padx=(8 if index else 0, 0))

    def show(self, key: str) -> None:
        for name, frame in self._frames.items():
            if name == key:
                frame.grid(row=0, column=0, sticky="nsew")
            else:
                frame.grid_remove()
        title, subtitle = PAGE_TITLES[key]
        if key == "overview":
            subtitle = presenters.long_date(datetime.datetime.now())
        self.title_label.configure(text=title)
        self.subtitle_label.configure(text=subtitle)

    def scroller(self, key):
        return self._scrollers.get(key)

    @staticmethod
    def _section(parent, row, widget, top=16, columnspan=1, column=0, padx=(28, 28)):
        widget.grid(row=row, column=column, columnspan=columnspan, sticky="new", padx=padx, pady=(top, 0))
        return widget

    # ============================================================== overview
    def _build_overview(self, content) -> None:
        content.grid_columnconfigure(0, weight=1)
        self.status_bar = StatusBar(content, lambda: self.app.show_page("accounts"),
                                    lambda: self.app.show_page("migration"))
        self.status_bar.grid(row=0, column=0, sticky="ew", padx=28, pady=(16, 0))
        self.timeline = self._section(content, 1, TimelinePanel(content))
        pair = Box(content, bg=WINDOW_BG)
        pair.grid(row=2, column=0, sticky="new", padx=28, pady=(16, 0))
        pair.grid_columnconfigure(0, weight=1, uniform="pair")
        pair.grid_columnconfigure(1, weight=1, uniform="pair")
        self.reach = ReachPanel(pair, "網址、QR Code 和 iPhone 憑證在「連線與 QR」。")
        self.reach.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        self.data_panel = DataPanel(pair, lambda: self.app.show_page("log"))
        self.data_panel.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        self.recent = self._section(content, 3, ListPanel(content, "最近動作", "最近 14 天沒有資料修改紀錄。"))
        Box(content, bg=WINDOW_BG, height=24).grid(row=4, column=0)

    def render_overview(self) -> None:
        app = self.app
        now = datetime.datetime.now().astimezone()
        display = self._display
        running = bool(display and display.status in RUNNING)
        diagnostics = app._last_diagnostics
        overview = app.overview if running else None

        events = []
        for item in app.backup_files:
            label = "備份完成" if item["label"] == "自動" else f"{item['label']}備份"
            events.append({"at": item["modified"], "label": label, "kind": "backup"})
        for moment, level, category, text in app._log_lines:
            if level in ("warning", "error"):
                events.append({"at": moment, "label": "錯誤" if level == "error" else "警告", "kind": level})
            elif text.startswith("[控制台] 正在啟動家中伺服器"):
                events.append({"at": moment, "label": "啟動伺服器", "kind": "start"})
        for change in (overview or {}).get("changes") or []:
            moment = presenters.parse_time(change.get("at"))
            if moment is not None:
                events.append({"at": moment, "label": "", "kind": "change"})
        self.timeline.set_events(now, events)

        latest = app.backup_files[0]["modified"] if app.backup_files else presenters.parse_time(
            app.backup_info.get("latest_backup_at"))
        count = len(app.backup_files) or int(app.backup_info.get("backup_count") or 0)
        backup_level, backup_text = presenters.backup_state(latest, count, now)
        phone = presenters.phone_reach(app.tailscale, running)
        laptop = presenters.laptop_reach(str(diagnostics.get("netbird_ip") or ""), running)
        snapshot = app.services.snapshot()
        service, state = snapshot if snapshot else (diagnostics.get("postgresql_service"),
                                                     diagnostics.get("postgresql_status"))
        database = presenters.database_reach(service, state) if snapshot or service else ("none", "檢查中…", "")
        free = app.disk_free
        disk_text = (f"{presenters.drive_text(str(app.backup_folder()))}剩 {free / 1024 ** 3:,.0f} GB"
                     if free is not None else "—")
        disk_level = "warn" if free is not None and free < presenters.LOW_DISK_BYTES else "plain"
        self.reach.set_rows([
            ("手機", *phone), ("公司筆電", *laptop), ("資料庫", *database),
            ("備份", backup_level, backup_text, ""), ("磁碟", disk_level, disk_text, ""),
        ])

        counts = (overview or {}).get("counts")
        missing = ""
        if not running:
            missing = "伺服器啟動後才讀得到筆數。"
        elif app.overview_error and not counts:
            missing = f"讀不到筆數：{app.overview_error}"
        attention = presenters.attention_items(
            app._log_lines, backup_level, backup_text, phone[0], phone[1], free, now)
        self.data_panel.set_data(counts, attention, missing)

        rows = []
        for change in ((overview or {}).get("changes") or [])[:6]:
            moment = presenters.parse_time(change.get("at"))
            if moment is not None:
                rows.append((presenters.short_time(moment, now), presenters.change_text(change)))
        empty = "伺服器啟動後才讀得到修改紀錄。" if not running else (
            f"讀不到修改紀錄：{app.overview_error}" if app.overview_error and not overview else
            "最近 14 天沒有資料修改紀錄。")
        self.recent.set_rows(rows, empty)

    # ============================================================ connection
    def _copy_button(self, panel, name, text, value_getter, label="複製"):
        def copy():
            value = value_getter()
            if not value:
                return
            self.app.copy_text(value)
            button.set_label("已複製")
            previous = self._copied_timers.get(name)
            if previous:
                self.after_cancel(previous)
            self._copied_timers[name] = self.after(2000, lambda: button.set_label(label))

        button = CanvasButton(panel, label, copy, "gray", "copy", height=30, font_size=12.5, backdrop=CARD_BG,
                              texts=("已複製",))
        panel.add_widget(name, button)
        return button

    def _build_connection(self, content) -> None:
        app = self.app
        self.phone_panel = self._section(content, 0, KeyValuePanel(
            content, "手機 iPhone", "經 Tailscale Serve，只有登入同一個 Tailscale 帳號的裝置連得到，沒有對外開放。"))
        self._copy_button(self.phone_panel, "copy_mobile", "複製", app.mobile_url)
        self._copy_button(self.phone_panel, "copy_serve", "複製", lambda: TAILSCALE_SERVE_COMMAND, label="複製指令")
        self.laptop_panel = self._section(content, 1, KeyValuePanel(
            content, "公司筆電", "經 NetBird 私人 VPN，防火牆只放行 100.64.0.0/10。"))
        self._copy_button(self.laptop_panel, "copy_api", "複製", lambda: app._connection_values.get("api_url", ""))
        self._copy_button(self.laptop_panel, "copy_ip", "複製", lambda: app._connection_values.get("netbird_ip", ""))
        self.cert_panel = self._section(content, 2, KeyValuePanel(
            content, "iPhone 憑證", "新手機第一次連線前，用 Safari 開下面的網址安裝憑證。"))
        self._copy_button(self.cert_panel, "copy_cert", "複製",
                          lambda: app._connection_values.get("certificate_url", ""))
        self._copy_button(self.cert_panel, "copy_sha", "複製",
                          lambda: app._connection_values.get("certificate_sha256", ""))
        Box(content, bg=WINDOW_BG, height=24).grid(row=3, column=0)

    def _qr(self, url: str):
        key = url or "faded"
        if key not in self._qr_cache:
            self._qr_cache[key] = qr_photo(url, px(QR_SIDE))
        return self._qr_cache[key]

    def render_connection(self) -> None:
        app = self.app
        display = self._display
        running = bool(display and display.status in RUNNING)
        tailscale = app.tailscale or {}
        values = app._connection_values
        level, state, _detail = presenters.phone_reach(app.tailscale, running)
        color = {"good": GREEN, "warn": BROWN, "bad": RED}.get(level, TEXT_MUTED)
        mobile = app.mobile_url()
        serve_text = ("已開啟，轉到 127.0.0.1:8732" if tailscale.get("serve_on") else
                      "沒有開啟，手機會連不到（在主機執行右邊的指令）" if tailscale.get("installed") else "沒有安裝 Tailscale")
        signature = (running, level, state, mobile, serve_text, tailscale.get("host"), tuple(values.items()))
        if self._signatures.get("connection") == signature:
            return
        self._signatures["connection"] = signature
        self.phone_panel.set_right(f"● {state}", color)
        self.phone_panel.set_rows([
            ("mobile", "手機網址", mobile, True, "copy_mobile"),
            ("serve", "Serve 狀態", serve_text, False,
             None if tailscale.get("serve_on") or not tailscale.get("installed") else "copy_serve"),
            ("host", "主機名稱", tailscale.get("host") or "", False, None),
        ])
        self.phone_panel.set_picture(self._qr(mobile), "手機掃描開啟" if mobile else "伺服器啟動後顯示")
        level, state, _detail = presenters.laptop_reach(values.get("netbird_ip", ""), running)
        color = {"good": GREEN, "warn": BROWN, "bad": RED}.get(level, TEXT_MUTED)
        self.laptop_panel.set_right(f"● {state}", color)
        self.laptop_panel.set_rows([
            ("api", "伺服器位址", values.get("api_url", "").replace("/mobile/", ""), True, "copy_api"),
            ("ip", "NetBird IP", values.get("netbird_ip", ""), True, "copy_ip"),
        ])
        self.cert_panel.set_rows([
            ("cert", "憑證頁", values.get("certificate_url", ""), True, "copy_cert"),
            ("sha", "CA 指紋", values.get("certificate_sha256", ""), True, "copy_sha"),
        ])
        for name in ("copy_mobile", "copy_api", "copy_ip", "copy_cert", "copy_sha"):
            panel = {"copy_mobile": self.phone_panel, "copy_cert": self.cert_panel,
                     "copy_sha": self.cert_panel}.get(name, self.laptop_panel)
            key = {"copy_mobile": None, "copy_api": "api_url", "copy_ip": "netbird_ip", "copy_cert": "certificate_url",
                   "copy_sha": "certificate_sha256"}[name]
            enabled = bool(mobile) if key is None else bool(values.get(key))
            panel._windows[name][1].set_enabled(enabled)

    # ================================================================ backup
    def _build_backup(self, content) -> None:
        app = self.app
        self.backup_summary = self._section(content, 0, KeyValuePanel(content, "最近一次備份"))
        self.backup_summary.add_widget("open_dir", CanvasButton(
            self.backup_summary, "開資料夾", app.open_backup_folder, "gray", "folder", height=30, font_size=12.5,
            backdrop=CARD_BG))
        self.backup_button = self.backup_summary.add_widget("backup_now", CanvasButton(
            self.backup_summary, "立即備份", app.backup_now, "navy", "backup", height=30, font_size=12.5,
            backdrop=CARD_BG, texts=("備份中…",)))
        self.backup_table = self._section(content, 1, TablePanel(
            content, "備份清單", (("時間", 1.3), ("檔案", 2.4), ("大小", 0.8), ("方式", 0.7)),
            link_text="在資料夾中顯示", on_link=self._show_backup))
        Box(content, bg=WINDOW_BG, height=24).grid(row=2, column=0)

    def _show_backup(self, index: int) -> None:
        if 0 <= index < len(self.app.backup_files):
            self.app.show_in_folder(self.app.backup_files[index]["path"])

    def set_backup_busy(self, busy: bool) -> None:
        self.backup_button.set_label("備份中…" if busy else "立即備份")
        self.backup_button.set_enabled(not busy)

    def render_backup(self) -> None:
        app = self.app
        now = datetime.datetime.now().astimezone()
        files = app.backup_files
        latest = files[0]["modified"] if files else presenters.parse_time(app.backup_info.get("latest_backup_at"))
        level, text = presenters.backup_state(latest, len(files), now)
        color = {"good": GREEN, "warn": BROWN, "bad": RED}[level]
        right = f"● {presenters.when_text(latest, now)} 成功" if level == "good" else f"● {text}"
        self.backup_summary.set_right(right, color)
        total = sum(item["bytes"] for item in files)
        free = app.disk_free
        folder = str(app.backup_folder())
        count_text = f"{len(files)} 份，佔 {presenters_bytes(total)}"
        if free is not None:
            count_text += f"　{presenters.drive_text(folder)}剩 {presenters_bytes(free)}"
        running = bool(self._display and self._display.status in RUNNING)
        self.backup_summary.set_rows([
            ("dir", "備份資料夾", folder, True, "open_dir"),
            ("count", "目前共有", count_text, False, None),
            ("next", "下次自動備份", presenters.next_backup_text(latest, running, now), False, "backup_now"),
        ])
        rows = [
            [f"{item['modified']:%Y-%m-%d %H:%M}", item["name"].replace(BACKUP_PREFIX, ""),
             presenters_bytes(item["bytes"]), item["label"]]
            for item in files[:MAX_BACKUP_ROWS]
        ]
        extra = f"…還有 {len(files) - MAX_BACKUP_ROWS} 份" if len(files) > MAX_BACKUP_ROWS else ""
        self.backup_table.set_rows(rows, extra, RESTORE_NOTE, empty="這個資料夾還沒有備份。")

    # ============================================================== accounts
    def _build_accounts(self, content) -> None:
        self.accounts_table = self._section(content, 0, TablePanel(
            content, "目前的帳號", (("帳號", 1.2), ("角色", 0.8), ("最後登入", 1.4), ("狀態", 0.8))))
        self.account_forms_holder = Box(content, bg=WINDOW_BG)
        self.account_forms_holder.grid(row=1, column=0, sticky="new", padx=28, pady=(16, 0))
        Box(content, bg=WINDOW_BG, height=24).grid(row=2, column=0)

    def render_accounts(self) -> None:
        app = self.app
        now = datetime.datetime.now().astimezone()
        users = (app.overview or {}).get("users")
        if users is None:
            count = app.account_count
            self.accounts_table.set_right(f"共 {count} 個" if count is not None else "")
            empty = ("伺服器啟動後才讀得到帳號清單。" if not app.is_running else
                     f"讀不到帳號清單：{app.overview_error}" if app.overview_error else "讀取中…")
            self.accounts_table.set_rows([], empty=empty)
            return
        self.accounts_table.set_right(f"共 {len(users)} 個")
        rows = []
        for user in users:
            last = presenters.parse_time(user.get("last_login_at"))
            rows.append([
                user.get("username", ""),
                presenters.ROLE_NAMES.get(user.get("role"), user.get("role") or ""),
                presenters.when_text(last, now) if last else ("從未登入", TEXT_MUTED),
                ("啟用", GREEN) if user.get("active") else ("停用", TEXT_MUTED),
            ])
        self.accounts_table.set_rows(rows, empty="資料庫目前沒有帳號。")

    def ensure_forms(self):
        if self.forms is None:
            from server_console.ui_management import ManagementForms

            self.forms = ManagementForms(self.account_forms_holder, self.import_holder, self.app)
        return self.forms

    # ============================================================= migration
    def _build_migration(self, content) -> None:
        self.import_holder = Box(content, bg=WINDOW_BG)
        self.import_holder.grid(row=0, column=0, sticky="new", padx=28, pady=(16, 0))
        self._section(content, 1, StepListPanel(content, "匯入時會做什麼", (
            "選擇遷移包，輸入單機版帳號密碼解開",
            "自動備份目前的資料庫",
            "停止伺服器，匯入，再重新啟動",
            "匯入完成後到「總覽」核對地主、土地、持分筆數",
        ), "匯入會取代資料庫內容。如果只是要加資料，請用筆電客戶端的「匯入 Excel」。"))
        Box(content, bg=WINDOW_BG, height=24).grid(row=2, column=0)

    # =================================================================== log
    def _build_log(self, frame) -> None:
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(1, weight=1)
        bar = Box(frame, bg=WINDOW_BG)
        bar.grid(row=0, column=0, sticky="ew", padx=28, pady=(16, 0))
        bar.grid_columnconfigure(1, weight=1)
        self.chips = ChipBar(bar, LOG_CHIPS, self._on_chip)
        self.chips.grid(row=0, column=0, sticky="w")
        self.search_box = RoundedEntry(bar, self._log_search, height=30, font_size=13)
        self.search_box.configure(width=px(120))
        Label(bar, "搜尋", 13, color=TEXT_SECONDARY, bg=WINDOW_BG).grid(row=0, column=2, sticky="e", padx=(12, 6))
        self.search_box.grid(row=0, column=3, sticky="e")
        CanvasButton(bar, "複製", self.app.copy_all_logs, "gray", "copy", height=30, font_size=12.5,
                     backdrop=WINDOW_BG).grid(row=0, column=4, padx=(8, 0))
        CanvasButton(bar, "資料夾", self.app.open_log_folder, "gray", "folder", height=30, font_size=12.5,
                     backdrop=WINDOW_BG).grid(row=0, column=5, padx=(8, 0))
        self._log_search.trace_add("write", lambda *_: self.rerender_log())

        card = RoundedFrame(frame, fill=CARD_BG, border=BORDER, radius=10)
        card.grid(row=1, column=0, sticky="nsew", padx=28, pady=(14, 24))
        card.grid_columnconfigure(0, weight=1)
        card.grid_rowconfigure(0, weight=1)
        self.log_text = tk.Text(
            card, height=1, width=1, bg=CARD_BG, fg=TEXT, font=scaled_font(12.5, family=FONT_MONO), wrap="word",
            relief="flat", bd=0, highlightthickness=0, padx=px(16), pady=px(8), tabs=(px(118), px(168)),
            spacing1=px(3), spacing3=px(3), state="disabled", cursor="arrow",
        )
        scrollbar = ttk.Scrollbar(card, orient="vertical", command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=scrollbar.set)
        self.log_text.grid(row=0, column=0, sticky="nsew", padx=(px(2), 0), pady=px(4))
        scrollbar.grid(row=0, column=1, sticky="ns", padx=(0, px(3)), pady=px(4))
        self.log_text.tag_configure("time", foreground=TEXT_MUTED)
        self.log_text.tag_configure("row_warning", background="#FDF3DC")
        self.log_text.tag_configure("row_error", background="#FCEBEA")
        tag_colors = {"startup": GREEN, "backup": GREEN, "login": GREEN, "change": "#1F5FAD", "request": TEXT_MUTED,
                      "info": TEXT_SECONDARY, "warning": BROWN, "error": RED}
        for name, color in tag_colors.items():
            self.log_text.tag_configure(f"tag_{name}", foreground=color)
        self.log_text.tag_configure("text_warning", foreground=BROWN)
        self.log_text.tag_configure("text_error", foreground=RED)

    def _on_chip(self, key: str) -> None:
        self._log_chip = key
        self.rerender_log()

    def visible_log_entries(self):
        search = self._log_search.get().strip()
        return [entry for entry in self.app.log_entries() if presenters.matches_filter(entry, self._log_chip, search)]

    def _write_entry(self, entry) -> None:
        moment, level, category, text = entry
        row = (f"row_{level}",) if level in ("warning", "error") else ()
        tag = level if level in ("warning", "error") else category
        insert = self.log_text.insert
        insert("end", f"{moment:%m-%d %H:%M:%S}\t", ("time",) + row)
        insert("end", f"{presenters.tag_label(level, category)}\t", (f"tag_{tag}",) + row)
        insert("end", f"{text}\n", ((f"text_{level}",) if level in ("warning", "error") else ()) + row)

    def _update_log_counts(self) -> None:
        entries = self.app.log_entries()
        self.chips.set_counts({
            "error": sum(1 for entry in entries if entry[1] == "error"),
            "warning": sum(1 for entry in entries if entry[1] == "warning"),
        })

    def rerender_log(self) -> None:
        at_end = self.log_text.yview()[1] >= 0.999
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        for entry in self.visible_log_entries():
            self._write_entry(entry)
        self.log_text.configure(state="disabled")
        if at_end:
            self.log_text.see("end")
        self._update_log_counts()

    def log_appended(self, entry) -> None:
        if not presenters.matches_filter(entry, self._log_chip, self._log_search.get().strip()):
            self._update_log_counts()
            return
        at_end = self.log_text.yview()[1] >= 0.999
        self.log_text.configure(state="normal")
        self._write_entry(entry)
        self.log_text.configure(state="disabled")
        if at_end:
            self.log_text.see("end")
        self._update_log_counts()

    # ============================================================== settings
    def _build_settings(self, content) -> None:
        self.toggles = self._section(content, 0, TogglePanel(content, "啟動與執行", self.app.set_setting))
        self.steps_panel = StepsPanel(content, STEP_COUNT, title="啟動檢查")
        self._section(content, 1, self.steps_panel)
        self.version_panel = self._section(content, 2, KeyValuePanel(content, "版本"))
        Box(content, bg=WINDOW_BG, height=24).grid(row=3, column=0)

    def render_settings(self) -> None:
        app = self.app
        settings = app.settings
        autostart = app.autostart_enabled()
        self.toggles.set_rows([
            ("auto_start_on_login", "登入 Windows 後自動啟動伺服器",
             "主機重開機、登入後控制台會自己打開並啟動伺服器，不用再手動點「啟動家中伺服器」。"
             if autostart is not None else "只有在 Windows 主機上才能設定。",
             bool(autostart), autostart is not None),
            ("auto_restart", "伺服器意外停止時自動重啟", "10 分鐘內最多重試 3 次，超過就停下來提醒你。",
             settings.auto_restart, True),
            ("close_to_tray", "關閉視窗時縮到系統匣", "伺服器繼續在背景執行；要結束請從系統匣圖示選「結束」。",
             settings.close_to_tray, True),
        ])
        overview = app.overview or {}
        diagnostics = app._last_diagnostics
        server = overview.get("server_version")
        mobile = overview.get("mobile_asset_version")
        schema = diagnostics.get("schema_version")
        service = diagnostics.get("postgresql_service") or ""
        from server_console.ui_main import CONSOLE_VERSION

        self.version_panel.set_rows([
            ("server", "伺服器", (f"v{server}" + (f"　手機資源 {mobile}" if mobile else "")) if server else "", False,
             None),
            ("console", "控制台", CONSOLE_VERSION, False, None),
            ("database", "資料庫", "　".join(part for part in (
                service, f"schema v{schema}" if schema else "") if part), False, None),
        ])

    # ========================================================= every second
    def render_state(self, display, diagnostics, process_alive: bool) -> None:
        self._display = display
        status = display.status
        running = status in RUNNING
        self._layout_actions(running)
        busy = self.app._busy
        stuck = status == "error" and process_alive
        signature = (status, busy, stuck, bool(self.app.mobile_url() or self.app._connection_values.get("api_url")))
        if self._signatures.get("buttons") != signature:
            self._signatures["buttons"] = signature
            self.start_button.set_label("重新啟動" if stuck else "啟動")
            self.start_button.set_enabled(not busy and status in ("not_started", "error"))
            self.stop_button.set_enabled(not busy and running)
            self.restart_button.set_enabled(not busy and running)
            self.mobile_button.set_enabled(running and signature[3])
        banner = (status, display.title, display.reason)
        if self._signatures.get("banner") != banner:
            self._signatures["banner"] = banner
            if status == "running":
                self.status_bar.grid_remove()
            else:
                self.status_bar.grid()
                self.status_bar.set_state(status, display.title, display.reason, "")
        steps = tuple((step.status, step.name, step.reason) for step in display.steps)
        if self._signatures.get("steps") != steps:
            self._signatures["steps"] = steps
            self.steps_panel.set_rows(display.steps)
            done = sum(1 for step in display.steps if step.status in ("done", "skipped"))
            failed = any(step.status == "failed" for step in display.steps)
            if failed:
                self.steps_panel.set_summary("有步驟失敗", RED)
            elif running and done == len(display.steps):
                self.steps_panel.set_summary(f"{len(display.steps)} 項全部通過", GREEN)
            else:
                self.steps_panel.set_summary("", TEXT_SECONDARY)
        self.render_connection()
        minute = datetime.datetime.now().strftime("%Y%m%d%H%M")
        if self._signatures.get("minute") != (minute, status):
            self._signatures["minute"] = (minute, status)
            self.render_overview()
            self.render_backup()
        if self.forms is not None:
            self.forms.refresh(account_count=self.app.effective_account_count(diagnostics),
                               admins=self.app.admin_info.get("admins"), busy=busy)


def presenters_bytes(value) -> str:
    from server_console.overview_client import format_bytes

    return format_bytes(value)
