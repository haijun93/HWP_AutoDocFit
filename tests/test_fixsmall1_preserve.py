"""FIXSMALL1: 읽지 못한 최근 바꾸기·날짜 옵션·kfind 대체 방식·문서 도구 옵션을 덮어쓰지 않는다(합성 자료만)."""
import json
import os
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

from docfit_app import kfind_process as kp
from docfit_app.document_tools_service import DocumentToolsService
from docfit_app.file_rename_service import FileRenameService

BOM = b"\xef\xbb\xbf"


@contextmanager
def unreadable(target):
    """읽는 순간만 실패시킨다(잠깐 잠겼다 풀린 상태). 쓰기는 그대로 되므로 덮어쓰기가 드러난다."""
    target = Path(target)
    real_open, real_text, real_bytes = Path.open, Path.read_text, Path.read_bytes

    def check(path):
        if path == target:
            raise PermissionError("locked")

    def open_(self, mode="r", *args, **kwargs):
        if "r" in mode:
            check(self)
        return real_open(self, mode, *args, **kwargs)

    def read_text(self, *args, **kwargs):
        check(self)
        return real_text(self, *args, **kwargs)

    def read_bytes(self):
        check(self)
        return real_bytes(self)

    with mock.patch.object(Path, "open", open_), mock.patch.object(Path, "read_text", read_text), \
            mock.patch.object(Path, "read_bytes", read_bytes):
        yield


class _Files(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def put(self, raw):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_bytes(raw)

    def copies(self):
        return [p.read_bytes() for p in self.path.parent.glob(self.path.name + ".broken-*")]


class _Common:
    """저장 한 번을 하는 세 가지 이상 파일에 같은 규칙: 못 열면 안 쓰고, 깨졌으면 사본 뒤에 쓴다."""
    GOOD = None      # 정상 파일 내용
    DAMAGED = ()     # 그대로 읽지 못하는 내용

    def test_unreadable_file_is_not_overwritten(self):
        self.put(self.GOOD)
        with unreadable(self.path):
            self.save()
        self.assertEqual(self.path.read_bytes(), self.GOOD)
        self.assertEqual(self.copies(), [])

    def test_damaged_file_is_copied_before_it_is_replaced(self):
        for raw in self.DAMAGED:
            with self.subTest(raw=raw):
                for old in self.path.parent.glob(self.path.name + ".broken-*"):
                    old.unlink()
                self.put(raw)
                self.save()
                self.assertEqual(self.copies(), [raw])
                json.loads(self.path.read_text(encoding="utf-8"))

    def test_damaged_file_stays_when_the_copy_fails(self):
        self.put(self.DAMAGED[0])
        with mock.patch("tempfile.mkstemp", side_effect=OSError("full")):
            self.save()
        self.assertEqual(self.path.read_bytes(), self.DAMAGED[0])

    def test_missing_and_healthy_files_are_saved_without_copies(self):
        self.save()
        self.save()
        self.assertTrue(self.path.is_file())
        self.assertEqual(self.copies(), [])
        self.assertEqual(list(self.path.parent.glob("*.tmp")), [])


class ReplaceMruTests(_Common, _Files):
    GOOD = b'[{"find": "old", "to": "new"}]'
    DAMAGED = (b"[{", b'{"find": "a"}', b'[{"find": "a", "to": "b"}, {"find": 1}]')

    def setUp(self):
        super().setUp()
        self.service = FileRenameService(self.root)
        self.path = self.root / "file_rename" / "replace_mru.json"

    def save(self):
        try:
            result = self.service.command("replace_mru_add", {"find": "f", "to": "t"})
        except OSError:
            return
        # 화면은 응답의 values 로 목록을 바꾸므로 저장하지 못해도 방금 쓴 항목은 돌려준다.
        self.assertEqual(result["values"][0], {"find": "f", "to": "t"})

    def test_bom_file_keeps_its_entries(self):
        self.put(BOM + self.GOOD)
        self.save()
        self.assertEqual([v["find"] for v in self.service.command("replace_mru_list")["values"]], ["f", "old"])
        self.assertEqual(self.copies(), [])


class DateOptionsTests(_Common, _Files):
    GOOD = b'{"position": "prefix", "format": "YYYYMMDD", "delimiter": "()"}'
    DAMAGED = (b"{", b"[1]")

    def setUp(self):
        super().setUp()
        self.service = FileRenameService(self.root)
        self.path = self.root / "file_rename" / "date_options.json"

    def save(self):
        self.service.command("date_options_save", {"position": "suffix"})

    def test_bom_file_keeps_its_other_options(self):
        self.put(BOM + self.GOOD)
        self.save()
        options = self.service.command("date_options_get")["options"]
        self.assertEqual((options["position"], options["format"]), ("suffix", "YYYYMMDD"))


class FallbackModeTests(_Common, _Files):
    GOOD = b'{"fallback": "task", "x": 1}'
    DAMAGED = (b"{", b"[1]")

    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, {"KFIND_DATA": str(self.root / "kfind")})
        env.start()
        self.addCleanup(env.stop)
        self.path = kp.settings_path()

    def save(self):
        try:
            kp.set_fallback_mode("user")
        except OSError:
            pass  # 저장하지 못했음을 호출자에게 알린다

    def test_unreadable_file_is_reported_to_the_caller(self):
        self.put(self.GOOD)
        with unreadable(self.path), self.assertRaises(OSError):
            kp.set_fallback_mode("user")

    def test_bom_file_keeps_other_keys(self):
        self.put(BOM + self.GOOD)
        self.save()
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), {"fallback": "user", "x": 1})


class DocumentToolOptionTests(_Common, _Files):
    GOOD = b'{"options": ["clean", "commas"]}'
    DAMAGED = (b"{", b'{"options": "clean"}', b'["clean", 3]', b"7")

    def setUp(self):
        super().setUp()
        self.service = DocumentToolsService(self.root)
        self.path = self.root / "document_tools_options.json"

    def save(self):
        self.service.command("save_options", {"options": ["labels"]})

    def test_conversion_still_runs_without_touching_an_unreadable_file(self):
        self.put(self.GOOD)
        with unreadable(self.path):
            self.assertEqual(self.service.command("get_options", {})["options"], ["convert"])
            result = self.service.command("pipeline", {"text": "1000", "options": ["commas"]})
        self.assertEqual(result["text"], "1,000")
        self.assertEqual(self.path.read_bytes(), self.GOOD)

    def test_bom_file_is_read(self):
        self.put(BOM + self.GOOD)
        self.assertEqual(self.service.command("get_options", {})["options"], ["clean", "commas"])


if __name__ == "__main__":
    unittest.main()
