"""SEARCHQ2: 앱 몽땅검색 '이름 찾기'의 초성 검색·조사 대체 검색과 결과 위 안내(합성 자료·가짜 파이프만).

규칙은 퀵몽땅검색(kfind, SEARCHQ1)과 같다. 공용 사례표 ``tests/fixtures/name_query_cases.json``의 ``korean``
절을 Rust(``ktm/tests/query_syntax.rs``)와 함께 읽는다.
"""
import json
from pathlib import Path
import unittest

import tests  # isolate all profile/settings access before importing services
from tests.test_file_name_index import FileSearchNamesIndexTest

KOREAN = json.loads((Path(__file__).parent / "fixtures" / "name_query_cases.json").read_text(encoding="utf-8"))["korean"]


def select(query, names):
    """앱이 하는 순서: 원래 질의로 찾고, 0건이면 조사를 뗀 질의로 다시 찾는다."""
    from docfit_core.timemachine import name_query
    parsed = name_query.parse(query, today=(2026, 11, 30))
    found = [n for n in names if parsed.matches_name(n.casefold(), is_dir=False)]
    if not found:
        relaxed = name_query.relaxed(parsed)
        if relaxed is not None:
            found = [n for n in names if relaxed.matches_name(n.casefold(), is_dir=False)]
    return found


class KoreanCasesTest(unittest.TestCase):
    def test_shared_korean_cases(self):
        names = [f["name"] for f in KOREAN["files"]]
        for query, want in KOREAN["cases"]:
            self.assertEqual(sorted(select(query, names)), sorted(want), query)

    def test_strip_particle_rules_match_kfind(self):
        from docfit_core.timemachine.korean_query import strip_particle
        cases = {"예산을": "예산", "쉼터를": "쉼터", "예산를": None, "쉼터을": None, "20개소로": "20개소",
                 "서울로": "서울", "기관으로": "기관", "현장에서는": "현장", "회의": None, "2026의": None,
                 "보고서": None, "주의": None}
        for word, stem in cases.items():
            self.assertEqual(strip_particle(word), stem, word)

    def test_single_consonant_and_plain_words_keep_the_old_meaning(self):
        from docfit_core.timemachine import name_query
        self.assertEqual(name_query.parse("ㅂ").words, ["ㅂ"])
        self.assertEqual(name_query.parse("ㅂ").initials, [])
        self.assertEqual(name_query.parse("예산 집행").words, ["예산", "집행"])
        parsed = name_query.parse("ㅂㄱㅅ 최종")
        self.assertEqual((parsed.words, [p.text for p in parsed.initials]), (["최종"], ["ㅂㄱㅅ"]))
        # 원래 질의가 맞으면 조사를 떼지 않는다(관계없는 낱말이 섞이지 않게).
        self.assertIsNone(name_query.relaxed(name_query.parse("보고서")))
        self.assertIsNone(name_query.relaxed(name_query.parse("보고서; 계획을")))

    def test_hint_wording(self):
        from docfit_core.timemachine import korean_query, name_query
        parsed = name_query.parse("예산을 편성")
        relaxed = name_query.relaxed(parsed)
        self.assertEqual(korean_query.search_hint(parsed, relaxed, ["주민참여예산 편성 보고.hwp"]),
                         "조사를 떼고 찾았어요: 예산 편성")
        parsed = name_query.parse("ㅂㄱㅅ")
        self.assertEqual(korean_query.search_hint(parsed, parsed, ["보고서.hwp"]), "초성으로 찾았어요")
        # 자모가 이름에 그대로 든 것만 나왔으면 초성 검색이 아니다.
        self.assertIsNone(korean_query.search_hint(parsed, parsed, ["ㅂㄱㅅ 메모.docx"]))
        plain = name_query.parse("보고서")
        self.assertIsNone(korean_query.search_hint(plain, plain, ["보고서.hwp"]))
        self.assertIsNone(korean_query.search_hint(parsed, parsed, []))

    def test_content_hint_compares_query_terms_with_engine_words(self):
        from docfit_core.timemachine.korean_query import content_hint
        self.assertEqual(content_hint(["예산을", "편성"], ["예산", "편성"]), "조사를 떼고 찾았어요: 예산 편성")
        self.assertIsNone(content_hint(["예산을"], ["예산을"]))
        self.assertIsNone(content_hint(["예산", "편성"], ["예산", "편성"]))
        self.assertIsNone(content_hint(["예산을"], []))


