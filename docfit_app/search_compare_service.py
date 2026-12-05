"""BENCHEV3: 검색 성능 비교(몽땅검색 대 Everything) — 앱 설정 `search_compare_everything` 이 켜졌을 때만 동작한다.

측정 자체는 BENCHEV2 도구(`bench/search_vs_everything.py`)를 그대로 쓴다. 이 모듈은 그 도구를 앱에서 안전하게 돌리는
껍데기다.

- 설정이 꺼져 있으면 `state` 는 {'enabled': False} 만 돌려주고, 다른 명령은 FEATURE_OFF 로 거절한다. 이때는 Everything
  설치 탐색·파일 검사·프로세스·스레드·도구 가져오기가 하나도 일어나지 않는다(시험으로 확인).
- 사용자의 Everything 은 건드리지 않는다. 도구가 설치본 Everything.exe 를 임시 폴더로 복사해 '별도 이름의 인스턴스'로
  띄우고(작업 폴더 ini·db, 폴더 색인만), 끝나면 그 프로세스 번호만 끝낸다. 몽땅검색도 시험용 kfind 를 별도 파이프로 띄운다.
- 엔진 프로세스는 '낮은 우선순위'로 띄우고, 이 서비스가 만든 작업 개체(Job)에 넣어 앱이 갑자기 끝나도 함께 끝나게 한다.
  임시 폴더는 끝·취소·실패·앱 종료 때 지운다.
- 사용자가 퀵몽땅검색 창이나 앱 몽땅검색을 쓰는 동안은 질의를 멈추고 기다린다(양보). 설정을 끄면 바로 취소한다.
- 색인 범위 안전 장치(BENCHEV4, 도구 쪽): 비교용 엔진이 대상(합성 자료 또는 고른 폴더 + 앱의 임시 시험 폴더) 밖 항목을
  하나라도 보이거나 전체 항목 수가 맞지 않으면 그 엔진을 끄고 임시 색인을 지운 뒤 '범위가 맞지 않아 중단했어요'로 실패한다.
- 네트워크 접속 없음.
- 화면·저장 결과에서 경로·파일명은 기본으로 가린다(`show_paths` 를 켜야 보인다).
"""
from __future__ import annotations

import atexit
import datetime as _dt
import importlib.util
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .api_contract import ServiceError

SETTING_KEY = "search_compare_everything"
WORK_PREFIX = "docfit-searchcompare-"
# 낮은 우선순위 + 콘솔 창 숨김(kfind 는 콘솔 프로그램).
BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
KTM_WINDOW_CLASS = "HwpAutoDocFit.MongttangSearch"
USER_SEARCH_QUIET_S = 5.0
REALTIME_TOKEN = "benchev2rt"

# BENCHEV4: 비교용 엔진이 대상(합성 자료·고른 폴더) 밖 항목을 색인한 것이 보이면 바로 멈추고 이 문구를 보인다.
SCOPE_FAILED_TEXT = ("범위가 맞지 않아 중단했어요. 비교용 프로그램이 고른 범위 밖의 파일 이름까지 읽으려 해서 바로 끄고 "
                     "임시 색인을 지웠어요. 평소 쓰는 Everything 과 내 파일은 그대로예요.")

STATE_TEXT = {
    "idle": "준비됨",
    "running": "비교하는 중",
    "paused": "검색 창을 쓰는 중이라 잠시 멈췄어요",
    "cleaning": "정리하는 중",
    "done": "비교를 마쳤어요",
    "cancelled": "취소했어요",
    "failed": "비교하지 못했어요",
}


class Cancelled(BaseException):
    """취소·설정 끔·앱 종료. 측정 도구의 `except Exception`(엔진 하나 실패 처리)에 먹히지 않도록 BaseException."""


def _bench_dir() -> Path:
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base) / "bench"
    return Path(__file__).resolve().parents[1] / "bench"


