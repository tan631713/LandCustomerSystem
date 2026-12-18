"""Status banner and start-up steps, each drawn on a single canvas.

Every native window costs several milliseconds to create on this project's
target laptops, so instead of one Label per text the panels draw their text as
canvas items and lay them out by hand (`_relayout`, run on every size change).
Numbers are the spec's (伺服器控制台_畫面規格.md) in design pixels.
"""

from __future__ import annotations

from server_console.ui_theme import (
    BORDER, BROWN, BROWN_BG, BUTTON_BORDER, CARD_BG, FONT_MONO, GREEN, PRIMARY, RED, STATUS_PALETTE,
    TEXT_MUTED, TEXT_SECONDARY, blend, px, scaled_font,
)
from server_console.ui_widgets import (
    CanvasButton, Panel, circle_photo, fit_text,
)

_STEP_STYLES = {
    # status: (circle fill, circle ring, digit colour, label, label colour)
    "done": (GREEN, None, "#FFFFFF", "完成", GREEN),
    "running": (PRIMARY, None, "#FFFFFF", "進行中", PRIMARY),
    "failed": (RED, None, "#FFFFFF", "失敗", RED),
    "skipped": (CARD_BG, BROWN, BROWN, "略過", BROWN),
}
_STEP_PENDING = (CARD_BG, BUTTON_BORDER, TEXT_MUTED, "未執行", TEXT_MUTED)


