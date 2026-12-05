# BENCHEV3 — 검색 성능 비교(몽땅검색 대 Everything) 앱 기능과 설정 켜고 끄기 (2026-12-04 지시, 2026-12-05 작업)

- 작업: `feature/BENCHEV3` (BENCHEV2 `feature/BENCHEV2` 를 먼저 병합하고 그 위에서 작업)
- 측정 도구는 BENCHEV2 의 `bench/search_vs_everything.py` 를 그대로 쓴다. 앱은 그 도구를 안전하게 돌리는 껍데기만 더했다.

## 1. 사용자가 보는 것

| 위치 | 끔(기본) | 켬 |
|---|---|---|
| 앱 설정 → 일반(몽땅검색 묶음) | '검색 성능 비교(Everything)' 스위치만 보임 | 스위치 아래 **[검색 성능 비교 열기]** 단추 |
| 퀵몽땅검색 트레이 메뉴(오른쪽 클릭) | 항목 없음 | **'검색 성능 비교'** → 앱의 비교 화면(전용 창) |
| 퀵몽땅검색 설정 창 → 마지막 탭 | '검색 성능 비교(Everything)' 끔 | 켬 + '검색 성능 비교 열기' 줄 |
| 비교 화면(앱 `--screen 17`) | '설정에서 켜 주세요' 안내만, 아무 명령도 보내지 않음 | 아래 화면 |

설정 문구: "내 PC에서 몽땅검색과 Everything 의 검색 속도를 비교해 봅니다. 비교하는 동안 CPU 를 잠깐 씁니다."

비교 화면(켬):
- Everything 감지 카드: 찾으면 "비교하는 동안 비교용 Everything 을 따로 잠깐 띄워요. 평소 쓰는 Everything 과 그 설정·색인은 그대로 둡니다.", 없으면 "이 PC에서 Everything 을 찾지 못했어요. 몽땅검색만 측정합니다."(설치 권유 없음)
- 비교 범위: **빠른 비교(합성 자료 1만 파일, 내 파일은 읽지 않음)** / **내 폴더 선택**(폴더 고르기 → 시작 때 "선택한 폴더를 읽어 색인을 만들어 비교해요" 확인 창, [그만두기]/[읽어서 비교하기])
- 진행: 막대 + "비교하는 중 · 질의 n/N · 단계", [취소]. 사용자가 검색 창을 쓰면 "검색 창을 쓰는 중이라 잠시 멈췄어요"
- 결과: 요약 문장(중앙값 비교·몇 배·건수 같은 질의 수), 질의 종류별 표(몽땅검색 ms · Everything ms · 같은 건수 · 겹침), 메모리(색인 직후 전용 메모리), 주의 문장('폴더 색인' 인스턴스라 평소 Everything 과 색인 방식이 다름)
- **경로·파일명 보이기** 스위치(기본 끔): 끄면 화면·저장 파일 모두 폴더 경로와 '한쪽에만 나온 파일' 예시를 뺀다
- [결과 저장(JSON)] / [결과 저장(문서 .md)]: 사용자가 고른 위치(저장 대화상자)

캡처(합성 데이터, 기존 OUTPANEL1 방식 `flutter_ui/test/benchev3_capture_test.dart`, `BENCHEV3_CAPTURE_DIR` 있을 때만 PNG): 밝게·어둡게 × 끔/준비/Everything 없음/진행/결과 10장을 만들어 확인했다(파일은 커밋하지 않음).

## 2. 연결 방식과 이유

| 결정 | 이유 |
|---|---|
| 측정은 **파이썬 서비스** `docfit_app/search_compare_service.py`(브리지 이름 `search_compare`) | 측정 도구(BENCHEV2)가 파이썬이고, Everything IPC·kfind 파이프 클라이언트·합성 자료 생성기가 이미 시험돼 있다. 앱의 다른 기능(qms_bench·문서뷰 등)과 같은 '화면 = Flutter, 일 = 파이썬 서비스' 구조 |
| 화면은 **Flutter** `features/search_compare/search_compare_screen.dart` | 앱 설정 화면이 Flutter. 진행·표·확인 창을 같은 모양으로 |
| 설정 키(앱) **`search_compare_everything`**, 기본 `False`, `settings_schema.DEFAULTS` + 골든 `docs/settings_defaults.json` + `configuration_service` 라벨·묶음 '몽땅검색' | 앱 설정 화면이 `configuration_service.fields()` 로 그린다. 키가 없는 옛 설정 파일은 기본값(끔)으로 읽힌다(시험). Win32 설정 창(settings_win)의 라벨·안내도 같이 넣었다(같은 골든을 읽음) |
| 설정 키(퀵몽땅검색) **`search_compare`**, 기본 `false`, `ktm/src/settings.rs` | 퀵몽땅검색은 자기 설정 파일(`%LOCALAPPDATA%\HwpAutoDocFit\ktm\settings.json`)을 쓴다. `#[serde(default)]` 라 옛 파일은 끔으로 읽힌다(시험). 두 파일은 따로 저장된다(앱 설정을 켜도 퀵몽땅검색 메뉴는 자기 설정을 따른다) |
| 퀵몽땅검색 메뉴는 **앱 화면을 연다**(`HWP_AutoDocFit.exe --screen 17`) | ktm(Rust)에는 측정 도구가 없다. 앱의 전용 창 방식(`--screen N`, 사이드바와 같은 길)을 쓰고, 17 은 탭이 아닌 화면(`screen_mode.EXTRA_SCREENS`). 앱 위치: `DOCFIT_APP_EXE` → `%LOCALAPPDATA%\Programs\HWP_AutoDocFit`(설치 기본) → 앱 꾸러미 안. 못 찾으면 "앱의 설정 → 몽땅검색에서 열어 주세요" |
| 기존 '검색 벤치마크'(탭 15, 개발자 모드, `qms_bench`)는 **그대로** | 그쪽은 사용자의 실행 중인 Everything 에 질의한다(BENCHEV2 에서 지적). 이번 기능과 섞지 않았다. 일반 사용자 경로는 이번 기능 하나 |
| 설치본 포함: `HWP_AutoDocFit.spec` datas 에 bench 도구·질의 사례·SEARCHQ1 질의·합성 자료 생성기 | 서비스가 `_MEIPASS/bench` 에서 읽는다(설정이 켜진 뒤 처음 시작할 때만 가져옴) |

