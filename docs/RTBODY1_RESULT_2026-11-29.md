# RTBODY1 결과 — 상주 작업으로 본문·위계 실시간 색인 (2026-11-29)

설계: [RTBODY1_DESIGN_2026-11-29.md](RTBODY1_DESIGN_2026-11-29.md). 기본값 **끔**. 설치본 실기는 하지 않았다.

## 만든 것
| 파일 | 내용 |
|---|---|
| `docfit_app/realtime_index.py` | 상주 작업 `--realtime-index`: 폴더 감시(ReadDirectoryChangesW), 대기열·모으기·재시도, 대조, 색인·kfind 전송, 상태 파일 |
| `docfit_app/realtime_control.py` | 켜기·끄기·상태. 자동 실행은 Run 값 `HwpAutoDocFit.RealtimeIndex` 하나만 |
| `docfit_app/realtime_lock.py` | 앱·상주 작업의 쓰기 순서 잠금 |
| `timemachine_service.py` | 설정 `realtime_index`, `realtime_status` 명령, 켜져 있을 때 앱 색인의 쓰기 차례, kfind 세대 따라가기 |
| `content_search.py` | `index_file(keep_on_error=)`, `flush()` |
| `hwp-auto-docfit.py`(CRLF 유지)·`resident.py`·`desktop_web_ui.py` | 진입점, 앱·사이드바 시작 때 설정에 맞춰 다시 띄움 |
| `update_service.py`·`installer/setup.iss` | 업데이트·설치·제거 전 종료, 제거 때 Run 값·상태 폴더 삭제 |
| 설정 화면 | 몽땅검색 → [확장자] 창의 '저장하면 바로 색인 (앱을 닫아도)' 스위치와 상태 한 줄 |

kagent 는 바꾸지 않았다(클립보드 기록 동의와 묶이지 않게, 위계 규칙이 Python 에만 있어서).

## 측정(이 PC, 합성 문서, 1회)
시험용 파이프의 실제 `kfind.exe --user`(release 빌드)와 상주 작업 프로세스. **저장 → kfind 검색 결과**:

| 형식 | 표본 | 중앙값 | 최대 |
|---|---|---|---|
| txt | 5 | 2.09초 | 2.12초 |
| md | 5 | 2.08초 | 2.12초 |
| hwpx(합성) | 5 | 2.11초 | 2.13초 |

- 대부분은 '조용 시간' 2초다. 저장 → 본문 색인 DB 반영(진입점 그대로의 프로세스 시험)도 약 2.1초.
- 쉬는 30초: CPU 0.05~0.06초, 작업 집합 32MB.
- 작은 txt 300개를 한꺼번에: 34.6초, 44.9초(두 번, 실패 0). 두 번째는 kfind 세대 기록용 status 요청을 더한 뒤이며, 그 영향인지 PC 상태 차이인지는 가리지 않았다.

## 시험
- 새 Python 시험 `tests/test_realtime_index.py` 37건, Flutter 시험 `timemachine_realtime_index_test.dart` 4건.
- 수정 전 확인: 새 모듈·위젯이 없으면 시험이 불러오기부터 실패한다. 추가로 복사본에서 보호 장치 7가지(옛 본문 지킴, 온라인 전용 건너뜀, 정션 거름, 앱 쓰기 차례, 설정 못 읽으면 중지, 설정 저장, 설치 전 종료)를 하나씩 없애면 해당 시험이 실패했다. 설치 시험은 처음에 못 잡아 범위를 좁혀 고쳤다. kfind 세대 시험 2건은 구현 전 실패를 확인했다.
- 전체 `python -m unittest discover -s tests`: 4,326건 통과, 74건 건너뜀(실패 0).
- `flutter analyze` 문제 0건, `flutter test` 전체 1,058건 통과·5건 건너뜀.
- `cargo test` kagent: 16 + 172 + 7 통과, 2 ignored, `autostart_registration…` 1건은 `--skip`(실제 HKCU). kagent/ffi: 45 통과.
- 설치 스크립트: 새로 넣은 `StopRealtimeIndex` 만 최소 스크립트로 ISCC 컴파일 확인(전체 설치 파일은 만들지 않음).
- 시험은 임시 폴더·가짜 레지스트리·시험용 파이프만 썼다. 실제 HKCU·설치본·실행 중 프로그램은 건드리지 않았다. 한/글 COM 은 쓰지 않았다.
- 참고: 전체 시험을 돌리면 `tests/fixtures/timemachine_extract/sample.*` 4개가 다시 만들어져 바뀐다. 커밋에는 넣지 않고 되돌렸다.

## 확인하지 않은 것·남은 일
1. **설치본 실기 전부**: PyInstaller 빌드에서의 `--realtime-index` 실행, 로그인 자동 실행, 설치·업데이트·제거 중 종료와 정리.
2. 실제 한/글이 저장하는 방식(임시 파일·이름 바꾸기·잠금), 실제 HWP(바이너리) 문서의 지연. 잠금은 공유 0 핸들로만 모의했다.
3. 실제 OneDrive 온라인 전용 파일(오프라인 속성으로 모의), 배터리 전원, 네트워크 폴더. 이동식 드라이브는 감시하지 않는다(30분 점검 몫).
4. **기존 동작(이 과제에서 안 고침)**: 앱의 전체·30분 색인은 바뀐 온라인 전용 파일을 읽어 내려받게 할 수 있다. 별도 과제가 필요하다.
5. 앱에서 직접 시작한 전체 색인의 Rust 일괄 단계 동안에는 상주 작업이 기다린다(문서 수에 따라 몇 분 가능).
6. 켜는 순간 이미 돌고 있던 앱 색인 작업은 쓰기 차례를 쓰지 않는다. 겹치면 SQLite 잠금에 걸려 상주 작업이 다시 시도한다.
7. 100MB 초과 문서, `search_backend_mode`가 sqlite 가 아닌 설정은 상주 작업이 색인하지 않는다.
8. 포터블 업데이트가 실패하면 상주 작업은 앱을 다시 켤 때까지 꺼져 있다.
9. 설치본에서만 켤 수 있다(소스 실행에서는 스위치가 막힌다).