def load_bench():
    """BENCHEV2 도구 모듈. 설정이 켜진 뒤 처음 실행할 때만 가져온다."""
    name = "search_vs_everything"
    if name in sys.modules:
        return sys.modules[name]
    path = _bench_dir() / "search_vs_everything.py"
    if not path.is_file():
        raise ServiceError("ENGINE_MISSING", "검색 비교 도구를 찾을 수 없습니다. 앱을 다시 설치해 주세요.")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # dataclass 가 모듈을 찾을 수 있게(파이썬 3.14)
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(name, None)
        raise
    return module


def everything_candidates(environ=None) -> List[Path]:
    """Everything.exe 가 흔히 있는 자리(파일 존재만 본다. 실행 중인 프로세스·레지스트리는 보지 않는다)."""
    env = os.environ if environ is None else environ
    out = []
    for var in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)"):
        if env.get(var):
            out.append(Path(env[var]) / "Everything" / "Everything.exe")
    if env.get("LOCALAPPDATA"):
        out.append(Path(env["LOCALAPPDATA"]) / "Programs" / "Everything" / "Everything.exe")
    seen, unique = set(), []
    for p in out:
        key = str(p).casefold()
        if key not in seen:
            seen.add(key)
            unique.append(p)
    return unique


def find_everything(is_file=Path.is_file, environ=None) -> Optional[Path]:
    for p in everything_candidates(environ):
        if is_file(p):
            return p
    return None


def find_kfind() -> Optional[Path]:
    from .kfind_process import find_kfind_exe
    return find_kfind_exe()


def ktm_window_visible() -> bool:
    """퀵몽땅검색 창이 화면에 떠 있는지(사용자가 검색 창을 쓰는 중)."""
    if os.name != "nt":
        return False
    try:
        import ctypes
        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW(KTM_WINDOW_CLASS, None)
        return bool(hwnd) and bool(user32.IsWindowVisible(hwnd))
    except Exception:
        return False


class _KillOnCloseJob:
    """자식 프로세스를 담는 작업 개체. 이 프로세스가 끝나 핸들이 닫히면 Windows 가 안의 프로세스를 모두 끝낸다."""

    def __init__(self):
        self.handle = None
        if os.name != "nt":
            return
        try:
            import ctypes
            from ctypes import wintypes
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.CreateJobObjectW.restype = wintypes.HANDLE
            handle = k32.CreateJobObjectW(None, None)
            if not handle:
                return

            class BASIC(ctypes.Structure):
                _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                            ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                            ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                            ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                            ("SchedulingClass", wintypes.DWORD)]

            class IO(ctypes.Structure):
                _fields_ = [(n, ctypes.c_uint64) for n in ("r", "w", "o", "rb", "wb", "ob")]

            class EXTENDED(ctypes.Structure):
                _fields_ = [("Basic", BASIC), ("Io", IO), ("ProcessMemoryLimit", ctypes.c_size_t),
                            ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                            ("PeakJobMemoryUsed", ctypes.c_size_t)]

            info = EXTENDED()
            info.Basic.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if not k32.SetInformationJobObject(handle, 9, ctypes.byref(info), ctypes.sizeof(info)):
                k32.CloseHandle(handle)
                return
            self.handle, self._k32 = handle, k32
        except Exception:
            self.handle = None

    def add(self, proc) -> bool:
        if not self.handle or proc is None:
            return False
        try:
            import ctypes
            from ctypes import wintypes
            self._k32.OpenProcess.restype = wintypes.HANDLE
            h = self._k32.OpenProcess(0x0100 | 0x0001, False, proc.pid)  # SET_QUOTA | TERMINATE
            if not h:
                return False
            try:
                return bool(self._k32.AssignProcessToJobObject(self.handle, h))
            finally:
                self._k32.CloseHandle(h)
        except Exception:
            return False


def remove_stale_work(base: Path, older_than_s: float = 3600.0, now: Optional[float] = None) -> int:
    """앱이 강제로 끝나 남은 옛 작업 폴더(같은 접두어, 1시간 넘음)를 지운다. 다른 폴더는 건드리지 않는다."""
    now = time.time() if now is None else now
    removed = 0
    try:
        entries = list(base.iterdir())
    except OSError:
        return 0
    for p in entries:
        try:
            if p.name.startswith(WORK_PREFIX) and p.is_dir() and not p.is_symlink() and                     now - p.stat().st_mtime > older_than_s:
                shutil.rmtree(p, ignore_errors=True)
                removed += not p.exists()
        except OSError:
            continue
    return removed


