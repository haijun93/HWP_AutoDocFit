"""RTDRIVE1: 추가 폴더(이동식·네트워크) 파일명 색인. 임시 폴더와 가짜 파일 시스템·가짜 시계만 쓴다."""
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tests  # isolate all profile/settings access before importing services
from docfit_app import extra_name_folders as extra
from docfit_app.kfind_client import KfindClient
from docfit_app.timemachine_service import TimemachineService

SHARE = "\\\\가짜서버\\공유"


class Clock:
    def __init__(self): self.now = 1000.0
    def __call__(self): return self.now


class FakeShare:
    """메모리의 공유 폴더. ``down``이면 열 수 없고, ``block``이 있으면 목록 읽기가 거기서 멈춘다."""

    def __init__(self):
        self.tree = {SHARE: {"예산 보고.hwpx": 10, "하위": None}, SHARE + "\\하위": {"예산 계획.xlsx": 20}}
        self.down = False
        self.block = None
        self.opened = []

    def lstat(self, path):
        if self.down:
            raise OSError("network path not found")
        return os.stat_result((stat.S_IFDIR, 0, 0, 0, 0, 0, 0, 0, 0, 0))

    def scandir(self, path):
        self.opened.append(path)
        if self.block is not None:
            self.block.wait(10)
        if self.down:
            raise OSError("network path not found")
        share = self

        class Entry:
            def __init__(self, name, size):
                self.name, self.size, self.path = name, size, path + "\\" + name

            def stat(self, follow_symlinks=True):
                mode = stat.S_IFDIR if self.size is None else stat.S_IFREG
                return SimpleNamespace(st_mode=mode, st_size=self.size or 0, st_mtime=1_700_000_000.0,
                                       st_file_attributes=0, st_reparse_tag=0)

        class Listing:
            def __enter__(self): return iter([Entry(n, s) for n, s in share.tree[path].items()])
            def __exit__(self, *args): return False

        return Listing()


class FakeWatch:
    def __init__(self): self.events, self.closed = [], False
    def poll(self): return self.events.pop(0) if self.events else False
    def close(self): self.closed = True


def settle(index, rounds=1):
    """한 걸음 → 시작한 일이 끝나기를 기다림 → 반영."""
    for _ in range(rounds):
        index.tick()
        for folder in list(index._folders.values()):
            if folder.job is not None and not folder.job.abandoned:
                folder.job.thread.join(5)
        index.tick()


def names(index, word="예산", **kwargs):
    rows, _ = index.search([word], extensions=["hwpx", "xlsx", "txt"], **kwargs)
    return sorted((r["name"], r["offline"]) for r in rows)


class PathShapeTest(unittest.TestCase):
    def test_only_drive_and_unc_paths(self):
        self.assertEqual(extra.normalize_folder("E:/자료/"), "E:\\자료")
        self.assertEqual(extra.normalize_folder(SHARE + "\\부서"), SHARE + "\\부서")
        for bad in ("", "자료", "E:", "\\자료", "\\\\서버", "\\\\?\\C:\\", "\\\\.\\PhysicalDrive0",
                    "E:\\$Recycle.Bin\\x", None, 3):
            with self.assertRaises(ValueError, msg=repr(bad)):
                extra.normalize_folder(bad)

    def test_check_gives_up_on_a_share_that_does_not_answer(self):
        release = threading.Event()
        started = time.monotonic()
        with self.assertRaisesRegex(ValueError, "응답하지"):
            extra.check_folder(SHARE, lstat=lambda path: release.wait(10), timeout=0.2)
        self.assertLess(time.monotonic() - started, 3)
        release.set()


