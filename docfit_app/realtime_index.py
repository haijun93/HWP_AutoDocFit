"""실시간 본문·위계 색인 상주 작업(`--realtime-index`, RTBODY1).

화면·Tk·한/글 COM 없는 프로세스 하나. 몽땅검색 조사 폴더의 변경을 받아 **그 파일만** 색인한다.
전체 훑기·30분 점검·초기화는 앱의 몫이다. 설계: docs/RTBODY1_DESIGN_2026-11-29.md.

상태(status.json 의 state):
  starting → watching ⇄ indexing, waiting(앱의 색인 차례 대기), held(미룸), error(설정·폴더) → stopped(끝)
설정은 읽기만 한다. 읽지 못하면 색인하지 않는다.
"""
from __future__ import annotations

import json
import logging
import logging.handlers
import os
import sqlite3
import stat
import threading
import time
from collections import deque
from pathlib import Path
from types import SimpleNamespace

from docfit_core.path_utils import path_is_within
from docfit_core.timemachine import content_search
from docfit_core.timemachine.content_search import CURRENT_HIERARCHY_SCHEMA_VERSION, ContentSearchIndex
from docfit_core.timemachine.kfind_records import doc_from_records, doc_key
from docfit_core.timemachine.rules import IMAGE_EXTENSIONS, Rules, cloud_only, excluded_name
from docfit_core.timemachine.scan import listable

from .realtime_lock import ContentWriteLock, folder_for, try_lock
from .settings_schema import normalize_search_backend_mode, normalize_search_engine
from .timemachine_service import TimemachineService

MUTEX_NAME = "HwpAutoDocFit.RealtimeIndex"  # installer/setup.iss 가 끝났는지 볼 때 쓴다.
_MOUNT_POINT = 0xA0000003
_log = logging.getLogger(__name__)


class Timing:
    quiet = 2.0              # 마지막 알림 뒤 이만큼 조용하면 처리
    max_wait = 20.0          # 계속 저장해도 이 안에 한 번은 처리
    tick = 1.0              # 할 일이 없을 때(알림이 오면 바로 깬다)
    settings_every = 3.0
    reconcile_every = 60.0   # 같은 조사 폴더를 다시 대조하는 최소 간격
    rewatch_every = 30.0     # 끊긴 감시를 다시 거는 간격
    retries = (2.0, 5.0, 15.0, 60.0, 180.0)
    lock_wait = 20.0
    kfind_retry = 60.0
    max_queue = 2000
    max_file_bytes = 100 * 1024 * 1024
    battery_queue = 5
    max_rest = 3.0


