#!/usr/bin/env python3
"""SEARCHQ1: 검색 품질 평가용 합성 업무 문서 말뭉치와 질의 세트를 만든다(결정적, 가짜 기관·인명).

- 말뭉치: 주제 40개 × 문서 15개 = 600문서(공문·보고서·계획서·회의록·표). 파일 이름은 한국 공공기관 관행
  (날짜·차수·'최종'·'수정본'·괄호·`(案)`·`第n次`)을 흉내 낸다. 본문은 위계(제목 0·장 1·절 2·항 3·본문 8)가 붙은 줄.
- 질의: 정확한 이름·일부 낱말·띄어쓰기 다름·조사 변화·약어·오타 한 글자·초성만·한자·영문 혼용(파일명),
  본문 문장과 그 변형(본문), 위계 항목 제목(위계). 정답은 생성 속성(주제·종류)이나 원래 문장 조각으로 정한다
  — 검색 엔진 결과로 정하지 않는다.

출력(`--out` 폴더):
  docs/<기관>/<부서>/<연도>/<종류>/<파일 이름>  본문 글(UTF-8, 한 줄 = `위계<TAB>문장`)
  docs.tsv     문서번호<TAB>폴더<TAB>파일 이름
  sents.tsv    문서번호<TAB>문단<TAB>위계<TAB>문장
  queries.tsv  질의번호<TAB>유형<TAB>엔진(name|body|hier)<TAB>질의<TAB>정답 문서번호(쉼표)
`--queries-only PATH`는 queries.tsv만 그 경로에 쓴다(저장소의 `bench/searchq1/queries.tsv`).
`--scale N`(BENCHEV2)은 기본 600문서에 이름·크기·날짜만 있는 채움 파일을 더해 파일 수를 정확히 N개로 만든다.

python scripts/searchq1_corpus.py --out <폴더> [--scale 10000]
"""
from __future__ import annotations

import argparse
import os
import random
from dataclasses import dataclass, field
from pathlib import Path

SEED = 20261203

INSTITUTIONS = ["가람시", "누리군", "한빛구", "솔내시"]
DEPTS = ["미래도시과", "복지정책과", "안전총괄과", "기획예산과", "문화관광과", "환경녹지과", "교통행정과", "일자리경제과"]
PEOPLE = ["김가온", "이나래", "박다솜", "최라온", "정마루", "강바다", "조새롬", "윤아름", "장여울", "임하늘"]
AREAS = ["가온", "나래", "다솜", "라온", "마루", "바다", "새롬", "아름"]

