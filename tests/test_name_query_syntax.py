"""QSYNTAX1: 몽땅검색 '이름 찾기'의 파일 이름 검색 문법(가짜 파이프·합성 자료만)."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import time
import unittest

import tests  # isolate all profile/settings access before importing services
from tests.test_file_name_index import FileSearchNamesIndexTest

CASES = json.loads((Path(__file__).parent / "fixtures" / "name_query_cases.json").read_text(encoding="utf-8"))


def noon(day):
    return datetime(2026, 11, day, 12, tzinfo=timezone.utc).timestamp()


class NameQueryCasesTest(unittest.TestCase):
    """서비스(Rust, ktm/tests/query_syntax.rs)와 같은 사례표."""

    def test_shared_cases(self):
        from docfit_core.timemachine import name_query
        today = tuple(CASES["today"])
        for query, want in CASES["cases"]:
            parsed = name_query.parse(query, today=today)
            self.assertIsNone(parsed.error, query)
            found = [f["name"] for f in CASES["files"]
                     if parsed.matches(f["name"].casefold(), is_dir=False, size=f["size"], mtime=noon(f["day"]))]
            self.assertEqual(sorted(found), sorted(want), query)

    def test_unsupported_syntax(self):
        from docfit_core.timemachine import name_query
        for query in CASES["errors"]:
            error = name_query.parse(query).error
            self.assertTrue(error and error.startswith("검색 문법: "), f"{query}: {error}")

    def test_plain_words_keep_the_old_meaning(self):
        from docfit_core.timemachine import name_query
        for query in ("예산 집행", "-초안", "(최종) ★", "*", "??", "|", "R&D", "docs\\plan"):
            parsed = name_query.parse(query)
            self.assertEqual((parsed.extended, parsed.words), (False, query.casefold().split()), query)

    def test_unknown_values_do_not_match(self):
        from docfit_core.timemachine import name_query
        parsed = name_query.parse("size:>=0")
        self.assertFalse(parsed.matches("a.txt", is_dir=False, size=None, mtime=None))
        self.assertFalse(parsed.matches("a", is_dir=True, size=10, mtime=None))
        self.assertFalse(name_query.parse("dm:2026").matches("a.txt", is_dir=False, size=1, mtime=None))


class FileSearchSyntaxTest(FileSearchNamesIndexTest):
    """'이름 찾기' 명령: 파일명 색인에서 보태는 줄도 같은 문법으로 거른다."""

    syntax = 2

    def setUp(self):
        super().setUp()
        fake = self.names
        opener = self.client._opener

        def versioned(name):
            pipe = opener(name)
            write = pipe.write

            def patched(data):
                written = write(data)
                raw = pipe.reply.getvalue()
                value = json.loads(raw[4:].decode("utf-8"))
                if value.get("ok") and self.syntax:
                    value["result"]["syntax"] = self.syntax
                body = json.dumps(value).encode("utf-8")
                pipe.reply = type(pipe.reply)(len(body).to_bytes(4, "little") + body)
                return written

            pipe.write = patched
            return pipe

        self.assertIs(opener, fake)
        self.client._opener = versioned

    def texts(self):
        return [r["text"] for r in self.names.requests]

    def test_wildcard_or_and_size(self):
        self.make("가 계획.hwpx", b"x" * 2048)
        self.make("나 계획.pdf", b"x")
        self.make("다 결산.hwp", b"x" * 4096)
        self.assertEqual(self.names_of("*.hwpx"), ["가 계획.hwpx"])
        self.assertEqual(self.names_of("(결산|나)"), ["나 계획.pdf", "다 결산.hwp"])
        result = self.search("size:>1kb 계획")
        self.assertEqual([i["name"] for i in result["items"]], ["가 계획.hwpx"])
        self.assertIn("크기", result["query_notice"])
        self.assertEqual(self.names_of("ext:pdf 계획"), ["나 계획.pdf"])
        self.assertTrue(any("*.hwpx" in text for text in self.texts()), self.texts())
        self.assertTrue(any("결산|나" in text for text in self.texts()), self.texts())

    def test_date_condition(self):
        self.make("새 계획.hwpx")
        self.make("옛 계획.hwpx", mtime=time.time() - 40 * 86400)
        self.assertEqual(self.names_of("계획 dm:오늘"), ["새 계획.hwpx"])

    def test_local_sources_use_the_same_syntax(self):
        indexed = self.make("색인 계획.txt", b"synthetic", listed=False)
        self.index(indexed)
        self.assertEqual(self.names_of("*.txt"), ["색인 계획.txt"])
        self.assertEqual(self.names_of("(색인|없음)"), ["색인 계획.txt"])
        self.assertEqual(self.names_of("size:>1gb"), [])

    def test_unsupported_syntax_is_explained(self):
        self.make("content 계획.hwpx")
        before = len(self.names.requests)
        result = self.search("content:계획")
        self.assertEqual(result["items"], [])
        self.assertTrue(result["query_notice"].startswith("검색 문법: "), result)
        self.assertEqual(len(self.names.requests), before)

    def test_old_service_is_not_used_for_the_extended_syntax(self):
        self.syntax = 0
        self.make("가 계획.hwpx")
        result = self.search("*.hwpx")
        self.assertEqual((result["items"], result["names_index"]), ([], "outdated"))
        self.assertIn("예전 버전", result["query_notice"])
        plain = self.search("계획")
        self.assertEqual(([i["name"] for i in plain["items"]], plain["names_index"]), (["가 계획.hwpx"], "ok"))
        self.assertNotIn("query_notice", plain)


class ExtraFolderSyntaxTest(unittest.TestCase):
    def test_memory_listing_uses_the_same_syntax(self):
        from docfit_app.extra_name_folders import ExtraNameFolders
        from docfit_core.timemachine import name_query
        folders = ExtraNameFolders.__new__(ExtraNameFolders)
        root = os.path.abspath("synthetic-share")
        now = time.time()
        entries = [("가 계획.hwpx", "가 계획.hwpx", root, False, 2048, now),
                   ("나 계획.pdf", "나 계획.pdf", root, False, 1, now),
                   ("계획 폴더", "계획 폴더", root, True, None, now)]
        folders._snapshot = lambda: [(root, entries, False)]

        def found(query):
            parsed = name_query.parse(query)
            rows, _ = folders.search(parsed.words, extensions=["hwpx", "pdf"], query=parsed)
            return [r["name"] for r in rows]

        self.assertEqual(found("*.hwpx"), ["가 계획.hwpx"])
        self.assertEqual(found("size:>1kb"), ["가 계획.hwpx"])
        self.assertEqual(found("(나|폴더)"), ["계획 폴더", "나 계획.pdf"])


class TimelineSyntaxTest(unittest.TestCase):
    """'이름 찾기' 기본 화면(타임라인 목록·달력)의 이름 조건."""

    def setUp(self):
        from docfit_core.timemachine.store import Store
        self.store = Store(":memory:")
        self.addCleanup(self.store.close)
        self.root = os.path.abspath("synthetic-root")
        self.now = time.time()
        rows = [("가 계획.hwpx", 4096), ("나 계획.pdf", 10), ("다 결산_안.hwp", 9000)]
        self.store.upsert_many([
            {"path": os.path.join(self.root, name), "root": self.root, "name": name, "kind": "hwp", "size": size,
             "mtime": self.now, "ctime": self.now, "work_time": self.now, "flags": []} for name, size in rows])

    def names(self, query):
        return sorted(r["name"] for r in self.store.range(self.now - 60, self.now + 60, query=query))

    def test_extended_syntax(self):
        self.assertEqual(self.names("*.hwpx"), ["가 계획.hwpx"])
        self.assertEqual(self.names("(결산|나)"), ["나 계획.pdf", "다 결산_안.hwp"])
        self.assertEqual(self.names("size:>1kb 계획"), ["가 계획.hwpx"])
        self.assertEqual(self.names("dm:오늘 ext:pdf"), ["나 계획.pdf"])
        self.assertEqual(self.names("content:계획"), [])
        self.assertEqual(sum(v["total"] for v in self.store.day_counts(
            datetime.fromtimestamp(self.now).year, datetime.fromtimestamp(self.now).month, query="*.pdf").values()), 1)

    def test_plain_query_is_still_one_phrase(self):
        self.assertEqual(self.names("가 계획"), ["가 계획.hwpx"])
        self.assertEqual(self.names("계획 가"), [])
        self.assertEqual(self.names("결산_"), ["다 결산_안.hwp"])


class TimelineNoticeTest(FileSearchNamesIndexTest):
    def test_range_explains_unsupported_syntax(self):
        now = time.time()
        payload = {"start": now - 60, "end": now + 60}
        for query, head in (("content:x", "검색 문법: "), ("size:>1", "크기")):
            response = self.service.command("range", {**payload, "query": query})
            self.assertTrue(response["ok"], response)
            self.assertTrue(response["query_notice"].startswith(head), response)
        self.assertNotIn("query_notice", self.service.command("range", {**payload, "query": "계획"}))


# 가져온 원래 시험이 이 모듈에서 다시 돌지 않게 한다.
for _name in [n for n in dir(FileSearchNamesIndexTest) if n.startswith("test_")]:
    setattr(FileSearchSyntaxTest, _name, None)
    setattr(TimelineNoticeTest, _name, None)
del FileSearchNamesIndexTest

if __name__ == "__main__":
    unittest.main()
