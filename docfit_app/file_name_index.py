"""몽땅검색 '이름 찾기'에 kfind 파일명 색인 결과를 더한다(RTNAMES1).

본문 색인이 아직 안 끝난 새 파일·폴더도 이름으로 나오게 한다. 여기서 더하는 것은 '보태기'뿐이다.
색인 프로그램이 없거나 느리거나 실패하면 호출자는 본문 색인 결과를 그대로 쓴다.

파일 내용은 읽지 않는다. 크기·수정 시각은 결과 후보만 ``os.lstat`` 으로 확인한다(OneDrive 온라인 전용
파일을 내려받게 하지 않는다). 파일명 색인의 값은 비어 있거나(MFT 열거) 오래됐을 수 있어 쓰지 않는다.
"""
from __future__ import annotations

import logging
import os
import re
import stat
import threading
import time
import unicodedata

from docfit_core.path_utils import path_is_within
from docfit_core.timemachine import name_query
from docfit_core.timemachine.rules import EXT_KIND, Rules, excluded_name

BUDGET_SECONDS = 0.8        # 화면이 이보다 오래 기다리지 않는다.
QUERY_SECONDS = 0.5         # 그 가운데 파이프 조회에 쓸 수 있는 몫(모든 조사 폴더 합계)
CANDIDATES = 1000           # names_query 한 번의 상한(kfind names::MAX_LIMIT)
FOLDER_LIMIT = 50           # ContentSearchIndex.FOLDER_RESULT_LIMIT 와 같다.
_MOUNT_POINT = getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", 0xA0000003)
# 응답 없는 디스크 때문에 배경 스레드가 끝나지 않아도 계속 쌓이지 않게 한다.
_SLOTS = threading.BoundedSemaphore(4)


def _key(path):
    return os.path.normcase(os.path.abspath(path)).casefold()


def _plain(text):
    """kfind 질의 문법(``-``·``ext:``·``path:``·``;``·따옴표)으로 읽히지 않게 ASCII 기호를 뺀다.

    kfind 도 비교할 때 기호를 빼므로 결과가 줄지 않는다. 실제 이름 일치는 받은 뒤에 다시 본다.
    글자·숫자가 하나도 없으면 빈 문자열이다: kfind 는 그런 낱말을 글자 그대로 찾으므로 일부만 빼면 안 된다.
    """
    kept = "".join(c for c in text if c.isalnum() or not c.isascii())
    return kept if any(c.isalnum() for c in kept) else ""


def _term(word):
    """검색 낱말 하나를 kfind 질의 낱말로(SYMQUERY1). 보낼 것이 없으면 빈 문자열.

    기호만 있는 낱말은 따옴표로 감싸 그대로 보낸다(``;``가 묶음으로 갈리지 않는다). 이름에 올 수 없는
    ``"``·``\\``·``/`` 에서는 잘라 가장 긴 조각을, 제외 연산자로 읽히는 앞의 ``-``·``!`` 는 떼고 보낸다.
    """
    plain = _plain(word)
    if plain:
        return plain
    piece = max(re.split(r'["\\/]', word), key=len)
    piece = piece.lstrip("-!") or piece[:1]
    return f'"{piece}"' if piece else ""


def _outer_roots(roots):
    """다른 조사 폴더 안에 든 폴더는 한 번만 묻는다."""
    result = []
    for root in sorted((os.path.abspath(r) for r in roots), key=len):
        if not any(path_is_within(root, outer) for outer in result):
            result.append(root)
    return result


def _engine_alt(term):
    """``a|b``의 갈래·와일드카드를 kfind 낱말로. 빈 문자열이면 그 묶음은 서비스에서 거르지 않는다."""
    if not term.wild:
        return _term(term.text)
    # 공백·``;``·``|``는 낱말을 가르므로 '아무 글자 하나'로 넓힌다(받은 뒤 다시 본다).
    return re.sub(r'[\s;|"]', "?", term.text)