def _lower_current_thread_priority():
    if os.name != "nt":
        return
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        k32.SetThreadPriority(k32.GetCurrentThread(), -1)  # THREAD_PRIORITY_BELOW_NORMAL
    except Exception:
        pass


# ───────────────────────── 결과를 화면용으로 ─────────────────────────

def _median(values):
    vals = [v for v in values if isinstance(v, (int, float))]
    return statistics.median(vals) if vals else None


def _round(v, nd=1):
    return None if v is None else round(float(v), nd)


def _mb(v):
    return None if not v else round(v / 1048576, 1)


def build_view(result: Dict[str, Any], *, show_paths: bool = False, target: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """측정 결과(JSON)를 화면 표·요약 문장으로. 경로·파일명은 show_paths 가 참일 때만 넣는다."""
    engines = result.get("engines", {})
    k_ok = bool(engines.get("kfind", {}).get("available"))
    e_ok = bool(engines.get("everything", {}).get("available"))
    queries = result.get("queries", [])
    rows: List[Dict[str, Any]] = []
    totals = {"kfind": [], "everything": []}
    memory = {}
    index_ms = {}
    same = both = 0
    for scale, data in result.get("scales", {}).items():
        lat = data.get("latency", {})
        kinds: Dict[str, Dict[str, list]] = {}
        order: List[str] = []
        for q in queries:
            kind = q.get("kind", "기타")
            if kind not in kinds:
                kinds[kind] = {"kfind": [], "everything": [], "same": [], "jaccard": [], "n": []}
                order.append(kind)
            slot = kinds[kind]
            slot["n"].append(q["id"])
            for key in ("kfind", "everything"):
                st = lat.get(key, {}).get(q["id"])
                if st:
                    warm = st.get("raw", {}).get("warm", [])
                    slot[key] += warm
                    totals[key] += warm
            c = data.get("consistency", {}).get(q["id"], {})
            if "count_diff" in c:
                slot["same"].append(c["count_diff"] == 0)
                slot["jaccard"].append(c.get("jaccard"))
                both += 1
                same += c["count_diff"] == 0
        for kind in order:
            s = kinds[kind]
            rows.append({
                "kind": kind, "queries": len(s["n"]),
                "kfind_ms": _round(_median(s["kfind"]), 2) if s["kfind"] else None,
                "everything_ms": _round(_median(s["everything"]), 2) if s["everything"] else None,
                "same_count": sum(s["same"]), "compared": len(s["same"]),
                "overlap": _round(_median(s["jaccard"]), 3) if s["jaccard"] else None,
            })
        for key in ("kfind", "everything"):
            ready = [r.get("index", {}).get(key, {}) for r in data.get("rounds", [])]
            priv = [x.get("resources_at_ready", {}).get("private") for x in ready]
            peak = [r.get("resources", {}).get("query_phase", {}).get(key, {}).get("peak_private")
                    for r in data.get("rounds", [])]
            memory[key] = {"private_mb": _mb(_median(priv)), "peak_mb": _mb(max([p for p in peak if p] or [0]))}
            index_ms[key] = _round(_median([x.get("launch_to_ready_ms") for x in ready]), 0)
    k_med, e_med = _median(totals["kfind"]), _median(totals["everything"])
    files = sum(d.get("files", 0) for d in result.get("scales", {}).values())
    target = target or {}
    if target.get("scope") == "folder":
        where = (f"선택한 폴더({target.get('folder')})" if show_paths and target.get("folder") else "선택한 폴더")
    else:
        where = f"합성 자료 {files:,}개 파일"
    if not k_med and k_med != 0:
        summary = f"{where}에서 몽땅검색을 측정하지 못했어요."
    elif not e_ok or e_med is None:
        reason = engines.get("everything", {}).get("reason") or ""
        summary = (f"{where}에서 몽땅검색만 측정했어요(Everything 은 측정 못 함{': ' + reason if reason else ''}). "
                   f"몽땅검색 응답 시간 중앙값은 {k_med:.1f} ms 예요.")
    else:
        if k_med <= e_med:
            ratio = e_med / k_med if k_med else None
            faster = f"몽땅검색이 약 {ratio:.1f}배 빨랐어요" if ratio and ratio >= 1.05 else "두 프로그램이 비슷했어요"
        else:
            ratio = k_med / e_med if e_med else None
            faster = f"Everything 이 약 {ratio:.1f}배 빨랐어요" if ratio and ratio >= 1.05 else "두 프로그램이 비슷했어요"
        summary = (f"{where}에서 응답 시간 중앙값은 몽땅검색 {k_med:.1f} ms, Everything {e_med:.1f} ms 로 {faster}. "
                   f"결과 건수가 같은 질의는 {same}/{both}개예요.")
    view = {
        "summary": summary, "rows": rows, "kfind_available": k_ok, "everything_available": e_ok,
        "everything_reason": engines.get("everything", {}).get("reason"),
        "kfind_ms": _round(k_med, 2), "everything_ms": _round(e_med, 2),
        "same_count": same, "compared": both, "memory": memory, "index_ms": index_ms, "files": files,
        "where": where, "show_paths": bool(show_paths),
        "note": "Everything 은 이 비교를 위해 따로 띄운 '폴더 색인' 인스턴스로 잽니다(평소 쓰는 Everything 과 색인 방식이 달라요).",
    }
    if show_paths:
        examples = []
        for data in result.get("scales", {}).values():
            for qid, c in data.get("consistency", {}).items():
                for key, items in (c.get("samples") or {}).items():
                    for rel in items[:2]:
                        examples.append({"query": qid, "side": "몽땅검색만" if key.startswith("kfind") else "Everything 만",
                                         "path": rel})
        view["examples"] = examples[:30]
        if target.get("folder"):
            view["folder"] = target["folder"]
    return view


def masked_result(result: Dict[str, Any], *, show_paths: bool, target: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """저장용 결과. 기본은 한쪽에만 있는 항목의 예시 경로를 뺀다(공유 안전)."""
    out = json.loads(json.dumps(result, ensure_ascii=False))
    if not show_paths:
        for data in out.get("scales", {}).values():
            for c in data.get("consistency", {}).values():
                if isinstance(c, dict):
                    c.pop("samples", None)
        out["paths_hidden"] = True
    else:
        out["paths_hidden"] = False
        if target and target.get("folder"):
            out["target_folder"] = target["folder"]
    out["target_scope"] = (target or {}).get("scope", "quick")
    return out


def masked_markdown(bench, result: Dict[str, Any], view: Dict[str, Any]) -> str:
    text = bench.render_markdown(result)
    head = [f"> {view['summary']}", f"> {view['note']}", ""]
    if not view.get("show_paths"):
        head.insert(0, "> 경로·파일명은 가렸습니다.")
    elif view.get("examples"):
        text += "\n## 한쪽에만 나온 파일 예시\n\n" + "\n".join(
            f"- {e['query']} · {e['side']}: `{e['path']}`" for e in view["examples"]) + "\n"
    lines = text.split("\n", 1)
    return lines[0] + "\n\n" + "\n".join(head) + "\n" + (lines[1] if len(lines) > 1 else "")


# ───────────────────────── 서비스 ─────────────────────────

class SearchCompareService:
    QUICK_SCALE = 10000

    def __init__(self, enabled: Callable[[], bool], *, work_base: Optional[Path] = None,
                 bench_loader: Callable[[], Any] = load_bench,
                 everything_finder: Callable[[], Optional[Path]] = find_everything,
                 kfind_finder: Callable[[], Optional[Path]] = find_kfind,
                 busy: Callable[[], bool] = ktm_window_visible,
                 engine_factory: Optional[Callable] = None,
                 configs: Optional[Dict[str, Any]] = None,
                 dialog: Optional[Callable[[str, str], Optional[str]]] = None,
                 thread_factory: Callable[..., threading.Thread] = threading.Thread,
                 clock: Callable[[], float] = time.monotonic,
                 poll_s: float = 0.5,
                 register_atexit: bool = True):
        self._enabled_fn = enabled
        self._work_base = Path(work_base) if work_base else None
        self._bench_loader = bench_loader
        self._everything_finder = everything_finder
        self._kfind_finder = kfind_finder
        self._busy_fn = busy
        self._engine_factory = engine_factory
        self._configs = configs or {}
        self._dialog = dialog
        self._thread_factory = thread_factory
        self._clock = clock
        self._poll_s = poll_s
        self._register_atexit = register_atexit
        self._lock = threading.RLock()
        self._cancel = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._state = "idle"
        self._message = ""
        self._progress = {"done": 0, "total": 0, "phase": ""}
        self._result: Optional[Dict[str, Any]] = None
        self._target: Dict[str, Any] = {}
        self._work: Optional[Path] = None
        self._procs: List[Any] = []
        self._job = None
        self._last_user_search = None
        self._enabled_cache = (None, 0.0)
        self._atexit_registered = False
        self._started_at = None
        self._finished_at = None

    # ── 설정 ──
    def enabled(self) -> bool:
        try:
            return bool(self._enabled_fn())
        except Exception:
            return False

    def _enabled_throttled(self) -> bool:
        value, at = self._enabled_cache
        now = self._clock()
        if value is None or now - at >= 1.0:
            value = self.enabled()
            self._enabled_cache = (value, now)
        return value

    def _require_enabled(self):
        if not self.enabled():
            raise ServiceError("FEATURE_OFF", "설정에서 '검색 성능 비교(Everything)'를 켜야 쓸 수 있어요.")

    # ── 사용자 검색 양보 ──
    def note_user_search(self):
        """앱 몽땅검색 화면에서 사용자가 검색했다(잠시 양보)."""
        self._last_user_search = self._clock()

    def _user_busy(self) -> bool:
        last = self._last_user_search
        if last is not None and self._clock() - last < USER_SEARCH_QUIET_S:
            return True
        try:
            return bool(self._busy_fn())
        except Exception:
            return False

    def _guard(self, text: str = ""):
        """질의 하나를 보내기 직전에 부른다: 취소·설정 끔이면 Cancelled, 사용자가 검색 중이면 기다린다."""
        if self._cancel.is_set() or not self._enabled_throttled():
            self._cancel.set()
            raise Cancelled()
        if text.startswith(REALTIME_TOKEN):
            return  # 실시간성 측정 중 멈추면 '반영 시간'이 부풀므로 양보하지 않는다.
        paused = False
        while self._user_busy():
            if not paused:
                paused = True
                self._set(state="paused")
            if self._cancel.wait(self._poll_s) or not self._enabled_throttled():
                self._cancel.set()
                raise Cancelled()
        if paused:
            self._set(state="running")

    def _set(self, **kw):
        with self._lock:
            if "state" in kw:
                self._state = kw["state"]
            if "message" in kw:
                self._message = kw["message"]
            if "phase" in kw:
                self._progress["phase"] = kw["phase"]

    # ── 명령 ──
    def execute(self, action: Optional[str], payload: Optional[Dict[str, Any]] = None) -> Any:
        payload = payload if isinstance(payload, dict) else {}
        if action == "state":
            return self.state(payload)
        if action == "shutdown":
            return self.shutdown()
        if action == "cancel":
            return self.cancel()
        self._require_enabled()
        if action == "detect":
            return self.detect()
        if action == "start":
            return self.start(payload)
        if action == "pick_folder":
            return self.pick_folder()
        if action == "save":
            return self.save(payload)
        raise ServiceError("INVALID_ACTION", f"지원하지 않는 검색 비교 명령입니다: {action}")

    def state(self, payload=None) -> Dict[str, Any]:
        if not self.enabled():
            with self._lock:
                running = self._thread is not None and self._thread.is_alive()
            if running:  # 실행 중에 설정을 껐다: 바로 취소·정리
                self.cancel()
            return {"enabled": False}
        show = bool((payload or {}).get("show_paths"))
        with self._lock:
            out = {"enabled": True, "state": self._state, "state_text": STATE_TEXT.get(self._state, ""),
                   "message": self._message, "progress": dict(self._progress),
                   "running": self._state in ("running", "paused", "cleaning"),
                   "scope": self._target.get("scope")}
            if self._result is not None:
                out["view"] = build_view(self._result, show_paths=show, target=self._target)
                out["elapsed_s"] = self._result.get("elapsed_s")
        return out

    def detect(self) -> Dict[str, Any]:
        kfind = self._kfind_finder()
        everything = self._everything_finder()
        return {
            "kfind": bool(kfind),
            "everything": bool(everything),
            "message": ("비교하는 동안 비교용 Everything 을 따로 잠깐 띄워요. 평소 쓰는 Everything 과 그 설정·색인은 그대로 둡니다."
                        if everything else "이 PC에서 Everything 을 찾지 못했어요. 몽땅검색만 측정합니다."),
        }

    def pick_folder(self) -> Dict[str, Any]:
        path = self._run_dialog("directory", "")
        return {"folder": path}

    def _run_dialog(self, mode: str, ext: str) -> Optional[str]:
        if self._dialog is not None:
            return self._dialog(mode, ext)
        box: Dict[str, Any] = {}

        def run():
            try:
                try:
                    import pythoncom
                    pythoncom.CoInitialize()
                except Exception:
                    pass
                box["value"] = _native_dialog(mode, ext)
            except Exception as exc:  # 대화상자를 못 띄우면 고르지 않은 것으로 본다
                box["error"] = exc

        t = threading.Thread(target=run, name="search-compare-dialog", daemon=True)
        t.start()
        t.join()
        if "error" in box:
            raise ServiceError("DIALOG_FAILED", "파일 선택 창을 열지 못했어요.")
        return box.get("value")

    def _validate_folder(self, folder) -> Path:
        if not isinstance(folder, str) or not folder.strip() or "\x00" in folder:
            raise ServiceError("INVALID_PATH", "비교할 폴더를 골라 주세요.")
        p = Path(folder)
        if not p.is_absolute() or not p.is_dir():
            raise ServiceError("INVALID_PATH", "비교할 폴더를 찾을 수 없어요.")
        try:
            attrs = getattr(os.lstat(p), "st_file_attributes", 0)
        except OSError:
            raise ServiceError("INVALID_PATH", "비교할 폴더를 열 수 없어요.")
        if os.path.islink(p) or attrs & 0x400:
            raise ServiceError("INVALID_PATH", "바로 가기(링크) 폴더는 고를 수 없어요.")
        return p

    def start(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        scope = payload.get("scope", "quick")
        if scope not in ("quick", "folder"):
            raise ServiceError("INVALID_INPUT", "비교 범위를 확인해 주세요.")
        folder = None
        if scope == "folder":
            folder = self._validate_folder(payload.get("folder"))
            if payload.get("confirmed") is not True:
                raise ServiceError("CONFIRM_REQUIRED", "선택한 폴더를 읽어 색인을 만들어 비교해요. 확인 후 다시 시작해 주세요.")
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                raise ServiceError("ALREADY_RUNNING", "이미 비교하고 있어요.")
            self._cancel.clear()
            self._state, self._message = "running", ""
            self._progress = {"done": 0, "total": 0, "phase": "준비"}
            self._result = None
            self._target = {"scope": scope, **({"folder": str(folder)} if folder else {})}
            self._started_at, self._finished_at = self._clock(), None
            if self._register_atexit and not self._atexit_registered:
                atexit.register(self.shutdown)
                self._atexit_registered = True
            t = self._thread_factory(target=self._worker, args=(scope, folder), name="search-compare", daemon=True)
            self._thread = t
        t.start()
        return {"started": True, "scope": scope}

    def cancel(self) -> Dict[str, Any]:
        with self._lock:
            running = self._thread is not None and self._thread.is_alive()
        if running:
            self._cancel.set()
            # 색인을 기다리는 중이면 질의 사이 확인이 늦으므로 엔진을 바로 끝낸다(우리가 띄운 프로세스만).
            self._kill_children()
            return {"cancelled": True}
        return {"cancelled": False}

    def shutdown(self, timeout: float = 20.0) -> Dict[str, Any]:
        """앱 종료: 취소하고 정리될 때까지 기다린다."""
        self._cancel.set()
        t = self._thread
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout)
        self._kill_children()
        self._remove_work()
        return {"stopped": True}

    def save(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        fmt = payload.get("format", "json")
        if fmt not in ("json", "md"):
            raise ServiceError("INVALID_INPUT", "저장 형식을 확인해 주세요.")
        with self._lock:
            result, target = self._result, dict(self._target)
        if result is None:
            raise ServiceError("NO_RESULT", "저장할 비교 결과가 없어요.")
        show = bool(payload.get("show_paths"))
        path = payload.get("path")
        if path is None:
            path = self._run_dialog("save", fmt)
            if not path:
                return {"saved": False, "cancelled": True}
        if not isinstance(path, str) or "\x00" in path or not Path(path).is_absolute():
            raise ServiceError("INVALID_PATH", "저장할 위치를 확인해 주세요.")
        out = Path(path)
        if out.suffix.lower() != "." + fmt:
            out = out.with_name(out.name + "." + fmt)
        if not out.parent.is_dir():
            raise ServiceError("INVALID_PATH", "저장할 폴더를 찾을 수 없어요.")
        data = masked_result(result, show_paths=show, target=target)
        if fmt == "json":
            text = json.dumps(data, ensure_ascii=False, indent=1)
        else:
            view = build_view(result, show_paths=show, target=target)
            text = masked_markdown(self._bench_loader(), data, view)
        tmp = out.with_name(out.name + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, out)
        return {"saved": True, "path": str(out), "paths_hidden": not show}

    # ── 실행 ──
    def _config(self, bench, scope: str, folder: Optional[Path]):
        if scope in self._configs:
            cfg = replace(self._configs[scope])
        elif scope == "quick":
            cfg = bench.Config(scales=[self.QUICK_SCALE], rounds=2, repeats=3, realtime_files=2, idle_s=1.0)
        else:
            cfg = bench.Config(scales=[0], rounds=1, repeats=3, realtime_files=2, idle_s=1.0, mode="real")
        if scope == "folder":
            cfg.mode, cfg.real_roots = "real", [str(folder)]
        return cfg

    def _estimate_total(self, bench, cfg, engines: int) -> int:
        queries = bench.load_queries()
        per_round = 0
        for q in queries:
            per_round += sum(1 for key in ("kfind", "everything")[:max(engines, 1)] if q.get(key) is not None)
        total = cfg.rounds * per_round * (1 + 2 * cfg.repeats)
        if cfg.mode != "real":
            try:
                total += len(bench.load_searchq1_name_queries()) * engines
            except Exception:
                pass
        return total

    def _wrap(self, engine):
        orig_query, orig_start = engine.query, engine.start
        service = self

        def query(text, limit, sort="name"):
            service._guard(text or "")
            r = orig_query(text, limit, sort)
            if not (text or "").startswith(REALTIME_TOKEN):
                with service._lock:
                    service._progress["done"] += 1
            return r

        def start(roots, expected):
            service._guard()
            service._set(phase=f"{engine.label} 색인")
            return orig_start(roots, expected)

        engine.query, engine.start = query, start
        return engine

    def _on_child(self, proc):
        with self._lock:
            self._procs.append(proc)
            job = self._job
        if job is not None:
            job.add(proc)
        if self._cancel.is_set():
            raise Cancelled()

    def _kill_children(self):
        with self._lock:
            procs, self._procs = self._procs, []
        for p in procs:
            try:
                if p.poll() is None:
                    p.terminate()
                    try:
                        p.wait(10)
                    except Exception:
                        p.kill()
            except Exception:
                pass

    def _remove_work(self):
        with self._lock:
            work, self._work = self._work, None
        if work is not None:
            for _ in range(20):
                shutil.rmtree(work, ignore_errors=True)
                if not work.exists():
                    break
                time.sleep(0.25)

    def _worker(self, scope: str, folder: Optional[Path]):
        _lower_current_thread_priority()
        bench = None
        try:
            bench = self._bench_loader()
            cfg = self._config(bench, scope, folder)
            kexe = self._kfind_finder()
            eexe = self._everything_finder()
            if kexe is None and self._engine_factory is None:
                raise ServiceError("ENGINE_MISSING", "몽땅검색 색인 프로그램(kfind)을 찾을 수 없어요.")
            if self._work_base is not None:
                self._work_base.mkdir(parents=True, exist_ok=True)
            remove_stale_work(Path(self._work_base or tempfile.gettempdir()))
            work = Path(tempfile.mkdtemp(prefix=WORK_PREFIX, dir=str(self._work_base) if self._work_base else None))
            with self._lock:
                self._work = work
                if self._job is None:
                    self._job = _KillOnCloseJob()
            missing = Path(work / "__no_everything__")

            def factory():
                if self._engine_factory is not None:
                    engines = self._engine_factory(work, kexe, eexe)
                else:
                    engines = [bench.KfindEngine(kexe, work / "engines"),
                               bench.EverythingEngine(eexe or missing, work / "engines")]
                return [self._wrap(e) for e in engines]

            probe = factory()
            usable = sum(1 for e in probe if e.available)
            for e in probe:
                e.stop()
            with self._lock:
                self._progress["total"] = self._estimate_total(bench, cfg, usable)
            self._set(phase="비교 자료 준비" if scope == "quick" else "폴더 색인")
            old_flags, old_hook = getattr(bench, "CHILD_CREATIONFLAGS", 0), getattr(bench, "ON_CHILD_START", None)
            bench.CHILD_CREATIONFLAGS = BELOW_NORMAL_PRIORITY_CLASS | CREATE_NO_WINDOW
            bench.ON_CHILD_START = self._on_child
            t0 = time.perf_counter()
            try:
                result = bench.run(cfg, work, kexe, eexe or missing, log=lambda m: self._set(phase=str(m).strip()),
                                   engine_factory=factory)
            finally:
                bench.CHILD_CREATIONFLAGS, bench.ON_CHILD_START = old_flags, old_hook
            if self._cancel.is_set():
                raise Cancelled()
            result["elapsed_s"] = time.perf_counter() - t0
            result["app"] = {"feature": "BENCHEV3", "scope": scope}
            with self._lock:
                self._result = result
                self._progress["done"] = self._progress["total"] or self._progress["done"]
            final, message = "done", ""
        except Cancelled:
            final, message = "cancelled", "비교를 취소하고 정리했어요."
        except ServiceError as exc:
            final, message = "failed", str(exc)
        except Exception as exc:  # 측정 도구 오류
            if getattr(exc, "scope_violation", False):  # BENCHEV4: 비교용 엔진이 고른 범위 밖을 읽으려 함
                final, message = "failed", SCOPE_FAILED_TEXT
            else:
                final, message = "failed", f"비교하지 못했어요: {type(exc).__name__}: {exc}"[:300]
        self._set(state="cleaning", phase="정리")
        self._kill_children()
        self._remove_work()
        with self._lock:
            self._state, self._message = final, message
            self._finished_at = self._clock()


def _native_dialog(mode: str, ext: str) -> Optional[str]:
    if os.name != "nt":
        return None
    import win32con
    import win32ui
    if mode == "directory":
        from win32com.shell import shell, shellcon
        result = shell.SHBrowseForFolder(0, None, "비교할 폴더 고르기",
                                         shellcon.BIF_RETURNONLYFSDIRS | shellcon.BIF_NEWDIALOGSTYLE)
        if not result or not result[0]:
            return None
        return os.fsdecode(shell.SHGetPathFromIDList(result[0]))
    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M")
    label = "JSON" if ext == "json" else "Markdown"
    flags = win32con.OFN_EXPLORER | win32con.OFN_NOCHANGEDIR | win32con.OFN_PATHMUSTEXIST | win32con.OFN_OVERWRITEPROMPT
    dialog = win32ui.CreateFileDialog(False, ext, f"검색성능비교-{stamp}.{ext}", flags, f"{label}|*.{ext}||")
    if dialog.DoModal() != win32con.IDOK:
        return None
    return dialog.GetPathName()
