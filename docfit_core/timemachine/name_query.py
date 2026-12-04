"""파일 이름 검색 문법의 앱 쪽 해석(QSYNTAX1).

색인 서비스·퀵몽땅검색·통합 검색은 ``kfind/core/src/name_syntax.rs``를 쓴다. 뜻을 바꾸면 두 곳과 공용 사례표
``tests/fixtures/name_query_cases.json``을 함께 고친다.

확장 문법(와일드카드·``a|b``·``size:``·``dm:``·``ext:``·``path:``·따옴표 등)이 없는 입력은 전처럼 공백으로 나눈
낱말로 찾는다. 낱말은 색인 서비스와 같은 비교형(NFC·casefold 뒤 글자·숫자만)끼리 견주므로 띄어쓰기·괄호·밑줄이
달라도 맞는다(SEARCHDEC1: ``주민참여예산편성`` → ``주민참여예산 편성 보고``, ``기본계획案`` → ``기본계획(案)``).
글자·숫자가 없는 낱말(``&``)만 글자 그대로 찾는다. ``-낱말``·``!낱말``은 확장 문법이 없어도 그 낱말이 이름에 든 항목을 뺀다(QMINUS1,
퀵몽땅검색과 같은 뜻). ``-``·``!`` 하나만 있는 낱말은 같은 묶음에 다른 이름 낱말·제외 낱말이 있으면 입력 중인
연산자로 보고 무시하고, 없으면 그 글자를 찾는다(SYMQUERY1).

초성 무늬 낱말(``ㅂㄱㅅ``·``보고ㅅ``)은 이름 비교형에서 초성으로 찾는다. 결과가 0건이면 호출자가 :func:`relaxed`
(조사를 뗀 질의)로 다시 찾는다(SEARCHQ2, :mod:`korean_query`).
"""
from __future__ import annotations

import copy
from datetime import date, datetime, timedelta
import functools
import math
import re
import unicodedata

from . import korean_query

ERROR_HEAD = "검색 문법: "
VALUE_GUIDE = "크기·날짜를 모르는 항목은 제외(폴더는 크기 없음)"
OUTDATED_SERVICE = ("검색 문법: 색인 서비스가 예전 버전이라 와일드카드·(a|b)·size:·dm: 를 처리하지 못합니다. "
                    "설정에서 색인 서비스를 새 버전으로 다시 설치해 주세요.")
SYNTAX_VERSION = 2

UNSUPPORTED = frozenset(
    "regex content ansicontent utf8content utf16content utf16lecontent utf16becontent case nocase wholeword "
    "nowholeword ww wfn nowfn wholefilename wildcards nowildcards diacritics nodiacritics ascii utf8 nopath "
    "startwith endwith parent infolder nosubfolders parents depth len attrib attributes da dateaccessed dr daterun "
    "rc recentchange runcount type child childcount childfilecount childfoldercount empty dupe sizedupe "
    "namepartdupe attribdupe dadupe dcdupe dmdupe root shell fsi filelist frn width height dimensions orientation "
    "bitdepth title artist album comment genre track year count sort audio video pic doc exe zip re".split())
_KNOWN = UNSUPPORTED | {"ext", "path", "file", "folder", "dir", "size", "dm", "datemodified", "dc", "datecreated"}
_UNITS = {"": 1, "b": 1, "k": 1 << 10, "kb": 1 << 10, "m": 1 << 20, "mb": 1 << 20, "g": 1 << 30, "gb": 1 << 30,
          "t": 1 << 40, "tb": 1 << 40}


class _Error(Exception):
    pass


def _fold(text):
    return unicodedata.normalize("NFC", text).casefold()


