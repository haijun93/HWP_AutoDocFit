"""타임머신 색인(SQLite). 파일 메타데이터만 저장하고 작업 시각 구간·일별 집계를 빠르게 돌려준다."""
from __future__ import annotations

import os
import re
import sqlite3
import threading
from datetime import date, datetime, timedelta
from functools import lru_cache
import unicodedata
from . import korean_query, name_query
from .rules import excluded_name

SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    id INTEGER PRIMARY KEY,
    key TEXT NOT NULL UNIQUE,
    path TEXT NOT NULL,
    root TEXT NOT NULL,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    size INTEGER NOT NULL,
    mtime REAL NOT NULL,
    ctime REAL NOT NULL,
    work_time REAL NOT NULL,
    flags TEXT NOT NULL DEFAULT '',
    cloud INTEGER NOT NULL DEFAULT 0,
    hidden INTEGER NOT NULL DEFAULT 0,
    seen INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS files_work_time ON files(work_time);
CREATE INDEX IF NOT EXISTS files_root ON files(root);
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS related_exclusions (left_path TEXT NOT NULL, right_path TEXT NOT NULL, PRIMARY KEY(left_path,right_path));
CREATE TABLE IF NOT EXISTS related_links (left_path TEXT NOT NULL, right_path TEXT NOT NULL, PRIMARY KEY(left_path,right_path));
"""
MAX_PAGE = 2000
# 빠른 C 수준 LIKE로 후보만 고른 뒤 Python 규칙(excluded_name)으로 확정한다. 10만 행 조회에서도 함수 호출을 피한다.
NOT_EXCLUDED = "(CASE WHEN name LIKE '%#ieeee%' THEN NOT tm_excluded(name) ELSE 1 END)"


# ── 이름 검색(QSYNTAX1·FOLDERQ2) ─────────────────────────────────────────
# 타임라인 목록·달력·시간대 막대의 이름 조건은 앱 '이름 찾기'와 같은 규칙(name_query)이다. 보통 입력은 낱말마다
# 이름이나 조사 폴더 아래 폴더 이름에 있으면 맞고(경로 일치, FOLDERQ1), 큰따옴표 입력은 구절 하나다.
# 이름에 직접 맞은 파일(1)이 앞, 경로 일치(2)가 뒤. 판정은 Python(tm_level) 하나로 하고, SQL에서는 C 수준
# LIKE(무늬마다 `%` 둘 — 되돌아가기 폭발이 없다)로 '맞을 수 있는' 행만 골라 Python 호출을 줄인다.
# 빠른 거르기는 늘 판정보다 넓어야 한다(시험: test_folderq2_timeline_path.PrefilterAgreesWithRuleTest).
#
# 기록할 때 이름·경로를 보고 두 임시 표에 골라 둔다(행마다 GLOB 로 찾으면 느리다).
# - tm_odd: LIKE 로 견줄 수 없는 저장 형태가 경로에 든 행 — 결합 기호·조합형 한글 자모(NFC 가 앞 글자와 합침),
#   NFC·casefold 뒤 ASCII·완성형 한글·한자가 되는 글자(ß·İ·ſ·K·ﬁ 등, 호환 한자; 유니코드 전체를 훑어 고른
#   범위). 거르지 않고 판정에 넘긴다.
# - tm_sep: 이름에 글자·숫자와 흔한 구분 기호(_STRIP) 밖의 기호가 든 행. 나머지 행은 이름에서 _STRIP 을 지우면
#   글자·숫자만 남으므로 비교형 일치를 '지운 이름에 비교형이 이어져 있다'로 좁힐 수 있다. tm_sep 행은 낱말의
#   글자 몇 개가 이름에 있는지로만 거른다.
_ODD_RANGES = ((0x0300, 0x036F), (0x1100, 0x11FF), (0xA960, 0xA97F), (0xD7B0, 0xD7FF), (0xF900, 0xFAFF),
               (0x2F800, 0x2FA1F), (0x00DF, 0x00DF), (0x0130, 0x0130), (0x0149, 0x0149), (0x017F, 0x017F),
               (0x037E, 0x037E), (0x1E9A, 0x1E9A), (0x1E9E, 0x1E9E), (0x1FEF, 0x1FEF), (0x212A, 0x212B),
               (0xFB00, 0xFB06))
_ODD = re.compile("[" + "".join(f"\\U{low:08x}-\\U{high:08x}" for low, high in _ODD_RANGES) + "]")
_ODD_ROW = "key IN (SELECT key FROM tm_odd)"
_SEP_ROW = "key IN (SELECT key FROM tm_sep)"
_STRIP = " _-.()[]"
_STRIPPED = "name"
for _char in _STRIP:
    _STRIPPED = f"replace({_STRIPPED}, '{_char}', '')"


def _has_sep(name):
    return any(not c.isalnum() and c not in _STRIP for c in name or "")


# 조사 폴더(root, path_key 꼴) 아래 상대 경로. 앞머리가 root 와 다르게 보이면(대소문자 등) 경로 전체(더 넓게).
_RELATIVE = "(CASE WHEN lower(substr(path, 1, length(root))) = root THEN substr(path, length(root) + 1) ELSE path END)"
_LIKE = "LIKE ? ESCAPE '\\'"


def _caseless(char):
    """LIKE(ASCII 만 대소문자 무시)로 견줘도 casefold 비교와 같은 글자: ASCII·완성형 한글·호환 자모·한자."""
    point = ord(char)
    return (point < 0x80 or 0xAC00 <= point <= 0xD7A3 or 0x3131 <= point <= 0x318E
            or 0x3400 <= point <= 0x9FFF)


def _escape(text):
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _exact_pattern(word):
    """``word``(NFC·casefold)가 글자 그대로 든 이름에 맞는 LIKE 무늬. 견줄 수 없으면 None."""
    if not word or not all(_caseless(c) for c in word):
        return None
    return f"%{_escape(word)}%"


def _name_filter(word):
    """비교형 일치(낱말 글자·숫자 사이에 공백·기호가 끼어도 맞음)이면 반드시 맞는 조건 ``(모든 행, tm_sep 밖 행)``.

    각각 (SQL 조각 목록, 값 목록). 앞 조건(글자 몇 개가 이름에 있다)은 값싸고, 뒤 조건(구분 기호를 지운 이름에
    비교형이 이어져 있다)은 비싸지만 좁다 — 앞 조건을 통과한 행만 뒤 조건을 본다. 기호뿐인 낱말은 글자 그대로.
    견줄 수 없는 글자가 있으면 None(거르지 않음).
    """
    form = korean_query.compact(word)
    if not form:
        pattern = _exact_pattern(word)
        return None if pattern is None else (([f"name {_LIKE}"], [pattern]), ([], []))
    if not all(_caseless(c) for c in form):
        return None
    chars = sorted(set(form), key=lambda c: (c.isascii(), c.isdigit(), form.index(c)))[:3]
    return (["name LIKE ?"] * len(chars), [f"%{c}%" for c in chars]), ([f"{_STRIPPED} LIKE ?"], [f"%{form}%"])


class _Variant:
    """해석한 질의 하나(원래 질의 또는 조사를 뗀 질의)의 SQL 조각."""

    def __init__(self, parsed):
        self.parsed = parsed
        self.searchable = parsed.searchable
        terms, _ = parsed._path_terms() if self.searchable else ([], None)
        # `;` 묶음이 2개 이상이면 경로 일치를 하지 않는다(FOLDERQ1 규칙, 퀵몽땅검색과 같다).
        self.path_ok = self.searchable and parsed.groups == 1 and bool(terms)
        # 이름 일치 후보: 낱말마다 이름에 있을 수 있다.
        filters = [f for f in (_name_filter(word) for word in parsed.words) if f]
        if filters:
            cheap = [s for (sql, _), _ in filters for s in sql]
            narrow = [s for _, (sql, _) in filters for s in sql]
            narrow_sql = f" AND ({_SEP_ROW} OR ({' AND '.join(narrow)}))" if narrow else ""
            self.name_sql = f"({_ODD_ROW} OR ({' AND '.join(cheap)}{narrow_sql}))"
            self.name_params = ([v for (_, values), _ in filters for v in values]
                                + [v for _, (_, values) in filters for v in values])
        else:
            self.name_sql, self.name_params = "1", []
        # 판정 없이 이름 일치로 확정: 보통 입력(제외·초성 없음)의 낱말이 모두 글자 그대로 이름에 있다.
        exact = [_exact_pattern(word) for word in parsed.words]
        self.sure_sql, self.sure_params = "0", []
        if not parsed.extended and parsed.words and not parsed.excludes and not parsed.initials and all(exact):
            self.sure_sql = f"({' AND '.join([f'name {_LIKE}'] * len(exact))} AND NOT {_ODD_ROW})"
            self.sure_params = exact
        # 경로 일치 후보: 낱말마다 조사 폴더 아래 상대 경로(폴더 이름 + 이름)에 글자 그대로 있고(경로 일치는
        # 낱말을 글자 그대로 본다), 이름에는 낱말이 다 들어 있지 않다(다 들어 있으면 이름 일치이거나 아예 아님).
        # 전체 경로 LIKE 를 먼저 보아 대부분의 행을 상대 경로 계산 없이 떨어뜨린다.
        self.path_sql, self.path_params = "0", []
        if self.path_ok:
            words = [term for kind, term in terms if kind == "word"]
            known = [p for p in (_exact_pattern(word) for word in words) if p]
            parts, params = [], []
            for pattern in known:
                parts.append(f"path {_LIKE} AND {_RELATIVE} {_LIKE}")
                params += [pattern, pattern]
            if known and len(known) == len(terms):
                parts.append(f"NOT ({' AND '.join([f'name {_LIKE}'] * len(known))})")
                params += known
            self.path_sql = f"(({' AND '.join(parts) or '1'}) OR {_ODD_ROW})"
            self.path_params = params

    def level(self, name, path, root, size, mtime):
        parsed = self.parsed
        if not self.searchable:
            return 0
        folded = unicodedata.normalize("NFC", name or "").casefold()
        parent = os.path.dirname(path or "")
        if parsed.matches(folded, is_dir=False, size=size, mtime=mtime, parent=parent):
            return 1
        if not self.path_ok or not parsed.matches_values(is_dir=False, size=size, mtime=mtime):
            return 0
        return 2 if parsed.matches_path(folded, is_dir=False, parent=parent, scope=root or "") else 0


class _Plan:
    def __init__(self, query, today):
        parsed = name_query.parse(query, today=(today.year, today.month, today.day))
        self.original = _Variant(parsed)
        relaxed = name_query.relaxed(parsed)
        self.relaxed = _Variant(relaxed) if relaxed is not None else None


@lru_cache(maxsize=16)
def _plan(query, today):
    return _Plan(query, today)


def _level(query, relaxed, name, path, root, size, mtime):
    plan = _plan(query, date.today())
    variant = plan.relaxed if relaxed and plan.relaxed is not None else plan.original
    return variant.level(name, path, root, size, mtime)


class _QuerySql:
    """SQL 조각(각각 (식, 값 목록)).

    ``any``: 이름·경로 일치 모두(WHERE). ``path_ok``: 경로 일치가 있을 수 있다. 그때 목록은 ``candidate``(WHERE,
    판정 없음)로 고르고 ``level``(SELECT, 0·1·2)로 나눈다.
    """

    def __init__(self, query, relaxed, variant):
        # CASE 로 순서를 못박는다: `(A AND NOT B) OR (... AND f())` 꼴은 SQLite 가 f 를 모든 행에 부른다(측정).
        call = "tm_level(?, ?, name, path, root, size, mtime)"
        head = [query, int(relaxed)]
        sure, names, paths = variant.sure_sql, variant.name_sql, variant.path_sql
        self.path_ok = variant.path_ok
        if variant.path_ok:
            self.any = (f"(CASE WHEN {sure} THEN 1 WHEN {names} OR {paths} THEN {call} > 0 ELSE 0 END)",
                        [*variant.sure_params, *variant.name_params, *variant.path_params, *head])
            self.candidate = (f"({sure} OR {names} OR {paths})",
                              [*variant.sure_params, *variant.name_params, *variant.path_params])
            self.level = (f"(CASE WHEN {sure} THEN 1 WHEN {names} OR {paths} THEN {call} ELSE 0 END)",
                          [*variant.sure_params, *variant.name_params, *variant.path_params, *head])
        else:
            self.any = (f"(CASE WHEN {sure} THEN 1 WHEN {names} THEN {call} = 1 ELSE 0 END)",
                        [*variant.sure_params, *variant.name_params, *head])


def path_key(path):
    return os.path.normcase(os.path.normpath(path)).casefold()


class Store:
    def __init__(self, path):
        self.path = os.fspath(path)
        if self.path != ":memory:":
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        self._db = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        # 제외 규칙은 Python 판정 하나로 통일한다(따옴표·공백 변형을 SQL LIKE로 나열하면 빠지는 경우가 생긴다).
        self._db.create_function("tm_excluded", 1, lambda name: int(excluded_name(name or "")), deterministic=True)
        self._db.create_function("tm_level", 7, _level)
        self._lock = threading.RLock()
        # 조사를 뗀 질의로 찾을지(원래 질의가 0건인지)를 자료가 바뀔 때까지 기억한다.
        self._generation = 0
        self._relaxed_cache = {}
        self._odd_ready = False  # tm_odd·tm_sep 을 아직 채우지 않았다(첫 이름 검색 때 한 번 훑는다)
        with self._lock:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA synchronous=NORMAL")
            self._db.execute("PRAGMA cache_size=-2000")  # 약 2MB
            self._db.executescript(SCHEMA)
            self._db.execute("CREATE TEMP TABLE IF NOT EXISTS tm_odd (key TEXT PRIMARY KEY) WITHOUT ROWID")
            self._db.execute("CREATE TEMP TABLE IF NOT EXISTS tm_sep (key TEXT PRIMARY KEY) WITHOUT ROWID")

    def close(self):
        with self._lock:
            self._db.close()

    def get_meta(self, key):
        with self._lock:
            row = self._db.execute("SELECT v FROM meta WHERE k = ?", (key,)).fetchone()
            return row["v"] if row else None

    def set_meta(self, key, value):
        with self._lock:
            self._db.execute("INSERT INTO meta(k, v) VALUES(?, ?) ON CONFLICT(k) DO UPDATE SET v = excluded.v",
                             (key, str(value)))

    # ── 쓰기(스캐너) ─────────────────────────────────────────────────────
    def known(self, root):
        """root 아래 색인된 파일: key → (size, mtime, ctime)."""
        with self._lock:
            rows = self._db.execute("SELECT key, size, mtime, ctime FROM files WHERE root = ?", (path_key(root),))
            return {row["key"]: (row["size"], row["mtime"], row["ctime"]) for row in rows}

    def upsert_many(self, rows):
        """rows: dict(path, root, name, kind, size, mtime, ctime, work_time, flags, cloud). 쓴 개수."""
        rows = [row for row in rows if not excluded_name(row.get("name") or row.get("path", ""))]
        if not rows:
            return 0
        with self._lock:
            self._generation += 1
            self._db.execute("BEGIN")
            try:
                self._db.executemany(
                    "INSERT INTO files(key, path, root, name, kind, size, mtime, ctime, work_time, flags, cloud) "
                    "VALUES(:key, :path, :root, :name, :kind, :size, :mtime, :ctime, :work_time, :flags, :cloud) "
                    "ON CONFLICT(key) DO UPDATE SET path=excluded.path, name=excluded.name, kind=excluded.kind, "
                    "size=excluded.size, mtime=excluded.mtime, ctime=excluded.ctime, work_time=excluded.work_time, "
                    "flags=excluded.flags, cloud=excluded.cloud",
                    [dict(row, key=path_key(row["path"]), root=path_key(row["root"]), flags=",".join(row["flags"]),
                          cloud=int(bool(row.get("cloud")))) for row in rows])
                if self._odd_ready:
                    self._mark_odd([(path_key(row["path"]), row["path"], row["name"]) for row in rows])
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise
        return len(rows)

    def delete_keys(self, keys):
        keys = list(keys)
        with self._lock:
            self._generation += 1
            self._db.execute("BEGIN")
            for start in range(0, len(keys), 500):
                chunk = keys[start:start + 500]
                self._db.execute(f"DELETE FROM files WHERE key IN ({','.join('?' * len(chunk))})", chunk)
                self._db.execute(f"DELETE FROM tm_odd WHERE key IN ({','.join('?' * len(chunk))})", chunk)
                self._db.execute(f"DELETE FROM tm_sep WHERE key IN ({','.join('?' * len(chunk))})", chunk)
            self._db.execute("COMMIT")
        return len(keys)

    def drop_root(self, root):
        with self._lock:
            self._generation += 1
            self._odd_ready = False
            self._db.execute("DELETE FROM tm_odd")
            self._db.execute("DELETE FROM tm_sep")
            return self._db.execute("DELETE FROM files WHERE root = ?", (path_key(root),)).rowcount

    def clear(self):
        with self._lock:
            self._generation += 1
            self._odd_ready = False
            self._db.execute("DELETE FROM tm_odd")
            self._db.execute("DELETE FROM tm_sep")
            self._db.execute("DELETE FROM files")
            self._db.execute("VACUUM")

    def hide(self, file_id, hidden=True):
        with self._lock:
            self._generation += 1
            return self._db.execute("UPDATE files SET hidden = ? WHERE id = ?", (int(hidden), file_id)).rowcount == 1

    def exclude_related(self, left, right, excluded=True):
        left, right = path_key(left), path_key(right)
        if left == right:
            raise ValueError("서로 다른 문서를 지정해 주세요.")
        left, right = sorted((left, right))
        with self._lock:
            if excluded:
                self._db.execute("INSERT OR IGNORE INTO related_exclusions VALUES(?,?)", (left, right))
                self._db.execute("DELETE FROM related_links WHERE left_path=? AND right_path=?", (left, right))
            else:
                self._db.execute("DELETE FROM related_exclusions WHERE left_path=? AND right_path=?", (left, right))
        return True

    def related_exclusions(self):
        with self._lock:
            rows = self._db.execute("SELECT left_path,right_path FROM related_exclusions").fetchall()
        return [tuple(row) for row in rows]

    def set_related_link(self, left, right, included=True):
        """사용자가 직접 추가한 연관 자료 쌍을 저장한다. 추가하면 같은 쌍의 '관련 없음'은 해제한다."""
        left, right = path_key(left), path_key(right)
        if left == right:
            raise ValueError("서로 다른 문서를 지정해 주세요.")
        left, right = sorted((left, right))
        with self._lock:
            if included:
                self._db.execute("INSERT OR IGNORE INTO related_links VALUES(?,?)", (left, right))
                self._db.execute("DELETE FROM related_exclusions WHERE left_path=? AND right_path=?", (left, right))
            else:
                self._db.execute("DELETE FROM related_links WHERE left_path=? AND right_path=?", (left, right))
        return True

    def related_links(self):
        with self._lock:
            rows = self._db.execute("SELECT left_path,right_path FROM related_links").fetchall()
        return [tuple(row) for row in rows]

    # ── 읽기(화면) ───────────────────────────────────────────────────────
    def _mark_odd(self, rows):
        """rows: (key, path, name). tm_odd·tm_sep 을 맞춘다(잠금 안에서 부른다)."""
        odd, sep, plain_odd, plain_sep = [], [], [], []
        for key, path, name in rows:
            (odd if _ODD.search(path or "") else plain_odd).append((key,))
            (sep if _has_sep(name) else plain_sep).append((key,))
        for table, add, remove in (("tm_odd", odd, plain_odd), ("tm_sep", sep, plain_sep)):
            if add:
                self._db.executemany(f"INSERT OR IGNORE INTO {table}(key) VALUES(?)", add)
            if remove:
                self._db.executemany(f"DELETE FROM {table} WHERE key = ?", remove)

    def _ensure_odd(self):
        with self._lock:
            if self._odd_ready:
                return
            self._db.execute("DELETE FROM tm_odd")
            self._db.execute("DELETE FROM tm_sep")
            cursor = self._db.execute("SELECT key, path, name FROM files")
            while True:
                batch = cursor.fetchmany(20000)
                if not batch:
                    break
                self._db.executemany("INSERT OR IGNORE INTO tm_odd(key) VALUES(?)",
                                     [(row[0],) for row in batch if _ODD.search(row[1] or "")])
                self._db.executemany("INSERT OR IGNORE INTO tm_sep(key) VALUES(?)",
                                     [(row[0],) for row in batch if _has_sep(row[2])])
            self._odd_ready = True

    @staticmethod
    def _filters(kinds=None, roots=None, extensions=None):
        where, params = ["hidden = 0", NOT_EXCLUDED], []
        if kinds:
            where.append(f"kind IN ({','.join('?' * len(kinds))})")
            params.extend(kinds)
        if roots:
            where.append(f"root IN ({','.join('?' * len(roots))})")
            params.extend(path_key(r) for r in roots)
        if extensions is not None:
            # 파일명에 점이 여러 개여도 맨 뒤 확장자로 판정한다.
            where.append("(" + (" OR ".join(["lower(name) LIKE ?"] * len(extensions)) or "0") + ")")
            params.extend("%." + str(ext).lower().lstrip(".") for ext in extensions)
        return where, params

    def _query_sql(self, query, kinds=None, roots=None, extensions=None):
        """이름 검색 조건(:class:`_QuerySql`). 검색어가 없으면 None.

        조사 대체(SEARCHQ2): 원래 질의가 같은 조건(조사 폴더·종류·확장자, 기간은 보지 않음)에서 이름·경로 일치
        모두 0건이고 조사를 뗄 낱말이 있으면 뗀 질의로 찾는다. 기간마다 달라지지 않게 목록·달력·막대가 같은 답을 쓴다.
        """
        if not query or not query.strip():
            return None
        self._ensure_odd()
        plan = _plan(query, date.today())
        original = _QuerySql(query, False, plan.original)
        if plan.relaxed is None or not plan.original.searchable:
            return original
        key = (query, tuple(kinds or ()), tuple(path_key(r) for r in roots or ()),
               None if extensions is None else tuple(extensions), date.today())
        with self._lock:
            cached = self._relaxed_cache.get(key)
            if cached is None or cached[0] != self._generation:
                where, params = self._filters(kinds, roots, extensions)
                where.append(original.any[0])
                found = self._db.execute(f"SELECT 1 FROM files WHERE {' AND '.join(where)} LIMIT 1",
                                         [*params, *original.any[1]]).fetchone()
                if len(self._relaxed_cache) > 64:
                    self._relaxed_cache.clear()
                cached = self._relaxed_cache[key] = (self._generation, found is None)
        return _QuerySql(query, True, plan.relaxed) if cached[1] else original

    def _where(self, kinds=None, roots=None, query=None, extensions=None):
        """_filters + 이름 검색 조건(경로 일치 포함)."""
        where, params = self._filters(kinds, roots, extensions)
        sql = self._query_sql(query, kinds, roots, extensions)
        if sql is not None:
            where.append(sql.any[0])
            params.extend(sql.any[1])
        return where, params

    _COLUMNS = "id, path, name, kind, size, mtime, ctime, work_time, flags, cloud"

    def range(self, start, end, *, kinds=None, roots=None, query=None, extensions=None, newest_first=True, limit=200, offset=0):
        """[start, end) 구간(유닉스 초)의 파일. 가상 스크롤용으로 limit·offset.

        이름 검색이면 이름에 직접 맞은 파일이 모두 앞, 폴더 이름으로 맞은 파일(``match: "path"``)이 뒤에 온다
        (각각 시간순). 기간을 시간순으로 한 번 훑으며 나누고, 이름 일치가 쪽을 채우면 바로 멈춘다(첫 쪽은 전처럼
        일찍 끝난다). 이름 일치가 모자라면 같은 훑기에서 모은 경로 일치로 채운다.
        """
        limit = max(1, min(int(limit), MAX_PAGE))
        offset = max(0, int(offset))
        order = "DESC" if newest_first else "ASC"
        where, params = self._filters(kinds, roots, extensions)
        where.insert(0, "work_time >= ? AND work_time < ?")
        params[:0] = [start, end]
        sql = self._query_sql(query, kinds, roots, extensions)
        tail = f"ORDER BY work_time {order}, id {order}"
        if sql is None or not sql.path_ok:
            if sql is not None:
                where.append(sql.any[0])
                params.extend(sql.any[1])
            with self._lock:
                rows = self._db.execute(f"SELECT {self._COLUMNS} FROM files WHERE {' AND '.join(where)} {tail} "
                                        f"LIMIT ? OFFSET ?", [*params, limit, offset]).fetchall()
            rows = [dict(row) for row in rows]
        else:
            need, named, via = offset + limit, [], []
            with self._lock:
                cursor = self._db.execute(
                    f"SELECT {self._COLUMNS}, {sql.level[0]} AS level FROM files "
                    f"WHERE {' AND '.join([*where, sql.candidate[0]])} {tail}",
                    [*sql.level[1], *params, *sql.candidate[1]])
                while len(named) < need:
                    batch = cursor.fetchmany(256)
                    if not batch:
                        break
                    for row in batch:
                        if row["level"] == 1:
                            named.append(row)
                            if len(named) >= need:
                                break
                        elif row["level"] == 2 and len(via) < need:
                            via.append(row)
                cursor.close()
            rows = [dict(row) for row in named] + [dict(row, match="path") for row in via]
            rows = rows[offset:offset + limit]
            for row in rows:
                row.pop("level", None)
        return [dict(row, flags=[f for f in row["flags"].split(",") if f], cloud=bool(row["cloud"])) for row in rows]

    def count(self, start, end, **filters):
        where, params = self._where(**filters)
        with self._lock:
            return self._db.execute(f"SELECT COUNT(*) FROM files WHERE work_time >= ? AND work_time < ? AND "
                                    f"{' AND '.join(where)}",
                                    [start, end, *params]).fetchone()[0]

    def day_counts(self, year, month, **filters):
        """그 달 날짜별 파일 수(지역 시각 기준) {일: {kind: 수, 'total': 수}}. 달력 히트맵용."""
        first = datetime(year, month, 1)
        after = (first + timedelta(days=32)).replace(day=1)
        where, params = self._where(**filters)
        sql = (f"SELECT CAST(strftime('%d', work_time, 'unixepoch', 'localtime') AS INTEGER) AS day, kind, COUNT(*) "
               f"FROM files WHERE work_time >= ? AND work_time < ? AND {' AND '.join(where)} "
               f"GROUP BY day, kind")
        result = {}
        with self._lock:
            for day, kind, count in self._db.execute(sql, [first.timestamp(), after.timestamp(), *params]):
                if not count:
                    continue
                bucket = result.setdefault(day, {"total": 0})
                bucket[kind] = count
                bucket["total"] += count
        return result

    def hour_density(self, start, end, **filters):
        """구간 안 시간대(0~23)별 파일 수 — 타임라인 옆 활동 밀도 막대."""
        where, params = self._where(**filters)
        sql = (f"SELECT CAST(strftime('%H', work_time, 'unixepoch', 'localtime') AS INTEGER), COUNT(*) FROM files "
               f"WHERE work_time >= ? AND work_time < ? AND {' AND '.join(where)} GROUP BY 1")
        with self._lock:
            rows = self._db.execute(sql, [start, end, *params]).fetchall()
        result = {}
        for hour, count in rows:
            if count:
                result[hour] = count
        return result

    def get(self, file_id):
        with self._lock:
            row = self._db.execute("SELECT * FROM files WHERE id = ?", (file_id,)).fetchone()
        return dict(row) if row and not excluded_name(row["name"]) else None

    def stats(self):
        with self._lock:
            sql_rows = self._db.execute("SELECT COUNT(*), MIN(work_time), MAX(work_time) FROM files WHERE hidden = 0 AND " + NOT_EXCLUDED).fetchone()
        return dict(files=sql_rows[0], first=sql_rows[1], last=sql_rows[2])

    def purge_excluded(self):
        """이전 버전에서 저장한 제외 대상 행도 조회 전에 제거한다."""
        with self._lock:
            rows = self._db.execute("SELECT key, path, name, mtime, size FROM files WHERE NOT " + NOT_EXCLUDED).fetchall()
            bad = [dict(row) for row in rows]
        if bad:
            self.delete_keys([row["key"] for row in bad])
        return bad
