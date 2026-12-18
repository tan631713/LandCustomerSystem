"""Rules behind the console's words (server_console/presenters.py and the
small clients). Pure Python: runs on any machine, no display needed."""

from __future__ import annotations

import datetime
import os
import tempfile
import time
import unittest
from pathlib import Path

from server_console import overview_client, presenters, tailscale_client

TZ = datetime.timezone(datetime.timedelta(hours=8))
NOW = datetime.datetime(2026, 12, 18, 10, 30, tzinfo=TZ)


def at(hour, minute, days=0):
    return NOW.replace(hour=hour, minute=minute) - datetime.timedelta(days=days)


class WordingTests(unittest.TestCase):
    def test_long_date_uses_chinese_weekday(self):
        self.assertEqual(presenters.long_date(NOW), "2026 年 12 月 18 日 星期五")

    def test_when_text_names_today_and_yesterday(self):
        self.assertEqual(presenters.when_text(at(9, 5), NOW), "今天 09:05")
        self.assertEqual(presenters.when_text(at(14, 20, 1), NOW), "昨天 14:20")
        self.assertEqual(presenters.when_text(at(14, 20, 2), NOW), "12/16 14:20")
        self.assertEqual(presenters.when_text(None, NOW), "—")

    def test_uptime_text_scales_its_unit(self):
        self.assertEqual(presenters.uptime_text(NOW - datetime.timedelta(days=3, hours=4), NOW), "3 天 4 小時")
        self.assertEqual(presenters.uptime_text(NOW - datetime.timedelta(hours=2, minutes=5), NOW), "2 小時 5 分")
        self.assertEqual(presenters.uptime_text(NOW - datetime.timedelta(seconds=20), NOW), "1 分鐘")
        self.assertEqual(presenters.uptime_text(None, NOW), "")

    def test_drive_text(self):
        self.assertEqual(presenters.drive_text("D:\\LandCustomerBackups"), "D 槽")
        self.assertEqual(presenters.drive_text("/tmp/x"), "磁碟")

    def test_change_text_shows_values_but_never_encrypted_content(self):
        plain = {"kind": "change", "actor": "tan", "land": "大興段 88 地號", "field": "公告現值",
                 "old": "21000", "new": "23500"}
        self.assertEqual(presenters.change_text(plain), "tan　大興段 88 地號　公告現值：21000 → 23500")
        secret = dict(plain, field="姓名", encrypted=True, old="", new="")
        self.assertIn("姓名已修改（加密內容不顯示）", presenters.change_text(secret))
        saved = {"kind": "save", "actor": "", "action": "新增", "record_id": 9, "land": ""}
        self.assertEqual(presenters.change_text(saved), "（未知帳號）　新增持分資料　持分 #9")
        blank = dict(plain, old="", new="0933")
        self.assertIn("（空白） → 0933", presenters.change_text(blank))


class LogRulesTests(unittest.TestCase):
    def test_classify_lines_into_levels_and_categories(self):
        self.assertEqual(presenters.classify_line("[2/7] NetBird 私人 VPN 已就緒"), ("info", "startup"))
        self.assertEqual(presenters.classify_line("[控制台] 立即備份完成。"), ("info", "backup"))
        self.assertEqual(presenters.classify_line('INFO: 1.2.3.4:5 - "GET /health HTTP/1.1" 200 OK'),
                         ("info", "request"))
        self.assertEqual(presenters.classify_line("Traceback (most recent call last):")[0], "error")
        self.assertEqual(presenters.classify_line("x", "warning"), ("warning", "info"))

    def test_tidy_request_keeps_host_method_path_and_result(self):
        line = 'INFO:     100.107.252.170:51122 - "GET /api/v1/lands?page=3 HTTP/1.1" 200 OK'
        self.assertEqual(presenters.tidy_request(line), "100.107.252.170  GET /api/v1/lands?page=3  200 OK")
        self.assertEqual(presenters.tidy_request("not a request"), "not a request")

    def test_filters_by_chip_and_search(self):
        warning = (NOW, "warning", "info", "帳號 office 登入失敗")
        change = (NOW, "info", "change", "tan 大興段 88 地號")
        self.assertTrue(presenters.matches_filter(warning, "all", ""))
        self.assertTrue(presenters.matches_filter(warning, "warning", ""))
        self.assertFalse(presenters.matches_filter(warning, "error", ""))
        self.assertTrue(presenters.matches_filter(change, "change", "大興"))
        self.assertFalse(presenters.matches_filter(change, "change", "中路"))
        self.assertFalse(presenters.matches_filter(change, "login", ""))

    def test_tag_label_prefers_the_level(self):
        self.assertEqual(presenters.tag_label("error", "backup"), "錯誤")
        self.assertEqual(presenters.tag_label("info", "change"), "修改")


