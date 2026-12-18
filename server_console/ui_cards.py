"""Cards for the 方案 C pages. Each card is one canvas that redraws its own
text on every size or data change (`draw_body`), so a page with tables and
lists still costs only a handful of native windows. Buttons and inputs are
real widgets embedded with `add_widget` / `place_widget`.
"""

from __future__ import annotations

import datetime
import tkinter as tk

from PIL import Image, ImageTk

from server_console.ui_theme import (
    BORDER, BROWN, BUTTON_BORDER, CARD_BG, FONT_MONO, GREEN, NAVY, PRIMARY, RED, ROW_LINE, TEXT,
    TEXT_MUTED, TEXT_SECONDARY, VALUE_BG, VALUE_BORDER, WINDOW_BG, px, scaled_font,
)
from server_console.ui_widgets import Panel, circle_photo, fit_text, rounded_image, _remember

PAD = 20
DOT_COLORS = {"good": GREEN, "warn": "#D99A1E", "bad": RED, "none": "#A9B2BB", "info": PRIMARY}
TEXT_COLORS = {"good": GREEN, "warn": BROWN, "bad": RED, "none": TEXT_SECONDARY, "info": PRIMARY}
WARN_FILL, WARN_BORDER, WARN_TEXT = "#FDF3DC", "#F0DCA8", "#6B4700"


def line_height(size: float, weight: str = "normal", family: str | None = None) -> int:
    font = scaled_font(size, weight, family) if family else scaled_font(size, weight)
    return font.metrics("linespace")


class DrawPanel(Panel):
    """White card: bold title, optional right-hand note, then `draw_body`."""

    def __init__(self, master, title: str = "", right_text: str = "", right_color: str = TEXT_MUTED):
        super().__init__(master, fill=CARD_BG, border=BORDER, radius=10)
        self._title = title
        self._right = (right_text, right_color)
        self._windows: dict[str, tuple[int, tk.Widget]] = {}
        self._placed: set[str] = set()
        self._photos: dict = {}
        self._links: dict[str, object] = {}
        self.configure(height=px(80))
        self.bind("<Configure>", lambda _e: self.redraw(), add="+")

    # ---- embedded widgets --------------------------------------------------
    def add_widget(self, name: str, widget: tk.Widget) -> tk.Widget:
        item = self.create_window(0, 0, anchor="nw", window=widget, state="hidden")
        self._windows[name] = (item, widget)
        return widget

    def place_widget(self, name: str, x: float, y: float, anchor: str = "nw") -> None:
        item, _widget = self._windows[name]
        self.coords(item, x, y)
        self.itemconfigure(item, anchor=anchor, state="normal")
        self._placed.add(name)

    def widget_size(self, name: str) -> tuple[int, int]:
        widget = self._windows[name][1]
        return widget.winfo_reqwidth(), widget.winfo_reqheight()

    # ---- text helpers ----------------------------------------------------------
    def t(self, x, y, text, size=13.5, weight="normal", color=TEXT, anchor="nw", family=None, width=0):
        font = scaled_font(size, weight, family) if family else scaled_font(size, weight)
        return self.create_text(x, y, text=text, anchor=anchor, fill=color, font=font, width=width,
                                tags=("dyn",))

    def link(self, x, y, text, command, size=13, anchor="nw", color=PRIMARY):
        item = self.t(x, y, text, size, color=color, anchor=anchor)
        tag = f"link{item}"
        self.addtag_withtag(tag, item)
        self._links[tag] = command
        self.tag_bind(tag, "<ButtonRelease-1>", lambda _e: command())
        self.tag_bind(tag, "<Enter>", lambda _e: self.configure(cursor="hand2"))
        self.tag_bind(tag, "<Leave>", lambda _e: self.configure(cursor=""))
        return item

    def hline(self, x1, x2, y, color=ROW_LINE):
        self.create_rectangle(x1, y, x2, y + max(1, px(1)), fill=color, width=0, tags=("dyn",))

    def dot(self, x, y, color, diameter=10, backdrop=CARD_BG):
        key = ("dot", color, diameter, backdrop)
        self._photos[key] = circle_photo(px(diameter), color, None, 0, backdrop)
        self.create_image(x, y, image=self._photos[key], tags=("dyn",))

    def box(self, x1, y1, x2, y2, fill, border, radius=6):
        w, h = max(2, int(x2 - x1)), max(2, int(y2 - y1))
        key = ("box", w, h, fill, border, radius)
        self._photos[key] = _remember(key, lambda: rounded_image(w, h, px(radius), fill, border, px(1), CARD_BG))
        self.create_image(x1, y1, image=self._photos[key], anchor="nw", tags=("dyn",))

    def note(self, x1, x2, y, text, fill=WARN_FILL, border=WARN_BORDER, color=WARN_TEXT) -> int:
        """Rounded tinted note with wrapped text; returns its bottom."""

        inner = max(px(60), int(x2 - x1) - 2 * px(14))
        probe = self.t(x1 + px(14), y + px(10), text, 13, color=color, width=inner)
        bottom = self.bbox(probe)[3] + px(10)
        self.box(x1, y, x2, bottom, fill, border, radius=8)
        self.tag_raise(probe)
        return bottom

    def set_right(self, text: str, color: str = TEXT_MUTED) -> None:
        if (text, color) != self._right:
            self._right = (text, color)
            self.redraw()

    def set_title(self, title: str) -> None:
        if title != self._title:
            self._title = title
            self.redraw()

    # ---- layout ------------------------------------------------------------------
    def redraw(self) -> None:
        width = self.winfo_width()
        if width <= 1:
            return
        self.delete("dyn")
        self._placed = set()
        self._links = {}
        y = px(18)
        if self._title:
            title = self.t(px(PAD), y, self._title, 15, "bold")
            text, color = self._right
            if text:
                self.t(width - px(PAD), y + px(2), text, 13, color=color, anchor="ne")
            y = self.bbox(title)[3] + px(10)
        y = self.draw_body(width, y)
        for name, (item, _widget) in self._windows.items():
            if name not in self._placed:
                self.itemconfigure(item, state="hidden")
        wanted = int(y + px(18))
        if int(float(self.cget("height"))) != wanted:
            self.configure(height=wanted)

    def draw_body(self, width: int, y: int) -> int:  # pragma: no cover - overridden
        return y


