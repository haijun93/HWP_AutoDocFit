"""실시간 색인 상주 작업의 켜기·끄기·상태(앱 쪽, RTBODY1).

자동 실행은 HKCU Run 의 값 하나(`HwpAutoDocFit.RealtimeIndex`)만 다룬다. 몽땅클립보드·사이드바 값은 건드리지 않는다.
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
from pathlib import Path

from .realtime_lock import is_locked

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "HwpAutoDocFit.RealtimeIndex"
OPTION = "--realtime-index"

_log = logging.getLogger(__name__)

STATE_TEXT = {
    "starting": "시작하는 중",
    "watching": "켜짐 · 저장을 기다리는 중",
    "indexing": "켜짐 · 색인 중",
    "waiting": "켜짐 · 앱의 색인이 끝나길 기다리는 중",
    "held": "켜짐 · 잠시 미룸",
    "error": "오류",
    "stopped": "꺼짐",
}
REASON_TEXT = {
    "search_off": "몽땅검색이 꺼져 있음",
    "battery": "배터리 전원",
    "backend": "지금 검색 색인 방식은 실시간 색인을 지원하지 않음",
    "settings_unread": "설정을 읽지 못해 색인하지 않음",
    "no_roots": "열 수 있는 조사 폴더가 없음",
    "internal": "내부 오류",
}


class RunRegistry:
    """HKCU Run 의 값 읽기·쓰기. 시험에는 가짜를 넘긴다."""

    @staticmethod
    def _winreg():
        if os.environ.get("DOCFIT_FORBID_REAL_DATA") == "1":
            raise RuntimeError("시험 중에는 실제 자동 실행 설정을 바꾸지 않습니다.")
        import winreg
        return winreg

    def get(self, name):
        winreg = self._winreg()
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_QUERY_VALUE) as key:
                return winreg.QueryValueEx(key, name)[0]
        except FileNotFoundError:
            return None

    def set(self, name, value):
        winreg = self._winreg()
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)

    def delete(self, name):
        winreg = self._winreg()
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, name)
        except FileNotFoundError:
            pass


def launch_command():
    """설치본의 상주 작업 명령. 개발 실행에서는 None(이 PC 의 자동 실행에 python 명령을 넣지 않는다)."""
    if not getattr(sys, "frozen", False):
        return None
    return [sys.executable, OPTION]


def _spawn(command):
    from docfit_core.updater import launch_environment
    env = launch_environment(os.environ)
    env["PYINSTALLER_SUPPRESS_SPLASH_SCREEN"] = "1"
    flags = (getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    subprocess.Popen(command, creationflags=flags, close_fds=True, env=env, cwd=str(Path(command[0]).parent),
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def request_stop(folder):
    """떠 있으면 종료를 요청한다(상주 작업이 1초 안에 본다)."""
    folder = Path(folder)
    if is_locked(folder / "worker.lock"):
        (folder / "stop").write_text("stop", encoding="ascii")


class RealtimeControl:
    def __init__(self, folder, *, registry=None, spawner=_spawn, command=launch_command):
        self.folder = Path(folder)
        self.registry = registry if registry is not None else RunRegistry()
        self.spawner = spawner
        self._command = command

    def supported(self):
        return self._command() is not None

    def running(self):
        return is_locked(self.folder / "worker.lock")

    def _start(self, command):
        (self.folder / "stop").unlink(missing_ok=True)
        if not self.running():
            self.spawner(command)

    def enable(self):
        """자동 실행 등록 + 시작. 할 수 없으면 ValueError."""
        command = self._command()
        if command is None:
            raise ValueError("실시간 색인은 설치한 앱에서만 켤 수 있습니다.")
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            self.registry.set(RUN_NAME, subprocess.list2cmdline(command))
            self._start(command)
        except (OSError, RuntimeError) as exc:
            try:
                self.registry.delete(RUN_NAME)
            except (OSError, RuntimeError):
                _log.warning("실시간 색인 자동 실행 되돌리기 실패", exc_info=True)
            raise ValueError(f"실시간 색인을 켜지 못했습니다: {exc}") from exc

    def disable(self):
        try:
            request_stop(self.folder)
            self.registry.delete(RUN_NAME)
        except (OSError, RuntimeError) as exc:
            raise ValueError(f"실시간 색인 자동 실행을 해제하지 못했습니다: {exc}") from exc

    def sync(self, enabled):
        """앱 시작 때: 설정에 맞춘다. 한 번도 켠 적이 없으면 레지스트리를 건드리지 않는다."""
        if enabled:
            if self.supported():
                self.enable()
        elif self.folder.is_dir():
            self.disable()

    def status(self, enabled):
        running = self.running()
        data = {}
        if running:
            for _ in range(3):
                try:
                    data = json.loads((self.folder / "status.json").read_text(encoding="utf-8"))
                    break
                except (OSError, ValueError):
                    data = {}
        data = data if isinstance(data, dict) else {}
        if running:
            state, reason = str(data.get("state") or "starting"), data.get("reason")
        else:
            state, reason = ("stopped", None) if not enabled else ("error", "not_running")
        text = STATE_TEXT.get(state, state)
        if reason == "not_running":
            text = "켜짐 설정이지만 상주 작업이 떠 있지 않음"
        elif reason:
            text = f"{text} · {REASON_TEXT.get(reason, reason)}"
        if running and data.get("queued"):
            text = f"{text} · 대기 {data['queued']}건"
        return {"enabled": bool(enabled), "supported": self.supported(), "running": running,
                "state": state, "reason": reason, "text": text if (enabled or running) else "꺼짐",
                "queued": data.get("queued", 0), "indexed": data.get("indexed", 0),
                "failed": data.get("failed", 0), "last_indexed_at": data.get("last_indexed_at")}
