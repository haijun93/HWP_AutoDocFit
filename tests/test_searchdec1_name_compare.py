"""SEARCHDEC1: 앱 몽땅검색 '이름 찾기'의 공백·기호·한자 비교를 퀵몽땅검색(kfind/names)과 맞춘다(합성 자료만).

공용 사례표 ``tests/fixtures/name_query_cases.json``의 ``compare`` 절을 Rust(``ktm/tests/query_syntax.rs``의
``shared_compare_cases_match_the_app``)와 함께 읽는다. 결과 집합만 본다(순서는 이번에 바꾸지 않음).
"""
import json
import os
from pathlib import Path
import unicodedata
import unittest

import tests  # isolate all profile/settings access before importing services  # noqa: F401

COMPARE = json.loads((Path(__file__).parent / "fixtures" / "name_query_cases.json").read_text(encoding="utf-8"))["compare"]
ROOT = "Z:\\합성"


def folded(name):
    """앱이 이름을 비교하기 전에 만드는 꼴(NFC → casefold)."""
    return unicodedata.normalize("NFC", name).casefold()


class SharedCompareCasesTest(unittest.TestCase):
    def test_shared_compare_cases(self):
        from docfit_core.timemachine import name_query
        names = [f["name"] for f in COMPARE["files"]]
        self.assertGreaterEqual(len(COMPARE["cases"]), 20)
        for query, want in COMPARE["cases"]:
            parsed = name_query.parse(query, today=(2026, 11, 30))
            self.assertIsNone(parsed.error, query)
            found = [n for n in names if parsed.matches(folded(n), is_dir=False, size=1000, mtime=None)]
            self.assertEqual(sorted(found), sorted(want), query)

    def test_plain_words_still_parse_as_before(self):
        """낱말 해석(보내는 낱말·강조)은 그대로이고 비교만 비교형으로 한다."""
        from docfit_core.timemachine import name_query
        parsed = name_query.parse("주민참여예산편성 (최종)")
        self.assertEqual((parsed.extended, parsed.words), (False, ["주민참여예산편성", "(최종)"]))
        self.assertTrue(parsed.matches_name(folded("주민참여예산 편성 회의록 (최종).hwp"), is_dir=False))

    def test_folder_words_in_path_use_the_same_comparison(self):
        from docfit_core.timemachine import name_query
        parsed = name_query.parse("path:주민참여예산 보고")
        self.assertTrue(parsed.matches_name("보고.hwp", is_dir=False, parent="Z:\\합성\\주민참여 예산(2026)"))
        self.assertFalse(parsed.matches_name("보고.hwp", is_dir=False, parent="Z:\\합성\\주민 예산"))


class AppNameSearchTest(unittest.TestCase):
    """앱의 '이름 찾기' 출처마다 같은 비교를 쓰는지(본문 색인 이름 목록·추가 폴더·파일명 색인 받은 뒤 거르기)."""

    def cases(self):
        return [(q, sorted(w)) for q, w in COMPARE["cases"] if "ext:" not in q]

    def test_content_index_name_list(self):
        from docfit_core.timemachine.content_search import ContentSearchIndex
        index = ContentSearchIndex(":memory:")
        self.addCleanup(index.close)
        rows = [(os.path.abspath(f"{ROOT}\\{f['name']}"), f["size"], 1767225600.0, f["name"],
                 os.path.splitext(f["name"])[1].lstrip(".").lower()) for f in COMPARE["files"]]
        index.db.executemany("INSERT INTO content_meta(path,size,mtime,name,extension) VALUES(?,?,?,?,?)", rows)
        index.db.commit()
        for query, want in self.cases():
            got = sorted(unicodedata.normalize("NFC", r["name"]) for r in index.search_files(query, include_folders=False))
            self.assertEqual(got, [unicodedata.normalize("NFC", n) for n in want], query)

    def test_extra_folders(self):
        from docfit_app.extra_name_folders import ExtraNameFolders
        from docfit_core.timemachine import name_query
        index = ExtraNameFolders(start_thread=False)
        entries = tuple((folded(f["name"]), f["name"], ROOT, False, f["size"], 1767225600.0) for f in COMPARE["files"])
        index._snapshot = lambda: [(ROOT, entries, False)]
        extensions = sorted({os.path.splitext(f["name"])[1].lstrip(".").lower() for f in COMPARE["files"]})
        for query, want in self.cases():
            parsed = name_query.parse(query)
            rows, _ = index.search(parsed.words, query=parsed, extensions=extensions)
            got = sorted(r["name"] for r in rows)
            self.assertEqual(got, sorted(unicodedata.normalize("NFC", n) for n in want), query)

    def test_names_service_rows_are_kept_after_the_app_filter(self):
        """파일명 색인(비교형으로 찾음)이 준 줄을 앱이 다시 거를 때 버리지 않는다."""
        from docfit_app import file_name_index
        from docfit_core.timemachine import name_query
        accept = file_name_index._Filter(name_query.parse("주민참여예산편성"), [ROOT], ["hwp"], None, None, None, ())
        item = {"name": "주민참여예산 편성 보고.hwp", "dir": ROOT, "is_dir": False}
        # 같은 판정(이름 조건)을 거친 뒤에야 디스크 속성을 본다: 합성 경로라 lstat 에서 None 이 되는 것이 정상.
        self.assertTrue(accept.query.matches_name(folded(item["name"]), is_dir=False, parent=ROOT))
        self.assertIsNone(accept.row(item))


if __name__ == "__main__":
    unittest.main()