# =============================================================== 總覽
class TimelinePanel(DrawPanel):
    """今天: a 24-hour bar, past part tinted, labelled events above it."""

    KIND_COLORS = {"backup": GREEN, "start": NAVY, "warning": "#D99A1E", "error": RED, "change": PRIMARY}

    def __init__(self, master):
        super().__init__(master, "今天", "灰色是還沒到的時段")
        self._now = datetime.datetime.now()
        self._events: list[dict] = []

    def set_events(self, now: datetime.datetime, events: list[dict]) -> None:
        self._now = now
        self._events = sorted(events, key=lambda item: item["at"])
        self.redraw()

    def draw_body(self, width, y):
        left, right = px(PAD), width - px(PAD)
        span = max(1, right - left)
        row_h = line_height(11.5) + px(4)
        label_top = y + px(4)
        bar_top = label_top + 2 * row_h + px(10)
        bar_h = px(12)
        midnight = self._now.replace(hour=0, minute=0, second=0, microsecond=0)

        def x_of(moment):
            seconds = (moment - midnight).total_seconds()
            return left + span * min(1.0, max(0.0, seconds / 86400))

        now_x = x_of(self._now)
        self.box(left, bar_top, right, bar_top + bar_h, "#EEF1F4", None, radius=6)
        if now_x - left > px(6):
            self.box(left, bar_top, now_x, bar_top + bar_h, "#DDF1E5", None, radius=6)

        occupied: list[list[tuple[float, float]]] = [[], []]
        changes = 0
        font = scaled_font(11.5)
        for event in self._events:
            moment = event["at"]
            if moment.date() != self._now.date():
                continue
            kind = event.get("kind", "start")
            color = self.KIND_COLORS.get(kind, NAVY)
            x = x_of(moment)
            if kind == "change":
                changes += 1
                self.create_rectangle(x, bar_top - px(6), x + max(1, px(1.5)), bar_top, fill=color, width=0,
                                      tags=("dyn",))
                continue
            text = f"{moment:%H:%M} {event['label']}"
            text_w = font.measure(text)
            start = min(max(left, x - px(4)), right - text_w)
            placed_row = None
            for row in (0, 1):
                if all(start + text_w + px(8) <= a or start >= b + px(8) for a, b in occupied[row]):
                    placed_row = row
                    break
            if placed_row is None:
                self.create_rectangle(x, bar_top - px(8), x + max(1, px(2)), bar_top, fill=color, width=0,
                                      tags=("dyn",))
                continue
            occupied[placed_row].append((start, start + text_w))
            text_y = label_top + (1 - placed_row) * row_h
            label_color = {"warning": BROWN, "error": RED}.get(kind, TEXT_SECONDARY)
            self.t(start, text_y, text, 11.5, color=label_color)
            self.create_rectangle(x, text_y + row_h - px(2), x + max(1, px(2)), bar_top, fill=color, width=0,
                                  tags=("dyn",))
        self.create_rectangle(now_x - px(1), bar_top - px(8), now_x + px(1), bar_top + bar_h + px(8),
                              fill=NAVY, width=0, tags=("dyn",))
        below = bar_top + bar_h + px(10)
        now_text = f"{self._now:%H:%M} 現在"
        now_w = scaled_font(11.5, "bold").measure(now_text)
        self.t(min(max(left, now_x - now_w / 2), right - now_w), below, now_text, 11.5, "bold", NAVY)
        ticks_y = below + row_h
        for hour in range(0, 25, 3):
            anchor = "nw" if hour == 0 else ("ne" if hour == 24 else "n")
            self.t(left + span * hour / 24, ticks_y, str(hour), 11, color=TEXT_MUTED, anchor=anchor)
        legend_y = ticks_y + row_h + px(4)
        x = left
        for kind, label in (("backup", "備份"), ("change", f"資料修改 {changes} 筆"), ("warning", "警告"),
                            ("error", "錯誤")):
            self.dot(x + px(5), legend_y + px(8), self.KIND_COLORS[kind], 8)
            item = self.t(x + px(14), legend_y, label, 12, color=TEXT_SECONDARY)
            x = self.bbox(item)[2] + px(18)
        return legend_y + line_height(12)


