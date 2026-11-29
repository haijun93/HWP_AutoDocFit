"""SETFIX2: 읽지 못한 규칙 세트·TOFU 기록을 기본값으로 덮어쓰지 않는다(합성 자료만)."""
import json
import os
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

from docfit_app.external_apps_download import ExtDlError
from docfit_app.file_rename_service import DEFAULT_RULESETS, FileRenameService
from tests.test_external_apps_download import PHOTO, InstallerTests, make_zip

try:
    import win32con
    import win32file
except ImportError:  # pragma: no cover - Windows 전용 시험
    win32file = None

MINE = [{"kind": "cleanup"}]


@contextmanager
def locked(path):
    """다른 프로그램이 공유 없이 연 상태(백신·동기화 도구)를 실제 파일 잠금으로 흉내 낸다."""
    handle = win32file.CreateFile(str(path), win32con.GENERIC_READ, 0, None, win32con.OPEN_EXISTING, 0, None)
    try:
        yield
    finally:
        handle.Close()


@contextmanager
def tofu_replace_fails():
    """tofu.json 으로 바꾸는 순간만 실패시킨다(받은 파일 옮기기는 그대로)."""
    real = os.replace

    def replace(source, target):
        if Path(target).name == "tofu.json":
            raise OSError("busy")
        return real(source, target)
    with mock.patch("os.replace", side_effect=replace):
        yield


class RulesetPreserveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.service = FileRenameService(self.tmp.name)
        self.folder = Path(self.tmp.name) / "file_rename"
        self.folder.mkdir()
        self.path = self.folder / "rulesets.json"

    def backups(self):
        return list(self.folder.glob("rulesets.json.broken-*"))

    def save(self, name="새 규칙"):
        return self.service.command("ruleset_save", {"name": name, "rules": MINE})

    def names(self, result):
        return [s["name"] for s in result["rulesets"]]

    def stored(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def test_missing_file_is_normal(self):
        result = self.service.command("ruleset_list")
        self.assertEqual(self.names(result), list(DEFAULT_RULESETS))
        self.assertNotIn("warning", result)
        saved = self.save()
        self.assertTrue(saved["ok"])
        self.assertNotIn("warning", saved)
        self.assertEqual(self.backups(), [])

    def test_damaged_file_is_copied_before_overwrite(self):
        original = '{"내 규칙": [{"kind": "cleanup"}], '.encode("utf-8")  # 잘린 파일
        self.path.write_bytes(original)
        listed = self.service.command("ruleset_list")
        self.assertIn("warning", listed)
        self.assertEqual(self.path.read_bytes(), original)  # 조회는 파일을 건드리지 않는다
        self.assertEqual(self.backups(), [])
        saved = self.save()
        self.assertTrue(saved["ok"])
        self.assertEqual([p.read_bytes() for p in self.backups()], [original])
        self.assertIn(self.backups()[0].name, saved["warning"])

    def test_non_object_and_bad_encoding_are_damaged(self):
        for original in (b"[1, 2]", "{\"규칙\": []}".encode("cp949")):
            for old in self.backups():
                old.unlink()
            self.path.write_bytes(original)
            self.assertIn("warning", self.service.command("ruleset_list"))
            self.assertTrue(self.save()["ok"])
            self.assertEqual([p.read_bytes() for p in self.backups()], [original])

    def test_one_bad_value_keeps_the_others(self):
        original = json.dumps({"내 규칙": MINE, "깨진 것": 5, "둘째": MINE}, ensure_ascii=False).encode("utf-8")
        self.path.write_bytes(original)
        listed = self.service.command("ruleset_list")
        self.assertEqual(self.names(listed), ["내 규칙", "둘째"])
        self.assertIn("warning", listed)
        self.assertTrue(self.save()["ok"])
        self.assertEqual(list(self.stored()), ["내 규칙", "둘째", "새 규칙"])
        self.assertEqual([p.read_bytes() for p in self.backups()], [original])

    def test_utf8_bom_is_read(self):
        self.path.write_bytes(b"\xef\xbb\xbf" + json.dumps({"mine": MINE}).encode("utf-8"))
        listed = self.service.command("ruleset_list")
        self.assertEqual(self.names(listed), ["mine"])
        self.assertNotIn("warning", listed)

    @unittest.skipIf(win32file is None, "pywin32 필요")
    def test_locked_file_is_never_overwritten(self):
        original = json.dumps({"내 규칙": MINE}, ensure_ascii=False).encode("utf-8")
        self.path.write_bytes(original)
        with locked(self.path):
            listed = self.service.command("ruleset_list")
            self.assertIn("warning", listed)
            saved = self.save()
            self.assertEqual(saved.get("code"), "RENAME_RULESETS_UNREADABLE")
            imported = self.service.command("ruleset_import", {"json": json.dumps(
                {"version": 1, "name": "가져옴", "rules": MINE})})
            self.assertEqual(imported.get("code"), "RENAME_RULESETS_UNREADABLE")
        self.assertEqual(self.path.read_bytes(), original)

    def test_read_failure_without_lock_is_never_overwritten(self):
        """읽기만 실패하고 바꾸기는 되는 경우(권한 등)에도 덮어쓰지 않는다."""
        original = json.dumps({"내 규칙": MINE}, ensure_ascii=False).encode("utf-8")
        self.path.write_bytes(original)
        denied = PermissionError("denied")
        with mock.patch.object(Path, "read_text", side_effect=denied), \
                mock.patch.object(Path, "read_bytes", side_effect=denied):
            for action, payload in (("ruleset_save", {"name": "n", "rules": MINE}),
                                    ("ruleset_delete", {"name": "내 규칙"})):
                self.assertFalse(self.service.command(action, payload)["ok"])
        self.assertEqual(self.path.read_bytes(), original)

    def test_no_save_when_copy_fails(self):
        original = b"{broken"
        self.path.write_bytes(original)
        with mock.patch("tempfile.mkstemp", side_effect=OSError("disk full")):
            self.assertEqual(self.save().get("code"), "RENAME_RULESETS_BACKUP_FAILED")
        self.assertEqual(self.path.read_bytes(), original)


class TofuPreserveTests(InstallerTests):
    """InstallerTests의 도우미를 쓰고, 물려받은 시험은 다시 돌리지 않는다(아래 load_tests)."""

    ASSET = "mongdangview-x64.zip"

    def tofu_path(self):
        return self.root / "tofu.json"

    def write_tofu(self, content):
        self.root.mkdir(parents=True, exist_ok=True)
        self.tofu_path().write_bytes(content if isinstance(content, bytes)
                                     else json.dumps(content).encode("utf-8"))
        return self.tofu_path().read_bytes()

    def assert_refused(self, original, code="TOFU_UNREADABLE"):
        with self.assertRaises(ExtDlError) as ctx:
            self.installer().install(PHOTO)
        self.assertEqual(ctx.exception.code, code)
        self.assertIn("tofu.json", ctx.exception.message)
        self.assertFalse((self.root / "mongdangview").exists())
        self.assertEqual(self.tofu_path().read_bytes(), original)

    def test_damaged_record_file_fails_closed(self):
        self.add_photo(sha=None)
        for content in (b'{"photo_album": {', b"[]", b""):
            self.assert_refused(self.write_tofu(content))

    def test_damaged_app_or_asset_record_fails_closed(self):
        self.add_photo(sha=None)
        for content in ({"photo_album": "x"},
                        {"photo_album": {self.ASSET: "x"}},
                        {"photo_album": {self.ASSET: {}}},
                        {"photo_album": {self.ASSET: {"sha256": None}}},
                        {"photo_album": {self.ASSET: {"sha256": "abc"}}}):
            with self.subTest(content=content):
                self.assert_refused(self.write_tofu(content))

    @unittest.skipIf(win32file is None, "pywin32 필요")
    def test_locked_record_fails_closed(self):
        self.add_photo(sha=None)
        original = self.write_tofu({"photo_album": {self.ASSET: {"sha256": "0" * 64}}})
        with locked(self.tofu_path()):
            with self.assertRaises(ExtDlError) as ctx:
                self.installer().install(PHOTO)
        self.assertEqual(ctx.exception.code, "TOFU_UNREADABLE")
        self.assertEqual(self.tofu_path().read_bytes(), original)

    def test_read_failure_fails_closed(self):
        self.add_photo(sha=None)
        original = self.write_tofu({"photo_album": {self.ASSET: {"sha256": "0" * 64}}})
        denied = PermissionError("denied")
        with mock.patch.object(Path, "read_text", side_effect=denied), \
                mock.patch.object(Path, "read_bytes", side_effect=denied):
            with self.assertRaises(ExtDlError):
                self.installer().install(PHOTO)
        self.assertEqual(self.tofu_path().read_bytes(), original)

    def test_bad_record_of_another_app_does_not_block_and_is_kept(self):
        self.add_photo(sha=None)
        other = {"outliner": "x", "photo_album": {"old.zip": 7}}
        self.write_tofu(other)
        self.installer().install(PHOTO)
        stored = json.loads(self.tofu_path().read_text(encoding="utf-8"))
        self.assertEqual(stored["outliner"], "x")
        self.assertEqual(stored["photo_album"]["old.zip"], 7)
        self.assertEqual(stored["photo_album"][self.ASSET]["sha256"], self.sha)

    def test_published_digest_install_keeps_unreadable_record(self):
        """공개 해시로 검증되는 설치는 계속하되 기록은 건드리지 않고 알린다."""
        self.add_photo()
        original = self.write_tofu(b"{broken")
        inst = self.installer()
        inst.start(PHOTO)
        state = inst.progress(PHOTO)
        self.assertTrue(state["ok"], state)
        self.assertIn("tofu.json", state["message"])
        self.assertEqual(self.tofu_path().read_bytes(), original)

    def test_published_mismatch_still_rejected(self):
        self.add_photo(sha="0" * 64)
        original = self.write_tofu(b"{broken")
        with self.assertRaises(ExtDlError) as ctx:
            self.installer().install(PHOTO)
        self.assertEqual(ctx.exception.code, "HASH_MISMATCH")
        self.assertEqual(self.tofu_path().read_bytes(), original)

    def test_first_hash_that_cannot_be_recorded_is_not_trusted(self):
        self.add_photo(sha=None)
        real_write = Path.write_text

        def write_text(path, *args, **kwargs):
            if path.name == "tofu.json":
                raise OSError("read only")
            return real_write(path, *args, **kwargs)
        with tofu_replace_fails(), mock.patch.object(Path, "write_text", write_text):
            with self.assertRaises(ExtDlError) as ctx:
                self.installer().install(PHOTO)
        self.assertEqual(ctx.exception.code, "TOFU_NOT_SAVED")
        self.assertFalse((self.root / "mongdangview").exists())

    def test_failed_write_keeps_old_record_and_no_temp_files(self):
        self.add_photo(sha=None)
        original = self.write_tofu({"outliner": {"a.zip": {"sha256": "1" * 64}}})
        with tofu_replace_fails():
            with self.assertRaises(ExtDlError):
                self.installer().install(PHOTO)
        self.assertEqual(self.tofu_path().read_bytes(), original)
        self.assertEqual([p.name for p in self.root.iterdir()], ["tofu.json"])

    def test_recorded_first_hash_still_rejects_changes(self):
        self.add_photo(sha=None)
        self.installer().install(PHOTO)
        original = self.tofu_path().read_bytes()
        self.add_photo(sha=None, body=make_zip({"NeeView.exe": b"tampered"}))
        with self.assertRaises(ExtDlError) as ctx:
            self.installer().install(PHOTO)
        self.assertEqual(ctx.exception.code, "HASH_MISMATCH")
        self.assertEqual(self.tofu_path().read_bytes(), original)


def load_tests(loader, tests, pattern):
    suite = unittest.TestSuite()
    suite.addTests(loader.loadTestsFromTestCase(RulesetPreserveTests))
    for name in loader.getTestCaseNames(TofuPreserveTests):
        if name in TofuPreserveTests.__dict__:
            suite.addTest(TofuPreserveTests(name))
    return suite


del InstallerTests
