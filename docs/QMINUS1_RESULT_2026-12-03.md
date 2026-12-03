# QMINUS1 — '이름 찾기'의 -낱말 제외 (2026-12-03)

브랜치 `feature/QMINUS1`. 커밋만 했다. 푸시·태그·버전 번호 변경·TODO.md 수정은 하지 않았다. 합성 자료만 썼다. 설치본, 설치된 색인 서비스(파이프 포함), 자동 실행, 사용자 설정·데이터, 실행 중인 앱은 건드리지 않았다.

## 1. 바뀐 뜻

앱 몽땅검색 '이름 찾기'(파일 검색)에서 새 문법이 없는 입력의 `-낱말`·`!낱말`은 전에는 글자 그대로 찾았다. 이제 퀵몽땅검색(`kfind/names/src/query.rs`)과 같이 **그 낱말이 이름에 든 항목을 뺀다.**

| 입력 | 전 | 이제 |
|---|---|---|
| `계획 -초안` | 이름에 `계획`과 `-초안`이 모두 든 것 | `계획`이 들고 `초안`이 없는 것 |
| `계획 !초안` | 이름에 `계획`과 `!초안`이 모두 든 것 | 위와 같음 |
| `-초안`(뺄 낱말만) | `-초안`이 든 것 | `초안`이 없는 모든 항목(퀵몽땅검색과 같음) |
| `-` · `!` | 그 글자가 든 것 | 같음(SYMQUERY1) |
| `계획 -` | `계획`과 `-`가 모두 든 것 | `계획`과 같음(입력 중인 연산자로 보고 무시) |
| `--` · `!(` · `-_-` | 글자 그대로 | `-`·`(`·`_-`가 든 항목을 뺀다(퀵몽땅검색과 같음) |
| `- ext:txt`(새 문법) | 모든 txt(`-` 무시) | 이름에 `-`가 든 txt(퀵몽땅검색과 같음) |

`-`·`!` 하나만 있는 낱말은 같은 묶음에 다른 이름 낱말이나 낱말 제외가 없을 때만 그 글자를 찾는다. 와일드카드 제외(`-*.tmp`), `-(a|b)`, `ext:`·`size:`·`dm:` 같은 조건은 '다른 낱말'로 세지 않는다. 퀵몽땅검색의 규칙과 같다.

### 적용한 곳

| 곳 | 내용 |
|---|---|
| `docfit_core/timemachine/name_query.py` | 새 문법이 없는 입력도 `-낱말`·`!낱말`을 제외 목록(`excludes`)으로 읽는다. 제외 검사는 새 문법 여부와 관계없이 한다. `-`·`!` 단독 규칙은 새 문법 입력에도 `;` 묶음마다 적용한다 |
| 본문 색인 쪽(`content_search.py` `search_files`) | 위 해석을 그대로 쓰므로 코드는 바꾸지 않았다 |
| 파일명 색인 쪽(`docfit_app/file_name_index.py`) | 제외 낱말을 찾을 낱말로 보내지 않는다(전에는 `계획 -초안`을 `계획 초안`으로 보냈다). 받은 줄을 같은 해석으로 거른다. 뺄 낱말만 있는 입력도 파일명 색인에 묻는다 |
| 추가 폴더(`docfit_app/extra_name_folders.py`) | 제외 낱말이 있으면 같은 해석으로 거른다 |

제외는 앱의 다른 낱말처럼 **글자 그대로**(대소문자·NFC 무시) 비교한다. 파일명 색인에는 제외 낱말을 보내지 않고, 받은 뒤 앱이 거른다.

## 2. 두 구현의 일치

공용 사례표 `tests/fixtures/name_query_cases.json`에 합성 파일 2개(`설계-도면.dwg`, `느낌! 메모.txt`)와 사례 14건을 더했다. 기존 사례의 기대값은 그대로다(새 파일의 크기·날짜를 기존 사례에 걸리지 않게 골랐다). 이 사례표는 Rust(`ktm/tests/query_syntax.rs`, 실제 `kfind_names` 엔진)와 Python(`tests/test_name_query_syntax.py`)이 함께 읽는다.

더한 사례: `보고 -초안`, `보고 !주간`, `보고 -HWPX`, `photo -12`, `보고 -_`, `. -초안 -보고 -photo -계약`, `-`, `!`, `보고 -`, `보고 - !`, `. -초안 - -보고 -photo -계약`, `- ext:txt`, `! ext:txt`, `보고 -초안 ext:hwp;pdf`.

뺄 낱말만 있는 사례 앞에는 찾을 낱말 `.`을 붙였다. Rust 시험 색인에는 볼륨 뿌리(`Z:\synthetic`)도 항목으로 들어 있어, 뺄 낱말만 있으면 그 항목까지 나와 파일만 보는 Python 비교와 맞지 않기 때문이다. 뺄 낱말만 있는 입력은 앱 쪽 통합 시험(`FileSearchMinusTest`)과 기존 Rust 시험(`symbol_query.rs`의 `-★`)이 따로 확인한다.

Rust 쪽 코드는 바꾸지 않았다. Rust가 기준이고, 더한 사례를 고치지 않은 Rust 엔진이 모두 통과했다.

## 3. 시험

