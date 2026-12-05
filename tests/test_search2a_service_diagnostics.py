"""SEARCH2A: 설정 > 전체 드라이브 색인의 진단 줄(설치된 서비스 판·검색 기능). 서비스·파이프는 가짜만 쓴다."""
import threading
import unittest
from unittest import mock

from docfit_app.index_service import FEATURE_LABELS, IndexServiceController, describe_service

NEW = {"version": "0.1.0", "format": 4, "fold_rule": 1, "sentence_rule": 1, "meta_rule": 2,
       "features": ["names_snapshot", "names_suggest", "names_path_match", "body_initials", "names_alt_scan"]}


class DescribeService(unittest.TestCase):
    def test_new_service_has_every_feature(self):
        d = describe_service(NEW)
        self.assertEqual(d["missing"], [])
        self.assertEqual(d["version"], "0.1.0")
        self.assertIn("검색 기능 5/5", d["line"])
        self.assertIn("본문·위계 초성 찾기", d["line"])

    def test_missing_features_are_named_with_the_fix(self):
        d = describe_service(dict(NEW, features=["names_snapshot", "names_suggest", "names_path_match"]))
        self.assertEqual(d["missing"], ["body_initials", "names_alt_scan"])
        self.assertIn("없는 기능: 본문·위계 초성 찾기, 약어 빠른 찾기", d["line"])
        self.assertIn("다시 설치", d["line"])

    def test_old_service_without_feature_list(self):
        old = {k: v for k, v in NEW.items() if k != "features"}
        d = describe_service(old)
        self.assertEqual(d["missing"], list(FEATURE_LABELS))
        self.assertIn("예전 판", d["line"])

    def test_format_mismatch_and_no_connection(self):
        self.assertIn("색인 형식이 앱과 달라요", describe_service(dict(NEW, format=3))["line"])
        d = describe_service(None, "꺼져 있음")
        self.assertIn("연결하지 않았어요", d["line"])
        self.assertEqual(d["features"], [])


class ControllerDiagnostics(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict("os.environ", {"DOCFIT_FORBID_REAL_DATA": "1"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def controller(self, state, read):
        return IndexServiceController(query_state=lambda: state, install=lambda: (True, ""),
                                      uninstall=lambda: (True, ""), pipe_alive=lambda: state == "RUNNING",
                                      read_status=read)

    def test_running_service_is_asked_once_for_status(self):
        calls = []
        c = self.controller("RUNNING", lambda: calls.append(1) or NEW)
        status = c.command("status")
        self.assertEqual(status["diagnostics"]["missing"], [])
        self.assertEqual(calls, [1])

    def test_stopped_service_is_not_asked_and_errors_do_not_break_status(self):
        c = self.controller("STOPPED", lambda: self.fail("파이프가 없으면 묻지 않는다"))
        self.assertIn("꺼져 있음", c.command("status")["diagnostics"]["line"])

        def boom():
            raise TimeoutError()
        status = self.controller("RUNNING", boom).command("status")
        self.assertTrue(status["ok"])
        self.assertIn("TimeoutError", status["diagnostics"]["line"])


if __name__ == "__main__":
    unittest.main()
