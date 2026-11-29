"""CLOUDFIX2: 자료함 안 검색은 온라인 전용(자리표시자) 원본의 내용을 읽지 않고, 못 찾았다고 알린다.

파일 속성은 os.stat 결과를 감싸 가짜로 붙인다. '읽었는지'는 본문 추출 함수 호출로 본다.
합성 자료와 임시 폴더만 쓴다.
"""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from docfit_app.library_bridge import LibraryBridge
from docfit_app.library_kfind_sync import LibraryKfindSync
from tests.test_cloud_only_content_index import OFFLINE, RECALL_ON_DATA_ACCESS, RECALL_ON_OPEN, FakeCloud, recorded_reads
from tests.test_library_kfind_sync import FakeKfind

NOTICE = "온라인 전용이라 내용은 찾지 못함"


class CloudOnlyLibrarySearchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cloud = FakeCloud()
        patcher = patch.object(os, "stat", self.cloud.stat)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client = FakeKfind()
        self.items = []
        self.sync = LibraryKfindSync(self.request, self.client)

    def request(self, payload):
        if payload["cmd"] == "box_get":
            return dict(ok=True, items=[dict(item) for item in self.items])
        raise AssertionError(payload)

    def add(self, item_id, name, text="예산 집행", online=0):
        path = self.root / name
        path.write_text(text, encoding="utf-8")
        if online:
            self.cloud.online[name] = online
        self.items.append(dict(id=item_id, box_id=2, kind="file", source_path=str(path), display_name=name))
        return path

    def search(self, query="예산", **extra):
        return self.sync.search(dict(cmd="search", box_id=2, query=query, **extra))

    def test_cloud_only_originals_are_not_read_and_are_counted(self):
        self.add(1, "local.txt")
        for index, bits in enumerate((OFFLINE, RECALL_ON_OPEN, RECALL_ON_DATA_ACCESS), 2):
            self.add(index, f"online{index}.txt", online=bits)
        with recorded_reads() as read:
            result = self.search()
        self.assertEqual(read, ["local.txt"])
        self.assertEqual([r["item_ids"] for r in result["results"]], [[1]])
        self.assertEqual(result["cloud_skipped"], 3)
        self.assertEqual(result["total_docs"], 1)
        self.assertEqual(result["engine"], "kfind")

    def test_name_match_is_listed_with_notice_and_not_counted_as_skipped(self):
        self.add(1, "예산 계획.txt", online=OFFLINE)
        self.add(2, "other.txt", online=OFFLINE)
        with recorded_reads() as read:
            result = self.search()
        self.assertEqual(read, [])
        self.assertEqual(len(result["results"]), 1)
        row = result["results"][0]
        self.assertEqual((row["item_ids"], row["name"], row["snippet"]), ([1], "예산 계획.txt", NOTICE))
        self.assertTrue(row["cloud_only"])
        self.assertEqual(result["cloud_skipped"], 1)

    def test_item_search_returns_name_match_item_with_notice(self):
        self.add(1, "예산 계획.txt", online=OFFLINE)
        self.add(2, "other.txt", online=OFFLINE)
        with recorded_reads() as read:
            result = self.sync.search(dict(cmd="item_search", box_id=2, query="예산"))
        self.assertEqual(read, [])
        self.assertEqual([(i["id"], i["snippet"]) for i in result["items"]], [(1, NOTICE)])
        self.assertEqual(result["cloud_skipped"], 1)

    def test_count_reports_skipped_without_reading(self):
        self.add(1, "online.txt", online=OFFLINE)
        with recorded_reads() as read:
            result = self.search(count_only=True)
        self.assertEqual(read, [])
        self.assertEqual((result["total_docs"], result["cloud_skipped"]), (0, 1))

    def test_name_match_respects_exclude_and_extension_filters(self):
        self.add(1, "예산 초안.txt", online=OFFLINE)
        self.add(2, "예산 계획.md", online=OFFLINE)
        result = self.search("예산 -초안")
        self.assertEqual([r["item_ids"] for r in result["results"]], [[2]])
        self.assertEqual(result["cloud_skipped"], 1)
        # 확장자 조건 밖의 파일은 원래 대상이 아니므로 건너뛴 수에도 넣지 않는다.
        result = self.search("예산 ext:md")
        self.assertEqual([r["item_ids"] for r in result["results"]], [[2]])
        self.assertEqual(result["cloud_skipped"], 0)

    def test_already_read_body_is_kept_and_downloaded_file_is_read_again(self):
        self.add(1, "kept.txt")
        self.add(2, "later.txt", online=OFFLINE)
        with recorded_reads() as read:
            self.assertEqual(self.search()["cloud_skipped"], 1)
            self.cloud.online["kept.txt"] = OFFLINE  # 읽은 뒤 '공간 확보'
            result = self.search()
            self.assertEqual([r["item_ids"] for r in result["results"]], [[1]])
            self.assertEqual(result["cloud_skipped"], 1)
            self.cloud.online.clear()
            result = self.search()
        self.assertEqual(read, ["kept.txt", "later.txt"])
        self.assertEqual(result["total_docs"], 2)
        self.assertEqual(result["cloud_skipped"], 0)

    def test_changed_cloud_only_original_drops_stale_body(self):
        path = self.add(1, "changed.txt")
        self.search()
        path.write_text("예산 집행 변경본", encoding="utf-8")
        self.cloud.online["changed.txt"] = OFFLINE
        with recorded_reads() as read:
            result = self.search()
        self.assertEqual(read, [])
        self.assertEqual((result["total_docs"], result["cloud_skipped"]), (0, 1))
        self.assertNotIn("memo:2:1", self.client.docs)

    def test_bridge_passes_notice_and_resync_after_change_does_not_read(self):
        self.add(1, "online.txt", online=OFFLINE)
        bridge = LibraryBridge(pipe_name="test", settings_provider=lambda: {}, kfind=self.client)
        legacy = lambda p: dict(ok=True) if p["cmd"] == "item_rename" else self.request(p)
        with patch.object(bridge, "_legacy_request", side_effect=legacy), recorded_reads() as read:
            result = bridge.request(dict(cmd="search", box_id=2, query="예산"))
            bridge.request(dict(cmd="item_rename", id=1, name="x"))
        self.assertEqual(read, [])
        self.assertEqual((result["engine"], result["cloud_skipped"]), ("kfind", 1))


if __name__ == "__main__":
    unittest.main()
