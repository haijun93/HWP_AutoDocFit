# LINKSW1 결과 — GitLab 다운로드 링크를 GitHub 다운로드 링크로 (2026-12-03)

요청: TODO.md 'GitLab 다운로드 링크를 GitHub 다운로드 링크로 변경'(사용자 요청 2026-12-02).
범위: 앱·웹·문서 안의 **링크 문자열만** 바꿨다. GitLab(`origin`) 저장소에는 접속·푸시하지 않았다. 버전 번호는 바꾸지 않았다.

## 1. 바꾼 줄

| 파일 | 위치 | 이전 | 이후 |
|---|---|---|---|
| `docfit_app/update_service.py` | `DOWNLOAD_PAGE`(27줄) | `https://gitlab.aigov.go.kr/haijun93/hwp_autodocfit/-/tree/downloads` | `https://github.com/haijun93/hwp-auto-docfit/releases/latest` |
| `hwp-auto-docfit.py` | `PROJECT_URL`(410줄, CRLF 유지) | `https://gitlab.aigov.go.kr/haijun93/hwp_autodocfit` | `https://github.com/haijun93/hwp-auto-docfit` |
| `SECURITY.md` | 14줄 '최신 버전' | `[GitLab 릴리스](…/-/releases/permalink/latest) · [GitHub 릴리스](…)` | `[GitHub 릴리스](https://github.com/haijun93/hwp-auto-docfit/releases/latest)`만 남김 |
| `website/index.html` | 25줄 상단 메뉴 '소스코드' | GitLab 저장소 | `https://github.com/haijun93/hwp-auto-docfit` |
| `website/index.html` | 156줄 바닥글 'GitLab' 링크 | GitLab 저장소, 글자 'GitLab' | GitHub 저장소, 글자 'GitHub' |
| `website/index.html` | 156줄 바닥글 'Releases' | `…gitlab…/-/releases` | `https://github.com/haijun93/hwp-auto-docfit/releases` |
| `website/cardnews.html` | 306줄 18번 카드 안내 주소 | `gitlab.aigov.go.kr/haijun93/hwp_autodocfit → Releases` | `github.com/haijun93/hwp-auto-docfit → Releases` |
| `website/cardnews.html` | 314줄 'GitLab 저장소 바로가기' | GitLab 저장소 링크 | **줄 삭제** — 바로 위 'GitHub 저장소 바로가기'와 같은 주소가 되어 중복이므로 |
| `website/cardnews.html` | 315줄 '최신 실행 파일 내려받기' | `…gitlab…/-/releases/permalink/latest` | `https://github.com/haijun93/hwp-auto-docfit/releases/latest` |

참고: `PROJECT_URL`은 현재 소스 어디에서도 읽지 않는다(정의만 있음). 값만 맞췄다.

바꾸지 않은 사용자 표시 문구(다운로드 링크가 아님): `SECURITY.md` 21–22줄 GitLab 기밀 이슈 안내, `cardnews.html` 307줄 "문의와 오류 제보는 GitHub·GitLab 이슈로", `THIRD_PARTY_NOTICES.md`의 kordoc 프로젝트 주소·이슈 주소, `docs/USER_GUIDE.md` 486줄 GitLab 이슈 링크.

## 2. 바꾸지 않은 것(사용자 결정 대기) — 바꾸면 달라지는 점

남겨 둔 곳:
- `docfit_app/update_service.py`: `RAW`(`…/-/raw/downloads/`), `INTERNAL_HOST`, `validate_url`의 허용 호스트 목록(83줄).
- `hwp-auto-docfit.py`: `UPDATE_API_URL`(GitLab 릴리스 API), `_업데이트_허용_호스트`(구형 업데이트 경로, `docfit_engine/com_driver.py`가 사용).
- `scripts/publish_gitlab_downloads.py`(GitLab `downloads` 브랜치에 80MB 이하로 분할 푸시, `join.cmd`·`join.ps1`·`latest.json`·`SHA256SUMS`·README 생성)와 그 안내.

현재 동작(코드 읽음):
- 업데이트 확인(`_refresh`)은 `_gitlab()`(RAW의 `latest.json`)과 `_github()`(GitHub API)를 **모두** 조회해 높은 버전을 고르고, 같으면 GitLab을 우선한다.
- `DOCFIT_OFFLINE=1`(폐쇄망·기관 PC 모드)이면 `_internal_only()`가 참이 되어 **GitLab만** 조회하고, `_response()`는 `INTERNAL_HOST`가 아닌 주소를 거부한다. 내려받기 주소도 `latest.json`의 `url` 또는 `RAW + 파일명`이다.
- `Ed25519` 서명 검증을 켜면 서명된 `latest.json`(GitLab 경로)만 쓰고 GitHub 릴리스는 거부한다(`_github`가 `SignatureError`).

