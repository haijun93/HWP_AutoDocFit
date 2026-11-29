"""문서 처리의 단계별 진행·시간 기록(PROGLOG1).

단계의 시작·끝·소요 시간을 남기고, 한 단계가 길면 일정 간격으로 생존 기록(처리 수·현재 위치·마지막 한/글 명령)을
남긴다. 처리 결과에는 관여하지 않는다.

- 한/글을 부르지 않는다. 처리 코드가 이미 읽은 위치값과 명령 이름만 받아 센다.
- 생존 기록은 별도 스레드가 쓴다. 한/글 호출 하나가 돌아오지 않는 동안에도 남아야 멈춤과 느림을 가를 수 있다.
  순회 수·명령 수가 늘면 느리게 진행하는 것이다. 그대로이고 '몇 초 전'만 늘면 멈춤을 의심한다.
  명령 이름은 hwp_run 을 거친 마지막 명령일 뿐이다(SetPos·SaveAs 처럼 직접 부르는 호출은 세지 않는다).
- 기록에는 단계 이름(코드의 상수)·숫자·명령 이름만 넣는다. 문서 글·파일 경로는 받지 않으며, 그래도 마스킹한다.
- 문서 하나를 처리하는 스레드마다 따로 기록한다. 기록 중이 아니면 tick·command·stage 는 아무것도 하지 않는다.
"""
from __future__ import annotations

import threading
import time

from docfit_core.log_mask import mask_log_text

PREFIX = "[진행]"
ALIVE_PREFIX = "[진행] 계속:"
INTERVAL_SECONDS = 30.0
THREAD_NAME = "docfit-progress-log"

_local = threading.local()


def is_processing_signal(line) -> bool:
    """처리가 실제로 나아갔다는 로그인가. 생존 기록은 아니다(멈춘 동안에도 나온다)."""
    return not str(line).startswith(ALIVE_PREFIX)


class Recorder:
    def __init__(self, emit, clock=time.monotonic, interval=INTERVAL_SECONDS):
        self._emit_port = emit
        self._clock = clock
        self.interval = interval
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread = None
        self._started = clock()
        self._name = None
        self._reset_stage(self._started)

    def _reset_stage(self, now):
        self._stage_started = self._last_written = now
        self._visits = 0
        self._paragraphs = set()
        self._position = None
        self._commands = 0
        self._command = None
        self._command_at = now

    def _write(self, line):
        self._last_written = self._clock()
        try:
            self._emit_port(mask_log_text(line))
        except Exception:
            pass    # 기록 실패가 문서 처리를 멈추게 하지 않는다.

    # 처리 스레드가 부른다. 순회 안에서 불리므로 셈만 한다.
    def tick(self, position=None):
        self._visits += 1
        if position is not None:
            self._position = position[0], position[1]
            self._paragraphs.add(self._position)

    def command(self, name):
        self._commands += 1
        self._command = name
        self._command_at = self._clock()

    def stage(self, name):
        with self._lock:
            if name == self._name:
                return
            self._end_stage()
            now = self._clock()
            self._name = name
            self._reset_stage(now)
            self._write(f"{PREFIX} 시작: {name} (문서 시작 뒤 {now - self._started:.0f}초)")

    def _counts(self):
        return f"순회 {self._visits}회·문단 {len(self._paragraphs)}개"

    def _end_stage(self):
        if self._name is None:
            return
        name, self._name = self._name, None
        detail = f" ({self._counts()})" if self._visits else ""
        self._write(f"{PREFIX} 끝: {name} {self._clock() - self._stage_started:.1f}초{detail}")

    def beat(self):
        """마지막 기록 뒤 interval 이 지났으면 생존 기록 한 줄을 남긴다."""
        with self._lock:
            now = self._clock()
            if self._name is None or now - self._last_written < self.interval:
                return
            parts = [f"{ALIVE_PREFIX} {self._name} {now - self._stage_started:.0f}초 경과"]
            if self._visits:
                parts.append(self._counts())
            if self._position is not None:
                parts.append(f"현재 목록 {self._position[0]}·문단 {self._position[1]}")
            if self._commands:
                parts.append(f"한/글 명령 {self._commands}회(마지막 {self._command}, {now - self._command_at:.0f}초 전)")
            self._write(", ".join(parts))

    def run_in_background(self):
        self._thread = threading.Thread(target=self._watch, name=THREAD_NAME, daemon=True)
        self._thread.start()

    def _watch(self):
        while not self._stop.wait(max(0.01, self._last_written + self.interval - self._clock())):
            self.beat()

    def close(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None
        with self._lock:
            self._end_stage()


def start(emit, interval=INTERVAL_SECONDS):
    """이 스레드의 문서 기록을 시작한다."""
    stop()
    recorder = Recorder(emit, interval=interval)
    recorder.run_in_background()
    _local.recorder = recorder


def stop():
    recorder = getattr(_local, "recorder", None)
    if recorder is not None:
        _local.recorder = None
        recorder.close()


def stage(name):
    recorder = getattr(_local, "recorder", None)
    if recorder is not None:
        recorder.stage(str(name))


def tick(position=None):
    recorder = getattr(_local, "recorder", None)
    if recorder is not None:
        recorder.tick(position)


def command(name):
    recorder = getattr(_local, "recorder", None)
    if recorder is not None:
        recorder.command(str(name))