class FakeShareTest(unittest.TestCase):
    def setUp(self):
        self.clock, self.share, self.watches = Clock(), FakeShare(), []
        self.watch_factory = lambda path: None
        self.index = extra.ExtraNameFolders(
            clock=self.clock, scandir=self.share.scandir, lstat=self.share.lstat,
            watch_factory=lambda path: self.watch_factory(path), start_thread=False,
            timing=extra.Timing(stall=20, scan_limit=600, period_min=60, period_max=1800, probe=30,
                                retry_min=5, retry_max=40))
        self.addCleanup(self.index.close)

    def state(self):
        status = self.index.status()[0]
        return status["state"], status["reason"]

    def advance(self, seconds):
        self.clock.now += seconds
        settle(self.index)

    def test_nothing_is_touched_until_a_folder_is_added(self):
        settle(self.index)
        self.assertEqual((self.share.opened, self.index.status()), ([], []))

    def test_disconnect_keeps_the_last_list_marked_offline_and_recovers(self):
        self.index.configure([SHARE])
        settle(self.index)
        self.assertEqual(self.state(), ("ready", None))
        self.assertEqual(names(self.index), [("예산 계획.xlsx", False), ("예산 보고.hwpx", False)])
        self.share.down = True
        self.advance(31)                        # 연결 확인
        self.assertEqual(self.state(), ("offline", "unreachable"))
        self.assertEqual(names(self.index), [("예산 계획.xlsx", True), ("예산 보고.hwpx", True)])
        waits = []
        for _ in range(6):                      # 재시도 간격은 두 배씩, 상한 40초
            folder = next(iter(self.index._folders.values()))
            waits.append(folder.next_scan - self.clock.now)
            self.advance(waits[-1])
        self.assertEqual(waits, [5, 10, 20, 40, 40, 40])
        self.share.down = False
        self.share.tree[SHARE]["예산 추가.txt"] = 1
        self.advance(40)
        self.assertEqual(self.state(), ("ready", None))
        self.assertIn(("예산 추가.txt", False), names(self.index))

    def test_search_does_not_touch_the_share(self):
        self.index.configure([SHARE])
        settle(self.index)
        before = len(self.share.opened)
        self.share.block = threading.Event()    # 이제 공유를 열면 멈춘다
        started = time.monotonic()
        self.assertEqual(len(names(self.index)), 2)
        self.assertLess(time.monotonic() - started, 1)
        self.assertEqual(len(self.share.opened), before)
        self.share.block.set()

    def test_stalled_share_times_out_without_piling_up_threads(self):
        release = self.share.block = threading.Event()
        self.addCleanup(release.set)
        self.index.configure([SHARE])
        started = time.monotonic()
        self.index.tick()
        self.clock.now += 21
        self.index.tick()
        self.assertEqual(self.state(), ("offline", "timeout"))
        for _ in range(5):                      # 막힌 스레드가 있는 동안은 새로 열지 않는다
            self.clock.now += 100
            self.index.tick()
        self.assertLess(time.monotonic() - started, 3)
        self.assertEqual(len(self.share.opened), 1)
        # 뺐다가 다시 넣어도 마찬가지
        self.index.configure([])
        self.index.configure([SHARE])
        self.index.tick()
        self.assertEqual(len(self.share.opened), 1)
        job = next(iter(self.index._folders.values())).job
        release.set()
        job.thread.join(5)
        self.assertIsNone(job.result)           # 버린 훑기의 결과는 담지 않는다
        self.share.block = None
        settle(self.index, 2)
        self.assertEqual(self.state(), ("ready", None))

    def test_scan_time_limit_gives_partial_and_does_not_replace_a_complete_list(self):
        self.index.configure([SHARE])
        settle(self.index)
        original = self.share.scandir

        def slow(path):
            self.clock.now += 700               # 목록 하나에 상한보다 오래 걸림
            return original(path)

        self.index._scandir = slow
        folder = next(iter(self.index._folders.values()))
        folder.dirty = True
        self.advance(10)
        self.assertEqual(self.state(), ("partial", "time_limit"))
        self.assertEqual(len(names(self.index)), 2)

    def test_entry_limit(self):
        self.index.timing = extra.Timing(entry_limit=1)
        self.index.configure([SHARE])
        settle(self.index)
        self.assertEqual(self.state(), ("partial", "entry_limit"))
        self.assertEqual(self.index.status()[0]["entries"], 1)

    def test_without_watch_rescans_periodically_with_a_capped_interval(self):
        self.index.configure([SHARE])
        settle(self.index)
        folder = next(iter(self.index._folders.values()))
        self.assertEqual(folder.next_scan - self.clock.now, 60)
        self.share.tree[SHARE]["예산 새것.txt"] = 1
        self.advance(59)
        self.assertEqual(len(names(self.index)), 2)
        self.advance(2)
        settle(self.index)
        self.assertEqual(len(names(self.index)), 3)
        self.assertEqual(self.index._gap(SimpleNamespace(last_seconds=30), 60), 300)     # 훑기 시간의 10배
        self.assertEqual(self.index._gap(SimpleNamespace(last_seconds=9000), 60), 1800)  # 상한

    def test_change_notice_rescans_and_a_lost_watch_falls_back(self):
        def watch(path):
            self.watches.append(FakeWatch())
            return self.watches[-1]

        self.watch_factory = watch
        self.index.configure([SHARE])
        settle(self.index)
        self.assertTrue(self.index.status()[0]["watching"])
        self.share.tree[SHARE]["예산 새것.txt"] = 1
        self.watches[0].events = [True]
        self.advance(1)                         # 최소 간격(5초) 전
        self.assertEqual(len(names(self.index)), 2)
        self.advance(5)
        settle(self.index)
        self.assertEqual((len(names(self.index)), len(self.watches)), (3, 1))
        self.watch_factory = lambda path: None
        self.watches[0].events = [None]         # 감시가 끊김
        self.advance(6)
        settle(self.index)
        self.assertTrue(self.watches[0].closed)
        self.assertFalse(self.index.status()[0]["watching"])
        folder = next(iter(self.index._folders.values()))
        self.assertLessEqual(folder.next_scan - self.clock.now, 60)

    def test_filters(self):
        self.index.configure([SHARE])
        settle(self.index)
        self.assertEqual([r["name"] for r in self.index.search(["예산"], extensions=["xlsx"])[0]], ["예산 계획.xlsx"])
        self.assertEqual([r["name"] for r in self.index.search(["예산"], extensions=["hwpx", "xlsx"], kinds=["hwp"])[0]],
                         ["예산 보고.hwpx"])
        self.assertEqual([r["name"] for r in self.index.search(["하위"], extensions=["hwpx"])[0]], ["하위"])
        self.assertEqual(self.index.search(["하위"], extensions=["hwpx"], kinds=["hwp"])[0], [])
        self.assertEqual(self.index.search(["예산"], extensions=["hwpx"], end=1.0)[0], [])
        rows, truncated = self.index.search(["예산"], extensions=["hwpx", "xlsx"], limit=1)
        self.assertEqual((len(rows), truncated), (1, True))


class RealFolderTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.folder = self.base / "추가 폴더"
        (self.folder / "하위").mkdir(parents=True)
        (self.folder / "node_modules").mkdir()
        (self.folder / "node_modules" / "예산 모듈.txt").write_text("x", encoding="utf-8")
        (self.folder / "하위" / "예산 계획.hwpx").write_bytes(b"1234")
        (self.folder / "~$예산 임시.hwpx").write_bytes(b"")

    def wait(self, condition):
        deadline = time.monotonic() + 15
        while not condition():
            self.assertLess(time.monotonic(), deadline, "시간 안에 반영되지 않음")
            time.sleep(0.05)

    def test_thread_watch_and_removal(self):
        scans = []

        class Counting(extra.ExtraNameFolders):
            def _start(self, folder, kind, now):
                scans.append(kind)
                super()._start(folder, kind, now)

        index = Counting(tick_seconds=0.05, timing=extra.Timing(change_gap_min=0.1, load_factor=0))
        self.addCleanup(index.close)
        index.configure([str(self.folder)])
        self.wait(lambda: index.status()[0]["state"] == "ready")
        rows = index.search(["예산"], extensions=["hwpx", "txt"])[0]
        self.assertEqual([(r["name"], r["size"], r["offline"]) for r in rows], [("예산 계획.hwpx", 4, False)])
        if os.name == "nt":
            self.assertTrue(index.status()[0]["watching"])
        # 바뀐 것이 없으면 계속 다시 훑지 않는다. 방금 만든 파일은 목록을 읽을 때 NTFS 가 늦춰 둔 정보를
        # 적으며 알림이 한 번 더 올 수 있다.
        time.sleep(1.0)
        settled = len(scans)
        time.sleep(1.0)
        self.assertEqual(len(scans), settled)
        self.assertLessEqual(settled, 2)
        # 주기(60초)보다 먼저: 변경 알림으로 반영된다.
        (self.folder / "예산 새것.txt").write_text("x", encoding="utf-8")
        self.wait(lambda: len(index.search(["예산"], extensions=["hwpx", "txt"])[0]) == 2)
        index.configure([])
        self.assertEqual(index.status(), [])

    @unittest.skipUnless(os.name == "nt", "Windows 폴더 감시")
    def test_watch_armed_by_a_thread_that_ends_does_not_report_a_change(self):
        empty = self.base / "빈 폴더"
        empty.mkdir()
        opened = []
        worker = threading.Thread(target=lambda: opened.append(extra._ChangeWatch.open(str(empty))))
        worker.start()
        worker.join(5)
        self.addCleanup(opened[0].close)
        time.sleep(0.3)
        self.assertIs(opened[0].poll(), False)
        (empty / "새.txt").write_bytes(b"")
        self.wait(lambda: opened[0].poll() is True)

    @unittest.skipUnless(os.name == "nt", "Windows 정션")
    def test_junction_is_not_followed(self):
        outside = self.base / "바깥"
        outside.mkdir()
        (outside / "예산 바깥.txt").write_text("x", encoding="utf-8")
        made = subprocess.run(["cmd", "/c", "mklink", "/J", str(self.folder / "연결"), str(outside)],
                              capture_output=True)
        if made.returncode:
            self.skipTest("정션을 만들 수 없음")
        self.addCleanup(os.rmdir, self.folder / "연결")
        index = extra.ExtraNameFolders(start_thread=False, watch_factory=lambda path: None)
        self.addCleanup(index.close)
        index.configure([str(self.folder)])
        settle(index)
        self.assertEqual([r["name"] for r in index.search(["예산"], extensions=["hwpx", "txt"])[0]], ["예산 계획.hwpx"])