def _engine_terms(query):
    """서비스에 보낼 낱말. 여기서 빠진 조건은 받은 뒤에 거른다(제외·확장자)."""
    terms = [t for t in map(_term, query.words) if t]
    # 초성 무늬는 비교형(글자·숫자만)이라 그대로 보낸다. 서비스도 초성으로 찾는다(SEARCHQ1).
    terms += [term.text for term in query.initials]
    for group in query.any:
        alts = [_engine_alt(term) for term in group]
        if all(alts):
            terms.append("|".join(alts))
    # 이름 조건이 있으면 크기·날짜는 지금 파일의 속성으로 거른다(색인이 아직 값을 모르는 새 파일도 나온다).
    # 없으면 서비스에서 좁혀야 후보 상한에 걸리지 않는다.
    return terms or list(query.engine_values)


def _queries(query, root, extensions, folders):
    terms = " ".join(_engine_terms(query))
    for part in [root, *query.paths]:
        scope = "\\".join(filter(None, map(_plain, part.replace("/", "\\").split("\\"))))
        if scope:
            terms += f" path:{scope}"
    # 폴더는 크기·확장자 조건에 맞지 않는다.
    if folders and query.kind != "file" and not query.exts and not query.size:
        yield f"{terms} folder:"
    if extensions and query.kind != "folder":
        yield f"{terms} file: ext:{','.join(extensions)}"


class _Filter:
    def __init__(self, query, roots, extensions, kinds, start, end, seen):
        self.query, self.start, self.end = query, start, end
        self.roots = [os.path.abspath(r) for r in roots]
        self.rules = Rules(extensions=extensions, extra_extensions=extensions)
        self.extensions = sorted(
            ext for ext in {str(e).lower().lstrip(".") for e in extensions}
            if not kinds or EXT_KIND.get("." + ext) in kinds)
        self.folders = not kinds
        self.seen = set(seen)
        self._parents = {}      # 같은 폴더의 파일이 많아 폴더 판정은 한 번만 한다.

    def _allowed_parent(self, folder):
        """조사 폴더 안이고, 조사 폴더 아래 경로에 제외 폴더가 없는가."""
        allowed = self._parents.get(folder)
        if allowed is None:
            root = next((r for r in self.roots if path_is_within(folder, r)), None)
            allowed = root is not None
            if allowed:
                relative = os.path.relpath(folder, root)
                allowed = relative == "." or not any(map(self.rules.skip_dir, relative.split(os.sep)))
            self._parents[folder] = allowed
        return allowed

    def row(self, item):
        """파이프 항목 하나를 결과 줄로. 규칙에 걸리거나 지금 없는 파일이면 None."""
        raw, folder, is_dir = item.get("name"), item.get("dir"), item.get("is_dir") is True
        if not isinstance(raw, str) or not isinstance(folder, str) or not raw or not folder:
            return None
        name = unicodedata.normalize("NFC", raw)
        if excluded_name(name):
            return None
        # FOLDERQ1: 이름 일치가 아니면 경로 일치(낱말 일부가 조사 폴더 아래 폴더 이름에만 있음)인지 본다.
        path_match = not self.query.matches_name(name.casefold(), is_dir=is_dir, parent=folder)
        if path_match and not self.query.matches_path(
                name.casefold(), is_dir=is_dir, parent=folder,
                scope=next((r for r in self.roots if path_is_within(folder, r)), "")):
            return None
        parent = os.path.abspath(folder.rstrip("\\") + "\\")
        path = os.path.join(parent, raw)
        key = _key(path)
        extension = os.path.splitext(name)[1].lower().lstrip(".")
        if key in self.seen or (not is_dir and extension not in self.extensions) or not self._allowed_parent(parent):
            return None
        try:
            info = os.lstat(path)       # 속성만 읽는다.
        except (OSError, ValueError):
            return None                 # 색인에는 있지만 지워졌거나 볼 수 없는 항목
        attributes = getattr(info, "st_file_attributes", 0)
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_reparse_tag", 0) == _MOUNT_POINT:
            return None                 # 링크·정션은 조사 폴더 밖을 가리킬 수 있다.
        if stat.S_ISDIR(info.st_mode) != is_dir:
            return None
        if self.rules.skip_dir(name, attributes) if is_dir else self.rules.skip_file(name, attributes):
            return None
        if self.start is not None and info.st_mtime < self.start:
            return None
        if self.end is not None and info.st_mtime >= self.end:
            return None
        if not self.query.matches_values(is_dir=is_dir, size=info.st_size, mtime=info.st_mtime):
            return None
        self.seen.add(key)
        if is_dir:
            row = {"path": path, "name": name, "size": None, "mtime": info.st_mtime,
                   "extension": "", "is_dir": True, "kind": "folder"}
            files = item.get("files")
            if type(files) is int and files >= 0:
                row["file_count"] = files     # 서비스가 센 폴더 안 파일 수(FOLDERQ1, 새 서비스만)
        else:
            row = {"path": path, "name": name, "size": info.st_size, "mtime": info.st_mtime, "extension": extension}
        if path_match:
            row["match"] = "path"
        return row


