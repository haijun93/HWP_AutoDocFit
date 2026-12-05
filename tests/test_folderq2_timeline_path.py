"""FOLDERQ2: 타임라인 목록(store.range·달력·시간대 막대)의 이름 검색도 폴더 이름을 함께 찾는다(합성 자료만).

보통 입력은 낱말마다 항목 이름이나 조사 폴더 아래 폴더 이름에 있으면 맞는다(경로 일치, FOLDERQ1 과 같은 규칙).
큰따옴표로 감싼 입력은 구절 하나. 이름에 직접 맞은 파일이 앞, 경로 일치는 뒤(각각 시간순).
"""
from datetime import date, datetime, timezone
import json
import os
from pathlib import Path
import time
import unicodedata
import unittest

import tests  # isolate all profile/settings access before importing services

CASES = json.loads((Path(__file__).parent / "fixtures" / "name_query_cases.json").read_text(encoding="utf-8"))


def noon(day):
    return datetime(2026, 11, day, 12, tzinfo=timezone.utc).timestamp()


class TimelineStoreCase(unittest.TestCase):
    def setUp(self):
        from docfit_core.timemachine.store import Store
        self.store = Store(":memory:")
        self.addCleanup(self.store.close)
        self.root = os.path.join(os.path.abspath("synthetic-조사"), "업무")
        self.clock = noon(10)

    def add(self, relative, *, size=1000, work_time=None, root=None):
        root = root or self.root
        path = os.path.join(root, *relative.split("/"))
        self.clock += 60
        stamp = self.clock if work_time is None else work_time
        self.store.upsert_many([{"path": path, "root": root, "name": os.path.basename(path), "kind": "hwp",
                                 "size": size, "mtime": stamp, "ctime": stamp, "work_time": stamp, "flags": []}])
        return path

    def rows(self, query, **kw):
        return self.store.range(noon(1) - 86400 * 400, noon(30) + 86400, query=query, **kw)

    def names(self, query, **kw):
        return [row["name"] for row in self.rows(query, **kw)]


class SharedFolderCasesTest(TimelineStoreCase):
    def test_shared_folder_path_cases(self):
        """공용 사례표 folders 의 파일 항목(타임라인에는 폴더 기록이 없다)이 FOLDERQ1 과 같이 나뉜다."""
        table = CASES["folders"]
        files = [item for item in table["items"] if not item.endswith("/")]
        for item in files:
            self.add(item)
        for query, want_name, want_path in table["cases"]:
            want_name = sorted(i for i in want_name if not i.endswith("/"))
            want_path = sorted(i for i in want_path if not i.endswith("/"))
            rows = self.rows(query)
            got = [(os.path.relpath(r["path"], self.root).replace(os.sep, "/"), r.get("match")) for r in rows]
            levels = [m for _, m in got]
            # 이름 일치(match 없음)가 모두 앞, 경로 일치("path")가 뒤.
            self.assertEqual(levels, sorted(levels, key=lambda m: m == "path"), query)
            self.assertEqual(sorted(p for p, m in got if m != "path"), want_name, query)
            self.assertEqual(sorted(p for p, m in got if m == "path"), want_path, query)
            # 시간 정렬(최신 먼저)은 각 무리 안에서 지킨다.
            for level in (None, "path"):
                stamps = [r["work_time"] for r in rows if r.get("match") == level]
                self.assertEqual(stamps, sorted(stamps, reverse=True), query)
            # 달력·시간대 막대·개수도 같은 항목을 센다.
            self.assertEqual(self.store.count(noon(1) - 86400 * 400, noon(30) + 86400, query=query), len(rows), query)

    def test_name_matches_come_before_newer_path_matches(self):
        old = self.add("모음/예산 보고서.hwp", work_time=noon(2))
        new = self.add("예산/2026 보고서.hwp", work_time=noon(20))
        self.assertEqual([r["path"] for r in self.rows("예산 보고서")], [old, new])
        self.assertEqual([r["path"] for r in self.rows("예산 보고서", newest_first=False)], [old, new])
        # 쪽 나누기(offset)도 같은 순서를 따른다.
        self.assertEqual([r["path"] for r in self.rows("예산 보고서", limit=1, offset=1)], [new])

    def test_calendar_and_hour_density_count_path_matches(self):
        self.add("예산/2026 보고서.hwp", work_time=noon(20))
        self.add("기타/메모.txt", work_time=noon(20))
        day = datetime.fromtimestamp(noon(20))
        days = self.store.day_counts(day.year, day.month, query="예산 보고서")
        self.assertEqual(sum(v["total"] for v in days.values()), 1)
        hours = self.store.hour_density(noon(20) - 86400, noon(20) + 86400, query="예산 보고서")
        self.assertEqual(sum(hours.values()), 1)