class FakeAgent:
    def __init__(self): self.sent = []
    def running(self): return False
    def status_file(self): return None
    def request(self, command, **payload):
        self.sent.append((command, payload))
        return {"ok": True, "settings": {}}


def no_pipe(name):
    raise FileNotFoundError("색인 서비스 없음")


class ServiceTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name)
        self.base = base
        self.root, self.usb = base / "조사 폴더", base / "이동식"
        self.root.mkdir()
        self.usb.mkdir()
        (self.usb / "예산 반출.hwpx").write_bytes(b"12")
        (self.usb / "예산 실행.exe").write_bytes(b"12")
        self.agent, self.opened, self.services = FakeAgent(), [], []
        self.addCleanup(lambda: [s.close() for s in self.services])
        self.service = self.make()

    def make(self):
        index = extra.ExtraNameFolders(start_thread=False, watch_factory=lambda path: None)
        service = TimemachineService(
            self.base / "설정", db_path=self.base / "timeline.db", agent=self.agent, thumb_dir=self.base / "thumbs",
            kfind_client=KfindClient(r"\\.\pipe\rtdrive1-none", opener=no_pipe), opener=self.opened.append, extra_folders=index)
        self.services.append(service)
        return service

    def save(self, **extra_payload):
        return self.service.command("settings_set", {"roots": [str(self.root)], "time_mode": "max",
                                                     "enabled": True, **extra_payload})

    def search(self):
        return self.service.command("file_search", {"query": "예산"})

    def test_default_is_none_and_response_shape_is_unchanged(self):
        saved = self.save()
        self.assertNotIn("extra_name_folders", saved["settings"])
        self.assertEqual(self.service.extra_folders.status(), [])
        self.assertNotIn("extra_folders", self.search())

    def test_added_folder_is_searched_but_gets_no_other_permission(self):
        saved = self.save(extra_name_folders=[str(self.usb)])
        self.assertTrue(saved["ok"], saved)
        self.assertEqual(saved["settings"]["extra_name_folders"], [str(self.usb)])
        self.assertEqual(saved["settings"]["roots"], [str(self.root)])
        settle(self.service.extra_folders)
        result = self.search()
        self.assertEqual([(i["name"], i["offline"], i["folder"], i["kind"]) for i in result["items"]],
                         [("예산 반출.hwpx", False, str(self.usb), "hwp")])
        self.assertEqual(result["extra_folders"][0]["state"], "ready")
        # 에이전트·본문 색인·조사 폴더 판정은 추가 폴더를 모른다.
        self.assertNotIn(str(self.usb), json.dumps([p for _, p in self.agent.sent], ensure_ascii=False)
                         .replace("\\\\", "\\"))
        path = str(self.usb / "예산 반출.hwpx")
        self.assertFalse(self.service._path_in_active_root(path))
        self.assertEqual(self.service.command("content_index", {"path": path})["code"], "INVALID_INPUT")

    def test_open_only_indexed_documents(self):
        self.save(extra_name_folders=[str(self.usb)])
        settle(self.service.extra_folders)
        self.assertTrue(self.service.command("open", {"path": str(self.usb / "예산 반출.hwpx")})["ok"])
        self.assertEqual(self.opened, [str(self.usb / "예산 반출.hwpx")])
        (self.usb / "나중.hwpx").write_bytes(b"1")                       # 색인에 아직 없음
        for path in (self.usb / "예산 실행.exe", self.usb / "나중.hwpx", self.base / "바깥.hwpx",
                     self.usb / ".." / "바깥.hwpx"):
            self.assertEqual(self.service.command("open", {"path": str(path)})["code"], "TM_NOT_AVAILABLE", path)
        self.assertEqual(len(self.opened), 1)

    def test_unplugged_folder_stays_configured_and_is_marked_offline(self):
        self.save(extra_name_folders=[str(self.usb)])
        settle(self.service.extra_folders)
        os.rename(self.usb, self.base / "뽑음")
        folder = next(iter(self.service.extra_folders._folders.values()))
        folder.next_probe = 0
        settle(self.service.extra_folders)
        result = self.search()
        self.assertEqual([(i["name"], i["offline"]) for i in result["items"]], [("예산 반출.hwpx", True)])
        self.assertEqual(result["extra_folders"][0]["state"], "offline")
        self.assertEqual(self.service.command("open", {"path": str(self.usb / "예산 반출.hwpx")})["code"],
                         "TM_OFFLINE")
        # 끊긴 채로 다른 설정을 저장하고 앱을 다시 열어도 목록과 다른 설정이 남는다.
        self.assertTrue(self.save()["ok"])
        self.assertTrue(self.save(extra_name_folders=[str(self.usb)])["ok"])
        again = self.make()
        settings = again.command("settings_get")["settings"]
        self.assertEqual((settings["extra_name_folders"], settings["roots"]), ([str(self.usb)], [str(self.root)]))
        settle(again.extra_folders)
        self.assertEqual(again.command("extra_folders_status")["extra_folders"][0]["state"], "offline")

    def test_invalid_new_folder_is_rejected_and_removal_and_disable_stop_indexing(self):
        for bad in (["상대"], [str(self.base / "없음")], [str(self.usb / "예산 반출.hwpx")], "E:\\",
                    [f"E:\\{i}" for i in range(11)]):
            self.assertEqual(self.save(extra_name_folders=bad).get("code"), "INVALID_INPUT", repr(bad))
        self.save(extra_name_folders=[str(self.usb)])
        settle(self.service.extra_folders)
        self.service.command("settings_set", {"roots": [str(self.root)], "time_mode": "max", "enabled": False})
        self.assertEqual(self.service.extra_folders.status(), [])
        self.assertEqual(self.search()["items"], [])
        saved = self.save(extra_name_folders=[])
        self.assertNotIn("extra_name_folders", saved["settings"])
        self.assertEqual(self.service.extra_folders.status(), [])

    def test_damaged_stored_entry_does_not_reset_other_settings(self):
        self.save(extra_name_folders=[str(self.usb)])
        path = self.base / "설정" / "timemachine.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["extra_name_folders"] = ["상대", 7, str(self.usb)]
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        settings = self.make().command("settings_get")["settings"]
        self.assertEqual((settings["roots"], settings["extra_name_folders"]), ([str(self.root)], [str(self.usb)]))


if __name__ == "__main__":
    unittest.main()
