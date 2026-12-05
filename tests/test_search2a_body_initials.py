"""SEARCH2A: 본문·위계 초성 검색.

- 공용 사례표 ``tests/fixtures/body_initials_cases.json``의 구간 규칙이 Rust(``kfind_core::initials``)와 같다.
- 앱 설정 ``body_initials``(기본 켬): 끄면 색인 서비스 질의에 ``filters.no_initials``를 보내고, 켬(기본)이면
  보내지 않는다(옛 서비스는 모르는 거르개를 거절하므로). 통합 검색 호스트에도 같은 값을 넘긴다.
합성 자료만 쓴다.
"""
import json
import threading
import unittest
from pathlib import Path

from docfit_core.timemachine.korean_query import compact, initials
from tests import test_timemachine_kfind as _kfind

CASES = json.loads((Path(__file__).parent / "fixtures" / "body_initials_cases.json").read_text(encoding="utf-8"))


class SharedSpanCases(unittest.TestCase):
    def test_spans_match_the_rust_rule(self):
        for case in CASES["spans"]:
            with self.subTest(case=case):
                pattern = initials(case["pattern"])
                self.assertIsNotNone(pattern)
                self.assertEqual(pattern.spans(compact(case["word"])), case["spans"])
                self.assertEqual(pattern(compact(case["word"])), bool(case["spans"]))


class BodyInitialsSetting(unittest.TestCase):
    # APP1-F 가짜 색인 서비스(실제 바이트 스트림)를 그대로 쓴다. 그 시험들을 여기서 다시 돌리지 않게 상속하지 않는다.
    setUp = _kfind.KfindServiceTests.setUp
    seed = _kfind.KfindServiceTests.seed

    def queries(self):
        return [r for r in self.server.requests if r.get("command") == "query"]

    def test_on_by_default_sends_nothing_new(self):
        self.assertNotIn("body_initials", self.service._settings)
        self.seed()
        self.service.command("content_search", {"query": "예산"})
        sent = self.queries()[-1]
        self.assertNotIn("no_initials", sent["filters"])
        self.assertIs(self.service.command("settings_get", {})["settings"].get("body_initials", True), True)

    def test_turned_off_is_saved_and_sent(self):
        current = self.service.command("settings_get", {})["settings"]
        payload = {k: current[k] for k in ("roots", "time_mode", "enabled", "extensions")}
        saved = self.service.command("settings_set", dict(payload, body_initials=False))
        self.assertIs(saved["settings"]["body_initials"], False)
        self.service._settings.update(rust_content_index=False)
        self.seed()
        self.service.command("content_search", {"query": "예산"})
        self.assertIs(self.queries()[-1]["filters"]["no_initials"], True)
        # 다른 설정을 저장해도(값을 보내지 않음) 끈 상태가 남는다.
        again = self.service.command("settings_set", payload)
        self.assertIs(again["settings"]["body_initials"], False)
        # 다시 켜면 키를 두지 않는다(기본).
        on = self.service.command("settings_set", dict(payload, body_initials=True))
        self.assertNotIn("body_initials", on["settings"])
        self.assertIs(self.service.command("settings_set", dict(payload, body_initials="no"))["ok"], False)

    def test_settings_file_keeps_only_the_off_value(self):
        parse = type(self.service)._parse_settings
        off, ok = parse(json.dumps({"roots": [], "body_initials": False}))
        self.assertIs(off["body_initials"], False)
        on, _ = parse(json.dumps({"roots": []}))
        self.assertNotIn("body_initials", on)
        bad, ok = parse(json.dumps({"roots": [], "body_initials": "x"}))
        self.assertNotIn("body_initials", bad)
        self.assertFalse(ok)

    def test_unified_host_gets_the_setting(self):
        sent = []
        self.service.unified_host.start = lambda request: sent.append(request) or 1
        self.service._unified_available = lambda: True
        self.service.command("unified_start", {"query": "ㅂㄱㅅ"})
        self.assertIs(sent[-1]["body_initials"], True)
        self.service._settings["body_initials"] = False
        self.service.command("unified_start", {"query": "ㅂㄱㅅ"})
        self.assertIs(sent[-1]["body_initials"], False)

if __name__ == "__main__":
    unittest.main()
