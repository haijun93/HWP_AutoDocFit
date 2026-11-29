"""RTBODY1: 실시간 본문·위계 색인 상주 작업. 임시 폴더·가짜 레지스트리·가짜 검색 서비스만 쓴다."""
import ctypes
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from docfit_app import realtime_control, realtime_index, realtime_lock, resident
from docfit_app.kfind_client import KfindClient
from docfit_app.realtime_control import RUN_NAME, RealtimeControl, RunRegistry
from docfit_app.timemachine_service import TimemachineService
from tests.test_kfind_client import FakeServer
from tests.test_timemachine_service import FakeAgent, stub_scanner

REPOSITORY = Path(__file__).resolve().parents[1]
OTHERS = {"HwpAutoDocFit.KAgent": '"k.exe" --delay 30', "HwpAutoDocFitSidebar": '"s.exe"'}


class FakeRegistry:
    def __init__(self, fail=False):
        self.values, self.fail = dict(OTHERS), fail

    def get(self, name):
        return self.values.get(name)

    def set(self, name, value):
        if self.fail:
            raise OSError("거부")
        self.values[name] = value

    def delete(self, name):
        self.values.pop(name, None)


class UntouchableRegistry:
    def __getattr__(self, name):
        raise AssertionError("레지스트리를 건드리면 안 됩니다")


class FastTiming(realtime_index.Timing):
    quiet = 0.2
    max_wait = 2.0
    tick = 0.05
    settings_every = 0.1
    reconcile_every = 0.5
    rewatch_every = 0.3
    retries = (0.2, 0.3, 0.5, 1.0, 2.0)
    kfind_retry = 0.3
    lock_wait = 0.3
    max_rest = 0.0


def wait_for(check, timeout=10.0):
    deadline = time.monotonic() + timeout
    while True:
        value = check()
        if value or time.monotonic() >= deadline:
            return value
        time.sleep(0.05)


def make_control(folder, registry, spawned, command=("C:\\Program Files\\x\\app.exe", "--realtime-index")):
    return RealtimeControl(folder, registry=registry, spawner=spawned.append,
                           command=lambda: list(command) if command else None)


class ControlTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name) / "realtime-index"
        self.registry, self.spawned = FakeRegistry(), []
        self.control = make_control(self.folder, self.registry, self.spawned)

    def test_enable_and_disable_touch_only_their_own_run_value(self):
        self.control.enable()
        self.assertEqual(self.registry.values[RUN_NAME], '"C:\\Program Files\\x\\app.exe" --realtime-index')
        self.assertEqual(len(self.spawned), 1)
        self.control.disable()
        self.assertEqual(self.registry.values, OTHERS)

    def test_unsupported_run_cannot_enable(self):
        control = make_control(self.folder, UntouchableRegistry(), self.spawned, command=None)
        with self.assertRaises(ValueError):
            control.enable()
        self.assertEqual(self.spawned, [])

    def test_sync_off_never_used_does_not_touch_registry(self):
        make_control(self.folder, UntouchableRegistry(), self.spawned).sync(False)

    def test_running_worker_is_not_spawned_twice_and_gets_stop_request(self):
        self.folder.mkdir()
        held = realtime_lock.try_lock(self.folder / "worker.lock")
        try:
            self.control.enable()
            self.assertEqual(self.spawned, [])
            self.control.disable()
            self.assertTrue((self.folder / "stop").exists())
        finally:
            held.__exit__(None, None, None)

    def test_registry_failure_is_reported(self):
        control = make_control(self.folder, FakeRegistry(fail=True), self.spawned)
        with self.assertRaises(ValueError):
            control.enable()
        self.assertEqual(self.spawned, [])

    def test_real_registry_is_refused_during_tests(self):
        with patch.dict(os.environ, {"DOCFIT_FORBID_REAL_DATA": "1"}), self.assertRaises(RuntimeError):
            RunRegistry().get(RUN_NAME)

    def test_development_run_is_unsupported(self):
        self.assertIsNone(realtime_control.launch_command())


class ServiceSettingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "docs").mkdir()
        self.registry, self.spawned = FakeRegistry(), []
        self.folder = self.root / "realtime-index"

    def service(self, command=("app.exe", "--realtime-index"), registry=None):
        control = make_control(self.folder, registry or self.registry, self.spawned, command)
        service = TimemachineService(self.root / "settings", db_path=self.root / "timeline.db", agent=FakeAgent(),
                                     scanner=stub_scanner, thumb_dir=self.root / "thumbs", realtime=control,
                                     kfind_client=KfindClient(opener=FakeServer().open))
        self.addCleanup(service.close)
        return service

    def save(self, service, **extra):
        return service.command("settings_set", {"roots": [str(self.root / "docs")], "time_mode": "max",
                                                "enabled": False, **extra})

    def stored(self):
        return json.loads((self.root / "settings" / "timemachine.json").read_text(encoding="utf-8"))

    def test_off_by_default_then_on_then_off(self):
        service = self.service()
        self.assertTrue(self.save(service)["ok"])
        self.assertNotIn("realtime_index", self.stored())
        self.assertEqual(service.command("realtime_status")["realtime"]["text"], "꺼짐")
        self.assertTrue(self.save(service, realtime_index=True)["ok"])
        self.assertIs(self.stored()["realtime_index"], True)
        self.assertIn(RUN_NAME, self.registry.values)
        # 키를 보내지 않는 저장은 켠 상태를 지킨다.
        self.assertTrue(self.save(service)["ok"])
        self.assertIs(self.stored()["realtime_index"], True)
        self.assertTrue(self.save(service, realtime_index=False)["ok"])
        self.assertNotIn("realtime_index", self.stored())
        self.assertEqual(self.registry.values, OTHERS)

    def test_cannot_turn_on_when_unsupported_or_registry_fails(self):
        for service in (self.service(command=None), self.service(registry=FakeRegistry(fail=True))):
            result = self.save(service, realtime_index=True)
            self.assertFalse(result["ok"], result)
            path = self.root / "settings" / "timemachine.json"
            if path.exists():
                self.assertNotIn("realtime_index", self.stored())

    def test_app_start_sync_leaves_unreadable_settings_alone(self):
        folder = self.root / "settings"
        folder.mkdir()
        (folder / "timemachine.json").write_text("{broken", encoding="utf-8")
        with patch.object(realtime_control.RealtimeControl, "sync") as sync:
            resident.sync_realtime(folder, self.root / "content.sqlite").join(5)
        sync.assert_not_called()
        self.assertEqual((folder / "timemachine.json").read_text(encoding="utf-8"), "{broken")

    def test_app_index_commits_and_releases_the_write_turn(self):
        (self.root / "docs" / "a.txt").write_text("예산 집행 계획", encoding="utf-8")
        service = self.service()
        self.save(service, realtime_index=True, extensions=["txt"], rust_content_index=False, search_engine="legacy")
        service.command("content_index_start")
        self.assertTrue(wait_for(lambda: not service.command("content_index_status")["running"]))
        self.assertFalse(realtime_lock.is_locked(self.folder / "write.lock"))
        self.assertTrue((self.folder / "write.lock").exists(), "켜져 있으면 쓰기 차례를 거친다")
        self.assertEqual(len(service.content_index.indexed_paths()), 1)

    def test_app_index_without_realtime_uses_no_lock(self):
        (self.root / "docs" / "a.txt").write_text("예산 집행 계획", encoding="utf-8")
        service = self.service()
        self.save(service, extensions=["txt"], rust_content_index=False, search_engine="legacy")
        service.command("content_index_start")
        self.assertTrue(wait_for(lambda: not service.command("content_index_status")["running"]))
        self.assertFalse((self.folder / "write.lock").exists())


