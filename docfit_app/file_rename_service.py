"""파일이름 탭 서비스: 목록·미리보기·적용·되돌리기·규칙 세트.

경로는 이 서비스(호스트 메모리)만 들고 있고 화면에는 항목 id·이름·폴더만 보낸다.
목록은 파일 선택 창·폴더 선택·끌어놓기(호스트가 받은 경로)로만 늘어난다.
"""
from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path

from docfit_core.file_rename import (Entry, History, PlanStaleError, RuleError, build_plan, execute_plan,
                                     natural_key, undo, validate_rules)
from docfit_app import kept_json
from docfit_core.file_rename.check import EXECUTABLE_EXTS, LONG_PATH_WARN, MAX_PATH, _mark_conflicts, _plan_id, invalid_name_reason

MAX_ENTRIES = 10000
SYSTEM_DIRS = ("windows", "program files", "program files (x86)", "programdata", "$recycle.bin",
               "system volume information")
SORT_KEYS = ("name", "path", "size", "mtime", "ctime")
RULESET_NAME = re.compile(r"^[^\\/:*?\"<>|\x00-\x1f]{1,40}$")
DEFAULT_RULESETS = {
    "사진 촬영일+번호": [{"kind": "date", "source": "exif", "format": "YYYYMMDD", "position": "replace"},
                    {"kind": "number", "digits": 3, "sep": "_"}, {"kind": "ext_case", "mode": "lower"}],
    "결과 접미사 정리": [{"kind": "strip_result_suffix"}, {"kind": "cleanup"}],
    "공문서 파일명(날짜_부서_제목)": [{"kind": "template", "template": "{date}_{dept}_{title}", "dept": ""}],
}


class RenameServiceError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _hidden_or_system(path):
    try:
        attributes = getattr(os.lstat(path), "st_file_attributes", 0)
    except OSError:
        return True
    return bool(attributes & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM)) if hasattr(
        stat, "FILE_ATTRIBUTE_HIDDEN") else os.path.basename(path).startswith(".")


def _in_system_folder(path):
    parts = [part.casefold() for part in Path(path).parts[1:2]]
    return bool(parts) and parts[0] in SYSTEM_DIRS