# ---------------------------------------------------------------- 감시
class FolderWatcher:
    """ReadDirectoryChangesW 겹친 입출력, 스레드 하나. 알림은 (조사 폴더, 동작, 상대 경로).

    동작: 1 생김 · 2 삭제 · 3 바뀜 · 4 옛 이름 · 5 새 이름 · 0 넘침(대조 필요) · -1 감시 끊김.
    이동식 드라이브는 걸지 않는다(감시 핸들이 '안전하게 제거'를 막는다).
    """

    _BUFFER = 64 * 1024
    _FILTER = 0x1 | 0x2 | 0x8 | 0x10 | 0x40  # 파일 이름·폴더 이름·크기·수정 시각·생성

    def __init__(self, roots, emit):
        import win32event
        self._emit = emit
        self._stop = win32event.CreateEvent(None, True, False, None)
        self.watched = []
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(list(roots)[:60],), name="realtime-watch", daemon=True)
        self._thread.start()
        self._ready.wait(5.0)

    def _run(self, roots):
        import pywintypes
        import win32con
        import win32event
        import win32file
        dirs = []

        def arm(entry):
            win32event.ResetEvent(entry["overlapped"].hEvent)
            win32file.ReadDirectoryChangesW(entry["handle"], entry["buffer"], True, self._FILTER,
                                            entry["overlapped"])

        try:
            for root in roots:
                try:
                    if win32file.GetDriveType(os.path.splitdrive(root)[0] + "\\") == win32con.DRIVE_REMOVABLE:
                        continue
                    handle = win32file.CreateFile(
                        root, 0x0001,  # FILE_LIST_DIRECTORY
                        win32con.FILE_SHARE_READ | win32con.FILE_SHARE_WRITE | win32con.FILE_SHARE_DELETE, None,
                        win32con.OPEN_EXISTING,
                        win32con.FILE_FLAG_BACKUP_SEMANTICS | win32con.FILE_FLAG_OVERLAPPED, None)
                    overlapped = pywintypes.OVERLAPPED()
                    overlapped.hEvent = win32event.CreateEvent(None, True, False, None)
                    entry = {"root": root, "handle": handle, "overlapped": overlapped,
                             "buffer": win32file.AllocateReadBuffer(self._BUFFER)}
                    arm(entry)
                except (pywintypes.error, OSError):
                    _log.warning("조사 폴더 감시를 걸지 못했습니다.", exc_info=True)
                    continue
                dirs.append(entry)
                self.watched.append(root)
            self._ready.set()
            while dirs:
                events = [self._stop] + [entry["overlapped"].hEvent for entry in dirs]
                index = win32event.WaitForMultipleObjects(events, False, win32event.INFINITE)
                if index == win32event.WAIT_OBJECT_0:
                    break
                entry = dirs[index - win32event.WAIT_OBJECT_0 - 1]
                try:
                    size = win32file.GetOverlappedResult(entry["handle"], entry["overlapped"], False)
                    if size:
                        for action, name in win32file.FILE_NOTIFY_INFORMATION(entry["buffer"], size):
                            self._emit(entry["root"], action, name)
                    else:
                        self._emit(entry["root"], 0, "")
                    arm(entry)
                except pywintypes.error as exc:
                    dirs.remove(entry)
                    entry["handle"].Close()
                    self._emit(entry["root"], 0 if exc.winerror == 1022 else -1, "")
        finally:
            self._ready.set()
            for entry in dirs:
                try:
                    win32file.CancelIo(entry["handle"])
                    entry["handle"].Close()
                except Exception:
                    pass

    def close(self):
        import win32event
        win32event.SetEvent(self._stop)
        self._thread.join(5.0)


# ---------------------------------------------------------------- 파일 판정
def link_like(info):
    return stat.S_ISLNK(info.st_mode) or getattr(info, "st_reparse_tag", 0) == _MOUNT_POINT


class Scope:
    """설정 한 벌로 보는 대상 판정: 조사 폴더·확장자·제외 규칙."""

    def __init__(self, roots, extensions):
        self.roots = [os.path.abspath(root) for root in roots]
        self.extensions = frozenset(extensions) - frozenset(IMAGE_EXTENSIONS)
        self.rules = Rules(extensions=extensions, extra_extensions=extensions)

    def root_of(self, path):
        return next((root for root in self.roots if path_is_within(path, root)), None)

    def wants_name(self, name):
        return (Path(name).suffix.lower().lstrip(".") in self.extensions and
                not excluded_name(name) and not self.rules.skip_file(name))

    def wants_path(self, root, path, *, is_dir=False):
        parts = Path(os.path.relpath(path, root)).parts
        if not parts or parts[0] in (".", ".."):
            return False
        folders = parts if is_dir else parts[:-1]
        if any(self.rules.skip_dir(part) for part in folders):
            return False
        return is_dir or self.wants_name(parts[-1])

    @staticmethod
    def through_link(root, path):
        """조사 폴더 아래 어느 단계든 링크·정션이면 True(조사 폴더 밖을 가리킬 수 있다). 없는 단계는 통과."""
        current = root
        for part in Path(os.path.relpath(path, root)).parts:
            current = os.path.join(current, part)
            try:
                if link_like(os.lstat(current)):
                    return True
            except FileNotFoundError:
                return False
        return False


