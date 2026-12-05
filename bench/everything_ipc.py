"""BENCHEV2: Everything 1.4 IPC(WM_COPYDATA, QUERY2W / LIST2) 최소 클라이언트 — **이름 붙은 별도 인스턴스 전용**.

안전 규칙(사용자 지시 2026-12-04): 사용자가 쓰는 기본 Everything 에는 절대 질의·명령을 보내지 않는다.
- 인스턴스 이름이 비어 있으면 거절한다(기본 인스턴스 창 클래스 `EVERYTHING_TASKBAR_NOTIFICATION` 은 찾지 않는다).
- 찾은 창의 프로세스 번호가 우리가 띄운 프로세스와 같을 때만 쓴다.

구조체 배치는 Everything SDK(Everything.c / everything_ipc.h)와 같다.
- 요청 `EVERYTHING_IPC_QUERY2`: DWORD 7개(reply_hwnd, reply_copydata_message, search_flags, offset, max_results,
  request_flags, sort_type) + UTF-16 검색어 + NUL. COPYDATA dwData = 18(QUERY2W).
- 응답 `EVERYTHING_IPC_LIST2`: DWORD 5개(totitems, numitems, offset, request_flags, sort_type) + 항목마다
  (flags, data_offset) DWORD 2개. 항목 자료는 요청 비트 순서(NAME, PATH, FULL_PATH, EXTENSION, SIZE, DATE_CREATED,
  DATE_MODIFIED …)로 이어지며 글자열은 `DWORD 길이 + WCHAR[길이] + NUL`, 크기·날짜는 8바이트.
"""
from __future__ import annotations

import struct
import sys
import time
from dataclasses import dataclass

COPYDATA_QUERY2W = 18
WM_COPYDATA = 0x004A
WM_USER = 0x0400
IPC_IS_DB_LOADED = 401
IPC_GET_MAJOR, IPC_GET_MINOR, IPC_GET_REVISION, IPC_GET_BUILD = 0, 1, 2, 3

REQUEST_NAME = 0x01
REQUEST_PATH = 0x02
REQUEST_FULL_PATH = 0x04
REQUEST_EXTENSION = 0x08
REQUEST_SIZE = 0x10
REQUEST_DATE_CREATED = 0x20
REQUEST_DATE_MODIFIED = 0x40
ITEM_FOLDER = 0x01

SORT_NAME_ASCENDING = 1
SORT_PATH_ASCENDING = 3
SORT_SIZE_DESCENDING = 6
SORT_DATE_MODIFIED_DESCENDING = 14
SORTS = {"name": SORT_NAME_ASCENDING, "path": SORT_PATH_ASCENDING, "size": SORT_SIZE_DESCENDING,
         "date": SORT_DATE_MODIFIED_DESCENDING}

BASE_CLASS = "EVERYTHING_TASKBAR_NOTIFICATION"
FILETIME_EPOCH = 116444736000000000  # 1601→1970, 100ns


def instance_classes(instance: str) -> list[str]:
    """별도 인스턴스의 IPC 창 클래스 후보. 빈 이름(=사용자의 기본 인스턴스)은 거절."""
    if not instance or not instance.strip():
        raise ValueError("Everything 인스턴스 이름이 비어 있습니다(기본 인스턴스에는 질의하지 않습니다)")
    return [f"{BASE_CLASS}_({instance})", f"EVERYTHING_({instance})"]


def build_query2(reply_hwnd: int, reply_id: int, text: str, max_results: int, request_flags: int,
                 sort_type: int, search_flags: int = 0, offset: int = 0) -> bytes:
    head = struct.pack("<7I", reply_hwnd & 0xFFFFFFFF, reply_id, search_flags, offset, max_results,
                       request_flags, sort_type)
    return head + text.encode("utf-16-le") + b"\x00\x00"


@dataclass
class Item:
    name: str
    path: str
    is_dir: bool
    size: int | None = None
    mtime: float | None = None  # 유닉스 초

    @property
    def full(self) -> str:
        return self.path + "\\" + self.name if self.path else self.name


def parse_list2(data: bytes) -> tuple[int, list[Item]]:
    if len(data) < 20:
        raise ValueError(f"LIST2 머리가 짧습니다({len(data)}바이트)")
    tot, num, _off, flags, _sort = struct.unpack_from("<5I", data, 0)
    if 20 + num * 8 > len(data):
        raise ValueError("LIST2 항목 표가 잘렸습니다")
    items: list[Item] = []
    for i in range(num):
        iflags, doff = struct.unpack_from("<2I", data, 20 + i * 8)
        p = doff
        fields: dict[str, object] = {}

        def text() -> str:
            nonlocal p
            (n,) = struct.unpack_from("<I", data, p)
            p += 4
            s = data[p:p + n * 2].decode("utf-16-le", "replace")
            p += (n + 1) * 2
            return s

        for bit, key in ((REQUEST_NAME, "name"), (REQUEST_PATH, "path"), (REQUEST_FULL_PATH, "full"),
                         (REQUEST_EXTENSION, "ext")):
            if flags & bit:
                fields[key] = text()
        for bit, key in ((REQUEST_SIZE, "size"), (REQUEST_DATE_CREATED, "dc"), (REQUEST_DATE_MODIFIED, "dm")):
            if flags & bit:
                (v,) = struct.unpack_from("<q", data, p)
                p += 8
                fields[key] = v
        dm = fields.get("dm")
        mtime = (dm - FILETIME_EPOCH) / 1e7 if isinstance(dm, int) and dm > 0 else None
        size = fields.get("size")
        items.append(Item(str(fields.get("name", "")), str(fields.get("path", "")), bool(iflags & ITEM_FOLDER),
                          size if isinstance(size, int) and size >= 0 else None, mtime))
    return tot, items