class TimelineWordsTest(TimelineStoreCase):
    def test_plain_words_and_quoted_phrase(self):
        for name in ("가 계획.hwpx", "나 계획.pdf", "다 결산_안.hwp"):
            self.add(name)
        self.assertEqual(self.names("계획 가"), ["가 계획.hwpx"])
        self.assertEqual(self.names("나 결산"), [])
        self.assertEqual(self.names('"계획 가"'), [])
        self.assertEqual(self.names('"가 계획"'), ["가 계획.hwpx"])
        self.assertEqual(sorted(self.names("계획 -나")), ["가 계획.hwpx"])

    def test_quoted_phrase_still_finds_folder_names(self):
        self.add("2026 민원/회신 문서.hwpx")
        self.assertEqual(self.names('"2026 민원" 회신'), ["회신 문서.hwpx"])
        self.assertEqual(self.names('"민원 2026" 회신'), [])

    def test_root_and_above_are_not_folder_names(self):
        """조사 폴더 자체 이름과 그 위 경로로 조사 폴더 전체가 나오지 않는다(앱 '이름 찾기'와 같다)."""
        self.add("기타/메모.txt")
        self.assertEqual(self.names("조사"), [])
        self.assertEqual(self.names("업무 메모"), [])
        self.assertEqual(self.names("기타 메모"), ["메모.txt"])

    def test_korean_cases(self):
        """초성·조사 대체(SEARCHQ1·2): 공용 사례표 korean."""
        table = CASES["korean"]
        for item in table["files"]:
            self.add(item["name"], size=item["size"])
        for query, want in table["cases"]:
            self.assertEqual(sorted(self.names(query)), sorted(want), query)

    def test_compare_cases(self):
        """공백·기호·한자 비교(SEARCHDEC1): 공용 사례표 compare."""
        table = CASES["compare"]
        for item in table["files"]:
            self.add(item["name"], size=item["size"])
        for query, want in table["cases"]:
            self.assertEqual(sorted(self.names(query)), sorted(want), query)

    def test_particles_reach_folder_names(self):
        self.add("예산/회의/결과 보고.hwp")
        self.assertEqual(self.names("예산을 결과"), ["결과 보고.hwp"])
        self.assertEqual(self.rows("예산을 결과")[0].get("match"), "path")

    def test_unnormalized_paths_are_not_lost(self):
        """조합형(NFD)·호환 한자로 저장된 경로도 빠른 거르기에서 떨어지지 않는다(첫 검색 뒤에 기록된 것도)."""
        self.add("기타/메모.txt")
        self.assertEqual(self.names("메모"), ["메모.txt"])
        self.add(unicodedata.normalize("NFD", "사업계획/최종 보고.hwp"))
        self.add("金融 지원/안내.pdf")  # 金(호환 한자)
        self.assertEqual(self.names("사업계획 보고"), [unicodedata.normalize("NFD", "최종 보고.hwp")])
        self.assertEqual(self.names("金融 안내"), ["안내.pdf"])
        self.assertEqual(self.names("ㅅㅇㄱㅎ 보고"), [unicodedata.normalize("NFD", "최종 보고.hwp")])


