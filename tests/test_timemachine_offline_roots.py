"""SETFIX1: 열 수 없는 조사 폴더 때문에 설정·색인이 사라지지 않는지. 임시 폴더의 합성 자료만 쓴다.

'연결 끊김'은 폴더 이름을 바꿔 흉내 낸다(그 경로를 열 수 없게 된다).
"""
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from docfit_app.timemachine_service import TimemachineService
from docfit_core.timemachine import content_search, scan
from docfit_core.timemachine.rules import Rules
from docfit_core.timemachine.store import Store

EVER = (0, 2 ** 33)


class FakeAgent:
    def __init__(self):
        self.calls = []

    def running(self):
        return False

    def status_file(self):
        return None

    def request(self, command, **payload):
        self.calls.append((command, payload))
        return {"ok": True}


class FakeExtra:
    def configure(self, paths):
        self.paths = list(paths)

    def status(self):
        return []

    def search(self, words, **kwargs):
        return [], False

    def find(self, path):
        return None

    def close(self):
        pass


def junction(target, link):
    import _winapi
    _winapi.CreateJunction(str(target), str(link))


class Base(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.local, self.usb = self.base / "고정 폴더", self.base / "이동식"
        self.local.mkdir()
        (self.usb / "하위").mkdir(parents=True)
        (self.local / "고정 문서.txt").write_text("고정본문", encoding="utf-8")
        (self.usb / "이동 문서.txt").write_text("이동본문", encoding="utf-8")
        (self.usb / "하위" / "깊은 문서.txt").write_text("깊은본문", encoding="utf-8")
        self.settings_root = self.base / "설정"
        self.settings_path = self.settings_root / "timemachine.json"
        self.opened, self.services = [], []
        self.addCleanup(lambda: [s.close() for s in self.services])
        env = patch.dict(os.environ, {"DOCFIT_RUST_TIMEMACHINE_SCAN": "0"})
        env.start()
        self.addCleanup(env.stop)

    def make(self, **kwargs):
        options = dict(db_path=self.base / "timeline.db", agent=FakeAgent(), opener=self.opened.append,
                       revealer=self.opened.append, scanner=lambda *a, **k: scan.ScanResult(),
                       thumb_dir=self.base / "thumbs", extra_folders=FakeExtra(), search_engine_provider=lambda: "legacy")
        options.update(kwargs)
        service = TimemachineService(self.settings_root, **options)
        self.services.append(service)
        return service

    def configure(self, service, roots=None, **extra):
        payload = {"roots": [str(p) for p in (roots or [self.local, self.usb])], "time_mode": "mtime",
                   "enabled": True, "extensions": ["txt", "pdf"], "idle_seconds": 600, "idle_indexing": False,
                   "rust_content_index": False, **extra}
        result = service.command("settings_set", payload)
        self.assertTrue(result["ok"], result)
        self.wait_idle(service)
        return result["settings"]

    def wait_idle(self, service):
        deadline = time.monotonic() + 10
        while True:
            threads = (service._scan_thread, service._content_thread)
            if not any(t and t.is_alive() for t in threads):
                return
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.01)

    def disconnect(self, folder):
        gone = folder.with_name(folder.name + " (분리)")
        folder.rename(gone)
        return gone

    def stored(self):
        return json.loads(self.settings_path.read_text(encoding="utf-8"))

    def index_all(self, service):
        for path in (self.local / "고정 문서.txt", self.usb / "이동 문서.txt", self.usb / "하위" / "깊은 문서.txt"):
            self.assertTrue(service.content_index.index_file(path)["indexed"])
        scan.scan_roots(service.store, [str(self.local), str(self.usb)], Rules(extensions=["txt", "pdf"]))

    def names(self, service):
        return sorted(row["name"] for row in service.store.range(*EVER))