@functools.lru_cache(maxsize=256)
def _loose(word):
    """낱말 → 이름에서 찾을 정규식(SEARCHDEC1). 색인 서비스(``kfind_core::fold``)처럼 비교형(NFC·casefold 뒤
    글자·숫자만)끼리 부분 일치한다: 낱말의 글자·숫자 사이에 이름의 공백·기호(``[\\W_]``)가 끼어도 맞다.
    이름마다 비교형을 따로 만들지 않아도 된다. 글자·숫자가 없는 낱말(``&``·``-``)은 None(글자 그대로 찾는다)."""
    form = korean_query.compact(word)
    return re.compile(r"[\W_]*".join(map(re.escape, form))) if form else None


def _word_in(word, text):
    """``word``·``text``는 NFC·casefold. 비교형 일치, 기호뿐인 낱말은 글자 그대로."""
    pattern = _loose(word)
    return word in text if pattern is None else pattern.search(text) is not None


# 낱말은 (글자, 따옴표 안인가) 목록이다.
def _tokens(group):
    tokens, current, quoted = [], [], False
    for char in group:
        if char == '"':
            quoted = not quoted
        elif char.isspace() and not quoted:
            if current:
                tokens.append(current)
            current = []
        else:
            current.append((char, quoted))
    if current:
        tokens.append(current)
    merged = []
    for token in tokens:
        if merged and (merged[-1][-1] == ("|", False) or token[0] == ("|", False)):
            merged[-1] = merged[-1] + token
        else:
            merged.append(token)
    return merged


def _groups(query):
    """``;`` 묶음. 따옴표 안과 ``ext:hwp;pdf``의 ``;``는 가르지 않는다."""
    groups, current, token, quoted = [], [], [], False
    for index, char in enumerate(query):
        if char == '"':
            quoted = not quoted
        elif not quoted and char.isspace():
            token = []
        elif not quoted and char == ";":
            following = query[index + 1:index + 2]
            if not ("".join(token[:4]).lower() == "ext:" and following and not following.isspace() and following != ";"):
                groups.append("".join(current))
                current, token = [], []
                continue
        current.append(char)
        if char != '"' and not (char.isspace() and not quoted):
            token.append(char)
    groups.append("".join(current))
    return groups


def _text(token):
    return "".join(c for c, _ in token)


def _bare(token, char):
    return (char, False) in token


def _operator(token):
    """앞머리 ``이름:``. ``(소문자 이름, 값 낱말)`` 또는 None."""
    if (":", False) not in token:
        return None
    colon = token.index((":", False))
    head = token[:colon]
    if not head or not all(not q and c.isascii() and c.isalnum() for c, q in head):
        return None
    return _text(head).lower(), token[colon + 1:]


def _is_wild(token):
    return (_bare(token, "*") or _bare(token, "?")) and any(c not in "*?" for c, _ in token)


def _split(token, chars, bare_only=False):
    parts = [[]]
    for char, quoted in token:
        if char in chars and not (bare_only and quoted):
            parts.append([])
        else:
            parts[-1].append((char, quoted))
    return parts


def _spaced_group(tokens):
    """``(a b|c)``처럼 공백이 든 괄호 묶음."""
    def depth(token):
        return sum(1 if c == ("(", False) else -1 if c == (")", False) else 0 for c in token)

    for i, token in enumerate(tokens):
        head = next((c for c in token if c not in (("-", False), ("!", False))), None)
        opened = depth(token)
        if head != ("(", False) or opened <= 0:
            continue
        for j in range(i + 1, len(tokens)):
            opened += depth(tokens[j])
            if opened <= 0:
                if any(_bare(t, "|") for t in tokens[i:j + 1]):
                    return True
                break
    return False


def _bytes(text):
    match = re.fullmatch(r"([0-9][0-9.]*)([a-z]*)", text.strip().lower())
    if not match or match[2] not in _UNITS or match[1].count(".") > 1:
        raise ValueError(text)
    return float(match[1]) * _UNITS[match[2]]


def _comparison(value):
    for op in (">=", "<=", ">", "<", "="):
        if value.startswith(op):
            return op, value[len(op):]
    return "", value


