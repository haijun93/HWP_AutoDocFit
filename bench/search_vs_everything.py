#!/usr/bin/env python3
"""BENCHEV2: 몽땅검색(kfind 파일명 색인) 대 Everything 검색 성능 비교 벤치마크(한 번의 명령).

    python -I bench/search_vs_everything.py --quick          # 1만 파일, 3회차, 반복 5
    python -I bench/search_vs_everything.py --full           # 1만·10만 파일, 3회차, 반복 10
    python -I bench/search_vs_everything.py --mock --scales 1000   # Everything·kfind 없이 도구만 시험(수치 의미 없음)
    python -I bench/search_vs_everything.py --real --roots D:\\자료 # 사용자가 직접(확인 문구 뒤에만 실행)

재는 것: ① 질의 응답 시간(첫 결과=상한 1건 왕복, 전체 결과=상한 N건 왕복, 차가운=엔진을 새로 띄워 색인 직후 그 질의를
처음 보낸 회차, 따뜻한=그 뒤 반복) ② 결과 일치도(건수 차·한쪽에만 있는 항목과 이유 분류, SEARCHQ1 1위 적중률)
③ 색인(실행부터 색인 완료까지, 새 파일이 검색에 나올 때까지, 메모리·CPU) ④ 질의 종류별(지원하지 않는 쪽은 '해당 없음').

안전(사용자 지시 2026-12-04):
- Everything: 설치본 Everything.exe 를 작업 폴더로 **복사**해 `-instance <고유 이름>`·작업 폴더 안 ini·db 로 띄운다
  (app_data=0, 모든 볼륨 자동 포함 끔, 합성 폴더만 색인). 질의는 그 인스턴스 창(프로세스 번호 확인)에만 보낸다.
  끝나면 우리가 띄운 프로세스만 끝낸다. 사용자의 Everything 실행·설정·Everything.db·서비스·자동 실행은 건드리지 않는다.
- 몽땅검색: 이 작업 폴더에서 빌드한 kfind.exe 를 `--user --index-root <작업 폴더> --pipe-name <시험용 파이프>
  --no-auto-names` 로 띄운다(설치본·설치된 색인 서비스·기본 파이프 미사용).
- 자식 프로세스 환경: DOCFIT_FORBID_REAL_DATA=1, 가짜 USERPROFILE·APPDATA·LOCALAPPDATA, OneDrive 변수 제거.
- 측정 못 한 값은 None 과 사유로 남긴다(추측 수치 금지).
- 색인 범위 안전 장치(BENCHEV4): ini 에서 볼륨 자동 포함·NTFS/ReFS 볼륨 목록·파일 목록을 모두 비우고, 설치된 Everything
  서비스에 붙지 않게 없는 서비스 파이프 이름을 준다. 띄운 직후(경로 없는 건수 질의만으로) 전체 항목 수를 대상 폴더를
  직접 센 수와 비교하고, 이어 전체 항목·모든 질의 결과의 경로가 대상 폴더 아래인지 확인한다. 회차 끝에도 다시 본다.
  어긋나면 그 인스턴스만 끝내고 임시 폴더를 지운 뒤 '범위가 맞지 않아 중단했어요'(ScopeViolation)로 비교 전체를 멈춘다.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import platform
import random
import shutil
import statistics
import struct
import subprocess
import sys
import threading
import time
import unicodedata
import uuid
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import everything_ipc as ipc  # noqa: E402

QUERIES_JSON = HERE / "benchev2" / "queries.json"
SEARCHQ1_TSV = HERE / "searchq1" / "queries.tsv"
EVERYTHING_DEFAULT = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Everything" / "Everything.exe"
KFIND_CANDIDATES = [Path(os.environ.get("CARGO_TARGET_DIR", "")) / "release" / "kfind.exe",
                    ROOT / "crates" / "kfind" / "target" / "release" / "kfind.exe"]
SCHEMA = "benchev2/1"
REAL_CONFIRM = "실제 폴더를 색인합니다"
# BENCHEV3(앱 '검색 성능 비교'): 엔진 프로세스 생성 플래그(낮은 우선순위·창 숨김)와 생성 직후 알림(작업 개체에 넣어
# 앱이 끝나면 함께 끝나게). 명령줄 실행에서는 기본값 그대로다.
CHILD_CREATIONFLAGS = 0
ON_CHILD_START = None


def _child_started(proc) -> None:
    if ON_CHILD_START is not None:
        ON_CHILD_START(proc)


# ───────────────────────── 통계 ─────────────────────────

def percentile(values: list[float], q: float) -> float | None:
    """선형 보간 백분위(numpy 'linear'와 같음). 빈 목록은 None."""
    if not values:
        return None
    s = sorted(values)
    if len(s) == 1:
        return s[0]
    pos = (len(s) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def summarize(values: list[float]) -> dict:
    return {"n": len(values), "median": percentile(values, 0.5), "p95": percentile(values, 0.95),
            "min": min(values) if values else None, "max": max(values) if values else None,
            "mean": statistics.fmean(values) if values else None}


# ───────────────────────── 이름 비교 규칙(분류용 기준) ─────────────────────────

def fold(text: str) -> str:
    """몽땅검색 비교형 근사: NFC·casefold·글자/숫자만."""
    return "".join(c for c in unicodedata.normalize("NFC", text).casefold() if c.isalnum())


def plain_words(query: str) -> list[str]:
    """연산자·조건이 아닌 일반 낱말(분류용)."""
    out = []
    for w in query.split():
        if w[:1] in "-!" or ":" in w or any(c in w for c in "*?|\\\""):
            continue
        out.append(w)
    return out


def norm_path(p: str) -> str:
    return unicodedata.normalize("NFC", p.replace("/", "\\")).rstrip("\\").casefold()


@dataclass
class Entry:
    rel: str  # 대상 폴더 기준 상대 경로('\\' 구분), 대상 폴더 자신은 ''
    name: str
    is_dir: bool
    size: int | None
    mtime: float | None


def walk(root: Path) -> list[Entry]:
    out = [Entry("", root.name, True, None, root.stat().st_mtime)]
    for dirpath, dirnames, filenames in os.walk(root):
        base = Path(dirpath)
        for d in dirnames:
            p = base / d
            out.append(Entry(str(p.relative_to(root)), d, True, None, p.stat().st_mtime))
        for f in filenames:
            p = base / f
            st = p.stat()
            out.append(Entry(str(p.relative_to(root)), f, False, st.st_size, st.st_mtime))
    return out


REASONS = {
    "scope_root": "색인 범위 차(대상 폴더 자신을 항목으로 넣는지)",
    "ext_syntax": "몽땅검색 확장 문법(초성·조사)",
    "fold_rule": "이름 비교 규칙 차(몽땅검색은 구분 기호·띄어쓰기를 빼고 비교)",
    "path_rule": "경로 조건 해석 차",
    "size_rule": "크기·날짜 조건 해석 차(Everything 은 준 단위로 올림해 비교: size:<1kb 는 0KB 만)",
    "truncated": "상한 절단 뒤 정렬 규칙 차(건수가 상한을 넘음)",
    "unknown": "미분류(원인 미확인)",
}


def classify(rel: str, name: str, side: str, query: str, kind: str, truncated: bool) -> str:
    """한쪽에만 있는 항목의 이유. side='kfind'|'everything'."""
    if rel == "":
        return "scope_root"
    if truncated:
        return "truncated"
    if side == "kfind" and kind in ("초성", "조사"):
        return "ext_syntax"
    if "\\" in query or "path:" in query:
        return "path_rule"
    if "size:" in query or "dm:" in query:
        return "size_rule"
    words = plain_words(query)
    if words:
        low = name.casefold()
        literal = all(w.casefold() in low for w in words)
        folded = all(fold(w) in fold(name) for w in words)
        if side == "kfind" and folded and not literal:
            return "fold_rule"
        if side == "everything" and not literal and all(w.casefold() in rel.casefold() for w in words):
            return "path_rule"
    return "unknown"


# ───────────────────────── 질의 결과 ─────────────────────────

@dataclass
class QResult:
    total: int
    rels: list[str]  # 대상 폴더 기준 상대 경로(정규화). 대상 밖 항목은 '!' 접두.
    wall_ms: float
    engine_ms: float | None = None
    narrowed: bool | None = None
    error: str | None = None


# ───────────────────────── 색인 범위 안전 장치(BENCHEV4) ─────────────────────────
# 비교용 엔진은 대상 폴더(합성 폴더 또는 사용자가 고른 폴더 + 앱이 만든 실시간 시험 폴더)만 색인해야 한다.
# ① 띄운 직후 전체 항목 수(질의 ''·'*' 상한 0 = 경로 없는 건수만)를 대상 폴더를 직접 훑은 수와 비교,
# ② 그다음 전체 항목·모든 질의 결과의 경로가 대상 폴더 아래인지 확인, ③ 둘 전에는 경로가 담긴 응답을 받지 않는다.
# 어긋나면 그 엔진 프로세스만 끝내고 그 임시 폴더를 지운 뒤 ScopeViolation 으로 비교 전체를 멈춘다.
# 오류 문구에는 건수만 넣고 대상 밖 경로·이름은 넣지 않는다(기록·표시 금지).

SCOPE_ABORT_TEXT = "범위가 맞지 않아 중단했어요"
SCOPE_SLACK = 2  # 대상 폴더 자신·부모 몇 개 정도의 차
SCOPE_PAGE = 50000  # 전체 경로 확인 때 한 번에 받는 항목 수
SCOPE_STALL_POLLS = 1000  # 건수가 기대보다 적은 채 이만큼(약 10초+) 안 바뀌면 색인이 끝난 것으로 보고 검사


class ScopeViolation(RuntimeError):
    """비교용 엔진이 대상 폴더 밖을 색인했거나 항목 수가 맞지 않는다. 비교 전체를 멈춘다."""

    scope_violation = True

    def __init__(self, label: str, detail: str):
        self.engine_label, self.detail = label, detail
        super().__init__(f"{SCOPE_ABORT_TEXT}: {label} — {detail}")


def scope_roots(roots) -> list[str]:
    return [norm_path(str(r)) for r in roots]


def in_scope(full: str, allowed: list[str]) -> bool:
    """대상 폴더 자신이거나 그 아래인가(앞부분만 같은 형제 폴더·'..' 경로는 밖)."""
    if not full:
        return False
    n = norm_path(full)
    if "\\..\\" in n + "\\" or n.endswith("\\.."):
        return False
    return any(n == a or n.startswith(a + "\\") for a in allowed)


def count_entries(root: Path) -> int:
    """대상 폴더 자신 + 그 아래 폴더·파일 수(이름만 센다, 파일 내용·속성은 읽지 않음)."""
    n = 1
    for _dirpath, dirnames, filenames in os.walk(root):
        n += len(dirnames) + len(filenames)
    return n


def scope_tolerance(expected: int, real: bool) -> int:
    """합성 자료는 거의 정확히, 사용자 폴더는 측정 중 파일이 바뀔 수 있어 1% 까지(경로 검사는 따로 엄격)."""
    return max(SCOPE_SLACK, expected // 100) if real else SCOPE_SLACK


def to_rel(full: str, root_norm: str) -> str:
    n = norm_path(full)
    if n == root_norm:
        return ""
    if n.startswith(root_norm + "\\"):
        return n[len(root_norm) + 1:]
    return "!" + n


# ───────────────────────── 자원 측정 ─────────────────────────

def proc_snapshot(pid: int | None) -> dict:
    if not pid:
        return {"status": "unavailable", "reason": "프로세스 없음"}
    try:
        import psutil
        p = psutil.Process(pid)
        m = p.memory_info()
        t = p.cpu_times()
        return {"status": "ok", "working_set": m.rss, "private": getattr(m, "private", None),
                "peak_working_set": getattr(m, "peak_wset", None), "cpu_s": t.user + t.system}
    except Exception as e:  # psutil 없음·접근 거부
        return {"status": "unavailable", "reason": f"{type(e).__name__}: {e}"}


class Sampler:
    """대상 프로세스의 작업 집합·전용 메모리 최대를 50ms 간격으로 잰다."""

    def __init__(self, pid: int | None, interval: float = 0.05):
        self.pid, self.interval = pid, interval
        self.peak_ws = 0
        self.peak_private = 0
        self.samples = 0
        self._stop = threading.Event()
        self._t = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        while not self._stop.is_set():
            s = proc_snapshot(self.pid)
            if s["status"] == "ok":
                self.samples += 1
                self.peak_ws = max(self.peak_ws, s["working_set"] or 0)
                self.peak_private = max(self.peak_private, s["private"] or 0)
            self._stop.wait(self.interval)

    def __enter__(self):
        self.before = proc_snapshot(self.pid)
        self.t0 = time.perf_counter()
        self._t.start()
        return self

    def __exit__(self, *_):
        self._stop.set()
        self._t.join()
        after = proc_snapshot(self.pid)
        wall = time.perf_counter() - self.t0
        self.result = {"wall_s": wall, "samples": self.samples, "peak_working_set": self.peak_ws or None,
                       "peak_private": self.peak_private or None, "status": after["status"]}
        if self.before.get("status") == "ok" and after.get("status") == "ok":
            cpu = after["cpu_s"] - self.before["cpu_s"]
            self.result.update(cpu_s=cpu, cpu_core_pct=100.0 * cpu / wall / (os.cpu_count() or 1) if wall else None)
        else:
            self.result.update(cpu_s=None, cpu_core_pct=None, reason=after.get("reason") or self.before.get("reason"))


# ───────────────────────── 자식 프로세스 환경 ─────────────────────────

def child_env(work: Path) -> dict:
    env = {k: v for k, v in os.environ.items() if "onedrive" not in k.lower()}
    fake = work / "fake-profile"
    for sub in ("AppData/Roaming", "AppData/Local", "Desktop", "Documents", "Downloads"):
        (fake / sub).mkdir(parents=True, exist_ok=True)
    env.update(DOCFIT_FORBID_REAL_DATA="1", USERPROFILE=str(fake), HOME=str(fake),
               APPDATA=str(fake / "AppData/Roaming"), LOCALAPPDATA=str(fake / "AppData/Local"))
    for k in ("CARGO_HOME", "RUSTUP_HOME"):
        if k in os.environ:
            env[k] = os.environ[k]
    return env


# ───────────────────────── 엔진 ─────────────────────────

class Engine:
    key = "engine"
    label = "엔진"
    method = ""
    available = True
    reason: str | None = None
    pid: int | None = None
    supports_relevance = False

    def start(self, roots: list[Path], expected_entries: int) -> dict:
        raise NotImplementedError

    def query(self, text: str, limit: int, sort: str = "name") -> QResult:
        raise NotImplementedError

    def stop(self) -> None:
        pass


class FakeEngine(Engine):
    """Everything·kfind 없이 도구를 시험하는 모의 엔진(메모리 안 목록). mode='folded'|'literal'."""

    def __init__(self, key: str, label: str, mode: str, delay_ms: float = 0.0, fail_start: str | None = None):
        self.key, self.label, self.mode = key, label, mode
        self.method = f"모의 엔진({mode}), 프로세스 내 호출"
        self.delay_ms, self.fail_start = delay_ms, fail_start
        self.supports_relevance = mode == "folded"

    def start(self, roots, expected_entries):
        if self.fail_start:
            raise RuntimeError(self.fail_start)
        t0 = time.perf_counter()
        self.roots = roots
        self.entries: list[tuple[str, Entry]] = []
        for r in roots:
            for e in walk(r):
                self.entries.append((norm_path(str(r / e.rel) if e.rel else str(r)), e))
        return {"launch_to_ready_ms": (time.perf_counter() - t0) * 1000, "entries": len(self.entries),
                "engine_build_ms": None}

    def _match(self, text: str, e: Entry) -> bool:
        name = e.name
        for w in text.split():
            if w.startswith(("-", "!")) and len(w) > 1:
                if self._has(w[1:], name):
                    return False
            elif w.startswith("ext:"):
                if e.is_dir or not name.casefold().endswith("." + w[4:].casefold()):
                    return False
            elif ":" in w or any(c in w for c in "*?|\\"):
                continue
            elif not self._has(w, name):
                return False
        return True

    def _has(self, w: str, name: str) -> bool:
        return fold(w) in fold(name) if self.mode == "folded" else w.casefold() in name.casefold()

    def query(self, text, limit, sort="name"):
        t0 = time.perf_counter()
        hits = [(p, e) for p, e in self.entries if e.rel and self._match(text, e)] if text.strip() else list(self.entries)
        hits.sort(key=lambda x: x[1].name.casefold())
        if self.delay_ms:
            time.sleep(self.delay_ms / 1000)
        root_norm = norm_path(str(self.roots[0]))
        return QResult(len(hits), [to_rel(p, root_norm) for p, _ in hits[:limit]], (time.perf_counter() - t0) * 1000)

    def refresh_new(self, path: Path):
        """모의 엔진은 감시가 없으므로 새 파일을 직접 넣는다(실시간성 경로 시험용)."""
        self.entries.append((norm_path(str(path)), Entry(path.name, path.name, False, 0, time.time())))


class KfindEngine(Engine):
    key = "kfind"
    label = "몽땅검색(kfind names)"
    supports_relevance = True

    def __init__(self, exe: Path, work: Path):
        self.exe, self.work = exe, work
        self.pipe = rf"\\.\pipe\benchev2-{os.getpid()}-{uuid.uuid4().hex[:8]}"
        self.method = ("이 작업 폴더에서 빌드한 kfind.exe --user --no-auto-names, 시험용 이름 있는 파이프에 "
                       "names_query 요청(연결 1회 = 요청 1건, 길이 접두 JSON). 왕복 = 연결~응답 해석")
        self.proc = None
        self._id = 0
        self.allowed: list[str] = []  # start 전에는 어떤 결과 경로도 대상으로 보지 않는다
        if not exe.is_file():
            self.available, self.reason = False, f"kfind.exe 없음({exe.name})"

    def _req(self, payload: dict, timeout: float = 30.0) -> dict:
        self._id += 1
        if payload["command"] not in ("names_build", "names_status"):  # 이 둘은 id 필드를 받지 않는다
            payload = dict(payload, id=self._id)
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        deadline = time.perf_counter() + timeout
        while True:
            try:
                f = open(self.pipe, "r+b", buffering=0)
                break
            except OSError as e:
                busy = isinstance(e, FileNotFoundError) or getattr(e, "winerror", None) in (231, 2)
                if not busy or time.perf_counter() > deadline:
                    raise
                time.sleep(0.002)
        with f:
            f.write(struct.pack("<I", len(body)) + body)
            n = struct.unpack("<I", self._read(f, 4))[0]
            r = json.loads(self._read(f, n).decode("utf-8"))
        # 응답 봉투: {"ok": true, "result": {...}} 또는 {"ok": false, "error": "..."}
        if isinstance(r, dict) and r.get("ok") is True and isinstance(r.get("result"), dict):
            return r["result"]
        return r

    @staticmethod
    def _read(f, n):
        buf = bytearray()
        while len(buf) < n:
            c = f.read(n - len(buf))
            if not c:
                raise OSError("파이프가 닫힘")
            buf.extend(c)
        return bytes(buf)

    def start(self, roots, expected_entries):
        idx = self.work / "kfind-index"
        shutil.rmtree(idx, ignore_errors=True)
        idx.mkdir(parents=True)
        t0 = time.perf_counter()
        self.proc = subprocess.Popen([str(self.exe), "--user", "--index-root", str(idx), "--pipe-name", self.pipe,
                                      "--no-auto-names"], env=child_env(self.work),
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     creationflags=CHILD_CREATIONFLAGS)
        self.pid = self.proc.pid
        _child_started(self.proc)
        self.root_norm = norm_path(str(roots[0]))
        self.allowed = scope_roots(roots)
        r = self._req({"command": "names_build", "roots": [str(p) for p in roots]})
        if r.get("ok") is False:
            raise RuntimeError(f"names_build 실패: {r.get('error')}")
        while True:
            st = self._req({"command": "names_status"})
            if st.get("state") == "ready":
                break
            if st.get("state") == "failed" or time.perf_counter() - t0 > 600:
                raise RuntimeError(f"kfind 색인 실패: {st.get('failed') or st.get('last_error')}")
            time.sleep(0.01)
        return {"launch_to_ready_ms": (time.perf_counter() - t0) * 1000, "entries": st.get("entries"),
                "engine_build_ms": st.get("build_ms"), "heap_bytes": st.get("heap_bytes")}

    def query(self, text, limit, sort="name"):
        t0 = time.perf_counter()
        try:
            r = self._req({"command": "names_query", "text": text, "limit": limit, "sort": sort})
        except Exception as e:
            return QResult(0, [], (time.perf_counter() - t0) * 1000, error=f"{type(e).__name__}: {e}")
        wall = (time.perf_counter() - t0) * 1000
        if "items" not in r:
            return QResult(0, [], wall, error=str(r.get("error", r))[:200])
        fulls = [f"{i['dir']}\\{i['name']}" if i.get("dir") else i["name"] for i in r["items"]]
        if not all(in_scope(f, self.allowed) for f in fulls):
            self.stop()
            raise ScopeViolation(self.label, "질의 결과에 대상 폴더 밖 항목이 보임")
        rels = [to_rel(f, self.root_norm) for f in fulls]
        return QResult(int(r.get("total", 0)), rels, wall, r.get("ms"), r.get("narrowed"))

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc, self.pid = None, None


class EverythingEngine(Engine):
    key = "everything"
    label = "Everything(별도 인스턴스)"

    def __init__(self, src_exe: Path, work: Path):
        self.src, self.work = src_exe, work
        self.instance = f"benchev2-{os.getpid()}-{uuid.uuid4().hex[:6]}"
        self.method = ("설치본 Everything.exe 의 복사본을 -instance 이름·작업 폴더 ini/db 로 띄우고(폴더 색인만), "
                       "그 인스턴스 창에 IPC(WM_COPYDATA QUERY2W)로 질의, 응답 LIST2 해석까지. es.exe·SDK DLL 은 "
                       "이 PC 에 없음")
        # 설치된 Everything 서비스(관리자 권한으로 볼륨을 직접 읽는 길)에 붙지 않게 없는 파이프 이름을 준다.
        self.service_pipe = f"docfit-bench-noservice-{uuid.uuid4().hex[:12]}"
        self.proc = None
        self.client = None
        self.version = None
        self.dir: Path | None = None
        self.allowed: list[str] = []
        self.scope_expected = 0
        self.scope_tol = SCOPE_SLACK
        if not src_exe.is_file():
            self.available, self.reason = False, "Everything.exe 를 찾지 못함"
        elif sys.platform != "win32":
            self.available, self.reason = False, "Windows 가 아님"

    # 드라이브 전체·볼륨을 색인할 수 있는 길은 모두 끈다(BENCHEV4). 키 이름은 설치본 Everything 1.4.1.1032 실행 파일의
    # 설정 이름 표와 그 판이 종료 때 다시 쓴 ini 로 확인했다(docs/BENCHEV4_RESULT_2026-12-05.md).
    VOLUME_OFF_KEYS = (
        "auto_include_fixed_volumes=0", "auto_include_removable_volumes=0",
        "auto_include_fixed_refs_volumes=0", "auto_include_removable_refs_volumes=0",
        "ntfs_volume_guids=", "ntfs_volume_paths=", "ntfs_volume_roots=", "ntfs_volume_includes=",
        "ntfs_volume_include_onlys=", "ntfs_volume_monitors=",
        "refs_volume_guids=", "refs_volume_paths=", "refs_volume_roots=", "refs_volume_includes=",
        "refs_volume_include_onlys=", "refs_volume_monitors=",
        "filelists=",
    )

    def _write_ini(self, roots: list[Path], ini: Path):
        esc = lambda p: str(p).replace("\\", "\\\\")  # noqa: E731 - Everything ini 는 따옴표 안 '\'를 이스케이프로 읽는다
        ini.write_text("\n".join([
            "[Everything]", "app_data=0", "run_as_admin=0", "allow_http_server=0", "allow_etp_server=0",
            "run_in_background=1", "show_tray_icon=0", "check_for_updates_on_startup=0",
            *self.VOLUME_OFF_KEYS, f"service_pipe_name={self.service_pipe}",
            "index_size=1", "index_date_modified=1", "index_folder_size=0",
            "folders=" + ",".join(f'"{esc(p)}"' for p in roots),
            "folder_monitor_changes=" + ",".join("1" for _ in roots), ""]), encoding="utf-8")

    def _abort(self, detail: str):
        """범위 위반: 우리가 띄운 이 인스턴스만 끝내고 그 임시 폴더를 지운 뒤 멈춘다."""
        self.stop()
        if self.dir is not None:
            for _ in range(20):
                shutil.rmtree(self.dir, ignore_errors=True)
                if not self.dir.exists():
                    break
                time.sleep(0.1)
        raise ScopeViolation(self.label, detail)

    def verify_scope(self, extra: int = 0) -> dict:
        """① 전체 항목 수 비교 → ② 전체 항목 경로가 대상 폴더 아래인지. extra = 실시간 시험 파일 지움이 늦게 반영될 몫."""
        tot = max(self.client.query("", 0)[0], self.client.query("*", 0)[0])
        exp, tol = self.scope_expected, self.scope_tol
        if not (exp - tol <= tot <= exp + tol + extra):
            self._abort(f"색인 항목 {tot:,}개, 대상 폴더 항목 {exp:,}개(허용 ±{tol})")
        seen = 0
        while seen < tot:
            _, items = self.client.query("", SCOPE_PAGE, "path", flags=ipc.REQUEST_NAME | ipc.REQUEST_PATH,
                                         offset=seen)
            if not items:
                break
            if not all(in_scope(i.full, self.allowed) for i in items):
                self._abort("대상 폴더 밖 항목이 보임")
            seen += len(items)
        if seen < tot:
            self._abort(f"전체 항목 {tot:,}개 가운데 {seen:,}개만 확인함")
        return {"total": tot, "expected": exp, "tolerance": tol, "checked": seen, "outside": 0}

    def start(self, roots, expected_entries):
        d = self.work / "everything"
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True)
        self.dir = d
        exe = d / "Everything.exe"
        shutil.copy2(self.src, exe)
        ini = d / f"Everything-{self.instance}.ini"
        self._write_ini(roots, ini)
        self.root_norm = norm_path(str(roots[0]))
        self.allowed = scope_roots(roots)
        # 합성 자료는 run_scale 이 훑은 수, 사용자 폴더(real)는 여기서 이름만 세어 기대 건수를 만든다.
        self.scope_expected = expected_entries or sum(count_entries(Path(r)) for r in roots)
        self.scope_tol = scope_tolerance(self.scope_expected, real=not expected_entries)
        t0 = time.perf_counter()
        # 서비스 파이프 이름은 ini(service_pipe_name)로만 준다: 명령줄 '-service-pipe-name' 을 함께 주면 1.4.1.1032 는
        # 인스턴스를 띄우지 않고 바로 끝난다(BENCHEV4 실측).
        self.proc = subprocess.Popen([str(exe), "-instance", self.instance, "-config", str(ini),
                                      "-db", str(d / "bench.db"), "-startup"], env=child_env(self.work), cwd=str(d),
                                     creationflags=CHILD_CREATIONFLAGS)
        self.pid = self.proc.pid
        _child_started(self.proc)
        self.client = ipc.IpcClient(self.instance, self.pid)
        while not self.client.find():
            if self.proc.poll() is not None:
                raise RuntimeError("Everything 별도 인스턴스가 바로 끝남")
            if time.perf_counter() - t0 > 30:
                raise RuntimeError("Everything 별도 인스턴스 창을 찾지 못함")
            time.sleep(0.005)
        self.version = self.client.version()
        last, stable = -1, 0
        need = 2 if expected_entries else 100  # 실제 폴더(--real)는 항목 수를 모르므로 1초 동안 변화 없음
        limit_hi = self.scope_expected + self.scope_tol
        while True:
            tot, _ = self.client.query("", 0)  # 상한 0: 건수만(경로 없음)
            if tot > limit_hi:  # 색인 중에도 대상보다 많아지는 즉시 멈춘다(드라이브를 다 훑을 때까지 기다리지 않음)
                self._abort(f"색인 항목 {tot:,}개가 대상 폴더 항목 {self.scope_expected:,}개(허용 +{self.scope_tol})보다 많음")
            stable = stable + 1 if tot == last else 0
            last = tot
            if tot >= expected_entries and stable >= need:
                break
            if expected_entries and stable >= SCOPE_STALL_POLLS:
                break  # 기대보다 적은 채 멈춤: 아래 범위 검사가 판정한다
            if time.perf_counter() - t0 > 600:
                raise RuntimeError(f"Everything 색인이 끝나지 않음({tot}/{expected_entries})")
            time.sleep(0.01)
        # 마지막 두 번의 '변화 없음' 확인(각 10ms)은 준비 시간에서 뺀다.
        ready_ms = (time.perf_counter() - t0) * 1000 - 10 * need
        scope = self.verify_scope()
        return {"launch_to_ready_ms": ready_ms, "entries": last, "engine_build_ms": None, "version": self.version,
                "scope_check": scope}

    def query(self, text, limit, sort="name"):
        t0 = time.perf_counter()
        try:
            tot, items = self.client.query(text, limit, sort)
        except Exception as e:
            return QResult(0, [], (time.perf_counter() - t0) * 1000, error=f"{type(e).__name__}: {e}")
        wall = (time.perf_counter() - t0) * 1000
        if not all(in_scope(i.full, self.allowed) for i in items):
            self._abort("질의 결과에 대상 폴더 밖 항목이 보임")
        return QResult(tot, [to_rel(i.full, self.root_norm) for i in items], wall)

    def stop(self):
        # 우리가 띄운 프로세스(번호 확인)만 끝낸다. 명령줄 '-exit'는 쓰지 않는다(다른 인스턴스에 전달될 여지 차단).
        if self.client:
            self.client.close()
            self.client = None
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc, self.pid = None, None


# ───────────────────────── 질의 묶음 ─────────────────────────

def load_queries(path: Path = QUERIES_JSON) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return data["queries"]


def load_searchq1_name_queries(path: Path = SEARCHQ1_TSV) -> list[dict]:
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("#") or not line.strip():
            continue
        qid, typ, eng, text, gold = line.split("\t")
        if eng == "name":
            out.append({"id": qid, "type": typ, "text": text, "gold": [int(g) for g in gold.split(",") if g]})
    return out


def query_for(engine_key: str, q: dict) -> str | None:
    if engine_key == "everything":
        return q.get("everything")
    return q.get("kfind")


# ───────────────────────── 실행 ─────────────────────────

@dataclass
class Config:
    scales: list[int]
    rounds: int = 3
    repeats: int = 5
    limit: int = 1000
    realtime_files: int = 5
    realtime_timeout_s: float = 15.0
    idle_s: float = 3.0
    sort: str = "name"
    mode: str = "synthetic"  # synthetic | mock | real
    real_roots: list[str] = field(default_factory=list)


def ensure_corpus(work: Path, scale: int) -> Path:
    """합성 말뭉치(scripts/searchq1_corpus.py --scale). 같은 규모가 이미 있으면 다시 쓰지 않는다."""
    out = work / f"corpus-{scale}"
    mark = out / "benchev2.ok"
    if mark.is_file() and mark.read_text(encoding="utf-8").strip() == str(scale):
        return out / "docs"
    shutil.rmtree(out, ignore_errors=True)
    sys.path.insert(0, str(ROOT / "scripts"))
    import searchq1_corpus as gen
    gen.write_scale_files(out, scale)
    mark.write_text(str(scale), encoding="utf-8")
    return out / "docs"


def gold_rels(corpus_docs: Path) -> dict[int, str]:
    out = {}
    tsv = corpus_docs.parent / "docs.tsv"
    if tsv.is_file():
        for line in tsv.read_text(encoding="utf-8").splitlines():
            i, folder, name = line.split("\t")
            out[int(i)] = norm_path(f"{folder}\\{name}")
    return out


def compare(q: dict, rk: QResult, re_: QResult, limit: int, entries_by_rel: dict[str, Entry]) -> dict:
    truncated = rk.total > limit or re_.total > limit
    a, b = set(rk.rels), set(re_.rels)
    only_k, only_e = sorted(a - b), sorted(b - a)
    reasons: dict[str, int] = {}
    samples: dict[str, list] = {}
    for side, items in (("kfind", only_k), ("everything", only_e)):
        for rel in items:
            e = entries_by_rel.get(rel)
            name = e.name if e else rel.rsplit("\\", 1)[-1]
            text = q["kfind"] if side == "kfind" else q["everything"]
            why = classify(rel, name, side, text, q["kind"], truncated)
            key = f"{side}:{why}"
            reasons[key] = reasons.get(key, 0) + 1
            if len(samples.setdefault(key, [])) < 3:
                samples[key].append(rel)
    union = a | b
    return {"kfind_total": rk.total, "everything_total": re_.total, "count_diff": rk.total - re_.total,
            "truncated": truncated, "only_kfind": len(only_k), "only_everything": len(only_e),
            "jaccard": (len(a & b) / len(union)) if union else 1.0, "reasons": reasons, "samples": samples}


def oracle_counts(q: dict, listing: list[Entry]) -> dict | None:
    """일반 낱말만 있는 같은 질의에 대해 실제 목록에서 '글자 그대로'(Everything 기본)와 '접어 비교'(몽땅검색) 건수를 센다.
    상한을 넘어 항목 비교가 안 되는 건수 차도 이 두 수로 설명할 수 있다. 대상 폴더 자신은 뺀다."""
    k, e = q.get("kfind"), q.get("everything")
    if not k or k != e or plain_words(k) != k.split() or not listing:
        return None
    words = k.split()
    lit = fol = 0
    for x in listing:
        if not x.rel:
            continue
        low, f = x.name.casefold(), fold(x.name)
        lit += all(w.casefold() in low for w in words)
        fol += all(fold(w) in f for w in words)
    return {"literal": lit, "folded": fol}


def annotate_oracle(scale_data: dict, queries: list[dict], listing: list[Entry]) -> None:
    for q in queries:
        c = scale_data["consistency"].get(q["id"])
        if not c or "count_diff" not in c:
            continue
        o = oracle_counts(q, listing)
        if o is None:
            continue
        c["oracle"] = o
        c["explained_by_fold"] = (c["kfind_total"] == o["folded"] and c["everything_total"] == o["literal"]
                                  and c["count_diff"] != 0)


def realtime_probe(engines: list[Engine], target_dir: Path, rnd: int, n: int, timeout: float) -> dict:
    out = {e.key: [] for e in engines}
    misses = {e.key: 0 for e in engines}
    for k in range(n):
        token = f"benchev2rt{rnd}x{k}x{uuid.uuid4().hex[:8]}"
        path = target_dir / f"{token}.txt"
        t0 = time.perf_counter()
        path.write_bytes(b"benchev2")
        for e in engines:
            if isinstance(e, FakeEngine):
                e.refresh_new(path)
        pending = {e.key: e for e in engines}
        while pending and time.perf_counter() - t0 < timeout:
            for key, e in list(pending.items()):
                r = e.query(token, 5)
                if r.total >= 1:
                    out[key].append((time.perf_counter() - t0) * 1000)
                    del pending[key]
            time.sleep(0.002)
        for key in pending:
            misses[key] += 1
        path.unlink(missing_ok=True)
        time.sleep(0.3)
    return {k: {"ms": v, "summary": summarize(v), "timeouts": misses[k]} for k, v in out.items()}


def order_avoiding_extension(qs: list[dict], seed: int) -> list[dict]:
    """같은 엔진에 '앞 질의를 늘린 질의'가 바로 이어지지 않게(몽땅검색 좁히기 캐시 회피) 섞는다."""
    rng = random.Random(seed)
    for _ in range(50):
        order = qs[:]
        rng.shuffle(order)
        if all(not (order[i]["kfind"] or "").startswith(order[i - 1]["kfind"] or "\0") for i in range(1, len(order))):
            return order
    return qs


def run_scale(engines: list[Engine], roots: list[Path], cfg: Config, queries: list[dict], log=print,
              rt_dir: Path | None = None, gold: dict[int, str] | None = None) -> dict:
    root = roots[0]
    listing = walk(root) if cfg.mode != "real" else []
    entries_by_rel = {norm_path(e.rel): e for e in listing}
    expected = len(listing) if listing else 0
    usable = [e for e in engines if e.available]
    res: dict = {"files": sum(1 for e in listing if not e.is_dir), "folders": sum(1 for e in listing if e.is_dir),
                 "rounds": [], "latency": {}, "consistency": {}, "top1": None}
    lat = {e.key: {q["id"]: {"cold": [], "warm": [], "first": [], "engine_ms": [], "errors": 0, "narrowed": 0}
                   for q in queries} for e in usable}
    for rnd in range(1, cfg.rounds + 1):
        rinfo: dict = {"round": rnd, "index": {}, "resources": {}, "realtime": None}
        order = usable if rnd % 2 else list(reversed(usable))
        try:
            for e in order:
                log(f"  회차 {rnd}: {e.label} 시작·색인")
                try:
                    info = e.start(roots, expected)
                except ScopeViolation:
                    raise  # 범위 위반은 '측정 못 함'이 아니라 비교 전체 중단(아래 finally 가 모든 엔진을 끝낸다)
                except Exception as err:  # 별도 인스턴스를 못 만들면 그 엔진만 '측정 못 함'
                    e.stop()
                    e.available, e.reason = False, f"시작·색인 실패: {err}"
                    log(f"  {e.label}: 측정 못 함({err})")
                    continue
                info["resources_at_ready"] = proc_snapshot(e.pid)
                rinfo["index"][e.key] = info
            usable = [e for e in usable if e.available]
            # 차가운: 새로 띄운 엔진에 그 질의를 처음 보냄(엔진 순서는 질의마다 번갈아).
            for i, q in enumerate(queries):
                for e in (usable if i % 2 == 0 else list(reversed(usable))):
                    text = query_for(e.key, q)
                    if text is None:
                        continue
                    r = e.query(text, cfg.limit, cfg.sort)
                    slot = lat[e.key][q["id"]]
                    if r.error:
                        slot["errors"] += 1
                        slot.setdefault("error_text", r.error)
                    else:
                        slot["cold"].append(r.wall_ms)
                    if rnd == 1:
                        res.setdefault("_first_results", {}).setdefault(q["id"], {})[e.key] = r
            sampled = {}
            samplers = {e.key: Sampler(e.pid) for e in usable}
            for s in samplers.values():
                s.__enter__()
            try:
                last = None
                for rep in range(cfg.repeats):
                    # 전체 결과(상한 N)와 첫 결과(상한 1)를 따로 섞은 순서로 돈다: 같은 글이 잇달아 가지 않게.
                    for phase, lim in (("warm", cfg.limit), ("first", 1)):
                        order_q = order_avoiding_extension(queries, rnd * 1000 + rep * 2 + (phase == "first"))
                        if last is not None and order_q[0] is last:
                            order_q = order_q[1:] + order_q[:1]
                        last = order_q[-1]
                        for i, q in enumerate(order_q):
                            for e in (usable if (i + rep) % 2 == 0 else list(reversed(usable))):
                                text = query_for(e.key, q)
                                if text is None:
                                    continue
                                slot = lat[e.key][q["id"]]
                                r = e.query(text, lim, cfg.sort)
                                if r.error:
                                    slot["errors"] += 1
                                    slot.setdefault("error_text", r.error)
                                    continue
                                slot[phase].append(r.wall_ms)
                                if phase == "warm" and r.engine_ms is not None:
                                    slot["engine_ms"].append(r.engine_ms)
                                if r.narrowed:
                                    slot["narrowed"] += 1
            finally:
                for k, s in samplers.items():
                    s.__exit__(None, None, None)
                    sampled[k] = s.result
            rinfo["resources"]["query_phase"] = sampled
            idle = {}
            before = {e.key: proc_snapshot(e.pid) for e in usable}
            time.sleep(cfg.idle_s)
            for e in usable:
                after = proc_snapshot(e.pid)
                b = before[e.key]
                idle[e.key] = ({"cpu_s": after["cpu_s"] - b["cpu_s"], "working_set": after["working_set"],
                                "private": after["private"]} if after["status"] == "ok" and b["status"] == "ok"
                               else {"status": "unavailable", "reason": after.get("reason")})
            rinfo["resources"]["idle"] = idle
            if rt_dir is not None and cfg.realtime_files:
                log(f"  회차 {rnd}: 실시간성(새 파일 {cfg.realtime_files}개)")
                rinfo["realtime"] = realtime_probe(usable, rt_dir, rnd, cfg.realtime_files, cfg.realtime_timeout_s)
            if rnd == 1 and gold:
                res["top1"] = top1_eval(usable, gold)
            # 회차 끝에도 범위를 다시 확인한다(측정 중 감시·다시 훑기로 범위가 넓어졌는지).
            for e in usable:
                check = getattr(e, "verify_scope", None)
                if check is not None:
                    rinfo["index"].setdefault(e.key, {})["scope_check_end"] = check(extra=cfg.realtime_files)
        finally:
            for e in usable:
                e.stop()
        res["rounds"].append(rinfo)
    first = res.pop("_first_results", {})
    for q in queries:
        rs = first.get(q["id"], {})
        if "kfind" in rs and "everything" in rs and not rs["kfind"].error and not rs["everything"].error:
            res["consistency"][q["id"]] = compare(q, rs["kfind"], rs["everything"], cfg.limit, entries_by_rel)
        else:
            res["consistency"][q["id"]] = {k: {"total": v.total, "error": v.error} for k, v in rs.items()}
    annotate_oracle(res, queries, listing)
    for key, per in lat.items():
        if not any(e.key == key and e.available for e in engines):
            continue
        res["latency"][key] = {qid: {"cold": summarize(v["cold"]), "warm": summarize(v["warm"]),
                                     "first": summarize(v["first"]), "engine_ms": summarize(v["engine_ms"]),
                                     "errors": v["errors"], "error_text": v.get("error_text"),
                                     "narrowed": v["narrowed"], "raw": {k: v[k] for k in ("cold", "warm", "first")}}
                               for qid, v in per.items()}
    return res


def top1_eval(engines: list[Engine], gold_map: dict[int, str]) -> dict:
    qs = load_searchq1_name_queries()
    out = {}
    for e in engines:
        sort = "relevance" if e.supports_relevance else "name"
        by_type: dict[str, list[int]] = {}
        hit1 = hit10 = 0
        for q in qs:
            r = e.query(q["text"], 10, sort)
            golds = {gold_map[g] for g in q["gold"] if g in gold_map}
            h1 = bool(r.rels[:1]) and r.rels[0] in golds
            h10 = any(x in golds for x in r.rels[:10])
            hit1 += h1
            hit10 += h10
            by_type.setdefault(q["type"], [0, 0, 0])
            t = by_type[q["type"]]
            t[0] += 1
            t[1] += h1
            t[2] += h10
        out[e.key] = {"sort": sort, "n": len(qs), "top1": hit1 / len(qs) if qs else None,
                      "top10": hit10 / len(qs) if qs else None,
                      "by_type": {k: {"n": v[0], "top1": v[1] / v[0], "top10": v[2] / v[0]} for k, v in by_type.items()}}
    return out


def machine_info() -> dict:
    info = {"os": platform.platform(terse=True), "cpu": platform.processor() or None,
            "logical_cpus": os.cpu_count(), "python": platform.python_version()}
    try:
        import psutil
        info["ram_bytes"] = psutil.virtual_memory().total
    except Exception:
        info["ram_bytes"] = None
    return info


def run(cfg: Config, work: Path, kfind_exe: Path | None, everything_exe: Path | None, log=print,
        engine_factory=None) -> dict:
    work.mkdir(parents=True, exist_ok=True)
    queries = load_queries()
    result = {"schema": SCHEMA, "started": _dt.datetime.now().isoformat(timespec="seconds"), "mode": cfg.mode,
              "machine": machine_info(),
              "settings": {"scales": cfg.scales, "rounds": cfg.rounds, "repeats": cfg.repeats, "limit": cfg.limit,
                           "sort": cfg.sort, "realtime_files": cfg.realtime_files, "idle_s": cfg.idle_s},
              "queries": queries, "engines": {}, "scales": {}}
    for scale in cfg.scales:
        if engine_factory is not None:
            engines: list[Engine] = engine_factory()
        elif cfg.mode == "mock":
            engines = [FakeEngine("kfind", "모의 몽땅검색", "folded"),
                                     FakeEngine("everything", "모의 Everything", "literal")]
        else:
            engines = [KfindEngine(kfind_exe or Path("kfind.exe"), work / "engines"),
                       EverythingEngine(everything_exe or EVERYTHING_DEFAULT, work / "engines")]
        for e in engines:
            result["engines"][e.key] = {"label": e.label, "method": e.method, "available": e.available,
                                        "reason": e.reason}
        if cfg.mode == "real":
            roots = [Path(p) for p in cfg.real_roots]
            rt = work / "realtime"
            rt.mkdir(parents=True, exist_ok=True)
            roots = roots + [rt]
            gold = None
        else:
            log(f"규모 {scale:,}: 합성 말뭉치 준비")
            docs = ensure_corpus(work, scale)
            roots, rt = [docs], docs / "가람시"
            gold = gold_rels(docs)
        log(f"규모 {scale:,}: 측정")
        data = run_scale(engines, roots, cfg, queries, log, rt_dir=rt, gold=gold)
        for e in engines:
            result["engines"][e.key].update(available=e.available, reason=e.reason)
            if getattr(e, "version", None):
                result["engines"][e.key]["version"] = e.version
        result["scales"][str(scale)] = data
    result["finished"] = _dt.datetime.now().isoformat(timespec="seconds")
    return result


# ───────────────────────── 보고서 ─────────────────────────

def _ms(v):
    return "—" if v is None else (f"{v:.2f}" if v < 10 else f"{v:.1f}")


def _mb(v):
    return "—" if not v else f"{v / 1048576:.1f}"


def qlabel(q: dict) -> str:
    k, e = q.get("kfind"), q.get("everything")
    if k and e and k != e:
        return f"`{k}` ↔ `{e}`"
    return f"`{k or e}`"


def render_markdown(result: dict) -> str:
    L: list[str] = []
    eng = result["engines"]
    k_ok, e_ok = eng.get("kfind", {}).get("available"), eng.get("everything", {}).get("available")
    L.append(f"# 몽땅검색 대 Everything 검색 성능 비교 ({result['started'][:10]})\n")
    if result["mode"] == "mock":
        L.append("> **모의 실행**: 두 엔진 모두 프로세스 내 모의 엔진이다. 수치는 도구 동작 확인용이며 의미가 없다.\n")
    s = result["settings"]
    m = result["machine"]
    L.append("## 측정 방법\n")
    L.append(f"- 기계: {m.get('os')}, 논리 CPU {m.get('logical_cpus')}개, RAM {_mb(m.get('ram_bytes'))} MB")
    L.append(f"- 규모: {', '.join(f'{x:,}' for x in s['scales'])} 파일 / 회차 {s['rounds']} (회차마다 두 엔진을 새로 띄워 "
             f"처음부터 색인) / 따뜻한 반복 {s['repeats']} / 상한 {s['limit']}건 / 정렬 {s['sort']}(이름 오름차순)")
    for key, e in eng.items():
        state = "사용" if e.get("available") else f"**측정 못 함**({e.get('reason')})"
        ver = f", 판 {e['version']}" if e.get("version") else ""
        L.append(f"- {e['label']}: {state}{ver}. 호출 방법: {e['method']}")
    L.append("- 시간 정의: **첫 결과** = 상한 1건 질의 왕복, **전체 결과** = 상한 N건 질의 왕복(두 클라이언트 모두 "
             "결과를 한 번에 돌려주므로 흘려보내기(streaming) 첫 항목 시간은 없다). **차가운** = 엔진을 새로 띄워 색인을 "
             "마친 직후 그 질의를 처음 보낸 회(OS 파일 캐시는 비우지 않음, 두 엔진 같은 조건). **따뜻한** = 그 뒤 반복.")
    L.append("- 공정성: 같은 대상 폴더·같은 질의 뜻·같은 정렬·같은 상한. 엔진 순서를 질의·반복마다 번갈아 바꾸고, "
             "같은 엔진에 앞 질의를 늘린 질의가 바로 이어지지 않게 섞었다(몽땅검색 좁히기 캐시 회피).\n")
    for scale, d in result["scales"].items():
        L.append(f"## 규모 {int(scale):,} 파일 (폴더 {d['folders']:,}개)\n")
        L.append("### 색인\n")
        L.append("| 항목 | 몽땅검색 | Everything |\n|---|---:|---:|")
        def idx(key, field):
            vals = [r["index"].get(key, {}).get(field) for r in d["rounds"]]
            return [v for v in vals if isinstance(v, (int, float))]
        for label, fld, fmt in (("실행~색인 완료(ms, 중앙값)", "launch_to_ready_ms", _ms),
                                ("색인 항목 수", "entries", lambda v: "—" if v is None else f"{int(v):,}")):
            kv, ev = idx("kfind", fld), idx("everything", fld)
            L.append(f"| {label} | {fmt(percentile(kv, .5)) if kv else '측정 못 함'} | "
                     f"{fmt(percentile(ev, .5)) if ev else '측정 못 함'} |")
        kb = idx("kfind", "engine_build_ms")
        L.append(f"| 엔진 내부 색인 시간(ms, 중앙값) | {_ms(percentile(kb, .5)) if kb else '—'} | 제공 안 함 |")
        for label, path in (("색인 직후 작업 집합(MB)", ("resources_at_ready", "working_set")),
                            ("색인 직후 전용 메모리(MB)", ("resources_at_ready", "private")),
                            ("색인까지 CPU 시간(s)", ("resources_at_ready", "cpu_s"))):
            row = []
            for key in ("kfind", "everything"):
                vals = [r["index"].get(key, {}).get(path[0], {}).get(path[1]) for r in d["rounds"]]
                vals = [v for v in vals if isinstance(v, (int, float))]
                if not vals:
                    row.append("측정 못 함")
                elif "MB" in label:
                    row.append(_mb(percentile(vals, .5)))
                else:
                    row.append(f"{percentile(vals, .5):.2f}")
            L.append(f"| {label} | {row[0]} | {row[1]} |")
        for label, fld in (("질의 구간 최대 작업 집합(MB)", "peak_working_set"), ("질의 구간 최대 전용 메모리(MB)", "peak_private"),
                           ("질의 구간 CPU 코어 대비 평균(%)", "cpu_core_pct")):
            row = []
            for key in ("kfind", "everything"):
                vals = [r["resources"].get("query_phase", {}).get(key, {}).get(fld) for r in d["rounds"]]
                vals = [v for v in vals if isinstance(v, (int, float))]
                row.append("측정 못 함" if not vals else (_mb(max(vals)) if "MB" in label else f"{percentile(vals, .5):.1f}"))
            L.append(f"| {label} | {row[0]} | {row[1]} |")
        row = []
        for key in ("kfind", "everything"):
            vals = [r["resources"].get("idle", {}).get(key, {}).get("cpu_s") for r in d["rounds"]]
            vals = [v for v in vals if isinstance(v, (int, float))]
            row.append("측정 못 함" if not vals else f"{percentile(vals, .5) * 1000:.0f}")
        L.append(f"| 유휴 {s['idle_s']:.0f}초 CPU 시간(ms) | {row[0]} | {row[1]} |")
        rts = {k: [] for k in ("kfind", "everything")}
        tos = {k: 0 for k in rts}
        for r in d["rounds"]:
            for k in rts:
                if r.get("realtime") and k in r["realtime"]:
                    rts[k] += r["realtime"][k]["ms"]
                    tos[k] += r["realtime"][k]["timeouts"]
        def rt(k):
            if not rts[k] and not tos[k]:
                return "측정 못 함"
            return f"{_ms(percentile(rts[k], .5))} / {_ms(percentile(rts[k], .95))} (놓침 {tos[k]})"
        L.append(f"| 새 파일이 검색에 나올 때까지(ms, 중앙값/p95) | {rt('kfind')} | {rt('everything')} |\n")
        L.append("### 질의 응답 시간(ms, 클라이언트 왕복)\n")
        L.append("| 질의 | 종류 | 몽땅 따뜻 중앙값 | 몽땅 p95 | 몽땅 첫 결과 | 몽땅 차가움 | Every 따뜻 중앙값 | Every p95 | "
                 "Every 첫 결과 | Every 차가움 |\n|---|---|---:|---:|---:|---:|---:|---:|---:|---:|")
        for q in result["queries"]:
            cells = []
            for key in ("kfind", "everything"):
                text = query_for(key, q)
                st = d["latency"].get(key, {}).get(q["id"])
                if text is None:
                    cells += ["해당 없음"] * 4
                elif st is None:
                    cells += ["측정 못 함"] * 4
                elif not st["warm"]["n"]:
                    cells += [f"오류({(st.get('error_text') or '')[:30]})", "—", "—", "—"]
                else:
                    cells += [_ms(st["warm"]["median"]), _ms(st["warm"]["p95"]), _ms(st["first"]["median"]),
                              _ms(st["cold"]["median"])]
            L.append(f"| {qlabel(q)} | {q['kind']} | " + " | ".join(cells) + " |")
        allw = {k: [x for st in d["latency"].get(k, {}).values() for x in st["raw"]["warm"]] for k in ("kfind", "everything")}
        nar = sum(st["narrowed"] for st in d["latency"].get("kfind", {}).values())
        if nar:
            L.append(f"\n몽땅검색이 앞 질의 결과 안에서 좁혀 답한 응답(narrowed): {nar}건.")
        L.append(f"\n전체 따뜻한 왕복 중앙값: 몽땅검색 {_ms(percentile(allw['kfind'], .5))} ms, "
                 f"Everything {_ms(percentile(allw['everything'], .5))} ms "
                 f"(p95 {_ms(percentile(allw['kfind'], .95))} / {_ms(percentile(allw['everything'], .95))}).\n")
        L.append("### 결과 일치도(회차 1 차가운 질의의 결과로 비교)\n")
        L.append("| 질의 | 몽땅 건수 | Every 건수 | 차 | 몽땅만 | Every만 | 겹침(자카드) | 이유 |\n|---|---:|---:|---:|---:|---:|---:|---|")
        for q in result["queries"]:
            c = d["consistency"].get(q["id"], {})
            if "kfind_total" not in c:
                errs = "; ".join(f"{k} {v.get('error')}" for k, v in c.items() if isinstance(v, dict) and v.get("error"))
                na = q.get("na") or q.get("na_kfind")
                L.append(f"| {qlabel(q)} | — | — | — | — | — | — | " +
                         (f"해당 없음: {na} |" if na else f"비교 못 함(오류: {errs or '결과 없음'}) |"))
                continue
            why = "; ".join(f"{'몽땅만' if k.startswith('kfind') else 'Every만'} {REASONS[k.split(':')[1]]} {v}"
                            for k, v in sorted(c["reasons"].items())) or "일치"
            if c["truncated"]:
                why = "(상한 초과: 건수만 온전 비교) " + why
            if c.get("explained_by_fold"):
                o = c["oracle"]
                why += (f" — **건수 차 설명됨**: 실제 목록에서 글자 그대로 {o['literal']:,}건, 구분 기호를 빼고 비교하면 "
                        f"{o['folded']:,}건(차 {o['folded'] - o['literal']:,} = 이름 비교 규칙 차)")
            elif c.get("oracle") and c["count_diff"]:
                o = c["oracle"]
                why += f" — 건수 차 미설명(목록 기준 글자 그대로 {o['literal']:,} / 접어 비교 {o['folded']:,})"
            L.append(f"| {qlabel(q)} | {c['kfind_total']:,} | {c['everything_total']:,} | {c['count_diff']:+,} | "
                     f"{c['only_kfind']} | {c['only_everything']} | {c['jaccard']:.3f} | {why} |")
        same = sum(1 for c in d["consistency"].values() if "count_diff" in c and c["count_diff"] == 0)
        both = sum(1 for c in d["consistency"].values() if "count_diff" in c)
        L.append(f"\n건수가 같은 질의 {same}/{both}.\n")
        notes = [f"- {qlabel(q)}: {q['note']}" for q in result["queries"] if q.get("note")]
        if notes:
            L.append("질의 주석:\n" + "\n".join(notes) + "\n")
        if d.get("top1"):
            L.append("### 1위 적중률(SEARCHQ1 파일명 질의, 정답은 생성 속성)\n")
            L.append("| 엔진 | 정렬 | 질의 수 | 1위 적중 | 상위 10 적중 |\n|---|---|---:|---:|---:|")
            for key, t in d["top1"].items():
                L.append(f"| {eng[key]['label']} | {t['sort']} | {t['n']} | {t['top1']:.1%} | {t['top10']:.1%} |")
            types = sorted({ty for t in d["top1"].values() for ty in t["by_type"]})
            L.append("\n| 유형 | " + " | ".join(f"{eng[k]['label']} 1위/10위" for k in d["top1"]) + " |\n|---|" +
                     "---:|" * len(d["top1"]))
            for ty in types:
                L.append(f"| {ty} | " + " | ".join(
                    f"{t['by_type'][ty]['top1']:.0%} / {t['by_type'][ty]['top10']:.0%}" if ty in t["by_type"] else "—"
                    for t in d["top1"].values()) + " |")
            L.append("")
    return "\n".join(L) + "\n"


# ───────────────────────── 명령줄 ─────────────────────────

def find_kfind(arg: str | None) -> Path | None:
    if arg:
        return Path(arg)
    for c in KFIND_CANDIDATES:
        if str(c) and c.is_file():
            return c
    return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="몽땅검색 대 Everything 검색 성능 비교(BENCHEV2)")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--quick", action="store_true", help="1만 파일, 3회차, 반복 5(기본)")
    g.add_argument("--full", action="store_true", help="1만·10만 파일, 3회차, 반복 10")
    g.add_argument("--mock", action="store_true", help="모의 엔진 두 개로 도구만 시험(Everything·kfind 불필요)")
    g.add_argument("--real", action="store_true", help="사용자가 직접: --roots 폴더를 두 엔진이 색인해 비교")
    ap.add_argument("--roots", nargs="*", default=[], help="--real 대상 폴더")
    ap.add_argument("--yes", default=None, help=f"--real 확인 문구('{REAL_CONFIRM}')를 미리 넣음")
    ap.add_argument("--scales", type=lambda s: [int(x) for x in s.split(",")], help="파일 수 목록(쉼표)")
    ap.add_argument("--rounds", type=int)
    ap.add_argument("--repeats", type=int)
    ap.add_argument("--limit", type=int, default=1000)
    ap.add_argument("--realtime-files", type=int, default=5)
    ap.add_argument("--idle", type=float, default=3.0)
    ap.add_argument("--work", type=Path, help="작업 폴더(말뭉치·엔진 색인). 기본: 임시 폴더 아래 benchev2-work")
    ap.add_argument("--kfind", help="kfind.exe 경로(기본: CARGO_TARGET_DIR/release/kfind.exe)")
    ap.add_argument("--everything", help="Everything.exe 경로(복사해서 별도 인스턴스로 띄움)")
    ap.add_argument("--no-everything", action="store_true", help="Everything 쪽을 '측정 못 함'으로 두고 몽땅검색만")
    ap.add_argument("--out", type=Path, default=Path("benchev2-out"), help="결과 JSON·MD 를 쓸 폴더")
    ap.add_argument("--render", type=Path, help="이미 만든 결과 JSON 을 다시 보고서로(측정 없음). --work 가 있으면 "
                                                  "그 말뭉치로 건수 차 설명(oracle)을 다시 붙인다")
    a = ap.parse_args(argv)

    if a.render:
        result = json.loads(a.render.read_text(encoding="utf-8"))
        if a.work and result.get("mode") == "synthetic":
            for scale, d in result["scales"].items():
                docs = a.work / f"corpus-{scale}" / "docs"
                if docs.is_dir():
                    annotate_oracle(d, result["queries"], walk(docs))
            a.render.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        md = a.render.with_suffix(".md")
        md.write_text(render_markdown(result), encoding="utf-8")
        print(f"보고: {md}")
        return 0

    if a.full:
        cfg = Config(scales=[10000, 100000], rounds=3, repeats=10)
    elif a.mock:
        cfg = Config(scales=[1000], rounds=3, repeats=3, realtime_files=2, idle_s=0.2, mode="mock")
    elif a.real:
        cfg = Config(scales=[0], rounds=3, repeats=5, mode="real", real_roots=a.roots)
    else:
        cfg = Config(scales=[10000], rounds=3, repeats=5)
    cfg.scales = a.scales or cfg.scales
    cfg.rounds = a.rounds or cfg.rounds
    cfg.repeats = a.repeats or cfg.repeats
    cfg.limit = a.limit
    if not a.mock:
        cfg.realtime_files = a.realtime_files
        cfg.idle_s = a.idle
    if cfg.rounds < 3 and not a.mock:
        print("경고: 회차가 3 미만이면 차가운 측정 표본이 부족합니다", file=sys.stderr)

    if a.real:
        if not a.roots or not all(Path(r).is_absolute() and Path(r).is_dir() for r in a.roots):
            print("--real 에는 있는 절대 경로 폴더를 --roots 로 주어야 합니다", file=sys.stderr)
            return 2
        print("[--real] 다음 폴더를 몽땅검색(시험용 kfind)과 Everything(별도 인스턴스)이 각각 처음부터 색인합니다:")
        for r in a.roots:
            print(f"  - {r}")
        print("  · 사용자의 Everything·설치된 몽땅검색 색인 서비스는 건드리지 않습니다.")
        print("  · 두 엔진이 폴더를 훑는 동안 디스크·CPU 를 씁니다. 결과 JSON 에는 경로 대신 건수·통계만 남깁니다.")
        answer = a.yes if a.yes is not None else input(f"계속하려면 '{REAL_CONFIRM}' 라고 입력: ")
        if answer.strip() != REAL_CONFIRM:
            print("취소했습니다.")
            return 1

    work = a.work or Path(os.environ.get("TEMP", ".")) / "benchev2-work"
    kexe = find_kfind(a.kfind)
    eexe = Path(a.everything) if a.everything else EVERYTHING_DEFAULT
    if a.no_everything:
        eexe = Path("__no_everything__")
    t0 = time.perf_counter()
    try:
        result = run(cfg, work, kexe, eexe)
    except ScopeViolation as err:
        print(f"{err}\n비교용 엔진을 끝내고 그 임시 색인을 지웠습니다. 결과는 저장하지 않았습니다.")
        return 3
    result["elapsed_s"] = time.perf_counter() - t0
    if a.real:
        for d in result["scales"].values():
            for c in d["consistency"].values():
                c.pop("samples", None)
    a.out.mkdir(parents=True, exist_ok=True)
    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    jp = a.out / f"benchev2-{result['mode']}-{stamp}.json"
    mp = a.out / f"benchev2-{result['mode']}-{stamp}.md"
    jp.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    mp.write_text(render_markdown(result), encoding="utf-8")
    print(f"결과: {jp}\n보고: {mp}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