class SearchGenerationTests(unittest.TestCase):
    """상주 작업이 검색 서비스에 보낸 뒤, 열려 있는 앱이 모든 문서를 다시 보내지 않는다."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.docs = self.root / "docs"
        self.docs.mkdir()
        self.server = FakeServer()

        def handle(request, result):
            if request["command"] in ("ingest", "remove"):
                self.server.status["generation"] += 1
            return dict(result, generation=self.server.status["generation"])

        self.server.handler = handle
        database = self.root / "timeline.db"
        self.service = TimemachineService(
            self.root / "settings", db_path=database, agent=FakeAgent(), scanner=stub_scanner,
            thumb_dir=self.root / "thumbs", kfind_client=KfindClient(opener=self.server.open),
            realtime=make_control(self.root / "realtime-index", FakeRegistry(), []))
        self.addCleanup(self.service.close)
        self.service._settings.update(roots=[str(self.docs)], extensions=["txt"], realtime_index=True)
        first = self.docs / "a.txt"
        first.write_text("예산 하나", encoding="utf-8")
        self.service.content_index.index_file(first)
        self.service._seed_kfind(threading.Event())
        self.assertTrue(self.service._kfind_synced)
        self.indexer = realtime_index.RealtimeIndexer(
            self.root / "settings", database.with_suffix(".content.sqlite"),
            kfind=KfindClient(opener=self.server.open))
        self.addCleanup(self.indexer.close)
        self.indexer._open_index()

    def worker_saves(self, name):
        path = self.docs / name
        path.write_text("예산 둘", encoding="utf-8")
        self.indexer.index.index_file(path)
        self.indexer._send_kfind(str(path))

    def test_app_follows_generations_made_only_by_the_worker(self):
        self.worker_saves("b.txt")
        self.worker_saves("c.txt")
        self.service._follow_realtime_generation(self.server.status["generation"])
        self.assertEqual(self.service._kfind_generation, self.server.status["generation"])

    def test_other_changes_still_trigger_a_full_resend(self):
        before = self.service._kfind_generation
        self.server.status["generation"] += 1  # 검색 서비스 재시작 등 모르는 변화
        self.worker_saves("b.txt")
        self.service._follow_realtime_generation(self.server.status["generation"])
        self.assertEqual(self.service._kfind_generation, before)
        self.worker_saves("c.txt")
        self.server.status["generation"] += 1
        self.service._follow_realtime_generation(self.server.status["generation"])
        self.assertEqual(self.service._kfind_generation, before)


HOLDER = """
import sys, time
from docfit_app import realtime_lock
lock = realtime_lock.ContentWriteLock(sys.argv[1])
with lock.requested(10) as held:
    print("held" if held else "failed", flush=True)
    time.sleep(float(sys.argv[2]))
"""


class WriteTurnTests(unittest.TestCase):
    """다른 프로세스와의 순서."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def spawn(self, seconds):
        process = subprocess.Popen([sys.executable, "-c", HOLDER, self.tmp.name, str(seconds)], cwd=REPOSITORY,
                                   stdout=subprocess.PIPE, text=True)
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        return process

    def test_app_waits_for_worker_and_hands_over_at_a_document_boundary(self):
        commits = []
        lock = realtime_lock.ContentWriteLock(self.tmp.name)
        lease = realtime_lock.AppWriteLease(lock, lambda: commits.append(1))
        self.assertTrue(lease.hold())
        process = self.spawn(0.5)
        self.assertTrue(wait_for(lock.wanted))
        lease.pause_point()
        self.assertEqual((lease.held, commits), (False, [1]))
        self.assertEqual(process.stdout.readline().strip(), "held")
        started = time.monotonic()
        self.assertTrue(lease.hold())
        self.assertGreater(time.monotonic() - started, 0.2)
        lease.release()
        self.assertEqual(commits, [1, 1])

    def test_cancel_stops_waiting_and_dead_process_releases(self):
        process = self.spawn(30)
        self.assertEqual(process.stdout.readline().strip(), "held")
        lease = realtime_lock.AppWriteLease(realtime_lock.ContentWriteLock(self.tmp.name))
        cancel = threading.Event()
        threading.Timer(0.2, cancel.set).start()
        self.assertFalse(lease.hold(cancel))
        process.kill()
        process.wait()
        self.assertTrue(lease.hold())
        lease.release()


