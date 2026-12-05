"""사용자가 고른 추가 폴더(이동식 드라이브·네트워크 UNC·매핑 드라이브)의 파일명 색인(RTDRIVE1).

앱 프로세스, 곧 **사용자 권한**에서만 돈다. SYSTEM 색인 서비스에는 이 목록을 보내지 않는다.
파일 내용은 읽지 않고 폴더 목록의 이름·크기·수정 시각만 메모리에 둔다(저장하지 않음). 검색은 디스크를
건드리지 않으므로 연결이 끊긴 공유 때문에 멈추지 않는다.

폴더 상태(한곳에서 읽힘: ``status()[].state``):

- ``pending`` → (첫 훑기 시작) → ``scanning`` → ``ready`` | ``partial`` | ``offline``
- ``ready``·``partial`` → (변경 알림·주기) → ``scanning``; → (확인 실패) → ``offline``
- ``offline`` → (간격을 늘려 재시도, 상한 5분) → ``scanning``
- 오프라인이어도 마지막으로 훑은 목록은 남기고 결과에 ``offline`` 표시를 붙인다.
- 불가능한 전이: 한 폴더에 훑기·확인 스레드 두 개(앞 스레드가 막혀 있으면 끝날 때까지 새로 만들지 않음).

``reason``: ``unreachable``(열 수 없음) · ``timeout``(응답 없음) · ``link``(뿌리가 링크·정션) ·
``time_limit``·``entry_limit``(일부만 담음).
"""
from __future__ import annotations

import heapq
import logging
import operator
import os
import stat
import threading
import time
import unicodedata
from dataclasses import dataclass

from docfit_core.timemachine import name_query
from docfit_core.timemachine.rules import EXT_KIND, Rules, excluded_name

MAX_FOLDERS = 10
_MOUNT_POINT = getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", 0xA0000003)
_REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


@dataclass(frozen=True)
class Timing:
    """초 단위. 모든 간격에는 상한이 있다."""
    stall: float = 20.0             # 이만큼 진척이 없으면 '응답 없음'
    scan_limit: float = 600.0       # 훑기 한 번의 상한(넘으면 일부만)
    entry_limit: int = 200_000      # 폴더 하나에 담는 항목 상한
    period_min: float = 60.0        # 감시가 없을 때 다시 훑는 간격의 하한
    period_max: float = 1800.0      # 다시 훑는 간격의 상한(감시 중에도 이 간격으로 한 번)
    change_gap_min: float = 5.0     # 변경 알림 뒤 다시 훑기의 최소 간격
    load_factor: float = 10.0       # 간격은 적어도 지난 훑기 시간의 이 배수
    probe: float = 30.0             # 연결 확인 간격
    retry_min: float = 5.0          # 오프라인 재시도: 두 배씩
    retry_max: float = 300.0


def folder_key(path):
    return os.path.normcase(os.path.abspath(path)).casefold()


def normalize_folder(raw):
    """설정에 넣을 수 있는 모양이면 정리한 경로, 아니면 ValueError. **디스크를 건드리지 않는다.**

    드라이브 문자 경로(``E:\\...``)와 UNC(``\\\\서버\\공유\\...``)만 받는다. 장치 경로(``\\\\?\\``·``\\\\.\\``)는 거절한다.
    """
    if not isinstance(raw, str) or not raw.strip() or len(raw) > 1024 or "\0" in raw:
        raise ValueError("추가 폴더 경로를 확인해 주세요.")
    value = raw.strip().replace("/", "\\")
    if value.startswith(("\\\\?\\", "\\\\.\\")):
        raise ValueError("장치 경로는 추가할 수 없습니다.")
    if value.startswith("\\\\"):
        parts = [p for p in value[2:].split("\\") if p]
        if len(parts) < 2:
            raise ValueError("네트워크 폴더는 \\\\서버\\공유 형태로 입력해 주세요.")
    elif not (len(value) >= 3 and value[0].isascii() and value[0].isalpha() and value[1:3] == ":\\"):
        raise ValueError("추가 폴더는 드라이브 문자 경로나 네트워크 경로로 지정해 주세요.")
    path = os.path.abspath(value)
    if any(part.casefold() == "$recycle.bin" for part in path.split("\\")):
        raise ValueError("Windows 휴지통($Recycle.Bin)은 추가할 수 없습니다.")
    return path


