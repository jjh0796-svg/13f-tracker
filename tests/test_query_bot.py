# -*- coding: utf-8 -*-
"""대화봇(query_bot) — 통합 비서 명령 연결, 스크랩방 글·반응 수 기록(2026-11-16)."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import query_bot as Q   # noqa: E402


class Commands(unittest.TestCase):
    def test_assistant_commands_route_with_korean_and_menu_names(self):
        with mock.patch.object(Q, "assistant", side_effect=lambda sub, args: (f"{sub}:{' '.join(args)}", "HTML")) as fake:
            self.assertEqual(Q.handle("/오늘"), ("today:", "HTML"))
            self.assertEqual(Q.handle("/today@marketdata_0796_bot"), ("today:", "HTML"))
            self.assertEqual(Q.handle("/보유"), ("my:", "HTML"))
            self.assertEqual(Q.handle("/종목 삼성 전자"), ("stock:삼성 전자", "HTML"))
            self.assertEqual(Q.handle("/stock 0013Y0"), ("stock:0013Y0", "HTML"))
            self.assertEqual(Q.handle("/일정"), ("cal:", "HTML"))
            self.assertEqual(fake.call_count, 6)
        self.assertIn("형식: /종목", Q.handle("/종목"))

    def test_old_commands_still_work(self):
        self.assertIn("/오늘", Q.handle("/help"))
        self.assertIn("/13f", Q.handle("/도움말"))
        self.assertIsNone(Q.handle("그냥 한 말"))

    def test_html_reply_falls_back_to_plain_on_rejection(self):
        calls = []

        def post(url, json=None, timeout=None):
            calls.append(dict(json))          # 보낸 순간의 내용을 따로 적어 둔다(뒤에서 같은 사전을 고쳐 쓴다)
            return mock.Mock(status_code=400 if len(calls) == 1 else 200)

        with mock.patch.object(Q.requests, "post", side_effect=post):
            Q.send_reply("api", "1", ("<b>굵게</b> &amp; 값", "HTML"))
        self.assertEqual(calls[0]["parse_mode"], "HTML")
        self.assertNotIn("parse_mode", calls[1])
        self.assertEqual(calls[1]["text"], "굵게 & 값")


class Ledgers(unittest.TestCase):
    def test_scrap_row_keeps_source_and_links(self):
        post = {"message_id": 21001, "date": 1800000000, "chat": {"id": -1001194670353},
                "text": "TSMC 3나노 가격 인상 https://example.com/a 자세히",
                "entities": [{"type": "url", "offset": 15, "length": 21}, {"type": "text_link", "offset": 37, "length": 3, "url": "https://example.com/b"}],
                "forward_origin": {"type": "channel", "chat": {"title": "반도체 뉴스 채널", "username": "semi_news"}, "message_id": 5}}
        row = Q.scrap_row(post)
        self.assertEqual(row["source"], "반도체 뉴스 채널")
        self.assertEqual(row["urls"], ["https://example.com/b", "https://example.com/a"])
        self.assertEqual((row["id"], row["media"], row["edited"]), (21001, "", False))

    def test_only_scrap_room_is_recorded_and_reactions_are_counted(self):
        with tempfile.TemporaryDirectory() as d:
            scrap, react = Path(d) / "s.jsonl", Path(d) / "r.jsonl"
            with mock.patch.object(Q, "SCRAP_LEDGER", scrap), mock.patch.object(Q, "REACTION_LEDGER", react), \
                    mock.patch.dict(os.environ, {"SCRAP_CHAT_ID": "-1001194670353"}):
                Q.record_scrap({"message_id": 1, "date": 1, "chat": {"id": -1001194670353}, "caption": "사진 글", "photo": [{}]})
                Q.record_scrap({"message_id": 2, "date": 1, "chat": {"id": -1009999}, "text": "다른 방 글"})
                Q.record_reaction({"chat": {"id": -1003783899660}, "message_id": 41, "date": 5,
                                   "reactions": [{"type": {"type": "emoji", "emoji": "👍"}, "total_count": 2},
                                                 {"type": {"type": "emoji", "emoji": "👎"}, "total_count": 1}]})
            rows = [json.loads(x) for x in scrap.read_text(encoding="utf-8").splitlines()]
            self.assertEqual([(r["id"], r["media"]) for r in rows], [(1, "photo")])
            self.assertEqual(json.loads(react.read_text(encoding="utf-8"))["reactions"], {"👍": 2, "👎": 1})


if __name__ == "__main__":
    unittest.main()
