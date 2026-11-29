# KTMACT1 — 퀵몽땅검색 결과 다루기 (2026-11-29)

대상: `ktm/`(몽땅검색 단축키 창). 앱(Python·Flutter)은 바꾸지 않았다. 버전 번호·TODO.md 는 그대로다.

## 시작 전 확인
결과 목록에는 여러 개 선택·오른쪽 클릭 메뉴·끌어 놓기가 없었다. 추가로 확인한 기존 문제:
- 정렬(Ctrl+S)을 바꾸면 선택이 줄 번호로 남아 **다른 파일이 선택돼** 보였다.
- 바둑판 보기에서 둘째 줄 아래 카드를 누르면 윗줄 파일이 선택됐다.
- 결과 내 검색 등으로 숨은 줄도 Enter 로 열렸다.
- 파일 확인·열기를 화면 스레드에서 해서 끊긴 드라이브면 창이 멈출 수 있었다.

## 한 것
| 항목 | 동작 |
|---|---|
| 여러 개 선택 | Ctrl+클릭, Shift+클릭, Ctrl+Shift+클릭, Shift+↑↓·PageUp/Down. 경로 기준으로 기억 |
| 목록 변화 | 새 검색·쪽 이동·제외 폴더 변경: 비움. 정렬·늦은 결과: 같은 파일 유지. 필터로 숨거나 사라진 파일: 선택에서 제외(다른 파일로 대신하지 않음) |
| 클릭 설정 | `open_clicks` 1·2 유지. Ctrl·Shift 클릭은 열지 않음. **한 번 클릭 열기는 끌 수 있도록 누를 때가 아니라 놓을 때 연다** |
| 메뉴 | 오른쪽 클릭, 메뉴 키, Shift+F10: 열기·폴더 열기·파일 복사(CF_HDROP, 복사 효과)·경로 복사·이름 복사·속성(한 개일 때만). 삭제·이름 바꾸기·이동 없음 |
| 끌어 놓기 | `SHDoDragDrop`, 허용 효과 `DROPEFFECT_COPY` 하나뿐 |
| 여러 개 열기 | 2~20개는 확인 창(기본 단추 취소), 21개부터 거절. 폴더 열기는 같은 폴더를 한 번만 |
| 없는 파일·끊긴 경로 | 열기·복사·속성은 작업 스레드에서 확인(건당 3초, 응답 없는 드라이브는 한 번만 기다림). 끌기 시작 때는 전체 0.5초까지만 기다림. 이름과 이유를 상태 줄에 표시 |
| 실행 파일 | 열기 차단 규칙은 그대로. 복사·끌기·속성은 실행이 아니므로 로컬 경로 규칙만 적용 |

함께 고친 것: 위 '기존 문제' 네 가지, 경로 복사 단추의 클립보드 소유 창 지정(소유 창 없이 `EmptyClipboard` 하면 문서상 `SetClipboardData` 가 실패할 수 있음).

파일: `ktm/src/actions.rs`(판단), `shell.rs`(Windows 호출), `window_actions.rs`(창 연결), `window.rs`·`open.rs`.
의존성: 셸 데이터 객체를 쓰려고 `windows` 0.62(grid_core 와 같은 판)를 추가하고 `Cargo.lock`·`THIRD_PARTY_NOTICES.md` 를 갱신했다.

## 'Windows 메뉴 더 보기'(셸 IContextMenu) — 뺐다
- 제3자 셸 확장이 상주 단축키 프로세스(ktm) 안에 로드돼, 확장의 오류·멈춤이 검색창 전체의 오류·멈춤이 된다.
- 셸 메뉴에는 삭제·잘라내기·이름 바꾸기가 함께 나오고, 실행 파일의 '열기'가 기존 실행 차단을 우회한다.
- 하위 메뉴를 위해 `IContextMenu2/3` 메시지 전달이 필요하고, 끊긴 경로에서는 메뉴를 만드는 호출 자체가 화면 스레드를 붙잡는다.
- 실제 화면 시험 없이는 안전을 확인할 수 없다. 필요하면 별도 프로세스에서 띄우는 설계를 따로 하는 것이 맞다.

## 시험
환경: `DOCFIT_FORBID_REAL_DATA=1`, 가짜 USERPROFILE·LOCALAPPDATA·APPDATA·TEMP, OneDrive 변수 제거, 합성 자료만.

### 새 시험이 수정 전에 실패하는 것 확인
- 빈 구현으로 `actions` 19개: `0 passed; 19 failed`
- 빈 구현으로 추가 6개(`open_all`·`split_existing`·`validate_local`·`shell` 3개): `24 passed; 6 failed`
- 기존 계산식으로 바둑판 위치 1개: `0 passed; 1 failed`
- 창 메시지 번호 중복 1개: `0 passed; 1 failed`. 새 알림 번호가 `lifecycle::QUIT`(WM_APP+23)과 겹친 것을 개발 중 발견해 +24 로 바꿨다.

