"""전체 드라이브 파일명 색인 서비스(`HwpAutoDocFit.Index`)를 설정에서 켜고 끄는 제어부.

서비스는 관리자(UAC) 승인으로 한 번 설치·시작한다. 서비스가 켜지면 고정 드라이브 전체 파일명 색인을 스스로 만들어
퀵몽땅검색이 Everything처럼 전체 드라이브를 찾는다. 서비스가 없으면 사용자 모드 kfind가 바탕 화면·문서·다운로드만 색인한다.
설치·제거는 UAC 승인과 시간이 걸리므로 백그라운드 스레드에서 돌리고, 화면은 `status`로 진행을 읽는다.
"""
from __future__ import annotations

import os
import re
import subprocess
import threading

from docfit_app import kfind_process as kp

ACTIONS = ("status", "install", "uninstall")

# SEARCH2A: 설치된 서비스가 `status`로 알리는 검색 기능(`crates/kfind/src/pipe.rs`의 `FEATURES`)과 화면 이름.
# 이 앱이 기대하는 기능이 서비스에 없으면 진단 줄에 '없는 기능'으로 보인다.
FEATURE_LABELS = {
    "names_snapshot": "통합 보기 전체 결과",
    "names_suggest": "오타 제안",
    "names_path_match": "폴더 이름 함께 찾기",
    "body_initials": "본문·위계 초성 찾기",
    "names_alt_scan": "약어 빠른 찾기",
}
REINSTALL_HINT = "새 설치 파일로 앱을 다시 설치하면 서비스도 새 판으로 바뀝니다."


def describe_service(status=None, error=None):
    """서비스 `status` 응답(또는 연결 실패 사유)으로 진단 줄을 만든다. 화면에 그대로 보이는 쉬운 말.

    돌려주는 값: ``{"line": 글, "version": 판 또는 None, "features": [있는 기능], "missing": [없는 기능]}``.
    """
    if status is None:
        reason = f" ({error})" if error else ""
        return {"line": f"진단: 서비스에 연결하지 않았어요{reason}. 꺼져 있으면 '관리자 권한으로 켜기'를 눌러 주세요.",
                "version": None, "features": [], "missing": list(FEATURE_LABELS)}
    from docfit_app.kfind_client import EXPECTED_VERSIONS
    version = status.get("version")
    parts = [f"진단: 서비스 {version or '판 모름'}"]
    if any(status.get(k) != v for k, v in EXPECTED_VERSIONS.items()):
        parts.append("색인 형식이 앱과 달라요(" + REINSTALL_HINT + ")")
    listed = status.get("features")
    if not isinstance(listed, list):
        parts.append("기능 목록을 알리지 않는 예전 판이에요. 새 검색 기능 일부가 동작하지 않을 수 있어요. " + REINSTALL_HINT)
        return {"line": " · ".join(parts), "version": version, "features": [], "missing": list(FEATURE_LABELS)}
    have = [f for f in FEATURE_LABELS if f in listed]
    missing = [f for f in FEATURE_LABELS if f not in listed]
    parts.append(f"검색 기능 {len(have)}/{len(FEATURE_LABELS)}")
    if missing:
        parts.append("없는 기능: " + ", ".join(FEATURE_LABELS[f] for f in missing) + " — " + REINSTALL_HINT)
    else:
        parts.append("모두 있음(" + ", ".join(FEATURE_LABELS[f] for f in have) + ")")
    return {"line": " · ".join(parts), "version": version, "features": have, "missing": missing}


def _read_service_status():
    """설치된 서비스에 `status` 한 번(읽기만). 판 번호 검사로 막지 않고 응답을 그대로 받는다."""
    import time
    from docfit_app.kfind_client import KfindClient
    client = KfindClient(timeout=1.0)
    response = client._exchange({"command": "status"}, time.monotonic() + 1.0)
    if not isinstance(response, dict):
        raise RuntimeError("응답 형식 오류")
    return response


def _query_service_state() -> str | None:
    """`sc query`로 서비스 상태를 읽는다: RUNNING·STOPPED·…, 서비스가 없으면 None."""
    if os.name != "nt":
        return None
    try:
        result = subprocess.run(["sc.exe", "query", kp.SERVICE_NAME], stdin=subprocess.DEVNULL,
                                capture_output=True, text=True, timeout=10,
                                creationflags=kp._creation_flags())
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    match = re.search(r"STATE\s*:\s*\d+\s+([A-Z_]+)", result.stdout or "")
    return match.group(1) if match else None


class IndexServiceController:
    def __init__(self, *, query_state=None, install=None, uninstall=None, pipe_alive=None, read_status=None):
        self._read_status = read_status or _read_service_status
        self._query_state = query_state or _query_service_state
        self._install = install or kp.install_service
        self._uninstall = uninstall or kp.uninstall_service
        self._pipe_alive = pipe_alive or kp.is_pipe_alive
        self._lock = threading.Lock()
        self._job = None  # "install" | "uninstall" | None
        self._message = ""
        self._ok = None

    def status(self):
        state = self._query_state()
        with self._lock:
            job, message, ok = self._job, self._message, self._ok
        alive = bool(self._pipe_alive())
        return {"ok": True, "supported": os.name == "nt" or self._query_state is not _query_service_state,
                "installed": state is not None, "running": state == "RUNNING", "service_state": state,
                "pipe_alive": alive, "busy": job, "message": message, "last_ok": ok,
                "diagnostics": self._diagnose(alive)}

    def _diagnose(self, alive):
        """SEARCH2A: 서비스 판·검색 기능 진단 줄. 파이프가 없으면 묻지 않는다(읽기만, 실패해도 상태는 그대로)."""
        if not alive:
            return describe_service(None, "꺼져 있음")
        try:
            return describe_service(self._read_status())
        except Exception as exc:  # 진단 실패가 설정 화면을 막지 않게 한다.
            return describe_service(None, type(exc).__name__)

    def _start(self, job, func):
        with self._lock:
            if self._job:
                return {"ok": False, "code": "BUSY", "message": "이미 다른 작업을 진행 중입니다. 잠시 뒤 다시 시도해 주세요."}
            self._job, self._message, self._ok = job, "관리자 승인 창에서 '예'를 눌러 주세요.", None

        def run():
            try:
                ok, message = func()
            except Exception as exc:  # 설치 실패가 앱을 멈추지 않게 한다.
                ok, message = False, f"{type(exc).__name__}: {exc}"
            with self._lock:
                self._ok = bool(ok)
                self._message = message or ("완료했습니다." if ok else "완료하지 못했습니다. 관리자 승인을 거절했거나 정책으로 막혔을 수 있습니다.")
                self._job = None

        threading.Thread(target=run, name=f"index-service-{job}", daemon=True).start()
        return self.status()

    def command(self, action, payload=None):
        if action not in ACTIONS:
            return {"ok": False, "code": "INVALID_INPUT", "message": "지원하지 않는 명령입니다."}
        if action == "status":
            return self.status()
        if os.environ.get("DOCFIT_FORBID_REAL_DATA") == "1":
            return {"ok": False, "code": "FORBIDDEN", "message": "시험 중에는 서비스를 설치하거나 제거하지 않습니다."}
        if action == "install":
            return self._start("install", lambda: self._install())
        return self._start("uninstall", lambda: self._uninstall())