class ReachPanel(DrawPanel):
    """誰連得到: caption, coloured dot + state, detail."""

    def __init__(self, master, footer: str = ""):
        super().__init__(master, "誰連得到")
        self._rows: list[tuple[str, str, str, str]] = []
        self._footer = footer

    def set_rows(self, rows) -> None:
        rows = [tuple(row) for row in rows]
        if rows != self._rows:
            self._rows = rows
            self.redraw()

    def draw_body(self, width, y):
        caption_w = px(84)
        for caption, level, state, detail in self._rows:
            row_h = px(30)
            middle = y + row_h // 2
            self.t(px(PAD), middle, caption, 13.5, color=TEXT_SECONDARY, anchor="w")
            x = px(PAD) + caption_w
            if level != "plain":
                self.dot(x + px(6), middle, DOT_COLORS.get(level, DOT_COLORS["none"]), 10)
                x += px(18)
            state_item = self.t(x, middle, state, 13.5, color=TEXT_COLORS.get(level, TEXT) if level != "plain" else TEXT,
                                anchor="w")
            if detail:
                detail_x = self.bbox(state_item)[2] + px(10)
                room = width - px(PAD) - detail_x
                self.t(detail_x, middle, fit_text(scaled_font(13), detail, room), 13, color=TEXT_MUTED, anchor="w")
            y += row_h
        if self._footer:
            y += px(6)
            item = self.t(px(PAD), y, self._footer, 12.5, color=TEXT_MUTED, width=width - 2 * px(PAD))
            y = self.bbox(item)[3]
        return y


