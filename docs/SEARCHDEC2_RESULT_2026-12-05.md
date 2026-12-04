# SEARCHDEC2 — 기존 앱 사용자에게도 통합 보기 기본 켬 (2026-12-05)

브랜치 `feature/SEARCHDEC2`(기준 `a9e2a2e6`, v2.2.127 후보 INTEG127). 커밋만 했다(푸시·태그·버전 번호·TODO.md 변경 없음). 합성 자료만 썼고 설치본·설치된 색인 서비스·자동 실행·사용자 설정·데이터·실행 중인 앱은 건드리지 않았다. 시험은 `DOCFIT_FORBID_REAL_DATA=1`, 가짜 `USERPROFILE`, OneDrive 변수 제거로 돌렸다.

## 1. 결정과 바꾼 것

SEARCHDEC1 남은 문제 1: 앱은 설정을 저장할 때마다 `unified_view: false`를 자동으로 함께 써 왔으므로, '저장 값이 있으면 존중'으로는 기존 사용자 대부분이 끔으로 남았다. 사용자 결정(2026-12-05): 퀵몽땅검색과 같은 방식 — **사용자가 통합 보기 칩에서 직접 고른 값만 존중**하고, 자동으로 저장된 값은 새 기본(켬)으로 읽는다.

| 곳 | 전(SEARCHDEC1) | 이제 |
|---|---|---|
| 설정 읽기 `_parse_settings` | `unified_view`가 참/거짓이면 그대로 | 표시 `unified_view_user_set: true` **와** 참/거짓 `unified_view`가 함께 있을 때만 그 값. 그 밖(표시 없음·거짓·형 틀림, 값 없음·형 틀림)은 새 기본(켬) |
| 칩 `unified_view_set` | 값만 저장 | 값과 `unified_view_user_set: true`를 함께 저장 |
| 다른 설정 저장 `settings_set` | `unified_view`만 이어 씀 | 표시가 있으면 표시도 이어 쓴다. 표시가 없으면 쓰지 않는다(칩을 누르지 않은 사용자는 계속 '고르지 않음') |
| Flutter 화면 | — | 바꾸지 않음. 칩(`tm-unified-toggle`)만 `unified_view_set`을 부른다(확인함) |

### 방식: 저장 파일을 옮기지 않고 읽을 때 해석

- 앱을 켤 때 설정 파일을 고쳐 쓰지 않는다. 읽기만 해서 '고르지 않은 값 = 기본'으로 해석한다. 이유: (1) 사용자 설정 파일을 시작할 때 쓰지 않아도 되고(쓰기 실패·동시 실행 위험 없음), (2) 퀵몽땅검색(`unified_search_chosen`, 읽을 때 해석)과 같은 방식이라 두 프로그램의 판정이 같고, (3) 기본값을 다시 바꾸더라도 '고르지 않은' 사용자는 자동으로 따라온다.
- 이름은 지시 예를 따라 `unified_view_user_set`(앱 값 이름 `unified_view`에 맞춤). 표시는 참일 때만 파일에 둔다(`realtime_index`와 같은 방식).
- 형이 틀린 값은 '온전하지 않은 설정'으로 세지 않는다(실시간 색인 상주 작업 `read_settings_file`이 설정 전체를 버리지 않게). 전과 같다.

### 호환

| 경우 | 결과 |
|---|---|
| 설정 파일 없음(새 설치), 파일을 지워 초기화 | 켬 |
| 읽지 못하는 파일 | 켬(기본값, 전과 같은 손상 처리) |
| 옛 파일 `unified_view: false`(표시 없음) | **켬**(이번 변경) |
| 옛 파일 `true` / 값 없음 / 형 틀림 | 켬 |
| 새 파일, 칩으로 끔(`false` + 표시) | 끔 유지(재시작·다른 설정 저장 뒤에도) |
| 새 파일, 칩으로 켬 | 켬 |
| 표시가 `false`나 참/거짓이 아닌 값 | 고르지 않은 것으로 보고 켬 |
| 새 파일을 옛 판 앱이 읽음 | 옛 판은 표시를 모르고 `unified_view` 값만 읽는다. 칩으로 끈 사용자는 끔, 그렇지 않으면 새 판이 저장한 `true` |

- 옛 파일(false, 표시 없음) 사용자가 새 판에서 다른 설정을 저장하면 파일에는 해석된 값 `true`가 표시 없이 저장된다. 그 뒤 옛 판으로 되돌리면 옛 판에서도 켬이 된다(옛 판도 통합 보기를 지원하는 판이면 그대로 동작, ktm이 없으면 아래 물러서기).
- 몽땅검색 설정에는 별도 '설정 초기화' 명령이 없다(`content_index_reset`은 색인만 지우고 설정은 두며, 앱 전체 설정 `settings.json`과 몽땅검색 `timemachine.json`은 다른 파일). 초기화는 파일이 없는 경우와 같아 켬이다.

