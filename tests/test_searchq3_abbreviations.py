"""SEARCHQ3: 몽땅검색 내장 약어 사전(docs/search_abbreviations.tsv)과 공용 사례표 형식 확인(파일만 읽음)."""
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "docs" / "search_abbreviations.tsv"
CASES = ROOT / "tests" / "fixtures" / "query_expand_cases.json"


def entries():
    out = []
    for n, line in enumerate(DATA.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        out.append((n, line.split("\t")))
    return out


class BuiltinAbbreviationsTest(unittest.TestCase):
    def test_every_line_is_short_tab_long(self):
        for n, parts in entries():
            self.assertEqual(len(parts), 2, f"{n}번째 줄: {parts}")
            short, long = (p.strip() for p in parts)
            self.assertTrue(short and long, n)
            self.assertNotEqual(short.casefold(), long.casefold(), n)
            self.assertNotIn(" ", long, f"{n}번째 줄: 본딧말은 붙여 쓴다")

    def test_size_and_no_duplicate_pairs(self):
        pairs = [tuple(p.strip().casefold() for p in parts) for _, parts in entries()]
        self.assertTrue(90 <= len(pairs) <= 130, len(pairs))
        self.assertEqual(len(pairs), len(set(pairs)))

    def test_shared_case_table_shape(self):
        table = json.loads(CASES.read_text(encoding="utf-8"))
        for key in ("or_text", "variants", "typo", "files", "names_search", "suggest"):
            self.assertIn(key, table)
        files = set(table["files"])
        for query, want in table["names_search"]:
            self.assertTrue(set(want) <= files, query)


if __name__ == "__main__":
    unittest.main()