class DataPanel(DrawPanel):
    """資料庫內容: four big numbers, then 需要注意 with a link to the log."""

    def __init__(self, master, on_open_log):
        super().__init__(master, "資料庫內容")
        self._counts: dict | None = None
        self._attention: list[tuple[str, str, str]] = []
        self._on_open_log = on_open_log
        self._missing = ""

    def set_data(self, counts: dict | None, attention, missing: str = "") -> None:
        attention = [tuple(item) for item in attention]
        if (counts, attention, missing) != (self._counts, self._attention, self._missing):
            self._counts, self._attention, self._missing = counts, attention, missing
            self.redraw()

    def draw_body(self, width, y):
        fields = (("owners", "地主"), ("lands", "土地"), ("ownerships", "持分"), ("users", "帳號"))
        column = (width - 2 * px(PAD)) / 4
        top = y + px(2)
        for index, (key, caption) in enumerate(fields):
            x = px(PAD) + column * index
            if index:
                self.create_rectangle(x - px(12), top, x - px(12) + max(1, px(1)), top + px(52), fill=ROW_LINE,
                                      width=0, tags=("dyn",))
            value = "—" if not self._counts or self._counts.get(key) is None else f"{int(self._counts[key]):,}"
            self.t(x, top, value, 24, "bold")
            self.t(x, top + px(34), caption, 12.5, color=TEXT_SECONDARY)
        y = top + px(60)
        if self._missing:
            item = self.t(px(PAD), y, self._missing, 12, color=TEXT_MUTED, width=width - 2 * px(PAD))
            y = self.bbox(item)[3] + px(4)
        y += px(10)
        self.t(px(PAD), y, "需要注意", 14, "bold")
        y += line_height(14, "bold") + px(6)
        rows = self._attention[:3] or [("—", "沒有需要處理的事", "none")]
        for when, text, level in rows:
            self.hline(px(PAD), width - px(PAD), y)
            middle = y + px(15)
            color = TEXT_COLORS.get(level, TEXT) if level != "none" else TEXT_SECONDARY
            self.t(px(PAD), middle, when, 13, color=TEXT_MUTED, anchor="w")
            link_w = scaled_font(13).measure("看日誌") if level != "none" else 0
            room = width - 2 * px(PAD) - px(54) - link_w - px(12)
            self.t(px(PAD) + px(54), middle, fit_text(scaled_font(13), text, room), 13, color=color, anchor="w")
            if level != "none":
                self.link(width - px(PAD), middle, "看日誌", self._on_open_log, anchor="e", color=NAVY)
            y += px(30)
        return y


class ListPanel(DrawPanel):
    """A titled list of (time, text) rows, or an empty message."""

    def __init__(self, master, title, empty_text="沒有資料"):
        super().__init__(master, title)
        self._rows: list[tuple[str, str]] = []
        self._empty = empty_text

    def set_rows(self, rows, empty_text: str | None = None) -> None:
        rows = [tuple(row) for row in rows]
        empty_text = self._empty if empty_text is None else empty_text
        if rows != self._rows or empty_text != self._empty:
            self._rows, self._empty = rows, empty_text
            self.redraw()

    def draw_body(self, width, y):
        if not self._rows:
            item = self.t(px(PAD), y + px(4), self._empty, 13, color=TEXT_MUTED, width=width - 2 * px(PAD))
            return self.bbox(item)[3]
        time_w = max(scaled_font(13).measure(when) for when, _text in self._rows) + px(16)
        for when, text in self._rows:
            self.hline(px(PAD), width - px(PAD), y)
            middle = y + px(15)
            self.t(px(PAD), middle, when, 13, color=TEXT_MUTED, anchor="w")
            room = width - 2 * px(PAD) - time_w
            self.t(px(PAD) + time_w, middle, fit_text(scaled_font(13.5), text, room), 13.5, anchor="w")
            y += px(30)
        return y


