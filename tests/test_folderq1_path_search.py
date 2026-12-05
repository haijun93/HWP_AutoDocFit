"""FOLDERQ1: 몽땅검색 '이름 찾기'가 폴더 이름도 함께 찾는다(가짜 파이프·합성 자료만).

규칙(Everything 방식): 낱말마다 항목 이름이나 조상 폴더 이름 가운데 하나에 들어 있으면 맞는다.
이름에 모든 낱말이 든 항목(전과 같음)이 앞, 낱말 일부가 폴더 이름에만 있는 '경로 일치'가 뒤다.
"""
import os
import time
import unittest

import tests  # isolate all profile/settings access before importing services
from tests.test_file_name_index import FileSearchNamesIndexTest


class FolderPathFileSearchTest(FileSearchNamesIndexTest):
    def test_folder_and_file_words_together(self):
        budget = self.folder("예산")
        inside = self.make("예산/2026 보고서.hwpx")
        direct = self.make("모음/예산 보고서.hwpx")
        result = self.search("예산 보고서")
        rows = result["items"]
        self.assertEqual([r["name"] for r in rows], [direct.name, inside.name])
        self.assertNotIn("match", rows[0])
        self.assertEqual(rows[1]["match"], "path")
        # 폴더 이름만 입력하면 그 폴더와 이름 일치 파일이 앞, 폴더 안 문서가 뒤에 나온다.
        rows = self.search("예산")["items"]
        self.assertEqual([r["name"] for r in rows], [budget.name, direct.name, inside.name])
        self.assertEqual([r.get("match") for r in rows], [None, None, "path"])

    def test_content_index_rows_match_the_path(self):
        indexed = self.make("2026 민원/회신 문서.txt", b"synthetic", listed=False)
        self.index(indexed)
        self.make("2026 민원/접수 대장.txt", b"synthetic", listed=False)
        rows = self.search("2026 민원 회신")["items"]
        self.assertEqual([(r["name"], r.get("match")) for r in rows], [("회신 문서.txt", "path")])
        rows = self.search("민원")["items"]
        # 색인된 문서의 폴더는 이름 일치로 앞에, 그 안 문서 수를 함께 준다.
        self.assertEqual([(r["name"], r.get("match")) for r in rows],
                         [("2026 민원", None), ("회신 문서.txt", "path")])
        self.assertEqual(rows[0]["file_count"], 1)

    def test_initials_and_particles_apply_to_folder_names(self):
        self.folder("예산")
        self.make("예산/회의/결과 보고.hwpx")
        self.assertEqual(self.names_of("ㅇㅅ 결과"), ["결과 보고.hwpx"])
        self.assertEqual(self.names_of("예산을 결과"), ["결과 보고.hwpx"])

    def test_root_folder_name_alone_does_not_list_everything(self):
        """조사 폴더 자체의 이름('조사 폴더')과 그 위 경로는 경로 일치에 쓰지 않는다."""
        self.make("가 계획.hwpx")
        self.assertEqual(self.names_of("조사"), [])


class ExtraFolderPathTest(unittest.TestCase):
    def test_memory_listing_matches_folder_names(self):
        from docfit_app.extra_name_folders import ExtraNameFolders
        from docfit_core.timemachine import name_query
        folders = ExtraNameFolders.__new__(ExtraNameFolders)
        root = os.path.abspath("synthetic-share")
        budget = os.path.join(root, "예산")
        now = time.time()
        entries = [("예산", "예산", root, True, None, now),
                   ("2026 보고서.hwpx", "2026 보고서.hwpx", budget, False, 2048, now),
                   ("예산 보고서.pdf", "예산 보고서.pdf", root, False, 1, now)]
        folders._snapshot = lambda: [(root, entries, False)]

        def found(query):
            parsed = name_query.parse(query)
            rows, _ = folders.search(parsed.words, extensions=["hwpx", "pdf"], query=parsed)
            return [(r["name"], r.get("match")) for r in rows]

        self.assertEqual(found("예산 보고서"), [("예산 보고서.pdf", None), ("2026 보고서.hwpx", "path")])
        self.assertEqual(found("예산"), [("예산", None), ("예산 보고서.pdf", None), ("2026 보고서.hwpx", "path")])
        # 추가 폴더 뿌리의 이름은 경로 일치에 쓰지 않는다.
        self.assertEqual(found("synthetic"), [])


for _name in [n for n in dir(FileSearchNamesIndexTest) if n.startswith("test_")]:
    setattr(FolderPathFileSearchTest, _name, None)
del FileSearchNamesIndexTest

if __name__ == "__main__":
    unittest.main()