# ---------------------------------------------------------------- 작업
class _Item:
    __slots__ = ("path", "root", "kind", "first", "due", "tries")

    def __init__(self, path, root, kind, now, due):
        self.path, self.root, self.kind = path, root, kind  # kind: file | gone | tree
        self.first, self.due, self.tries = now, due, 0


class RealtimeIndexer:
    def __init__(self, settings_root, content_db, *, kfind=None, ensure_kfind=lambda: None, timing=Timing,
                 watcher_factory=FolderWatcher, on_battery=lambda: False, clock=time.monotonic):
        self.settings_path = Path(settings_root) / "timemachine.json"
        self.app_settings_path = Path(settings_root) / "settings.json"
        self.content_db = Path(content_db)
        self.folder = folder_for(content_db)
        self.lock = ContentWriteLock(self.folder)
        self.kfind, self.ensure_kfind = kfind, ensure_kfind
        self.timing, self.watcher_factory = timing, watcher_factory
        self.on_battery, self.clock = on_battery, clock
        self.index = None
        self.watcher = None
        self.scope = None
        self.engine = "kfind"
        self.queue = {}
        self._inbox = deque()
        self._inbox_lock = threading.Lock()
        self._overflowed = set()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._settings_checked = -1e9
        self._settings_error = None
        self._reconcile = {}        # 조사 폴더 → 이 시각(epoch) 뒤에 생긴 새 파일도 넣는다
        self._reconciled = {}
        self._gone_at = {}
        self._dead = set()
        self._rewatch_at = 0.0
        self._kfind_pending = {}
        self._kfind_retry_at = 0.0
        self._status_written = None
        self.counts = {"indexed": 0, "removed": 0, "failed": 0, "skipped_cloud": 0}
        self.state, self.reason = "starting", None
        self.last_indexed_at = None
        self._since = self._previous_heartbeat()

    # 상태 ------------------------------------------------------------
    def _previous_heartbeat(self):
        """지난 실행이 마지막으로 살아 있던 시각(그 뒤에 바뀐 것을 놓쳤을 수 있다). 처음이면 None."""
        try:
            value = json.loads((self.folder / "status.json").read_text(encoding="utf-8")).get("updated_at")
            return float(value) - 300.0
        except (OSError, ValueError, TypeError, AttributeError):
            return None

    def _set_state(self, state, reason=None, *, force=False):
        self.state, self.reason = state, reason
        now = time.time()
        snapshot = (state, reason, len(self.queue), tuple(self.counts.values()), len(self._dead))
        if (not force and self._status_written is not None and snapshot == self._status_written[0]
                and now - self._status_written[1] < 30):
            return
        data = {"state": state, "reason": reason, "pid": os.getpid(), "queued": len(self.queue),
                "watched_roots": len(self.watcher.watched) if self.watcher else 0, "disconnected": len(self._dead),
                "last_indexed_at": self.last_indexed_at, "updated_at": now, **self.counts}
        temporary = self.folder / "status.tmp"
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            temporary.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            os.replace(temporary, self.folder / "status.json")
            self._status_written = (snapshot, now)
        except OSError:
            pass  # 앱이 읽는 순간에는 바꾸지 못할 수 있다. 다음 번에 쓴다.

    # 설정 ------------------------------------------------------------
    def read_settings(self):
        """('off'|'error'|'held'|'ok', 사유). 설정 파일은 읽기만 한다."""
        settings = TimemachineService.read_settings_file(self.settings_path)
        if settings is None:
            return "error", "settings_unread"
        if not settings.get("realtime_index"):
            return "off", None
        try:
            app = json.loads(self.app_settings_path.read_text(encoding="utf-8"))
            if not isinstance(app, dict):
                raise ValueError("settings")
        except FileNotFoundError:
            app = {}
        except (OSError, ValueError):
            return "error", "settings_unread"
        if normalize_search_backend_mode(app.get("search_backend_mode", "sqlite")) != "sqlite":
            return "held", "backend"
        self.engine = normalize_search_engine(app.get("search_engine"))
        if not settings["enabled"]:
            return "held", "search_off"
        roots = [root for root in settings["roots"] if TimemachineService._root_state(root) == "ok"]
        extensions = settings["extensions"]
        if (self.scope is None or self.scope.roots != [os.path.abspath(r) for r in roots]
                or self.scope.extensions != frozenset(extensions) - frozenset(IMAGE_EXTENSIONS)):
            self._apply_scope(Scope(roots, extensions))
        if not roots:
            return "error", "no_roots"
        return "ok", None

    def _apply_scope(self, scope):
        previous = set(self.scope.roots) if self.scope else set()
        for root in previous - set(scope.roots):
            self._gone_at[root] = time.time() - 60  # 다시 연결되면 이때 뒤의 변경을 대조한다.
        self.scope = scope
        self.queue = {key: item for key, item in self.queue.items() if item.root in scope.roots}
        self._watch()
        for root in scope.roots:
            if root not in previous:
                since = self._gone_at.pop(root, self._since)
                self._reconcile[root] = since if since is not None else time.time()

    def _watch(self):
        self._close_watcher()
        self._dead = set()
        if self.scope and self.scope.roots:
            self.watcher = self.watcher_factory(self.scope.roots, self._on_change)

    def _close_watcher(self):
        if self.watcher is not None:
            self.watcher.close()
            self.watcher = None

    # 알림 ------------------------------------------------------------
    def _on_change(self, root, action, name):
        """감시 스레드에서 부른다. 담기만 한다."""
        with self._inbox_lock:
            if len(self._inbox) >= self.timing.max_queue * 4:
                self._overflowed.add(root)
            else:
                self._inbox.append((root, action, name, time.time()))
        self._wake.set()

    def _take_inbox(self):
        with self._inbox_lock:
            events, self._inbox = list(self._inbox), deque()
            overflowed, self._overflowed = self._overflowed, set()
        now = self.clock()
        for root in overflowed:
            self._need_reconcile(root, time.time() - 60)
        for root, action, name, at in events:
            if self.scope is None or root not in self.scope.roots:
                continue
            if action == 0:
                self._need_reconcile(root, at - 60)
                continue
            if action == -1:
                self._dead.add(root)
                self._rewatch_at = now + self.timing.rewatch_every
                continue
            self._enqueue_event(root, action, os.path.join(root, name), now)

    def _need_reconcile(self, root, since):
        old = self._reconcile.get(root)
        self._reconcile[root] = since if old is None else min(old, since)

    def _enqueue_event(self, root, action, path, now):
        if action in (2, 4):
            # 지워진 것이 파일인지 폴더인지는 알 수 없다. 처리할 때 색인에서 찾는다.
            self._enqueue(path, root, "gone", now)
            return
        try:
            info = os.lstat(path)
        except OSError:
            self._enqueue(path, root, "gone", now)
            return
        if stat.S_ISDIR(info.st_mode):
            # 폴더의 '바뀜'은 안의 파일 알림이 따로 온다. 옮겨 오거나 이름이 바뀐 폴더만 훑는다.
            if action in (1, 5) and not link_like(info) and self.scope.wants_path(root, path, is_dir=True):
                self._enqueue(path, root, "tree", now)
            return
        if self.scope.wants_path(root, path):
            self._enqueue(path, root, "file", now)

    def _enqueue(self, path, root, kind, now, *, delay=None):
        if kind == "gone":
            parts = Path(os.path.relpath(path, root)).parts
            if excluded_name(parts[-1]) or any(self.scope.rules.skip_dir(part) for part in parts[:-1]):
                return
        else:
            # 대소문자만 바꾼 이름: 옛 표기는 지운다.
            for other in self.queue.values():
                if other.path != path and other.path.casefold() == path.casefold() and other.kind == "gone":
                    other.kind = "renamed"
        item = self.queue.get(path)
        due = now + (self.timing.quiet if delay is None else delay)
        if item is None:
            if len(self.queue) >= self.timing.max_queue:
                self._need_reconcile(root, time.time() - 60)
                return
            self.queue[path] = _Item(path, root, kind, now, due)
            return
        item.kind = kind
        item.tries = 0
        item.due = min(due, item.first + self.timing.max_wait)

    # 대조 ------------------------------------------------------------
    def _known(self, prefix):
        """색인에 있는(또는 실패로 적힌) 문서: 경로 → (크기, 수정 시각). prefix 아래만."""
        low = prefix.rstrip("\\/") + os.sep
        high = low[:-1] + chr(ord(os.sep) + 1)
        result = {}
        with self.index._lock:
            for table in ("content_errors", "content_meta"):
                for row in self.index.db.execute(
                        f"SELECT path, size, mtime FROM {table} WHERE path >= ? AND path < ?", (low, high)):
                    result[row[0]] = (row[1], row[2])
        return result

    def _walk(self, root, start):
        """start 아래의 대상 문서 (경로, stat). 열지 못한 폴더가 있으면 마지막에 failed 에 남는다."""
        failed = []

        def files():
            stack = [start]
            while stack and not self._stop.is_set():
                folder = stack.pop()
                try:
                    with os.scandir(folder) as iterator:
                        entries = list(iterator)
                except OSError:
                    failed.append(folder)
                    continue
                for entry in entries:
                    try:
                        info = entry.stat(follow_symlinks=False)
                        if entry.is_symlink() or link_like(info):
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            if not self.scope.rules.skip_dir(entry.name):
                                stack.append(entry.path)
                        elif self.scope.wants_name(entry.name):
                            yield entry.path, info
                    except OSError:
                        failed.append(entry.path)

        return files(), failed

    def reconcile(self, root, since):
        """놓친 변경만 대기열에 넣는다. 전체를 처음부터 색인하지 않는다."""
        if not listable(root):
            return  # 끊긴 폴더의 색인은 그대로 둔다.
        known = self._known(root)
        files, failed = self._walk(root, root)
        seen = set()
        now = self.clock()
        for path, info in files:
            seen.add(os.path.normcase(path))
            stored = known.get(path)
            ctime = getattr(info, "st_birthtime", None) or info.st_ctime
            if cloud_only(getattr(info, "st_file_attributes", 0)) or info.st_size > self.timing.max_file_bytes:
                continue
            changed = (stored != (info.st_size, info.st_mtime) if stored is not None
                       else since is not None and max(info.st_mtime, ctime) >= since)
            if changed:
                if len(self.queue) >= self.timing.max_queue:
                    self._need_reconcile(root, since)
                    return
                # 지금 저장 중일 수 있는 파일은 조용 시간을 지킨다.
                self._enqueue(path, root, "file", now, delay=None if time.time() - info.st_mtime < self.timing.quiet else 0)
        if failed or self._stop.is_set() or not listable(root):
            return
        for path in known:
            if os.path.normcase(path) not in seen and not os.path.lexists(path):
                self._enqueue(path, root, "gone", now, delay=0)

    # 처리 ------------------------------------------------------------
    def _open_index(self):
        if self.index is None:
            self.index = ContentSearchIndex(self.content_db)

    def _process(self, item):
        """True: 끝. False: 나중에 다시."""
        if self.scope is None or item.root not in self.scope.roots:
            return True
        if TimemachineService._root_state(item.root) != "ok" or not listable(item.root):
            return True  # 끊겼거나 링크로 바뀐 조사 폴더: 지우지도 읽지도 않는다.
        if item.kind == "tree":
            return self._process_tree(item)
        if item.kind == "renamed":
            return self._remove([item.path], item.root)
        try:
            info = os.lstat(item.path)
        except (FileNotFoundError, NotADirectoryError):
            gone = list(self._known(item.path))  # 폴더였다면 그 아래 문서들
            return self._remove([item.path, *gone], item.root)
        except OSError:
            return False
        if stat.S_ISDIR(info.st_mode):
            return True
        if (link_like(info) or Scope.through_link(item.root, item.path)
                or not self.scope.wants_path(item.root, item.path)):
            return True
        if cloud_only(getattr(info, "st_file_attributes", 0)):
            self.counts["skipped_cloud"] += 1
            return True  # 읽으면 내려받는다. 앞선 색인은 둔다.
        if info.st_size > self.timing.max_file_bytes:
            return True
        try:
            with open(item.path, "rb") as stream:
                stream.read(1)
        except FileNotFoundError:
            return False
        except OSError:
            return False  # 다른 프로그램이 잠근 파일
        # 다시 해 볼 기회가 남은 동안은 앞선 색인을 지키고, 끝내 읽지 못하면 앱의 색인과 같게 실패로 적는다.
        last = item.tries >= len(self.timing.retries)
        try:
            result = self.index.index_file(item.path, keep_on_error=not last)
        finally:
            # 위치 임시표는 프로세스에 계속 쌓이므로 상주 작업에서는 바로 비운다.
            with content_search._EXTRACTED_LOCATIONS_LOCK:
                content_search._EXTRACTED_LOCATIONS.pop(os.path.abspath(item.path), None)
        self.index.flush()
        if result["error"]:
            if last:
                self._send_kfind(item.path, removed=True)
            return False
        if result["indexed"]:
            self.counts["indexed"] += 1
            self.last_indexed_at = time.time()
        self._send_kfind(item.path)
        return True

    def _process_tree(self, item):
        if Scope.through_link(item.root, item.path) or not os.path.isdir(item.path):
            return True
        files, _failed = self._walk(item.root, item.path)
        now = self.clock()
        for path, _info in files:
            if len(self.queue) >= self.timing.max_queue:
                self._need_reconcile(item.root, time.time() - 60)
                break
            self._enqueue(path, item.root, "file", now, delay=0)
        return True

    def _remove(self, paths, root):
        if not listable(root):
            return True
        with self.index._lock:
            stored = [path for path in paths if self.index.db.execute(
                "SELECT 1 FROM content_meta WHERE path=? UNION ALL SELECT 1 FROM content_errors WHERE path=?",
                (path, path)).fetchone()]
        for path in stored:
            self.index.remove_file(path)
            self.counts["removed"] += 1
        self.index.flush()
        for path in stored:
            self._send_kfind(path, removed=True)
        return True

    def _send_kfind(self, path, *, removed=False):
        if self.kfind is None or self.engine == "legacy":
            return
        self._kfind_pending.pop(path, None)
        try:
            self.ensure_kfind()
            if removed:
                before = self.kfind.status()["generation"]
                self.kfind.remove([doc_key(path=path)])
                self._note_generation(before, self.kfind.status()["generation"])
                return
            with self.index._lock:
                meta = self.index.db.execute("SELECT * FROM content_meta WHERE path=?", (path,)).fetchone()
                if meta is None or (meta["hierarchy_schema_version"] or 0) < CURRENT_HIERARCHY_SCHEMA_VERSION:
                    return
                records = self.index.paragraphs_for_kfind(path)
                doc = doc_from_records(path, records, SimpleNamespace(
                    st_size=meta["size"], st_mtime=meta["mtime"], st_ctime=meta["ctime"]),
                    meta["reference_date"], ["tm"])
            before = self.kfind.status()["generation"]
            sent = self.kfind.ingest(doc)
            self._note_generation(before, sent["generation"])
            with self.index._lock:
                self.index.db.execute("UPDATE content_meta SET kfind_level_rule=?, kfind_gen=? WHERE path=?",
                                      (doc["level_rule"], sent["generation"], path))
                self.index.db.commit()
        except Exception as exc:
            _log.info("검색 서비스에 보내지 못해 나중에 다시: %s", type(exc).__name__)
            if len(self._kfind_pending) < self.timing.max_queue:
                self._kfind_pending[path] = removed
            self._kfind_retry_at = self.clock() + self.timing.kfind_retry

    def _note_generation(self, before, after):
        """이 작업만으로 늘어난 검색 서비스 세대 구간을 적는다. 열려 있는 앱은 그 구간이면 다시 보내지 않는다."""
        path = self.folder / "kfind_gen.json"
        try:
            old = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            old = None
        start = old.get("from", before) if isinstance(old, dict) and old.get("to") == before else before
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix(".tmp")
            temporary.write_text(json.dumps({"from": start, "to": after}), encoding="utf-8")
            os.replace(temporary, path)
        except OSError:
            pass  # 못 적으면 앱이 예전처럼 모두 다시 보낸다.

    def _retry_kfind(self):
        if not self._kfind_pending or self.clock() < self._kfind_retry_at:
            return
        with self.lock.requested(self.timing.lock_wait, self._stop) as held:
            if not held:
                return
            for path, removed in list(self._kfind_pending.items())[:20]:
                self._send_kfind(path, removed=removed)
                if path in self._kfind_pending:
                    break

    # 순환 ------------------------------------------------------------
    def _due(self):
        now = self.clock()
        ready = [item for item in self.queue.values() if item.due <= now]
        # 지우기를 먼저: 이름 바꾸기에서 옛 항목이 잠깐이라도 새 항목과 함께 보이지 않게.
        return min(ready, key=lambda item: (item.kind not in ("gone", "renamed"), item.due)) if ready else None

    def step(self):
        """한 바퀴. 계속하면 True, 끝나야 하면(끔) False."""
        now = self.clock()
        if now - self._settings_checked >= self.timing.settings_every:
            self._settings_checked = now
            status, reason = self.read_settings()
            if status == "off":
                return False
            self._settings_error = None if status == "ok" else (("held" if status == "held" else "error"), reason)
        if self._settings_error:
            self._take_inbox()
            self._set_state(*self._settings_error)
            return True
        self._take_inbox()
        if self._dead and now >= self._rewatch_at:
            dead = set(self._dead)
            self._rewatch_at = now + self.timing.rewatch_every
            self._watch()
            for root in dead:
                if self.watcher and root in self.watcher.watched:
                    self._need_reconcile(root, time.time() - self.timing.rewatch_every - 60)
                else:
                    self._dead.add(root)
        for root in list(self._reconcile):
            if now - self._reconciled.get(root, -1e9) >= self.timing.reconcile_every and len(self.queue) < 100:
                since = self._reconcile.pop(root)
                self._reconciled[root] = now
                with self.lock.requested(self.timing.lock_wait, self._stop) as held:
                    if not held:
                        self._need_reconcile(root, since)
                        continue
                    self._open_index()
                    self.reconcile(root, since)
        item = self._due()
        if item is None:
            self._retry_kfind()
            self._set_state("watching")
            return True
        if len(self.queue) > self.timing.battery_queue and self.on_battery():
            self._set_state("held", "battery")
            return True
        self._set_state("indexing")
        with self.lock.requested(self.timing.lock_wait, self._stop) as held:
            if not held:
                self._set_state("waiting")
                return True
            started = self.clock()
            self.queue.pop(item.path, None)
            try:
                self._open_index()
                done = self._process(item)
            except (OSError, sqlite3.Error):
                _log.warning("문서 색인을 나중에 다시 합니다.", exc_info=True)
                done = False
            except Exception:
                _log.exception("문서 색인 실패")
                self.counts["failed"] += 1
                done = True
        if not done:
            if item.tries < len(self.timing.retries):
                item.due = self.clock() + self.timing.retries[item.tries]
                item.first = item.due
                item.tries += 1
                self.queue.setdefault(item.path, item)
            else:
                self.counts["failed"] += 1  # 30분 점검이 다시 본다.
        # 대량 복사 때 CPU 를 절반 넘게 쓰지 않게, 걸린 만큼 쉰다.
        if self.queue:
            self._stop.wait(min(self.timing.max_rest, max(0.0, self.clock() - started)))
        return True

    def idle_seconds(self):
        # 미루는 중(배터리 등)에는 대기열이 남아 있어도 헛돌지 않는다.
        if not self.queue or self._settings_error or self.state in ("held", "waiting", "error"):
            return self.timing.tick
        return max(0.0, min(self.timing.tick, min(item.due for item in self.queue.values()) - self.clock()))

    def run(self, should_stop=lambda: False):
        self._set_state("starting", force=True)
        try:
            while not self._stop.is_set() and not should_stop():
                try:
                    if not self.step():
                        break
                except Exception:
                    _log.exception("실시간 색인 순환 오류")
                    self._set_state("error", "internal")
                    self._stop.wait(5.0)
                self._wake.wait(self.idle_seconds() or 0.01)
                self._wake.clear()
        finally:
            self.close()

    def stop(self):
        self._stop.set()
        self._wake.set()

    def close(self):
        self._close_watcher()
        if self.index is not None:
            self.index.close()
            self.index = None
        if self.kfind is not None:
            self.kfind.close()
        self._set_state("stopped", force=True)