def _size(value):
    op, rest = _comparison(value.strip())
    low, high = 0, math.inf
    separator = ".." if ".." in rest else "-" if "-" in rest else None
    if separator:
        if op:
            raise ValueError(value)
        first, last = rest.split(separator, 1)
        return math.ceil(_bytes(first)), math.floor(_bytes(last))
    number = _bytes(rest)
    if op == ">":
        low = math.floor(number) + 1
    elif op == ">=":
        low = math.ceil(number)
    elif op == "<":
        high = math.ceil(number) - 1
    elif op == "<=":
        high = math.floor(number)
    else:
        low, high = math.ceil(number), math.floor(number)
    return low, high


def _month(year, month):
    year, month = year + (month - 1) // 12, (month - 1) % 12 + 1
    return date(year, month, 1)


def _period(value, today):
    """날짜·기간 낱말 → ``[시작일, 끝일)``."""
    word = "".join(value.split()).lower()
    monday = today - timedelta(days=today.weekday())
    day, week = timedelta(days=1), timedelta(days=7)

    def year(y):
        return date(y, 1, 1), date(y + 1, 1, 1)

    def month(y, m):
        return _month(y, m), _month(y, m + 1)

    named = {
        ("today", "오늘"): lambda: (today, today + day),
        ("yesterday", "어제"): lambda: (today - day, today),
        ("thisweek", "이번주", "금주"): lambda: (monday, monday + week),
        ("lastweek", "지난주", "전주"): lambda: (monday - week, monday),
        ("thismonth", "이번달", "이달", "금월"): lambda: month(today.year, today.month),
        ("lastmonth", "지난달", "전월"): lambda: month(today.year, today.month - 1),
        ("thisyear", "올해", "금년"): lambda: year(today.year),
        ("lastyear", "작년", "지난해", "전년"): lambda: year(today.year - 1),
    }
    for names, build in named.items():
        if word in names:
            return build()
    match = (re.fullmatch(r"([0-9]{4})([0-9]{2})([0-9]{2})?", word)
             or re.fullmatch(r"([0-9]{4})(?:[-/.]([0-9]{1,2}))?(?:[-/.]([0-9]{1,2}))?", word))
    if not match:
        raise ValueError(value)
    y, m, d = (int(part) if part else None for part in match.groups())
    if not 1601 <= y <= 2999 or (m is not None and not 1 <= m <= 12):
        raise ValueError(value)
    if m is None:
        return year(y)
    if d is None:
        return month(y, m)
    start = date(y, m, d)       # 없는 날짜는 ValueError
    return start, start + day


def _modified(value, today):
    op, rest = _comparison(value.strip())
    if ".." in rest:
        if op:
            raise ValueError(value)
        first, last = rest.split("..", 1)
        return _period(first, today)[0], _period(last, today)[1]
    start, end = _period(rest, today)
    return {">": (end, None), ">=": (start, None), "<": (None, start), "<=": (None, end)}.get(op, (start, end))


def _timestamp(day):
    """지역 날짜가 시작하는 시각. 바꿀 수 없는 먼 과거는 UTC로 센다."""
    try:
        return datetime(day.year, day.month, day.day).timestamp()
    except (OverflowError, OSError, ValueError):
        return (day - date(1970, 1, 1)).days * 86400.0


class _Term:
    """낱말(부분 일치) 또는 와일드카드(이름 전체 일치)."""

    def __init__(self, text, wild=False):
        self.text, self.wild = _fold(text), wild
        self.pattern = re.compile(
            "".join(".*" if c == "*" else "." if c == "?" else re.escape(c) for c in self.text), re.S) if wild else None

    def __call__(self, name):
        return bool(self.pattern.fullmatch(name)) if self.wild else _word_in(self.text, name)