환경: `DOCFIT_FORBID_REAL_DATA=1`, 가짜 `USERPROFILE`(`CARGO_HOME`·`RUSTUP_HOME`은 원래 값), OneDrive 변수 제거, `CARGO_TARGET_DIR=E:/cargo-target/QMINUS1`. 파이프 시험은 가짜 파이프만 썼다.

### 수정 전 실패 확인

수정 전 코드에서 `tests.test_name_query_syntax`와 `tests.test_file_name_index`를 돌렸다. 35개 가운데 10개가 실패했다(건너뜀 1개).

| 시험 | 수정 전 |
|---|---|
| `NameQueryCasesTest.test_shared_cases`(새 사례 14건) | 실패 |
| `NameQueryCasesTest.test_minus_words_exclude_like_the_service`(새 시험) | 실패 |
| `FileSearchMinusTest` 3개(새 시험: 두 쪽 모두 제외, `-` 단독, 뺄 낱말만) | 3개 모두 실패 |
| `ExtraFolderSyntaxTest`(`계획 -나` 줄 추가) | 실패 |
| `test_symbol_words_keep_their_characters_without_becoming_operators`(기대값 4개 변경) | 4개 하위 시험 실패 |

### 옛 뜻에 묶여 있던 기존 시험의 변경

아래는 시험을 약하게 만든 것이 아니라, 옛 뜻(글자 그대로)을 새 뜻으로 바꾼 것이다.

- `test_name_query_syntax.py` `test_plain_words_keep_the_old_meaning`: `-초안`을 목록에서 빼고 `-`·`!`를 더했다. `-초안`은 새 시험이 제외로 확인한다.
- `test_file_name_index.py` `test_symbol_words_keep_their_characters_without_becoming_operators`: `--`·`!(`·`-_-`는 이제 제외라 파일명 색인에 보내는 찾을 낱말이 없다(`""`). `계획 -초안`은 `계획 초안` 대신 `계획`만 보낸다.
- `test_file_name_index.py` `test_typed_symbols_never_become_names_query_syntax`: 앞의 `-`는 이제 제외 연산자라, 낱말 가운데의 `-`·`;`가 문법이 되지 않는지 보도록 `-계획;ext` 대신 `예-계획;ext`로 바꿨다. 확인 내용(보내는 낱말에 기호가 섞이지 않고 그 파일이 나옴)은 같다.

### 최종 결과

| 대상 | 통과 | 실패 | 제외 |
|---|---:|---:|---:|
| `cargo test` kfind/names | 74 | 0 | 0 |
| `cargo test --test query_syntax` ktm(공용 사례표) | 5 | 0 | 0 |
| `cargo test` ktm 전체 | 350 | 0 | 1 |
| Python 관련 56개 모듈(모듈마다 따로 실행) | 697(건너뜀 23 포함) | 3 → 다시 돌려 0 | — |

Python 첫 실행에서 실패한 3개는 이번 변경이 지나지 않는 곳이다. 각각 따로 3번씩 다시 돌려 모두 통과했다.

- `test_timemachine_content_search` `test_3000_document_search_under_one_second`: 본문 검색 시간 1.021초(기준 1초).
- `test_timemachine_core` `test_query_speed_month_range`: 검색어 없는 기간 조회 0.65초(기준 0.5초).
- `test_realtime_index` `test_entry_point_indexes_without_gui_or_com_and_stops_on_request`: 상태 파일을 바꿔 쓰는 순간에 읽어 `PermissionError`.

Python은 `name_query`·`file_name_index`·`extra_name_folders`·`file_search`·`search_files`·`timemachine`을 언급하는 시험 모듈을 하나씩 돌렸다. Python 전체 `discover`, Flutter 시험, 한/글 COM 시험은 돌리지 않았다. 앱 화면은 바꾸지 않았다. Python 시험이 `tests/fixtures/timemachine_extract`의 표본 4개를 다시 써서 되돌렸다.

## 4. 남은 문제

- **타임라인 목록·달력**('이름 찾기' 기본 화면, `store.py`)은 새 문법이 없으면 지금도 입력 전체를 한 구절로 찾는다. 그래서 `계획 -초안`은 거기서 글자 그대로다. 이 작업의 범위(파일 검색)에 들지 않아 그대로 두었다.
- **비교 방식이 다르다.** 퀵몽땅검색은 기호를 빼고 비교한다(`-보고서초안`이 `보고서_초안.hwpx`도 뺀다). 앱은 다른 낱말처럼 글자 그대로 비교한다(`-보고서초안`은 `보고서_초안.hwpx`를 빼지 않는다). 공용 사례표에는 두 방식의 결과가 같은 사례만 넣었다.
- **`;` 묶음.** 새 문법이 없는 입력에서 앱은 `;`로 묶음을 나누지 않는다(전과 같음). 그래서 `보고; -초안`의 뜻이 퀵몽땅검색과 다르다.
- **뺄 낱말만 있는 입력**(`-초안`)은 파일명 색인에서 조사 폴더의 최근 항목을 상한(1000개)까지 받아 거르므로 `partial`이 될 수 있다. 새 문법의 `-*.tmp`와 같은 동작이다.
- **화면 도움말**에는 `-낱말` 설명이 없다(타임라인 목록과 뜻이 달라 이번에는 더하지 않았다).
- 실제 색인 서비스와 실제 앱 화면에서는 확인하지 않았다.