## 3. 안전·자원

- **끔이면 0**: 브리지(`desktop_web_ui.search_compare`, `application_service`)는 설정이 꺼져 있으면 서비스를 만들지 않고 `{'enabled': False}`/FEATURE_OFF 로 답한다. 서비스도 끔이면 `state` 외 모든 명령을 거절하고, Everything 탐색·kfind 탐색·도구 가져오기·스레드·엔진·대화상자를 하나도 부르지 않는다(대역 호출 수 0 시험). Flutter 화면은 끔이면 `state` 한 번만 보내고 폴링하지 않는다(시험). 설정 화면은 저장된 값이 켬일 때만 단추를 그린다(끔이면 `search_compare` 호출 없음 시험). 퀵몽땅검색은 끔이면 메뉴 항목이 없고 `open_compare(false)` 는 환경·파일을 보기 전에 돌아온다
- **사용자의 Everything 은 그대로**: BENCHEV2 도구가 설치본 Everything.exe 를 임시 작업 폴더로 복사해 `-instance <고유 이름>`·작업 폴더 ini/db(폴더 색인만, app_data=0)로 띄우고, 질의는 프로세스 번호를 확인한 그 인스턴스 창에만, 끝낼 때는 우리가 띄운 번호만 끝낸다(`-exit` 미사용). Everything 탐색은 흔한 설치 위치의 **파일 존재만** 본다(실행 중 프로세스·레지스트리 안 봄)
- **정리**: 끝·취소·실패·설정 끔·앱 종료 모두 → 우리가 띄운 엔진 종료 + 임시 작업 폴더(`%TEMP%\docfit-searchcompare-*`, 말뭉치·엔진 색인·Everything 복사본) 삭제. 엔진 프로세스는 생성 즉시 '닫히면 안의 프로세스를 끝내는' 작업 개체(Job, KILL_ON_JOB_CLOSE)에 넣어 앱이 갑자기 끝나도 남지 않게 했고, 정상 종료는 `atexit` 로 취소·정리한다. 취소는 색인 대기 중에도 바로 엔진을 끝낸다
- **낮은 우선순위**: 엔진은 `BELOW_NORMAL_PRIORITY_CLASS | CREATE_NO_WINDOW`, 측정 스레드는 `THREAD_PRIORITY_BELOW_NORMAL`
- **양보**: 질의 하나를 보내기 전마다 확인 — 퀵몽땅검색 창이 보이거나 앱 몽땅검색에서 최근 5초 안에 검색(`*_search` 명령)했으면 멈추고 기다린다('paused'). 멈춘 시간은 응답 시간에 들어가지 않는다(질의 왕복 밖). 실시간성 측정 질의는 멈추지 않는다(반영 시간이 부풀므로)
- **네트워크 없음**: 서비스·도구에 네트워크 코드 없음(소스 시험). 폐쇄망 모드와 무관
- **내 폴더 비교**: 확인(`confirmed`) 없이는 시작 거절. 링크·정션 폴더 거절. 사용자 폴더에는 아무것도 쓰지 않는다(실시간성 시험 파일은 작업 폴더 안, 시험으로 확인)
- **가리기**: 화면 `view` 와 저장 JSON·MD 는 기본으로 폴더 경로와 '한쪽에만 있는 항목' 예시(`samples`)를 뺀다(`paths_hidden: true`). 켜면 보인다

## 4. 시험 (격리 환경: DOCFIT_FORBID_REAL_DATA=1, 가짜 USERPROFILE·APPDATA·LOCALAPPDATA, OneDrive 변수 제거, CARGO_HOME·RUSTUP_HOME·PUB_CACHE 는 원래 값)

(아래 '결과' 절에 실제 숫자)

