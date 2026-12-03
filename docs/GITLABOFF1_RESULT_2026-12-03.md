# GITLABOFF1 결과 — 앱의 GitLab 경로 비활성화 (2026-12-03)

지시: "폐쇄망에서는 외부망이 모두 차단되기에, 깃랩은 별도의 지시가 있을 때까지 비활성화".
앞서 승인한 '폐쇄망 모드에서 GitLab 다운로드 페이지 열기'는 취소(GitLab 을 쓰지 않음).
GitLab(`origin`) 저장소에는 접속·푸시하지 않았다. 버전 번호는 바꾸지 않았다.

## 1. 스위치(한 곳)

`docfit_core/network_policy.py`

```python
GITLAB_ENABLED = False          # 기본 꺼짐

def gitlab_enabled(environ=None) -> bool:
    # DOCFIT_GITLAB_ENABLED=1 → 켜짐, 0 → 꺼짐, 그 밖(없음 포함) → GITLAB_ENABLED
```

코드·분할 배포 도구(`scripts/publish_gitlab_downloads.py`, `join.cmd`·`join.ps1` 생성)·
`RAW`·`INTERNAL_HOST`·`UPDATE_API_URL`·`_업데이트_허용_호스트`는 **지우지 않았다**.
`tests/test_download_links.py`의 허용 목록도 그대로다(지운 줄이 없으므로 모순 없음).

## 2. 동작(꺼짐 = 기본값)

| 경우 | 꺼짐(기본) | 켜짐(예전 동작) |
|---|---|---|
| 온라인 업데이트 확인(`UpdateService`) | **GitHub 만** 조회 | GitLab `latest.json` + GitHub, 높은 버전, 같으면 GitLab |
| 폐쇄망 `DOCFIT_OFFLINE=1` | **네트워크 호출 0건**, 상태 `offline`, 문구 "폐쇄망 모드에서는 자동 업데이트를 쓰지 않아요. 설치 파일을 직접 받아 설치해 주세요." | 내부 GitLab 만 |
| `validate_url`(새 화면) | `gitlab.aigov.go.kr` 거부(GitHub 계열만) | 예전 허용 목록 |
| 옛 화면 `_최신_릴리스_통합_조회` | GitHub 원본만 | GitLab + GitHub |
| 옛 화면 `_최신_릴리스_조회` 기본 주소 | `GITHUB_UPDATE_API_URL` | `UPDATE_API_URL`(GitLab) |
| 옛 화면 `_업데이트_URL_검증` | GitLab 호스트 거부 | 예전 허용 목록 |
| 서명 검증·SHA-256 검증 | 그대로 | 그대로 |

- 상태 `offline`은 실패가 아니라 알림 수준이다. Flutter 업데이트 패널은 흐린 글씨로 문구만 보여 주고,
  옛 화면(`docfit_ui/legacy.py`)은 자동 확인 때는 아무것도 띄우지 않고 '지금 확인'을 눌렀을 때만 정보 창(showinfo)으로 보여 준다(이미 있던 분기).
- 폐쇄망에서 '업데이트'를 눌러도(`start_update`) 아무 곳에도 접속하지 않고 `offline` 상태로 남는다.
- 서명 검증(`DOCFIT_VERIFY_UPDATE_SIGNATURE=1`)을 켜고 GitLab 이 꺼져 있으면, 서명된 manifest 가 GitLab 에만 있으므로
  GitHub 릴리스는 서명 없음으로 거부되어 업데이트 확인이 '서명' 사유로 실패한다(예전 규칙 그대로; 현재 기본은 서명 검증 꺼짐).
- '다운로드 페이지 열기'는 LINKSW1 그대로 GitHub 최신 릴리스 페이지를 연다.

## 3. 다시 켜는 방법

둘 중 하나:
1. 영구: `docfit_core/network_policy.py`의 `GITLAB_ENABLED = False` 를 `True` 로 바꾸고 빌드·배포.
2. 임시(PC 단위): 환경 변수 `DOCFIT_GITLAB_ENABLED=1` 을 준 채 앱 실행. (`0`이면 상수와 관계없이 끔.)

켜면 위 표의 '켜짐' 열(이번 변경 전 동작)로 돌아간다. 분할 배포(`publish_gitlab_downloads.py`)를 다시 돌리는 것은
2026-11-11 'GitLab 건드리지 않음' 지시가 풀린 뒤에만.

## 4. 영향 받는 사용자