class NameQuery:
    def __init__(self):
        self.words = []             # 이름에 모두 들어 있어야 하는 낱말(casefold)
        self.excludes = []          # _Term: 하나라도 맞으면 뺀다
        self.any = []               # [[_Term]]: 묶음마다 하나라도
        self.paths = []             # 조상 폴더 이름에 들어 있어야 하는 낱말
        self.exts = []              # [set]: 묶음마다 그 가운데 하나
        self.size = None            # (lo, hi) 바이트
        self.modified = None        # (lo, hi) 초, [lo, hi)
        self.kind = None            # "file" | "folder"
        self.engine_values = []     # 색인 서비스에 그대로 보낼 size:·dm:
        self.initials = []          # korean_query.Initials: 이름 비교형에 모두 맞아야 한다(SEARCHQ2)
        self.groups = 1             # `;` 묶음 수. 2개 이상이면 조사 대체 검색을 하지 않는다.
        self.error = None
        self.extended = False       # 전처럼 낱말만 보는 입력이 아니다
        self.lone = []              # 해석 중에만: 이 묶음의 `-`·`!` 하나만 있는 낱말
        self.plain_excluded = False  # 해석 중에만: 이 묶음에 낱말 제외(`-낱말`)가 있다
        self.needs_syntax = False   # 옛 색인 서비스의 답을 믿을 수 없다

    def _word_tests(self):
        """낱말마다 '이름에 있는가' 판정 함수(질의마다 한 번 만든다. 이름이 많을 때 낱말마다 다시 찾지 않게)."""
        key = tuple(self.words)
        cached = self.__dict__.get("_tests")
        if cached is None or cached[0] != key:
            tests = []
            for word in key:
                pattern = _loose(word)
                # 기호뿐인 낱말은 글자 그대로(`a in b` == `b.__contains__(a)`).
                tests.append(pattern.search if pattern is not None else (lambda text, w=word: w in text))
            cached = self.__dict__["_tests"] = (key, tests)
        return cached[1]

    @property
    def searchable(self):
        return not self.error and bool(self.words or self.initials or self.excludes or self.any or self.paths
                                       or self.exts or self.size or self.modified or self.kind)

    def matches_name(self, name, *, is_dir, parent=""):
        """이름·확장자·종류·경로 조건. ``name``은 NFC·casefold. 낱말은 비교형으로 견준다(SEARCHDEC1)."""
        for found in self._word_tests():
            if not found(name):
                return False
        if any(term(name) for term in self.excludes):
            return False
        if self.initials:
            folded = korean_query.compact(name)
            if not all(term(folded) for term in self.initials):
                return False
        if not self.extended:
            return True
        if self.kind and (self.kind == "folder") != is_dir:
            return False
        if self.exts:
            stem, dot, ext = name.rpartition(".")
            if is_dir or not dot or not stem or not all(ext in wanted for wanted in self.exts):
                return False
        if not all(any(term(name) for term in group) for group in self.any):
            return False
        if self.paths:
            folders = [_fold(part) for part in re.split(r"[\\/]", parent) if part]
            if not all(any(_word_in(word, folder) for folder in folders) for word in self.paths):
                return False
        return True

    def matches_values(self, *, is_dir, size, mtime):
        """크기·날짜 조건. 모르는 값(None)과 폴더의 크기는 맞지 않는다."""
        if self.size and (is_dir or size is None or not self.size[0] <= size <= self.size[1]):
            return False
        return not self.modified or (mtime is not None and self.modified[0] <= mtime < self.modified[1])

    def matches(self, name, *, is_dir, size, mtime, parent=""):
        return (self.matches_name(name, is_dir=is_dir, parent=parent)
                and self.matches_values(is_dir=is_dir, size=size, mtime=mtime))

    # ── 경로 일치(FOLDERQ1) ──────────────────────────────────────────────
    def _path_terms(self):
        """경로 일치에 쓰는 이름 조건: 글자·숫자가 든 낱말, 초성 무늬, 와일드카드 없는 `(a|b)` 묶음.

        나머지(제외·확장자·종류·와일드카드·기호 낱말·크기·날짜)는 항목 자신에만 적용한다(``_rest``).
        """
        cached = self.__dict__.get("_path_cache")
        if cached is None:
            terms = [("word", word) for word in self.words if any(c.isalnum() for c in word)]
            terms += [("initials", term) for term in self.initials]
            groups = [group for group in self.any if not any(term.wild for term in group)]
            terms += [("any", group) for group in groups]
            rest = copy.copy(self)
            rest.words = [word for word in self.words if not any(c.isalnum() for c in word)]
            rest.initials = []
            rest.any = [group for group in self.any if any(term.wild for term in group)]
            cached = self._path_cache = (terms, rest)
        return cached

    @staticmethod
    def _term_in(kind, term, folded, compact):
        if kind == "word":
            return term in folded
        if kind == "initials":
            return term(compact())
        return any(alt(folded) for alt in term)

    def path_candidate(self, name, parent_folded):
        """경로 일치가 될 수 있는가(빠른 거르기). ``parent_folded``는 상위 경로 전체(NFC·casefold).

        낱말이 이름에도 상위 경로 글자에도 없으면 False. 초성·묶음은 여기서 거르지 않는다(:meth:`matches_path`).
        """
        if self.error:
            return False
        terms, _ = self._path_terms()
        return bool(terms) and all(term in name or term in parent_folded for kind, term in terms if kind == "word")

    def matches_path(self, name, *, is_dir, parent="", scope=""):
        """경로 일치: 낱말마다 이름이나 조상 폴더 이름 가운데 하나에 들어 있고, 하나 이상은 폴더 이름에만 있다.

        ``name``은 NFC·casefold. ``scope``(조사 폴더·추가 폴더 뿌리)를 주면 그 아래 폴더 이름만 본다(뿌리 자체와
        그 위 경로의 이름으로 조사 폴더 전체가 나오지 않게). 크기·날짜는 :meth:`matches_values` 로 따로 본다.
        """
        if self.error or not parent:
            return False
        terms, rest = self._path_terms()
        if not terms:
            return False
        folders = _folders(parent, scope)
        if not folders:
            return False
        in_name = True
        for kind, term in terms:
            if self._term_in(kind, term, name, lambda: korean_query.compact(name)):
                continue
            in_name = False
            if not any(self._term_in(kind, term, folder, lambda f=folder: korean_query.compact(f))
                       for folder in folders):
                return False
        # 모든 낱말이 이름에 있으면 이름 일치(또는 다른 조건에 걸린 것)다.
        return not in_name and rest.matches_name(name, is_dir=is_dir, parent=parent)

    def match_level(self, name, *, is_dir, size, mtime, parent="", scope=""):
        """1 이름 일치(전과 같음), 2 경로 일치(이름 일치보다 뒤), 0 아님."""
        if not self.matches_values(is_dir=is_dir, size=size, mtime=mtime):
            return 0
        if self.matches_name(name, is_dir=is_dir, parent=parent):
            return 1
        return 2 if self.matches_path(name, is_dir=is_dir, parent=parent, scope=scope) else 0