class ContentRowsTest(unittest.TestCase):
    """본문·위계 탭: 색인 서비스가 조사를 뗀 줄기로 찾은 응답을 화면 줄로 바꿀 때 강조·개수·안내가 줄기를 따른다."""

    def response(self, words):
        return {"generation": 1, "words": [{"text": w} for w in words], "dropped": [],
                "hits": [{"doc_key": "k", "path": "C:\\synthetic\\예산서.hwp", "count": 2, "level": 8,
                          "adjacent": False, "sentences": [{"para": 0, "start": 0, "len": 12},
                                                           {"para": 1, "start": 0, "len": 8}]}]}

    def rows(self, words):
        from docfit_core.timemachine.kfind_results import to_keyword_rows
        doc = {"name": "예산서.hwp", "crumbs": [], "paragraphs": [
            {"paragraph_index": 0, "body": "예산 편성 계획을 세운다", "location_label": None, "level": "body",
             "level_rank": 8},
            {"paragraph_index": 1, "body": "추가 예산 확보함", "location_label": None, "level": "body",
             "level_rank": 8}]}
        return to_keyword_rows(self.response(words), documents={"k": doc})

    def test_relaxed_words_drive_highlights_counts_and_hint(self):
        from types import SimpleNamespace
        from docfit_app.timemachine_service import TimemachineService
        from docfit_core.timemachine.content_search import ContentSearchIndex
        rows = self.rows(["예산", "편성"])
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["total_matches"], 2)
        self.assertEqual(len(row["locations"]), 2)
        self.assertEqual(row["snippet"][slice(*row["highlights"][0])], "예산")
        self.assertEqual(list(row["match_counts"]), ["예산", "편성"])
        fake = SimpleNamespace(content_index=ContentSearchIndex)
        self.assertEqual(TimemachineService._content_hint(fake, "예산의 편성", rows),
                         {"search_hint": "조사를 떼고 찾았어요: 예산 편성"})
        self.assertEqual(TimemachineService._content_hint(fake, "예산 편성", rows), {})
        self.assertEqual(TimemachineService._content_hint(fake, "예산의 편성", []), {})
        legacy = [dict(row, engine="legacy")]
        self.assertEqual(TimemachineService._content_hint(fake, "예산의 편성", legacy), {})


class FileSearchKoreanTest(FileSearchNamesIndexTest):
    """'이름 찾기' 명령: 본문 색인·파일명 색인 결과 모두 같은 규칙과 안내."""

    def setUp(self):
        super().setUp()
        for name in ("보고서.hwp", "보건소 운영계획.pdf", "주민참여예산 편성 보고.hwp", "ㅂㄱㅅ 메모.hwpx"):
            self.make(name)

    def test_initials_from_the_names_index(self):
        result = self.search("ㅂㄱㅅ")
        self.assertEqual(sorted(i["name"] for i in result["items"]),
                         ["ㅂㄱㅅ 메모.hwpx", "보건소 운영계획.pdf", "보고서.hwp"])
        self.assertEqual(result["search_hint"], "초성으로 찾았어요")
        self.assertNotIn("query_notice", result)
        # 파일명 색인에 초성 낱말을 그대로 보낸다(서비스도 초성으로 찾는다).
        self.assertTrue(any("ㅂㄱㅅ" in r["text"] for r in self.names.requests), self.names.requests)
        self.assertEqual(self.names_of("보고ㅅ"), ["보고서.hwp"])

    def test_particle_fallback_from_the_names_index(self):
        result = self.search("보고서의")
        self.assertEqual([i["name"] for i in result["items"]], ["보고서.hwp"])
        self.assertEqual(result["search_hint"], "조사를 떼고 찾았어요: 보고서")
        result = self.search("예산을 편성")
        self.assertEqual([i["name"] for i in result["items"]], ["주민참여예산 편성 보고.hwp"])
        self.assertEqual(result["search_hint"], "조사를 떼고 찾았어요: 예산 편성")

    def test_no_hint_or_fallback_when_not_needed(self):
        result = self.search("보고서")
        self.assertEqual([i["name"] for i in result["items"]], ["보고서.hwp"])
        self.assertNotIn("search_hint", result)
        result = self.search("예산를")
        self.assertEqual(result["items"], [])
        self.assertNotIn("search_hint", result)

    def test_content_index_rows_follow_the_same_rules(self):
        self.names.error = "names index unavailable"
        indexed = self.make("나 보고서 정리.txt", "보고서 정리".encode("utf-8"), listed=False)
        self.index(indexed)
        result = self.search("ㅂㄱㅅ ext:txt")
        self.assertEqual([i["name"] for i in result["items"]], ["나 보고서 정리.txt"])
        self.assertEqual(result["search_hint"], "초성으로 찾았어요")
        result = self.search("정리를")
        self.assertEqual([i["name"] for i in result["items"]], ["나 보고서 정리.txt"])
        self.assertEqual(result["search_hint"], "조사를 떼고 찾았어요: 정리")


# 가져온 원래 시험이 이 모듈에서 다시 돌지 않게 한다.
for _name in [n for n in dir(FileSearchNamesIndexTest) if n.startswith("test_")]:
    setattr(FileSearchKoreanTest, _name, None)
del FileSearchNamesIndexTest

if __name__ == "__main__":
    unittest.main()
