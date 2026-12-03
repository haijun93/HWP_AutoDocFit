"""RTNAMES1: 몽땅검색 '이름 찾기'가 kfind 파일명 색인도 조회한다(가짜 파이프·합성 자료만)."""
import io
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tests  # isolate all profile/settings access before importing services
from docfit_app.kfind_client import KfindClient
from docfit_app.timemachine_service import TimemachineService


class FakeAgent:
    def running(self): return False
    def status_file(self): return None
    def request(self, command, **payload):
        return {"ok": True, "settings": {}}


class FakeNames:
    """KFS1 틀(u32 길이 + JSON)을 말하는 가짜 파일명 색인. 이름 일치는 앱이 다시 보므로 거르지 않는다."""

    def __init__(self):
        self.entries, self.requests, self.error, self.hang = [], [], None, None
        self.total = None

    def add(self, path, is_dir=False):
        self.entries.append({"name": path.name, "dir": str(path.parent), "is_dir": is_dir,
                             "size": None, "mtime": None})

    def __call__(self, name):
        fake = self

        class Pipe:
            def __enter__(self): return self
            def __exit__(self, *args): return False

            def write(self, data):
                request = json.loads(bytes(data[4:]).decode("utf-8"))
                fake.requests.append(request)
                if request["command"] != "names_query":
                    value = {"ok": False, "error": "unexpected command"}
                elif fake.error:
                    value = {"ok": False, "error": fake.error}
                else:
                    folders = request["text"].endswith("folder:")
                    items = [e for e in fake.entries if e["is_dir"] == folders]
                    value = {"ok": True, "result": {"id": request["id"], "items": items,
                                                    "total": fake.total or len(items)}}
                body = json.dumps(value).encode("utf-8")
                self.reply = io.BytesIO(struct.pack("<I", len(body)) + body)
                return len(data)

            def flush(self): pass

            def read(self, size):
                if fake.hang is not None:
                    fake.hang.wait(10)
                    return b""
                return self.reply.read(size)

        return Pipe()


class FileSearchNamesIndexTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        base = Path(self.temp.name)
        self.root = base / "조사 폴더"
        self.root.mkdir()
        self.outside = base / "바깥"
        self.outside.mkdir()
        self.names = FakeNames()
        self.opened = []
        self.client = KfindClient(r"\\.\pipe\rtnames1-fake", opener=self.names)
        self.service = TimemachineService(base / "설정", db_path=base / "timeline.db", agent=FakeAgent(),
                                          thumb_dir=base / "thumbs", kfind_client=self.client,
                                          opener=self.opened.append)
        self.assertTrue(self.service.command(
            "settings_set", {"roots": [str(self.root)], "time_mode": "max", "enabled": False})["ok"])

    def tearDown(self):
        if self.names.hang is not None:
            self.names.hang.set()
        self.service.close()
        self.temp.cleanup()

    def make(self, relative, data=b"abc", *, listed=True, base=None, mtime=None):
        path = (base or self.root) / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        if mtime is not None:
            os.utime(path, (mtime, mtime))
        if listed:
            self.names.add(path)
        return path

    def folder(self, relative):
        path = self.root / relative
        path.mkdir(parents=True, exist_ok=True)
        self.names.add(path, is_dir=True)
        return path

    def index(self, path):
        self.assertTrue(self.service.command("content_index", {"path": str(path)})["ok"])

    def search(self, query="계획", **payload):
        result = self.service.command("file_search", {"query": query, **payload})
        self.assertTrue(result["ok"], result)
        return result

    def names_of(self, query="계획", **payload):
        return [item["name"] for item in self.search(query, **payload)["items"]]

    def test_new_file_and_folder_appear_before_content_indexing(self):
        folder = self.folder("나 계획 묶음")
        path = self.make("가 계획.hwpx", b"12345")
        result = self.search()
        self.assertEqual(result["names_index"], "ok")
        self.assertEqual([i["name"] for i in result["items"]], [folder.name, path.name])
        folder_row, file_row = result["items"]
        self.assertEqual(set(file_row), {"path", "name", "size", "mtime", "extension", "folder", "kind"})
        self.assertEqual(set(folder_row), set(file_row) | {"is_dir"})
        self.assertEqual((file_row["path"], file_row["size"], file_row["extension"], file_row["kind"]),
                         (str(path), 5, "hwpx", "hwp"))
        self.assertAlmostEqual(file_row["mtime"], path.stat().st_mtime, places=3)
        self.assertEqual(file_row["folder"], str(self.root))
        self.assertEqual((folder_row["kind"], folder_row["is_dir"], folder_row["size"]), ("folder", True, None))
        for row in result["items"]:
            self.assertEqual(self.service.command("open", {"path": row["path"]}), {"ok": True})
        self.assertEqual(self.opened, [str(folder), str(path)])

    def test_indexed_and_names_rows_are_merged_once_folders_first_within_limit(self):
        indexed = self.make("묶음/b 계획.txt")
        self.index(indexed)
        self.folder("묶음")
        self.folder("z 계획 폴더")
        self.make("a 계획.txt")
        self.make("c 계획.txt")
        # 같은 파일이 대소문자만 다르게 두 번 와도 한 줄이다.
        self.names.entries.append({"name": "C 계획.txt".replace("C", "c"), "dir": str(self.root).upper(),
                                   "is_dir": False, "size": None, "mtime": None})
        self.assertEqual(self.names_of(), ["z 계획 폴더", "a 계획.txt", "b 계획.txt", "c 계획.txt"])
        self.assertEqual(self.names_of(limit=3), ["z 계획 폴더", "a 계획.txt", "b 계획.txt"])
        self.assertEqual(self.names_of(limit=1), ["z 계획 폴더"])

    def test_roots_and_exclusion_rules_apply_to_names_rows(self):
        kept = self.make("계획.txt")
        self.make("계획 바깥.txt", base=self.outside)
        self.make("AppData/계획 앱자료.txt")
        self.make(".git/계획 저장소.txt")
        self.make("#ieee 계획.txt".replace("#ieee", "#ieeee"))
        self.make("~$계획.txt")
        self.make("계획.tmp")
        self.make("계획.exe")
        self.make("계획 그림.png")       # 적용 확장자 설정에 없다.
        self.make("다른 이름.txt")        # 검색어가 이름에 없다.
        self.names.add(self.root / "계획 지워짐.txt")
        folder = self.folder("계획 묶음")
        self.folder("AppData/계획 앱폴더")          # 제외 폴더 아래의 폴더
        self.names.add(self.outside, is_dir=True)
        names = self.names_of()
        self.assertEqual(names, [folder.name, kept.name])

    def test_period_filter_uses_disk_times_not_missing_index_times(self):
        old = self.make("계획 옛것.txt", mtime=1_600_000_000)
        new = self.make("계획 새것.txt")
        start = time.time() - 3600
        self.assertEqual(self.names_of(start=start, end=time.time() + 3600), [new.name])
        self.assertEqual(self.names_of(start=1_500_000_000, end=start), [old.name])

    def test_kind_filter_applies_to_both_sources(self):
        self.index(self.make("계획 색인.txt"))
        self.make("계획 새글.txt")
        self.make("계획 한글.hwpx")
        self.folder("계획 폴더")
        self.assertEqual(self.names_of(kinds=["hwp"]), ["계획 한글.hwpx"])
        asked = [r["text"] for r in self.names.requests]
        self.assertTrue(asked and all("ext:hwpx,hwp" in t or "ext:hwp,hwpx" in t for t in asked), asked)
        self.assertEqual(self.names_of(kinds=["doc"]), ["계획 새글.txt", "계획 색인.txt"])
        self.assertEqual(self.service.command("file_search", {"query": "계획", "kinds": ["x"]})["code"],
                         "INVALID_INPUT")

    def test_typed_symbols_never_become_names_query_syntax(self):
        # 낱말 앞의 -·! 는 제외(QMINUS1)라 낱말 가운데에 둔다.
        path = self.make("예-계획;ext.txt")
        self.assertEqual(self.names_of('예-계획;ext "'.rstrip(' "')), [path.name])
        for request in self.names.requests:
            terms = request["text"].split(" path:")[0]
            self.assertEqual(terms, "예계획ext")

    def asked_terms(self, query):
        """파일명 색인에 보낸 낱말 부분(path: 앞)."""
        self.names.requests.clear()
        self.search(query)
        terms = {request["text"].split(" path:")[0] for request in self.names.requests}
        self.assertLessEqual(len(terms), 1, terms)
        return terms.pop() if terms else None

    def test_symbol_only_words_are_sent_quoted_and_found_before_content_indexing(self):
        bracket = self.make("(1) 계획.txt")
        under = self.make("예산_집행.txt")
        star = self.make("★ 보고.txt")
        for query, path in (("(", bracket), ("_", under), ("★", star)):
            with self.subTest(query=query):
                result = self.search(query)
                self.assertEqual(result["names_index"], "ok", result)
                self.assertEqual([i["name"] for i in result["items"]], [path.name])
        self.assertEqual(self.names_of("계획 ("), [bracket.name])
        self.assertEqual(self.names_of("보고 ("), [])

    def test_symbol_words_keep_their_characters_without_becoming_operators(self):
        for query, terms in (
                ("(", '"("'),
                ("_", '"_"'),
                (";", '";"'),
                ("-", '"-"'),
                ("!", '"!"'),
                # 앞에 -·! 가 붙은 낱말은 제외(QMINUS1). 찾을 낱말로 보내지 않고 받은 뒤에 거른다.
                ("--", ""),
                ("!(", ""),
                ("-_-", ""),
                ("(\\)", '"("'),        # 이름에 올 수 없는 글자(경로 구분자·따옴표)는 빼고 한 조각만
                ('"(', '"("'),
                ("계획 _", '계획 "_"'),
                ("계획 -초안", "계획"),
                # 글자·숫자가 없으면 일부 기호를 빼고 보내지 않는다(색인이 글자 그대로 찾는다).
                ("★_★", '"★_★"'),
                ("예산★_", "예산★"),
        ):
            with self.subTest(query=query):
                self.assertEqual(self.asked_terms(query), terms)

    def test_words_that_cannot_be_in_a_name_are_not_asked(self):
        for query in ('"', "\\", "/", '""'):
            with self.subTest(query=query):
                self.assertIsNone(self.asked_terms(query))

    def test_symbol_only_root_folders_do_not_become_literal_path_conditions(self):
        root = Path(self.temp.name) / "★_★" / "___" / "자료★"
        root.mkdir(parents=True)
        self.assertTrue(self.service.command(
            "settings_set", {"roots": [str(root)], "time_mode": "max", "enabled": False})["ok"])
        path = self.make("계획.txt", base=root)
        self.assertEqual(self.names_of(), [path.name])
        scope = self.names.requests[0]["text"].split(" path:")[1]
        for part in scope.removesuffix(" folder:").split(" file:")[0].split("\\"):
            self.assertTrue(any(c.isalnum() for c in part), scope)

    def test_missing_service_returns_indexed_rows_not_zero(self):
        indexed = self.make("계획 색인.txt", listed=False)
        self.index(indexed)

        def missing(name):
            raise FileNotFoundError(name)

        self.client._opener = missing
        result = self.search()
        self.assertEqual([i["name"] for i in result["items"]], [indexed.name])
        self.assertEqual(result["names_index"], "unavailable")

    def test_building_index_does_not_disturb_content_search_connection(self):
        indexed = self.make("계획 색인.txt", listed=False)
        self.index(indexed)
        self.names.error = "names index unavailable (building)"
        before = self.client.state()
        result = self.search()
        self.assertEqual(result["names_index"], "unavailable")
        self.assertEqual([i["name"] for i in result["items"]], [indexed.name])
        self.assertEqual(self.client.state(), before)
        self.assertEqual({r["command"] for r in self.names.requests}, {"names_query"})

    def test_slow_service_is_abandoned_quickly(self):
        indexed = self.make("계획 색인.txt")
        self.index(indexed)
        self.names.hang = threading.Event()
        started = time.monotonic()
        result = self.search()
        self.assertLess(time.monotonic() - started, 2.0)
        self.assertEqual([i["name"] for i in result["items"]], [indexed.name])
        self.assertEqual(result["names_index"], "unavailable")

    def test_slow_disk_check_is_abandoned_quickly(self):
        self.make("계획 새글.txt")
        release = threading.Event()
        real_lstat = os.lstat

        def slow(path, *args, **kwargs):
            if threading.current_thread().name == "file-name-index":
                release.wait(10)
            return real_lstat(path, *args, **kwargs)

        try:
            with patch("docfit_app.file_name_index.os.lstat", side_effect=slow):
                started = time.monotonic()
                result = self.search()
                self.assertLess(time.monotonic() - started, 2.0)
            self.assertEqual((result["items"], result["names_index"]), ([], "unavailable"))
        finally:
            release.set()

    def test_truncated_answer_is_reported_partial(self):
        self.make("계획.txt")
        self.names.total = 5000
        self.assertEqual(self.search()["names_index"], "partial")

    def test_no_roots_or_legacy_engine_never_asks(self):
        self.make("계획.txt")
        self.service._settings["search_engine"] = "legacy"
        self.assertEqual(self.search()["names_index"], "skipped")
        self.service._settings["search_engine"] = "kfind"
        self.service._settings["roots"] = []
        self.assertEqual(self.search()["names_index"], "skipped")
        self.assertEqual(self.names.requests, [])

    def test_names_rows_are_built_without_reading_file_contents(self):
        self.make("계획.txt")
        real_open = open

        def guarded(file, *args, **kwargs):
            if str(file).startswith(str(self.root)):
                raise AssertionError(f"file content opened: {file}")
            return real_open(file, *args, **kwargs)

        with patch("builtins.open", side_effect=guarded), patch("io.open", side_effect=guarded):
            self.assertEqual(self.names_of(), ["계획.txt"])