# ======================================================= key/value cards
class KeyValuePanel(DrawPanel):
    """Rows of caption + value (grey box for copyable values) + optional
    button, a description under the title, and an optional picture (QR) on
    the right. rows: (key, caption, value, boxed, button_name or None)."""

    CAPTION_W = 110

    def __init__(self, master, title, description=""):
        super().__init__(master, title)
        self._description = description
        self._rows: list[tuple] = []
        self._picture: ImageTk.PhotoImage | None = None
        self._picture_caption = ""

    def set_description(self, text: str) -> None:
        if text != self._description:
            self._description = text
            self.redraw()

    def set_rows(self, rows) -> None:
        rows = [tuple(row) for row in rows]
        if rows != self._rows:
            self._rows = rows
            self.redraw()

    def set_picture(self, photo, caption: str = "") -> None:
        self._picture = photo
        self._picture_caption = caption
        self.redraw()

    def draw_body(self, width, y):
        right_edge = width - px(PAD)
        if self._picture is not None:
            picture_w = self._picture.width()
            right_edge -= picture_w + px(22)
        if self._description:
            item = self.t(px(PAD), y - px(4), self._description, 12.5, color=TEXT_SECONDARY,
                          width=right_edge - px(PAD))
            y = self.bbox(item)[3] + px(8)
        top = y
        mono = scaled_font(13, family=FONT_MONO)
        for key, caption, value, boxed, button in self._rows:
            row_h = px(42)
            middle = y + row_h // 2
            self.t(px(PAD), middle, caption, 13.5, color=TEXT_SECONDARY, anchor="w")
            value_left = px(PAD) + px(self.CAPTION_W)
            value_right = right_edge
            if button:
                button_w, _button_h = self.widget_size(button)
                self.place_widget(button, right_edge, middle, anchor="e")
                value_right = right_edge - button_w - px(12)
            text = value or "—"
            if boxed:
                self.box(value_left, middle - px(16), value_right, middle + px(16), VALUE_BG, VALUE_BORDER)
                shown = fit_text(mono, text, int(value_right - value_left - px(20)))
                self.t(value_left + px(10), middle, shown, 13, family=FONT_MONO, anchor="w",
                       color=TEXT if value else TEXT_MUTED)
            else:
                shown = fit_text(scaled_font(13.5), text, int(value_right - value_left))
                self.t(value_left, middle, shown, 13.5, anchor="w", color=TEXT if value else TEXT_MUTED)
            y += row_h
        if self._picture is not None:
            picture_x = width - px(PAD) - self._picture.width()
            self.create_image(picture_x, top, image=self._picture, anchor="nw", tags=("dyn",))
            bottom = top + self._picture.height()
            if self._picture_caption:
                caption = self.t(picture_x + self._picture.width() / 2, bottom + px(6), self._picture_caption, 12,
                                 color=TEXT_SECONDARY, anchor="n")
                bottom = self.bbox(caption)[3]
            y = max(y, bottom)
        return y


