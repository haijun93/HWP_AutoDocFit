"""본문 색인(timeline-content.sqlite)·kfind 를 쓰는 두 프로세스(앱, 실시간 색인 상주 작업)의 순서 잠금(RTBODY1).

잠금 파일 두 개(프로세스가 죽으면 OS 가 푼다):
  write.lock   : 쓰는 쪽이 하나. 프로세스 안에서는 횟수를 세어 여러 스레드가 함께 쓴다(스레드 안전은 기존 색인 잠금 몫).
  waiting.lock : 상주 작업이 기다리는 동안 쥔다. 앱은 기다리지 않고 '잡혀 있나'만 본다 → 교착 없음.

앱 상태(AppWriteLease): 놓음 → hold() → 잡음 → pause_point()/release() → 커밋 → 놓음.
커밋하지 않은 SQLite 트랜잭션을 든 채 잠금을 놓거나 멈춰 기다리지 않는다.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from docfit_infra.storage.process_lock import LockUnavailable, ProcessLock

FOLDER_NAME = "realtime-index"
APP_WAIT_SECONDS = 180.0
YIELD_WAIT_SECONDS = 2.0
POLL_SECONDS = 0.02

_registry_lock = threading.Lock()
_held = {}  # 잠금 파일 → [ProcessLock, 횟수] (이 프로세스가 쥔 것)


def folder_for(content_db):
    return Path(content_db).parent / FOLDER_NAME


def try_lock(path):
    """기다리지 않고 잡는다. 잡았으면 ProcessLock(``__exit__`` 로 푼다), 아니면 None."""
    lock = ProcessLock(path, blocking=False)
    try:
        lock.__enter__()
    except OSError:
        return None
    return lock


def is_locked(path):
    if not Path(path).exists():
        return False
    lock = try_lock(path)
    if lock is None:
        return True
    lock.__exit__(None, None, None)
    return False


class ContentWriteLock:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.path = self.folder / "write.lock"
        self.waiting_path = self.folder / "waiting.lock"
        self._key = os.path.normcase(os.path.abspath(self.path))

    def _try_acquire(self):
        with _registry_lock:
            entry = _held.get(self._key)
            if entry is not None:
                entry[1] += 1
                return True
            lock = try_lock(self.path)
            if lock is None:
                return False
            _held[self._key] = [lock, 1]
            return True

    def acquire(self, timeout, cancel=None):
        deadline = time.monotonic() + timeout
        while not self._try_acquire():
            if time.monotonic() >= deadline or (cancel is not None and cancel.is_set()):
                return False
            time.sleep(POLL_SECONDS)
        return True

    def release(self):
        with _registry_lock:
            entry = _held.get(self._key)
            if entry is None:
                return
            entry[1] -= 1
            if entry[1] <= 0:
                del _held[self._key]
                entry[0].__exit__(None, None, None)

    def wanted(self):
        """상주 작업이 차례를 기다리는가."""
        return is_locked(self.waiting_path)

    @contextmanager
    def requested(self, timeout, cancel=None):
        """상주 작업 쪽: 기다리는 표시를 하고 잡는다. 못 잡으면 False 를 준다."""
        deadline = time.monotonic() + timeout
        marker = None
        try:
            while True:
                held = self._try_acquire()
                if held or time.monotonic() >= deadline or (cancel is not None and cancel.is_set()):
                    break
                # 앱이 표시를 확인하느라 잠깐 잡을 수 있어, 잡힐 때까지 다시 해 본다.
                if marker is None:
                    marker = try_lock(self.waiting_path)
                time.sleep(POLL_SECONDS)
        finally:
            if marker is not None:
                marker.__exit__(None, None, None)
        try:
            yield held
        finally:
            if held:
                self.release()


class AppWriteLease:
    """앱의 색인 작업 하나가 드는 쓰기 차례. lock 이 None 이면(실시간 색인 꺼짐) 아무것도 하지 않는다."""

    def __init__(self, lock=None, commit=lambda: None):
        self.lock, self.commit = lock, commit
        self.held = False

    def hold(self, cancel=None):
        """쓰기 직전. 취소됐으면 False. 상한을 넘기면 SQLite 자체 잠금에 맡기고 계속한다."""
        if self.lock is None or self.held:
            return True
        deadline = time.monotonic() + YIELD_WAIT_SECONDS
        while self.lock.wanted() and time.monotonic() < deadline:
            time.sleep(POLL_SECONDS)
        self.held = self.lock.acquire(APP_WAIT_SECONDS, cancel)
        if not self.held:
            if cancel is not None and cancel.is_set():
                return False
            logging.getLogger(__name__).warning("실시간 색인 작업과의 쓰기 차례를 기다리다 넘어갑니다.")
        return True

    def pause_point(self, will_wait=False):
        """문서 경계. 곧 멈춰 기다리거나 상주 작업이 기다리면 커밋하고 놓는다."""
        if self.held and (will_wait or self.lock.wanted()):
            self.release()

    def release(self):
        if not self.held:
            return
        self.held = False
        try:
            self.commit()
        finally:
            self.lock.release()

    def __enter__(self):
        self.hold()
        return self

    def __exit__(self, *args):
        self.release()