@unittest.skipUnless(os.name == "nt" and os.environ.get("KFIND_TEST_EXE"),
                     "explicit synthetic kfind build required")
class RealKfindFileSearchTest(unittest.TestCase):
    """시험용 kfind(--user, 전용 파이프·색인 위치): 만들고 곧바로 이름으로 찾는다(본문 색인 없음).

    사용자 모드는 USN 을 따라가지 않으므로 파일을 만든 뒤 names_build 를 부른다(서비스의 실시간 반영 대신).
    """

    def test_created_files_are_found_right_away(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            indexed_root = base / "My Docs (v1.2)"
            root = indexed_root / "업무-자료"          # 조사 폴더가 색인 폴더보다 아래인 경우
            (root / "하위" / "계획 모음").mkdir(parents=True)
            pipe = rf"\\.\pipe\rtnames1-test-{uuid.uuid4().hex}"
            server = subprocess.Popen(
                [os.environ["KFIND_TEST_EXE"], "--user", "--no-auto-names",
                 "--pipe-name", pipe, "--index-root", str(base / "index")],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            client = KfindClient(pipe)
            service = TimemachineService(base / "설정", db_path=base / "timeline.db", agent=FakeAgent(),
                                         thumb_dir=base / "thumbs", kfind_client=client)
            try:
                self.assertTrue(service.command(
                    "settings_set", {"roots": [str(root)], "time_mode": "max", "enabled": False})["ok"])
                made = [root / "하위" / "예산_집행 계획 (최종).hwpx", root / "계획.txt"]
                for path in made:
                    path.write_bytes(b"synthetic")
                (indexed_root / "계획 바깥.txt").write_bytes(b"synthetic")

                def ask(request):
                    return client._exchange(request, time.monotonic() + 2)

                deadline = time.monotonic() + 20
                while True:
                    try:
                        ask({"command": "names_build", "roots": [str(indexed_root)]})
                        break
                    except OSError:
                        self.assertLess(time.monotonic(), deadline)
                        time.sleep(0.1)
                while ask({"command": "names_status"})["state"] != "ready":
                    self.assertLess(time.monotonic(), deadline)
                    time.sleep(0.05)

                result = service.command("file_search", {"query": "계획", "start": time.time() - 3600,
                                                         "end": time.time() + 3600})
                self.assertEqual(result["names_index"], "ok", result)
                self.assertEqual([i["name"] for i in result["items"]],
                                 ["계획 모음", "계획.txt", "예산_집행 계획 (최종).hwpx"])
                self.assertEqual({i["path"] for i in result["items"][1:]}, {str(p) for p in made})
                narrowed = service.command("file_search", {"query": "예산_집행 (최종)", "kinds": ["hwp"]})
                self.assertEqual([i["name"] for i in narrowed["items"]], [made[0].name])

                def found(text):
                    answer = ask({"command": "names_query", "id": 1, "limit": 100,
                                  "text": f'{text} path:{indexed_root.name.replace(" ", "")[:2]}'})
                    return sorted(i["name"] for i in answer["items"])

                def listed(query):
                    answer = service.command("file_search", {"query": query})
                    self.assertEqual(answer["names_index"], "ok", answer)
                    return [i["name"] for i in answer["items"]]

                # 실제 kfind: 기호만 입력해도 그 글자가 든 이름만(전 항목이 아니다).
                for query in ("(", "_", "( )", "_ 계획"):
                    self.assertEqual(listed(query), [made[0].name], query)
                self.assertEqual(listed("★"), [])
                self.assertEqual(found("_"), [made[0].name])
                self.assertEqual(found('"("'), [made[0].name])
            finally:
                service.close()
                server.kill()
                server.wait(timeout=10)


if __name__ == "__main__":
    unittest.main()
