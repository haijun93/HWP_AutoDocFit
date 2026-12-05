"""SEARCHQ1 합성 말뭉치·질의 세트 생성기 시험(합성 자료만, 파일은 임시 폴더에)."""
from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("searchq1_corpus", ROOT / "scripts" / "searchq1_corpus.py")
gen = importlib.util.module_from_spec(_spec)
import sys as _sys
_sys.modules["searchq1_corpus"] = gen
_spec.loader.exec_module(gen)

REQUIRED_TYPES = {
    "정확한 이름", "일부 낱말", "띄어쓰기 다름", "조사 변화", "약어", "오타 한 글자", "초성만",
    "한자·영문 혼용", "본문 문장", "위계 항목 제목",
}


class SearchQ1CorpusTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.docs = gen.build_docs()
        cls.queries = gen.build_queries(cls.docs)

    def test_sizes_and_types(self):
        self.assertGreaterEqual(len(self.docs), 500)
        self.assertGreaterEqual(len(self.queries), 100)
        self.assertTrue(REQUIRED_TYPES <= {q.type for q in self.queries})
        self.assertEqual({d.kind for d in self.docs}, {"공문", "보고서", "계획서", "회의록", "표"})

    def test_public_office_name_conventions(self):
        names = [d.name for d in self.docs]
        for mark in ("(최종)", "_수정본", "(2차)", "_최종_최종", "(案)", "第", "붙임", "(회의록)"):
            self.assertTrue(any(mark in n for n in names), mark)
        self.assertEqual(len({(d.folder, d.name) for d in self.docs}), len(self.docs))

    def test_gold_ids_valid(self):
        ids = {d.id for d in self.docs}
        for q in self.queries:
            self.assertTrue(q.gold, q)
            self.assertTrue(set(q.gold) <= ids, q)
            self.assertIn(q.engine, {"name", "body", "hier"})

    def test_body_gold_is_literal_fragment(self):
        # 본문 질의의 정답은 원래 문장 조각을 그대로 품은 문서다(검색 엔진으로 정하지 않음).
        sent = [q for q in self.queries if q.type == "본문 문장"]
        for q in sent:
            for i in q.gold:
                self.assertTrue(any(q.text in s for _, _, s in self.docs[i].sents), q)

    def test_helpers(self):
        self.assertEqual(gen.initials("보고서"), "ㅂㄱㅅ")
        self.assertEqual(gen.josa("예산", "을"), "예산을")
        self.assertEqual(gen.josa("쉼터", "을"), "쉼터를")
        self.assertNotEqual(gen.typo("무더위쉼터"), "무더위쉼터")
        self.assertEqual(len(gen.typo("무더위쉼터")), 5)

    def test_deterministic_and_committed_copy_in_sync(self):
        again = gen.queries_tsv(gen.build_queries(gen.build_docs()))
        self.assertEqual(again, gen.queries_tsv(self.queries))
        committed = (ROOT / "bench" / "searchq1" / "queries.tsv").read_text(encoding="utf-8")
        self.assertEqual(committed, again, "bench/searchq1/queries.tsv 를 --queries-only 로 다시 만드세요")

    def test_write_corpus(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            docs, qs = gen.write_corpus(out)
            rows = (out / "docs.tsv").read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(rows), len(docs))
            first = docs[0]
            body = (out / "docs" / first.folder / first.name).read_text(encoding="utf-8")
            self.assertIn(first.sents[0][2], body)
            self.assertEqual(len((out / "queries.tsv").read_text(encoding="utf-8").splitlines()), len(qs) + 1)


if __name__ == "__main__":
    unittest.main()


class SearchQ1ScaleTest(unittest.TestCase):
    """BENCHEV2: 큰 규모 옵션(`--scale N`) — 기본 600문서에 이름만 있는 채움 파일을 더해 정확히 N개를 만든다."""

    def test_scale_writes_exact_count_deterministically(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            first = gen.write_scale_files(Path(a), 900)
            second = gen.write_scale_files(Path(b), 900)
            files = sorted(p.relative_to(a).as_posix() for p in (Path(a) / "docs").rglob("*") if p.is_file())
            self.assertEqual(len(files), 900)
            self.assertEqual(len(first), 300)  # 기본 600 + 채움 300
            self.assertEqual([(r.folder, r.name, r.size, r.mtime) for r in first],
                             [(r.folder, r.name, r.size, r.mtime) for r in second])
            exts = {r.name.rsplit(".", 1)[-1] for r in first}
            self.assertTrue({"hwp", "hwpx", "pdf", "xlsx"} <= exts, exts)
            for r in first[:50]:
                st = (Path(a) / "docs" / r.folder / r.name).stat()
                self.assertEqual(st.st_size, r.size)
                self.assertEqual(int(st.st_mtime), r.mtime)
            # 채움 파일 이름은 기본 질의 세트의 정답 주제 구를 쓰지 않는다(1위 적중률 평가가 흔들리지 않게).
            phrases = [t[0] for t in gen.TOPICS]
            self.assertFalse(any(p in r.name for r in first for p in phrases))

    def test_scale_below_base_is_rejected(self):
        with tempfile.TemporaryDirectory() as a:
            with self.assertRaises(ValueError):
                gen.write_scale_files(Path(a), 100)
