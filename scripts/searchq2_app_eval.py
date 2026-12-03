#!/usr/bin/env python3
"""SEARCHQ2: 앱 몽땅검색 '이름 찾기'(본문 색인 목록, ``ContentSearchIndex.search_files``)의 적중률과 응답 시간.

합성 말뭉치(``scripts/searchq1_corpus.py --out``)의 ``docs.tsv``만 읽어 메모리 색인에 이름 목록을 넣는다(파일 내용·
디스크의 사용자 자료는 읽지 않는다). 앱과 같은 순서로 찾는다: 원래 질의로 찾고, 0건이면 ``name_query.relaxed``
(있을 때만)로 다시 찾는다. 결과 순서는 앱 화면과 같다(폴더 먼저, 각각 이름순, 상한 200 = 화면 기본값).

``--code`` 에 다른 checkout의 저장소 뿌리를 주면 그 코드로 잰다(수정 전 비교용).

  python scripts/searchq2_app_eval.py <말뭉치 폴더> [--code <저장소 뿌리>] [--out 결과.tsv]
  python scripts/searchq2_app_eval.py <말뭉치 폴더> --bench 20000 [--repeat 21]
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import statistics
import sys
import time

LIMIT = 200
ROOT = "Z:\\synthetic"
BENCH_QUERIES = [
    ("기존", "보고서"), ("기존", "예산 집행"), ("기존", "기본계획 최종"), ("기존", "회의록"),
    ("기존", "*.hwp"), ("기존", "ext:hwpx 계획"), ("기존", "없는이름"),
    ("초성", "ㅂㄱㅅ"), ("초성", "ㄱㅂㄱㅎ"), ("초성", "보고ㅅ"),
    ("조사", "기본계획을"), ("조사", "회의록의 결과"), ("조사", "없는이름을"),
]


def load(code):
    here = str(Path(__file__).resolve().parents[1])
    # --code 에 docfit_core 만 있으면 나머지 꾸러미(docfit_infra 등)는 이 저장소 것을 쓴다.
    sys.path[:0] = [str(Path(code).resolve()), here] if code else [here]
    from docfit_core.timemachine import name_query
    from docfit_core.timemachine.content_search import ContentSearchIndex
    return name_query, ContentSearchIndex


def build(ContentSearchIndex, docs, copies=1, total=None):
    index = ContentSearchIndex(":memory:")
    rows, ids = [], {}
    for copy in range(copies):
        for number, folder, name in docs:
            base = ROOT if copies == 1 else f"{ROOT}\\b{copy:02d}"
            path = os.path.abspath(f"{base}\\{folder}\\{name}".replace("/", "\\"))
            rows.append((path, 1000, 1767225600.0 + number, name, os.path.splitext(name)[1].lstrip(".").lower()))
            ids[os.path.normcase(path)] = number
    if total:
        rows = rows[:total]
    index.db.executemany("INSERT INTO content_meta(path,size,mtime,name,extension) VALUES(?,?,?,?,?)", rows)
    index.db.commit()
    return index, ids, len(rows)


def app_search(name_query, index, query):
    items = index.search_files(query, limit=LIMIT)
    relaxed = getattr(name_query, "relaxed", None)
    if not items and relaxed is not None:
        again = relaxed(name_query.parse(query))
        if again is not None:
            items = index.search_files(again, limit=LIMIT)
    return items


def read_docs(corpus):
    docs = []
    for line in (Path(corpus) / "docs.tsv").read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            number, folder, name = line.split("\t")
            docs.append((int(number), folder, name))
    return docs


def read_queries(corpus):
    out = []
    for line in (Path(corpus) / "queries.tsv").read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        number, kind, engine, query, answers = line.split("\t")
        if engine == "name":
            out.append((int(number), kind, query, {int(a) for a in answers.split(",") if a}))
    return out


def evaluate(args):
    name_query, ContentSearchIndex = load(args.code)
    index, ids, _ = build(ContentSearchIndex, read_docs(args.corpus))
    lines = ["번호\t유형\t질의\t결과수\t첫정답순위\ttop1\ttop5\t재현율"]
    by_kind = {}
    for number, kind, query, answers in read_queries(args.corpus):
        items = app_search(name_query, index, query)
        found = [ids.get(os.path.normcase(i["path"])) for i in items]
        ranks = [r for r, doc in enumerate(found, 1) if doc in answers]
        first = ranks[0] if ranks else 0
        top1, top5 = first == 1, 0 < first <= 5
        recall = len({doc for doc in found if doc in answers}) / len(answers)
        lines.append(f"{number}\t{kind}\t{query}\t{len(items)}\t{first}\t{int(top1)}\t{int(top5)}\t{recall:.4f}")
        for key in (kind, "전체"):
            s = by_kind.setdefault(key, [0, 0, 0, 0.0, 0])
            s[0] += 1
            s[1] += top1
            s[2] += top5
            s[3] += recall
            s[4] += not items
    if args.out:
        Path(args.out).write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("유형\t질의\ttop1%\ttop5%\t재현율%\t0건")
    for kind, (n, t1, t5, rc, zero) in by_kind.items():
        print(f"{kind}\t{n}\t{100 * t1 / n:.1f}\t{100 * t5 / n:.1f}\t{100 * rc / n:.1f}\t{zero}")


def bench(args):
    name_query, ContentSearchIndex = load(args.code)
    docs = read_docs(args.corpus)
    copies = -(-args.bench // len(docs))
    index, _, size = build(ContentSearchIndex, docs, copies=copies, total=args.bench)
    index.search_files("예열", limit=LIMIT)     # 이름 목록 캐시를 채운다(앱도 첫 검색 뒤에는 캐시를 쓴다).
    print(f"항목\t{size}")
    # 벽시계(p50·p90)와 이 스레드의 CPU 시간(p50). 다른 작업과 함께 잴 때는 CPU 시간이 덜 흔들린다.
    print("구분\t질의\t결과수\tp50ms\tp90ms\tcpu_p50ms")
    for kind, query in BENCH_QUERIES:
        times, cpu, count = [], [], 0
        for _ in range(args.repeat):
            started, started_cpu = time.perf_counter(), time.thread_time()
            count = len(app_search(name_query, index, query))
            times.append((time.perf_counter() - started) * 1000)
            cpu.append((time.thread_time() - started_cpu) * 1000)
        times.sort()
        print(f"{kind}\t{query}\t{count}\t{statistics.median(times):.2f}\t{times[int(len(times) * 0.9) - 1]:.2f}"
              f"\t{statistics.median(cpu):.2f}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("corpus", type=Path)
    ap.add_argument("--code", type=Path, help="이 저장소 뿌리의 코드로 잰다(수정 전 비교)")
    ap.add_argument("--out", type=Path, help="질의별 결과 TSV")
    ap.add_argument("--bench", type=int, help="이 수만큼 이름을 넣고 응답 시간을 잰다")
    ap.add_argument("--repeat", type=int, default=21)
    args = ap.parse_args(argv)
    if args.bench:
        bench(args)
    else:
        evaluate(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