# (주제 구, 핵심 낱말, 약어 (문서형, 질의형) 또는 None, 혼용 (문서형, 질의형) 또는 None)
TOPICS = [
    ("무더위쉼터 운영", "무더위쉼터", None, None),
    ("주민참여예산 편성", "주민참여예산", None, None),
    ("도시재생 뉴딜사업", "도시재생", None, None),
    ("전통시장 활성화", "전통시장", None, None),
    ("어린이공원 정비", "어린이공원", None, None),
    ("노인일자리 지원", "노인일자리", None, None),
    ("청년창업 지원센터 업무협약", "청년창업", ("업무협약", "MOU"), None),
    ("공공자전거 확충", "공공자전거", None, None),
    ("미세먼지 저감 태스크포스", "미세먼지", ("태스크포스", "TF"), None),
    ("재난안전 통신망 구축", "재난안전", None, None),
    ("공유재산 관리", "공유재산", None, None),
    ("지방보조금 정산", "지방보조금", None, None),
    ("생활폐기물 감량", "생활폐기물", None, None),
    ("스마트 가로등 설치", "가로등", None, ("스마트", "smart")),
    ("소하천 정비사업", "소하천", None, None),
    ("구립도서관 리모델링", "구립도서관", None, None),
    ("독거노인 돌봄", "독거노인", None, None),
    ("다문화가족 지원", "다문화가족", None, None),
    ("자원봉사 활성화", "자원봉사", None, None),
    ("가을 문화축제 개최", "문화축제", None, None),
    ("공영주차장 확충", "공영주차장", None, None),
    ("보행환경 개선", "보행환경", None, None),
    ("지역화폐 발행", "지역화폐", None, None),
    ("반려동물 등록", "반려동물", None, None),
    ("공동주택 관리", "공동주택", None, None),
    ("건축물 안전점검", "안전점검", None, None),
    ("감염병 대응", "감염병", None, None),
    ("아동급식 지원", "아동급식", None, None),
    ("학교체육시설 개방", "체육시설", None, None),
    ("마을버스 노선 개편", "마을버스", None, None),
    ("정보공개 청구 처리", "정보공개", None, None),
    ("어린이보호구역 폐쇄회로텔레비전 설치", "어린이보호구역", ("폐쇄회로텔레비전", "CCTV"), None),
    ("행정안전부 합동평가 대응", "합동평가", ("행정안전부", "행안부"), None),
    ("국토교통부 공모사업 신청", "공모사업", ("국토교통부", "국토부"), None),
    ("주민자치위원회 정기회의", "정기회의", ("주민자치위원회", "주민자치위"), None),
    ("지능형교통체계 구축", "교통체계", ("지능형교통체계", "ITS"), None),
    ("ICT 활용 어르신 돌봄", "어르신", ("ICT", "정보통신기술"), None),
    ("SOC 생활기반시설 확충", "생활기반시설", ("SOC", "사회간접자본"), None),
    ("탄소중립 실천", "탄소중립", None, None),
    ("공공 와이파이 구축", "와이파이", None, ("와이파이", "WiFi")),
]

# 종류별 문서 수(주제마다 합 15)와 이름 꼬리.
KIND_COUNTS = {"공문": 3, "보고서": 4, "계획서": 4, "회의록": 2, "표": 2}
REPORT_WORDS = ["추진 보고", "결과보고서", "현황 보고", "추진상황 보고서"]
PLAN_WORDS = ["추진계획", "기본계획(안)", "기본계획(案)", "세부 추진계획"]
NOTICE_WORDS = ["협조 요청", "결과 제출", "알림"]
TABLE_WORDS = ["현황표", "집계표", "대상자 명단"]
VERSIONS = ["", "(최종)", "_수정본", "(2차)", "_최종_최종", "(수정)", " v2", "(최종본)"]

# 위계 순위(앱 `LEVEL_ORDER`: 문서 제목 0·장 1·절 2·주제 3 … 본문 8).
L_TITLE, L_CHAPTER, L_SECTION, L_TOPIC, L_BODY = 0, 1, 2, 3, 8

CHO = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"


def is_syllable(c: str) -> bool:
    return "가" <= c <= "힣"


def has_batchim(word: str) -> bool:
    c = word[-1]
    if is_syllable(c):
        return (ord(c) - 0xAC00) % 28 != 0
    return c in "0136789LMNRlmnr"  # 숫자·영문 끝소리 대략(일·삼·육·칠·팔·구·공, 엘·엠·엔·알)


def josa(word: str, kind: str) -> str:
    """받침에 맞춘 조사: 을/를, 이/가, 은/는, 와/과, 으로/로."""
    pairs = {"을": ("을", "를"), "이": ("이", "가"), "은": ("은", "는"), "와": ("과", "와"), "로": ("으로", "로")}
    if kind in pairs:
        a, b = pairs[kind]
        return word + (a if has_batchim(word) else b)
    return word + kind