RAW·INTERNAL_HOST를 GitHub로 바꾸거나 GitLab 경로를 없애면:
1. **GitHub가 막힌 기관 PC**에서는 업데이트 확인이 실패한다(조회할 원본이 없음). 자동 내려받기·설치도 불가능해진다.
2. `DOCFIT_OFFLINE=1` 모드는 "내부 GitLab만" 규칙 때문에 어떤 주소도 허용하지 않게 된다 — 규칙 자체를 다시 정해야 한다. 관련 시험(`test_offline_mode_updates_from_internal_gitlab_only`, `test_offline_runtime.test_update_check_runs_in_offline_mode_against_internal_gitlab`)도 함께 바뀌어야 한다.
3. 서명 검증 경로는 현재 `latest.json`에만 있으므로, GitHub 릴리스에 서명된 manifest를 올리는 방식을 새로 정해야 서명 검증을 켤 수 있다.
4. `publish_gitlab_downloads.py`·`join.cmd` 분할 배포를 멈추면 기관 PC 사용자는 수동 내려받기 대체 경로도 잃는다.

**이번 변경의 부작용(주의)**: "다운로드 페이지 열기"(`open_download_page`; 원본 실행 시 `start_update`, 화면의 다운로드 페이지 버튼 `desktop_web_ui.py:607`)는 이제 GitHub를 연다. GitHub가 막힌 기관 PC에서는 이 버튼이 여는 페이지가 열리지 않는다(자동 업데이트 자체는 위 GitLab 경로로 계속 동작). 기관 PC용으로 오프라인 모드에서만 GitLab `downloads` 페이지를 여는 분기를 둘지 결정 필요.

## 3. 새 시험

- `tests/test_update_service.py::test_download_page_is_github_latest_release` — `DOWNLOAD_PAGE` 값과 `open_download_page()`가 여는 주소를 확인. 기존 `test_source_opens_download_page_without_download`는 상수를 따라가므로 그대로 둠.
- `tests/test_download_links.py`
  - `test_no_user_visible_internal_gitlab_links_in_source`: `git ls-files`의 추적 파일 중 `docs/`·`tests/`·`releases/`·`*.md`를 뺀 소스에서 `gitlab.aigov.go.kr`가 들어간 줄을 찾고, 허용 목록(위 2절의 RAW·INTERNAL_HOST·허용 호스트·UPDATE_API_URL·`_업데이트_허용_호스트`·분할 배포 스크립트 2줄)에 없는 줄이 있으면 실패.
  - `test_security_policy_points_latest_release_to_github`, `test_project_url_is_github`.
- 수정 전 실행: `test_download_links`·`test_update_service` 34개 중 **4개 실패** 확인(새 시험 4개). 수정 후 통과.

## 4. 시험 결과(수정 후)

환경: `DOCFIT_FORBID_REAL_DATA=1`, 가짜 USERPROFILE·APPDATA·LOCALAPPDATA, OneDrive 변수 제거, 시험용 파이프·색인 위치 지정, `C:/HWP_AUTODOCFIT/venv315` Python.

| 모듈 | 결과 |
|---|---|
| tests.test_download_links | 3 OK |
| tests.test_update_service | 31 OK (skip 1, 기존 skip) |
| tests.test_distribution_build | 15 OK |
| tests.test_startup | 17 OK |
| tests.test_offline_runtime | 10 OK |
| tests.test_updater | 10 OK |
| tests.test_update_signature | 12 OK |
| tests.test_security_module | 1 OK |

전체 Python 시험(`discover`)은 돌리지 않았다(PM 확인 몫). 한/글 COM 시험 없음.

## 5. 다운로드 안내와 모순되는 곳(고치지 않음, 보고만)

- `README.md`: 다운로드 표가 GitHub 릴리스 직접 링크만 안내 — 이번 변경과 일치. GitLab `downloads`·`join.cmd` 안내는 README에 없음.
- 제출 문서(구동안내서): 저장소에서 파일을 찾지 못함(`*구동*` 없음). 사용자 쪽 제출본이 GitLab `downloads` 브랜치·`join.cmd` 방식을 안내한다면, 앱의 "다운로드 페이지 열기"(이제 GitHub)와 어긋난다 — 확인 필요.
- `docs/DEVELOPMENT.md` 119줄 "앱은 GitLab 최신 릴리스를 확인하고…" — 실제로는 GitLab `latest.json`과 GitHub API를 함께 조회함(이번 변경 전부터 낡음).
- `docs/DEVELOPMENT.md` 22–28·113–117줄: GitLab을 백업 원격·배포선으로 설명 — 2026-11-11 'GitLab 건드리지 않음' 지시와 어긋남(이번 범위 밖).
- `scripts/publish_gitlab_downloads.py`가 만드는 `downloads/README.md`: "내려받기 (GitLab)" 분할·`join.cmd` 안내 — 기관 PC 대체 경로로 남김(결정 대기).
- `website/index.html` 상단 버튼 "v1.77.0 받기" 등 사이트 버전 문구가 오래됨(링크 아님, 범위 밖).
- `SECURITY.md` 지원 버전 표 "최신 베타(현재 1.72 Beta 15)"가 오래됨(범위 밖).