def check_folder(path, *, lstat=os.lstat, timeout=5.0):
    """새로 추가하는 폴더가 지금 열리는 보통 폴더인지 ``timeout`` 초 안에 확인한다."""
    result = []

    def run():
        try:
            result.append(lstat(path))
        except (OSError, ValueError) as exc:
            result.append(exc)

    worker = threading.Thread(target=run, name="extra-folder-check", daemon=True)
    worker.start()
    worker.join(timeout)
    if not result:
        raise ValueError("폴더가 응답하지 않습니다. 연결을 확인한 뒤 다시 추가해 주세요.")
    info = result[0]
    if isinstance(info, Exception):
        raise ValueError("존재하고 열 수 있는 폴더를 선택해 주세요.")
    if not stat.S_ISDIR(info.st_mode) or _is_link(info):
        raise ValueError("심볼릭 링크나 정션이 아닌 폴더를 선택해 주세요.")


def _is_link(info):
    return stat.S_ISLNK(info.st_mode) or getattr(info, "st_reparse_tag", 0) == _MOUNT_POINT


class _ChangeWatch:
    """``FindFirstChangeNotificationW``: 아래 어딘가가 바뀌었다는 것만 안다(그러면 다시 훑는다)."""

    # 파일 이름·폴더 이름·크기·고친 시각
    _FILTER = 0x1 | 0x2 | 0x8 | 0x10

    def __init__(self, kernel, handle, released):
        self._kernel, self._handle, self._released = kernel, handle, released

    @classmethod
    def open(cls, path):
        """감시할 수 없으면 None(그때는 주기적으로 다시 훑는다).

        이동식 드라이브는 감시하지 않는다: 감시 핸들이 '하드웨어 안전하게 제거'를 막는다.
        """
        if os.name != "nt":
            return None
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetDriveTypeW.argtypes = [wintypes.LPCWSTR]
        kernel.FindFirstChangeNotificationW.argtypes = [wintypes.LPCWSTR, wintypes.BOOL, wintypes.DWORD]
        kernel.FindFirstChangeNotificationW.restype = wintypes.HANDLE
        kernel.FindNextChangeNotification.argtypes = [wintypes.HANDLE]
        kernel.FindCloseChangeNotification.argtypes = [wintypes.HANDLE]
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.WaitForSingleObject.restype = wintypes.DWORD
        if kernel.GetDriveTypeW(os.path.splitdrive(path)[0] + "\\") == 2:     # DRIVE_REMOVABLE
            return None
        # 감시를 건 스레드가 끝나면 걸어 둔 대기가 취소되며 헛 알림이 한 번 온다.
        # 그래서 감시마다 닫을 때까지 살아 있는 스레드에서 건다.
        box, armed, released = [], threading.Event(), threading.Event()

        def hold():
            try:
                box.append(kernel.FindFirstChangeNotificationW(path, True, cls._FILTER))
            finally:
                armed.set()
            released.wait()

        threading.Thread(target=hold, name="extra-folder-watch", daemon=True).start()
        armed.wait()        # 응답 없는 공유에서 막히면 부른 쪽 훑기가 '응답 없음'으로 버려진다.
        if not box or box[0] is None or box[0] == wintypes.HANDLE(-1).value:
            released.set()
            return None
        return cls(kernel, box[0], released)

    def poll(self):
        """True 바뀜 · False 그대로 · None 감시가 끊김. 기다리지 않는다."""
        if self._handle is None:
            return None
        waited = self._kernel.WaitForSingleObject(self._handle, 0)
        if waited == 0x102:     # WAIT_TIMEOUT
            return False
        if waited != 0 or not self._kernel.FindNextChangeNotification(self._handle):
            return None
        return True

    def close(self):
        handle, self._handle = self._handle, None
        if handle is not None:
            self._kernel.FindCloseChangeNotification(handle)
            self._released.set()


class _Job:
    """훑기('scan') 또는 연결 확인('probe') 한 번. 결과 반영은 관리 쪽(``tick``)만 한다."""

    def __init__(self, kind, now):
        self.kind = kind
        self.started = self.progressed = now
        self.cancel = threading.Event()
        self.lock = threading.Lock()
        self.done = self.abandoned = False
        self.result = None
        self.thread = None

    def finish(self, result):
        with self.lock:
            if self.abandoned:
                _close_watch(result)
            else:
                self.result = result
            self.done = True

    def abandon(self):
        with self.lock:
            self.abandoned = True
            self.cancel.set()
            _close_watch(self.result)
            self.result = None


def _close_watch(result):
    watch = (result or {}).get("watch")
    if watch is not None:
        watch.close()