class IpcClient:  # pragma: no cover - Windows 전용(실제 인스턴스가 있어야 함)
    """우리가 띄운 인스턴스 창 하나에만 질의한다."""

    def __init__(self, instance: str, owner_pid: int):
        if sys.platform != "win32":
            raise OSError("Windows 전용")
        import ctypes
        from ctypes import wintypes
        self.ct, self.wt = ctypes, wintypes
        self.instance, self.owner_pid = instance, owner_pid
        self.classes = instance_classes(instance)
        u = ctypes.WinDLL("user32", use_last_error=True)
        self.u = u
        LRESULT = ctypes.c_ssize_t
        self.WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        u.DefWindowProcW.restype = LRESULT
        u.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        u.SendMessageW.restype = LRESULT
        u.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        u.SendMessageTimeoutW.restype = LRESULT
        u.SendMessageTimeoutW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
                                          wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t)]
        u.FindWindowW.restype = wintypes.HWND
        u.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
        u.GetWindowThreadProcessId.restype = wintypes.DWORD
        u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        u.CreateWindowExW.restype = wintypes.HWND
        u.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                      ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND,
                                      wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
        u.PeekMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT,
                                   wintypes.UINT]
        u.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
        u.DispatchMessageW.restype = LRESULT
        u.DestroyWindow.argtypes = [wintypes.HWND]

        class COPYDATASTRUCT(ctypes.Structure):
            _fields_ = [("dwData", ctypes.c_size_t), ("cbData", wintypes.DWORD), ("lpData", ctypes.c_void_p)]

        class WNDCLASSW(ctypes.Structure):
            _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", self.WNDPROC), ("cbClsExtra", ctypes.c_int),
                        ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                        ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                        ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]

        self.CDS = COPYDATASTRUCT
        self.replies: dict[int, bytes] = {}
        self.next_id = 0x42455632  # "BEV2"

        def proc(hwnd, msg, wparam, lparam):
            if msg == WM_COPYDATA:
                cds = ctypes.cast(lparam, ctypes.POINTER(COPYDATASTRUCT)).contents
                self.replies[int(cds.dwData)] = ctypes.string_at(cds.lpData, cds.cbData)
                return 1
            return u.DefWindowProcW(hwnd, msg, wparam, lparam)

        self._proc = self.WNDPROC(proc)
        cls_name = f"BenchEv2Reply{owner_pid}"
        wc = WNDCLASSW()
        wc.lpfnWndProc = self._proc
        wc.lpszClassName = cls_name
        wc.hInstance = ctypes.windll.kernel32.GetModuleHandleW(None)
        u.RegisterClassW(ctypes.byref(wc))
        self.reply = u.CreateWindowExW(0, cls_name, "benchev2", 0, 0, 0, 0, 0, None, None, wc.hInstance, None)
        if not self.reply:
            raise OSError("응답 창을 만들지 못했습니다")
        self.target = None

    def find(self):
        for cls in self.classes:
            h = self.u.FindWindowW(cls, None)
            if h:
                pid = self.wt.DWORD()
                self.u.GetWindowThreadProcessId(h, self.ct.byref(pid))
                if pid.value == self.owner_pid:
                    self.target = h
                    return cls
        return None

    def _send(self, msg, wparam, lparam):
        out = self.ct.c_size_t()
        ok = self.u.SendMessageTimeoutW(self.target, msg, wparam, lparam, 0x0002, 5000, self.ct.byref(out))
        return out.value if ok else None

    def version(self) -> str:
        parts = [self._send(WM_USER, k, 0) for k in (IPC_GET_MAJOR, IPC_GET_MINOR, IPC_GET_REVISION, IPC_GET_BUILD)]
        return ".".join("?" if p is None else str(p) for p in parts)

    def db_loaded(self) -> bool:
        return bool(self._send(WM_USER, IPC_IS_DB_LOADED, 0))

    def query(self, text: str, max_results: int, sort: str = "name", timeout: float = 30.0,
              flags: int = REQUEST_NAME | REQUEST_PATH | REQUEST_SIZE | REQUEST_DATE_MODIFIED,
              offset: int = 0) -> tuple[int, list[Item]]:
        if self.target is None:
            raise OSError("인스턴스 창이 없습니다")
        self.next_id += 1
        rid = self.next_id
        buf = build_query2(int(self.reply), rid, text, max_results, flags, SORTS[sort], offset=offset)
        raw = self.ct.create_string_buffer(buf, len(buf))
        cds = self.CDS(COPYDATA_QUERY2W, len(buf), self.ct.cast(raw, self.ct.c_void_p))
        if not self.u.SendMessageW(self.target, WM_COPYDATA, int(self.reply), self.ct.addressof(cds)):
            raise OSError("WM_COPYDATA 질의가 거절되었습니다")
        msg = self.wt.MSG()
        deadline = time.perf_counter() + timeout
        while rid not in self.replies:
            while self.u.PeekMessageW(self.ct.byref(msg), None, 0, 0, 1):
                self.u.DispatchMessageW(self.ct.byref(msg))
            if rid in self.replies:
                break
            if time.perf_counter() > deadline:
                raise TimeoutError("Everything IPC 응답 시간 초과")
            time.sleep(0)
        return parse_list2(self.replies.pop(rid))

    def close(self):
        if self.reply:
            self.u.DestroyWindow(self.reply)
            self.reply = None
