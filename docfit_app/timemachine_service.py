"""몽땅검색 화면 명령과 기존 KAgent 색인 저장소의 앱 측 연결."""
from __future__ import annotations

import base64
import hashlib
import itertools
import json
import logging
import math
import os
import queue
import secrets
import shutil
import stat
import subprocess
import tempfile
import threading
import time
import unicodedata
from pathlib import Path
from types import SimpleNamespace

from docfit_core.timemachine import korean_query, name_query, thumbs
from docfit_core.path_utils import path_is_within
from docfit_core.timemachine.content_search import ContentSearchIndex
from docfit_core.timemachine.search_backend import ModeSearchBackend, RustBackend, SearchBackend, SqliteBackend
from docfit_core.timemachine.kfind_records import doc_from_records, doc_key
from docfit_core.timemachine.content_search import CURRENT_HIERARCHY_SCHEMA_VERSION
from docfit_core.timemachine.kfind_results import to_keyword_rows, to_hierarchy_rows
from docfit_core.timemachine.related import related_documents
from docfit_core.timemachine.related_query import parse_related_query
from docfit_core.timemachine.rules import DEFAULT_EXTENSIONS, EXCLUDED_DIRS, IMAGE_EXTENSIONS, KINDS, Rules, SUPPORTED_EXTENSIONS, cloud_only_stat, excluded_name
from docfit_core.timemachine.scan import default_roots, listable, scan_roots
from docfit_core.timemachine.store import Store
from . import extra_name_folders, file_name_index, realtime_lock
from .realtime_control import RealtimeControl
from .idle_gate import DEFAULT_IDLE_SECONDS, clamp_idle_seconds
from .kagent_client import KAgentClient, data_dir
from .kfind_client import KfindClient, KfindError
from .rust_scan import find_klib_executable
from .settings_schema import normalize_search_engine, normalize_search_backend_mode
from .unified_search_host import UnifiedSearchHost

THUMBNAIL_SLOTS = 2
THUMBNAIL_WAIT_SECONDS = 8.0
THUMBNAIL_TIME_LIMIT = 5.0
# 쉬는 시간 색인(IDLE1): 스케줄러 작업 이름과, 쉬는 시간마다 변경분을 다시 훑는 최소 간격(초)
CONTENT_IDLE_JOB = "timemachine-content"
CONTENT_IDLE_EVERY_SECONDS = 1800
RECOVERY_SEED_DELAY_SECONDS = 30
EXTRA_OPEN_SECONDS = 5.0       # 추가 폴더의 결과를 열기 전 확인에 기다리는 시간
ROOT_PROBE_SECONDS = 2.0       # 조사 폴더 연결 확인을 화면 응답이 기다리는 시간(끊긴 공유는 뒤에서 마저 본다)


ALLOWED_FEATURES = frozenset(("rename_batch", "convert", "document_edit"))