class StatusRulesTests(unittest.TestCase):
    def test_backup_state_warns_after_26_hours(self):
        self.assertEqual(presenters.backup_state(at(3, 0), 21, NOW), ("good", "今天 03:00 · 共 21 份"))
        self.assertEqual(presenters.backup_state(None, 0, NOW)[0], "bad")
        level, text = presenters.backup_state(at(3, 0, 2), 21, NOW)
        self.assertEqual(level, "warn")
        self.assertIn("超過 1 天沒備份", text)

    def test_next_backup_is_a_day_after_the_latest(self):
        self.assertTrue(presenters.next_backup_text(at(3, 0), True, NOW).startswith("約 明天 03:00"))
        self.assertEqual(presenters.next_backup_text(at(3, 0, 2), True, NOW), "幾分鐘內自動備份")
        self.assertIn("啟動時", presenters.next_backup_text(at(3, 0), False, NOW))

    def test_phone_reach_explains_what_is_missing(self):
        self.assertEqual(presenters.phone_reach(None, False)[1], "伺服器未啟動")
        self.assertEqual(presenters.phone_reach({"installed": False}, True)[0], "bad")
        self.assertEqual(presenters.phone_reach({"installed": True, "online": False}, True)[1], "Tailscale 離線")
        self.assertEqual(presenters.phone_reach({"installed": True, "online": True, "serve_on": False}, True)[0], "warn")
        self.assertEqual(presenters.phone_reach({"installed": True, "online": True, "serve_on": True}, True),
                         ("good", "可連線", "Tailscale"))

    def test_laptop_and_database_reach(self):
        self.assertEqual(presenters.laptop_reach("100.1.2.3", True)[0], "good")
        self.assertEqual(presenters.laptop_reach("", True)[0], "warn")
        self.assertEqual(presenters.database_reach("postgresql-x64-18", "Running")[1], "正常")
        self.assertEqual(presenters.database_reach("postgresql-x64-18", "Stopped")[1], "已停止")
        self.assertEqual(presenters.database_reach("", None)[1], "沒有安裝 PostgreSQL")

    def test_attention_lists_standing_problems_then_todays_warnings(self):
        entries = [(at(9, 31), "warning", "info", "登入失敗"), (at(9, 0, 1), "error", "info", "昨天的錯誤")]
        items = presenters.attention_items(entries, "warn", "超過 1 天沒備份", "good", "可連線", 1024 ** 3, NOW)
        self.assertEqual([item[1] for item in items], ["超過 1 天沒備份", "備份磁碟只剩 1.0 GB", "登入失敗"])


class TailscaleTests(unittest.TestCase):
    STATUS = {"BackendState": "Running", "Self": {"DNSName": "dingge.tail0f1e06.ts.net.", "HostName": "dingge",
                                                  "Online": True}}
    SERVE = {"Web": {"dingge.tail0f1e06.ts.net:443": {"Handlers": {"/": {"Proxy": "https+insecure://127.0.0.1:8732"}}}}}

    def test_summary_builds_the_phone_url_only_when_serve_forwards_to_the_api(self):
        summary = tailscale_client.summarize(self.STATUS, self.SERVE)
        self.assertEqual(summary["mobile_url"], "https://dingge.tail0f1e06.ts.net/mobile/")
        self.assertTrue(summary["serve_on"] and summary["online"])
        self.assertEqual(summary["host"], "dingge")
        off = tailscale_client.summarize(self.STATUS, {})
        self.assertEqual((off["serve_on"], off["mobile_url"]), (False, ""))
        other = {"Web": {"x:443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:3000"}}}}}
        self.assertFalse(tailscale_client.forwards_to_api(other))

    def test_not_installed(self):
        self.assertFalse(tailscale_client.summarize(None, None, installed=False)["installed"])


class BackupFilesTests(unittest.TestCase):
    def test_lists_newest_first_with_labels(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            older = root / "land-customer-postgresql-auto-20261217-030000.zip"
            newer = root / "land-customer-postgresql-console-manual-20261218-090000.zip"
            for index, path in enumerate((older, newer)):
                path.write_bytes(b"x" * (index + 1))
                stamp = time.time() - (100 if path is older else 0)
                os.utime(path, (stamp, stamp))
            (root / "notes.txt").write_text("ignored")
            items = overview_client.list_backup_files(root)
        self.assertEqual([item["label"] for item in items], ["手動", "自動"])
        self.assertEqual(items[0]["bytes"], 2)
        self.assertEqual(overview_client.list_backup_files(Path(folder) / "missing"), [])

    def test_labels_and_sizes(self):
        self.assertEqual(overview_client.backup_label("land-customer-postgresql-pre-upgrade-20261218-030000.zip"),
                         "升級前")
        self.assertEqual(overview_client.format_bytes(48_200_000), "46.0 MB")
        self.assertEqual(overview_client.format_bytes(None), "—")
        self.assertIsNotNone(overview_client.disk_free_bytes(Path(tempfile.gettempdir()) / "no" / "such"))


if __name__ == "__main__":
    unittest.main()