### `cargo test` (ktm)
변경 전(첫 실행): `app_host` 1건 실패 — 공용 임시 폴더에 같은 PID 이름의 잔여 폴더가 있어 "합성 코퍼스 경로가 이미 있습니다". TEMP 를 격리한 뒤 전부 통과.

| 대상 | 변경 전 결과 줄 | 변경 후 결과 줄 |
|---|---|---|
| lib | ok. 283 passed; 0 failed; 1 ignored | ok. 309 passed; 0 failed; 1 ignored |
| main(bin) | ok. 3 passed; 0 failed | ok. 4 passed; 0 failed |
| tests/app_host | ok. 1 passed | ok. 1 passed |
| tests/measured_layout | ok. 5 passed | ok. 5 passed |
| tests/theme_capture | ok. 2 passed | ok. 2 passed |
| tests/unified_folders | ok. 1 passed | ok. 1 passed |
| tests/unified_pages | ok. 7 passed | ok. 7 passed |
| tests/unified_related | ok. 4 passed | ok. 4 passed |
| tests/unified_search | ok. 1 passed | ok. 1 passed |
| tests/zero_results | ok. 6 passed | ok. 6 passed |
| doc-tests | ok. 0 passed | ok. 0 passed |
| 합계 | 313 passed, 0 failed, 1 ignored | **340 passed, 0 failed, 1 ignored** |

무시 1건은 기존의 수동 측정 시험(`benchmark_combined_search_10k_synthetic_index`)이다.

CI 와 같은 방식: `cargo test --release --locked --lib` → `ok. 309 passed; 0 failed; 1 ignored`, `cargo build --release --locked` → 성공(경고 없음).

### Python (관련)
| 모듈 | 결과 |
|---|---|
| tests.test_ktm_service | Ran 9, OK |
| tests.test_ktm_status_polling | Ran 10, OK |
| tests.test_unified_search_host | Ran 13, OK (skipped=1) |
| tests.test_distribution_build | Ran 15, OK |
| tests.test_native_tasks | Ran 13, OK |
| tests.test_sidebar_launch | Ran 20, OK |
| tests.test_kfind_process | Ran 16, OK |

Flutter: 앱 쪽을 바꾸지 않아 실행하지 않았다.

### 시험 범위의 한계
단위 시험은 선택·클릭 판단, 메뉴 항목, 열기 상한·확인, 경로 확인, CF_HDROP 바이트, 셸 데이터 객체의 형식 읽기까지다. 클립보드 내용·화면·다른 프로그램은 건드리지 않았다. **창 연결 코드(`window_actions.rs`)는 빌드와 코드 검토만 했고 실제 입력으로 시험하지 않았다.**

## 확인 못한 실기 항목
1. Ctrl·Shift 클릭, Shift+방향키의 선택 표시와 현재 줄 테두리(밝은·어두운·고대비 테마).
2. 한 번/두 번 클릭 설정 각각에서 열기(한 번 클릭은 놓을 때 열림).
3. 오른쪽 클릭·메뉴 키·Shift+F10 의 메뉴 위치, 입력칸 메뉴가 겹쳐 뜨지 않는지, 한글 조합 중 동작.
4. 파일 복사 후 탐색기·한/글·메일에 붙여넣기(원본이 남는지).
5. 탐색기(같은 드라이브 포함)·바탕 화면·메일·메신저로 끌기: 항상 복사인지, Shift 를 눌러도 이동이 안 되는지, 취소(Esc).
6. 관리자 권한 프로그램으로 끌기(Windows 제한으로 안 될 수 있음).
7. 경로 복사·이름 복사의 붙여넣기 결과.
8. 속성 창이 뜨고 앞으로 나오는지, 닫힐 때까지 유지되는지.
9. 여러 개 열기 확인 창, 연결 앱이 앞으로 나오는지(열기를 작업 스레드로 옮김).
10. 끊긴 네트워크 드라이브에서 열기·복사·끌기의 대기 시간과 안내.
11. 바둑판 보기의 클릭 위치, 사이드바가 열린 상태, 150%·200% 배율.
12. 트레이 종료·설치 갱신 때 종료가 그대로 되는지.

## 남은 문제
- 열기가 끝나기 전에 Esc 로 창을 닫으면 실패 안내가 보이지 않는다.
- 필터(결과 내 검색·파일 종류)를 건 상태에서 방향키·휠·Alt+숫자는 여전히 숨은 줄까지 줄 번호로 움직인다(기존 동작). 숨은 줄은 열리지 않고 "선택한 결과가 없습니다"가 나온다. 스크롤 위치 계산도 같은 이유로 어긋날 수 있다.
- 바둑판 보기의 마우스 올림 표시와 스크롤 단위는 목록 기준 계산이다(기존 동작).
- 여러 개 선택 중 휠은 선택을 유지하고 현재 줄(미리보기)만 옮긴다.
- 'Windows 메뉴 더 보기'는 위 이유로 없다.