class _Folder:
    def __init__(self, path, retry):
        self.path = path
        self.state, self.reason = "pending", None
        self.entries = ()           # (비교형 이름, 이름, 부모 폴더, 폴더인가, 크기, 수정 시각)
        self.complete = False       # entries 가 끝까지 훑은 목록인가
        self.errors = 0
        self.job = None
        self.watch = None
        self.dirty = False
        self.scanned = False
        self.last_end = 0.0
        self.last_seconds = 0.0
        self.next_scan = self.next_probe = 0.0
        self.retry = retry


class ExtraNameFolders:
    def __init__(self, *, clock=time.monotonic, scandir=os.scandir, lstat=os.lstat,
                 watch_factory=_ChangeWatch.open, timing=Timing(), tick_seconds=0.5, start_thread=True):
        self._clock, self._scandir, self._lstat = clock, scandir, lstat
        self._watch_factory, self.timing = watch_factory, timing
        self._tick_seconds, self._start_thread = tick_seconds, start_thread
        self._lock = threading.RLock()
        self._folders = {}
        self._orphans = {}          # 목록에서 뺐지만 아직 안 끝난 스레드(같은 폴더를 겹쳐 열지 않게)
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread = None
        self._closed = False

    # ── 설정·수명 ────────────────────────────────────────────────────────────
    def configure(self, paths):
        """폴더 목록을 맞춘다. 이미 있는 폴더의 목록과 상태는 그대로 둔다. 디스크를 건드리지 않는다."""
        with self._lock:
            if self._closed:
                return
            wanted = {folder_key(p): p for p in list(paths)[:MAX_FOLDERS]}
            for key in [k for k in self._folders if k not in wanted]:
                self._release(key, self._folders.pop(key))
            for key, path in wanted.items():
                if key not in self._folders:
                    folder = self._folders[key] = _Folder(path, self.timing.retry_min)
                    folder.job = self._orphans.pop(key, None)
            if self._folders and self._start_thread and self._thread is None:
                self._thread = threading.Thread(target=self._run, name="extra-folders", daemon=True)
                self._thread.start()
        self._wake.set()

    def _release(self, key, folder):
        if folder.job is not None:
            folder.job.abandon()
            if folder.job.thread is not None and folder.job.thread.is_alive():
                self._orphans[key] = folder.job
        if folder.watch is not None:
            folder.watch.close()
            folder.watch = None

    def close(self):
        with self._lock:
            self._closed = True
            for key, folder in list(self._folders.items()):
                self._release(key, folder)
            self._folders.clear()
            thread = self._thread
        self._stop.set()
        self._wake.set()
        if thread is not None and thread is not threading.current_thread():
            thread.join(2.0)

    def _run(self):
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:
                logging.getLogger(__name__).warning("추가 폴더 색인 관리 실패", exc_info=True)
            self._wake.wait(self._tick_seconds)
            self._wake.clear()

    # ── 일정 ─────────────────────────────────────────────────────────────────
    def tick(self):
        """한 걸음: 끝난 일을 반영하고, 막힌 일을 버리고, 때가 된 일을 시작한다. 기다리지 않는다."""
        with self._lock:
            if self._closed:
                return
            for folder in self._folders.values():
                self._step(folder, self._clock())

    def _step(self, folder, now):
        if folder.watch is not None:
            changed = folder.watch.poll()
            if changed is None:
                folder.watch.close()
                folder.watch = None
                folder.dirty = True
            elif changed:
                folder.dirty = True
        job = folder.job
        if job is not None:
            if job.abandoned:
                if job.thread.is_alive():
                    return          # 아직 막혀 있다. 겹쳐 열지 않는다.
                folder.job = None
            elif job.done:
                folder.job = None
                self._apply(folder, job, now)
            elif now - job.progressed > self.timing.stall:
                job.abandon()
                self._offline(folder, "timeout", now)
                return
            else:
                return
        if folder.state == "offline":
            if now >= folder.next_scan:
                self._start(folder, "scan", now)
        elif not folder.scanned:
            self._start(folder, "scan", now)
        elif folder.dirty and now >= folder.last_end + self._gap(folder, self.timing.change_gap_min):
            self._start(folder, "scan", now)
        elif now >= folder.next_scan:
            self._start(folder, "scan", now)
        elif now >= folder.next_probe:
            self._start(folder, "probe", now)

    def _gap(self, folder, floor):
        return min(self.timing.period_max, max(floor, self.timing.load_factor * folder.last_seconds))

    def _start(self, folder, kind, now):
        job = folder.job = _Job(kind, now)
        if kind == "scan":
            folder.state, folder.dirty = "scanning", False
            need_watch = folder.watch is None
            target = lambda: self._scan_job(job, folder.path, need_watch)
        else:
            target = lambda: self._probe_job(job, folder.path)
        job.thread = threading.Thread(target=target, name=f"extra-folder-{kind}", daemon=True)
        job.thread.start()

    def _offline(self, folder, reason, now):
        folder.state, folder.reason = "offline", reason
        if folder.watch is not None:
            folder.watch.close()
            folder.watch = None
        folder.next_scan = now + folder.retry
        folder.retry = min(self.timing.retry_max, folder.retry * 2)

    def _apply(self, folder, job, now):
        result = job.result if job.result is not None else {"offline": "unreachable"}
        if job.kind == "probe":
            if result.get("offline"):
                self._offline(folder, result["offline"], now)
            else:
                folder.next_probe = now + self.timing.probe
            return
        if result.get("offline"):
            _close_watch(result)
            self._offline(folder, result["offline"], now)
            return
        if result.get("watch") is not None:
            folder.watch = result["watch"]
        partial = result.get("partial")
        # 시간 상한에 걸린 일부 목록이 앞서 끝까지 훑은 목록을 덮지 않는다.
        if not (partial == "time_limit" and folder.complete):
            folder.entries = result["entries"]
            folder.complete = partial is None
        folder.errors = result["errors"]
        folder.state, folder.reason = ("partial" if partial else "ready"), partial
        folder.scanned = True
        folder.retry = self.timing.retry_min
        folder.last_end, folder.last_seconds = now, now - job.started
        period = self.timing.period_max if folder.watch is not None else self._gap(folder, self.timing.period_min)
        folder.next_scan = now + period
        folder.next_probe = now + self.timing.probe

    # ── 일(별도 스레드) ──────────────────────────────────────────────────────
    def _probe_job(self, job, path):
        try:
            with self._scandir(path) as listing:
                next(iter(listing), None)
            job.finish({})
        except Exception:
            job.finish({"offline": "unreachable"})

    def _scan_job(self, job, path, need_watch):
        watch = None
        try:
            info = self._lstat(path)
            if _is_link(info):
                job.finish({"offline": "link"})
                return
            if not stat.S_ISDIR(info.st_mode):
                job.finish({"offline": "unreachable"})
                return
            if need_watch:
                try:                # 훑기 전에 건다(훑는 동안의 변경을 놓치지 않게).
                    watch = self._watch_factory(path)
                except Exception:
                    logging.getLogger(__name__).debug("폴더 감시를 걸지 못함", exc_info=True)
            result = self._walk(job, path)
            result["watch"] = watch
            job.finish(result)
        except Exception as exc:
            logging.getLogger(__name__).debug("추가 폴더 훑기 실패: %s", type(exc).__name__)
            if watch is not None:
                watch.close()
            job.finish({"offline": "unreachable"})

    def _walk(self, job, root):
        """폴더 목록만 읽는다. 뿌리를 열 수 없으면 예외. 링크·정션은 담지도 들어가지도 않는다."""
        rules = Rules()
        entries, errors, partial = [], 0, None
        stack = [root]
        while stack and partial is None:
            parent = stack.pop()
            try:
                with self._scandir(parent) as listing:
                    job.progressed = self._clock()
                    for entry in listing:
                        job.progressed = now = self._clock()
                        if job.cancel.is_set() or now - job.started > self.timing.scan_limit:
                            partial = "time_limit"
                            break
                        try:
                            info = entry.stat(follow_symlinks=False)   # Windows 는 목록에 든 값(추가 왕복 없음)
                        except OSError:
                            errors += 1
                            continue
                        if _is_link(info):
                            continue
                        raw, attributes = entry.name, getattr(info, "st_file_attributes", 0)
                        name = unicodedata.normalize("NFC", raw)
                        is_dir = stat.S_ISDIR(info.st_mode)
                        if is_dir:
                            if rules.skip_dir(name, attributes) or excluded_name(name):
                                continue
                            if not attributes & _REPARSE:
                                stack.append(entry.path)
                        elif rules.skip_file(name, attributes):
                            continue
                        if len(entries) >= self.timing.entry_limit:
                            partial = "entry_limit"
                            break
                        entries.append((name.casefold(), raw, parent, is_dir,
                                        None if is_dir else info.st_size, info.st_mtime))
            except OSError:
                if parent == root:
                    raise
                errors += 1
        if errors:                  # 도중에 끊겼으면 빈 하위 폴더를 '지워짐'으로 보지 않는다.
            with self._scandir(root) as listing:
                next(iter(listing), None)
        return {"entries": tuple(entries), "errors": errors, "partial": partial}

    # ── 읽기 ─────────────────────────────────────────────────────────────────
    def status(self):
        with self._lock:
            return [{"path": f.path, "state": f.state, "reason": f.reason, "entries": len(f.entries),
                     "errors": f.errors, "watching": f.watch is not None} for f in self._folders.values()]

    def _snapshot(self):
        with self._lock:
            # 다시 훑는 중인 오프라인 폴더는 다시 붙기 전까지 오프라인으로 본다.
            return [(f.path, f.entries, f.state == "offline" or (f.state == "scanning" and f.reason in
                     ("unreachable", "timeout", "link"))) for f in self._folders.values()]

    def search(self, words, *, extensions, kinds=None, start=None, end=None, seen_paths=(), limit=500,
               query=None):
        """메모리의 목록에서 이름에 낱말이 모두 든 항목. 디스크를 건드리지 않는다.

        ``words``는 NFC·casefold 한 낱말. ``query``(:mod:`name_query`)를 주면 낱말을 포함한 모든 조건을 그 해석으로
        거른다(비교형 일치, SEARCHDEC1). 주지 않으면 낱말을 글자 그대로 찾는다.
        반환 ``(rows, truncated)``: 폴더 먼저·각각 이름순으로 ``limit`` 개까지.
        """
        # 확장 문법이 아니어도 `-낱말` 제외가 있으면 그 조건으로 거른다(QMINUS1).
        extended = query is not None and (query.extended or bool(query.excludes) or bool(query.initials))
        if not (query.searchable if extended else words):
            return [], False
        wanted = {ext for ext in (str(e).lower().lstrip(".") for e in extensions)
                  if not kinds or EXT_KIND.get("." + ext) in kinds}
        seen = {folder_key(p) for p in seen_paths}
        first, *others = sorted(words, key=len, reverse=True) or [""]
        found = []
        # FOLDERQ1: 낱말 일부가 추가 폴더 아래 폴더 이름에만 있는 '경로 일치'는 이름 일치 뒤에 둔다.
        paths = query if query is not None else name_query.parse(" ".join(words))
        for root, entries, offline in self._snapshot():
            for folded, raw, parent, is_dir, size, mtime in entries:
                # SEARCHDEC1: 낱말도 해석한 질의로 견준다(색인 서비스와 같은 비교형: 띄어쓰기·기호 무시).
                if query is not None:
                    name_ok = query.matches(folded, is_dir=is_dir, size=size, mtime=mtime, parent=parent)
                else:
                    name_ok = not (first not in folded or (others and not all(word in folded for word in others)))
                path_match = not name_ok
                if path_match and not (paths.path_candidate(folded, parent.casefold())
                                       and paths.matches_values(is_dir=is_dir, size=size, mtime=mtime)
                                       and paths.matches_path(folded, is_dir=is_dir, parent=parent, scope=root)):
                    continue
                if is_dir:
                    if kinds:
                        continue
                elif os.path.splitext(folded)[1].lstrip(".") not in wanted:
                    continue
                if start is not None and mtime < start:
                    continue
                if end is not None and mtime >= end:
                    continue
                found.append((path_match, not is_dir, folded, raw, parent, size, mtime, offline))
        # 겹치는 것(이미 있는 결과·서로 포함하는 추가 폴더)을 빼도 limit 개가 남게 넉넉히 고른다.
        wanted_count = 2 * limit + len(seen) + 1
        rows = []
        for path_match, is_file, folded, raw, parent, size, mtime, offline in heapq.nsmallest(
                wanted_count, found, key=operator.itemgetter(0, 1, 2)):
            path = os.path.join(parent, raw)
            key = folder_key(path)
            if key in seen:
                continue
            if len(rows) >= limit:
                return rows, True
            seen.add(key)
            row = {"path": path, "name": unicodedata.normalize("NFC", raw), "size": size, "mtime": mtime,
                   "extension": os.path.splitext(folded)[1].lstrip(".") if is_file else "", "offline": offline}
            if not is_file:
                row.update(is_dir=True, kind="folder")
            if path_match:
                row["match"] = "path"
            rows.append(row)
        return rows, len(found) > wanted_count

    def find(self, path):
        """색인에 실제로 든 항목이면 ``(추가 폴더, 오프라인, 폴더인가)``, 아니면 None. 열기 권한 판정에 쓴다."""
        key = folder_key(path)
        wanted = unicodedata.normalize("NFC", os.path.basename(os.path.abspath(path))).casefold()
        for root, entries, offline in self._snapshot():
            if not key.startswith(folder_key(root).rstrip("\\") + "\\"):
                continue
            for folded, raw, parent, is_dir, _size, _mtime in entries:
                if folded == wanted and folder_key(os.path.join(parent, raw)) == key:
                    return root, offline, is_dir
        return None
