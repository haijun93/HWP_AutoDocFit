//! BENCHEV3: '검색 성능 비교(몽땅검색 대 Everything)' 메뉴.
//!
//! 설정 `search_compare`(기본 끔)가 켜졌을 때만 트레이·설정 메뉴에 항목이 보이고, 누르면 앱의 비교 화면
//! (`HWP_AutoDocFit.exe --screen 17`)을 연다. 측정은 앱(파이썬 서비스)이 한다. 꺼져 있으면 이 모듈은 아무것도
//! 찾거나 실행하지 않는다. Everything·네트워크에는 손대지 않는다.
use std::path::{Path, PathBuf};

pub const APP_EXE: &str = "HWP_AutoDocFit.exe";
/// `docfit_app/screen_mode.py` 의 `EXTRA_SCREENS` 번호와 같아야 한다.
pub const SCREEN: &str = "17";
pub const MENU_LABEL: &str = "검색 성능 비교";
pub const SETTING_LABEL: &str = "검색 성능 비교(Everything)";
pub const SETTING_HINT: &str = "내 PC에서 몽땅검색과 Everything 의 검색 속도를 비교해 봅니다. 비교하는 동안 CPU 를 잠깐 씁니다.";

/// 앱 실행 파일 후보: 지정(`DOCFIT_APP_EXE`) → 설치 기본 위치(`%LOCALAPPDATA%\Programs\HWP_AutoDocFit`) →
/// 이 프로그램이 앱 꾸러미 안(`{앱}\_internal\resources\ktm.exe`)에서 돌 때의 앱 위치.
pub fn app_candidates(env_app: Option<&str>, local_app_data: Option<&str>, own_exe: Option<&Path>) -> Vec<PathBuf> {
    let mut out = Vec::new();
    if let Some(p) = env_app.filter(|s| !s.trim().is_empty()) {
        out.push(PathBuf::from(p));
    }
    if let Some(base) = local_app_data.filter(|s| !s.trim().is_empty()) {
        out.push(Path::new(base).join("Programs").join("HWP_AutoDocFit").join(APP_EXE));
    }
    if let Some(app_dir) = own_exe.and_then(Path::parent).and_then(Path::parent).and_then(Path::parent) {
        out.push(app_dir.join(APP_EXE));
    }
    out
}

pub fn find_app(candidates: &[PathBuf], is_file: &dyn Fn(&Path) -> bool) -> Option<PathBuf> {
    candidates.iter().find(|p| is_file(p)).cloned()
}

pub fn launch_args() -> [&'static str; 2] {
    ["--screen", SCREEN]
}

/// 비교 화면을 연다. 설정이 꺼져 있으면 아무것도 찾지 않고 Err.
pub fn open_compare(enabled: bool) -> Result<(), String> {
    if !enabled {
        return Err("검색 성능 비교가 꺼져 있어요(설정에서 켤 수 있어요).".into());
    }
    let own = std::env::current_exe().ok();
    let candidates = app_candidates(
        std::env::var("DOCFIT_APP_EXE").ok().as_deref(),
        std::env::var("LOCALAPPDATA").ok().as_deref(),
        own.as_deref(),
    );
    let app = find_app(&candidates, &|p| p.is_file())
        .ok_or_else(|| format!("앱({APP_EXE})을 찾지 못했어요. 앱의 설정 → 몽땅검색에서 열어 주세요."))?;
    let mut cmd = std::process::Command::new(&app);
    cmd.args(launch_args());
    if let Some(dir) = app.parent() {
        cmd.current_dir(dir);
    }
    cmd.spawn().map(|_| ()).map_err(|e| format!("검색 성능 비교 화면을 열지 못했어요: {e}"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn candidates_follow_override_then_install_then_bundle() {
        let own = Path::new(r"C:\Apps\HWP_AutoDocFit\_internal\resources\ktm.exe");
        let c = app_candidates(Some(r"D:\dev\HWP_AutoDocFit.exe"), Some(r"C:\Users\합성\AppData\Local"), Some(own));
        assert_eq!(
            c,
            vec![
                PathBuf::from(r"D:\dev\HWP_AutoDocFit.exe"),
                PathBuf::from(r"C:\Users\합성\AppData\Local\Programs\HWP_AutoDocFit\HWP_AutoDocFit.exe"),
                PathBuf::from(r"C:\Apps\HWP_AutoDocFit\HWP_AutoDocFit.exe"),
            ]
        );
        assert!(app_candidates(Some("  "), None, None).is_empty());
    }

    #[test]
    fn find_app_takes_first_existing_only() {
        let c = vec![PathBuf::from("a.exe"), PathBuf::from("b.exe")];
        assert_eq!(find_app(&c, &|p| p == Path::new("b.exe")), Some(PathBuf::from("b.exe")));
        assert_eq!(find_app(&c, &|_| false), None);
    }

    #[test]
    fn launch_opens_compare_screen_17() {
        assert_eq!(launch_args(), ["--screen", "17"]);
    }

    #[test]
    fn disabled_does_not_search_or_launch() {
        // 끔이면 환경을 읽거나 파일을 찾기 전에 돌아온다(어떤 경로도 만들지 않음).
        let err = open_compare(false).unwrap_err();
        assert!(err.contains("꺼져"));
    }

    #[test]
    fn texts_are_plain_korean_without_install_advice() {
        for t in [MENU_LABEL, SETTING_LABEL, SETTING_HINT] {
            assert!(!t.contains("설치"));
            assert!(!t.contains("http"));
        }
    }
}