class SettingsSurviveTests(Base):
    def test_offline_root_keeps_every_setting(self):
        first = self.make()
        self.configure(first, extra_name_folders=[str(self.local)])
        first.close()
        before = self.stored()
        self.disconnect(self.usb)
        service = self.make()
        loaded = service.command("settings_get")["settings"]
        for key in ("roots", "time_mode", "enabled", "extensions", "idle_seconds", "idle_indexing",
                    "rust_content_index", "extra_name_folders"):
            self.assertEqual(loaded[key], before[key], key)
        self.assertEqual(service.command("status")["offline_roots"], [str(self.usb)])
        self.assertEqual(loaded["offline_roots"], [str(self.usb)])

    def test_saving_while_offline_keeps_the_root_and_still_rejects_new_missing_ones(self):
        self.configure(self.make())
        self.services[0].close()
        self.disconnect(self.usb)
        service = self.make()
        settings = service.command("settings_get")["settings"]
        saved = service.command("settings_set", dict(settings, idle_seconds=300))
        self.assertTrue(saved["ok"], saved)
        self.assertEqual(saved["settings"]["offline_roots"], [str(self.usb)])
        self.assertNotIn("offline_roots", self.stored())  # 화면 표시용이며 저장하지 않는다
        self.assertEqual(self.stored()["roots"], [str(self.local), str(self.usb)])
        self.assertEqual(self.stored()["extensions"], ["txt", "pdf"])
        self.assertTrue(service.command("unified_view_set", {"enabled": True})["ok"])
        self.assertEqual(self.stored()["roots"], [str(self.local), str(self.usb)])
        rejected = service.command("settings_set", dict(settings, roots=settings["roots"] + [str(self.base / "없음")]))
        self.assertEqual(rejected["code"], "INVALID_INPUT")

    def test_status_reports_no_offline_key_when_all_roots_open(self):
        service = self.make()
        self.configure(service)
        self.assertNotIn("offline_roots", service.command("status"))
        self.disconnect(self.usb)
        self.assertEqual(service.command("status")["offline_roots"], [str(self.usb)])

    def test_unresponsive_root_does_not_stall_every_status_call(self):
        service = self.make()
        self.configure(service)
        release = threading.Event()
        self.addCleanup(release.set)
        real = TimemachineService._root_state

        def hang(path):
            if path == str(self.usb):
                release.wait(10)
            return real(path)

        with patch.object(service, "_root_state", side_effect=hang),                 patch("docfit_app.timemachine_service.ROOT_PROBE_SECONDS", 0.5):
            self.assertEqual(service.command("status")["offline_roots"], [str(self.usb)])
            started = time.monotonic()
            self.assertEqual(service.command("status")["offline_roots"], [str(self.usb)])
            self.assertLess(time.monotonic() - started, 0.4)
            release.set()

    def test_one_bad_value_does_not_reset_the_others_and_original_is_preserved(self):
        self.configure(self.make())
        self.services[0].close()
        damaged = dict(self.stored(), time_mode="???", extensions=["txt", "zzz"])
        original = json.dumps(damaged, ensure_ascii=False)
        self.settings_path.write_text(original, encoding="utf-8")
        service = self.make()
        loaded = service.command("settings_get")["settings"]
        self.assertEqual(loaded["roots"], [str(self.local), str(self.usb)])
        self.assertEqual((loaded["time_mode"], loaded["extensions"], loaded["idle_seconds"]), ("max", ["txt"], 600))
        self.assertTrue(service.command("settings_set", loaded)["ok"])
        copies = list(self.settings_root.glob("timemachine.json.broken-*"))
        self.assertEqual([c.read_text(encoding="utf-8") for c in copies], [original])

    def test_unreadable_json_is_copied_before_overwrite(self):
        self.settings_root.mkdir()
        original = b'{"roots": ["C:\\\\x"], "enabled": tr'
        self.settings_path.write_bytes(original)
        service = self.make()
        self.assertEqual(self.settings_path.read_bytes(), original)  # 읽기만으로는 건드리지 않는다
        self.configure(service)
        self.configure(service, idle_seconds=300)  # 정상 파일이 된 뒤에는 더 만들지 않는다
        copies = list(self.settings_root.glob("timemachine.json.broken-*"))
        self.assertEqual([c.read_bytes() for c in copies], [original])

    def test_save_is_refused_when_the_original_cannot_be_preserved(self):
        self.settings_root.mkdir()
        self.settings_path.write_bytes(b"{broken")
        service = self.make()
        with patch("docfit_app.timemachine_service.shutil.copyfileobj", side_effect=OSError("disk full")):
            with self.assertLogs("docfit_app.timemachine_service", level="ERROR"):
                result = service.command("settings_set", {"roots": [str(self.local)], "time_mode": "max", "enabled": False})
        self.assertFalse(result["ok"])
        self.assertEqual(self.settings_path.read_bytes(), b"{broken")


