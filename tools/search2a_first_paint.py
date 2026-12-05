"""SEARCH2A: 퀵몽땅검색 통합 보기 첫 화면 전·후 측정(UNIFIED3·FOLDERQ1·SEARCHDEC1과 같은 방식).

시계: ``SetWindowText`` 직전 → 첫 파일명 결과의 GDI ``EndPaint``(``probe_input_to_names_paint_ms``)와 완료 화면
(``probe_input_to_complete_paint_ms``). 합성 TXT 1,000개(``unified_bench``, seed 20261124), 회차마다 새 코퍼스·새 격리
``KTM_TEST_ROOT``·시험 전용 파이프. 설치본·설치된 서비스·사용자 설정은 쓰지 않는다. 전·후를 번갈아 잰다.

사용: python tools/search2a_first_paint.py 작업폴더 결과.json 회차 \
          전_ktm.exe 전_unified_bench.exe 후_ktm.exe 후_unified_bench.exe
"""
import json
import os
import statistics
import subprocess
import sys
import time
from pathlib import Path

QUERIES = ["예산집행", "2026; 공사 계약", "합성문서", "일반 기록", "없는낱말쿼리", "*.txt", "예산 집행", "일반 기록 번호"]


def run_once(ktm, bench, base, tag):
    corpus, root = base / "corpus", base / "root"
    root.mkdir(parents=True)
    (root / "settings.json").write_text(json.dumps({"unified_search": True, "unified_search_chosen": True}), encoding="utf-8")
    pipe = rf"\\.\pipe\search2a-measure-{os.getpid()}-{tag}-{base.name}"
    fixture = subprocess.Popen([bench, str(corpus), pipe], stdout=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
    try:
        deadline = time.time() + 120
        while not (corpus / "server-ready").exists():
            if fixture.poll() is not None or time.time() > deadline:
                raise SystemExit("합성 코퍼스·파이프 준비 실패")
            time.sleep(0.05)
        metrics = base / "metrics.jsonl"
        env = dict(os.environ, KTM_TEST_ROOT=str(root), KTM_METRICS=str(metrics), KTM_MEASURE_QUERIES="\n".join(QUERIES))
        report = base / "report.json"
        subprocess.run([ktm, "--index-root", str(corpus), "--pipe-name", pipe,
                        "--content-db", str(corpus / "timeline-content.sqlite"), "--unified-measure", str(report)],
                       env=env, timeout=180, check=True)
    finally:
        fixture.kill()
        fixture.wait()
    lines = [json.loads(x) for x in metrics.read_text(encoding="utf-8").splitlines() if x.strip()]
    names = [x["ms"] for x in lines if x.get("metric") == "probe_input_to_names_paint_ms"]
    done = [x["ms"] for x in lines if x.get("metric") == "probe_input_to_complete_paint_ms"]
    data = json.loads(report.read_text(encoding="utf-8"))
    rows = [len(q["rows"]) for q in data["queries"]]
    splits = [sum(1 for r in q["rows"] if str(r.get("location", "")).startswith("나뉜 일치")) for q in data["queries"]]
    return {"first": names[:len(QUERIES)], "complete": done[:len(QUERIES)], "rows": rows, "split_rows": splits,
            "input_to_complete": [q["input_to_complete_ms"] for q in data["queries"]],
            "idle_private_working_set_end": data.get("idle_private_working_set_end")}


def main(work, out, rounds, before_ktm, before_bench, after_ktm, after_bench):
    work = Path(work)
    runs = []
    for r in range(int(rounds)):
        order = [("before", before_ktm, before_bench), ("after", after_ktm, after_bench)]
        if r % 2:
            order.reverse()
        for tag, ktm, bench in order:
            result = run_once(ktm, bench, work / f"{r:02d}-{tag}", tag)
            runs.append(dict(round=r, build=tag, **result))
            print(tag, r, [round(x, 2) for x in result["first"]], flush=True)
    summary = {}
    for i, q in enumerate(QUERIES):
        row = {}
        for tag in ("before", "after"):
            mine = [x for x in runs if x["build"] == tag and len(x["first"]) > i]
            row[tag] = {"first_ms": [round(x["first"][i], 2) for x in mine],
                        "first_median": round(statistics.median(x["first"][i] for x in mine), 2),
                        "complete_median": round(statistics.median(x["complete"][i] for x in mine if len(x["complete"]) > i), 2)
                        if any(len(x["complete"]) > i for x in mine) else None,
                        "rows": mine[0]["rows"][i], "split_rows": mine[0]["split_rows"][i]}
        summary[q] = row
    Path(out).write_text(json.dumps({"card": "SEARCH2A", "queries": QUERIES, "summary": summary, "runs": runs},
                                    ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main(*sys.argv[1:])
