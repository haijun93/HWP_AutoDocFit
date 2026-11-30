"""작은 설정·기록 JSON 파일: 읽지 못한 내용을 기본값으로 덮어쓰지 않는다(SETFIX2 와 같은 원칙).

'파일 없음'은 정상이다. 열지 못한 파일은 쓰지 않고, 온전히 해석하지 못한 파일은 원본 사본을 남긴 뒤에만 바꾼다.
"""
from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path

MISSING, OK, DAMAGED, UNREADABLE = "missing", "ok", "damaged", "unreadable"


def read(path: Path):
    """(내용, 상태). 해석하지 못하면 내용은 None. UTF-8 BOM 은 읽는다. 파일은 건드리지 않는다."""
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None, MISSING
    except OSError:
        return None, UNREADABLE
    try:
        return json.loads(raw.decode("utf-8-sig")), OK
    except (ValueError, RecursionError):
        return None, DAMAGED


def _write_atomically(folder: Path, prefix: str, suffix: str, data: bytes) -> str:
    fd, temp = tempfile.mkstemp(dir=folder, prefix=prefix, suffix=suffix)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
    except OSError:
        os.unlink(temp)
        raise
    return temp


def write(path: Path, value, *, state: str, indent: int | None = None) -> None:
    """``state`` 는 방금 ``read`` 한 결과다. 쓰지 못하면(못 연 파일·사본 실패 포함) OSError."""
    if state == UNREADABLE:
        raise OSError(f"읽지 못한 파일은 덮어쓰지 않습니다: {path.name}")
    path.parent.mkdir(parents=True, exist_ok=True)
    if state == DAMAGED:
        _write_atomically(path.parent, f"{path.name}.broken-{time.strftime('%Y%m%d-%H%M%S')}-", "",
                          path.read_bytes())
    text = json.dumps(value, ensure_ascii=False, indent=indent)
    temp = _write_atomically(path.parent, f"{path.name}.", ".tmp", text.encode("utf-8"))
    try:
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