class IndexSurvivesTests(Base):
    def test_scan_of_missing_root_deletes_nothing(self):
        store = Store(self.base / "t.db")
        self.addCleanup(store.close)
        scan.scan_roots(store, [str(self.usb)], Rules())
        self.disconnect(self.usb)
        result = scan.scan_roots(store, [str(self.usb)], Rules())
        self.assertEqual(result.removed, 0)
        self.assertEqual(len(store.range(*EVER)), 2)
        self.assertEqual(len(result.errors), 1)

    def test_root_lost_in_the_middle_of_a_scan_deletes_nothing(self):
        store = Store(self.base / "t.db")
        self.addCleanup(store.close)
        scan.scan_roots(store, [str(self.usb)], Rules())
        calls = []

        def unplug_after_first_folder():
            calls.append(1)
            if len(calls) == 2:  # 뿌리를 훑은 뒤, 하위 폴더를 훑기 전
                self.disconnect(self.usb)
            return False

        result = scan.scan_root(store, str(self.usb), Rules(), cancel=unplug_after_first_folder)
        self.assertEqual(result.removed, 0)
        self.assertEqual(len(store.range(*EVER)), 2)

    def test_files_deleted_from_a_connected_root_are_still_cleaned(self):
        store = Store(self.base / "t.db")
        self.addCleanup(store.close)
        scan.scan_roots(store, [str(self.usb)], Rules())
        (self.usb / "이동 문서.txt").unlink()
        self.assertEqual(scan.scan_roots(store, [str(self.usb)], Rules()).removed, 1)

    def test_scan_save_and_content_refresh_keep_offline_entries(self):
        service = self.make(scanner=scan.scan_roots)
        self.configure(service)
        self.index_all(service)
        self.disconnect(self.usb)
        before = self.names(service)
        self.configure(service, idle_seconds=300)
        self.assertTrue(service.command("scan")["ok"])
        self.wait_idle(service)
        service.command("content_index_start")
        self.wait_idle(service)
        self.assertEqual(self.names(service), before)
        self.assertEqual(len(service.content_index.indexed_paths()), 3)

    def test_removing_the_offline_root_by_the_user_still_drops_it(self):
        service = self.make(scanner=scan.scan_roots)
        self.configure(service)
        self.index_all(service)
        self.disconnect(self.usb)
        self.configure(service, roots=[self.local])
        self.assertEqual(self.names(service), ["고정 문서.txt"])

    def test_root_lost_after_the_content_walk_keeps_entries(self):
        service = self.make()
        self.configure(service)
        self.index_all(service)
        exists = os.path.exists

        def unplug(path):  # 정리 단계에서 파일 확인 직전에 드라이브가 빠진다
            if str(path).startswith(str(self.usb)) and os.path.isdir(self.usb):
                self.disconnect(self.usb)
            return exists(path)

        # 훑기에서는 못 본 것으로 남기고(목록 비움), 정리 단계만 확인한다.
        with patch("docfit_app.timemachine_service.os.walk", return_value=iter(())), \
                patch("docfit_app.timemachine_service.os.path.exists", side_effect=unplug):
            service.command("content_index_start")
            self.wait_idle(service)
        self.assertEqual(len(service.content_index.indexed_paths()), 3)

    def test_read_failure_from_a_vanished_file_keeps_the_indexed_text(self):
        service = self.make()
        self.configure(service)
        self.index_all(service)
        path = self.usb / "이동 문서.txt"
        path.write_text("이동본문 바뀜", encoding="utf-8")

        def unplug(*args):
            self.disconnect(self.usb)
            raise OSError("device removed")

        with patch.object(content_search, "extract_paragraphs", side_effect=unplug):
            self.assertTrue(service.content_index.index_file(path)["error"])
        self.assertEqual(len(service.content_index.indexed_paths()), 3)
        self.assertTrue(service.content_index.index_file(path)["error"])  # 이미 사라진 파일도 예외 없이
        self.assertEqual(len(service.content_index.indexed_paths()), 3)

    def test_opening_or_sending_an_offline_item_does_not_hide_it(self):
        service = self.make(feature_api=lambda *a: None)
        self.configure(service)
        self.index_all(service)
        row = next(r for r in service.store.range(*EVER) if r["name"] == "이동 문서.txt")
        self.disconnect(self.usb)
        for action in ("open", "reveal"):
            self.assertEqual(service.command(action, {"id": row["id"]})["code"], "TM_OFFLINE")
        self.assertEqual(service.command("send_to_feature", {"feature": "rename_batch", "ids": [row["id"]]})["code"],
                         "TM_OFFLINE")
        self.assertIn("이동 문서.txt", self.names(service))
        self.assertEqual(self.opened, [])