def _folders(parent, scope=""):
    """조상 폴더 이름(NFC·casefold). ``scope`` 안이면 그 아래 이름만, 밖이면 없음."""
    parts = [part for part in re.split(r"[\\/]", parent) if part]
    if scope:
        base = [part.casefold() for part in re.split(r"[\\/]", scope) if part]
        if [part.casefold() for part in parts[:len(base)]] != base:
            return []
        parts = parts[len(base):]
    return [_fold(part) for part in parts]


def _any_of(body):
    if _bare(body, "<") or _bare(body, ">"):
        raise _Error("`<a|b>` 대신 (a|b) 를 쓰세요.")
    if any(c in "\\/" for c, _ in body):
        raise _Error("`|` 갈래에는 폴더 경로를 쓸 수 없습니다.")
    inner = body
    if inner[0] == ("(", False):
        opened, closes = 0, None
        for i, char in enumerate(inner):
            if char == ("(", False):
                opened += 1
            elif char == (")", False):
                opened -= 1
                if opened == 0:
                    closes = i
                    break
        if closes == len(inner) - 1:
            inner = inner[1:closes]
        elif closes is None:        # 입력 중인 `(a|b`
            inner = inner[1:]
    alts = []
    for part in _split(inner, "|", bare_only=True):
        if not part:
            continue
        operator = _operator(part)
        if operator and operator[0] in _KNOWN:
            raise _Error("`|` 갈래에는 낱말·와일드카드만 쓸 수 있습니다(확장자는 ext:hwp;pdf).")
        alts.append(_Term(_text(part), _is_wild(part)))
    return alts


