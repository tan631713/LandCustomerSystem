"""Left navigation rail (方案 C): server status card, seven pages, versions.

One canvas for the whole rail: the status card, every item, the badge and the
footer are canvas items, so the rail costs a single native window.
"""

from __future__ import annotations

import tkinter as tk

from server_console.ui_icons import icon
from server_console.ui_theme import (
    BADGE_BG, BADGE_TEXT, NAV_MUTED, NAV_TEXT, NAVY, NAVY_CARD, NAVY_HOVER, STATUS_PALETTE, WINDOW_BG,
    LIVE_GREEN, px, scaled_font,
)
from server_console.ui_widgets import circle_photo, fit_text, rounded_image, _remember

NAV_ITEMS = (
    ("overview", "總覽", "overview"),
    ("connection", "連線與 QR", "link"),
    ("backup", "備份", "backup"),
    ("accounts", "帳號", "user"),
    ("migration", "遷移匯入", "import"),
    ("log", "日誌", "list"),
    ("settings", "設定", "gear"),
)

WIDTH = 196
CARD_TOP = 14
CARD_HEIGHT = 62
ITEMS_TOP = 96
ITEM_HEIGHT = 42

# Dot colour on the navy card per status (the light palettes are for white pages).
_DOT = {
    "running": LIVE_GREEN, "starting": "#7DB3F0", "error": "#F07B70",
    "no_accounts": BADGE_BG, "not_started": NAV_MUTED, "stopping": NAV_MUTED,
}