def initials(text: str) -> str:
    """완성형 한글 음절을 초성(호환 자모)으로. 나머지 글자는 그대로."""
    return "".join(CHO[(ord(c) - 0xAC00) // 588] if is_syllable(c) else c for c in text)


def typo(word: str) -> str:
    """가운데 음절의 모음을 한 칸 바꾼 오타 한 글자."""
    idx = [i for i, c in enumerate(word) if is_syllable(c)]
    i = idx[len(idx) // 2]
    code = ord(word[i]) - 0xAC00
    cho, jung, jong = code // 588, (code % 588) // 28, code % 28
    jung = (jung + 1) % 21
    return word[:i] + chr(0xAC00 + cho * 588 + jung * 28 + jong) + word[i + 1:]


@dataclass
class Doc:
    id: int
    topic: int
    kind: str
    word: str  # 이름의 종류 꼬리(정답 판정용)
    folder: str
    name: str
    sents: list[tuple[int, int, str]] = field(default_factory=list)  # (문단, 위계, 문장)
    nth: int = 0  # 회의 차수


def date_text(rng: random.Random, year: int) -> str:
    m, d = rng.randint(1, 12), rng.randint(1, 28)
    return rng.choice([f"{year}{m:02d}{d:02d}", f"{year}.{m:02d}.{d:02d}.", f"{year % 100}{m:02d}{d:02d}", f"{year}-{m:02d}-{d:02d}"])


def build_docs() -> list[Doc]:
    rng = random.Random(SEED)
    docs: list[Doc] = []
    seen: set[tuple[str, str]] = set()
    for t, (phrase, key, _abbr, _mixed) in enumerate(TOPICS):
        inst = INSTITUTIONS[t % len(INSTITUTIONS)]
        dept = DEPTS[t % len(DEPTS)]
        n_kind = 0
        for kind, count in KIND_COUNTS.items():
            for k in range(count):
                year = 2025 + (n_kind + t) % 2
                n_kind += 1
                ver = VERSIONS[(t + n_kind) % len(VERSIONS)]
                nth = 0
                if kind == "공문":
                    word = NOTICE_WORDS[k % len(NOTICE_WORDS)]
                    num = rng.randint(1000, 9999)
                    name = rng.choice([f"{inst}_{dept}-{num}({phrase} {word}).pdf", f"[공문] {phrase} 관련 {word}.hwp"])
                elif kind == "보고서":
                    word = REPORT_WORDS[k % len(REPORT_WORDS)]
                    name = f"{date_text(rng, year)}_{phrase} {word}{ver}.hwp"
                elif kind == "계획서":
                    word = PLAN_WORDS[k % len(PLAN_WORDS)]
                    name = f"{rng.choice(['', '(붙임) ', '★'])}{year + 1}년 {phrase} {word}{ver}.hwpx"
                elif kind == "회의록":
                    nth = k + 2 + t % 3
                    if k % 2 == 0:
                        word = "회의록"
                        name = f"{date_text(rng, year)} {phrase} 제{nth}차 {word}.hwp"
                    else:
                        word = "회의 결과"
                        name = f"(회의록) 第{nth}次 {phrase} {word}{ver}.hwp"
                else:
                    word = TABLE_WORDS[k % len(TABLE_WORDS)]
                    name = f"붙임{k + 1}. {phrase} {word}{ver}.xlsx"
                folder = f"{inst}/{dept}/{year}/{kind}"
                while (folder, name) in seen:
                    stem, dot, ext = name.rpartition(".")
                    name = f"{stem} (1).{ext}"
                seen.add((folder, name))
                doc = Doc(len(docs), t, kind, word, folder, name, nth=nth)
                fill_body(doc, rng, inst, dept)
                docs.append(doc)
    return docs


def fill_body(doc: Doc, rng: random.Random, inst: str, dept: str) -> None:
    phrase, key, _abbr, _mixed = TOPICS[doc.topic]
    person = rng.choice(PEOPLE)
    month = rng.randint(1, 12)
    lines: list[tuple[int, str]] = [(L_TITLE, f"{phrase} {doc.word}")]
    if doc.kind in ("보고서", "계획서"):
        n = rng.randint(3, 40)
        lines += [
            (L_CHAPTER, f"Ⅰ. {key} 추진 배경"),
            (L_BODY, f"{phrase} 사업은 주민 생활과 밀접하여 지속적인 관리가 필요하다."),
            (L_SECTION, f"1. {key} 현황 및 문제점"),
            (L_BODY, f"{key} 대상 시설은 현재 {n}개소이며 이용 인원은 하루 평균 {rng.randint(20, 900)}명이다."),
            (L_BODY, f"{josa(key, '을')} 이용하는 주민의 만족도는 {rng.randint(50, 99)}퍼센트로 조사되었다."),
            (L_CHAPTER, f"Ⅱ. {key} 세부 추진 계획"),
            (L_SECTION, f"1. {key} 대상 확대"),
            (L_BODY, f"{key} 대상을 {n}개소에서 {n + rng.randint(2, 30)}개소로 확대한다."),
            (L_TOPIC, "가. 예산 및 인력 운영"),
            (L_BODY, f"관계 부서와 협의하여 {key} 예산 {rng.randint(10, 990)}백만 원을 추가로 확보할 예정임."),
            (L_BODY, f"담당자 {person} 주무관이 {month}월까지 세부 일정을 마련한다."),
            (L_CHAPTER, "Ⅲ. 향후 계획"),
            (L_BODY, f"{phrase} 결과는 {month}월 중 {inst} 누리집에 공개한다."),
        ]
    elif doc.kind == "회의록":
        lines += [
            (L_CHAPTER, "1. 회의 개요"),
            (L_BODY, f"일시는 2026년 {month}월 {rng.randint(1, 28)}일이며 {person} 팀장 등 {rng.randint(4, 15)}명이 참석하였다."),
            (L_CHAPTER, "2. 논의 사항"),
            (L_BODY, f"{key} 세부 추진 계획에 대해 의견을 나누었다."),
            (L_BODY, f"{josa(key, '와')} 관련한 민원 {rng.randint(3, 99)}건을 검토하였다."),
            (L_CHAPTER, "3. 결정 사항"),
            (L_BODY, f"{person} 주무관이 {key} 개선안을 다음 회의에 보고하기로 하였다."),
        ]
    elif doc.kind == "공문":
        lines += [
            (L_BODY, f"1. 관련: {inst} {dept}-{rng.randint(1000, 9999)}"),
            (L_BODY, f"2. {josa(phrase, '와')} 관련하여 아래와 같이 협조를 요청하오니 {month}월 {rng.randint(1, 28)}일까지 회신하여 주시기 바랍니다."),
            (L_BODY, f"붙임 1. {key} 현황 1부. 끝."),
        ]
    else:
        for area in rng.sample(AREAS, 4):
            lines.append((L_BODY, f"{inst} {area}동 {key} {rng.randint(1, 30)}개소 {rng.randint(10, 500)}명"))
    doc.sents = [(p, lv, text) for p, (lv, text) in enumerate(lines)]


# ───────────── 질의 ─────────────

@dataclass
class Q:
    type: str
    engine: str
    text: str
    gold: list[int]


def name_gold(docs, topic, word=None, pred=None):
    return [d.id for d in docs if d.topic == topic and (word is None or d.word == word) and (pred is None or pred(d))]


def body_gold(docs, fragment):
    """원래 문장 조각을 그대로 품은 문서(정답은 검색이 아니라 원문 글자로 정한다)."""
    return [d.id for d in docs if any(fragment in s for _, _, s in d.sents)]


def heading_gold(docs, heading):
    return [d.id for d in docs if any(lv < L_BODY and s.endswith(heading) for _, lv, s in d.sents)]


def clean(word: str) -> str:
    """이름 꼬리에서 괄호 표기를 뺀 낱말(질의에 쓸 꼴)."""
    return word.replace("(안)", "").replace("(案)", "")


def stem(name: str) -> str:
    return name.rpartition(".")[0]


def spaced(word: str) -> str:
    """합성어 가운데에 띄어쓰기를 넣는다."""
    h = len(word) // 2
    return f"{word[:h]} {word[h:]}"


def build_queries(docs: list[Doc]) -> list[Q]:
    rng = random.Random(SEED + 1)
    qs: list[Q] = []
    topics = list(range(len(TOPICS)))
    plain = [t for t in topics if TOPICS[t][2] is None and TOPICS[t][3] is None]

    def pick(pool, n):
        return rng.sample(pool, n)

    def doc_of(t, kinds=None):
        cands = [d for d in docs if d.topic == t and (kinds is None or d.kind in kinds)]
        return rng.choice(cands)

    # ── 파일명 ──
    for t in pick(topics, 20):
        d = doc_of(t)
        qs.append(Q("정확한 이름", "name", stem(d.name), [d.id]))
    for t in pick(topics, 20):
        d = doc_of(t)
        w = clean(d.word).split()[0]
        qs.append(Q("일부 낱말", "name", f"{TOPICS[t][1]} {w}", name_gold(docs, t, pred=lambda x, w=w: w in x.word)))
    for i, t in enumerate(pick(plain, 20)):
        d = doc_of(t)
        phrase, key = TOPICS[t][0], TOPICS[t][1]
        if i % 2 == 0:
            text = phrase.replace(" ", "") + " " + clean(d.word).replace(" ", "")
        else:
            text = phrase.replace(key, spaced(key)) + " " + clean(d.word)
        qs.append(Q("띄어쓰기 다름", "name", text, name_gold(docs, t, pred=lambda x, w=clean(d.word): w in x.word)))
    for i, t in enumerate(pick(plain, 15)):
        d = doc_of(t, ("보고서", "계획서", "표"))
        key = TOPICS[t][1]
        jk = ["의", "을", "에"][i % 3]
        qs.append(Q("조사 변화", "name", f"{josa(key, jk)} {clean(d.word)}", name_gold(docs, t, pred=lambda x, w=clean(d.word): w in x.word)))
    abbr_topics = [t for t in topics if TOPICS[t][2]]
    for i, t in enumerate(abbr_topics + abbr_topics[:3]):
        phrase, _key, (full, short), _ = TOPICS[t]
        text = phrase.replace(full, short)
        if i >= len(abbr_topics):
            d = doc_of(t)
            qs.append(Q("약어", "name", f"{text} {clean(d.word)}", name_gold(docs, t, pred=lambda x, w=clean(d.word): w in x.word)))
        else:
            qs.append(Q("약어", "name", text, name_gold(docs, t)))
    for t in pick(plain, 15):
        d = doc_of(t)
        qs.append(Q("오타 한 글자", "name", f"{typo(TOPICS[t][1])} {clean(d.word)}", name_gold(docs, t, pred=lambda x, w=clean(d.word): w in x.word)))
    for i, t in enumerate(pick(topics, 16)):
        key = TOPICS[t][1]
        if i % 2 == 0:
            qs.append(Q("초성만", "name", initials(key), name_gold(docs, t)))
        else:
            d = doc_of(t, ("보고서", "계획서", "표"))
            w = clean(d.word).split()[0]
            qs.append(Q("초성만", "name", f"{initials(key)} {initials(w)}", name_gold(docs, t, pred=lambda x, w=w: w in x.word)))
    qs.append(Q("초성만", "name", "ㅂㄱㅅ", [d.id for d in docs if "보고서" in d.word]))
    qs.append(Q("초성만", "name", "ㅎㅇㄹ", [d.id for d in docs if "회의록" in d.word]))
    qs.append(Q("초성만", "name", "ㅈㅁㅊㅇㅇㅅ", name_gold(docs, 1)))
    qs.append(Q("초성만", "name", "ㅎㅎㅍ", [d.id for d in docs if d.word == "현황표"]))
    # 한자·영문 혼용: `(案)`↔안, 第n次↔제n차, 영문↔한글.
    for t in pick(plain, 5):
        key = TOPICS[t][1]
        qs.append(Q("한자·영문 혼용", "name", f"{key} 기본계획안", name_gold(docs, t, pred=lambda x: x.word.startswith("기본계획"))))
    for t in pick(plain, 5):
        d = next(x for x in docs if x.topic == t and x.word == "회의 결과")
        qs.append(Q("한자·영문 혼용", "name", f"제{d.nth}차 {TOPICS[t][1]} 회의", name_gold(docs, t, pred=lambda x, n=d.nth: x.kind == "회의록" and x.nth == n)))
    for t in [t for t in topics if TOPICS[t][3]]:
        phrase, _key, _, (doc_form, q_form) = TOPICS[t]
        qs.append(Q("한자·영문 혼용", "name", phrase.replace(doc_form, q_form), name_gold(docs, t)))

    # ── 본문 ──
    body_docs = [d for d in docs if d.kind in ("보고서", "계획서")]

    def frag(d, which):
        key = TOPICS[d.topic][1]
        for _, _, s in d.sents:
            if which == "확대" and s.startswith(f"{key} 대상을"):
                return s.removesuffix(" 확대한다.") + " 확대"
            if which == "예산" and "백만 원을" in s:
                return s[s.index(key):].removesuffix(" 예정임.").removesuffix(" 확보할")
            if which == "시설" and s.startswith(f"{key} 대상 시설은"):
                return s.split("이며")[0]
            if which == "공개" and s.endswith("누리집에 공개한다."):
                return s.removesuffix(" 누리집에 공개한다.").rsplit(" ", 1)[0]
        raise KeyError(which)

    for i, d in enumerate(rng.sample(body_docs, 20)):
        f = frag(d, ["확대", "예산", "시설"][i % 3])
        qs.append(Q("본문 문장", "body", f, body_gold(docs, f)))
    for i, d in enumerate(rng.sample(body_docs, 15)):
        key = TOPICS[d.topic][1]
        f = frag(d, ["확대", "예산", "시설"][i % 3])
        words = f.split()
        if i % 2 == 0:  # 두 낱말을 붙여 씀
            k = 1 + i % (len(words) - 1)
            text = " ".join(words[: k - 1] + [words[k - 1] + words[k]] + words[k + 1:])
        else:  # 합성어를 띄어 씀
            text = f.replace(key, spaced(key), 1)
        qs.append(Q("띄어쓰기 다름", "body", text, body_gold(docs, f)))
    for i, d in enumerate(rng.sample([x for x in body_docs if TOPICS[x.topic][2] is None], 15)):
        key = TOPICS[d.topic][1]
        which = ["확대", "예산", "시설"][i % 3]
        f = frag(d, which)
        if which == "확대":  # 대상을 → 를(낱말에 조사를 붙임)
            text = josa(key, "을") + " " + " ".join(f.split()[2:])
        elif which == "예산":  # 예산 → 예산을
            text = f.replace(f"{key} 예산", f"{key} 예산을", 1).replace(" 원을", "")
        else:  # 대상 시설은 → 시설이
            text = f.replace("대상 시설은", "시설이")
        qs.append(Q("조사 변화", "body", text, body_gold(docs, f)))
    for i, d in enumerate(rng.sample([x for x in body_docs if TOPICS[x.topic][2] is None], 15)):
        key = TOPICS[d.topic][1]
        f = frag(d, ["확대", "예산", "시설"][i % 3])
        qs.append(Q("오타 한 글자", "body", f.replace(key, typo(key), 1), body_gold(docs, f)))
    for t in abbr_topics:
        d = doc_of(t, ("보고서", "계획서"))
        phrase, _key, (full, short), _ = TOPICS[t]
        f = frag(d, "공개")
        qs.append(Q("약어", "body", f.replace(full, short), body_gold(docs, f)))
    for t in [t for t in topics if TOPICS[t][3]]:
        for _ in range(2):
            d = doc_of(t, ("보고서", "계획서"))
            doc_form, q_form = TOPICS[t][3]
            f = frag(d, "공개")
            qs.append(Q("한자·영문 혼용", "body", f.replace(doc_form, q_form), body_gold(docs, f)))
    for t in pick(plain, 6):
        d = doc_of(t, ("보고서", "계획서"))
        f = frag(d, "시설")
        qs.append(Q("초성만", "body", initials(f), body_gold(docs, f)))

    # ── 위계 항목 제목 ──
    heads = ["추진 배경", "현황 및 문제점", "세부 추진 계획", "대상 확대"]
    for i, t in enumerate(pick(topics, 20)):
        h = f"{TOPICS[t][1]} {heads[i % 4]}"
        qs.append(Q("위계 항목 제목", "hier", h, heading_gold(docs, h)))
    for i, t in enumerate(pick(topics, 10)):
        h = f"{TOPICS[t][1]} {heads[i % 4]}"
        qs.append(Q("위계 항목 제목(붙여 씀)", "hier", h.replace(" ", ""), heading_gold(docs, h)))
    for i, t in enumerate(pick(topics, 10)):
        words = [TOPICS[t][1], ["계획", "문제점"][i % 2]]
        gold = [d.id for d in docs if any(lv < L_BODY and all(w in s for w in words) for _, lv, s in d.sents)]
        qs.append(Q("위계 항목 일부 낱말", "hier", " ".join(words), gold))
    for q in qs:
        assert q.gold, q
        assert "\t" not in q.text and "\n" not in q.text
    return qs


def queries_tsv(qs: list[Q]) -> str:
    rows = ["# SEARCHQ1 질의 세트(scripts/searchq1_corpus.py 가 만듦). 질의번호\t유형\t엔진\t질의\t정답 문서번호"]
    for i, q in enumerate(qs):
        rows.append(f"{i}\t{q.type}\t{q.engine}\t{q.text}\t{','.join(map(str, q.gold))}")
    return "\n".join(rows) + "\n"


def write_corpus(out: Path) -> tuple[list[Doc], list[Q]]:
    docs = build_docs()
    qs = build_queries(docs)
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "docs.tsv", "w", encoding="utf-8", newline="\n") as f:
        for d in docs:
            f.write(f"{d.id}\t{d.folder}\t{d.name}\n")
    with open(out / "sents.tsv", "w", encoding="utf-8", newline="\n") as f:
        for d in docs:
            for p, lv, s in d.sents:
                f.write(f"{d.id}\t{p}\t{lv}\t{s}\n")
    for d in docs:
        path = out / "docs" / d.folder / d.name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(f"{lv}\t{s}\n" for _, lv, s in d.sents), encoding="utf-8")
    (out / "queries.tsv").write_text(queries_tsv(qs), encoding="utf-8", newline="\n")
    return docs, qs


# BENCHEV2 큰 규모 옵션: 기본 600문서에 '이름만 의미 있는' 채움 파일을 더한다. 채움 이름은 TOPICS 의 주제 구를
# 쓰지 않아 SEARCHQ1 정답(1위 적중률)이 흔들리지 않는다. 크기·고친 날짜는 결정적으로 정해 size:·dm: 질의에 쓴다.
FILLER_SEED = SEED + 1
FILLER_WORDS = ["예산 집행", "인사 발령", "물품 구매", "출장 복명", "교육 훈련", "민원 처리", "청사 관리", "시설 점검",
                "홍보물 제작", "용역 계약", "회계 결산", "직원 복무", "업무 인수인계", "통계 조사", "위원회 운영",
                "자체 감사", "보안 점검", "기록물 이관", "협업 과제", "적극행정 사례"]
FILLER_TAILS = ["보고서", "계획", "결과", "현황", "검토", "회의자료", "공문", "명단", "집계표", "안내"]
FILLER_EXTS = ["hwp", "hwp", "hwpx", "hwpx", "pdf", "pdf", "xlsx", "docx", "txt", "pptx", "zip"]
FILLER_PER_FOLDER = 250
FILLER_T0 = 1704034800  # 2024-01-01 00:00 (UTC+9)
FILLER_SPAN = 1064 * 86400  # ~2026-11-30 까지


@dataclass
class Filler:
    folder: str  # docs/ 아래 상대 폴더('/' 구분)
    name: str
    size: int
    mtime: int


def filler_records(count: int) -> list[Filler]:
    rng = random.Random(FILLER_SEED)
    out: list[Filler] = []
    for i in range(count):
        inst = INSTITUTIONS[i % len(INSTITUTIONS)]
        dept = DEPTS[(i // len(INSTITUTIONS)) % len(DEPTS)]
        bucket = i // FILLER_PER_FOLDER
        year = 2024 + bucket % 3
        folder = f"{inst}/{dept}/{year}/일반/묶음{bucket:04d}"
        word, tail, ext = rng.choice(FILLER_WORDS), rng.choice(FILLER_TAILS), rng.choice(FILLER_EXTS)
        ver = rng.choice(VERSIONS)
        style = rng.randrange(5)
        if style == 0:
            name = f"{date_text(rng, year)}_{word} {tail}{ver}_{i:06d}.{ext}"
        elif style == 1:
            name = f"{year}년 {word} {tail}({i:06d}){ver}.{ext}"
        elif style == 2:
            name = f"[{dept}] {word}_{tail}_{i:06d}.{ext}"
        elif style == 3:
            name = f"Report_{year}_{i:06d}_{tail}.{ext}"
        else:
            name = f"{word}{tail} 붙임{i % 9 + 1}-{i:06d}.{ext}"
        roll = rng.random()
        size = rng.randint(100_000, 2_000_000) if roll < 0.002 else rng.randint(0, 4096)
        mtime = FILLER_T0 + rng.randrange(FILLER_SPAN)
        out.append(Filler(folder, name, size, mtime))
    return out


def write_scale_files(out: Path, total: int) -> list[Filler]:
    """기본 말뭉치(600문서)를 쓰고 파일 수가 정확히 `total`이 되도록 채움 파일을 더한다. 채움 기록을 돌려준다."""
    base = len(build_docs())
    if total < base:
        raise ValueError(f"--scale 은 기본 문서 수({base}) 이상이어야 합니다")
    write_corpus(out)
    fillers = filler_records(total - base)
    made: set[Path] = set()
    for r in fillers:
        path = out / "docs" / r.folder / r.name
        if path.parent not in made:
            path.parent.mkdir(parents=True, exist_ok=True)
            made.add(path.parent)
        with open(path, "wb") as f:
            if r.size:
                f.truncate(r.size)
        os.utime(path, (r.mtime, r.mtime))
    with open(out / "fillers.tsv", "w", encoding="utf-8", newline="\n") as f:
        for r in fillers:
            f.write(f"{r.folder}\t{r.name}\t{r.size}\t{r.mtime}\n")
    return fillers


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, help="말뭉치를 쓸 폴더")
    ap.add_argument("--queries-only", type=Path, help="queries.tsv 만 이 경로에 쓴다")
    ap.add_argument("--scale", type=int, help="파일 수(기본 600 이상, 예 10000·100000). 채움 파일은 이름·크기·날짜만")
    args = ap.parse_args(argv)
    if args.queries_only:
        args.queries_only.parent.mkdir(parents=True, exist_ok=True)
        args.queries_only.write_text(queries_tsv(build_queries(build_docs())), encoding="utf-8", newline="\n")
    if args.out and args.scale:
        fillers = write_scale_files(args.out, args.scale)
        print(f"files={args.scale} fillers={len(fillers)} out={args.out}")
    elif args.out:
        docs, qs = write_corpus(args.out)
        print(f"docs={len(docs)} queries={len(qs)} out={args.out}")
    if not args.out and not args.queries_only:
        ap.error("--out 또는 --queries-only 가 필요합니다")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