def _add(query, token, today):
    negate = len(token) > 1 and token[0] in (("-", False), ("!", False))
    body = token[1:] if negate else token
    operator = _operator(body)
    if operator:
        name, value = operator
        if name == "ext":
            if ":" in _text(value):
                raise _Error("ext: 에는 확장자만 적습니다(예: ext:hwp;pdf).")
            wanted = {_fold(e.lstrip(".")) for e in re.split(r"[;,|]", _text(value)) if e.strip(".")}
            query.extended = True
            if wanted and not negate:
                query.exts.append(wanted)
            return
        if name == "path":
            wild = any(part != "?" and any(c in "*?" for c in part) and any(c not in "*?" for c in part)
                       for part in re.split(r"[\\/]", _text(value)))
            if _bare(value, "|") or (wild and (_bare(value, "*") or _bare(value, "?"))):
                raise _Error("path: 에는 와일드카드·`|`를 쓸 수 없습니다.")
            query.extended = True
            query.paths += [_fold(p) for p in re.split(r"[\\/]", _text(value)) if p not in ("", ".", "..", "?")]
            return
        if name in ("file", "folder", "dir"):
            if value:
                raise _Error(f"{name}: 은 따로 씁니다(예: {name}: 보고).")
            query.extended = True
            query.kind = "file" if name == "file" else "folder"
            return
        if name in ("size", "dm", "datemodified"):
            if negate:
                raise _Error(f"{name}: 앞에는 -·! 를 붙일 수 없습니다.")
            query.extended = query.needs_syntax = True
            raw = _text(value)
            try:
                if name == "size":
                    low, high = _size(raw)
                    old_low, old_high = query.size or (0, math.inf)
                    query.size = max(old_low, low), min(old_high, high)
                else:
                    start, end = _modified(raw, today)
                    old_low, old_high = query.modified or (-math.inf, math.inf)
                    query.modified = (max(old_low, _timestamp(start)) if start else old_low,
                                      min(old_high, _timestamp(end)) if end else old_high)
            except (ValueError, OverflowError):
                raise _Error("size: 값을 읽을 수 없습니다(예: size:>1mb, size:<=500kb, size:1mb..10mb)."
                             if name == "size" else
                             "dm: 값을 읽을 수 없습니다(예: dm:오늘, dm:이번주, dm:2026-11, dm:>=2026-11-01).") from None
            query.engine_values.append(f'{name}:"{raw}"')
            return
        if name in ("dc", "datecreated"):
            raise _Error("생성 날짜는 색인에 없어 dc: 를 지원하지 않습니다. 수정 날짜 dm: 을 쓰세요.")
        if name in UNSUPPORTED:
            raise _Error(f"{name}: 는 지원하지 않습니다. 글자 그대로 찾으려면 따옴표로 감싸세요.")
    if _bare(body, "|") and not all(c in "|()" for c, _ in body):
        alts = _any_of(body)
        if alts:
            query.extended = query.needs_syntax = True
            if negate:
                query.excludes += alts
            else:
                query.any.append(alts)
            return
    parts = _split(body, "\\/")
    folders, last = parts[:-1], parts[-1]
    if _is_wild(body):
        if any(_is_wild(part) for part in folders):
            raise _Error("폴더 칸에는 와일드카드를 쓸 수 없습니다.")
        if _is_wild(last):
            query.extended = query.needs_syntax = True
            query.paths += [_fold(_text(p)) for p in folders if _text(p) not in ("", ".", "..", "?")]
            term = _Term(_text(last), True)
            if negate:
                query.excludes.append(term)
            else:
                query.any.append([term])
            return
    if negate:
        query.excludes.append(_Term(_text(body)))
        query.plain_excluded = True
    elif _text(body) in ("-", "!"):
        query.lone.append(_text(body))
    else:
        initials = None if folders or any(q for _, q in body) else korean_query.initials(_text(last))
        if initials:
            query.initials.append(initials)
            return
        # `a\b`만으로는 확장 문법으로 보지 않는다(이름 찾기는 전처럼 글자 그대로).
        if folders:
            query.paths += [_fold(_text(p)) for p in folders if _text(p) not in ("", ".", "..", "?")]
        if last:
            query.words.append(_fold(_text(last)))


