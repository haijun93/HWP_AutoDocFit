"""사용자에게 보이는 다운로드·저장소 링크가 GitHub를 가리키는지 확인한다(LINKSW1, 2026-12-03).

내부 GitLab(gitlab.aigov.go.kr)은 기관 PC의 업데이트 확인·내려받기 대체 경로로만 남긴다.
GITLABOFF1(2026-12-03): 그 경로는 docfit_core.network_policy.GITLAB_ENABLED(기본 꺼짐)로 꺼 두되
코드는 지우지 않으므로 허용 목록은 그대로 둔다.
그 경로(RAW·INTERNAL_HOST·업데이트 API·허용 호스트·분할 배포 스크립트)는 아래 허용 목록에 명시하고,
그 밖의 소스(문서·시험·릴리스 노트 제외)에 남은 gitlab.aigov.go.kr 주소는 실패로 본다.
"""
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
HOST = "gitlab.aigov.go.kr"

# (파일, 줄에 들어 있어야 하는 문자열) — 사용자 결정 전까지 바꾸지 않는 기관 PC 대체 경로.
ALLOWED = (
    ("docfit_app/update_service.py", 'RAW = "https://gitlab.aigov.go.kr/haijun93/hwp_autodocfit/-/raw/downloads/"'),
    ("docfit_app/update_service.py", 'INTERNAL_HOST = "gitlab.aigov.go.kr"'),
    ("docfit_app/update_service.py", 'host in ("gitlab.aigov.go.kr", "api.github.com", "github.com")'),
    ("hwp-auto-docfit.py", 'UPDATE_API_URL = "https://gitlab.aigov.go.kr/api/v4/projects/'),
    ("hwp-auto-docfit.py", '_업데이트_허용_호스트 = "gitlab.aigov.go.kr"'),
    ("scripts/publish_gitlab_downloads.py", 'GITLAB = "https://gitlab.aigov.go.kr/haijun93/hwp_autodocfit.git"'),
    ("scripts/publish_gitlab_downloads.py", 'base_raw_url = f"https://gitlab.aigov.go.kr/haijun93/hwp_autodocfit/-/raw/downloads/"'),
)
EXCLUDED_DIRS = ("docs/", "tests/", "releases/")


def _tracked_files():
    result = subprocess.run(["git", "-c", "core.quotepath=false", "ls-files", "-z"], cwd=ROOT,
                            capture_output=True, check=True)
    return [name for name in result.stdout.decode("utf-8").split("\0") if name]


class DownloadLinkTest(unittest.TestCase):
    def test_no_user_visible_internal_gitlab_links_in_source(self):
        try:
            files = _tracked_files()
        except (OSError, subprocess.CalledProcessError) as error:
            self.skipTest(f"git ls-files 를 쓸 수 없음: {error}")
        leftovers = []
        for name in files:
            if name.startswith(EXCLUDED_DIRS) or name.lower().endswith(".md"):
                continue
            path = ROOT / name
            try:
                data = path.read_bytes()
            except OSError:
                continue
            if HOST.encode() not in data:
                continue
            text = data.decode("utf-8", errors="replace")
            for number, line in enumerate(text.splitlines(), 1):
                if HOST in line and not any(name == allowed and part in line for allowed, part in ALLOWED):
                    leftovers.append(f"{name}:{number}: {line.strip()}")
        self.assertEqual([], leftovers)

    def test_security_policy_points_latest_release_to_github(self):
        text = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
        latest = [line for line in text.splitlines() if line.startswith("최신 버전:")]
        self.assertEqual(1, len(latest))
        self.assertIn("https://github.com/haijun93/hwp-auto-docfit/releases/latest", latest[0])
        self.assertNotIn(HOST, latest[0])

    def test_project_url_is_github(self):
        text = (ROOT / "hwp-auto-docfit.py").read_text(encoding="utf-8")
        self.assertIn('PROJECT_URL = "https://github.com/haijun93/hwp-auto-docfit"', text)


if __name__ == "__main__":
    unittest.main()
