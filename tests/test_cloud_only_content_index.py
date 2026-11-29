"""CLOUDFIX1: 앱의 본문 색인은 온라인 전용(자리표시자) 파일의 내용을 읽지 않는다.

파일 속성은 os.stat 결과를 감싸 가짜로 붙인다(RECALL 비트는 SetFileAttributesW 로 만들 수 없다).
'읽었는지'는 본문 추출 함수와 klib 에 넘긴 경로로 본다. 합성 자료와 임시 폴더만 쓴다.
"""
import contextlib
import os
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from docfit_app.idle_gate import IdleGate, IdleSignals
from docfit_app.idle_scheduler import IdleContext
from docfit_app.library_idle_refresh import LibraryItemRefreshJob
from docfit_app.timemachine_service import TimemachineService
from docfit_core.timemachine import content_search
from tests.test_timemachine_idle_indexing import Agent, FakeKfind, stub_scanner

FIXTURES = Path(__file__).parent / "fixtures" / "timemachine_extract"
OFFLINE, RECALL_ON_OPEN, RECALL_ON_DATA_ACCESS = 0x1000, 0x40000, 0x400000
QUIET = IdleSignals(input_idle_seconds=600, cpu_percent=0)


class _CloudStat:
    def __init__(self, info, bits):
        self._info = info
        self.st_file_attributes = getattr(info, "st_file_attributes", 0) | bits

    def __getattr__(self, name):
        return getattr(self._info, name)


class FakeCloud:
    """이름이 online 에 든 파일만 온라인 전용으로 보이게 한다."""

    def __init__(self):
        self.online = {}
        self._stat = os.stat

    def stat(self, path, *args, **kwargs):
        info = self._stat(path, *args, **kwargs)
        if isinstance(path, int):
            return info
        bits = self.online.get(os.path.basename(os.fsdecode(os.fspath(path))))
        return _CloudStat(info, bits) if bits else info


@contextlib.contextmanager
def recorded_reads(then=None):
    """본문을 실제로 읽은(추출한) 파일 이름을 모은다."""
    read = []
    original = content_search.extract_paragraphs

    def extract(path):
        read.append(os.path.basename(os.fspath(path)))
        if then:
            then(read[-1])
        return original(path)

    with patch.object(content_search, "extract_paragraphs", extract):
        yield read


class CloudOnlyContentIndexTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / "문서"
        self.root.mkdir()
        self.kfind = FakeKfind()
        self.service = TimemachineService(self.base / "설정", db_path=self.base / "timeline.db", agent=Agent(),
                                          scanner=stub_scanner, thumb_dir=self.base / "thumbs",
                                          kfind_client=self.kfind)
        self.addCleanup(self.service.close)
        self.service._klib_executable = lambda: None
        self.service._start_scan = lambda **kwargs: {"ok": True}
        self.service._auto_refresh_enabled = lambda: False
        self.service.command("settings_set", {"roots": [str(self.root)], "time_mode": "max", "enabled": True})
        self.cloud = FakeCloud()
        patcher = patch("os.stat", self.cloud.stat)
        patcher.start()
        self.addCleanup(patcher.stop)

    def file(self, name, text=None):
        path = self.root / name
        path.write_text(text or f"{name} 본문 내용", encoding="utf-8")
        return path

    def change(self, path, text):
        path.write_text(text, encoding="utf-8")
        info = path.stat()
        os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns + 5_000_000_000))

    def wait(self):
        worker = self.service._content_thread
        worker.join(20)
        self.assertFalse(worker.is_alive())
        return self.service.content_status()

    def run_all(self):
        self.service.command("content_index_all")
        return self.wait()

    def run_auto(self):
        self.assertTrue(self.service._refresh_content_index_async(allow_empty=True))
        return self.wait()

    def body(self, path):
        return "\n".join(r.text for r in self.service.content_index.paragraphs_for_kfind(str(path)))

    def test_full_index_does_not_read_cloud_only_files(self):
        for name, bits in (("a.txt", OFFLINE), ("b.txt", RECALL_ON_OPEN), ("c.txt", RECALL_ON_DATA_ACCESS)):
            self.file(name)
            self.cloud.online[name] = bits
        self.file("local.txt")
        with recorded_reads() as read:
            status = self.run_all()
        self.assertEqual(read, ["local.txt"])
        self.assertEqual(status["skipped_cloud"], 3, status)
        self.assertEqual(status["errors"], 0)
        self.assertEqual(status["phase"], "finished")
        self.assertEqual([Path(p).name for p in self.service.content_index.indexed_paths()], ["local.txt"])
        self.assertEqual(self.service.content_index.errors(), [])

    def test_klib_batch_does_not_receive_cloud_only_files(self):
        self.file("cloud.txt")
        self.file("local.txt")
        self.cloud.online["cloud.txt"] = RECALL_ON_DATA_ACCESS
        sent = []

        def klib(paths, cancel_event, seen, indexed, errors):
            sent.extend(os.path.basename(p) for p in paths)
            return [], seen, indexed, errors

        with patch.object(self.service, "_run_klib_index", klib):
            status = self.run_all()
        self.assertEqual(sent, ["local.txt"])
        self.assertEqual(status["skipped_cloud"], 1)

    def test_changed_cloud_file_keeps_old_body_and_is_indexed_after_download(self):
        target = self.file("report.txt", "처음 본문")
        self.run_all()
        self.change(target, "바뀐 본문")
        self.cloud.online["report.txt"] = RECALL_ON_DATA_ACCESS
        for run in (self.run_all, self.run_auto):  # 직접 시작한 전체 색인과 30분 자동 색인
            with recorded_reads() as read:
                status = run()
            self.assertEqual(read, [])
            self.assertEqual(status["skipped_cloud"], 1, status)
            self.assertEqual(self.body(target), "처음 본문")
        del self.cloud.online["report.txt"]  # 내려받아짐
        status = self.run_auto()
        self.assertEqual(status["skipped_cloud"], 0)
        self.assertEqual(self.body(target), "바뀐 본문")

    def test_up_to_date_cloud_file_is_not_counted(self):
        target = self.file("kept.txt", "처음 본문")
        self.run_all()
        self.cloud.online["kept.txt"] = RECALL_ON_DATA_ACCESS  # '공간 확보': 내용·시각은 그대로
        status = self.run_all()
        self.assertEqual(status["skipped_cloud"], 0)
        self.assertEqual(self.body(target), "처음 본문")

    def test_file_that_goes_online_after_listing_is_not_read(self):
        self.file("a.txt")
        self.file("b.txt")

        def free_up_others(name):
            other = "b.txt" if name == "a.txt" else "a.txt"
            self.cloud.online[other] = RECALL_ON_DATA_ACCESS

        with recorded_reads(free_up_others) as read:
            status = self.run_all()
        self.assertEqual(len(read), 1, read)
        self.assertEqual(status["skipped_cloud"], 1)
        self.assertEqual(status["processed"], status["total"])

    def test_stale_hierarchy_of_cloud_file_is_not_read_when_sending_to_search(self):
        target = self.root / "sample.hwpx"
        shutil.copyfile(FIXTURES / "sample.hwpx", target)
        self.run_all()
        index = self.service.content_index
        index.db.execute("UPDATE content_meta SET hierarchy_schema_version=1")
        index.db.commit()
        before = self.body(target)
        self.cloud.online["sample.hwpx"] = RECALL_ON_DATA_ACCESS
        self.kfind.ingested.clear()
        with recorded_reads() as read:
            self.assertEqual(index.relevel_file(target)["mode"], "cloud")
            self.service._seed_kfind(threading.Event())
        self.assertEqual(read, [])
        self.assertEqual(self.body(target), before)
        # 저장된 본문은 계속 검색 서비스에 보내고, 한 파일 때문에 전송 전체가 실패하지 않는다.
        self.assertEqual([Path(d["path"]).name for d in self.kfind.ingested], ["sample.hwpx"])
        self.assertEqual(self.service._engine_state["corpus"], "synced", self.service._engine_state)

    def test_search_seeding_keeps_the_skipped_count(self):
        self.file("cloud.txt")
        self.cloud.online["cloud.txt"] = OFFLINE
        self.run_all()
        self.service._start_kfind_seeding()
        self.assertEqual(self.wait()["skipped_cloud"], 1)

    def test_explicit_single_file_request_still_reads(self):
        target = self.file("mine.txt")
        self.cloud.online["mine.txt"] = RECALL_ON_DATA_ACCESS
        with recorded_reads() as read:
            result = self.service.command("content_index", {"path": str(target)})
        self.assertTrue(result["indexed"], result)
        self.assertEqual(read, ["mine.txt"])


class LibraryIdleCloudOnlyTests(unittest.TestCase):
    def test_changed_cloud_only_source_waits_until_downloaded(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "자료.txt"
            path.write_text("처음", encoding="utf-8")
            indexed = []

            class Bridge:
                def request(self, request):
                    if request["cmd"] == "item_search":
                        return {"ok": True, "items": [{"kind": "file", "source_path": str(path), "box_id": 1}]}
                    indexed.append(request["path"])
                    return {"ok": True}

            cloud = FakeCloud()
            ctx = IdleContext(IdleGate(type("P", (), {"sample": lambda self: QUIET})(), sample_interval=0),
                              "library-items", poll_seconds=0.01)
            job = LibraryItemRefreshJob(Bridge, Path(folder) / "state.json", stat=cloud.stat)
            job.run(ctx)
            path.write_text("바뀐 본문", encoding="utf-8")
            cloud.online[path.name] = RECALL_ON_DATA_ACCESS
            job.run(ctx)
            job.run(ctx)
            self.assertEqual(indexed, [])
            self.assertEqual(job.last_result["skipped_cloud"], 1)
            cloud.online.clear()
            job.run(ctx)
            self.assertEqual(indexed, [str(path)])
            self.assertEqual(job.last_result["skipped_cloud"], 0)


if __name__ == "__main__":
    unittest.main()