- **GitHub 가 막힌 기관 PC**(폐쇄망·내부망): 자동 업데이트 확인·내려받기가 되지 않는다.
  - `DOCFIT_OFFLINE=1` PC: 위 안내 문구만 보이고 접속하지 않는다.
  - 그 밖의 PC: GitHub 접속이 실패하면 "업데이트 정보를 확인하지 못했어요…"(기존 실패 문구)가 보인다.
  - 이 사용자들은 설치 파일을 따로 받아 **수동 설치**해야 한다. 앱의 '다운로드 페이지 열기'도 GitHub 이므로 그 PC 에서는 열리지 않는다.
- GitHub 에 접속되는 PC: 영향 없음(예전에도 GitHub 를 함께 조회했고, 같은 버전이면 GitLab 을 골랐던 것만 달라짐).

## 5. 바꾼 파일

- `docfit_core/network_policy.py`: `GITLAB_ENABLED`, `gitlab_enabled()`.
- `docfit_app/update_service.py`: `OFFLINE_NOTICE`, `UpdateService(gitlab=gitlab_enabled)`, `_sources()`, `_refresh()`의 `offline` 상태,
  `_response()`의 GitLab·폐쇄망 거부, `validate_url(url, gitlab=None)`.
- `docfit_engine/com_driver.py`: `_업데이트_URL_검증`, `_최신_릴리스_조회`, `_최신_릴리스_통합_조회`에 스위치 반영.
- `hwp-auto-docfit.py`: 안내 주석 2줄만(CRLF 유지, 상수 값 그대로).

## 6. 시험

새 시험(수정 전 실패 확인: 대상 4개 모듈 78개 중 실패 7·오류 29 — 새 `gitlab=` 인자·`gitlab_enabled` 부재. 수정 후 모두 통과):
- `test_update_service`: `test_gitlab_switch_default_off`, `test_gitlab_off_offline_makes_no_network_call_and_shows_notice`(a),
  `test_gitlab_off_online_calls_github_only`(b), `test_gitlab_switch_on_restores_previous_sources`(d), `test_validate_url_drops_gitlab_host_when_switch_off`.
- `test_offline_runtime.test_offline_update_check_with_gitlab_off_makes_no_network_call`(a, 옛 화면 경로 — 호출 0건·안내 창 1회).
- `test_startup.test_legacy_update_paths_skip_gitlab_when_switch_off`(c, 옛 화면 통합·단일 조회; 켜면 예전 순서 복귀 d).
- `test_update_signature.test_gitlab_off_signature_on_refuses_unsigned_github`.

회귀 보존(스위치를 켠 시험으로 남김):
- `test_update_service`의 기존 시험은 `service()` 도우미가 `gitlab=lambda: True`를 기본으로 넘긴다
  (`test_offline_mode_updates_from_internal_gitlab_only` 포함, 내용은 그대로).
- `test_offline_runtime.test_update_check_runs_in_offline_mode_against_internal_gitlab`: `DOCFIT_GITLAB_ENABLED=1` 추가.
- `test_update_signature.ServiceTest.check`: `DOCFIT_GITLAB_ENABLED=1` 추가.
- `test_startup.test_update_url_allows_github_and_blocks_others`: GitLab 주소 허용은 켜짐에서 확인하고, 꺼짐에서 거부를 추가 확인.

결과(수정 후, `DOCFIT_FORBID_REAL_DATA=1`·가짜 USERPROFILE/APPDATA/LOCALAPPDATA·OneDrive 변수 제거, venv315):

| 모듈 | 결과 |
|---|---|
| tests.test_update_service | 36 OK (skip 1, 기존 skip) |
| tests.test_updater | 10 OK |
| tests.test_update_signature | 13 OK |
| tests.test_offline_runtime | 11 OK |
| tests.test_download_links | 3 OK |
| tests.test_distribution_build | 15 OK |
| tests.test_startup | 18 OK |
| tests.test_engine_extraction | 3 OK |
| tests.test_force_stop | 16 OK |
| tests.test_sm6_data_loss_risks | 13 OK |
| tests.test_security_module | 1 OK |

전체 `discover`·Flutter·한/글 COM 시험은 돌리지 않았다.

## 7. 남은 것(범위 밖, 보고만)

- `docs/DEVELOPMENT.md`·`SECURITY.md`·`scripts/publish_gitlab_downloads.py`가 만드는 README 의 GitLab 안내는 그대로다.
- Flutter 업데이트 패널의 `offline` 기본 문구("폐쇄망 모드에서는 인터넷으로 확인하지 않아요.")는 서비스가 메시지를 주므로 표시되지 않는다. 고치지 않았다.
- 기관 PC 용 업데이트 대체 경로(내부 배포 서버 등)는 사용자 결정이 필요하다.