class StatusBar(Panel):
    """Big status line. Two lines of text on the left, and on the right either
    the PID (running) or the two "no accounts" shortcut buttons."""

    def __init__(self, master, on_bootstrap, on_import):
        text_color, background = STATUS_PALETTE["not_started"]
        super().__init__(master, fill=background, border=blend(text_color, background, 0.45), radius=10)
        self._dot_item = self.create_image(px(28), 0, anchor="center")
        self._title = self.text(50, 16, "", 22, "bold", text_color, anchor="nw")
        self._reason = self.text(50, 50, "", 14, anchor="nw", width=600)
        self._pid = self.text(0, 0, "", 13, color=TEXT_SECONDARY, anchor="e", family=FONT_MONO)
        self.bootstrap_button = CanvasButton(self, "建立第一個管理員", on_bootstrap, "primary", height=40,
                                             backdrop=BROWN_BG)
        self.import_button = CanvasButton(self, "匯入遷移包", on_import, "brown", height=40, backdrop=BROWN_BG)
        self._bootstrap_item = self.create_window(0, 0, anchor="e", window=self.bootstrap_button, state="hidden")
        self._import_item = self.create_window(0, 0, anchor="e", window=self.import_button, state="hidden")
        self._show_buttons = False
        self._pid_text = ""
        self._dot_color = text_color
        self._status = None
        self.configure(height=px(86))
        self.bind("<Configure>", lambda _e: self._relayout(), add="+")

    def set_state(self, status, title, reason, pid_text):
        text_color, background = STATUS_PALETTE[status]
        self.set_colors(fill=background, border=blend(text_color, background, 0.45))
        self.itemconfigure(self._title, text=title, fill=text_color)
        self.itemconfigure(self._reason, text=reason)
        self._dot_color = text_color
        self._dot_photo = circle_photo(px(16), text_color, None, 0, background)
        self.itemconfigure(self._dot_item, image=self._dot_photo)
        self.bootstrap_button.set_backdrop(background)
        self.import_button.set_backdrop(background)
        self._show_buttons = status == "no_accounts"
        self._pid_text = pid_text if status == "running" else ""
        self.itemconfigure(self._bootstrap_item, state="normal" if self._show_buttons else "hidden")
        self.itemconfigure(self._import_item, state="normal" if self._show_buttons else "hidden")
        self.itemconfigure(self._pid, text=self._pid_text)
        self._relayout()

    def _relayout(self):
        width = self.winfo_width()
        if width <= 1:
            return
        right = width - px(20)
        gap = px(8)
        if self._show_buttons:
            actions_width = self.bootstrap_button.winfo_reqwidth() + gap + self.import_button.winfo_reqwidth()
        elif self._pid_text:
            actions_width = scaled_font(13, family=FONT_MONO).measure(self._pid_text)
        else:
            actions_width = 0
        text_width = width - px(50) - px(20) - (actions_width + px(16) if actions_width else 0)
        self.itemconfigure(self._reason, width=max(px(120), text_width))
        title_height = self.text_height(self._title)
        top = px(16)
        reason_top = top + title_height + px(2)
        height = reason_top + self.text_height(self._reason) + px(16)
        height = max(height, px(60))
        self.coords(self._title, px(50), top)
        self.coords(self._reason, px(50), reason_top)
        self.coords(self._dot_item, px(28), height // 2)
        self.coords(self._import_item, right, height // 2)
        self.coords(self._bootstrap_item, right - self.import_button.winfo_reqwidth() - gap, height // 2)
        self.coords(self._pid, right, height // 2)
        if int(float(self.cget("height"))) != height:
            self.configure(height=height)


class StepsPanel(Panel):
    """啟動步驟: seven numbered rows; failed/skipped rows show their reason below."""

    ROW_TOP = 56
    ROW_HEIGHT = 24
    ROW_GAP = 14

    def __init__(self, master, count, title="啟動步驟"):
        super().__init__(master, fill=CARD_BG, border=BORDER, radius=10)
        self._title_item = self.text(20, 28, title, 15, "bold")
        self._summary = self.text(0, 28, "", 13, anchor="e")
        self._rows = []
        for _ in range(count):
            self._rows.append({
                "circle": self.create_image(0, 0, anchor="center"),
                "digit": self.create_text(0, 0, font=scaled_font(12, "bold"), text=""),
                "name": self.text(0, 0, "", 14),
                "status": self.text(0, 0, "", 12, anchor="e"),
                "reason": self.text(0, 0, "", 12, anchor="nw", width=230),
            })
        self._photos = {}
        self._data = []
        self._name_font = scaled_font(14)
        self._status_width = scaled_font(12).measure("進行中")
        self.configure(height=px(self.ROW_TOP + count * (self.ROW_HEIGHT + self.ROW_GAP) + 4))
        self.bind("<Configure>", lambda _e: self._relayout(), add="+")

    def set_summary(self, text, color=TEXT_SECONDARY):
        self.itemconfigure(self._summary, text=text, fill=color)

    def set_rows(self, steps):
        self._data = list(steps)
        for step, row in zip(self._data, self._rows):
            fill, ring, digit_color, label, label_color = _STEP_STYLES.get(step.status, _STEP_PENDING)
            self._photos[step.n] = circle_photo(px(self.ROW_HEIGHT), fill, ring, px(1.5) if ring else 0, CARD_BG)
            self.itemconfigure(row["circle"], image=self._photos[step.n])
            self.itemconfigure(row["digit"], text=str(step.n), fill=digit_color)
            self.itemconfigure(row["name"], text=step.name)
            self.itemconfigure(row["status"], text=label, fill=label_color)
            show_reason = step.status in ("failed", "skipped") and bool(step.reason)
            self.itemconfigure(
                row["reason"], text=step.reason if show_reason else "",
                fill=RED if step.status == "failed" else BROWN, state="normal" if show_reason else "hidden",
            )
        self._relayout()

    def _relayout(self):
        width = self.winfo_width()
        if width <= 1:
            return
        self.coords(self._summary, width - px(20), px(28))
        if not self._data:
            return
        y = px(self.ROW_TOP)
        for step, row in zip(self._data, self._rows):
            center = y + px(self.ROW_HEIGHT) // 2
            self.coords(row["circle"], px(30), center)
            self.coords(row["digit"], px(30), center)
            self.coords(row["name"], px(52), center)
            self.coords(row["status"], width - px(18), center)
            room = width - px(52) - px(18) - self._status_width - px(8)
            self.itemconfigure(row["name"], text=fit_text(self._name_font, step.name, room))
            extra = 0
            if self.itemcget(row["reason"], "state") != "hidden":
                self.itemconfigure(row["reason"], width=max(px(80), width - px(52) - px(18)))
                self.coords(row["reason"], px(52), y + px(self.ROW_HEIGHT) + px(2))
                extra = self.text_height(row["reason"]) + px(4)
            y += px(self.ROW_HEIGHT + self.ROW_GAP) + extra
        wanted = y + px(4)
        if int(float(self.cget("height"))) != wanted:
            self.configure(height=wanted)


