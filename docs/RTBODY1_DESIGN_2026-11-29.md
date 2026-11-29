# RTBODY1 설계 — 상주 작업으로 본문·위계 실시간 색인 (2026-11-29)

## 1. 목표
저장한 문서를 **앱을 닫아도** 곧 본문·위계 검색할 수 있게 한다(TODO '실시간 색인 3단계', 사용자 지시 2026-11-29). 기본값 끔.

## 2. 지금 구조(조사)
| 구성 | 지금 하는 일 | 이 과제에서 |
|---|---|---|
| `kagent.exe`(Rust) | 몽땅클립보드 기록·팝업. 로그인 자동 실행(Run `HwpAutoDocFit.KAgent`). `watch.rs`(ReadDirectoryChangesW)로 캡처 폴더·타임라인 폴더 감시, `timeline.rs`는 **파일 내용을 읽지 않고** 이름·시각만 기록 | **쓰지 않는다**(아래 3절) |
| `timemachine_service.py` | 본문 색인(`timeline-content.sqlite`, `ContentSearchIndex`), 위계(Python 규칙이 유일한 기준), kfind ingest. 자동 색인은 앱이 떠 있고 쉬는 시간일 때 30분 간격 | 전체 점검·초기화는 그대로 앱 |
| `kfind` | 색인 서비스(관리자) 또는 사용자 모드(앱이 띄우고 앱이 끝나도 돎) | 상주 작업이 문서 단위 ingest/remove |
| 화면 없는 작업 프로세스 | `HWP_AutoDocFit.exe --resident`(사이드바와 수명 같음), `--native-tasks`: Tk·COM 초기화 전에 갈라진다 | 같은 방식의 `--realtime-index` |
| 설치·제거 | `installer/setup.iss`: 창 없는 도우미 종료, `[Registry]`의 `uninsdeletevalue` | Run 값 정리와 종료 요청 추가 |

## 3. kagent 를 쓰지 않는 이유
1. kagent 는 **클립보드 기록 동의**를 한 사용자만 켠다. 실시간 색인을 켠다고 클립보드 기록기가 돌면 안 된다.
2. 본문 추출·위계 판정은 Python 에만 있다(`content_search.classify_paragraph_levels`). kagent 에 넣으면 규칙이 둘이 된다.
3. kagent 의 자동 실행·업데이트·종료 수명에 새 기능이 얽히지 않는다.

→ 앱 실행 파일의 화면 없는 모드 `--realtime-index`(별도 Run 값 `HwpAutoDocFit.RealtimeIndex`). 감시 방식(ReadDirectoryChangesW, 잠깐 모으기, 넘침 처리)은 `watch.rs`와 같게 한다.

## 4. 담당(한 곳)
| 일 | 담당 |
|---|---|
| 저장·이름 바꾸기·삭제의 **실시간 반영** | 상주 작업(앱이 떠 있든 아니든 항상) |
| 전체 훑기·30분 점검(안전망)·색인 초기화·타임라인(`timeline.db`) | 앱 |
| `timeline-content.sqlite`·kfind **쓰기 순서** | 프로세스 사이 잠금 하나(`realtime-index/write.lock`) |

- 상주 작업은 `timeline.db`를 열지 않는다.
- 상주 작업은 **문서 하나마다** 잠금을 잡고 놓는다. 기다리는 동안 `waiting.lock`을 쥔다.
- 앱은 색인 중 문서 경계에서 `waiting.lock`이 잡혀 있거나, 멈춰 기다리게 될 때(쉬는 시간 양보 등) **먼저 커밋하고** 잠금을 놓는다. 커밋 안 된 SQLite 트랜잭션을 든 채 멈추지 않는다.
- 프로세스 간 잠금은 하나뿐이고 `waiting.lock`은 기다리지 않고 확인만 하므로 교착이 없다. 프로세스가 죽으면 OS 가 푼다. 상한(앱 180초)을 넘기면 SQLite 자체 잠금에 맡긴다(손상 없음).
- 실시간 색인이 꺼져 있으면 앱은 이 잠금을 쓰지 않는다(기존 동작 그대로).
- kfind 세대: 앱은 세대가 바뀌면 모든 문서를 다시 보낸다. 상주 작업은 자기가 늘린 구간을 `realtime-index/kfind_gen.json`에 적고, 앱은 변화가 그 구간뿐이면 따라가기만 한다. 모르는 변화가 섞이면 예전처럼 전체를 다시 보낸다.