def _collect(ask, query, accept, deadline, query_deadline, rows):
    """조사 폴더마다 묻고 ``rows`` 에 담는다. 반환: 'ok'·'partial'·'unavailable'·'outdated'."""
    state = "ok"
    answered = False
    try:
        for root in _outer_roots(accept.roots):
            for text in _queries(query, root, accept.extensions, accept.folders):
                remaining = query_deadline - time.monotonic()
                if remaining <= 0:
                    return "partial" if answered else "unavailable"
                response = ask(text, remaining)
                items = response["items"]
                # 옛 서비스는 확장 문법을 낱말로 읽어 답이 틀릴 수 있다.
                if query.needs_syntax and response.get("syntax", 0) < name_query.SYNTAX_VERSION:
                    return "outdated"
                answered = True
                if response.get("total", len(items)) > len(items):
                    state = "partial"   # 최근에 바뀐 순으로 앞의 것만 받았다.
                for item in items:
                    if time.monotonic() >= deadline:
                        return "partial"
                    row = accept.row(item)
                    if row is not None:
                        rows.append(row)
    except Exception as exc:  # 없음·시간 초과·색인 준비 중·응답 형식 오류 모두 '보태지 못함'
        logging.getLogger(__name__).debug("파일명 색인 조회 실패: %s", exc)
        return "partial" if answered else "unavailable"
    return state


def search(ask, query, *, roots, extensions, kinds=None, start=None, end=None, seen_paths=(),
           budget=BUDGET_SECONDS, query_budget=QUERY_SECONDS):
    """파일명 색인에서 보탤 줄과 상태를 돌려준다. ``budget`` 초 안에 반드시 돌아온다.

    ``ask(text, timeout)`` 은 kfind ``names_query`` 응답(``items``·``total``)을 준다.
    상태: ok · partial(일부만) · unavailable(조회 못함, '0건'이 아니다) · outdated(옛 서비스라 쓰지 않음)
    · skipped(묻지 않음).
    """
    query = name_query.parse(query)
    # 조사 폴더가 없으면 드라이브 전체로 넓히지 않는다.
    if not roots or not query.searchable or not (query.extended or query.excludes or query.initials or any(map(_term, query.words))):
        return [], "skipped"
    if not _SLOTS.acquire(blocking=False):
        return [], "unavailable"
    rows, outcome = [], []
    started = time.monotonic()

    def run():
        try:
            accept = _Filter(query, roots, extensions, kinds, start, end, map(_key, seen_paths))
            outcome.append(_collect(ask, query, accept, started + budget * 0.9,
                                    started + min(query_budget, budget), rows))
        except Exception:
            logging.getLogger(__name__).warning("파일명 색인 결과 처리 실패", exc_info=True)
        finally:
            _SLOTS.release()

    worker = threading.Thread(target=run, name="file-name-index", daemon=True)
    worker.start()
    worker.join(budget)
    if worker.is_alive() or not outcome:
        return [], "unavailable"
    return rows, outcome[0]


def merge(base, extra, limit):
    """폴더 먼저, 각각 이름순. 보탤 것이 없으면 본문 색인 결과를 그대로 둔다.

    FOLDERQ1: 경로 일치(``match == "path"``)는 이름 일치 뒤에 둔다(그 안에서 폴더 먼저, 이름순).
    """
    if not extra:
        return base
    rows = [*base, *extra]

    def by_name(row):
        return row["name"].casefold()

    named = [r for r in rows if r.get("match") != "path"]
    folders = sorted((r for r in named if r.get("is_dir")), key=by_name)[:min(FOLDER_LIMIT, limit)]
    files = sorted((r for r in named if not r.get("is_dir")), key=by_name)
    path_rows = sorted((r for r in rows if r.get("match") == "path"), key=lambda r: (not r.get("is_dir"), by_name(r)))
    return folders + [*files, *path_rows][:max(0, limit - len(folders))]