@unittest.skipUnless(os.name == "nt", "정션은 Windows 전용")
class LinkRootStaysBlockedTests(Base):
    def replace_with_junction(self):
        outside = self.base / "밖"
        outside.mkdir()
        (outside / "비밀 문서.txt").write_text("비밀본문", encoding="utf-8")
        gone = self.disconnect(self.usb)
        junction(outside, self.usb)
        self.addCleanup(lambda: os.path.lexists(self.usb) and os.rmdir(self.usb))
        return gone

    def test_root_turned_into_a_junction_is_kept_but_never_followed(self):
        first = self.make()
        self.configure(first)
        self.index_all(first)
        first.close()
        self.replace_with_junction()
        scanned = []

        def scanner(store, roots, rules, **kwargs):
            scanned.extend(roots)
            return scan.scan_roots(store, roots, rules, **kwargs)

        service = self.make(scanner=scanner)
        self.assertEqual(service.command("settings_get")["settings"]["roots"], [str(self.local), str(self.usb)])
        self.assertEqual(service.command("status")["offline_roots"], [str(self.usb)])
        secret = str(self.usb / "비밀 문서.txt")
        for action, payload in (("open", {"path": secret}), ("reveal", {"path": secret}),
                                ("content_index", {"path": secret}), ("related_search", {"path": secret})):
            self.assertFalse(service.command(action, payload)["ok"], action)
        self.assertTrue(service.command("scan")["ok"])
        self.wait_idle(service)
        service.command("content_index_start")
        self.wait_idle(service)
        self.assertEqual(scanned, [str(self.local)])
        self.assertNotIn("비밀 문서.txt", self.names(service))
        self.assertEqual(len(service.content_index.indexed_paths()), 3)
        self.assertEqual(self.opened, [])

    def test_junction_created_while_running_is_rejected_on_open(self):
        service = self.make()
        self.configure(service)
        self.replace_with_junction()
        result = service.command("open", {"path": str(self.usb / "비밀 문서.txt")})
        self.assertEqual(result["code"], "TM_NOT_AVAILABLE")
        self.assertEqual(self.opened, [])

    def test_when_every_root_is_blocked_searches_do_not_widen_to_the_whole_index(self):
        first = self.make()
        self.configure(first, roots=[self.usb])
        self.index_all(first)  # 조사 폴더 밖(고정 폴더)의 색인 행도 들어 있다
        first.close()
        self.replace_with_junction()
        service = self.make()
        for action, payload in (("content_search", {"query": "고정본문"}), ("file_search", {"query": "고정"}),
                                ("content_errors", {})):
            result = service.command(action, payload)
            self.assertEqual(result.get("items"), [], (action, result))
        self.assertEqual(service.command("range", {"start": EVER[0], "end": EVER[1]})["items"], [])


if __name__ == "__main__":
    unittest.main()