class PrefilterAgreesWithRuleTest(TimelineStoreCase):
    def test_sql_prefilter_never_drops_a_match(self):
        """SQL 빠른 거르기 + 판정 결과가 모든 행을 Python 규칙(match_level)으로 본 결과와 같다(무작위 합성 자료)."""
        import random
        from docfit_core.timemachine import name_query
        rnd = random.Random(20261205)
        parts = ["예산", "Report", "보고서", "결과_보고", "2026", "민원 회신", "R&D", "기본계획(案)", "金融",
                 unicodedata.normalize("NFD", "회의록"), "金", "STRASSE", "straße", "ⅰ", "(최종)", "ㅂㄱㅅ"]
        for i in range(400):
            folders = [rnd.choice(parts) + rnd.choice(["", " 묶음", "_2"]) for _ in range(rnd.randint(0, 3))]
            name = " ".join(rnd.sample(parts, rnd.randint(1, 3))) + f" {i}.{rnd.choice(['hwp', 'pdf', 'txt'])}"
            self.add("/".join([*folders, name]).replace("\\", "_"))
        queries = ["예산 보고서", "보고서 예산", "report 2026", '"민원 회신"', "회의록 예산", "ㅂㄱㅅ 2026",
                   "금융", "金融 보고", "strasse", "STRAßE", "결과 보고", "결과_보고", "R&D 예산", "&", "기본계획案 2026",
                   "(예산|민원) 보고서", "보고서 -예산", "예산을 보고서", "ext:pdf 예산", "*.hwp", "2026; 예산"]
        today = date.today()
        everything = self.store.range(0, noon(30) + 86400 * 400, limit=2000)
        root_key = os.path.normcase(os.path.normpath(self.root)).casefold()
        for query in queries:
            parsed = name_query.parse(query, today=(today.year, today.month, today.day))

            def levels(q):
                result = {}
                for row in everything:
                    folded = unicodedata.normalize("NFC", row["name"]).casefold()
                    parent = os.path.dirname(row["path"])
                    if q.matches(folded, is_dir=False, size=row["size"], mtime=row["mtime"], parent=parent):
                        result[row["path"]] = None
                    elif (q.groups == 1 and q.matches_values(is_dir=False, size=row["size"], mtime=row["mtime"])
                          and q.matches_path(folded, is_dir=False, parent=parent, scope=root_key)):
                        result[row["path"]] = "path"
                return result

            want = levels(parsed)
            if not want and name_query.relaxed(parsed) is not None:
                want = levels(name_query.relaxed(parsed))
            got = {r["path"]: r.get("match") for r in self.rows(query, limit=2000)}
            self.assertEqual(got, want, query)


from tests.test_file_name_index import FileSearchNamesIndexTest  # noqa: E402


class TimelineServiceTest(FileSearchNamesIndexTest):
    def test_range_marks_path_matches(self):
        now = time.time()
        rows = []
        for relative, stamp in (("모음/예산 보고서.hwp", now - 30), ("예산/2026 보고서.hwp", now - 10)):
            path = self.make(relative)
            rows.append({"path": str(path), "root": str(self.root), "name": path.name, "kind": "hwp", "size": 3,
                         "mtime": stamp, "ctime": stamp, "work_time": stamp, "flags": []})
        self.service.store.upsert_many(rows)
        response = self.service.command("range", {"start": now - 60, "end": now + 60, "query": "예산 보고서"})
        self.assertTrue(response["ok"], response)
        self.assertEqual([(i["name"], i.get("match")) for i in response["items"]],
                         [("예산 보고서.hwp", None), ("2026 보고서.hwp", "path")])
        self.assertNotIn("query_notice", response)


for _name in [n for n in dir(FileSearchNamesIndexTest) if n.startswith("test_")]:
    setattr(TimelineServiceTest, _name, None)
del FileSearchNamesIndexTest


if __name__ == "__main__":
    unittest.main()