class Sidebar(tk.Canvas):
    def __init__(self, master, on_select):
        super().__init__(master, width=px(WIDTH), height=1, bg=NAVY, highlightthickness=0, bd=0)
        self._on_select = on_select
        self._active = None
        self._hover = None
        self._badges: dict[str, int] = {}
        self._status = ("not_started", "未啟動", "")
        self._footer: list[str] = []
        self._photos: dict = {}
        self.bind("<Configure>", lambda _e: self.redraw(), add="+")
        self.bind("<Motion>", self._motion)
        self.bind("<Leave>", lambda _e: self._set_hover(None))
        self.bind("<ButtonRelease-1>", self._click)

    # ------------------------------------------------------------ public API
    def set_active(self, key: str) -> None:
        if key != self._active:
            self._active = key
            self.redraw()

    def set_status(self, status: str, title: str, subtitle: str) -> None:
        value = (status, title, subtitle)
        if value != self._status:
            self._status = value
            self.redraw()

    def set_badge(self, key: str, count: int) -> None:
        if self._badges.get(key, 0) != count:
            self._badges[key] = count
            self.redraw()

    def set_footer(self, lines: list[str]) -> None:
        if list(lines) != self._footer:
            self._footer = list(lines)
            self.redraw()

    # -------------------------------------------------------------- drawing
    def item_bounds(self, key: str) -> tuple[int, int]:
        index = [item[0] for item in NAV_ITEMS].index(key)
        top = px(ITEMS_TOP) + index * px(ITEM_HEIGHT)
        return top, top + px(ITEM_HEIGHT)

    def redraw(self) -> None:
        width, height = self.winfo_width(), self.winfo_height()
        if width <= 1:
            width = px(WIDTH)
        self.delete("all")
        self._draw_status(width)
        for key, label, icon_name in NAV_ITEMS:
            self._draw_item(width, key, label, icon_name)
        line_height = scaled_font(11.5).metrics("linespace")
        y = max(height - px(16) - line_height * len(self._footer), px(ITEMS_TOP) + px(ITEM_HEIGHT) * len(NAV_ITEMS))
        for line in self._footer:
            self.create_text(px(22), y, text=line, anchor="nw", font=scaled_font(11.5), fill=NAV_MUTED)
            y += line_height

    def _draw_status(self, width: int) -> None:
        status, title, subtitle = self._status
        left, top, right = px(14), px(CARD_TOP), width - px(14)
        card_w, card_h = right - left, px(CARD_HEIGHT)
        key = ("navcard", card_w, card_h)
        self._photos["card"] = _remember(key, lambda: rounded_image(card_w, card_h, px(8), NAVY_CARD, None, 0, NAVY))
        self.create_image(left, top, image=self._photos["card"], anchor="nw")
        dot = _DOT.get(status, NAV_MUTED)
        self._photos["dot"] = circle_photo(px(12), dot, None, 0, NAVY_CARD)
        middle = top + card_h // 2
        self.create_image(left + px(18), middle, image=self._photos["dot"])
        text_left = left + px(34)
        room = right - text_left - px(8)
        if subtitle:
            self.create_text(text_left, middle - px(9), anchor="w", fill="#FFFFFF",
                             text=fit_text(scaled_font(16, "bold"), title, room), font=scaled_font(16, "bold"))
            self.create_text(text_left, middle + px(12), anchor="w", fill=NAV_MUTED,
                             text=fit_text(scaled_font(11.5), subtitle, room), font=scaled_font(11.5))
        else:
            self.create_text(text_left, middle, anchor="w", fill="#FFFFFF",
                             text=fit_text(scaled_font(16, "bold"), title, room), font=scaled_font(16, "bold"))

    def _draw_item(self, width: int, key: str, label: str, icon_name: str) -> None:
        top, bottom = self.item_bounds(key)
        active = key == self._active
        if active:
            pill_w, pill_h = width - px(10), bottom - top
            photo_key = ("navpill", pill_w, pill_h)
            # rounded on the left only: draw a wider pill and let the canvas edge cut the right side
            self._photos[("pill", key)] = _remember(
                photo_key, lambda: rounded_image(pill_w + px(10), pill_h, px(8), WINDOW_BG, None, 0, NAVY)
            )
            self.create_image(px(10), top, image=self._photos[("pill", key)], anchor="nw")
        elif key == self._hover:
            self.create_rectangle(px(10), top, width, bottom, fill=NAVY_HOVER, width=0)
        color = NAVY if active else NAV_TEXT
        self._photos[("icon", key, active)] = icon(icon_name, color, 16)
        middle = (top + bottom) // 2
        self.create_image(px(24), middle, image=self._photos[("icon", key, active)], anchor="w")
        self.create_text(px(50), middle, text=label, anchor="w", fill=color,
                         font=scaled_font(14.5, "bold" if active else "normal"))
        count = self._badges.get(key, 0)
        if count:
            text = str(count) if count < 100 else "99+"
            font = scaled_font(11.5, "bold")
            badge_w = max(px(20), font.measure(text) + px(12))
            badge_h = px(18)
            right = width - px(16)
            photo_key = ("badge", badge_w, badge_h, WINDOW_BG if active else NAVY)
            self._photos[("badge", key)] = _remember(
                photo_key, lambda: rounded_image(badge_w, badge_h, badge_h // 2, BADGE_BG, None, 0,
                                                 WINDOW_BG if active else NAVY)
            )
            self.create_image(right - badge_w, middle - badge_h // 2, image=self._photos[("badge", key)], anchor="nw")
            self.create_text(right - badge_w // 2, middle, text=text, font=font, fill=BADGE_TEXT)

    # ---------------------------------------------------------- interaction
    def key_at(self, y: int) -> str | None:
        for key, _label, _icon in NAV_ITEMS:
            top, bottom = self.item_bounds(key)
            if top <= y < bottom:
                return key
        return None

    def _set_hover(self, key) -> None:
        if key != self._hover:
            self._hover = key
            self.configure(cursor="hand2" if key else "arrow")
            self.redraw()

    def _motion(self, event) -> None:
        self._set_hover(self.key_at(event.y))

    def _click(self, event) -> None:
        key = self.key_at(event.y)
        if key:
            self._on_select(key)


def status_palette(status: str) -> tuple[str, str]:
    return STATUS_PALETTE.get(status, STATUS_PALETTE["not_started"])
