# RTNAMES1 결과 — 앱 몽땅검색 '이름 찾기'가 파일명 색인(kfind)도 조회 (2026-11-29)

브랜치 `feature/RTNAMES1`. 커밋만 했다(푸시·태그·버전 번호 변경 없음).

## 바뀐 것

| 파일 | 내용 |
|---|---|
| `docfit_app/file_name_index.py` (새 파일) | 조사 폴더마다 `names_query` 조회, 후보 거르기, 디스크 속성 확인, 본문 색인 결과와 합치기 |
| `docfit_app/kfind_client.py` | `names_query` 추가. 연결 확인(status)을 거치지 않고 본문 검색의 연결 상태·재시도 간격을 바꾸지 않는다 |
| `docfit_app/timemachine_service.py` | `file_search` 가 두 결과를 합친다. `kinds`·`limit` 검사 |
| `docfit_core/timemachine/content_search.py` | `search_files(kinds=…)`. 무시되던 파일 형식 필터 수정 |

Rust·Flutter 코드는 바꾸지 않았다.

### 동작

- 범위: 설정의 조사 폴더 안, 설정의 적용 확장자, `Rules`(제외 폴더·이름·숨김)·`excluded_name`, 기간, limit. 조사 폴더가 없으면 묻지 않는다.
- 같은 경로(대소문자 무시)는 한 번만. 폴더(최대 50) 먼저, 각각 이름순. 보탤 것이 없으면 본문 색인 결과를 그대로 돌려준다.
- 형식을 고르면 두 원천 모두 그 형식의 파일만(폴더 제외).
- 파일명 색인의 크기·시각은 쓰지 않고 후보를 `os.lstat` 으로 확인한다(내용은 읽지 않음). 지워진 항목·링크·정션은 뺀다. 기간은 기존처럼 수정 시각 기준이다.
- 이름 일치 규칙은 기존과 같다(낱말이 모두 이름에 그대로 들어 있음). kfind 에 보낼 때만 ASCII 기호를 빼서 질의 문법으로 읽히지 않게 한다.
- 제한 시간: 파이프 조회 합계 0.5초, 전체 0.8초. 넘거나 실패하면 본문 색인 결과만 돌려준다.
- 검색 엔진 설정이 `legacy` 면 묻지 않는다.
- 항목 모양은 그대로다. 응답 최상위에 `names_index`(`ok`·`partial`·`unavailable`·`skipped`)를 더했다. 화면은 아직 읽지 않는다.
- `open` 의 조사 폴더 검사는 바꾸지 않았다.

## 응답 시간

합성 자료: 본문 색인 메타 20,000건 + 디스크 파일 3,000개(30폴더). `file_search` 명령 중앙값(15회, 응답 없음은 5회), 같은 PC.

| 질의(결과 수, 수정 후) | 수정 전 | 색인 없음 | 시험용 kfind | 응답 없는 파이프(가짜) |
|---|---|---|---|---|
| 본문 색인에만 있음(100) | 10.8ms | 11.7ms | 15.4ms | 524.8ms |
| 디스크에만 있음(100) | 8.6ms (0건) | 9.4ms (0건) | 19.3ms | 524.3ms |
| 디스크에만 3,000개(500, partial) | 8.2ms (0건) | 9.2ms (0건) | 62.6ms | 516.8ms |
| 일치 없음(0) | 8.2ms | 8.8ms | 10.0ms | 7.6ms ※ |

※ 앞선 조회의 가짜 파이프 스레드가 풀리지 않아 곧바로 실패한 값이다(가짜 파이프는 I/O 취소가 통하지 않는다). 응답 없는 서비스의 실제 비용은 위 세 줄의 약 0.5초로 본다.

처음 구현은 3,000개 질의가 341.9ms 였고, 폴더 판정을 폴더마다 한 번만 하고 제외 규칙 중복 검사를 없애 62.6ms 로 줄였다.

## 시험

환경: `DOCFIT_FORBID_REAL_DATA=1`, 가짜 USERPROFILE, OneDrive 변수 제거, Python 3.15. 시험용 kfind 는 `cargo build --release`(`CARGO_TARGET_DIR=E:/cargo-target/RTNAMES1`, `Finished release profile in 3m 11s`)로 만들고 전용 파이프·색인 위치, `--no-auto-names` 로 띄웠다.

- 새 시험 `tests/test_file_name_index.py` — 가짜 파이프 13건 + 시험용 kfind 통합 1건: `Ran 14 tests in 2.911s` / `OK`
- 수정 전(HEAD 사본)에서 같은 시험: `Ran 14 tests in 1.846s` / `FAILED (failures=6, errors=8)`
- 검색 관련 모듈(`test_*{timemachine,kfind,search,unified,distribution,content_index,hierarchy_bridge,file_name_index}*`, `KFIND_TEST_EXE` 지정): `Ran 540 tests in 65.948s` / `OK (skipped=16)`
  - 건너뜀 사유: KLIB_EXE·SEMI1·hierarchy·통합 검색 호스트 실행 파일 미지정, POSIX 전용, 유니코드 판 차이
- `flutter analyze`·`flutter test`·`cargo test`: 해당 코드를 바꾸지 않아 실행하지 않았다.
- 전체 `unittest discover` 는 실행하지 않았다.

통합 시험은 파일을 만든 뒤 `names_build` 를 부르고 곧바로 본문 색인 없이 검색한다. 공백·괄호·하이픈이 든 경로, 색인 폴더보다 아래인 조사 폴더, 기간·형식 필터를 함께 확인한다.

## 남은 문제·확인 못 한 것

1. **실시간 반영은 서비스 모드에서만 된다.** 사용자 모드 kfind 는 변경 기록을 따라가지 않아 새 파일은 `names_build`(또는 재시작) 뒤에 나온다. 서비스 모드의 USN 반영은 설치된 서비스를 건드리지 않아 확인하지 않았다.
2. 사용자 모드의 자동 색인 대상은 바탕 화면·문서·다운로드뿐이라, 그 밖의 조사 폴더는 서비스 없이는 보태지지 않는다.
3. 화면이 `names_index` 를 읽지 않아, 색인을 못 물었고 본문 색인에도 없으면 안내 없이 0건으로 보인다. 안내 문구 추가는 후속 과제다.
4. 조사 폴더·종류(폴더/파일)마다 최근 시각순 1,000개까지만 받는다. 넘으면 `partial` 이고 오래된 항목이 빠질 수 있다(특히 지난 기간 검색).
5. 응답 없는 서비스에서는 검색할 때마다 약 0.5초가 더 걸린다(재시도 간격을 두지 않음). 실제 명명 파이프의 시간 초과는 따로 재지 않았다.
6. ASCII 기호로만 된 검색어는 파일명 색인에 묻지 않는다.
7. OneDrive 온라인 전용 파일은 실물로 확인하지 않았다(`lstat` 만 쓰고 내용을 열지 않는 것은 시험했다). 사용자 모드 순회는 재분석 지점 폴더 안으로 들어가지 않으므로 OneDrive 폴더 포함 여부도 확인이 필요하다.
8. 본문 색인에 남은 지워진 파일이 결과에 나오는 기존 동작은 바꾸지 않았다.
9. (이번 변경과 무관) 관련 시험을 돌리면 `tests/fixtures/timemachine_extract/sample.*` 가 다시 쓰인다. 커밋 전에 되돌렸다.
