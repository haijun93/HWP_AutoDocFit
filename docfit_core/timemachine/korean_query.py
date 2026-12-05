"""한국어 검색 도움(SEARCHQ1·SEARCHQ2): 초성 무늬와 조사 대체 검색, 결과 위 안내 문구.

규칙은 퀵몽땅검색·색인 서비스와 같다. 조사 목록과 받침 규칙은 ``kfind/core/src/query.rs``의 ``PARTICLES``·
``strip_particle``, 초성 무늬는 ``kfind/names/src/query.rs``의 ``initials_pattern``·``initials_match``와 같다.
뜻을 바꾸면 그쪽과 공용 사례표 ``tests/fixtures/name_query_cases.json``의 ``korean`` 절을 함께 고친다.
"""
from __future__ import annotations

import re
import unicodedata

INITIALS_HINT = "초성으로 찾았어요"
PARTICLE_HINT = "조사를 떼고 찾았어요: {}"

# 긴 것부터. 받침: True는 앞 음절에 받침이 있어야, False는 없어야(ㄹ 받침 뒤 `로` 계열은 허용), None은 가리지 않는다.
PARTICLES = (
    ("에서는", None), ("에서도", None), ("에게서", None), ("으로는", True), ("으로서", True),
    ("으로써", True), ("에서", None), ("에게", None), ("한테", None), ("으로", True), ("로는", False),
    ("에는", None), ("에도", None), ("까지", None), ("부터", None), ("보다", None), ("처럼", None), ("마다", None),
    ("이나", True), ("과의", True), ("와의", False), ("만을", None),
    ("을", True), ("를", False), ("이", True), ("가", False), ("은", True),
    ("는", False), ("과", True), ("와", False), ("로", False), ("의", None), ("에", None),
    ("도", None), ("만", None),
)
MIN_STEM = 2
_CHOSEONG = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"


def strip_particle(word):
    """낱말 끝의 조사를 뗀 줄기. 줄기가 2글자 이상, 끝이 완성형 한글, 받침 규칙에 맞을 때만. 아니면 None."""
    for particle, batchim in PARTICLES:
        if not word.endswith(particle):
            continue
        stem = word[:-len(particle)]
        if len(stem) < MIN_STEM or not "가" <= stem[-1] <= "힣":
            continue
        jong = (ord(stem[-1]) - 0xAC00) % 28
        if batchim is None or (batchim and jong) or (
                batchim is False and (jong == 0 or (particle.startswith("로") and jong == 8))):
            return stem
    return None


def compact(text):
    """비교형: NFC·casefold 뒤 글자·숫자만(색인 서비스의 ``fold``와 같은 꼴)."""
    return "".join(c for c in unicodedata.normalize("NFC", text).casefold() if c.isalnum())


class Initials:
    """초성 무늬. 자음 자리는 그 초성으로 시작하는 음절이나 같은 자음 글자에, 나머지는 같은 글자에 맞는
    연속 구간이 이름 비교형에 있으면 맞다(``ㅂㄱㅅ`` → 보고서, ``보고ㅅ`` → 보고서)."""

    def __init__(self, text):
        self.text = text
        parts = []
        for char in text:
            index = _CHOSEONG.find(char)
            if index < 0:
                parts.append(re.escape(char))
            else:
                low = 0xAC00 + 588 * index
                parts.append(f"[{chr(low)}-{chr(low + 587)}{char}]")
        self.pattern = re.compile("".join(parts))
        # SEARCH2A: 겹치는 구간까지 모두 찾는 꼴(본문 초성 검색 구간, kfind_core::initials::Pattern::spans 와 같음).
        self._overlapping = re.compile("(?=(" + "".join(parts) + "))")

    def __call__(self, folded):
        """``folded``는 :func:`compact` 꼴."""
        return self.pattern.search(folded) is not None

    def spans(self, folded):
        """무늬에 맞는 모든 구간(겹치는 것 포함, 앞에서부터). 본문·위계 초성 검색이 색인 조각에서 찾는 구간과 같다."""
        return [m.group(1) for m in self._overlapping.finditer(folded)]

    def literal(self, folded):
        """자모가 이름에 그대로 들어 있는가(초성 검색이 아니어도 맞는 것)."""
        return self.text in folded


def initials(word):
    """낱말이 초성 무늬면 :class:`Initials`. 비교형이 2글자 이상이고 초성이 될 자음이 하나라도 있어야 한다
    (자음 하나는 너무 넓어 글자 그대로 찾는다)."""
    folded = compact(word)
    if len(folded) >= 2 and any(c in _CHOSEONG for c in folded):
        return Initials(folded)
    return None


def search_hint(parsed, used, names):
    """'이름 찾기' 결과 위 한 줄 안내. ``parsed``는 입력 그대로의 해석, ``used``는 실제로 찾은 해석."""
    if not names:
        return None
    parts = []
    if used.initials and any(not all(p.literal(compact(n)) for p in used.initials) for n in names):
        parts.append(INITIALS_HINT)
    if used is not parsed:
        parts.append(PARTICLE_HINT.format(" ".join(used.words)))
    return " · ".join(parts) or None


def content_hint(terms, words):
    """본문·위계 결과 위 안내: 엔진이 조사를 뗀 줄기(``words``)로 찾았으면 그 줄기를 보인다."""
    original = [compact(t) for t in terms]
    if not words or words == original:
        return None
    if any(t not in words and strip_particle(t) in words for t in original):
        return PARTICLE_HINT.format(" ".join(words))
    return None