def relaxed(query):
    """조사 대체 검색(SEARCHQ2): 낱말 끝 조사를 뗀 질의. 뗄 낱말이 없거나 `;` 묶음이 2개 이상이면 None.

    원래 질의의 결과가 0건일 때만 쓴다(퀵몽땅검색 ``kfind_names::query``의 ``relaxed``와 같다).
    """
    if query.error or query.groups > 1:
        return None
    words = [korean_query.strip_particle(word) or word for word in query.words]
    if words == query.words:
        return None
    result = copy.copy(query)
    result.__dict__.pop("_path_cache", None)
    result.words = words
    return result


def parse(text, *, today=None):
    """검색어 → :class:`NameQuery`. ``today``는 (년, 월, 일). 이미 해석한 :class:`NameQuery`는 그대로 돌려준다."""
    if isinstance(text, NameQuery):
        return text
    text = unicodedata.normalize("NFC", str(text or ""))
    today = date(*today) if today else date.today()
    query = NameQuery()
    try:
        groups = [_tokens(group) for group in _groups(text)]
        query.groups = max(1, sum(1 for tokens in groups if tokens))
        for tokens in groups:
            if _spaced_group(tokens):
                raise _Error("괄호 안에는 `|`로 나눈 낱말만 쓸 수 있습니다(예: (보고|계획)).")
            words = len(query.words)
            query.lone, query.plain_excluded = [], False
            for token in tokens:
                _add(query, token, today)
            # 다른 이름 낱말·제외 낱말이 없는 묶음의 `-`·`!` 는 그 글자를 찾는다.
            if len(query.words) == words and not query.plain_excluded:
                query.words += query.lone
    except _Error as exc:
        query = NameQuery()
        query.error, query.extended = ERROR_HEAD + str(exc), True
        return query
    # 따옴표 구문(`"a b"`)은 이름에 `"`가 올 수 없으므로 확장 문법으로 읽는다.
    if not query.extended and not re.search(r'"[^"]+"', text):
        return _plain(text, query.groups)
    query.extended = True
    return query


def _plain(text, groups=1):
    """확장 문법이 없는 입력. ``;``로 묶지 않고 입력 전체를 한 묶음으로 본다."""
    plain, lone = NameQuery(), []
    plain.groups = groups
    for word in text.casefold().split():
        if word in ("-", "!"):
            lone.append(word)
        elif word[0] in "-!":
            plain.excludes.append(_Term(word[1:]))
        else:
            initials = korean_query.initials(word)
            if initials:
                plain.initials.append(initials)
            else:
                plain.words.append(word)
    if not plain.words and not plain.excludes and not plain.initials:
        plain.words = lone
    return plain
