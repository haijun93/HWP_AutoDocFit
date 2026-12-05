"""BENCHEV3 검색 성능 비교(설정 켜고 끄기·실행·취소·정리·가리기) 시험.

Everything·kfind 를 띄우지 않는다: 측정 도구의 모의 엔진과 작은 합성 말뭉치만 쓴다.
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from docfit_app.api_contract import ServiceError  # noqa: E402
from docfit_app import search_compare_service as scs  # noqa: E402

bench = scs.load_bench()


class Spy:
    """호출되면 기록하는 대역(설정 끔일 때 아무것도 호출되지 않는지 본다)."""

    def __init__(self, value=None):
        self.calls = 0
        self.value = value

    def __call__(self, *a, **k):
        self.calls += 1
        return self.value


def small_config(scope="quick"):
    if scope == "quick":
        return bench.Config(scales=[1000], rounds=1, repeats=1, realtime_files=1, idle_s=0.0, mode="mock")
    return bench.Config(scales=[0], rounds=1, repeats=1, realtime_files=1, idle_s=0.0, mode="real")


def fake_engines(with_everything=True, delay_ms=0.0):
    def factory(work, kexe, eexe):
        es = [bench.FakeEngine("kfind", "모의 몽땅검색", "folded", delay_ms=delay_ms)]
        if with_everything:
            es.append(bench.FakeEngine("everything", "모의 Everything", "literal", delay_ms=delay_ms))
        else:
            e = bench.FakeEngine("everything", "Everything", "literal")
            e.available, e.reason = False, "Everything.exe 를 찾지 못함"
            es.append(e)
        return es
    return factory


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.enabled = True
        self.threads = Spy()

    def tearDown(self):
        self.tmp.cleanup()

    def make(self, **kw):
        opts = dict(work_base=self.base / "work", bench_loader=lambda: bench,
                    everything_finder=Spy(Path("C:/fake/Everything.exe")), kfind_finder=Spy(Path("C:/fake/kfind.exe")),
                    busy=lambda: False, engine_factory=fake_engines(), configs={"quick": small_config("quick"),
                                                                             "folder": small_config("folder")},
                    dialog=Spy(None), register_atexit=False, poll_s=0.01)
        opts.update(kw)
        return scs.SearchCompareService(lambda: self.enabled, **opts)

    def wait(self, svc, timeout=120):
        t0 = time.time()
        while time.time() - t0 < timeout:
            st = svc.state()
            if st.get("enabled") is False or not st["running"] and st["state"] != "idle":
                return st
            time.sleep(0.05)
        self.fail("시간 초과")


class SettingTest(unittest.TestCase):
    def test_default_off_and_label_group(self):
        from docfit_app.settings_schema import DEFAULTS
        from docfit_app.configuration_service import fields, LABELS
        self.assertIs(DEFAULTS[scs.SETTING_KEY], False)
        field = {f["key"]: f for f in fields()}[scs.SETTING_KEY]
        self.assertEqual(field["type"], "boolean")
        self.assertEqual(field["group"], "몽땅검색")
        self.assertIn("검색 성능 비교", LABELS[scs.SETTING_KEY])

    def test_old_settings_file_without_key_reads_off_and_save_roundtrip(self):
        from docfit_app.configuration_service import ConfigurationService

        class Store:
            def __init__(self, data):
                self.data = data

            def read(self):
                return json.loads(json.dumps(self.data))

            def update(self, fn):
                d = self.read()
                fn(d)
                self.data = d

        store = Store({"theme_mode": "dark", "developer_mode": False})  # 옛 설정 파일(키 없음)
        svc = ConfigurationService(store)
        snap = svc.snapshot()
        self.assertIs(snap["values"][scs.SETTING_KEY], False)
        snap = svc.save({scs.SETTING_KEY: True}, snap["revision"])
        self.assertIs(store.data[scs.SETTING_KEY], True)
        self.assertEqual(store.data["theme_mode"], "dark")
        svc.save({scs.SETTING_KEY: False}, snap["revision"])
        self.assertIs(store.data[scs.SETTING_KEY], False)

    def test_golden_defaults_file_has_key(self):
        golden = json.loads((ROOT / "docs" / "settings_defaults.json").read_text(encoding="utf-8"))
        self.assertIs(golden[scs.SETTING_KEY], False)


class OffTest(Base):
    def test_off_runs_nothing(self):
        self.enabled = False
        ev, kf, dlg, loader, busy = Spy(Path("x")), Spy(Path("y")), Spy("C:/x"), Spy(bench), Spy(False)
        factory_calls = Spy()
        thread_factory = Spy()
        svc = self.make(everything_finder=ev, kfind_finder=kf, dialog=dlg, bench_loader=loader, busy=busy,
                        engine_factory=factory_calls, thread_factory=thread_factory)
        self.assertEqual(svc.state(), {"enabled": False})
        for action, payload in (("detect", {}), ("start", {"scope": "quick"}), ("pick_folder", {}),
                                ("save", {"format": "json", "path": str(self.base / "a.json")}),
                                ("start", {"scope": "folder", "folder": str(self.base), "confirmed": True})):
            with self.assertRaises(ServiceError) as cm:
                svc.execute(action, payload)
            self.assertEqual(cm.exception.code, "FEATURE_OFF")
        self.assertEqual(svc.execute("cancel"), {"cancelled": False})
        for spy in (ev, kf, dlg, loader, busy, factory_calls, thread_factory):
            self.assertEqual(spy.calls, 0)
        self.assertFalse((self.base / "work").exists())
        self.assertFalse((self.base / "a.json").exists())

    def test_bridge_does_not_create_service_while_off(self):
        src =(ROOT / "desktop_web_ui.py").read_text(encoding="utf-8")
        body = src[src.index("def search_compare("):]
        body = body[:body.index("\n    def ", 10)]
        # 설정이 꺼져 있으면 서비스(도구 가져오기 포함)를 만들지 않고 바로 답한다.
        self.assertLess(body.index("search_compare_everything"), body.index("SearchCompareService("))


class RunTest(Base):
    def test_quick_compare_completes_with_rows_summary_and_cleanup(self):
        svc = self.make()
        det = svc.execute("detect")
        self.assertTrue(det["kfind"] and det["everything"])
        self.assertEqual(svc.execute("start", {"scope": "quick"})["started"], True)
        st = self.wait(svc)
        self.assertEqual(st["state"], "done", st)
        p = st["progress"]
        self.assertGreater(p["total"], 0)
        self.assertEqual(p["done"], p["total"])
        view = st["view"]
        self.assertTrue(view["rows"])
        self.assertIn("몽땅검색", view["summary"])
        self.assertIn("Everything", view["summary"])
        self.assertIsNotNone(view["kfind_ms"])
        self.assertIn("kfind", view["memory"])
        # 작업 폴더(말뭉치·엔진 색인)는 남지 않는다.
        self.assertEqual(list((self.base / "work").iterdir()), [])

    def test_everything_missing_measures_kfind_only_without_install_advice(self):
        svc = self.make(everything_finder=Spy(None), engine_factory=fake_engines(with_everything=False))
        det = svc.execute("detect")
        self.assertFalse(det["everything"])
        self.assertIn("몽땅검색만", det["message"])
        svc.execute("start", {"scope": "quick"})
        st = self.wait(svc)
        self.assertEqual(st["state"], "done", st)
        self.assertIn("몽땅검색만 측정", st["view"]["summary"])
        for text in (det["message"], st["view"]["summary"]):
            self.assertNotIn("설치", text)
            self.assertNotIn("http", text)

    def test_cancel_stops_and_cleans(self):
        svc = self.make(engine_factory=fake_engines(delay_ms=30))
        svc.execute("start", {"scope": "quick"})
        t0 = time.time()
        while svc.state()["progress"]["done"] < 3 and time.time() - t0 < 60:
            time.sleep(0.02)
        self.assertTrue(svc.execute("cancel")["cancelled"])
        st = self.wait(svc)
        self.assertEqual(st["state"], "cancelled")
        self.assertNotIn("view", st)
        self.assertEqual(list((self.base / "work").iterdir()), [])
        self.assertFalse(svc._thread.is_alive())

    def test_turning_setting_off_cancels_running_compare(self):
        svc = self.make(engine_factory=fake_engines(delay_ms=30))
        svc.execute("start", {"scope": "quick"})
        time.sleep(0.3)
        self.enabled = False
        self.assertEqual(svc.state(), {"enabled": False})
        svc._thread.join(30)
        self.assertFalse(svc._thread.is_alive())
        self.assertEqual(svc._state, "cancelled")
        self.assertEqual(list((self.base / "work").iterdir()), [])

    def test_repeated_on_off_leaves_no_threads_or_files(self):
        before = threading.active_count()
        for _ in range(3):
            self.enabled = True
            svc = self.make(engine_factory=fake_engines(delay_ms=5))
            svc.execute("start", {"scope": "quick"})
            time.sleep(0.1)
            self.enabled = False
            svc.state()
            svc._thread.join(30)
        self.assertLessEqual(threading.active_count(), before)
        self.assertEqual(list((self.base / "work").iterdir()), [])

    def test_shutdown_cancels_and_cleans(self):
        svc = self.make(engine_factory=fake_engines(delay_ms=30))
        svc.execute("start", {"scope": "quick"})
        time.sleep(0.2)
        svc.shutdown()
        self.assertFalse(svc._thread.is_alive())
        self.assertEqual(list((self.base / "work").iterdir()), [])

    def test_yields_while_user_searches(self):
        busy = {"on": True}
        svc = self.make(busy=lambda: busy["on"])
        svc.execute("start", {"scope": "quick"})
        t0 = time.time()
        while svc.state()["state"] != "paused" and time.time() - t0 < 30:
            time.sleep(0.02)
        st = svc.state()
        self.assertEqual(st["state"], "paused")
        self.assertIn("검색 창", st["state_text"])
        done = st["progress"]["done"]
        time.sleep(0.3)
        self.assertEqual(svc.state()["progress"]["done"], done)  # 멈춘 동안 질의 없음
        busy["on"] = False
        st = self.wait(svc)
        self.assertEqual(st["state"], "done")

    def test_stale_work_folders_from_a_killed_app_are_removed_next_time(self):
        base = self.base / "tmp"
        old = base / (scs.WORK_PREFIX + "old")
        fresh = base / (scs.WORK_PREFIX + "fresh")
        other = base / "남의폴더"
        for d in (old, fresh, other):
            (d / "x").mkdir(parents=True)
        os.utime(old, (time.time() - 7200, time.time() - 7200))
        os.utime(other, (time.time() - 7200, time.time() - 7200))
        self.assertEqual(scs.remove_stale_work(base), 1)
        self.assertFalse(old.exists())
        self.assertTrue(fresh.exists() and other.exists())

    def test_in_app_search_note_pauses_briefly(self):
        now = {"t": 100.0}
        svc = self.make(clock=lambda: now["t"])
        svc.note_user_search()
        self.assertTrue(svc._user_busy())
        now["t"] += scs.USER_SEARCH_QUIET_S + 0.1
        self.assertFalse(svc._user_busy())


class FolderTest(Base):
    def setUp(self):
        super().setUp()
        self.folder = self.base / "합성폴더"
        (self.folder / "가람시").mkdir(parents=True)
        for i in range(30):
            (self.folder / "가람시" / f"합성메모가나 {i}.txt").write_text("합성", encoding="utf-8")
        (self.folder / "2026 회의록.hwpx").write_text("합성", encoding="utf-8")

    def test_folder_requires_confirmation_and_valid_folder(self):
        svc = self.make()
        with self.assertRaises(ServiceError) as cm:
            svc.execute("start", {"scope": "folder", "folder": str(self.folder)})
        self.assertEqual(cm.exception.code, "CONFIRM_REQUIRED")
        self.assertIn("색인", str(cm.exception))
        for bad in ("", "relative", str(self.base / "없음")):
            with self.assertRaises(ServiceError):
                svc.execute("start", {"scope": "folder", "folder": bad, "confirmed": True})
        self.assertIsNone(svc._thread)

    def test_folder_compare_masks_paths_by_default(self):
        svc = self.make()
        svc.execute("start", {"scope": "folder", "folder": str(self.folder), "confirmed": True})
        st = self.wait(svc)
        self.assertEqual(st["state"], "done", st)
        hidden = json.dumps(svc.state(), ensure_ascii=False)
        self.assertNotIn(str(self.folder), hidden)
        self.assertNotIn("합성폴더", hidden)
        self.assertNotIn("합성메모가나", hidden)
        shown = svc.state({"show_paths": True})
        self.assertEqual(shown["view"]["folder"], str(self.folder))
        self.assertIn(str(self.folder), shown["view"]["where"])
        # 사용자 폴더에는 아무것도 새로 생기지 않는다(실시간성 시험 파일은 작업 폴더 안).
        self.assertEqual(sorted(p.name for p in self.folder.rglob("*")),
                         sorted(["가람시", "2026 회의록.hwpx"] + [f"합성메모가나 {i}.txt" for i in range(30)]))

    def test_save_json_and_md_hidden_then_shown(self):
        svc = self.make()
        svc.execute("start", {"scope": "folder", "folder": str(self.folder), "confirmed": True})
        self.assertEqual(self.wait(svc)["state"], "done")
        out = self.base / "out"
        out.mkdir()
        r = svc.execute("save", {"format": "json", "path": str(out / "결과.json")})
        self.assertTrue(r["saved"] and r["paths_hidden"])
        text = (out / "결과.json").read_text(encoding="utf-8")
        self.assertNotIn(str(self.folder), text)
        self.assertNotIn("합성메모가나", text)
        saved = json.loads(text)
        self.assertTrue(saved["paths_hidden"])
        for data in saved["scales"].values():
            for c in data["consistency"].values():
                self.assertNotIn("samples", c)
        r = svc.execute("save", {"format": "md", "path": str(out / "결과")})
        md = Path(r["path"]).read_text(encoding="utf-8")
        self.assertTrue(r["path"].endswith(".md"))
        self.assertIn("가렸습니다", md)
        self.assertNotIn(str(self.folder), md)
        svc.execute("save", {"format": "json", "path": str(out / "보임.json"), "show_paths": True})
        self.assertIn(str(self.folder).replace("\\", "\\\\"), (out / "보임.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["결과.json", "결과.md", "보임.json"])

    def test_save_without_result_and_dialog_cancel(self):
        svc = self.make(dialog=Spy(None))
        with self.assertRaises(ServiceError) as cm:
            svc.execute("save", {"format": "json"})
        self.assertEqual(cm.exception.code, "NO_RESULT")
        self.assertEqual(svc.execute("pick_folder"), {"folder": None})


class ScreenTest(unittest.TestCase):
    def test_compare_screen_number_17_opens_dedicated_window(self):
        from docfit_app import screen_mode
        self.assertEqual(screen_mode.parse(["--screen", "17"]), 17)
        self.assertEqual(screen_mode.window_title(17), "검색 성능 비교 — DocFit")
        self.assertNotIn(17, screen_mode.SCREENS)  # 사이드바 메뉴(탭)는 아니다
        with self.assertRaises(ValueError):
            screen_mode.parse(["--screen", "18"])


class BenchHookTest(unittest.TestCase):
    def test_bench_children_get_flags_and_hook(self):
        src = (ROOT / "bench" / "search_vs_everything.py").read_text(encoding="utf-8")
        self.assertIn("CHILD_CREATIONFLAGS = 0", src)
        self.assertIn("ON_CHILD_START = None", src)
        self.assertEqual(src.count("creationflags=CHILD_CREATIONFLAGS"), 2)
        self.assertEqual(src.count("_child_started(self.proc)"), 2)

    def test_everything_candidates_only_check_files(self):
        env = {"ProgramFiles": r"C:\PF", "ProgramFiles(x86)": r"C:\PF86", "LOCALAPPDATA": r"C:\L"}
        seen = []
        found = scs.find_everything(is_file=lambda p: seen.append(p) or p == Path(r"C:\PF86\Everything\Everything.exe"),
                                    environ=env)
        self.assertEqual(found, Path(r"C:\PF86\Everything\Everything.exe"))
        self.assertEqual(seen[0], Path(r"C:\PF\Everything\Everything.exe"))

    def test_installed_app_packages_the_bench_files(self):
        spec = (ROOT / "HWP_AutoDocFit.spec").read_text(encoding="utf-8")
        for rel in ("bench/search_vs_everything.py", "bench/everything_ipc.py", "bench/benchev2/queries.json",
                    "bench/searchq1/queries.tsv", "scripts/searchq1_corpus.py"):
            self.assertIn(f"'{rel}'", spec)
            self.assertTrue((ROOT / rel).is_file(), rel)

    def test_service_source_has_no_network_or_user_everything_control(self):
        src = (ROOT / "docfit_app" / "search_compare_service.py").read_text(encoding="utf-8")
        for bad in ("urllib", "socket", "requests", "http.client", "-exit", "taskkill", "process_iter"):
            self.assertNotIn(bad, src)


if __name__ == "__main__":
    unittest.main()