# ---------------------------------------------------------------- 프로세스
def _lower_priority():
    if os.name != "nt":
        return
    import ctypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    kernel.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    kernel.SetPriorityClass(kernel.GetCurrentProcess(), 0x00004000)  # BELOW_NORMAL: 자식(klib)도 같다


def _mutex():
    """설치 프로그램이 상주 작업이 끝났는지 볼 이름. 시험에서는 만들지 않는다."""
    if os.name != "nt" or os.environ.get("DOCFIT_FORBID_REAL_DATA") == "1":
        return None
    import ctypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    return kernel.CreateMutexW(None, False, MUTEX_NAME)


def _on_battery():
    from .idle_gate import WindowsIdleProbe
    return bool(WindowsIdleProbe._battery())


def _log_to(folder):
    handler = logging.handlers.RotatingFileHandler(folder / "worker.log", maxBytes=256 * 1024, backupCount=1,
                                                   encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logging.getLogger().addHandler(handler)
    logging.getLogger().setLevel(logging.INFO)


def main(arguments=None, *, settings_root=None, content_db=None, timing=Timing, **options):
    if list(arguments or []) not in ([], ["--realtime-index"]):
        return 2
    if settings_root is None:
        from .sidebar_launch import _data_folder
        settings_root = _data_folder()
    if content_db is None:
        from .kagent_client import data_dir
        content_db = data_dir() / "timeline-content.sqlite"
    folder = folder_for(content_db)
    folder.mkdir(parents=True, exist_ok=True)
    # 앱이 실행 여부를 보느라 잠깐 잡을 수 있어 조금 기다린다.
    deadline = time.monotonic() + 2.0
    single = try_lock(folder / "worker.lock")
    while single is None and time.monotonic() < deadline:
        time.sleep(0.1)
        single = try_lock(folder / "worker.lock")
    if single is None:
        return 0  # 이미 떠 있다.
    stop_file = folder / "stop"
    try:
        stop_file.unlink(missing_ok=True)
        _log_to(folder)
        _mutex()
        _lower_priority()
        if "kfind" not in options:
            from .kfind_client import KfindClient
            options["kfind"] = KfindClient(timeout=10.0)
            if os.environ.get("DOCFIT_FORBID_REAL_DATA") != "1":
                from .kfind_process import ensure_kfind_running
                options["ensure_kfind"] = ensure_kfind_running
        options.setdefault("on_battery", _on_battery)
        RealtimeIndexer(settings_root, content_db, timing=timing, **options).run(stop_file.exists)
        stop_file.unlink(missing_ok=True)
        return 0
    finally:
        single.__exit__(None, None, None)