class TimemachineService:
    _root_states = {}  # 인스턴스마다 __init__ 에서 새로 만든다.

    def __init__(self, settings_root, *, db_path=None, agent=None, opener=None,
                 revealer=None, scanner=scan_roots, thumb_dir=None, feature_api=None,
                 developer_mode=None, idle_scheduler=None, kfind_client=None, search_engine_provider=None,
                 search_backend_mode_provider=None,
                 search_backend: SearchBackend | None = None, unified_host=None, extra_folders=None,
                 realtime=None):
        self.unified_host = unified_host if unified_host is not None else UnifiedSearchHost()
        self.search_engine_provider = search_engine_provider
        self.search_backend_mode_provider = search_backend_mode_provider
        self._unsupported_search_backend_logged = set()
        self.settings_root = Path(settings_root)
        self.settings_path = self.settings_root / "timemachine.json"
        self.store = Store(db_path or data_dir() / "timeline.db")
        excluded_rows = self.store.purge_excluded()
        content_db = (Path(db_path).with_suffix(".content.sqlite") if db_path else data_dir() / "timeline-content.sqlite")
        self.content_index = ContentSearchIndex(content_db)
        self._content_db = content_db
        # 실시간 색인 상주 작업(RTBODY1): 켜져 있을 때만 쓰기 차례를 맞춘다.
        self._write_lock = realtime_lock.ContentWriteLock(realtime_lock.folder_for(content_db))
        self._leases = threading.local()
        self.realtime = realtime if realtime is not None else RealtimeControl(realtime_lock.folder_for(content_db))
        self.search_backend = search_backend if search_backend is not None else ModeSearchBackend(
            SqliteBackend(self.content_index),
            RustBackend(executable=find_klib_executable(), index_dir=data_dir() / "timemachine-tantivy"),
            self._search_backend_mode)
        self.kfind = kfind_client if kfind_client is not None else KfindClient()
        self._kfind_ids = itertools.count(secrets.randbits(63))
        self._kfind_pending = {}
        self._kfind_synced = False
        self._kfind_generation = None
        self._kfind_recovery_requested = False
        self._engine_state = {"engine": "legacy", "engine_reason": "not_connected", "corpus": "pending"}
        self.agent = agent if agent is not None else KAgentClient()
        self.opener = opener if opener is not None else self._open_file
        self.revealer = revealer if revealer is not None else self._reveal_file
        self.scanner = scanner
        self.thumbnails = thumbs.ThumbnailCache(thumb_dir or data_dir() / "thumbs")
        thumbs.purge_excluded_cache(self.thumbnails, excluded_rows)
        self.feature_api = feature_api
        self.developer_mode = developer_mode or (lambda: False)
        self._pdf_child_target = None
        self._thumbnail_slots = threading.BoundedSemaphore(THUMBNAIL_SLOTS)
        self._settings_lock = threading.RLock()
        self._scan_lock = threading.Lock()
        self._content_lock = threading.RLock()
        self._content_cancel = threading.Event()
        self._closing = False
        self._scan_thread = None
        self._content_thread = None
        self._content_process = None
        self._content_pending_roots = None
        self._content_state = self._new_content_state(running=False, phase="idle", trigger=None)
        self._scan_state = {"running": False, "seen": 0, "written": 0, "removed": 0,
                            "errors": [], "started_at": None, "finished_at": None}
        self._rescan = False
        self._content_idle_ctx = None
        self.content_work_busy = None
        # 조사 폴더 상태: 설정에는 남기되 offline(열 수 없음)은 건너뛰고, blocked(링크·정션·폴더 아님)는 쓰지 않는다.
        self._root_states = {}
        self._root_probes = {}
        self._settings_unread = False
        self._settings = self._load_settings()
        self._probe_roots()
        # 추가 폴더(이동식·네트워크) 파일명 색인: 이 프로세스(사용자 권한)에서만. 목록이 없으면 스레드도 없다.
        self.extra_folders = extra_folders if extra_folders is not None else extra_name_folders.ExtraNameFolders()
        self._configure_extra_folders()
        # 쉬는 시간 색인(IDLE1): 스케줄러가 주어졌을 때만(앱). 시험·다른 진입점은 예전처럼 곧바로 자동 재색인.
        self.idle_scheduler = idle_scheduler
        if idle_scheduler is not None:
            self._configure_idle()
            idle_scheduler.register(_ContentIdleJob(self), every=CONTENT_IDLE_EVERY_SECONDS)
        if idle_scheduler is not None:
            # 앱: 색인 점검(오래된 색인이면 문단 대응 표를 통째로 다시 채울 수 있어 오래 걸린다)은 서비스를 만드는 길을
            # 막지 않게 뒤에서 한다. 몽땅검색 화면이 첫 응답을 곧바로 받는다(2026-11-28 첫 실행이 너무 느림).
            check = threading.Thread(target=self._startup_content_check, name="timemachine-startup-check", daemon=True)
            check.start()
        else:
            self._startup_content_check()
        if idle_scheduler is not None:
            # 업데이트로 검색 서비스 색인이 비었으면(형식 변경 재구축) 앱 검색을 기다리지 않고 복구 seeding.
            # 단축키 창만 쓰는 사용자도 본문 검색이 곧 돌아오게 한다. 앱 시작을 막지 않게 별도 스레드·짧은 지연.
            # 재색인할 문서가 남아 있어도(쉬는 시간 예약만 됨) 항상 점검한다 — elif였을 때 v2.2.69 후보에서 복구가 안 돌았다.
            timer = threading.Timer(RECOVERY_SEED_DELAY_SECONDS, self._recover_empty_kfind)
            timer.daemon = True
            timer.start()

    def _startup_content_check(self):
        """시작 때 본문 색인이 오래됐거나 비었는지 보고 재색인을 예약한다."""
        try:
            if self._closing:
                return
            if self.content_index.needs_reindex_count(roots=self._usable_roots()) > 0:
                self._schedule_content_refresh()
            elif self._auto_refresh_enabled() and self._content_index_needs_work():
                refresh_timer = threading.Timer(0.25, self._kick_auto_content_refresh)
                refresh_timer.daemon = True
                refresh_timer.start()
        except Exception:
            logging.getLogger(__name__).warning("몽땅검색 시작 점검 실패", exc_info=True)

    def _recover_empty_kfind(self):
        """검색 서비스 문서 수가 0인데 앱 내용 색인에 문서가 있으면 seeding을 시작한다(실패는 조용히 무시)."""
        try:
            if self._closing or self._search_engine() == "legacy" or not self._settings["roots"]:
                return
            stale = self.kfind.stale("tm", 0xffffffff, limit=1).get("doc_keys", [])
            if not stale:
                return
            with self._content_lock:
                self._kfind_synced = False
                busy = self._content_state["running"] or (self._content_thread and self._content_thread.is_alive())
                if not busy:
                    self._kfind_recovery_requested = True
            if busy:
                # 다른 내용 색인 작업 중이면 1분 뒤 다시(그 작업 끝의 seeding이 먼저 채우면 문서 수가 0이 아니어서 멈춤).
                self._recovery_tries = getattr(self, "_recovery_tries", 0) + 1
                if self._recovery_tries <= 30:
                    timer = threading.Timer(60, self._recover_empty_kfind)
                    timer.daemon = True
                    timer.start()
                return
            self._start_kfind_seeding()
        except Exception as exc:
            # 새 검색 엔진(kfind)에 아직 닿지 않았다. 예전에는 여기서 조용히 끝나 '새 엔진 연결 대기(not_connected)'가
            # 영원히 남았다. 앱 시작 직후에는 kfind가 아직 뜨는 중일 수 있으니 1분 간격으로 몇 번 더 시도한다.
            tries = getattr(self, "_connect_tries", 0) + 1
            self._connect_tries = tries
            with self._content_lock:
                if self._engine_state.get("engine_reason") == "not_connected":
                    self._engine_state.update(engine_reason="kfind_unreachable")
            logging.getLogger(__name__).info("새 검색 엔진 연결 재시도 %s/10: %s", tries, exc)
            if tries <= 10 and not self._closing:
                timer = threading.Timer(60, self._recover_empty_kfind)
                timer.daemon = True
                timer.start()

    @staticmethod
    def _open_file(path):
        os.startfile(path)

    @staticmethod
    def _reveal_file(path):
        subprocess.Popen(["explorer", "/select," + path])

    @classmethod
    def _defaults(cls):
        return {"roots": default_roots(), "time_mode": "max", "enabled": False, "extensions": list(DEFAULT_EXTENSIONS), "rust_content_index": True,
                "search_engine": "kfind",
                "search_backend_mode": "sqlite", "unified_view": True,
                "idle_indexing": True, "idle_seconds": DEFAULT_IDLE_SECONDS}

    def _search_engine(self):
        if self.search_engine_provider is not None:
            return normalize_search_engine(self.search_engine_provider())
        value = self._settings.get("search_engine", "kfind")
        return value if value in {"kfind", "legacy", "shadow"} else "kfind"

    def _search_backend_mode(self):
        source = (self.search_backend_mode_provider() if self.search_backend_mode_provider is not None
                  else self._settings.get("search_backend_mode", "sqlite"))
        requested = normalize_search_backend_mode(source)
        return requested

    def _engine_status(self):
        with self._content_lock:
            state = dict(self._engine_state)
            requested = self._search_engine()
            if requested == "legacy":
                state.update(engine="legacy", engine_reason="configured_legacy")
            connection = self.kfind.state()
            # 전환 상태는 표시할 때마다 한곳에서 계산한다. configured_legacy는 자동 대체가 아니다.
            transition = ("legacy" if requested == "legacy" else
                          "ready" if state["engine"] == "kfind" else
                          "seeding" if state["corpus"] == "seeding" else
                          "pending" if state["corpus"] == "pending" else "fallback")
            bundle = {**state, "requested_engine": requested, "connection": connection,
                      "transition": transition}
            return {**bundle, "search_engine_status": bundle}

    def _write_lease(self):
        active = bool(getattr(self, "_settings", {}).get("realtime_index"))
        return realtime_lock.AppWriteLease(self._write_lock if active else None, self.content_index.flush)

    def _lease_pause_point(self, will_wait=False):
        lease = getattr(self._leases, "current", None)
        if lease is not None:
            lease.pause_point(will_wait)

    def _lease_hold(self, cancel_event):
        lease = getattr(self._leases, "current", None)
        return lease is None or lease.hold(cancel_event)

    def _follow_realtime_generation(self, current):
        """검색 서비스 세대 변화가 실시간 색인 작업이 보낸 것뿐이면 따라간다(모든 문서를 다시 보내지 않게)."""
        if not self._settings.get("realtime_index") or self._kfind_generation in (None, current):
            return
        try:
            data = json.loads((self._write_lock.folder / "kfind_gen.json").read_text(encoding="utf-8"))
            if data["to"] == current and data["from"] <= self._kfind_generation <= current:
                self._kfind_generation = current
        except (OSError, ValueError, KeyError, TypeError):
            return

    def _kfind_sync(self, path, result):
        """색인/위계/삭제 후 동기화 대기열. legacy에서는 연결·대기열 모두 건드리지 않는다."""
        if self._search_engine() == "legacy" or result.get("error"):
            return
        with self._content_lock:
            self._kfind_pending[os.path.abspath(path)] = dict(result)
            self._kfind_synced = False
            self._engine_state.update(corpus="pending", engine="legacy", engine_reason="kfind_pending")

    def _seed_kfind(self, cancel_event):
        """pending → seeding → synced|pending|failed. 실패는 기존 색인 작업을 실패시키지 않는다."""
        if self._search_engine() == "legacy" or cancel_event.is_set():
            return
        with self._content_lock:
            pending = dict(self._kfind_pending)
            self._content_state["phase"] = "kfind_seeding"
            self._engine_state.update(corpus="seeding", engine="legacy", engine_reason="kfind_seeding")
        try:
            initial_status = self.kfind.status()
            paths = self.content_index.indexed_paths(roots=self._usable_roots()) if self._settings["roots"] else []
            # 기존 kfind 색인도 파일 형식·폴더 비트맵이 비어 있으므로 앱 메타 판으로 재전송 대상을 합친다.
            stale_keys = set()
            if (initial_status.get("docs", initial_status.get("count", 0))
                    and self._kfind_generation is not None):
                after = None
                while True:
                    page = self.kfind.stale("tm", CURRENT_HIERARCHY_SCHEMA_VERSION, after=after)
                    batch = page.get("doc_keys", [])
                    stale_keys.update(batch)
                    if not page.get("more"):
                        break
                    if not batch or batch[-1] == after:
                        raise KfindError("kfind_stale_inventory_stalled")
                    after = batch[-1]
            if stale_keys:
                paths = [p for p in paths if doc_key(path=p) in stale_keys]
            doc_count = initial_status.get("docs")
            if doc_count is None:
                doc_count = initial_status.get("count")
            try:
                doc_count = int(doc_count) if doc_count is not None else None
            except (TypeError, ValueError):
                doc_count = None
            generation = initial_status.get("generation")
            self._follow_realtime_generation(generation)
            generation_changed = (self._kfind_generation is not None and generation != self._kfind_generation)
            is_recovery = self._kfind_recovery_requested or (bool(paths) and doc_count == 0)
            path_keys = {doc_key(path=p) for p in paths}
            for path, result in pending.items():
                if cancel_event.is_set():
                    return
                if result.get("removed") or doc_key(path=path) not in path_keys:
                    self.kfind.remove([doc_key(path=path)])
            # 같은 서비스 세대의 변경분이면 그 문서만 보낸다. 첫 연결·재시작·외부 변경·복구 seeding은 다시 전체 seeding.
            if pending and initial_status["generation"] == self._kfind_generation and not is_recovery and not stale_keys:
                changed = {doc_key(path=p) for p in pending}
                paths = [p for p in paths if doc_key(path=p) in changed]
            if is_recovery and self._content_idle_ctx is not None:
                self._content_idle_ctx.enter_background()
            self._kfind_recovery_requested = False
            for idx, path in enumerate(paths):
                if cancel_event.is_set() or self._closing:
                    return
                self._lease_pause_point(self._content_idle_ctx is not None)
                if is_recovery:
                    if idx > 0:
                        time.sleep(0.01)
                        if cancel_event.is_set() or self._closing:
                            return
                elif self._content_idle_ctx is not None and not self._content_idle_ctx.checkpoint(cancel_event):
                    cancel_event.set()
                    return
                if not self._lease_hold(cancel_event):
                    return
                if self.content_index.stale_hierarchy_paths([path]):
                    releveled = self.content_index.relevel_file(path)
                    # 온라인 전용 파일은 열지 않고 저장된 본문·위계를 보낸다(전송 전체를 실패로 두지 않는다).
                    if releveled.get("mode") != "cloud" and self.content_index.stale_hierarchy_paths([path]):
                        raise KfindError("kfind_hierarchy_pending")
                # 원문과 stat은 같은 SQLite 스냅숏. 사용자 문서를 다시 열지 않는다.
                with self.content_index._lock:
                    meta = self.content_index.db.execute("SELECT * FROM content_meta WHERE path=?", (path,)).fetchone()
                    if meta is None:
                        continue
                    records = self.content_index.paragraphs_for_kfind(path)
                    doc = doc_from_records(path, records, SimpleNamespace(st_size=meta["size"],
                        st_mtime=meta["mtime"], st_ctime=meta["ctime"]), meta["reference_date"], ["tm"])
                result = self.kfind.ingest(doc)
                with self.content_index._lock:
                    self.content_index.db.execute("UPDATE content_meta SET kfind_level_rule=?, kfind_gen=? WHERE path=?",
                        (doc["level_rule"], result["generation"], path))
                    self.content_index.db.commit()
            status = self.kfind.status()
            with self._content_lock:
                for path, result in pending.items():
                    if self._kfind_pending.get(path) is result:
                        self._kfind_pending.pop(path)
                self._kfind_synced = not self._kfind_pending
                self._kfind_generation = status["generation"]
                self._engine_state.update(corpus="synced" if self._kfind_synced else "pending",
                    engine="kfind" if self._kfind_synced else "legacy",
                    engine_reason=None if self._kfind_synced else "kfind_pending")
        except Exception as exc:
            with self._content_lock:
                self._kfind_synced = False
                self._engine_state.update(corpus="failed", engine="legacy", engine_reason=str(exc))
        finally:
            if cancel_event.is_set():
                with self._content_lock:
                    self._kfind_synced = False
                    self._engine_state.update(corpus="pending", engine="legacy", engine_reason="kfind_seed_cancelled")

    def _start_kfind_seeding(self):
        with self._content_lock:
            if self._closing or self._content_state["running"] or (self._content_thread and self._content_thread.is_alive()):
                return
            self._content_cancel = threading.Event()
            # 검색 서비스 전송은 파일을 훑지 않으므로 앞선 색인의 '온라인 전용' 수를 그대로 보인다.
            skipped_cloud = self._content_state.get("skipped_cloud", 0)
            self._content_state = self._new_content_state(running=True, phase="kfind_seeding", trigger="auto")
            self._content_state["skipped_cloud"] = skipped_cloud
            def run():
                self._leases.current = self._write_lease()
                try:
                    self._seed_kfind(self._content_cancel)
                    with self._content_lock:
                        if self._engine_state["corpus"] == "failed":
                            self._content_state["failure_reason"] = self._engine_state["engine_reason"]
                finally:
                    self._leases.current.release()
                    self._leases.current = None
                    self._finish_content_index(self._content_cancel)
            self._content_thread = threading.Thread(target=run, name="kfind-seeding", daemon=True)
            self._content_thread.start()

    @staticmethod
    def _idle_values(source, fallback):
        """쉬는 시간 색인 설정 두 값. 잘못된 값은 그 값만 fallback으로(조사 폴더 설정을 잃지 않게)."""
        enabled = source.get("idle_indexing", fallback["idle_indexing"])
        if type(enabled) is not bool:
            enabled = fallback["idle_indexing"]
        seconds = source.get("idle_seconds", fallback["idle_seconds"])
        try:
            seconds = clamp_idle_seconds(seconds)
        except ValueError:
            seconds = fallback["idle_seconds"]
        return {"idle_indexing": enabled, "idle_seconds": seconds}

    def _configure_idle(self):
        if self.idle_scheduler is not None:
            self.idle_scheduler.configure(enabled=self._settings.get("idle_indexing", True),
                                          idle_seconds=self._settings.get("idle_seconds", DEFAULT_IDLE_SECONDS))

    def _idle_indexing_on(self):
        return self.idle_scheduler is not None and self._settings.get("idle_indexing", True)

    def _content_auto_enabled(self):
        return bool(self._settings.get("enabled") and any(os.path.isdir(root) for root in self._settings.get("roots", [])))

    def _content_index_needs_work(self):
        if not self._content_auto_enabled():
            return False
        return (not self.content_index.indexed_paths(roots=self._usable_roots()) or
                self.content_index.needs_reindex_count(roots=self._usable_roots()) > 0)

    def _content_reindex_paths(self):
        return self.content_index.stale_hierarchy_paths(
            self.content_index.indexed_paths(roots=self._usable_roots()))

    def _auto_refresh_enabled(self):
        return self._content_auto_enabled() and self.idle_scheduler is not None

    def _schedule_content_refresh(self, *, allow_empty=False):
        """자동 재색인 요청 한 곳: 쉬는 시간 색인이 켜져 있으면 스케줄러에 맡기고, 아니면 예전처럼 곧바로."""
        if self._idle_indexing_on() and (allow_empty or self.content_index.indexed_paths(roots=self._usable_roots())):
            self.idle_scheduler.request(CONTENT_IDLE_JOB)
        else:
            self._refresh_content_index_async(allow_empty=allow_empty)

    def _kick_auto_content_refresh(self):
        if self._auto_refresh_enabled() and self._content_index_needs_work():
            self._schedule_content_refresh(allow_empty=True)

    def _content_worker_busy(self):
        try:
            return bool(self.content_work_busy and self.content_work_busy())
        except Exception:
            return False

    def run_idle_content_refresh(self, ctx):
        """스케줄러 스레드에서: 변경분 자동 재색인을 쉬는 시간 모드로 돌리고 끝날 때까지 기다린다."""
        if not self._refresh_content_index_async(idle_ctx=ctx, allow_empty=True):
            return
        with self._content_lock:
            worker = self._content_thread
        while worker is not None and worker.is_alive():
            worker.join(0.2)
            if ctx.stopped and worker.is_alive():
                self.cancel_content_index(wait=True, timeout=2.0)
                break

    def _klib_executable(self):
        env_exe = os.environ.get("KLIB_EXE")
        if env_exe and os.path.isfile(env_exe):
            return Path(env_exe)
        candidates = []
        if getattr(__import__('sys'), "frozen", False):
            candidates.append(Path(__import__('sys')._MEIPASS) / "resources" / "klib.exe")
        candidates.extend((Path(__file__).resolve().parents[1] / "resources" / "klib.exe",
                           Path(__file__).resolve().parents[1] / "klib" / "target" / "debug" / "klib.exe",
                           Path(__file__).resolve().parents[1] / "klib" / "target" / "release" / "klib.exe"))
        return next((path for path in candidates if path.is_file()), None)

    def _run_klib_index(self, paths, cancel_event, seen, indexed, errors):
        """Index one supported batch; failed files are returned for Python fallback."""
        executable = self._klib_executable()
        if not executable or not paths:
            return paths, seen, indexed, errors
        with self.content_index._lock:
            if getattr(self.content_index.db, "in_transaction", False):
                self.content_index.db.commit()
        process = None
        outcomes = {}
        try:
            process = subprocess.Popen([str(executable), "index-content", self.content_index.path, *map(str, paths)],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace", bufsize=1)
            with self._content_lock:
                self._content_process = process
            lines = queue.Queue()
            def read_output():
                for output_line in process.stdout:
                    lines.put(output_line)
                lines.put(None)
            threading.Thread(target=read_output, name="klib-content-progress", daemon=True).start()
            output_done = False
            while not output_done:
                if cancel_event.is_set():
                    process.terminate()
                    try: process.wait(timeout=2)
                    except subprocess.TimeoutExpired: process.kill()
                    return [], seen, indexed, errors
                try:
                    line = lines.get(timeout=.05)
                except queue.Empty:
                    continue
                if line is None:
                    output_done = True
                    continue
                try:
                    event = json.loads(line)
                    path = os.path.normcase(os.path.abspath(event.get("path", "")))
                    status = event.get("status")
                    if path:
                        outcomes[path] = status
                    if status in ("indexed", "skipped"):
                        seen += 1
                        indexed += status == "indexed"
                        with self._content_lock:
                            self._content_state.update(seen=seen, indexed=indexed,
                                                       errors=errors, processed=seen,
                                                       total=len(paths))
                except (ValueError, TypeError):
                    continue
            returncode = process.wait()
            failed = [path for path in paths if returncode != 0 or outcomes.get(os.path.normcase(os.path.abspath(str(path)))) in (None, "error")]
            return failed, seen, indexed, errors
        except (OSError, ValueError, subprocess.SubprocessError):
            if process and process.poll() is None:
                process.terminate()
                try: process.wait(timeout=2)
                except subprocess.TimeoutExpired: process.kill()
            return paths, seen, indexed, errors
        finally:
            if process and process.stdout:
                process.stdout.close()
            with self._content_lock:
                self._content_process = None

    def close(self):
        with self._content_lock:
            if self._closing:
                return
            self._closing = True
        if self.idle_scheduler is not None:
            self.idle_scheduler.unregister(CONTENT_IDLE_JOB)
        self.cancel_content_index(wait=False)
        with self._scan_lock:
            scan_worker = self._scan_thread
        for worker in (scan_worker, self._content_thread):
            if worker and worker.ident is not None and worker is not threading.current_thread():
                worker.join()
        self.unified_host.close()
        self.extra_folders.close()
        self.kfind.close()
        close_backend = getattr(self.search_backend, "close", None)
        if close_backend:
            close_backend()
        self.content_index.close()
        self.store.close()

    def content_status(self):
        """시작·취소·조회가 공유하는 작업 상태와 저장 상태 응답."""
        with self._content_lock:
            state = dict(self._content_state)
            ctx = self._content_idle_ctx
        if ctx is not None and state.get("running"):
            state["yielded"] = bool(ctx.yielded)
        elif state.get("running") and self._content_worker_busy():
            state["yielded"] = True
        idle = self.idle_scheduler.status() if self.idle_scheduler is not None else None
        return {"ok": True, **state, "idle": idle, **self._engine_status(),
                **self.search_backend.status(roots=self._usable_roots())}

    @staticmethod
    def _new_content_state(*, running, phase, trigger):
        """작업 상태 한 벌. trigger: manual(사용자 시작) | auto(곧바로 자동) | idle(쉬는 시간 자동) | None.
        total은 처리할 문서 수가 정해지면(목록을 다 훑은 뒤) 채운다. yielded는 쉬는 시간 모드에서 사용자에게 양보 중.
        skipped_cloud는 색인해야 하지만 온라인 전용이라 읽지 않은 문서 수(내려받으면 다음 색인에서 처리)."""
        return {"running": running, "seen": 0, "indexed": 0, "errors": 0, "cancelled": False,
                "started_at": time.time() if running else None, "finished_at": None,
                "phase": phase, "failure_reason": None, "trigger": trigger, "total": None,
                "processed": 0, "yielded": False, "skipped_cloud": 0}

    def _finish_content_index(self, cancel_event):
        with self._content_lock:
            self._content_state.update(running=False, cancelled=cancel_event.is_set(), finished_at=time.time(),
                                       phase="failed" if self._content_state.get("failure_reason") else
                                       "cancelled" if cancel_event.is_set() else "finished", yielded=False)
            self._content_idle_ctx = None

    def _content_index_worker(self, roots, extensions, cancel_event=None, use_rust=True, idle_ctx=None):
        cancel_event = cancel_event or self._content_cancel
        seen = indexed = errors = 0
        processed = 0
        total = None

        def proceed():
            """문서(또는 폴더) 하나를 시작하기 직전. 쉬는 시간 모드면 사용자가 쓰는 동안 여기서 기다린다."""
            if cancel_event.is_set():
                return False
            # 멈춰 기다리게 되면(쉬는 시간 양보 등) 먼저 커밋하고 실시간 색인에 차례를 넘긴다.
            self._lease_pause_point(idle_ctx is not None or self._content_worker_busy())
            while self._content_worker_busy() and not cancel_event.is_set():
                with self._content_lock:
                    self._content_state.update(yielded=True)
                cancel_event.wait(0.5)
            with self._content_lock:
                self._content_state.update(yielded=False)
            if idle_ctx is not None and not idle_ctx.checkpoint(cancel_event):
                cancel_event.set()
                return False
            return self._lease_hold(cancel_event)

        skipped_cloud = set()

        def skip_cloud(path):
            """온라인 전용이면 True: 읽으면 내려받으므로 열지 않는다. 앞선 색인은 그대로 둔다."""
            info = cloud_only_stat(path)
            if info is None:
                return False
            if not self.content_index.is_current(path, info):
                skipped_cloud.add(path)
                with self._content_lock:
                    self._content_state.update(skipped_cloud=len(skipped_cloud))
            return True

        def advance():
            nonlocal processed
            processed += 1
            with self._content_lock:
                self._content_state.update(processed=processed, total=total)
            if idle_ctx is not None:
                idle_ctx.progress(processed, total)

        rules = Rules(extensions=extensions, extra_extensions=extensions)  # 본문 색인 확장자(예: txt)는 타임라인 종류에 없어도 색인한다
        lease = self._leases.current = self._write_lease()
        try:
            roots = [root for root in roots if self._check_root(root) != "blocked"]
            rust_paths, python_paths, stale_paths = [], [], []
            for root in roots:
                for folder, dirs, files in os.walk(root, followlinks=False):
                    if not proceed(): break
                    dirs[:] = [d for d in dirs if not rules.skip_dir(d) and not cancel_event.is_set()]
                    for name in files:
                        if cancel_event.is_set():
                            break
                        ext = Path(name).suffix.lower().lstrip(".")
                        if excluded_name(name):
                            stale_paths.append(os.path.join(folder, name))
                            continue
                        if ext not in extensions:
                            continue
                        path = os.path.join(folder, name)
                        if not self._path_in_active_root(path):
                            continue
                        if cancel_event.is_set(): break
                        with self._content_lock:
                            if self._content_pending_roots is not None:
                                self._content_pending_roots.discard(os.path.normcase(os.path.abspath(path)))
                        if ext in IMAGE_EXTENSIONS:
                            # 설계 의도: 디스크에 존재하는 이미지 파일은 pending 색인 큐에서 정상 제거하여
                            # 스캔 종료 후 불필요한 삭제 검사를 생략하고, 본문 텍스트 추출 대상이 아니므로
                            # index_file 호출을 건너뛰어 오류 및 처리 카운트를 증가시키지 않는다.
                            continue
                        if rules.skip_file(name):
                            stale_paths.append(path)
                            continue
                        if skip_cloud(path):
                            continue
                        if use_rust and self._settings.get("rust_content_index", True) and ext in {"txt", "md", "hwpx", "docx", "hwp"}:
                            rust_paths.append(path)
                        else:
                            python_paths.append(path)
                    if cancel_event.is_set():
                        break
                if cancel_event.is_set():
                    break
            relevel_paths = []
            # 목록을 훑는 동안 '공간 확보'된 파일이 있을 수 있어 읽기 직전에 다시 본다.
            rust_paths = [path for path in rust_paths if not skip_cloud(path)]
            if not cancel_event.is_set() and rust_paths:
                fallback, seen, indexed, errors = self._run_klib_index(rust_paths, cancel_event, seen, indexed, errors)
                python_paths.extend(fallback)
                # Rust는 본문·문단만 빠르게 쓰고, 위계(level·level_rank·표 칸)는 Python 규칙이 유일한 기준이다.
                # Rust가 쓴 문서는 위계 버전이 낮으므로 그 문서만 위계를 다시 매긴다(진행 수는 Rust 단계에서 이미 셈).
                failed = {os.path.normcase(os.path.abspath(str(path))) for path in fallback}
                relevel_paths = self.content_index.stale_hierarchy_paths(
                    [path for path in rust_paths if os.path.normcase(os.path.abspath(str(path))) not in failed])
            total = len(relevel_paths) + len(python_paths)
            with self._content_lock:
                self._content_state.update(total=total)
            if idle_ctx is not None:
                idle_ctx.progress(processed, total)
            with self.content_index.batch():
                for path in relevel_paths:
                    if not proceed(): break
                    result = self.content_index.relevel_file(path)
                    if result.get("mode") == "cloud":
                        skip_cloud(path)
                    else:
                        self._kfind_sync(path, result)
                    errors += bool(result["error"])
                    with self._content_lock:
                        self._content_state.update(errors=errors)
                    advance()
                batch_size = 250 if self._search_backend_mode() == "rust" else 1
                for offset in range(0, len(python_paths), batch_size):
                    batch_paths = []
                    for path in python_paths[offset:offset + batch_size]:
                        if not proceed(): break
                        batch_paths.append(path)
                    if not batch_paths: break
                    # 쉬는 시간을 기다리는 사이에 온라인 전용이 됐을 수 있다.
                    readable = [path for path in batch_paths if not skip_cloud(path)]
                    for _ in range(len(batch_paths) - len(readable)):
                        advance()
                    batch_paths = readable
                    if not batch_paths: continue
                    results = self.search_backend.index_files(batch_paths, batch_size=batch_size)
                    for path, result in zip(batch_paths, results):
                        self._kfind_sync(path, result)
                        seen += 1
                        indexed += bool(result["indexed"])
                        errors += bool(result["error"])
                        with self._content_lock:
                            self._content_state.update(seen=seen, indexed=indexed, errors=errors)
                        advance()
            # 취소가 끝나기 전에 건너뛴 파일을 지우지 않도록 색인 완료 후 정리한다.
            if not cancel_event.is_set():
                lease.hold(cancel_event)
                for path in stale_paths:
                    if cancel_event.is_set(): break
                    self.search_backend.remove_file(path)
                    self._kfind_sync(path, {"removed": True})
            # 연결이 끊긴 드라이브의 문서는 지워진 것으로 보지 않는다.
            available = [os.path.normcase(os.path.abspath(root)) + os.sep for root in roots if listable(root)]
            # '설정에서 빠짐'은 설정만 보고 판단한다. 지금 열리는지는 available 이 맡는다.
            active_roots = [os.path.normcase(os.path.abspath(root)) + os.sep for root in self._settings["roots"]]
            with self._content_lock:
                pending = tuple(self._content_pending_roots or ())
            for path in pending:
                if cancel_event.is_set():
                    break
                normalized = os.path.normcase(os.path.abspath(path))
                in_scan_roots = normalized.startswith(tuple(available))
                in_active_roots = normalized.startswith(tuple(active_roots))
                extension_allowed = Path(path).suffix.lower().lstrip(".") in self._settings["extensions"]
                if not in_scan_roots:
                    continue
                missing = in_active_roots and extension_allowed and not os.path.exists(path)
                # 확인하는 사이에 끊겼으면 '파일이 지워졌다'고 보지 않는다.
                if missing and not all(listable(root) for root in available if normalized.startswith(root)):
                    continue
                if not in_active_roots or not extension_allowed or missing:
                    self.search_backend.remove_file(path)
                    self._kfind_sync(path, {"removed": True})
            if not cancel_event.is_set():
                self._seed_kfind(cancel_event)
        except Exception as exc:
            logging.getLogger(__name__).exception("몽땅검색 본문 색인 실패")
            with self._content_lock:
                self._content_state.update(phase="failed", failure_reason=f"{type(exc).__name__}: {exc}")
        finally:
            try:
                lease.release()
                self._leases.current = None
            except Exception:
                logging.getLogger(__name__).warning("색인 쓰기 차례를 놓지 못했습니다.", exc_info=True)
            if idle_ctx is not None:
                idle_ctx.leave_background()  # 우선순위는 스레드 단위라 이 스레드에서 푼다
            self._finish_content_index(cancel_event)

    def _start_content_index(self):
        with self._content_lock:
            if self._closing:
                return self._error("TM_INDEX_FAILED", "색인 작업을 시작하지 못했습니다.")
            if self._content_state["running"] or (self._content_thread and self._content_thread.is_alive()):
                # 쉬는 시간 자동 색인이 돌던 중에 사용자가 직접 시작하면 기다리지 않고 바로 끝까지 돌린다.
                if self._content_idle_ctx is not None:
                    self._content_idle_ctx.promote()
                    self._content_state.update(trigger="manual", yielded=False)
                return self.content_status()
            self._content_pending_roots = set(self.content_index.indexed_paths(roots=self._usable_roots()))
            cancel_event = threading.Event()
            self._content_cancel = cancel_event
            self._content_state = self._new_content_state(
                running=True, phase="reindexing" if self._content_pending_roots else "indexing", trigger="manual")
            self._content_thread = threading.Thread(target=self._content_index_worker,
                args=(list(self._settings["roots"]), frozenset(self._settings["extensions"]), cancel_event),
                name="timemachine-content-index", daemon=True)
            try:
                self._content_thread.start()
            except Exception as exc:
                self._content_state.update(running=False, finished_at=time.time(), phase="failed",
                                           failure_reason=f"{type(exc).__name__}: {exc}")
                return {**self.content_status(), **self._error("TM_INDEX_FAILED", f"색인 작업을 시작하지 못했습니다: {exc}")}
            return self.content_status()

    # kfind `stale`의 u32::MAX 는 '파이썬 위계 문서는 낡지 않음'이라는 뜻이라 쓰면 앱 문서가 빠진다.
    _KFIND_EVERY_DOCUMENT = 0xfffffffe
    # `remove` 요청 하나에 담을 열쇠 크기(요청 한도 64KB의 여유분).
    _KFIND_REMOVE_BYTES = 32 * 1024

    def _clear_kfind_documents(self):
        """검색 서비스(kfind)에 담긴 앱 문서('tm')를 모두 지운다. 서비스에 닿지 않으면 (0, 이유)를 돌려준다."""
        removed, previous = 0, None
        try:
            while True:
                page = self.kfind.stale("tm", self._KFIND_EVERY_DOCUMENT, limit=1000)
                keys = page.get("doc_keys", [])
                if not keys:
                    return removed, None
                if keys == previous:  # 지워지지 않으면 끝없이 돌지 않는다.
                    raise KfindError("kfind_remove_stalled")
                previous = keys
                batch, size = [], 0
                for key in keys:
                    length = len(json.dumps(key, ensure_ascii=False).encode("utf-8")) + 1
                    if batch and size + length > self._KFIND_REMOVE_BYTES:
                        self.kfind.remove(batch)
                        removed += len(batch)
                        batch, size = [], 0
                    batch.append(key)
                    size += length
                self.kfind.remove(batch)
                removed += len(batch)
        except Exception as exc:  # 서비스가 꺼져 있어도 앱 색인 초기화는 진행한다.
            logging.getLogger(__name__).warning("검색 서비스 색인 지우기 실패: %s", exc)
            return removed, f"{type(exc).__name__}"

    def reset_content_index(self):
        """색인 초기화: 진행 중이면 먼저 멈추고, 저장된 본문 색인·검색 서비스 색인을 비운 뒤 처음부터 다시 만든다.

        원본 문서는 건드리지 않는다(지우는 것은 색인 데이터뿐).
        """
        if self._closing:
            return self._error("TM_INDEX_FAILED", "색인 작업을 시작하지 못했습니다.")
        if not self._settings.get("roots"):
            return self._error("INVALID_INPUT", "조사할 폴더를 먼저 등록해 주세요.")
        self.cancel_content_index(wait=True, timeout=10.0)
        with self._content_lock:
            if self._content_state["running"] or (self._content_thread and self._content_thread.is_alive()):
                return self._error("TM_INDEX_BUSY", "진행 중인 색인을 멈추지 못했습니다. 잠시 뒤 다시 시도해 주세요.")
        with self._write_lease():
            self.content_index.clear()
            removed, kfind_error = self._clear_kfind_documents()
        with self._content_lock:
            self._kfind_synced = False
            self._kfind_recovery_requested = False
        status = self._start_content_index()
        return {**status, "reset": True, "kfind_removed": removed,
                **({"kfind_note": "검색 서비스에 닿지 않아 앱 색인만 초기화했습니다."} if kfind_error else {})}

    def cancel_content_index(self, *, wait=False, timeout=2.0):
        with self._content_lock:
            cancel_event = self._content_cancel
            worker = self._content_thread
            if not self._content_state["running"]:
                return self.content_status()
            self.search_backend.cancel(cancel_event)
            self._content_state["phase"] = "cancel_requested"
            process = self._content_process
        if process and process.poll() is None:
            process.terminate()
        if wait and worker and worker is not threading.current_thread():
            worker.join(timeout=max(0.0, timeout))
            if worker.is_alive():
                with self._content_lock:
                    return {**self.content_status(), "ok": False, "code": "TM_CANCEL_TIMEOUT",
                            "message": "색인 작업 취소 대기 시간이 초과되었습니다."}
        with self._content_lock:
            return self.content_status()

    def _load_settings(self):
        try:
            text = self.settings_path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return self._defaults()
        except (OSError, UnicodeError):
            self._settings_unread = True
            logging.getLogger(__name__).warning("몽땅검색 설정을 읽지 못했습니다.", exc_info=True)
            return self._defaults()
        return self._parse_settings(text)[0]

    @classmethod
    def read_settings_file(cls, path):
        """실시간 색인 상주 작업용: 온전히 읽힌 설정만 준다. 없거나 읽지 못하거나 일부가 잘못되면 None."""
        try:
            settings, intact = cls._parse_settings(Path(path).read_text(encoding="utf-8"))
        except (OSError, UnicodeError):
            return None
        return settings if intact else None

    @classmethod
    def _parse_settings(cls, text):
        """(설정, 온전한가). 값마다 따로 읽어 하나가 잘못돼도 나머지를 잃지 않는다. 조사 폴더가 열리는지는 보지 않는다."""
        defaults = cls._defaults()
        try:
            data = json.loads(text)
        except ValueError:
            return defaults, False
        if not isinstance(data, dict):
            return defaults, False
        bad = []

        def value(key, valid, fallback, *, required=False):
            if key in data and valid(data[key]):
                return data[key]
            if required or key in data:
                bad.append(key)
            return fallback

        raw = value("roots", lambda v: isinstance(v, list), None, required=True)
        roots, seen = [], set()
        for item in raw or []:
            try:
                path = cls._normalize_root(item)
            except ValueError:
                bad.append("roots")
                continue
            if cls._root_key(path) not in seen:
                seen.add(cls._root_key(path))
                roots.append(path)
        if len(roots) > 20:
            bad.append("roots")
            del roots[20:]
        enabled = value("enabled", lambda v: type(v) is bool, False, required=True)
        if raw is None:  # 폴더 목록을 알 수 없으면 기본 폴더를 보이되 스스로 색인하지는 않는다.
            roots, enabled = defaults["roots"], False
        mode = value("time_mode", lambda v: v in ("max", "mtime"), defaults["time_mode"], required=True)
        listed = value("extensions", lambda v: isinstance(v, list), list(DEFAULT_EXTENSIONS))
        known = [v for v in listed if isinstance(v, str) and v.lower().lstrip(".") in SUPPORTED_EXTENSIONS]
        if not known or len(known) != len(listed):
            bad.append("extensions")
        extensions = cls._validate_extensions(known or list(DEFAULT_EXTENSIONS))
        engine = value("search_engine", lambda v: v in ("legacy", "kfind", "shadow"), "kfind")
        rust_content_index = value("rust_content_index", lambda v: type(v) is bool, True)
        stored_extra = value("extra_name_folders", lambda v: isinstance(v, list), [])
        extra = cls._stored_extra_folders(stored_extra)
        if len(extra) != len(stored_extra):
            bad.append("extra_name_folders")
        realtime = value("realtime_index", lambda v: type(v) is bool, False)
        # SEARCH2A: 본문·위계 초성 검색은 기본 켬. 끈 경우에만 저장한다(키가 없으면 켬).
        body_initials = value("body_initials", lambda v: type(v) is bool, True)
        # SEARCHDEC2(사용자 승인 2026-12-05): 통합 보기는 사용자가 칩에서 직접 고른 값(표시 unified_view_user_set)만
        # 존중한다. 예전 판은 설정을 저장할 때마다 unified_view(대개 false)를 자동으로 함께 썼으므로 표시가 없는
        # 값은 고른 것이 아니라고 보고 새 기본(켬)으로 읽는다. 파일은 읽을 때 해석만 하고 고치지 않는다.
        unified_chosen = data.get("unified_view_user_set") is True and type(data.get("unified_view")) is bool
        settings = {**({"extra_name_folders": extra} if extra else {}),
                    **({"realtime_index": True} if realtime else {}),
                    **({"body_initials": False} if not body_initials else {}),
                    **({"unified_view_user_set": True} if unified_chosen else {}),
                    "roots": roots, "time_mode": mode, "enabled": enabled, "extensions": extensions,
                    "search_engine": engine, "rust_content_index": rust_content_index,
                    "unified_view": data["unified_view"] if unified_chosen
                    else defaults["unified_view"], **cls._idle_values(data, defaults)}
        return settings, not bad

    @staticmethod
    def _normalize_root(raw):
        """조사 폴더 경로의 모양만 확인한다(디스크를 건드리지 않음)."""
        if not isinstance(raw, str) or not os.path.isabs(raw):
            raise ValueError("조사 폴더는 절대 경로로 지정해 주세요.")
        path = os.path.abspath(raw)
        if any(part.casefold() == "$recycle.bin" for part in Path(path).parts):
            raise ValueError("Windows 휴지통($Recycle.Bin)은 몽땅검색 조사 폴더로 선택할 수 없습니다.")
        return path

    @staticmethod
    def _root_state(path):
        """ok | offline(열 수 없음) | blocked(링크·정션·폴더 아님). 설정에 새로 넣을 때와 같은 기준이다."""
        try:
            info = os.lstat(path)
        except OSError:
            return "offline"
        attributes = getattr(info, "st_file_attributes", 0)
        if (not stat.S_ISDIR(info.st_mode) or os.path.islink(path) or
                attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)):
            return "blocked"
        return "ok"

    def _check_root(self, root):
        """지금 상태를 보고 기억한다. 연결이 끊긴 공유에서는 오래 걸릴 수 있다."""
        state = self._root_state(root)
        key = self._root_key(root)
        # 한 번 막은 폴더는 보통 폴더로 확인되기 전에는 풀지 않는다(끊겼다고 풀리면 안 된다).
        if not (state == "offline" and self._root_states.get(key) == "blocked"):
            self._root_states[key] = state
        return self._root_states[key]

    def _probe_roots(self):
        """모든 조사 폴더를 뒤에서 확인하고 ROOT_PROBE_SECONDS 까지만 기다린다. 응답이 없으면 offline.

        앞선 확인이 아직 막혀 있는 폴더는 다시 기다리지 않는다(상태 조회가 매번 늦어지지 않게)."""
        started = []
        for root in self._settings["roots"]:
            key = self._root_key(root)
            worker = self._root_probes.get(key)
            if worker is None or not worker.is_alive():
                worker = threading.Thread(target=self._check_root, args=(root,),
                                          name="timemachine-root-probe", daemon=True)
                self._root_probes[key] = worker
                worker.start()
                started.append((key, worker))
        deadline = time.monotonic() + ROOT_PROBE_SECONDS
        for key, worker in started:
            worker.join(max(0.0, deadline - time.monotonic()))
            if worker.is_alive() and self._root_states.get(key) != "blocked":
                self._root_states[key] = "offline"

    def _offline_status(self):
        offline = [root for root in self._settings["roots"]
                   if self._root_states.get(self._root_key(root), "ok") != "ok"]
        return {"offline_roots": offline} if offline else {}

    def _usable_roots(self):
        """검색·열기·색인에 쓰는 조사 폴더. 연결이 끊긴 폴더는 남는다(기존 색인을 계속 보인다)."""
        configured = self._settings["roots"]
        if "blocked" not in self._root_states.values():
            return configured
        usable = [root for root in configured if self._root_states.get(self._root_key(root)) != "blocked"]
        if configured and not usable:
            # 빈 목록은 색인 조회에서 '전체'를 뜻하므로, 아무것도 들지 않는 경로 하나를 준다.
            return [os.path.abspath(self.settings_root / ".no-usable-root")]
        return usable

    @staticmethod
    def _root_key(path):
        return os.path.normcase(os.path.normpath(os.path.abspath(path))).casefold()

    def _parts_under_root(self, path):
        """조사 폴더 아래의 폴더 이름만 돌려준다. 조사 폴더 자체의 상위(예: AppData, Temp)는 제외 규칙에 넣지 않는다."""
        file_path = os.path.normcase(os.path.normpath(os.path.abspath(path)))
        for root in self._settings["roots"]:
            root_path = os.path.normcase(os.path.normpath(os.path.abspath(root)))
            try:
                if path_is_within(file_path, root_path):
                    return Path(os.path.relpath(file_path, root_path)).parts[:-1]
            except ValueError:
                continue
        return Path(path).parts[:-1]

    def _path_in_active_root(self, path, stored_root=None):
        if not isinstance(path, str) or not os.path.isabs(path):
            return False
        normalized_stored_root = self._root_key(stored_root) if isinstance(stored_root, str) else None
        for root in self._usable_roots():
            if normalized_stored_root is not None and self._root_key(root) != normalized_stored_root:
                continue
            try:
                root_path = os.path.normcase(os.path.normpath(os.path.abspath(root))).casefold()
                file_path = os.path.normcase(os.path.normpath(os.path.abspath(path)))
                file_path = file_path.casefold()
                if path_is_within(file_path, root_path):
                    return True
            except (OSError, ValueError):
                continue
        return False

    def _roots_containing(self, path):
        if not isinstance(path, str) or not os.path.isabs(path):
            return []
        return [root for root in self._settings["roots"] if path_is_within(path, root)]

    def _recheck_roots_of(self, path):
        """파일을 만지기 직전: 그 파일이 든 조사 폴더가 그새 링크·정션으로 바뀌지 않았는지 다시 본다."""
        for root in self._roots_containing(path):
            self._check_root(root)

    def _offline_root_of(self, path):
        """파일이 안 보이는 까닭이 조사 폴더를 열 수 없어서인가(그러면 색인 항목을 숨기지 않는다)."""
        roots = self._roots_containing(path)
        return bool(roots) and not any(listable(root) for root in roots)

    @staticmethod
    def _real_path_under_root(path, root):
        try:
            path, root = (os.path.normcase(value).casefold() for value in (path, root))
            return path_is_within(path, root)
        except (OSError, ValueError):
            return False

    @staticmethod
    def _validate_roots(roots, known=()):
        if not isinstance(roots, list) or len(roots) > 20:
            raise ValueError("조사 폴더는 최대 20개까지 지정할 수 있습니다.")
        result, seen = [], set()
        for raw in roots:
            path = TimemachineService._normalize_root(raw)
            # 이미 설정에 있는 폴더는 지금 열 수 없어도 그대로 둔다. 새로 넣는 폴더만 확인한다.
            if TimemachineService._root_key(path) not in known:
                state = TimemachineService._root_state(path)
                if state == "offline":
                    raise ValueError("존재하는 폴더를 선택해 주세요.")
                if state == "blocked":
                    raise ValueError("심볼릭 링크나 정션이 아닌 폴더를 선택해 주세요.")
            key = TimemachineService._root_key(path)
            if key not in seen:
                result.append(path)
                seen.add(key)
        return result

    @staticmethod
    def _stored_extra_folders(values):
        result, seen = [], set()
        for raw in values if isinstance(values, list) else []:
            try:
                path = extra_name_folders.normalize_folder(raw)
            except ValueError:
                continue
            key = extra_name_folders.folder_key(path)
            if key not in seen and len(result) < extra_name_folders.MAX_FOLDERS:
                seen.add(key)
                result.append(path)
        return result

    def _validate_extra_folders(self, values):
        """설정 저장: 새로 넣는 폴더만 열리는지 확인한다(이미 있는 폴더는 연결이 끊겨 있어도 둔다)."""
        if not isinstance(values, list) or len(values) > extra_name_folders.MAX_FOLDERS:
            raise ValueError(f"추가 폴더는 최대 {extra_name_folders.MAX_FOLDERS}개까지 지정할 수 있습니다.")
        known = {extra_name_folders.folder_key(p) for p in self._settings.get("extra_name_folders", [])}
        result, seen = [], set()
        for raw in values:
            path = extra_name_folders.normalize_folder(raw)
            key = extra_name_folders.folder_key(path)
            if key in seen:
                continue
            if key not in known:
                extra_name_folders.check_folder(path)
            seen.add(key)
            result.append(path)
        return result

    def _configure_extra_folders(self):
        # 꺼진 몽땅검색은 네트워크·이동식 드라이브를 훑지 않는다.
        self.extra_folders.configure(
            self._settings.get("extra_name_folders", []) if self._settings.get("enabled") else [])

    def _extra_status(self):
        return {"extra_folders": self.extra_folders.status()} if self._settings.get("extra_name_folders") else {}

    @staticmethod
    def _validate_extensions(values):
        allowed = set(SUPPORTED_EXTENSIONS)
        if not isinstance(values, list) or not values or any(not isinstance(v, str) for v in values):
            raise ValueError("적용 확장자를 확인해 주세요.")
        result = []
        for value in values:
            ext = value.lower().lstrip(".")
            if ext not in allowed:
                raise ValueError("지원하지 않는 확장자입니다.")
            if ext not in result:
                result.append(ext)
        return result

    def _preserve_damaged_settings(self):
        """덮어쓰기 전에, 온전히 읽지 못하는 설정 파일은 사본으로 남긴다. 남기지 못하면 저장하지 않는다."""
        if not self.settings_path.exists():
            return
        if not self._settings_unread:
            try:
                if self._parse_settings(self.settings_path.read_text(encoding="utf-8"))[1]:
                    return
            except UnicodeError:
                pass
        prefix = f"{self.settings_path.name}.broken-{time.strftime('%Y%m%d-%H%M%S')}-"
        fd, copy = tempfile.mkstemp(prefix=prefix, dir=self.settings_root)
        try:
            with os.fdopen(fd, "wb") as target, self.settings_path.open("rb") as source:
                shutil.copyfileobj(source, target)
        except BaseException:
            os.unlink(copy)
            raise
        self._settings_unread = False
        logging.getLogger(__name__).warning("읽지 못한 몽땅검색 설정을 %s 로 남겼습니다.", Path(copy).name)

    def _save_settings(self, settings):
        self.settings_root.mkdir(parents=True, exist_ok=True)
        self._preserve_damaged_settings()
        fd, temporary = tempfile.mkstemp(prefix="timemachine-", suffix=".tmp", dir=self.settings_root)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
                json.dump(settings, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.settings_path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    @staticmethod
    def _error(code, message):
        return {"ok": False, "code": code, "message": message}

    def _require_developer_mode(self):
        enabled = bool(self.developer_mode()) if callable(self.developer_mode) else False
        if not enabled:
            return self._error("DEVELOPER_MODE_REQUIRED", "본문검색은 개발자 모드에서만 사용할 수 있습니다.")
        return None

    def _agent_running(self):
        return bool(self.agent.running())

    def _filter_args(self, payload, *, range_required=False):
        kinds = payload.get("kinds")
        roots = payload.get("roots")
        if roots is None:
            roots = self._settings["roots"]
        query = payload.get("query", "")
        if kinds is not None and (not isinstance(kinds, list) or any(k not in KINDS for k in kinds)):
            raise ValueError("종류 필터를 확인해 주세요.")
        if roots is not None and (not isinstance(roots, list) or any(
                not isinstance(root, str) or self._root_key(root) not in
                {self._root_key(item) for item in self._settings["roots"]} for root in roots)):
            raise ValueError("현재 조사 폴더 안에서 선택해 주세요.")
        if not isinstance(query, str) or len(query) > 200:
            raise ValueError("이름 검색은 200자 이하로 입력해 주세요.")
        roots = [root for root in roots if self._root_states.get(self._root_key(root)) != "blocked"]
        filters = {"kinds": kinds, "roots": roots, "query": query or None}
        if not range_required:
            return filters
        start, end = payload.get("start"), payload.get("end")
        if (isinstance(start, bool) or isinstance(end, bool) or
                not isinstance(start, (int, float)) or not isinstance(end, (int, float)) or
                not math.isfinite(start) or not math.isfinite(end) or start >= end):
            raise ValueError("조회 기간을 확인해 주세요.")
        return start, end, filters

    def _status(self):
        self._probe_roots()
        with self._scan_lock:
            scan = dict(self._scan_state, errors=list(self._scan_state["errors"]))
        return {"ok": True, **self._settings, "stats": self.store.stats(),
                "agent_running": self._agent_running(), "watch": self._watch_mode(), "scan": scan,
                "realtime": self._realtime_status(),
                **self._offline_status(), **self._extra_status()}

    def _realtime_status(self):
        return self.realtime.status(bool(self._settings.get("realtime_index")))

    def _watch_mode(self):
        """화면 표시용: 에이전트가 실제로 조사 폴더를 맡았을 때만 'agent'(켜져만 있으면 안 됨)."""
        roots = self._settings["roots"]
        if not self._settings["enabled"] or not roots or not self._agent_running():
            return "app"
        status = self.agent.status_file()
        return "agent" if status and status.get("timeline_roots") == len(roots) else "app"

    @classmethod
    def _same_roots(cls, left, right):
        return (isinstance(left, list) and isinstance(right, list) and
                sorted(cls._root_key(str(item)) for item in left) ==
                sorted(cls._root_key(str(item)) for item in right))

    @staticmethod
    def _agent_settings(settings):
        # 꺼진 몽땅검색의 폴더를 에이전트가 계속 감시하면 안 되므로 빈 목록을 보낸다.
        return {"timeline_roots": settings["roots"] if settings["enabled"] else [],
                "timeline_mtime_only": settings["time_mode"] == "mtime"}

    def _sync_agent(self, *, force=False):
        """에이전트에 조사 폴더를 맡긴다. 맡았으면 True, 아니면 앱이 색인해야 하므로 False.

        에이전트를 몽땅검색보다 나중에 켜면 에이전트 설정에 폴더가 없으므로, 보내기 전에 비교한다.
        """
        wanted = self._agent_settings(self._settings)
        try:
            if not self._agent_running():
                return False
            if not force:
                current = self.agent.request("settings_get")
                current = current.get("settings") if isinstance(current, dict) else None
                if (isinstance(current, dict) and
                        self._same_roots(current.get("timeline_roots"), wanted["timeline_roots"]) and
                        current.get("timeline_mtime_only") == wanted["timeline_mtime_only"]):
                    return True
            reply = self.agent.request("settings_set", settings=wanted)
            applied = reply.get("settings") if isinstance(reply, dict) else None
            # 에이전트가 거른 폴더(네트워크 경로 등)가 있으면 앱이 색인한다.
            return (isinstance(applied, dict) and
                    self._same_roots(applied.get("timeline_roots"), wanted["timeline_roots"]))
        except Exception:
            logging.getLogger(__name__).debug("KAgent 설정 알림을 전달하지 못했습니다.", exc_info=True)
            return False

    def _scan_worker(self, roots, mode):
        requested = roots
        def progress(result):
            with self._scan_lock:
                self._scan_state.update(seen=result.seen, written=result.written,
                                        removed=result.removed,
                                        errors=[str(item[1]) for item in result.errors])
        try:
            roots = [root for root in requested if self._root_states.get(self._root_key(root)) != "blocked"]
            result = self.scanner(self.store, roots, Rules(time_mode=mode, extensions=self._settings["extensions"]), progress=progress)
            with self._settings_lock:
                current = list(self._settings["roots"])
            retained = {self._root_key(root) for root in current}
            for root in requested:
                if self._root_key(root) not in retained:
                    self.store.drop_root(root)
            with self._scan_lock:
                self._scan_state.update(seen=result.seen, written=result.written,
                                        removed=result.removed,
                                        errors=[str(item[1]) for item in result.errors])
            self._schedule_content_refresh()
        except Exception as exc:
            logging.getLogger(__name__).exception("몽땅검색 색인 갱신 실패")
            with self._scan_lock:
                self._scan_state["errors"] = [type(exc).__name__]
        finally:
            with self._scan_lock:
                self._scan_state.update(running=False, finished_at=time.time())
                again, self._rescan = self._rescan, False
            if again:
                self._start_scan()

    def _start_scan(self, *, agent_ready=None, restart=False):
        if not self._settings["enabled"]:
            return self._error("TM_DISABLED", "몽땅검색을 켠 뒤 다시 훑어 주세요.")
        if agent_ready is None:
            agent_ready = self._sync_agent()
        # 링크로 바뀐 폴더는 훑기 전에 걸러야 한다(훑기 스레드는 여기서 본 상태를 쓴다).
        self._probe_roots()
        with self._scan_lock:
            if self._closing:
                return self._error("TM_SCAN_FAILED", "색인 작업을 시작하지 못했습니다.")
            if self._scan_state["running"]:
                # 진행 중인 훑기는 예전 폴더 목록이므로 설정이 바뀌었으면 끝난 뒤 한 번 더 훑는다.
                self._rescan = self._rescan or restart
                return {"ok": True, "by": "app", "running": True}
            if agent_ready:
                return {"ok": True, "by": "agent"}
            self._scan_state.update(running=True, seen=0, written=0, removed=0,
                                    errors=[], started_at=time.time(), finished_at=None)
            roots, mode = list(self._settings["roots"]), self._settings["time_mode"]
            worker = threading.Thread(target=self._scan_worker, args=(roots, mode),
                                      name="timemachine-scan", daemon=True)
            self._scan_thread = worker
            try:
                worker.start()
            except Exception as exc:
                self._scan_state.update(running=False, finished_at=time.time(),
                                        errors=[type(exc).__name__])
                return self._error("TM_SCAN_FAILED", "색인 작업을 시작하지 못했습니다.")
        return {"ok": True, "by": "app", "running": True}

    def _refresh_content_index_async(self, idle_ctx=None, *, allow_empty=False):
        """변경분 자동 재색인을 시작한다. 시작했으면 True. idle_ctx가 있으면 쉬는 시간 모드(양보·낮은 우선순위)."""
        with self._content_lock:
            if self._closing:
                return False
            if self._content_state["running"] or (self._content_thread and self._content_thread.is_alive()):
                return False
            # 본문 색인을 쓴 적이 없으면(색인이 비어 있으면) allow_empty가 아닐 때는 자동으로 시작하지 않는다.
            pending = set(self.content_index.indexed_paths(roots=self._usable_roots()))
            if not pending and not allow_empty:
                return False
            self._content_pending_roots = pending
            cancel_event = threading.Event()
            self._content_cancel = cancel_event
            self._content_state = self._new_content_state(running=True, phase="reindexing" if pending else "indexing",
                                                          trigger="idle" if idle_ctx is not None else "auto")
            self._content_idle_ctx = idle_ctx
            self._content_thread = threading.Thread(target=self._content_index_worker,
                args=(list(self._settings["roots"]), frozenset(self._settings["extensions"]), cancel_event, False),
                kwargs={"idle_ctx": idle_ctx}, name="timemachine-content-index", daemon=True)
            try:
                self._content_thread.start()
            except Exception as exc:
                self._content_state.update(running=False, finished_at=time.time(), phase="failed",
                                           failure_reason=f"{type(exc).__name__}: {exc}")
                self._content_idle_ctx = None
                logging.getLogger(__name__).exception("몽땅검색 본문 자동 색인 시작 실패")
                return False
            return True

    # 본문검색과 위계검색은 일반 모드에서도 허용한다.
    DEVELOPER_ONLY_ACTIONS = frozenset()

    RELATED_QUERY_SORTS = frozenset({"hierarchy_relevance", "mentions", "relevance"})

    def _search_rows(self, query, *, hierarchy=False, limit=100, offset=0, sort="hierarchy_relevance", start=None, end=None):
        parsed = self.content_index.parse_query(query)
        if not parsed["terms"] and not parsed["phrases"]:
            raise ValueError("본문 검색어를 입력해 주세요.")
        if type(limit) is not int or not 1 <= limit <= 500 or type(offset) is not int or offset < 0:
            raise ValueError("결과 개수와 시작 위치를 확인해 주세요.")
        backend_mode = self._search_backend_mode()
        def legacy():
            if not self._settings["roots"]:
                return []
            if hierarchy:
                return self.search_backend.search(query, roots=self._usable_roots(), hierarchy=True,
                    limit=limit, sort=sort, start=start, end=end)
            return self.search_backend.search(query, roots=self._usable_roots(), hierarchy=False,
                limit=limit, offset=offset, sort=sort, start=start, end=end)
        def kfind_day(timestamp, *, end_boundary=False):
            if timestamp is None: return None
            from datetime import datetime, timedelta
            value = datetime.fromtimestamp(timestamp)
            if end_boundary and value.hour == value.minute == value.second == value.microsecond == 0:
                value -= timedelta(days=1)
            return int(value.strftime("%Y%m%d"))
        requested = self._search_engine()
        if backend_mode != "sqlite" or requested == "legacy":
            with self._content_lock:
                reason = "configured_legacy" if requested == "legacy" else f"search_backend_mode_{backend_mode}"
                self._engine_state.update(engine="legacy", engine_reason=reason)
            return legacy()
        if not self._settings["roots"]:
            return []
        try:
            if parsed["near"] is not None:
                raise KfindError("legacy_near_filter")
            status = self.kfind.status()
            with self._content_lock:
                self._follow_realtime_generation(status["generation"])
                ready = self._kfind_synced and status["generation"] == self._kfind_generation
                if not ready:
                    self._kfind_synced = False
            if not ready:
                self._start_kfind_seeding()
                raise KfindError("kfind_seeding")
            # tm은 공유 서비스 범위. 조사 폴더는 앱 설정마다 달라 전체 순위 뒤 현재 폴더로 거른다.
            filters = {key: parsed[key] for key in ("ext", "path", "after", "before", "exclude", "phrases")}
            # SEARCH2A: 초성 검색은 서비스 기본(켬). 사용자가 끈 경우에만 보낸다(옛 서비스는 모르는 거르개를 거절한다).
            if self._settings.get("body_initials", True) is False:
                filters["no_initials"] = True
            if start is not None: filters["start_date"] = kfind_day(start)
            if end is not None: filters["end_date"] = kfind_day(end, end_boundary=True)
            if not hierarchy:
                extensions = set(filters["ext"])
                for group in ({"hwp", "hwpx"}, {"doc", "docx"}, {"xls", "xlsx"}, {"ppt", "pptx"}):
                    if extensions & group:
                        extensions.update(group)
                filters["ext"] = sorted(extensions)
            response = self.kfind.query(" ".join(parsed["terms"]), "tm", top=0, refs=3,
                filters=filters,
                request_id=next(self._kfind_ids))
            with self._content_lock:
                if response["generation"] != status["generation"] or not self._kfind_synced:
                    self._kfind_synced = False
                    raise KfindError("kfind_generation_changed")
            response = dict(response, hits=[hit for hit in response["hits"]
                if isinstance(hit.get("path"), str) and self._path_in_active_root(hit["path"])])
            if sort == "mentions":
                response["hits"].sort(key=lambda hit: -hit["count"])
            response["hits"] = response["hits"][offset:offset + limit]
            converter = to_hierarchy_rows if hierarchy else to_keyword_rows
            rows = converter(response, self.content_index, **({} if hierarchy else {"offset": offset}))
            with self._content_lock:
                self._kfind_generation = response["generation"]
                self._engine_state.update(engine="kfind", engine_reason=None, corpus="synced")
            if requested == "shadow":
                old = legacy()
                self._record_search_shadow(query, old, rows)
                with self._content_lock:
                    self._engine_state.update(engine="legacy", engine_reason="shadow")
                return old
            return rows
        except Exception as exc:
            with self._content_lock:
                self._engine_state.update(engine="legacy", engine_reason=str(exc))
            return legacy()

    def _record_search_shadow(self, query, old, new):
        """비교의 원문은 남기지 않는다. APP1-J의 정밀 E1~E8 판정은 별도 도구가 맡는다."""
        directory = self.settings_root / "logs"
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / "search-shadow.jsonl"
        entry = {"query_hash": hashlib.sha256(query.encode("utf-8")).hexdigest(),
                 "legacy_count": len(old), "kfind_count": len(new),
                 "same_paths": [r["path"] for r in old] == [r["path"] for r in new]}
        with self._content_lock:
            if target.exists() and target.stat().st_size >= 1024 * 1024:
                target.replace(target.with_suffix(".jsonl.1"))
            with target.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(entry) + "\n")

    def _related_query_search(self, query, payload):
        """검색어만으로 하는 위계검색. 결과 형태는 본문검색(content_search)과 같다(path·file_name 포함)."""
        limit = payload.get("limit", 100)
        if type(limit) is not int or not 1 <= limit <= 200:
            raise ValueError("결과 개수를 확인해 주세요.")
        sort = payload.get("sort", "hierarchy_relevance")
        if sort not in self.RELATED_QUERY_SORTS:
            raise ValueError("정렬 방식을 확인해 주세요.")
        if not self._settings["roots"]:
            # search()는 roots가 비면 전체 색인을 찾으므로, 조사 폴더가 없으면 아무것도 돌려주지 않는다.
            return {"ok": True, "mode": "query", "items": []}
        rows = self._search_rows(query, hierarchy=True, limit=limit, sort=sort, start=payload.get("start"), end=payload.get("end"))
        for row in rows:
            row["file_name"] = row["name"]
        return {"ok": True, "mode": "query", "items": rows, **self._engine_status(), **self._content_hint(query, rows)}

    def _content_hint(self, query, rows):
        """본문·위계 결과 위 안내(SEARCHQ2). 색인 서비스가 조사를 뗀 줄기로 찾았으면 그 줄기를 알린다.

        서비스는 결과·개수 모두 같은 해석(조사를 뗀 질의)으로 내고, 결과 줄의 ``match_counts`` 열쇠가 그 낱말이다.
        """
        if not rows or rows[0].get("engine") != "kfind":
            return {}
        hint = korean_query.content_hint(self.content_index.parse_query(query)["terms"],
                                         list(rows[0].get("match_counts") or ()))
        return {"search_hint": hint} if hint else {}

    def _file_search(self, payload):
        """이름 찾기: 본문 색인 목록에 kfind 파일명 색인(아직 본문 색인 전인 새 파일)과 추가 폴더를 보탠다."""
        query, limit = payload.get("query"), payload.get("limit", 500)
        start, end, kinds = payload.get("start"), payload.get("end"), payload.get("kinds")
        if type(limit) is not int or limit < 1:
            raise ValueError("결과 개수를 확인해 주세요.")
        if kinds is not None and (not isinstance(kinds, list) or any(k not in KINDS for k in kinds)):
            raise ValueError("종류 필터를 확인해 주세요.")
        parsed = name_query.parse(query)
        if parsed.error:      # 0건이 아니라 안내(query_notice)를 보인다.
            return [], "skipped", None
        items, state = self._file_search_once(parsed, limit, start, end, kinds)
        used = parsed
        # 조사 대체 검색(SEARCHQ2): 모든 출처를 합쳐 0건일 때만 조사를 뗀 질의로 다시 찾는다(퀵몽땅검색과 같다).
        relaxed = None if items else name_query.relaxed(parsed)
        if relaxed is not None:
            again, again_state = self._file_search_once(relaxed, limit, start, end, kinds)
            if again:
                items, state, used = again, again_state, relaxed
        hint = korean_query.search_hint(parsed, used, [item["name"] for item in items if item.get("name")])
        return items, state, hint

    def _file_search_once(self, query, limit, start, end, kinds):
        roots = self._usable_roots()
        items = self.content_index.search_files(query, roots=roots, limit=limit, start=start, end=end,
                                                kinds=kinds)
        names_query = getattr(self.kfind, "names_query", None)
        if names_query is None or self._search_engine() == "legacy":
            return self._with_extra_folders(query, items, kinds, start, end, limit), "skipped"

        def ask(text, timeout):
            return names_query(text, request_id=next(self._kfind_ids), limit=file_name_index.CANDIDATES,
                               timeout=timeout)

        extra, state = file_name_index.search(
            ask, query, roots=roots, extensions=self._settings["extensions"], kinds=kinds,
            start=start, end=end, seen_paths=[item["path"] for item in items])
        merged = file_name_index.merge(items, extra, limit)
        return self._with_extra_folders(query, merged, kinds, start, end, limit), state

    @staticmethod
    def _name_query_notice(query, names_index):
        """'이름 찾기' 결과에 덧붙일 문법 안내. 없으면 None."""
        parsed = name_query.parse(query)
        if parsed.error:
            return parsed.error
        if names_index == "outdated":
            return name_query.OUTDATED_SERVICE
        return name_query.VALUE_GUIDE if parsed.size or parsed.modified else None

    def _with_extra_folders(self, query, items, kinds, start, end, limit):
        """추가 폴더의 메모리 목록을 보탠다. 디스크를 건드리지 않아 끊긴 공유 때문에 멈추지 않는다."""
        if not self._settings.get("extra_name_folders") or not self._settings.get("enabled"):
            return items
        parsed = name_query.parse(query)
        rows, _ = self.extra_folders.search(
            parsed.words, query=parsed, extensions=self._settings["extensions"], kinds=kinds, start=start, end=end,
            seen_paths=[item["path"] for item in items if item.get("path")], limit=limit)
        return file_name_index.merge(items, rows, limit)

    def _unified_available(self):
        check = getattr(self.unified_host, "available", None)
        try:
            return bool(check()) if callable(check) else True
        except Exception:  # 확인 실패는 '없음'으로 본다(3탭으로 연다).
            logging.getLogger(__name__).debug("통합 검색 프로그램 확인 실패", exc_info=True)
            return False

    def _unified(self, action, payload):
        """통합 보기(파일명 > 위계 > 본문). 기존 3탭의 검색·설정에는 영향을 주지 않는다."""
        if action == "unified_view_set":
            enabled = payload.get("enabled")
            if type(enabled) is not bool:
                raise ValueError("설정 값을 확인해 주세요.")
            # 화면 선택만 저장한다. 색인·감시 설정을 다시 적용하지 않는다.
            with self._settings_lock:
                settings = dict(self._settings, unified_view=enabled, unified_view_user_set=True)
                self._save_settings(settings)
                self._settings = settings
            if not enabled:
                self.unified_host.close()
            return {"ok": True, "unified_view": enabled}
        if action == "unified_start":
            return self._unified_start(payload)
        if action == "unified_release":
            self.unified_host.release()
            return {"ok": True}
        if action == "unified_close":
            self.unified_host.close()
            return {"ok": True}
        generation = payload.get("generation")
        if type(generation) is not int or generation <= 0:
            raise ValueError("검색 요청을 확인해 주세요.")
        if action == "unified_poll":
            return {"ok": True, "result": self.unified_host.poll(generation)}
        if action == "unified_page":
            cursor = payload.get("cursor")
            if type(cursor) is not int or cursor < 0:
                raise ValueError("검색 페이지를 확인해 주세요.")
            return {"ok": True, "result": self.unified_host.page(generation, cursor)}
        if action == "unified_cancel":
            self.unified_host.cancel(generation)
            return {"ok": True}
        return self._error("NOT_AVAILABLE", "지원하지 않는 몽땅검색 명령입니다.")

    def _unified_start(self, payload):
        query = payload.get("query")
        if not isinstance(query, str) or not query.strip() or len(query) > 200:
            raise ValueError("검색어는 200자 이하로 입력해 주세요.")
        kinds = payload.get("kinds")
        if kinds is not None and (not isinstance(kinds, list) or any(k not in KINDS for k in kinds)):
            raise ValueError("종류 필터를 확인해 주세요.")
        start, end = payload.get("start"), payload.get("end")
        dates = None
        if start is not None or end is not None:
            self._filter_args({"start": start, "end": end}, range_required=True)
            from datetime import datetime, timedelta
            # 끝은 제외 시각이므로 직전 순간의 날짜까지 포함한다.
            dates = [int(datetime.fromtimestamp(start).strftime("%Y%m%d")),
                     int((datetime.fromtimestamp(end) - timedelta(microseconds=1)).strftime("%Y%m%d"))]
        with self._settings_lock:
            roots = list(self._usable_roots())
            extensions = list(self._settings["extensions"])
        if kinds:
            wanted = {ext.lstrip(".") for kind in kinds for ext in KINDS[kind]}
            extensions = [ext for ext in extensions if ext in wanted]
        if not roots:
            raise ValueError("조사 폴더를 추가한 뒤 검색해 주세요.")
        if not extensions:
            raise ValueError("선택한 종류가 적용 확장자에 없습니다.")
        generation = self.unified_host.start({
            "query": query, "roots": roots, "extensions": extensions, "dates": dates,
            # 종류를 고르지 않았으면 폴더 이름 일치도 파일명 단에 낸다.
            "files_only": bool(kinds),
            "exclude_dirs": sorted(EXCLUDED_DIRS),
            "body_initials": self._settings.get("body_initials", True) is not False,
            "related_queries": len(parse_related_query(query)) > 1,
            "paragraphs": str(Path(self._content_db).resolve())})
        return {"ok": True, "generation": generation}

    def _command(self, action, payload):
        if action in self.DEVELOPER_ONLY_ACTIONS:
            denied = self._require_developer_mode()
            if denied is not None:
                return denied
        if action == "status":
            return self._status()
        if action == "settings_get" or (action == "settings" and not payload):
            # SEARCHDEC1: 통합 보기가 기본 켬이어도 통합 검색 프로그램(ktm.exe)이 없거나 예전 판이면 화면은 기존 3탭으로
            # 연다. 저장한 값은 바꾸지 않는다(프로그램이 갖춰지면 다시 통합 보기).
            available = self._unified_available()
            return {"ok": True, "settings": dict(self._settings, roots=list(self._settings["roots"]), search_engine=self._search_engine(),
                                                 unified_view=bool(self._settings.get("unified_view", True)) and available,
                                                 unified_available=available, **self._offline_status())}
        if action in ("settings_set", "settings"):
            roots = self._validate_roots(payload.get("roots"),
                                         {self._root_key(root) for root in self._settings["roots"]})
            mode, enabled = payload.get("time_mode"), payload.get("enabled")
            if mode not in ("max", "mtime") or type(enabled) is not bool:
                raise ValueError("설정 값을 확인해 주세요.")
            extensions = self._validate_extensions(payload.get("extensions", self._settings["extensions"]))
            rust_content_index = payload.get("rust_content_index", self._settings.get("rust_content_index", True))
            if type(rust_content_index) is not bool: raise ValueError("설정 값을 확인해 주세요.")
            idle_enabled = payload.get("idle_indexing", self._settings.get("idle_indexing", True))
            if type(idle_enabled) is not bool: raise ValueError("설정 값을 확인해 주세요.")
            idle_seconds = clamp_idle_seconds(payload.get("idle_seconds", self._settings.get("idle_seconds", DEFAULT_IDLE_SECONDS)))
            settings = {"roots": roots, "time_mode": mode, "enabled": enabled, "extensions": extensions,
                        "search_engine": payload.get("search_engine", self._search_engine()),
                        "rust_content_index": rust_content_index, "idle_indexing": idle_enabled,
                        "idle_seconds": idle_seconds, "unified_view": self._settings.get("unified_view", True)}
            if settings["search_engine"] not in {"legacy", "kfind", "shadow"}:
                raise ValueError("검색 엔진을 확인해 주세요.")
            # 보내지 않으면 지금 목록을 지킨다. 비어 있으면 키를 두지 않는다(기본 없음).
            extra = (self._validate_extra_folders(payload["extra_name_folders"])
                     if "extra_name_folders" in payload else list(self._settings.get("extra_name_folders", [])))
            if extra:
                settings["extra_name_folders"] = extra
            was_realtime = bool(self._settings.get("realtime_index"))
            realtime = payload.get("realtime_index", was_realtime)
            if type(realtime) is not bool:
                raise ValueError("설정 값을 확인해 주세요.")
            if realtime and not was_realtime and not self.realtime.supported():
                raise ValueError("실시간 색인은 설치한 앱에서만 켤 수 있습니다.")
            if realtime:
                settings["realtime_index"] = True
            body_initials = payload.get("body_initials", self._settings.get("body_initials", True))
            if type(body_initials) is not bool:
                raise ValueError("설정 값을 확인해 주세요.")
            if not body_initials:
                settings["body_initials"] = False
            if self._settings.get("unified_view_user_set") is True:  # 칩에서 고른 표시는 다른 설정 저장에도 남긴다.
                settings["unified_view_user_set"] = True
            with self._settings_lock:
                old_roots = list(self._settings["roots"])
                old_engine = self._search_engine()
                changed = self._settings != settings
                removed = {self._root_key(root) for root in old_roots} - {self._root_key(root) for root in roots}
                self._save_settings(settings)
                self._settings = settings
                if old_roots != roots or settings["search_engine"] != old_engine:
                    self._kfind_synced = False
                for root in old_roots:
                    if self._root_key(root) in removed:
                        self.store.drop_root(root)
                        self._root_states.pop(self._root_key(root), None)
            if realtime != was_realtime:
                try:
                    if realtime:
                        self.realtime.enable()
                    else:
                        self.realtime.disable()
                except ValueError:
                    if realtime:  # 켜지 못했으면 켠 것으로 남기지 않는다.
                        with self._settings_lock:
                            settings.pop("realtime_index", None)
                            self._save_settings(settings)
                            self._settings = settings
                    raise
            self._probe_roots()
            self._configure_idle()
            self._configure_extra_folders()
            agent_ready = self._sync_agent(force=True)
            if enabled and changed:
                self._start_scan(agent_ready=agent_ready, restart=True)
            return {"ok": True, "settings": dict(settings, roots=list(roots), **self._offline_status())}
        if action == "realtime_status":
            return {"ok": True, "realtime": self._realtime_status()}
        if action == "extra_folders_status":
            return {"ok": True, "extra_folders": self.extra_folders.status()}
        if action == "scan":
            return self._start_scan()
        if action.startswith("unified_"):
            return self._unified(action, payload)
        if action == "content_index":
            path = payload.get("path")
            self._recheck_roots_of(path)
            content_rules = Rules(extensions=self._settings["extensions"], extra_extensions=self._settings["extensions"])
            if (not isinstance(path, str) or not self._path_in_active_root(path) or
                    Path(path).suffix.lower().lstrip(".") not in self._settings["extensions"] or
                    any(content_rules.skip_dir(part) for part in self._parts_under_root(path)) or
                    content_rules.skip_file(Path(path).name)):
                return self._error("INVALID_INPUT", "현재 조사 폴더의 허용된 문서를 선택해 주세요.")
            with self._write_lease():
                result = self.search_backend.index_file(path)
                self.content_index.flush()
            self._kfind_sync(path, result)
            return {"ok": True, **result}
        if action in ("content_index_all", "content_index_start"):
            return self._start_content_index()
        if action in ("content_index_status", "content_index_progress"):
            return self.content_status()
        if action == "content_index_reset":
            return self.reset_content_index()
        if action == "content_index_cancel":
            return self.cancel_content_index(wait=bool(payload.get("wait", False)), timeout=float(payload.get("timeout", 2.0)))
        if action == "content_search":
            query = payload.get("query")
            rows = self._search_rows(query,
                limit=payload.get("limit", 100), offset=payload.get("offset", 0),
                start=payload.get("start"), end=payload.get("end"))
            for row in rows:
                row["file_name"] = row["name"]
            return {"ok": True, "items": rows, **self._engine_status(), **self._content_hint(query, rows)}
        if action == "content_export_markdown":
            self._search_backend_mode()
            target = payload.get("path")
            if not isinstance(target, str) or not target.strip():
                raise ValueError("Markdown 저장 경로를 확인해 주세요.")
            query = payload.get("query")
            rows = self.search_backend.search(query, roots=self._usable_roots(), hierarchy=False,
                limit=payload.get("limit", 500), offset=payload.get("offset", 0))
            target_abs = os.path.normcase(os.path.abspath(target))
            if any(target_abs == os.path.normcase(os.path.abspath(item["path"])) for item in rows):
                return self._error("INVALID_INPUT", "검색 대상 문서 경로에는 결과를 저장할 수 없습니다.")
            from datetime import datetime
            lines = ["# 본문검색 결과", "", f"- 검색어: {query}", f"- 검색 일시: {datetime.now().astimezone().isoformat(timespec='seconds')}", ""]
            for item in rows:
                lines.extend([f"## {item['name']}", f"- 경로: `{item['path']}`"])
                for location in item["locations"]:
                    lines.extend([f"- 위치: 문단 {location['paragraph_index']}", f"- 미리보기: {location['snippet']}"])
                lines.append("")
            Path(target).write_text("\n".join(lines), encoding="utf-8")
            return {"ok": True, "path": os.path.abspath(target), "count": len(rows)}
        if action == "file_search":
            items, names_index, hint = self._file_search(payload)
            # 이름 검색 결과에는 타임라인 항목 번호가 없다. 화면은 경로로 열고, 폴더·형식 칸은 여기서 채운다.
            rules = Rules()
            items = [{**item, "folder": os.path.dirname(item["path"]),
                      "kind": "folder" if item.get("is_dir") else rules.kind(item["name"]) or ""} if item.get("path") else item
                     for item in items]
            result = {"ok": True, "items": items, "names_index": names_index, **self._extra_status()}
            notice = self._name_query_notice(payload.get("query"), names_index)
            if notice:
                result["query_notice"] = notice
            if hint:
                result["search_hint"] = hint
            return result
        if action == "related_search":
            path = payload.get("path")
            query = payload.get("query")
            if path is None and isinstance(query, str) and query.strip():
                # 검색어 위계검색(ISUI2): 화면 검색창은 기준 문서 없이 검색어만 보낸다.
                # 문단 위계(제목 > 항목 > 본문)가 높은 곳에서 찾은 문서가 앞에 온다.
                return self._related_query_search(query, payload)
            self._recheck_roots_of(path)
            if not isinstance(path, str) or not self._path_in_active_root(path):
                return self._error("INVALID_INPUT", "현재 조사 폴더의 문서를 선택해 주세요.")
            limit = payload.get("limit", 100)
            if type(limit) is not int or not 1 <= limit <= 200:
                raise ValueError("결과 개수를 확인해 주세요.")
            exclusions = self.store.related_exclusions()
            result = related_documents(self.content_index, path, roots=self._usable_roots(),
                                       excluded_pairs=exclusions,
                                       included_pairs=self.store.related_links(), limit=limit)
            # 경로는 내부 판정에만 쓰고 서비스 응답에는 노출하지 않는다.
            # 화면의 '관련 없음' 단추가 문서를 지정할 수 있게 range 응답처럼 folder만 준다.
            for item in result["items"]:
                item_path = item.pop("path", None)
                if isinstance(item_path, str):
                    item["folder"] = os.path.dirname(item_path)
            series = result.get("series")
            if series:
                for group in ("previous", "next", "same", "undated"):
                    for item in series[group]:
                        item.pop("path", None)
            return {"ok": True, **result}
        if action == "related_exclude":
            left, right = payload.get("selected_path"), payload.get("related_path")
            excluded = payload.get("excluded", True)
            if (not isinstance(left, str) or not isinstance(right, str) or type(excluded) is not bool or
                    not self._path_in_active_root(left) or not self._path_in_active_root(right)):
                return self._error("INVALID_INPUT", "현재 조사 폴더의 두 문서를 선택해 주세요.")
            self.store.exclude_related(left, right, excluded)
            return {"ok": True, "excluded": excluded}
        if action == "related_include":
            left, right = payload.get("selected_path"), payload.get("related_path")
            included = payload.get("included", True)
            if (not isinstance(left, str) or not isinstance(right, str) or type(included) is not bool or
                    not self._path_in_active_root(left) or not self._path_in_active_root(right)):
                return self._error("INVALID_INPUT", "현재 조사 폴더의 두 문서를 선택해 주세요.")
            self.store.set_related_link(left, right, included)
            return {"ok": True, "included": included}
        if action == "content_errors":
            return {"ok": True, "items": self.content_index.errors(self._usable_roots())}
        if action == "range":
            start, end, filters = self._filter_args(payload, range_required=True)
            newest = payload.get("newest_first", True)
            limit, offset = payload.get("limit", 200), payload.get("offset", 0)
            if type(newest) is not bool or type(limit) is not int or not 1 <= limit <= 200 or type(offset) is not int or offset < 0:
                raise ValueError("페이지 범위를 확인해 주세요.")
            if not filters["roots"]:
                return {"ok": True, "items": []}
            filters["extensions"] = self._settings["extensions"]
            notice = self._name_query_notice(filters["query"], None)
            rows = self.store.range(start, end, **filters, newest_first=newest, limit=limit, offset=offset)
            rows = [row for row in rows if self._path_in_active_root(row["path"], row.get("root"))]
            items = [{"id": row["id"], "name": row["name"], "kind": row["kind"],
                      "size": row["size"], "mtime": row["mtime"], "ctime": row["ctime"],
                      "work_time": row["work_time"], "flags": row["flags"], "cloud": row["cloud"],
                      "folder": os.path.dirname(row["path"]),
                      # FOLDERQ2: 낱말 일부가 폴더 이름에만 있는 '경로 일치'(이름 일치 뒤에 온다).
                      **({"match": "path"} if row.get("match") == "path" else {})} for row in rows]
            return {"ok": True, "items": items, **({"query_notice": notice} if notice else {})}
        if action in ("day_counts", "hour_density"):
            filters = self._filter_args(payload)
            if action == "day_counts":
                year, month = payload.get("year"), payload.get("month")
                if type(year) is not int or type(month) is not int or not 1 <= year <= 9999 or not 1 <= month <= 12:
                    raise ValueError("달력 날짜를 확인해 주세요.")
                if not filters["roots"]:
                    return {"ok": True, "days": {}}
                filters["extensions"] = self._settings["extensions"]
                return {"ok": True, "days": self.store.day_counts(year, month, **filters)}
            start, end, range_filters = self._filter_args(payload, range_required=True)
            if not range_filters["roots"]:
                return {"ok": True, "hours": {}}
            range_filters["extensions"] = self._settings["extensions"]
            return {"ok": True, "hours": self.store.hour_density(start, end, **range_filters)}
        if action == "hide":
            file_id = payload.get("id")
            if type(file_id) is not int or file_id <= 0:
                raise ValueError("파일 항목을 확인해 주세요.")
            if not self.store.hide(file_id):
                return self._error("TM_NOT_FOUND", "파일 항목을 찾지 못했습니다.")
            return {"ok": True}
        if action in ("open", "reveal"):
            file_id = payload.get("id")
            row = None
            if "id" in payload:
                if type(file_id) is not int or file_id <= 0:
                    raise ValueError("파일 항목을 확인해 주세요.")
                row = self.store.get(file_id)
                if not row:
                    return self._error("TM_NOT_FOUND", "파일 항목을 찾지 못했습니다.")
                path = row["path"]
            else:
                path = payload.get("path")
                if not isinstance(path, str) or not path or not os.path.isabs(path):
                    raise ValueError("파일 항목을 확인해 주세요.")
            self._recheck_roots_of(path)
            if not self._path_in_active_root(path, row.get("root") if row else None):
                if row is None and self._settings.get("enabled"):
                    found = self.extra_folders.find(path)
                    if found is not None:
                        return self._open_extra(action, path, *found)
                return self._error("TM_NOT_AVAILABLE", "현재 조사 폴더 안의 문서만 열 수 있습니다.")
            # 정션·심볼릭 링크를 통해 조사 폴더 밖으로 나가는 경로도 거부한다.
            real_path = os.path.realpath(path)
            real_roots = [os.path.realpath(root) for root in self._usable_roots()]
            if not any(self._real_path_under_root(real_path, root) for root in real_roots):
                return self._error("TM_NOT_AVAILABLE", "현재 조사 폴더 밖으로 연결된 문서입니다.")
            rules = Rules()
            # 통합 보기의 폴더 결과: 경로로 온 요청만 폴더를 연다(타임라인 항목 번호는 파일이다).
            is_folder = row is None and os.path.isdir(path)
            if is_folder:
                rejected = any(rules.skip_dir(part) for part in (*self._parts_under_root(path), Path(path).name))
            else:
                rejected = (rules.kind(Path(path).name) not in KINDS or rules.skip_file(Path(path).name) or
                            any(rules.skip_dir(part) for part in self._parts_under_root(path)) or
                            bool(row and row["hidden"]))
            if rejected:
                return self._error("TM_NOT_AVAILABLE", "지원하지 않는 파일입니다.")
            if not is_folder and not os.path.isfile(path):
                if self._offline_root_of(path):
                    return self._error("TM_OFFLINE", "연결이 끊긴 폴더입니다. 연결한 뒤 다시 열어 주세요.")
                if row:
                    self.store.hide(file_id)
                return self._error("TM_MISSING", "파일이 존재하지 않습니다. 이동하거나 삭제했는지 확인해 주세요.")
            try:
                (self.opener if action == "open" else self.revealer)(path)
            except Exception as exc:
                logging.getLogger(__name__).exception("몽땅검색 파일 작업 실패")
                return self._error("TM_OPEN_FAILED" if action == "open" else "TM_REVEAL_FAILED",
                                   f"파일을 열지 못했습니다: {exc}" if action == "open" else f"폴더를 열지 못했습니다: {exc}")
            return {"ok": True}
        if action == "thumbnail":
            return self._thumbnail(payload.get("id"))
        if action == "thumbnail_cache_stats":
            return {"ok": True, **self.thumbnails.stats()}
        if action == "thumbnail_cache_clear":
            target_bytes = payload.get("target_bytes")
            if isinstance(target_bytes, int) and not isinstance(target_bytes, bool) and target_bytes >= 0:
                result = self.thumbnails.prune(target_bytes)
                return {"ok": True, "removed": result["removed_count"], "freed_bytes": result["removed_bytes"]}
            return {"ok": True, "removed": self.thumbnails.clear()}
        if action == "send_to_feature":
            return self._send_to_feature(payload.get("feature"), payload.get("ids"))
        return self._error("NOT_AVAILABLE", "지원하지 않는 몽땅검색 명령입니다.")

    def _open_extra(self, action, path, root, offline, is_folder):
        """추가 폴더의 검색 결과 열기. 조사 폴더와 같은 검사를 하되 응답 없는 공유에서 멈추지 않게 시간을 둔다."""
        if offline:
            return self._error("TM_OFFLINE", "연결이 끊긴 폴더입니다. 연결한 뒤 다시 열어 주세요.")
        rules = Rules()
        parts = Path(os.path.relpath(path, root)).parts
        name = Path(path).name
        if any(rules.skip_dir(part) for part in (parts if is_folder else parts[:-1])) or (
                not is_folder and (rules.kind(name) not in KINDS or rules.skip_file(name))):
            return self._error("TM_NOT_AVAILABLE", "지원하지 않는 파일입니다.")
        checked = []

        def check():
            try:
                # 정션·심볼릭 링크를 통해 추가 폴더 밖으로 나가는 경로는 거부한다.
                inside = self._real_path_under_root(os.path.realpath(path), os.path.realpath(root))
                checked.append((inside, os.path.isdir(path) if is_folder else os.path.isfile(path)))
            except (OSError, ValueError):
                checked.append((True, False))

        worker = threading.Thread(target=check, name="extra-folder-open", daemon=True)
        worker.start()
        worker.join(EXTRA_OPEN_SECONDS)
        if not checked:
            return self._error("TM_OFFLINE", "폴더가 응답하지 않습니다. 연결을 확인해 주세요.")
        inside, exists = checked[0]
        if not inside:
            return self._error("TM_NOT_AVAILABLE", "추가 폴더 밖으로 연결된 문서입니다.")
        if not exists:
            return self._error("TM_MISSING", "파일이 존재하지 않습니다. 이동하거나 삭제했는지 확인해 주세요.")
        try:
            (self.opener if action == "open" else self.revealer)(path)
        except Exception as exc:
            logging.getLogger(__name__).exception("몽땅검색 파일 작업 실패")
            return self._error("TM_OPEN_FAILED" if action == "open" else "TM_REVEAL_FAILED",
                               f"파일을 열지 못했습니다: {exc}" if action == "open" else f"폴더를 열지 못했습니다: {exc}")
        return {"ok": True}

    def _send_to_feature(self, feature, file_ids):
        if feature not in ALLOWED_FEATURES:
            raise ValueError("지원하지 않는 기능입니다.")
        if (not isinstance(file_ids, list) or not (1 <= len(file_ids) <= 200) or
                any(isinstance(fid, bool) or not isinstance(fid, int) or fid <= 0 for fid in file_ids) or
                len(file_ids) != len(set(file_ids))):
            raise ValueError("파일 항목을 확인해 주세요.")

        if feature in ("convert", "document_edit") and len(file_ids) > 1:
            return self._error("FEATURE_LIMIT", "문서편집/파일변환은 한 번에 한 파일만 지원합니다.")

        paths = []
        for fid in file_ids:
            row = self.store.get(fid)
            if not row:
                return self._error("TM_NOT_FOUND", "파일 항목을 찾지 못했습니다.")
            if row["hidden"]:
                return self._error("TM_NOT_AVAILABLE", "지원하지 않는 파일입니다.")
            if Rules().kind(row["name"]) not in KINDS:
                return self._error("TM_NOT_AVAILABLE", "지원하지 않는 파일입니다.")
            path = row["path"]
            self._recheck_roots_of(path)
            if not self._path_in_active_root(path, row.get("root")):
                return self._error("TM_NOT_AVAILABLE", "지원하지 않는 파일입니다.")
            if row["cloud"]:
                return self._error("TM_NOT_AVAILABLE", "클라우드 전용 파일은 지원하지 않습니다.")
            if not os.path.isfile(path):
                if self._offline_root_of(path):
                    return self._error("TM_OFFLINE", "연결이 끊긴 폴더입니다. 연결한 뒤 다시 시도해 주세요.")
                self.store.hide(fid)
                return self._error("TM_MISSING", "파일이 없어 목록에서 정리했습니다.")
            paths.append(path)

        if self.feature_api is not None:
            try:
                res = self.feature_api(feature, list(paths))
                if isinstance(res, dict) and res.get("ok") is False:
                    return self._error(res.get("code", "FEATURE_FAILED"),
                                       res.get("message", "기능 작업을 완료하지 못했습니다."))
                return {"ok": True, "feature": feature, "accepted_ids": list(file_ids)}
            except Exception as exc:
                return self._error("FEATURE_FAILED", str(exc))

        return self._error("FEATURE_UNAVAILABLE", "해당 기능을 사용할 수 없습니다.")

    def _thumbnail_allowed(self, row):
        """색인에 있고 지금 조사 폴더 안(연결 경로로 밖을 가리키지 않음)의 파일인지 본다."""
        path = row["path"]
        self._recheck_roots_of(path)
        if (excluded_name(row["name"]) or row["hidden"] or Rules().kind(row["name"]) not in KINDS or
                not self._path_in_active_root(path, row.get("root"))):
            return False
        if row["cloud"]:
            return True  # 내용을 열지 않고 아이콘으로 끝나므로 실제 경로를 확인할 필요가 없다.
        real = os.path.normcase(os.path.realpath(path)).casefold()
        for root in self._usable_roots():
            base = os.path.normcase(os.path.realpath(root)).casefold()
            try:
                if path_is_within(real, base):
                    return True
            except ValueError:
                continue
        return False

    def _thumbnail(self, file_id):
        if type(file_id) is not int or file_id <= 0:
            raise ValueError("파일 항목을 확인해 주세요.")
        if not self._settings["enabled"]:
            return self._error("TM_DISABLED", "몽땅검색이 꺼져 있습니다.")
        row = self.store.get(file_id)
        if not row:
            return self._error("TM_NOT_FOUND", "파일 항목을 찾지 못했습니다.")
        if not self._thumbnail_allowed(row):
            return self._error("TM_NOT_AVAILABLE", "지원하지 않는 파일입니다.")
        path = row["path"]
        cached, key = thumbs.lookup(path, self.thumbnails, cloud=bool(row["cloud"]))
        if key is None or cached is not None:
            return self._thumbnail_result(cached)
        if not self._thumbnail_slots.acquire(timeout=THUMBNAIL_WAIT_SECONDS):
            return self._thumbnail_result(None, retry=True)
        if os.path.splitext(path)[1].lower() == ".pdf":
            proc = thumbs.PdfRenderProcess(path, target=self._pdf_child_target)
            try:
                proc.start()
                proc.join(THUMBNAIL_TIME_LIMIT)
                if proc.is_alive():
                    proc.terminate()
                    return self._thumbnail_result(None, retry=True)
                outcome = proc.get_result()
                if not outcome:
                    return self._thumbnail_result(None, retry=True)
                status, data = outcome
                if status == "busy":
                    return self._thumbnail_result(None, retry=True)
                if status == "ok" and data:
                    try:
                        self.thumbnails.put(key, data)
                    except OSError:
                        pass
                    return self._thumbnail_result(data)
                return self._thumbnail_result(None)
            except Exception:
                if proc.is_alive():
                    proc.terminate()
                return self._thumbnail_result(None, retry=True)
            finally:
                proc.close()
                self._thumbnail_slots.release()
        outcome = {}
        def work():
            # 멈춘 작업은 강제로 끝낼 수 없으므로 칸을 끝날 때까지 쥐고 있어 동시 2개 한도를 지킨다.
            try:
                outcome["data"] = thumbs.generate(path, key, self.thumbnails)
            except thumbs.ThumbnailBusy:
                outcome["busy"] = True
            finally:
                self._thumbnail_slots.release()
        worker = threading.Thread(target=work, name="timemachine-thumbnail", daemon=True)
        try:
            worker.start()
        except Exception:
            self._thumbnail_slots.release()
            return self._thumbnail_result(None, retry=True)
        worker.join(THUMBNAIL_TIME_LIMIT)
        return self._thumbnail_result(outcome.get("data"), retry=outcome.get("busy", False))

    @staticmethod
    def _thumbnail_result(data, *, retry=False):
        result = {"ok": True, "data": base64.b64encode(data).decode("ascii") if data else None}
        if retry:
            result["retry"] = True
        return result

    def command(self, action, payload=None):
        if not isinstance(action, str) or not isinstance(payload, (dict, type(None))):
            return self._error("INVALID_INPUT", "명령 입력을 확인해 주세요.")
        try:
            return self._command(action, payload or {})
        except ValueError as exc:
            return self._error("INVALID_INPUT", str(exc))
        except Exception:
            logging.getLogger(__name__).exception("몽땅검색 명령 처리 실패")
            return self._error("TM_FAILED", "몽땅검색 작업을 완료하지 못했습니다.")


class _ContentIdleJob:
    """몽땅검색 본문 변경분 색인을 쉬는 시간 스케줄러 작업(IdleJob)으로 감싼 것."""

    name = CONTENT_IDLE_JOB

    def __init__(self, service):
        self._service = service

    def pending(self):
        service = self._service
        return not service._closing and bool(service._settings["roots"])

    def run(self, ctx):
        self._service.run_idle_content_refresh(ctx)