class FileRenameService:
    def __init__(self, settings_root, *, dialogs=None, validate_path=None, settings=None):
        self.folder = Path(settings_root) / "file_rename"
        self.history = History(self.folder / "history.jsonl")
        self._dialogs = dialogs
        self._validate = validate_path or self._default_validate
        self._settings = settings
        self._lock = threading.RLock()
        self._entries = {}
        self._order = []
        self._plan = None
        self._last_run = None
        self._mru_path = self.folder / "replace_mru.json"
        self._date_options_path = self.folder / "date_options.json"

    # ── 경로 ──────────────────────────────────────────────────────────────
    @staticmethod
    def _default_validate(path, mode):
        """절대 경로, 링크·정션 없음, 존재."""
        if not isinstance(path, str) or not path or "\x00" in path or len(path) > 32767:
            raise RenameServiceError("RENAME_PATH_REJECTED", "경로를 확인해 주세요.")
        candidate = Path(path)
        if not candidate.is_absolute():
            raise RenameServiceError("RENAME_PATH_REJECTED", "경로를 확인해 주세요.")
        for part in (candidate, *candidate.parents):
            try:
                info = part.lstat()
            except OSError:
                continue
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                raise RenameServiceError("RENAME_PATH_REJECTED", "바로가기·연결 폴더 안의 파일은 바꿀 수 없습니다.")
        ok = candidate.is_dir() if mode == "directory" else candidate.is_file()
        if not ok:
            raise RenameServiceError("RENAME_PATH_REJECTED", "파일을 찾을 수 없습니다.")
        return str(candidate.resolve())

    def add_paths(self, paths, *, recursive=False, include_hidden=False, as_folder=False):
        """파일과 폴더 경로를 목록에 더한다(폴더는 펼침). 이미 있는 파일은 건너뛴다."""
        if not isinstance(paths, (list, tuple)):
            raise RenameServiceError("INVALID_INPUT", "추가할 파일 목록을 확인해 주세요.")
        skipped, files = [], []
        for raw in paths:
            try:
                is_dir = isinstance(raw, str) and os.path.isdir(raw)
                path = self._validate(raw, "directory" if is_dir else "open")
            except RenameServiceError as error:
                skipped.append(dict(path=str(raw)[:260], reason=str(error)))
                continue
            if is_dir and as_folder:
                files.append(path)
            elif is_dir:
                files.extend(self._walk(path, recursive, include_hidden, skipped))
            else:
                files.append(path)
        added = []
        with self._lock:
            known = {self._entries[i].path.casefold() for i in self._order}
            for path in files:
                if path.casefold() in known:
                    continue
                if _in_system_folder(path):
                    skipped.append(dict(path=path, reason="Windows·프로그램 폴더 안 파일은 바꾸지 않습니다."))
                    continue
                if not include_hidden and _hidden_or_system(path):
                    skipped.append(dict(path=path, reason="숨김·시스템 파일입니다."))
                    continue
                if len(self._order) >= MAX_ENTRIES:
                    skipped.append(dict(path=path, reason=f"목록은 {MAX_ENTRIES:,}개까지입니다."))
                    break
                try:
                    entry = Entry.from_path(path, uuid.uuid4().hex[:12])
                except OSError:
                    skipped.append(dict(path=path, reason="파일 정보를 읽지 못했습니다."))
                    continue
                self._entries[entry.id] = entry
                self._order.append(entry.id)
                known.add(path.casefold())
                added.append(entry.id)
            self._plan = None
        return dict(self.listing(), added=len(added), skipped=skipped[:50], skipped_count=len(skipped))

    def add_argument_paths(self, paths):
        """--rename 인자의 경로도 일반 추가와 동일한 경로 검증을 거친다."""
        return self.add_paths(paths)

    def _walk(self, root, recursive, include_hidden, skipped):
        found = []
        for folder, dirs, names in os.walk(root, followlinks=False):
            dirs[:] = sorted((d for d in dirs if include_hidden or not _hidden_or_system(os.path.join(folder, d))),
                             key=natural_key)
            for name in sorted(names, key=natural_key):
                path = os.path.join(folder, name)
                if os.path.islink(path):
                    continue
                found.append(path)
                if len(found) > MAX_ENTRIES:
                    skipped.append(dict(path=root, reason=f"폴더 안 파일이 {MAX_ENTRIES:,}개를 넘어 나머지는 뺐습니다."))
                    return found[:MAX_ENTRIES]
            if not recursive:
                break
        return found

    def _pick(self, purpose, mode, multiple):
        if self._dialogs is None:
            raise RenameServiceError("DIALOG_UNAVAILABLE", "파일 선택 창을 열 수 없습니다.")
        result = self._dialogs.select_files(uuid.uuid4().hex, purpose, mode, multiple)
        if result.get("cancelled"):
            return None
        return self._dialogs.resolve_selection(result["selection_id"], purpose)

    # ── 목록 ──────────────────────────────────────────────────────────────
    def _view(self, entry):
        return dict(id=entry.id, name=entry.name, folder=entry.folder, size=entry.size, mtime=entry.mtime,
                    ctime=entry.ctime, is_folder=entry.is_folder)

    def listing(self):
        with self._lock:
            return dict(ok=True, entries=[self._view(self._entries[i]) for i in self._order])

    def _ids(self, payload):
        ids = payload.get("ids")
        if not isinstance(ids, list) or not all(isinstance(i, str) and i in self._entries for i in ids):
            raise RenameServiceError("INVALID_INPUT", "항목을 확인해 주세요.")
        return ids

    def remove(self, payload):
        with self._lock:
            for item_id in self._ids(payload):
                self._order.remove(item_id)
                del self._entries[item_id]
            self._plan = None
        return self.listing()

    def clear(self):
        with self._lock:
            self._entries.clear()
            self._order.clear()
            self._plan = None
        return self.listing()

    def move(self, payload):
        delta = payload.get("delta")
        if delta not in (-1, 1):
            raise RenameServiceError("INVALID_INPUT", "이동 방향을 확인해 주세요.")
        with self._lock:
            ids = self._ids(payload)
            chosen = set(ids)
            order = self._order if delta < 0 else list(reversed(self._order))
            for index in range(1, len(order)):
                if order[index] in chosen and order[index - 1] not in chosen:
                    order[index - 1], order[index] = order[index], order[index - 1]
            self._order = order if delta < 0 else list(reversed(order))
        return self.listing()

    def sort(self, payload):
        key, reverse = payload.get("key", "name"), payload.get("reverse", False)
        if key not in SORT_KEYS or not isinstance(reverse, bool):
            raise RenameServiceError("INVALID_INPUT", "정렬 기준을 확인해 주세요.")
        getters = {"name": lambda e: natural_key(e.name), "path": lambda e: natural_key(e.path),
                   "size": lambda e: e.size, "mtime": lambda e: e.mtime, "ctime": lambda e: e.ctime}
        with self._lock:
            self._order.sort(key=lambda i: getters[key](self._entries[i]), reverse=reverse)
        return self.listing()

    # ── 미리보기·적용·되돌리기 ───────────────────────────────────────────
    def preview(self, payload):
        rules = payload.get("rules", [])
        overrides = payload.get("overrides") or {}
        excluded = payload.get("excluded") or []
        if not isinstance(overrides, dict) or not all(isinstance(k, str) and isinstance(v, str) and len(v) <= 255
                                                      for k, v in overrides.items()):
            raise RenameServiceError("INVALID_INPUT", "직접 고친 이름을 확인해 주세요.")
        if not isinstance(excluded, list):
            raise RenameServiceError("INVALID_INPUT", "제외 항목을 확인해 주세요.")
        with self._lock:
            entries = [self._entries[i] for i in self._order]
            try:
                on_conflict = "number" if payload.get("on_conflict") == "number" else "block"
                validate_rules(rules)
                plan = None
                if self._rust_preview_enabled() and not overrides and not excluded and on_conflict == "block":
                    try:
                        rust = self._run_rust_preview(entries, rules)
                        if rust is not None:
                            plan = self._plan_from_rust(entries, rust)
                    except Exception:
                        # Rust는 미리보기 가속 경로다. 실행·응답 오류는 기존 Python 계획기로 처리한다.
                        plan = None
                if plan is None:
                    plan = build_plan(entries, rules, overrides=overrides, excluded=excluded, on_conflict=on_conflict)
            except RuleError as error:
                raise RenameServiceError("RENAME_INVALID_RULE", str(error)) from None
            self._plan = plan
        items = [dict(id=i["id"], new_name=i["new_name"], status=i["status"], reason=i["reason"],
                      warnings=i["warnings"], overridden=i["overridden"]) for i in plan["items"]]
        return dict(ok=True, plan_id=plan["plan_id"], items=items, summary=plan["summary"])

    def _rust_preview_enabled(self):
        if self._settings is None:
            return True
        try:
            return self._settings.read().get("rust_rename_preview", True) is True
        except Exception:
            return False

    @staticmethod
    def _run_rust_preview(entries, rules):
        from .library_bridge import LibraryBridge
        bridge = LibraryBridge()
        if not bridge.available() or not bridge.executable.is_file():
            return None
        request = {"cmd": "rename_preview", "rules": rules, "on_conflict": "block", "overrides": {}, "excluded": [],
                   "entries": [dict(id=e.id, path=e.path, name=e.name, size=e.size, mtime=e.mtime,
                                    ctime=e.ctime, is_folder=e.is_folder) for e in entries],
                   "existing_paths": []}
        with tempfile.TemporaryDirectory(prefix="rename-preview-") as temp:
            path = Path(temp) / "request.json"
            path.write_text(json.dumps(request, ensure_ascii=False), encoding="utf-8")
            result = subprocess.run([str(bridge.executable), "--rename-preview-json", f"@{path}"],
                                    capture_output=True, text=True, encoding="utf-8", timeout=30,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if result.returncode != 0:
            raise RuntimeError("klib rename preview failed")
        response = json.loads(result.stdout)
        if not isinstance(response, dict) or not isinstance(response.get("items"), list):
            raise ValueError("invalid klib rename preview response")
        return response

    @staticmethod
    def _plan_from_rust(entries, response):
        rows = response["items"]
        if len(rows) != len(entries):
            raise ValueError("klib rename preview item count mismatch")
        items = []
        for entry, row in zip(entries, rows):
            if not isinstance(row, dict) or row.get("id") != entry.id:
                raise ValueError("klib rename preview item order mismatch")
            name = row.get("new_name")
            reason = row.get("reason") if row.get("status") == "invalid" else None
            if reason is None and not isinstance(name, str):
                raise ValueError("klib rename preview omitted a name")
            reason = reason or invalid_name_reason(name)
            item = dict(id=entry.id, old_path=entry.path, old_name=entry.name, new_name=name, new_path=None,
                        status="invalid" if reason else "ok", reason=reason,
                        warnings=sorted(set(row.get("warnings", []))), overridden=False,
                        fingerprint=list(entry.fingerprint()), is_folder=entry.is_folder)
            if reason:
                item["warnings"] = [w for w in item["warnings"] if w != "ext_changed"]
            else:
                item["new_path"] = os.path.join(entry.folder, name)
                if name == entry.name:
                    item["status"] = "unchanged"
                elif len(item["new_path"]) > MAX_PATH:
                    item.update(status="invalid", reason="경로가 너무 깁니다.", new_path=None)
                elif len(item["new_path"]) >= LONG_PATH_WARN:
                    item["warnings"].append("long_path")
                if not entry.is_folder:
                    old_ext, new_ext = entry.ext.lower(), os.path.splitext(name)[1].lower()
                    if old_ext != new_ext:
                        item["warnings"].append("ext_changed")
                    if old_ext in EXECUTABLE_EXTS or new_ext in EXECUTABLE_EXTS:
                        item["warnings"].append("executable")
            item["warnings"] = sorted(set(item["warnings"]))
            items.append(item)
        _mark_conflicts(items, os.path.lexists)
        summary = {status: 0 for status in ("ok", "unchanged", "conflict", "invalid", "skipped")}
        for item in items:
            summary[item["status"]] += 1
        summary["executables"] = sum("executable" in item["warnings"] for item in items if item["status"] == "ok")
        return dict(plan_id=_plan_id(items), items=items, summary=summary)

    def _check_apply(self, payload):
        plan = self._plan
        if plan is None or payload.get("plan_id") != plan["plan_id"]:
            raise RenameServiceError("RENAME_PLAN_STALE", "미리보기가 바뀌었습니다. 다시 확인해 주세요.")
        if plan["summary"]["executables"] and payload.get("confirm_executables") is not True:
            raise RenameServiceError("RENAME_CONFIRM", "실행 파일 이름 변경을 확인해 주세요.")
        if not plan["summary"]["ok"]:
            raise RenameServiceError("RENAME_NOTHING", "바꿀 항목이 없습니다.")
        return plan

    def apply(self, payload, *, cancelled=None, progress=None):
        with self._lock:
            plan = self._check_apply(payload)
            try:
                result = execute_plan(plan, self.history, cancelled=cancelled, progress=progress)
            except PlanStaleError as error:
                self._plan = None
                raise RenameServiceError("RENAME_PLAN_STALE", str(error)) from None
            self._refresh([d["id"] for d in result["done"]], {d["id"]: d["path"] for d in result["done"]})
            self._plan = None
            self._last_run = result["run_id"]
        self._prune()
        return dict(self.listing(), run_id=result["run_id"], done=len(result["done"]), failed=result["failed"],
                    skipped=len(result["skipped"]))

    def _check_undo(self, payload):
        run_id = payload.get("run_id") or self._last_run
        if not isinstance(run_id, str):
            raise RenameServiceError("RENAME_NO_HISTORY", "되돌릴 작업이 없습니다.")
        return run_id

    def undo(self, payload, *, cancelled=None, progress=None):
        run_id = self._check_undo(payload)
        try:
            result = undo(self.history, run_id, cancelled=cancelled, progress=progress)
        except KeyError:
            raise RenameServiceError("RENAME_NO_HISTORY", "되돌릴 작업을 찾지 못했습니다.") from None
        with self._lock:
            run = self.history.get(result["run_id"])
            moved = {item_id: item["current"] for item_id, item in (run or {}).get("items", {}).items()}
            self._refresh(list(moved), moved)
            if run_id == self._last_run:
                self._last_run = None
            self._plan = None
        return dict(self.listing(), run_id=result["run_id"], done=len(result["done"]), failed=result["failed"])

    def job_runner(self, op, payload):
        """JobManager.start용 runner(op: 'apply'|'undo'). 시작 전 검증 실패는 즉시 예외(job 미생성).
        취소는 깊이 묶음 사이에서만 확인한다: 이미 바뀐 이름은 유지, 나머지는 건너뜀(기록·되돌리기 일관)."""
        from .job_envelope import ProgressThrottle
        if op not in ("apply", "undo") or not isinstance(payload, dict):
            raise RenameServiceError("INVALID_INPUT", "작업 종류를 확인해 주세요.")
        with self._lock:
            if op == "apply":
                self._check_apply(payload)
            else:
                self._check_undo(payload)
        payload = dict(payload)

        def run(report, cancelled):
            throttle = ProgressThrottle(report)

            def progress(done, total):
                throttle({"stage": op, "file": done, "total": total,
                          "percent": 100 if not total else done * 100 / total})
            try:
                result = (self.apply if op == "apply" else self.undo)(payload, cancelled=cancelled, progress=progress)
            finally:
                throttle.flush()
            # 목록 전체(listing)는 큰 결과이므로 job 결과에서는 요약만 싣는다.
            summary = {k: result[k] for k in ("run_id", "done", "failed", "skipped") if k in result}
            if cancelled():
                summary["partial"] = {"success": summary.get("done", 0),
                                      "failed": len(summary.get("failed") or []),
                                      "skipped": summary.get("skipped", 0)}
            return summary
        return run

    def _refresh(self, ids, new_paths):
        """이름이 바뀐 목록 항목의 경로·시각을 새로 읽는다(같은 id 유지)."""
        for item_id in ids:
            if item_id not in self._entries or item_id not in new_paths:
                continue
            try:
                self._entries[item_id] = Entry.from_path(new_paths[item_id], item_id)
            except OSError:
                pass

    def history_list(self, payload):
        limit = payload.get("limit", 20)
        if not isinstance(limit, int) or not 1 <= limit <= 200:
            raise RenameServiceError("INVALID_INPUT", "개수를 확인해 주세요.")
        runs = []
        for run in self.history.runs(limit=limit):
            names = [os.path.basename(item["original"]) for item in run["items"].values()]
            runs.append(dict(id=run["id"], kind=run["kind"], when=run["when"], count=len(names),
                             first_name=names[0] if names else "", undone=run["undone"]))
        return dict(ok=True, runs=runs)

    def _prune(self):
        try:
            self.history.prune()
        except OSError:
            pass

    # ── 규칙 세트 ─────────────────────────────────────────────────────────
    def _ruleset_path(self):
        return self.folder / "rulesets.json"

    def _read_rulesets(self):
        """(규칙 세트, 상태). 상태는 ok(파일 없음 포함) · damaged · unreadable. 파일은 건드리지 않는다."""
        try:
            raw = self._ruleset_path().read_bytes()
        except FileNotFoundError:
            return dict(DEFAULT_RULESETS), "ok"
        except OSError:
            return dict(DEFAULT_RULESETS), "unreadable"
        try:
            data = json.loads(raw.decode("utf-8-sig"))
        except (ValueError, RecursionError):
            data = None
        if not isinstance(data, dict):
            return dict(DEFAULT_RULESETS), "damaged"
        # 세트 하나가 잘못돼도 나머지는 남긴다. 모르는 규칙 종류(새 버전이 쓴 것)는 모양만 맞으면 보존한다.
        good = {name: rules for name, rules in data.items()
                if isinstance(rules, list) and all(isinstance(rule, dict) for rule in rules)}
        return good, "ok" if len(good) == len(data) else "damaged"

    @staticmethod
    def _ruleset_warning(state):
        if state == "unreadable":
            return ("규칙 세트 파일(rulesets.json)을 열지 못해 기본 규칙만 보입니다. 파일은 그대로이며, "
                    "다시 열릴 때까지 저장하지 않습니다.")
        return "규칙 세트 파일(rulesets.json)의 일부 또는 전부를 읽지 못했습니다. 저장하면 먼저 원본 사본을 남깁니다."

    def _preserve_rulesets(self):
        """온전히 읽지 못한 원본을 사본으로 남기고 사본 이름을 돌려준다. 못 남기면 저장하지 않는다."""
        path = self._ruleset_path()
        copy = None
        try:
            data = path.read_bytes()
            fd, copy = tempfile.mkstemp(dir=self.folder,
                                        prefix=f"{path.name}.broken-{time.strftime('%Y%m%d-%H%M%S')}-")
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
        except OSError:
            if copy is not None and os.path.exists(copy):
                os.unlink(copy)
            raise RenameServiceError("RENAME_RULESETS_BACKUP_FAILED",
                                     "읽지 못한 규칙 세트 파일의 사본을 만들지 못해 저장하지 않았습니다.") from None
        return os.path.basename(copy)

    def _change_rulesets(self, change):
        """읽기→고치기→저장. 읽지 못한 파일은 덮어쓰지 않고, 손상된 파일은 사본을 남긴 뒤에만 저장한다."""
        with self._lock:
            data, state = self._read_rulesets()
            if state == "unreadable":
                raise RenameServiceError("RENAME_RULESETS_UNREADABLE",
                                         "규칙 세트 파일(rulesets.json)을 열지 못해 저장하지 않았습니다. 잠시 뒤 다시 시도해 주세요.")
            change(data)
            copy = self._preserve_rulesets() if state == "damaged" else None
            self._save_rulesets(data)
        result = dict(ok=True, rulesets=[dict(name=k, rules=v) for k, v in data.items()])
        if copy:
            result["warning"] = f"읽지 못한 원본 규칙 파일은 {copy} 이름으로 보관했습니다."
        return result

    @staticmethod
    def _put_ruleset(data, name, rules):
        if name not in data and len(data) >= 100:
            raise RenameServiceError("INVALID_INPUT", "규칙 세트는 100개까지 저장할 수 있습니다.")
        data[name] = rules

    def _save_rulesets(self, data):
        self.folder.mkdir(parents=True, exist_ok=True)
        fd, temp = tempfile.mkstemp(dir=self.folder, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(data, stream, ensure_ascii=False, indent=1)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp, self._ruleset_path())
        finally:
            if os.path.exists(temp):
                os.unlink(temp)

    def _rules_payload(self, rules):
        try:
            validate_rules(rules)
        except RuleError as error:
            raise RenameServiceError("RENAME_INVALID_RULE", str(error)) from None
        return rules

    def ruleset_export(self, payload):
        name = payload.get("name")
        data, state = self._read_rulesets()
        rules = data.get(name) if isinstance(name, str) else None
        if rules is None:
            if state != "ok":
                raise RenameServiceError("RENAME_RULESETS_UNREADABLE", self._ruleset_warning(state))
            raise RenameServiceError("INVALID_INPUT", "내보낼 규칙 세트를 찾지 못했습니다.")
        self._rules_payload(rules)
        return dict(ok=True, name=name, rules=rules, json=json.dumps(
            {"version": 1, "name": name, "rules": rules}, ensure_ascii=False, indent=2))

    def ruleset_import(self, payload):
        raw = payload.get("json")
        if not isinstance(raw, str) or len(raw) > 1_000_000:
            raise RenameServiceError("INVALID_INPUT", "규칙 JSON 파일을 확인해 주세요.")
        try:
            imported = json.loads(raw)
        except (ValueError, TypeError):
            raise RenameServiceError("INVALID_INPUT", "규칙 JSON 파일을 읽지 못했습니다.") from None
        if not isinstance(imported, dict) or imported.get("version") != 1:
            raise RenameServiceError("INVALID_INPUT", "지원하지 않는 규칙 JSON 형식입니다.")
        name = imported.get("name")
        if not isinstance(name, str) or not RULESET_NAME.fullmatch(name) or name != name.strip():
            raise RenameServiceError("INVALID_INPUT", "규칙 세트 이름은 40자 이내로 입력해 주세요.")
        rules = self._rules_payload(imported.get("rules"))
        return self._change_rulesets(lambda data: self._put_ruleset(data, name, rules))

    @staticmethod
    def _save_kept(path, value, state):
        """저장하지 못해도 이번 화면은 그대로 쓰게 하고, 응답에만 알린다."""
        try:
            kept_json.write(path, value, state=state, indent=1)
        except OSError:
            return dict(saved=False, warning=f"{path.name} 파일을 읽거나 쓰지 못해 저장하지 않았습니다.")
        return {}

    def replace_mru(self, action, payload):
        stored, state = kept_json.read(self._mru_path)
        values = [v for v in stored if isinstance(v, dict) and isinstance(v.get("find"), str)
                  and isinstance(v.get("to"), str)] if isinstance(stored, list) else []
        # 목록이 아니거나 못 쓰는 항목이 섞였으면 저장 전에 사본을 남긴다.
        if state == kept_json.OK and (not isinstance(stored, list) or len(values) != len(stored)):
            state = kept_json.DAMAGED
        values = values[:10]
        if action == "replace_mru_list":
            return dict(ok=True, values=values)
        find, to = payload.get("find"), payload.get("to")
        if not isinstance(find, str) or not isinstance(to, str) or len(find) > 255 or len(to) > 255:
            raise RenameServiceError("INVALID_INPUT", "최근 바꾸기 내용을 확인해 주세요.")
        pair = {"find": find, "to": to}
        values = [v for v in values if v != pair]
        values.insert(0, pair)
        values = values[:10]
        return dict(ok=True, values=values, **self._save_kept(self._mru_path, values, state))

    def date_options(self, action, payload):
        defaults = {"position": "none", "format": "YYYY.MM.DD", "delimiter": "_"}
        data, state = kept_json.read(self._date_options_path)
        if not isinstance(data, dict):
            if state == kept_json.OK:
                state = kept_json.DAMAGED
            data = {}
        if action == "date_options_get":
            res = dict(defaults)
            for k in defaults:
                if k in data and isinstance(data[k], str):
                    res[k] = data[k]
            return dict(ok=True, options=res)
        for k in ("position", "format", "delimiter"):
            if k in payload and isinstance(payload[k], str):
                data[k] = payload[k]
        return dict(ok=True, options=data, **self._save_kept(self._date_options_path, data, state))

    @staticmethod
    def set_sendto(enabled, *, sendto_dir=None, executable=None, shortcut_factory=None):
        """SendTo 바로가기를 만들거나 지운다. 레지스트리는 사용하지 않는다."""
        folder = Path(sendto_dir) if sendto_dir is not None else Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "SendTo"
        shortcut = folder / "파일명 일괄변경.lnk"
        if not enabled:
            try:
                shortcut.unlink()
            except FileNotFoundError:
                pass
            return dict(ok=True, enabled=False)
        if not executable:
            raise RenameServiceError("INVALID_INPUT", "앱 실행 파일 경로가 없습니다.")
        folder.mkdir(parents=True, exist_ok=True)
        try:
            if shortcut_factory is None:
                import win32com.client
                shell = win32com.client.Dispatch("WScript.Shell")
                link = shell.CreateShortCut(str(shortcut))
            else:
                link = shortcut_factory(str(shortcut))
            link.TargetPath = str(Path(executable).resolve())
            link.Arguments = '"--rename"'
            link.WorkingDirectory = str(Path(executable).resolve().parent)
            link.Description = "파일명 일괄변경에서 선택한 파일을 엽니다."
            link.Save()
        except Exception as error:
            raise RenameServiceError("SENDTO_FAILED", f"보내기 바로가기를 만들지 못했습니다: {error}") from None
        return dict(ok=True, enabled=True, path=str(shortcut))

    def rulesets(self, action, payload):
        if action == "ruleset_list":
            data, state = self._read_rulesets()
            result = dict(ok=True, rulesets=[dict(name=k, rules=v) for k, v in data.items()])
            if state != "ok":
                result["warning"] = self._ruleset_warning(state)
            return result
        name = payload.get("name")
        if not isinstance(name, str) or not RULESET_NAME.match(name) or name != name.strip():
            raise RenameServiceError("INVALID_INPUT", "규칙 세트 이름은 40자 이내로 입력해 주세요.")
        if action == "ruleset_save":
            self._rules_payload(payload.get("rules"))
            return self._change_rulesets(lambda data: self._put_ruleset(data, name, payload["rules"]))
        return self._change_rulesets(lambda data: data.pop(name, None))

    # ── 진입점 ────────────────────────────────────────────────────────────
    def command(self, action, payload=None):
        payload = payload if isinstance(payload, dict) else {}
        try:
            if action == "list":
                return self.listing()
            if action == "pick_files":
                paths = self._pick("rename_files", "open", True)
                return self.listing() if paths is None else self.add_paths(paths)
            if action == "add_argument_paths":
                paths = payload.get("paths")
                if not isinstance(paths, list) or len(paths) > MAX_ENTRIES:
                    raise RenameServiceError("INVALID_INPUT", "추가할 파일 목록을 확인해 주세요.")
                return self.add_argument_paths(paths)
            if action == "pick_folder":
                paths = self._pick("rename_folder", "directory", False)
                return self.listing() if paths is None else self.add_paths(
                    paths, recursive=payload.get("recursive") is True,
                    include_hidden=payload.get("include_hidden") is True,
                    as_folder=payload.get("as_folder") is True)
            if action == "remove":
                return self.remove(payload)
            if action == "clear":
                return self.clear()
            if action == "move":
                return self.move(payload)
            if action == "sort":
                return self.sort(payload)
            if action == "preview":
                return self.preview(payload)
            if action == "apply":
                return self.apply(payload)
            if action == "undo":
                return self.undo(payload)
            if action == "history":
                return self.history_list(payload)
            if action in ("ruleset_list", "ruleset_save", "ruleset_delete"):
                return self.rulesets(action, payload)
            if action == "ruleset_export":
                return self.ruleset_export(payload)
            if action == "ruleset_import":
                return self.ruleset_import(payload)
            if action in ("replace_mru_list", "replace_mru_add"):
                return self.replace_mru(action, payload)
            if action in ("date_options_get", "date_options_save"):
                return self.date_options(action, payload)
            raise RenameServiceError("NOT_AVAILABLE", "지원하지 않는 명령입니다.")
        except RenameServiceError as error:
            return dict(ok=False, code=error.code, message=str(error))
        except Exception as error:  # 선택 창 오류(ServiceError) 등: 화면에 이유만 보인다.
            code = getattr(error, "code", "RENAME_FAILED")
            return dict(ok=False, code=code, message=str(error) or "이름 바꾸기를 처리하지 못했습니다.")