### 퀵몽땅검색(ktm)과의 일치

- 두 프로그램은 설정 파일이 따로다(앱 `timemachine.json`의 `unified_view`, 퀵몽땅검색 `settings.json`의 `unified_search`). 앱이 ktm 설정을 읽거나 쓰지 않고, ktm도 앱 값을 읽지 않는다(코드 검색으로 확인).
- 판정 규칙이 이제 같다: 직접 고르지 않았으면 둘 다 켬, 직접 고른 값은 각자 그대로. 따라서 **사용자가 한쪽에서 직접 바꾸지 않는 한 두 값은 다르지 않다.** 한쪽에서만 끄면 그쪽만 끔(각 화면의 선택으로 보고 서로 맞추지 않음 — 맞추려면 별도 결정 필요).
- ktm은 이번에 바꾸지 않았다(SEARCHDEC1 그대로).

### 물러서기(그대로)

`settings_get`은 ktm.exe가 없거나 예전 판(`--search-host` 없음)이면 저장 값과 상관없이 `unified_view=false`, `unified_available=false`를 보내 3탭으로 연다. 저장 값·표시는 바꾸지 않는다(기존 시험 `test_missing_or_old_ktm_falls_back…` 통과).

## 2. 시험

### 새·고친 시험(`tests/test_unified_search_host.py`)

| 시험 | 내용 | 수정 전 |
|---|---|---|
| `test_only_values_the_user_chose_are_kept_and_old_auto_saved_values_get_the_new_default` | 값×표시 10가지(옛 false만 → 켬, 직접 끔 → 끔, 직접 켬 → 켬, 없음 → 켬, 형 틀림들). `read_settings_file`도 같은 값·온전 | **실패**(`(False, None)`이 끔) |
| `test_old_auto_saved_false_turns_on_for_a_restarted_app_and_stays_on_after_other_saves` | 옛 파일로 앱 재시작 → 켬, 다른 설정 저장 뒤 표시가 생기지 않고 켬 | **실패** |
| `test_choice_from_the_chip_is_marked_and_survives_restart_and_other_saves` | 칩 끔·켬·끔마다 표시 저장, 다른 설정 저장·재시작 뒤 유지 | **실패** |
| `test_missing_or_deleted_settings_file_means_on` | 직접 끈 뒤 파일을 지우면 켬, 망가진 파일도 켬 | 통과(지금 동작을 지키는 시험) |

고친 기존 시험: SEARCHDEC1의 `test_saved_files_keep_their_value_and_files_without_it_get_the_new_default`는 '표시 없는 false = 끔'을 고정했는데 이번 결정과 반대라 위 첫 시험으로 바꿨다(사례를 4 → 10가지로 늘림, 엄격도 같거나 높음). 다른 시험은 바꾸지 않았다.

### 결과

| 대상 | 결과 |
|---|---|
| `tests.test_unified_search_host` | 19개 통과, 건너뜀 1(실제 호스트 시험, 실행 파일 미지정) |
| Python 관련 21모듈(몽땅검색 서비스·`unified_view`를 쓰는 모든 시험 + `test_searchdec1_name_compare`, 모듈마다 따로) | **325개**(최종 회차 기준), 실패 0, 건너뜀 7 |
| 　└ `test_realtime_index` | 처음 회차와 재실행 1회에서 `ProcessTests.test_entry_point_indexes_without_gui_or_com_and_stops_on_request` 오류 1건(실제 하위 프로세스·시간 기반 시험, 같은 PC에서 다른 세션 작업이 돌던 중). 단독·재실행 6회 중 5회 통과. 이번 변경과 닿지 않는 경로로 보며 SEARCHDEC1에도 같은 흔들림이 기록돼 있다 |
| 　└ `test_tk0_direct_reads` | 첫 회차 임시 파일 지우기 `PermissionError`(WinError 32, 다른 프로세스가 사용 중), 재실행 19개 통과 |
| `flutter analyze` | 문제 없음 |
| `flutter test test/timemachine_unified_test.dart` | 25개 통과 |
| cargo ktm | 돌리지 않음(Rust 코드 변경 없음) |

## 3. 남은 문제

1. 앱과 퀵몽땅검색의 통합 보기 선택은 서로 맞추지 않는다(한쪽에서만 직접 끄면 그쪽만 끔). 맞추려면 결정 필요.
2. 설정 파일을 손으로 고쳐 `false`만 둔 앱 사용자도 켬이 된다(퀵몽땅검색과 같음). 표시를 함께 적으면 유지된다.
3. 실제 설치본·기존 사용자 설정 파일로는 확인하지 않았다(합성 파일로만 시험).
4. `test_realtime_index` 프로세스 시험의 간헐 오류는 원인을 따로 보지 않았다.