class TablePanel(DrawPanel):
    """Header row + data rows. columns: (caption, weight); a cell is text or
    (text, color). `link` (text, callback(row_index)) adds a right-aligned link
    to every row; `extra` is a muted last line; `note` a tinted box at the end."""

    def __init__(self, master, title, columns, link_text: str = "", on_link=None):
        super().__init__(master, title)
        self._columns = list(columns)
        self._rows: list[list] = []
        self._extra = ""
        self._note = ""
        self._empty = ""
        self._link_text = link_text
        self._on_link = on_link

    def set_rows(self, rows, extra: str = "", note: str = "", empty: str = "") -> None:
        self._rows = [list(row) for row in rows]
        self._extra, self._note, self._empty = extra, note, empty
        self.redraw()

    def draw_body(self, width, y):
        left, right = px(PAD), width - px(PAD)
        link_w = scaled_font(13).measure(self._link_text) + px(12) if self._link_text else 0
        total = sum(weight for _caption, weight in self._columns)
        span = right - left - link_w
        xs, x = [], left
        for _caption, weight in self._columns:
            xs.append(x)
            x += span * weight / total
        xs.append(left + span)
        for index, (caption, _weight) in enumerate(self._columns):
            self.t(xs[index], y, caption, 12.5, "bold", TEXT_SECONDARY)
        y += line_height(12.5, "bold") + px(8)
        self.hline(left, right, y, BORDER)
        if not self._rows and self._empty:
            item = self.t(left, y + px(10), self._empty, 13, color=TEXT_MUTED)
            y = self.bbox(item)[3] + px(4)
        for row_index, row in enumerate(self._rows):
            middle = y + px(18)
            for index, cell in enumerate(row[: len(self._columns)]):
                text, color = (cell if isinstance(cell, tuple) else (cell, TEXT))
                room = int(xs[index + 1] - xs[index] - px(10))
                family = FONT_MONO if index == 1 and str(text).endswith(".zip") else None
                font = scaled_font(12.5, family=family) if family else scaled_font(13)
                self.t(xs[index], middle, fit_text(font, str(text), room), 12.5 if family else 13, color=color,
                       anchor="w", family=family)
            if self._link_text and self._on_link:
                self.link(right, middle, self._link_text, lambda i=row_index: self._on_link(i), anchor="e",
                          color=NAVY)
            y += px(36)
            self.hline(left, right, y)
        if self._extra:
            self.t(left, y + px(10), self._extra, 12.5, color=TEXT_MUTED)
            y += px(10) + line_height(12.5)
        if self._note:
            y = self.note(left, right, y + px(14), self._note)
        return y


class StepListPanel(DrawPanel):
    """Numbered explanation rows plus an optional warning note."""

    def __init__(self, master, title, steps, note=""):
        super().__init__(master, title)
        self._steps = list(steps)
        self._note = note

    def draw_body(self, width, y):
        for index, text in enumerate(self._steps, start=1):
            middle = y + px(16)
            self.dot(px(PAD) + px(10), middle, "#8FA2B4", 20)
            self.t(px(PAD) + px(10), middle, str(index), 11.5, "bold", "#FFFFFF", anchor="center")
            self.t(px(PAD) + px(30), middle, text, 13.5, anchor="w")
            y += px(32)
        if self._note:
            y = self.note(px(PAD), width - px(PAD), y + px(10), self._note)
        return y