## 5. 설정·수명
- 설정: `timemachine.json`의 `realtime_index`(켤 때만 키를 둔다. 없으면 끔).
- 켜기: 설정 저장 → Run 값 등록 → 상주 작업 시작. 등록에 실패하면 끔으로 되돌리고 알린다.
- 끄기: Run 값 삭제 → 종료 요청(`realtime-index/stop`). 상주 작업은 설정이 꺼진 것을 봐도 스스로 끝난다.
- 다른 Run 값(`HwpAutoDocFit.KAgent`, `HwpAutoDocFitSidebar` 등)은 읽지도 쓰지도 않는다.
- 설치본에서만 켤 수 있다(개발 실행이 이 PC 의 자동 실행에 python 명령을 넣지 않게).
- 앱 시작 때: 설정이 켜져 있는데 안 떠 있으면 다시 시작(업데이트 뒤). **설정을 온전히 읽지 못하면 아무것도 바꾸지 않는다.**
- 설치·업데이트·제거: 설치 프로그램이 종료 요청 파일을 쓰고 이름 있는 뮤텍스 `HwpAutoDocFit.RealtimeIndex`가 사라지길 기다린다. 제거 때 Run 값 삭제.

## 6. 상태 기계(상주 작업)
```
starting → watching ⇄ indexing
starting/watching/indexing → held(몽땅검색 꺼짐·배터리·지원하지 않는 색인 방식) → watching
watching/indexing → waiting(앱이 색인 중이라 잠금 대기) → indexing
모두 → error(설정을 읽지 못함·감시할 폴더 없음·내부 오류) → watching
모두 → stopped(끔·종료 요청) : 끝. stopped 에서 다시 가지 않는다.
```
`realtime-index/status.json`에 상태·사유·대기 수·처리 수·마지막 색인 시각을 적는다(문서 경로·내용은 적지 않음). 설정 화면이 이것을 한 줄로 보여 준다. 실행 여부는 `worker.lock`으로 판정한다.

## 7. 감시·대기열 규칙
- 대상: 몽땅검색 조사 폴더(`roots`)·확장자·제외 규칙 그대로. 링크·정션 폴더/파일은 거른다(OneDrive 의 다른 reparse 폴더는 허용, 조사 폴더 자체는 앱과 같은 `_root_state`).
- 모으기: 마지막 알림 뒤 2초 조용하면 처리, 계속 저장해도 20초 안에 한 번 처리.
- `~$`·`*.tmp` 등은 앱의 제외 규칙으로 버린다. 잠긴 파일은 2·5·15·60·180초 뒤 다시, 그래도 안 되면 30분 점검에 맡긴다.
- 추출에 실패해도 **앞서 색인한 본문을 지우지 않는다**(`index_file(keep_on_error=True)`).
- 삭제·옛 이름: 조사 폴더가 지금 열릴 때만 지운다(SETFIX1: 끊긴 폴더의 색인 보존). 폴더 이름 바꾸기·옮기기는 그 아래 색인을 지우고 새 위치를 훑는다.
- 대기열 상한 2,000. 넘치거나 알림이 넘치면 그 조사 폴더를 **대조**(60초 간격 이상): 크기·수정 시각이 바뀐 문서, 놓친 구간 뒤에 생기거나 바뀐 새 문서, 사라진 문서. 처음부터의 전체 색인은 하지 않는다(앱 몫).
- 시작 때도 한 번 대조(지난 실행의 마지막 시각 이후).
- 이동식 드라이브는 감시하지 않는다(안전하게 제거를 막지 않게).

## 8. 자원·안전
- OneDrive 온라인 전용(RECALL 속성) 파일은 열지 않고 건너뛴다(색인 유지).
- 프로세스 우선순위 BELOW_NORMAL(자식 klib 도 같음), 문서 하나 처리 시간만큼 쉼(최대 3초). 배터리에서 대기 5건 초과면 미룸, 100MB 초과 파일은 앱에 맡김.
- 한/글 COM 을 쓰지 않는다: HWP 는 klib(실패 시 kordoc), Tk·win32com·pythoncom 을 올리지 않는다(시험으로 확인).
- `search_backend_mode`가 `sqlite`가 아니면(Tantivy) 두 프로세스가 같이 쓸 수 없으므로 색인하지 않는다.
- kfind: 검색 엔진이 `legacy`가 아니면 파이프가 없을 때 사용자 모드로 띄우고 문서 단위로 보낸다. 실패하면 60초 뒤 다시(앱의 seeding 도 안전망).
