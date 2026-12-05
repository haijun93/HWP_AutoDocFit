"""FOLDERQ2: 타임라인 목록 이름 검색 속도(합성 자료만, 메모리 안 SQLite).

사용: python tools/folderq2_timeline_bench.py <결과.json> [--label 전|후] [--rows 200000] [--reps 9]
                                             [--store-from 기준커밋의_store.py]
기본은 저장소의 ``docfit_core.timemachine.store``. ``--store-from`` 을 주면 그 파일(예: ``git show
<기준>:docfit_core/timemachine/store.py`` 로 꺼낸 것)을 같은 패키지 안 모듈로 불러 '전'을 같은 조건에서 잰다.
"""
import argparse
import json
import os
import random
import statistics
import sys
import time
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DOCFIT_FORBID_REAL_DATA", "1")

import importlib.util  # noqa: E402

import docfit_core.timemachine.store as current_store  # noqa: E402

Store = current_store.Store


def load_store(path):
    spec = importlib.util.spec_from_file_location("docfit_core.timemachine._bench_store", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.Store


TOP = ["예산", "민원", "인사", "홍보", "계약", "회의", "기획", "감사"]
SUB = ["2026 회신", "결과 보고", "집행 내역", "참고 자료", "초안 모음", "최종본", "공문", "사진 대지"]
WORDS = ["보고서", "계획", "집행", "검토", "회의록", "공사", "결산", "안내", "memo", "자료", "통계", "의견"]
EXTS = ["hwp", "hwpx", "pdf", "xlsx", "docx", "txt"]
QUERIES = ["보고서", "예산 집행", "민원 회신", "홍보 memo_00014", "memo_00014", "없는이름", "*.hwp", "\"결과 보고\"",
           "보고서를"]


def build(rows, seed=20261205, store_class=None):
    rnd = random.Random(seed)
    store = (store_class or Store)(":memory:")
    root = os.path.join("Z:\\", "synthetic", "조사 문서")
    end = datetime(2026, 12, 1).timestamp()
    batch = []
    for i in range(rows):
        top, sub = rnd.choice(TOP), rnd.choice(SUB)
        name = f"{rnd.choice(WORDS)} {rnd.choice(WORDS)}_{i:05d}.{rnd.choice(EXTS)}" if i % 7 else f"memo_{i:05d}.txt"
        path = os.path.join(root, f"{top} 업무", sub, name)
        stamp = end - rnd.random() * 365 * 86400
        batch.append({"path": path, "root": root, "name": name, "kind": "hwp", "size": 1000 + i,
                      "mtime": stamp, "ctime": stamp, "work_time": stamp, "flags": []})
        if len(batch) == 20000:
            store.upsert_many(batch)
            batch = []
    store.upsert_many(batch)
    return store, end


def timed(func, reps):
    values = []
    for _ in range(reps):
        start = time.perf_counter()
        result = func()
        values.append((time.perf_counter() - start) * 1000)
    return statistics.median(values), result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("out")
    parser.add_argument("--label", default="")
    parser.add_argument("--rows", type=int, default=200000)
    parser.add_argument("--reps", type=int, default=9)
    parser.add_argument("--store-from")
    args = parser.parse_args()
    store, end = build(args.rows, store_class=load_store(args.store_from) if args.store_from else None)
    windows = {"하루": (end - 86400, end), "한 달": (end - 30 * 86400, end), "전체": (end - 400 * 86400, end)}
    month = datetime.fromtimestamp(end - 86400)
    results = []
    for query in QUERIES:
        for label, (start, stop) in windows.items():
            ms, rows = timed(lambda: store.range(start, stop, query=query, limit=200), args.reps)
            results.append({"query": query, "what": f"range {label} 첫 쪽", "ms": round(ms, 2), "rows": len(rows),
                            "path_rows": sum(1 for r in rows if r.get("match") == "path")})
        ms, days = timed(lambda: store.day_counts(month.year, month.month, query=query), args.reps)
        results.append({"query": query, "what": "day_counts 한 달", "ms": round(ms, 2),
                        "rows": sum(v["total"] for v in days.values())})
        ms, total = timed(lambda: store.count(end - 400 * 86400, end, query=query), args.reps)
        results.append({"query": query, "what": "count 전체", "ms": round(ms, 2), "rows": total})
    for item in results:
        print(f"{args.label}\t{item['query']}\t{item['what']}\t{item['ms']}ms\t{item['rows']}")
    with open(args.out, "w", encoding="utf-8") as handle:
        json.dump({"label": args.label, "rows": args.rows, "reps": args.reps, "results": results}, handle,
                  ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