class TogglePanel(DrawPanel):
    """Rows of title + explanation with an on/off switch on the right."""

    def __init__(self, master, title, on_toggle):
        super().__init__(master, title)
        self._rows: list[tuple[str, str, str, bool, bool]] = []  # key, title, detail, value, enabled
        self._on_toggle = on_toggle

    def set_rows(self, rows) -> None:
        rows = [tuple(row) for row in rows]
        if rows != self._rows:
            self._rows = rows
            self.redraw()

    def _switch(self, on: bool, enabled: bool):
        w, h = px(40), px(22)
        track = (GREEN if on else BUTTON_BORDER) if enabled else "#E3E7EB"
        key = ("switch", w, h, track)

        def build():
            scale = 4
            image = rounded_image(w * scale, h * scale, h * scale // 2, track, None, 0, CARD_BG)
            from PIL import ImageDraw

            draw = ImageDraw.Draw(image)
            knob = (h - px(4)) * scale
            x0 = (w - h + px(2)) * scale if on else px(2) * scale
            draw.ellipse((x0, px(2) * scale, x0 + knob, px(2) * scale + knob), fill="#FFFFFF")
            return image.resize((w, h), Image.LANCZOS)

        return _remember(key, build)

    def draw_body(self, width, y):
        for index, (key, title, detail, value, enabled) in enumerate(self._rows):
            if index:
                self.hline(px(PAD), width - px(PAD), y)
            top = y + px(12)
            title_item = self.t(px(PAD), top, title, 14, color=TEXT if enabled else TEXT_MUTED)
            bottom = self.bbox(title_item)[3]
            if detail:
                detail_item = self.t(px(PAD), bottom + px(2), detail, 12.5, color=TEXT_MUTED,
                                     width=width - 2 * px(PAD) - px(60))
                bottom = self.bbox(detail_item)[3]
            row_bottom = bottom + px(12)
            self._photos[("switch", key)] = self._switch(value, enabled)
            switch = self.create_image(width - px(PAD), (y + row_bottom) / 2, anchor="e",
                                       image=self._photos[("switch", key)], tags=("dyn",))
            if enabled:
                hit = self.create_rectangle(px(PAD), y, width - px(PAD), row_bottom, outline="", fill="",
                                            tags=("dyn",))
                for item in (hit, switch, title_item):
                    self.tag_bind(item, "<ButtonRelease-1>", lambda _e, k=key, v=value: self._on_toggle(k, not v))
                    self.tag_bind(item, "<Enter>", lambda _e: self.configure(cursor="hand2"))
                    self.tag_bind(item, "<Leave>", lambda _e: self.configure(cursor=""))
            y = row_bottom
        return y


class ChipBar(tk.Canvas):
    """Filter chips for the log page: 全部 / 錯誤 n / 警告 n / ..."""

    def __init__(self, master, chips, on_select):
        self._chips = list(chips)  # (key, label)
        self._counts: dict[str, int] = {}
        self._active = self._chips[0][0]
        self._on_select = on_select
        self._height = px(30)
        super().__init__(master, height=self._height, width=1, bg=WINDOW_BG, highlightthickness=0, bd=0)
        self._cells: dict[str, tuple[int, int]] = {}
        self._photos: dict = {}
        self.bind("<ButtonRelease-1>", self._click)
        self.bind("<Motion>", lambda e: self.configure(cursor="hand2" if self._key_at(e.x) else ""))
        self.redraw()

    @property
    def active(self) -> str:
        return self._active

    def set_active(self, key: str) -> None:
        self._active = key
        self.redraw()

    def set_counts(self, counts: dict[str, int]) -> None:
        if counts != self._counts:
            self._counts = dict(counts)
            self.redraw()

    def _label(self, key, label):
        count = self._counts.get(key)
        return f"{label} {count}" if count is not None else label

    def redraw(self) -> None:
        self.delete("all")
        font = scaled_font(12.5)
        x = 0
        for key, label in self._chips:
            text = self._label(key, label)
            w = font.measure(text) + px(20)
            active = key == self._active
            fill, border, color = (NAVY, None, "#FFFFFF") if active else (CARD_BG, "#D3DAE0", TEXT_SECONDARY)
            photo_key = ("chip", w, self._height, fill, border)
            self._photos[key] = _remember(photo_key, lambda w=w, f=fill, b=border: rounded_image(
                w, self._height, self._height // 2, f, b, px(1) if b else 0, WINDOW_BG))
            self.create_image(x, 0, image=self._photos[key], anchor="nw")
            self.create_text(x + w / 2, self._height / 2, text=text, font=font, fill=color)
            self._cells[key] = (x, x + w)
            x += w + px(8)
        self.configure(width=max(1, x - px(8)))

    def _key_at(self, x):
        for key, (left, right) in self._cells.items():
            if left <= x < right:
                return key
        return None

    def _click(self, event):
        key = self._key_at(event.x)
        if key:
            self.set_active(key)
            self._on_select(key)


def qr_photo(url: str, side: int) -> ImageTk.PhotoImage:
    from server_console.qrcode_widget import qr_image

    picture = qr_image(url or "https://example.invalid/", faded=not url)
    return ImageTk.PhotoImage(picture.resize((side, side), Image.NEAREST))