새 시험:
- `tests/test_benchev3_search_compare.py`(파이썬): 설정 기본 끔·라벨·묶음, 옛 설정 파일(키 없음) 끔으로 읽기·저장 왕복, 골든, **끔이면 호출 0**, 브리지가 끔이면 서비스를 만들지 않음, 빠른 비교 완료(행·요약·메모리·진행 n=N·작업 폴더 비움), Everything 없음 → 몽땅검색만(설치 권유 없음), 취소·정리, 실행 중 설정 끔 → 취소·정리, 켜고 끄기 반복 뒤 스레드·파일 없음, 앱 종료(shutdown) 정리, 사용자 검색 중 멈춤·재개, 앱 몽땅검색 검색 알림, 폴더 확인 필수·잘못된 폴더 거절, 폴더 결과 가리기·보이기, 사용자 폴더 무변경, 저장 JSON·MD 가림/보임, 결과 없음·대화상자 취소, 전용 창 17, 도구 고리(플래그·작업 개체), Everything 탐색은 파일만, 설치본 포함, 네트워크·`-exit` 없음
- `flutter_ui/test/search_compare_screen_test.dart`: 끔 → 안내만·`state` 1회, 빠른 비교 시작→진행(n/N·취소)→표·요약·메모리·저장(가림), 취소, 폴더 확인 창(그만두기/동의 → confirmed), 경로 보이기, Everything 없음, 설정 화면 단추 끔/켬·열기, 화면 번호 17
- `ktm`: `settings::search_compare_is_off_by_default_and_for_old_files`, `tray::compare_menu_item_only_when_enabled`, `compare::*` 5개(후보 순서·첫 존재·`--screen 17`·끔이면 실행 안 함·문구)

수정 전 실패 확인: 파이썬 새 시험은 서비스만 먼저 쓴 상태에서 돌려 3 실패·4 오류(설정 키·골든·도구 고리 없음 등), ktm 은 필드·메뉴 함수가 없어 컴파일 오류 8개, 전용 창 17 은 옛 `screen_mode.parse` 가 거절함을 확인했다. Flutter 새 시험은 새 화면 파일을 대상으로 해 수정 전에는 컴파일되지 않는다(설정 단추 시험은 옛 설정 화면에 단추가 없어 실패).

## 5. 결과 (2026-12-05, 격리 환경)

| 시험 | 결과 |
|---|---|
| 파이썬 새 시험 `tests.test_benchev3_search_compare` | 23개 통과(42.8초) |
| 파이썬 전체 `unittest discover -s tests` | 4488개 중 실패 1, 건너뜀 74(2927초). 실패 1개는 `test_doc_inspector.test_plain_hwpx_draft_but_marked_report_keeps_format` — 이번 변경과 무관한 파일이고, 단독 실행 시 9/9 통과(다른 시험 순서에 따른 간헐 실패) |
| ktm `cargo test` | 전부 통과(라이브러리 331 통과·1 무시 + 통합 시험 묶음 모두 통과, 새 시험 7개 포함) |
| settings_win `cargo test` | 17 + 15 통과 |
| `flutter analyze` | 문제 없음 |
| Flutter 새 시험(`search_compare_screen_test`·`benchev3_capture_test`) | 9 통과 + 1 건너뜀(캡처 폴더 없을 때) / 캡처 폴더 지정 시 1 통과, PNG 10장 확인 |
| Flutter 전체 `flutter test` | 1091 통과·6 건너뜀·1 실패. 실패는 `library_explorer_test` 'Delete는 …' — 이번 변경과 무관하고 단독 실행 17/17 통과(파이썬 전체 시험과 동시에 돌려 부하 때 시간 초과) |

시험 도중 `tests/fixtures/timemachine_extract/sample.*` 가 다시 만들어져 바뀌었으나(크기 같음, 시각 정보만 다름) 커밋하지 않고 되돌렸다.

## 6. 남은 문제·한계

- 퀵몽땅검색과 앱의 설정은 파일이 달라 따로 켠다(앱 설정을 켜도 퀵몽땅검색 메뉴는 자기 설정이 켜져야 보인다). 한쪽을 켜면 다른 쪽도 켜는 동기화는 하지 않았다
- 퀵몽땅검색이 앱을 찾는 곳은 `DOCFIT_APP_EXE`·설치 기본 위치·앱 꾸러미 안 세 곳이다. 다른 위치에 설치한 경우 앱 설정 화면에서 열어야 한다
- Everything 은 BENCHEV2 와 같이 '폴더 색인' 인스턴스로만 잰다(평소 NTFS 볼륨 색인과 속도가 다를 수 있음 — 화면에 주의 문장)
- 앱 창 닫기 절차에 직접 고리를 걸지 않고 `atexit` + 작업 개체에 맡겼다. 강제 종료라도 작업 개체가 엔진을 끝내지만, 임시 작업 폴더는 그 경우 남을 수 있다(`%TEMP%\docfit-searchcompare-*`, 다음 실행에서 지우지는 않음)
- 빠른 비교의 '질의 n/N' 의 N 은 추정치다(엔진 하나가 시작에 실패하면 끝날 때 n=N 으로 맞춘다)