class WorkerTests(unittest.TestCase):
    """실제 폴더 감시 + 임시 폴더. 상주 작업은 스레드로 돌린다."""

    timing = FastTiming

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.docs, self.settings, self.data = base / "docs", base / "settings", base / "data"
        for folder in (self.docs, self.settings, self.data):
            folder.mkdir()
        self.database = self.data / "timeline-content.sqlite"
        self.server = FakeServer()
        self.indexer = self.thread = None
        self.write_settings()

    def write_settings(self, **changes):
        value = {"roots": [str(self.docs)], "time_mode": "max", "enabled": True,
                 "extensions": ["txt", "md", "hwpx"], "realtime_index": True, **changes}
        temporary = self.settings / "t.tmp"
        temporary.write_text(json.dumps(value), encoding="utf-8")
        os.replace(temporary, self.settings / "timemachine.json")

    def start(self, **options):
        options.setdefault("kfind", KfindClient(opener=self.server.open))
        self.indexer = realtime_index.RealtimeIndexer(self.settings, self.database, timing=self.timing, **options)
        self.thread = threading.Thread(target=self.indexer.run, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop)
        self.assertTrue(wait_for(lambda: self.status().get("state") == "watching"), self.status())

    def stop(self):
        if self.thread is not None:
            self.indexer.stop()
            self.thread.join(10)
            self.assertFalse(self.thread.is_alive())
            self.thread = None

    def status(self):
        try:
            return json.loads((self.data / "realtime-index" / "status.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def rows(self, sql, *args):
        if not self.database.exists():
            return []
        db = sqlite3.connect(self.database, timeout=5)
        try:
            return db.execute(sql, args).fetchall()
        except sqlite3.OperationalError:
            return []
        finally:
            db.close()

    def indexed(self):
        return sorted(os.path.relpath(row[0], self.docs) for row in self.rows("SELECT path FROM content_meta"))

    def body(self, name):
        rows = self.rows("SELECT body FROM content_fts WHERE path=?", str(self.docs / name))
        return rows[0][0] if rows else None

    def expect(self, names, timeout=10.0):
        wait_for(lambda: self.indexed() == sorted(names), timeout)
        self.assertEqual(self.indexed(), sorted(names))

    def requests(self, command):
        return [request for request in self.server.requests if request["command"] == command]

    def test_save_is_indexed_with_hierarchy_and_sent_to_search_service(self):
        self.start()
        (self.docs / "plan.md").write_text("# 예산 계획\n\n□ 추진 배경\n ○ 세부 내용\n", encoding="utf-8")
        self.expect(["plan.md"])
        levels = {row[0] for row in self.rows("SELECT level FROM content_paragraph_fts")}
        self.assertTrue({"square", "circle"} <= levels, levels)
        self.assertTrue(wait_for(lambda: self.requests("ingest")))
        ingest = self.requests("ingest")[0]
        self.assertEqual((ingest["scopes"], ingest["level_src"]), (["tm"], "py"))
        self.assertTrue(wait_for(lambda: self.rows("SELECT 1 FROM content_meta WHERE kfind_gen IS NOT NULL")))

    def test_temporary_excluded_and_outside_files_are_ignored(self):
        self.start()
        (self.docs / "node_modules").mkdir()
        for name in ("~$a.hwpx", "a.tmp", "#IEeEEx.txt", "node_modules/x.txt", "a.png"):
            (self.docs / name).write_text("제외", encoding="utf-8")
        (self.docs.parent / "outside.txt").write_text("밖", encoding="utf-8")
        (self.docs / "ok.txt").write_text("대상", encoding="utf-8")
        self.expect(["ok.txt"])

    def test_repeated_saves_are_collected(self):
        self.start()
        calls = []
        original = realtime_index.ContentSearchIndex.index_file

        def counting(index, path, **options):
            calls.append(path)
            return original(index, path, **options)

        with patch.object(realtime_index.ContentSearchIndex, "index_file", counting):
            for number in range(8):
                (self.docs / "a.txt").write_text(f"내용 {number}", encoding="utf-8")
                time.sleep(0.03)
            self.assertTrue(wait_for(lambda: self.body("a.txt") == "내용 7"))
            time.sleep(0.5)
        self.assertEqual(len(calls), 1, calls)

    def test_rename_delete_and_folder_moves(self):
        self.start()
        (self.docs / "sub").mkdir()
        (self.docs / "a.txt").write_text("하나", encoding="utf-8")
        (self.docs / "sub" / "b.txt").write_text("둘", encoding="utf-8")
        self.expect(["a.txt", "sub\\b.txt"])
        os.rename(self.docs / "a.txt", self.docs / "c.txt")
        self.expect(["c.txt", "sub\\b.txt"])
        os.rename(self.docs / "sub", self.docs / "moved")
        self.expect(["c.txt", "moved\\b.txt"])
        os.rename(self.docs / "c.txt", self.docs / "C.txt")
        self.expect(["C.txt", "moved\\b.txt"])
        (self.docs / "C.txt").unlink()
        os.rename(self.docs / "moved", self.docs.parent / "away")
        self.expect([])
        self.assertTrue(wait_for(lambda: self.requests("remove")))

    def test_locked_file_is_retried_and_old_index_kept(self):
        import win32con
        import win32file
        self.start()
        target = self.docs / "a.txt"
        target.write_text("처음", encoding="utf-8")
        self.expect(["a.txt"])
        handle = win32file.CreateFile(str(target), win32con.GENERIC_WRITE, 0, None, win32con.OPEN_EXISTING, 0, None)
        try:
            win32file.WriteFile(handle, "나중 내용".encode("utf-8"))
            time.sleep(0.8)
            self.assertEqual(self.body("a.txt"), "처음")
        finally:
            handle.Close()
        self.assertTrue(wait_for(lambda: self.body("a.txt") == "나중 내용"), self.body("a.txt"))

    def test_broken_save_keeps_previous_body(self):
        self.start()
        target = self.docs / "a.txt"
        target.write_text("처음", encoding="utf-8")
        self.expect(["a.txt"])
        with patch("docfit_core.timemachine.content_search.extract_paragraphs", side_effect=ValueError("깨짐")):
            target.write_text("깨진 저장", encoding="utf-8")
            time.sleep(1.0)
            self.assertEqual(self.body("a.txt"), "처음")
        self.assertTrue(wait_for(lambda: self.body("a.txt") == "깨진 저장"))

    def test_document_that_stays_unreadable_is_recorded_like_the_app_does(self):
        self.start()
        target = self.docs / "a.txt"
        target.write_text("처음", encoding="utf-8")
        self.expect(["a.txt"])
        target.write_bytes(b"")  # 본문을 모두 지워 저장
        self.expect([], timeout=15)
        self.assertEqual(len(self.rows("SELECT 1 FROM content_errors")), 1)
        self.assertTrue(wait_for(lambda: self.requests("remove")))

    def test_held_queue_does_not_spin(self):
        self.write_settings()
        indexer = realtime_index.RealtimeIndexer(self.settings, self.database, timing=self.timing)
        indexer.queue["x"] = realtime_index._Item("x", str(self.docs), "file", indexer.clock(), 0)
        indexer.state = "held"
        self.assertEqual(indexer.idle_seconds(), self.timing.tick)

    def test_cloud_only_file_is_not_read(self):
        self.start()
        target = self.docs / "cloud.txt"
        target.write_text("처음", encoding="utf-8")
        self.expect(["cloud.txt"])
        kernel = ctypes.windll.kernel32
        self.assertTrue(kernel.SetFileAttributesW(str(target), 0x1000))  # FILE_ATTRIBUTE_OFFLINE
        opened = []
        original = realtime_index.ContentSearchIndex.index_file
        with patch.object(realtime_index.ContentSearchIndex, "index_file",
                          lambda index, path, **o: opened.append(path) or original(index, path, **o)):
            with open(target, "a", encoding="utf-8") as stream:
                stream.write(" 더함")
            self.assertTrue(wait_for(lambda: self.status().get("skipped_cloud")), self.status())
        self.assertEqual(opened, [])
        self.assertEqual(self.body("cloud.txt"), "처음")

    def test_junction_is_not_followed(self):
        outside = self.docs.parent / "outside"
        outside.mkdir()
        (outside / "secret.txt").write_text("밖", encoding="utf-8")
        subprocess.run(["cmd", "/c", "mklink", "/J", str(self.docs / "link"), str(outside)], check=True,
                       capture_output=True)
        self.addCleanup(os.rmdir, self.docs / "link")
        self.start()
        self.indexer._on_change(str(self.docs), 3, "link\\secret.txt")
        self.indexer._on_change(str(self.docs), 1, "link")
        (self.docs / "ok.txt").write_text("대상", encoding="utf-8")
        self.expect(["ok.txt"])
        time.sleep(0.5)
        self.assertEqual(self.indexed(), ["ok.txt"])

    def test_disconnected_root_keeps_index_and_catches_up(self):
        self.start()
        (self.docs / "a.txt").write_text("하나", encoding="utf-8")
        (self.docs / "b.txt").write_text("둘", encoding="utf-8")
        self.expect(["a.txt", "b.txt"])
        away = self.docs.parent / "away"
        self.assertTrue(wait_for(lambda: not self.status().get("queued")))
        self.stop()
        os.rename(self.docs, away)
        self.indexer = realtime_index.RealtimeIndexer(self.settings, self.database, timing=self.timing)
        self.thread = threading.Thread(target=self.indexer.run, daemon=True)
        self.thread.start()
        self.assertTrue(wait_for(lambda: self.status().get("reason") == "no_roots"), self.status())
        time.sleep(0.5)
        self.assertEqual(self.indexed(), ["a.txt", "b.txt"], "끊긴 폴더의 색인은 지우지 않는다")
        (away / "b.txt").unlink()
        (away / "c.txt").write_text("끊긴 동안 생김", encoding="utf-8")
        os.rename(away, self.docs)
        self.expect(["a.txt", "c.txt"])

    def test_changes_missed_while_stopped_are_reconciled_without_full_indexing(self):
        (self.docs / "old-never-indexed.txt").write_text("예전", encoding="utf-8")
        old = time.time() - 3600
        os.utime(self.docs / "old-never-indexed.txt", (old, old))
        # 만든 시각은 바꿀 수 없으므로 '지난 실행'을 조금 뒤로 둔다.
        self.start()
        (self.docs / "a.txt").write_text("하나", encoding="utf-8")
        self.assertTrue(wait_for(lambda: "a.txt" in self.indexed()))
        self.assertEqual(self.indexed(), ["a.txt"], "켜기 전부터 있던 문서를 한꺼번에 색인하지 않는다")
        self.stop()
        before = self.indexed()
        (self.docs / "a.txt").write_text("바뀐 하나", encoding="utf-8")
        (self.docs / "new.txt").write_text("새 문서", encoding="utf-8")
        self.start()
        self.assertTrue(wait_for(lambda: self.body("a.txt") == "바뀐 하나" and "new.txt" in self.indexed()), before)

    def test_overflow_and_full_queue_are_reconciled(self):
        class Small(self.timing):
            max_queue = 3
        self.timing = Small
        self.start()
        for number in range(12):
            (self.docs / f"{number:02}.txt").write_text(f"문서 {number}", encoding="utf-8")
        self.assertLessEqual(len(self.indexer.queue), 3)
        self.expect([f"{number:02}.txt" for number in range(12)], timeout=20)

    def test_unreadable_settings_stop_indexing_and_are_not_overwritten(self):
        self.start()
        path = self.settings / "timemachine.json"
        path.write_text("{broken", encoding="utf-8")
        self.assertTrue(wait_for(lambda: self.status().get("reason") == "settings_unread"), self.status())
        (self.docs / "a.txt").write_text("하나", encoding="utf-8")
        time.sleep(0.8)
        self.assertEqual(self.indexed(), [])
        self.assertEqual(path.read_text(encoding="utf-8"), "{broken")
        self.write_settings()
        self.expect(["a.txt"])

    def test_turning_off_ends_the_worker(self):
        self.start()
        self.write_settings(realtime_index=False)
        self.thread.join(10)
        self.assertFalse(self.thread.is_alive())
        self.assertEqual(self.status()["state"], "stopped")

    def test_search_off_and_rust_backend_are_held(self):
        self.write_settings(enabled=False)
        self.indexer = realtime_index.RealtimeIndexer(self.settings, self.database, timing=self.timing)
        self.assertEqual(self.indexer.read_settings(), ("held", "search_off"))
        self.write_settings()
        (self.settings / "settings.json").write_text('{"search_backend_mode": "rust"}', encoding="utf-8")
        self.assertEqual(self.indexer.read_settings(), ("held", "backend"))
        self.indexer.close()

    def test_battery_holds_bulk_but_not_a_single_save(self):
        self.start(on_battery=lambda: True)
        (self.docs / "one.txt").write_text("하나", encoding="utf-8")
        self.expect(["one.txt"])
        for number in range(8):
            (self.docs / f"b{number}.txt").write_text("많이", encoding="utf-8")
        self.assertTrue(wait_for(lambda: self.status().get("reason") == "battery"), self.status())
        self.assertLess(len(self.indexed()), 9)

    def test_search_service_failure_is_retried(self):
        self.server.error = FileNotFoundError("꺼짐")
        skipped = [0.0]  # 연결 재시도 간격(5초·30초)을 건너뛰는 시계
        client = KfindClient(opener=self.server.open, clock=lambda: time.monotonic() + skipped[0])
        self.start(kfind=client)
        (self.docs / "a.txt").write_text("하나", encoding="utf-8")
        self.expect(["a.txt"])
        self.assertEqual(self.requests("ingest"), [])
        self.server.error = None
        skipped[0] = 100.0
        self.assertTrue(wait_for(lambda: self.requests("ingest")))

    def test_waits_while_app_holds_the_write_turn(self):
        process = subprocess.Popen([sys.executable, "-c", HOLDER, str(self.data / "realtime-index"), "2"],
                                   cwd=REPOSITORY, stdout=subprocess.PIPE, text=True)
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.wait)
        self.assertEqual(process.stdout.readline().strip(), "held")
        self.indexer = realtime_index.RealtimeIndexer(self.settings, self.database, timing=self.timing)
        self.thread = threading.Thread(target=self.indexer.run, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop)
        self.assertTrue(wait_for(lambda: self.indexer.watcher is not None))
        (self.docs / "a.txt").write_text("하나", encoding="utf-8")
        time.sleep(0.8)
        self.assertEqual(self.indexed(), [])
        self.expect(["a.txt"])


class ProcessTests(unittest.TestCase):
    """진입점 그대로: 별도 프로세스, 화면·COM 없음, 하나만 뜨고 종료 요청으로 끝난다."""

    def test_entry_point_indexes_without_gui_or_com_and_stops_on_request(self):
        with tempfile.TemporaryDirectory() as base:
            base = Path(base)
            docs, appdata, data = base / "docs", base / "appdata", base / "data"
            docs.mkdir()
            (appdata / "HwpAutoDocFit").mkdir(parents=True)
            (appdata / "HwpAutoDocFit" / "timemachine.json").write_text(json.dumps(
                {"roots": [str(docs)], "time_mode": "max", "enabled": True, "extensions": ["txt"],
                 "realtime_index": True}), encoding="utf-8")
            env = dict(os.environ, APPDATA=str(appdata), KAGENT_DATA=str(data), DOCFIT_FORBID_REAL_DATA="1",
                       PYTHONIOENCODING="utf-8")
            code = ("import sys, runpy\n"
                    "sys.argv=['hwp-auto-docfit.py','--realtime-index']\n"
                    "try: runpy.run_path('hwp-auto-docfit.py', run_name='__main__')\n"
                    "except SystemExit as e: code=e.code\n"
                    "bad=[m for m in ('tkinter','pythoncom','win32com','win32com.client','webview') if m in sys.modules]\n"
                    "print('loaded=' + ','.join(bad)); sys.exit(code)\n")
            process = subprocess.Popen([sys.executable, "-c", code], cwd=REPOSITORY, env=env,
                                       stdout=subprocess.PIPE, text=True)
            try:
                folder = data / "realtime-index"
                status = folder / "status.json"
                self.assertTrue(wait_for(lambda: status.exists() and '"state": "watching"' in status.read_text(
                    encoding="utf-8"), 30))
                started = time.monotonic()
                (docs / "a.txt").write_text("저장 직후 검색", encoding="utf-8")

                def found():
                    try:
                        db = sqlite3.connect(data / "timeline-content.sqlite", timeout=1)
                        try:
                            return db.execute("SELECT 1 FROM content_fts WHERE body LIKE '%직후 검색%'").fetchone()
                        finally:
                            db.close()
                    except sqlite3.OperationalError:
                        return None

                self.assertTrue(wait_for(found, 20))
                print(f"\n[측정] 저장 → 본문 색인 {time.monotonic() - started:.2f}초(조용 시간 2초 포함)", file=sys.stderr)
                second = subprocess.run([sys.executable, "-c", code], cwd=REPOSITORY, env=env, capture_output=True,
                                        text=True, timeout=30)
                self.assertEqual(second.returncode, 0)
                self.assertIsNone(process.poll(), "두 번째 실행이 첫 번째를 건드리면 안 된다")
                realtime_control.request_stop(folder)
                output, _ = process.communicate(timeout=15)
                self.assertEqual(process.returncode, 0)
                self.assertIn("loaded=\n", output)
                self.assertFalse((folder / "stop").exists())
            finally:
                if process.poll() is None:
                    process.kill()
                    process.communicate()


class InstallerTests(unittest.TestCase):
    def test_uninstall_removes_only_the_realtime_run_value_and_setup_stops_worker(self):
        text = (REPOSITORY / "installer" / "setup.iss").read_text(encoding="utf-8-sig")
        line = next(l for l in text.splitlines() if f'ValueName: "{RUN_NAME}"' in l)
        self.assertIn("uninsdeletevalue", line)
        self.assertIn("dontcreatekey", line)
        self.assertEqual(realtime_index.MUTEX_NAME, RUN_NAME)
        for name in ("function PrepareToInstall", "function InitializeUninstall"):
            # 그 함수의 본문만(다음 'end;' 줄까지) 본다.
            body = re.split(r"(?m)^end;", text.split(name, 1)[1], maxsplit=1)[0]
            self.assertIn("StopRealtimeIndex;", body, name)


if __name__ == "__main__":
    unittest.main()
