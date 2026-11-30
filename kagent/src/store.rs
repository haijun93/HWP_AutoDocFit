//! 몽땅클립보드 저장소(clip.db)와 설정(settings.json).
//!
//! - 내용(payload)과 미리보기는 DPAPI로 암호화해 저장한다.
//! - 같은 내용을 다시 복사하면 새로 쓰지 않고 순서만 앞으로 올린다(중복 0바이트).
//! - 한도: 고정하지 않은 항목 개수·전체 용량·보관 기간. 항목 하나의 상한은 기록 전에 막는다.

use std::cell::RefCell;
use std::collections::HashMap;

use crate::category::{self, Category, CategorySet, Entry};
use crate::crypt;
use crate::json::{self, Value};
use crate::sqlite::{Arg, Connection};

/// 스키마 버전(PRAGMA user_version). 앱(kagent_client.py)이 같은 값을 확인한다.
pub const SCHEMA_VERSION: i64 = 3;

/// settings.json 을 읽은 결과. 파일이 없는 것은 정상(`Ok`)이다.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum Health {
    #[default]
    Ok,
    /// 일부 또는 전부를 해석하지 못했다. 덮어쓰기 전에 원본 사본을 남긴다.
    Damaged,
    /// 파일은 있는데 열지 못했다. 메모리의 값(기본값)으로는 저장하지 않는다.
    Unread,
}

/// 값을 알 수 없어 보관 정리를 하지 않을 한도(`Settings::unknown_limits` 비트).
const LIMIT_KEYS: [(&str, u8); 3] = [("max_items", 1), ("max_total_mb", 2), ("max_age_days", 4)];

/// 하나라도 그대로 읽지 못하면 기록을 멈추는 값(무엇을 기록하지 않을지 정하는 값).
/// 나머지(보관 한도·크기·단축키·창·테마·조사 폴더)는 틀려도 '기록하지 말아야 할 것'이 늘지 않아 기록을 계속한다.
const PRIVACY_KEYS: [&str; 7] = ["paused", "excluded_apps", "capture_text", "capture_images", "capture_files",
                                 "watch_screenshots", "capture_dirs_off"];

pub const NOTICE_UNREAD: &str = "설정을 읽지 못해 기록을 멈췄습니다. %LOCALAPPDATA%\\HwpAutoDocFit\\kagent\\settings.json 을 \
연 프로그램을 닫거나 파일 권한을 확인하면 자동으로 다시 기록합니다.";
pub const NOTICE_DAMAGED: &str = "설정을 읽지 못해 기록을 멈췄습니다. %LOCALAPPDATA%\\HwpAutoDocFit\\kagent\\settings.json 을 \
고치거나 지우세요(지우면 제외 앱·보관 한도가 기본값이 됩니다). 설정 창에서 값을 확인하고 저장해도 다시 기록합니다.";
pub const NOTICE_PARTIAL: &str = "settings.json 일부를 읽지 못했습니다. 저장하면 원본 사본을 남깁니다.";

/// 설정에서 정해지는 기록 상태.
/// 전이: On ⇄ Paused(사용자). 설정을 믿을 수 없으면(시작할 때, 또는 실행 중 `halt_if_untrusted`) Halted.
/// Halted → On|Paused 는 다시 읽기 성공(파일 고침·잠금 해제·삭제) 또는 설정 창에서 사용자가 확인하고 저장할 때뿐이다.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Recording {
    On,
    Paused,
    Halted,
}

#[derive(Clone, Debug)]
pub struct Settings {
    pub max_items: i64,
    pub max_item_bytes: i64,
    pub max_total_bytes: i64,
    pub max_age_days: f64,
    pub auto_paste: bool,
    /// 빠른 목록 창을 포커스를 잃어도 화면에 유지한다(스티커 메모 모드).
    pub sticky_popup: bool,
    /// 빠른 목록 창을 다른 창보다 위에 둔다.
    pub always_on_top: bool,
    pub paused: bool,
    pub hotkey: String,
    pub excluded_apps: Vec<String>,
    pub capture_text: bool,
    pub capture_images: bool,
    pub capture_files: bool,
    /// 스크린샷 폴더(Win+PrtScn·캡처 도구 자동 저장)에 새로 생긴 PNG도 기록.
    pub watch_screenshots: bool,
    /// 자동 인식한 화면캡처 폴더 중 사용자가 끈 폴더(소문자 경로, `capture_dirs::plan`).
    pub capture_dirs_off: Vec<String>,
    /// 타임머신 조사 폴더(앱이 정해 준다, 비어 있으면 감시 안 함).
    pub timeline_roots: Vec<String>,
    pub timeline_mtime_only: bool,
    /// 빠른 목록 창의 마지막 논리 화면 좌표·크기.
    pub popup_x: i64,
    pub popup_y: i64,
    pub popup_width: i64,
    pub popup_height: i64,
    /// 스티커 창 접힘 상태.
    pub popup_collapsed: bool,
    /// 엑셀 표 항목은 앱에 맡겨 '목표 결과'(공백·빈 칸·열 너비·칸 여백 정리)로 붙이기. 앱이 꺼져 있으면 원래대로.
    pub excel_target_paste: bool,
    /// 빠른 목록의 그림 미리보기(끄면 미리보기를 띄우지 않고 썸네일 미리 만들기도 멈춤).
    pub preview_images: bool,
    /// 네이티브 창 테마: "system"(시스템 따라가기, 기본)·"light"·"dark". 그 밖의 값은 무시(RUSTALL1 DARK1).
    pub theme: String,
    /// 메인 앱 실행 파일 경로(붙임사진 편집 열기 시 앱 미실행이면 이 경로로 실행).
    pub app_path: String,
    // 아래 셋은 저장하지 않는 읽기 상태다.
    pub health: Health,
    pub unknown_limits: u8,
    /// 사용자에게 보일 안내(없으면 빈 글).
    pub notice: String,
    /// 일시정지·제외 설정을 믿을 수 없어 기록·보관 정리·파일 쓰기를 멈췄다.
    pub halted: bool,
    /// 멈춘 동안 사용자가 고른 일시정지(다시 읽은 값보다 우선한다).
    pub pause_requested: bool,
}

impl Default for Settings {
    fn default() -> Self {
        Settings {
            // 사용자 결정(2026-11-07): 보관 500개·200MB·30일·암호화 켬.
            max_items: 500,
            max_item_bytes: 10 * 1024 * 1024,
            max_total_bytes: 200 * 1024 * 1024,
            max_age_days: 30.0,
            auto_paste: true,
            sticky_popup: false,
            always_on_top: true,
            paused: false,
            hotkey: "Ctrl+Shift+V".into(),
            // 암호 관리자는 제외 신호를 보내지만, 보내지 않는 프로그램도 있어 기본으로 뺀다.
            excluded_apps: ["keepass.exe", "keepassxc.exe", "1password.exe", "bitwarden.exe", "lastpass.exe"]
                .iter()
                .map(|s| s.to_string())
                .collect(),
            capture_text: true,
            capture_images: true,
            capture_files: true,
            watch_screenshots: true,
            capture_dirs_off: Vec::new(),
            timeline_roots: Vec::new(),
            timeline_mtime_only: false,
            popup_x: -1,
            popup_y: -1,
            popup_width: 0,
            popup_height: 0,
            popup_collapsed: false,
            excel_target_paste: true,
            preview_images: true,
            theme: "system".into(),
            app_path: String::new(),
            health: Health::Ok,
            unknown_limits: 0,
            notice: String::new(),
            halted: false,
            pause_requested: false,
        }
    }
}

/// 디스크의 설정 파일.
enum Disk {
    Missing,
    Unread(std::io::Error),
    /// value 는 JSON 객체일 때만. bad 는 그대로 쓰지 못한 키.
    Present { bytes: Vec<u8>, value: Option<Value>, bad: Vec<String> },
}

fn read_disk(path: &str) -> Disk {
    let bytes = match std::fs::read(path) {
        Ok(b) => b,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Disk::Missing,
        Err(e) => return Disk::Unread(e),
    };
    let value = std::str::from_utf8(&bytes).ok()
        .and_then(|t| json::parse(t.strip_prefix('\u{feff}').unwrap_or(t)))
        .filter(|v| matches!(v, Value::Obj(_)));
    let bad = value.as_ref().map(invalid_keys).unwrap_or_default();
    Disk::Present { bytes, value, bad }
}

/// 파일에 있는데 값 그대로 반영되지 않은 키(모르는 키는 세지 않는다).
fn invalid_keys(file: &Value) -> Vec<String> {
    let Value::Obj(items) = file else { return Vec::new() };
    let mut probe = Settings::default();
    probe.apply_file(file);
    let kept = probe.to_json();
    let lower = |v: &Value| match v {
        Value::Arr(a) => Value::Arr(a.iter().map(|i| match i {
            Value::Str(s) => Value::Str(s.to_lowercase()),
            other => other.clone(),
        }).collect()),
        other => other.clone(),
    };
    items.iter().filter(|(key, raw)| {
        let Some(used) = kept.get(key) else { return false };
        match key.as_str() {
            "policy_rev" => false,
            // 정책 전 파일의 예전 기본값 50 → 500 이전은 손상이 아니다.
            "max_items" if file.num("policy_rev").is_none() && *raw == Value::Num(50.0) => false,
            "excluded_apps" | "capture_dirs_off" => lower(raw) != *used,
            _ => raw != used,
        }
    }).map(|(key, _)| key.clone()).collect()
}

/// 원본 내용을 겹치지 않는 이름의 사본으로 남기고 그 파일 이름을 돌려준다.
fn keep_copy(path: &str, bytes: &[u8]) -> std::io::Result<String> {
    use std::io::Write;
    let stamp = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0);
    for n in 0..1000 {
        let copy = format!("{path}.broken-{stamp}-{n}");
        let mut file = match std::fs::OpenOptions::new().write(true).create_new(true).open(&copy) {
            Ok(f) => f,
            Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => continue,
            Err(e) => return Err(e),
        };
        if let Err(e) = file.write_all(bytes).and_then(|_| file.sync_all()) {
            drop(file);
            let _ = std::fs::remove_file(&copy);
            return Err(e);
        }
        return Ok(std::path::Path::new(&copy).file_name().map(|f| f.to_string_lossy().into_owned()).unwrap_or(copy));
    }
    Err(std::io::Error::other("설정 사본 이름을 만들지 못했습니다"))
}

static SAVE_LOCK: std::sync::Mutex<()> = std::sync::Mutex::new(());

fn string_list(v: &Value, key: &str, lower: bool, max_len: usize) -> Option<Vec<String>> {
    let Some(Value::Arr(items)) = v.get(key) else { return None };
    Some(items
        .iter()
        .filter_map(|i| if let Value::Str(s) = i { Some(if lower { s.to_lowercase() } else { s.clone() }) } else { None })
        .filter(|s| !s.is_empty() && s.len() <= max_len)
        .take(100)
        .collect())
}

impl Settings {
    pub fn to_json(&self) -> Value {
        Value::obj(vec![
            ("max_items", self.max_items.into()),
            ("max_item_mb", (self.max_item_bytes / 1024 / 1024).into()),
            ("max_total_mb", (self.max_total_bytes / 1024 / 1024).into()),
            ("max_age_days", self.max_age_days.into()),
            ("auto_paste", self.auto_paste.into()),
            ("sticky_popup", self.sticky_popup.into()),
            ("always_on_top", self.always_on_top.into()),
            ("paused", self.paused.into()),
            ("hotkey", self.hotkey.as_str().into()),
            ("excluded_apps", Value::Arr(self.excluded_apps.iter().map(|s| s.as_str().into()).collect())),
            ("capture_text", self.capture_text.into()),
            ("capture_images", self.capture_images.into()),
            ("capture_files", self.capture_files.into()),
            ("watch_screenshots", self.watch_screenshots.into()),
            ("capture_dirs_off", Value::Arr(self.capture_dirs_off.iter().map(|s| s.as_str().into()).collect())),
            ("timeline_roots", Value::Arr(self.timeline_roots.iter().map(|s| s.as_str().into()).collect())),
            ("timeline_mtime_only", self.timeline_mtime_only.into()),
            ("popup_x", self.popup_x.into()),
            ("popup_y", self.popup_y.into()),
            ("popup_width", self.popup_width.into()),
            ("popup_height", self.popup_height.into()),
            ("popup_collapsed", self.popup_collapsed.into()),
            ("excel_target_paste", self.excel_target_paste.into()),
            ("preview_images", self.preview_images.into()),
            ("theme", self.theme.as_str().into()),
            ("app_path", self.app_path.as_str().into()),
            ("policy_rev", 1i64.into()),
        ])
    }

    /// 값이 있고 범위 안이면 반영한다(잘못된 값은 무시).
    /// 설정 파일을 읽을 때만 쓰는 이전: 정책 반영 전 파일(policy_rev 없음)에서 예전 기본값 50을 그대로 쓰던 사용자는
    /// 새 기본값 500으로 올린다(사용자 결정 2026-11-07). 직접 고른 다른 값은 그대로 둔다.
    pub fn apply_file(&mut self, v: &Value) {
        self.apply(v);
        if v.num("policy_rev").is_none() && self.max_items == 50 {
            self.max_items = 500;
        }
    }

    pub fn apply(&mut self, v: &Value) {
        // 사용자가 직접 정한 한도부터는 보관 정리를 다시 한다.
        for (key, bit) in LIMIT_KEYS {
            let range = match bit { 1 => 10.0..=1000.0, 2 => 10.0..=2000.0, _ => 1.0..=3650.0 };
            if v.num(key).is_some_and(|n| range.contains(&n)) {
                self.unknown_limits &= !bit;
            }
        }
        if let Some(n) = v.num("max_items").filter(|n| (10.0..=1000.0).contains(n)) {
            self.max_items = n as i64;
        }
        if let Some(n) = v.num("max_item_mb").filter(|n| (1.0..=50.0).contains(n)) {
            self.max_item_bytes = n as i64 * 1024 * 1024;
        }
        if let Some(n) = v.num("max_total_mb").filter(|n| (10.0..=2000.0).contains(n)) {
            self.max_total_bytes = n as i64 * 1024 * 1024;
        }
        if let Some(n) = v.num("max_age_days").filter(|n| (1.0..=3650.0).contains(n)) {
            self.max_age_days = n;
        }
        if let Some(b) = v.bool("auto_paste") {
            self.auto_paste = b;
        }
        if let Some(b) = v.bool("sticky_popup") {
            self.sticky_popup = b;
        }
        if let Some(b) = v.bool("always_on_top") {
            self.always_on_top = b;
        }
        if let Some(b) = v.bool("paused") {
            self.paused = b;
        }
        if let Some(s) = v.str("hotkey").filter(|s| s.len() <= 40) {
            self.hotkey = s.to_string();
        }
        if let Some(list) = string_list(v, "excluded_apps", true, 100) {
            self.excluded_apps = list;
        }
        if let Some(b) = v.bool("capture_text") { self.capture_text = b; }
        if let Some(b) = v.bool("capture_images") { self.capture_images = b; }
        if let Some(b) = v.bool("capture_files") { self.capture_files = b; }
        if let Some(b) = v.bool("watch_screenshots") {
            self.watch_screenshots = b;
        }
        if let Some(list) = string_list(v, "capture_dirs_off", true, 1000) {
            self.capture_dirs_off = list.into_iter().take(50).collect();
        }
        // 조사 폴더: 절대 경로(드라이브 문자)만, 최대 20개.
        if let Some(list) = string_list(v, "timeline_roots", false, 1000) {
            self.timeline_roots = list
                .into_iter()
                .filter(|p| p.len() > 3 && p.as_bytes()[1] == b':' && !p.contains("..") &&
                    !p.starts_with("\\\\") && !p.split(|ch| ch == '\\' || ch == '/')
                        .any(|part| part.eq_ignore_ascii_case("$Recycle.Bin")))
                .take(20)
                .collect();
        }
        if let Some(b) = v.bool("timeline_mtime_only") {
            self.timeline_mtime_only = b;
        }
        if let Some(n) = v.num("popup_x").filter(|n| (-100_000.0..=100_000.0).contains(n)) { self.popup_x = n as i64; }
        if let Some(n) = v.num("popup_y").filter(|n| (-100_000.0..=100_000.0).contains(n)) { self.popup_y = n as i64; }
        if let Some(n) = v.num("popup_width").filter(|n| (200.0..=4000.0).contains(n)) { self.popup_width = n as i64; }
        if let Some(n) = v.num("popup_height").filter(|n| (150.0..=4000.0).contains(n)) { self.popup_height = n as i64; }
        if let Some(b) = v.bool("popup_collapsed") { self.popup_collapsed = b; }
        if let Some(b) = v.bool("excel_target_paste") { self.excel_target_paste = b; }
        if let Some(b) = v.bool("preview_images") { self.preview_images = b; }
        if let Some(t) = v.str("theme").filter(|t| ui_theme::ThemePref::is_valid(t)) { self.theme = t.to_string(); }
        if let Some(p) = v.str("app_path") { self.app_path = p.to_string(); }
    }

    pub fn load(path: &str) -> Settings {
        let mut s = Settings::default();
        let all = LIMIT_KEYS.iter().fold(0, |m, (_, bit)| m | bit);
        match read_disk(path) {
            Disk::Missing => {}
            Disk::Unread(_) => {
                (s.health, s.unknown_limits, s.notice, s.halted) = (Health::Unread, all, NOTICE_UNREAD.into(), true);
            }
            Disk::Present { value: None, .. } => {
                (s.health, s.unknown_limits, s.notice, s.halted) = (Health::Damaged, all, NOTICE_DAMAGED.into(), true);
            }
            Disk::Present { value: Some(v), bad, .. } => {
                s.apply_file(&v);
                if !bad.is_empty() {
                    s.unknown_limits = LIMIT_KEYS.iter()
                        .filter(|(key, _)| bad.iter().any(|b| b == key)).fold(0, |m, (_, bit)| m | bit);
                    s.health = Health::Damaged;
                    s.halted = bad.iter().any(|b| PRIVACY_KEYS.contains(&b.as_str()));
                    s.notice = if s.halted { NOTICE_DAMAGED } else { NOTICE_PARTIAL }.into();
                }
            }
        }
        s
    }

    pub fn recording(&self) -> Recording {
        if self.halted { Recording::Halted } else if self.paused { Recording::Paused } else { Recording::On }
    }

    /// 사용자의 일시정지·다시 기록. 멈춘 동안 고른 일시정지는 다시 읽은 뒤에도 지킨다.
    pub fn request_paused(&mut self, paused: bool) {
        self.paused = paused;
        self.pause_requested = self.halted && paused;
    }

    /// 실행 중 확인(기록·파일 쓰기·상태 보고 직전): 파일을 열지 못하거나 제외 설정을 믿을 수 없게 됐으면 멈춘다.
    /// 읽어 둔 값은 버리지 않는다. 파일이 없는 것은 깨진 것이 아니며, 온전히 읽히는 바깥 수정은 반영하지 않는다.
    /// 이번에 멈췄으면 true.
    pub fn halt_if_untrusted(&mut self, path: &str) -> bool {
        if self.halted {
            return false;
        }
        let mut disk = read_disk(path);
        // 백신·동기화 도구가 잠깐 잡은 것으로는 멈추지 않는다.
        for _ in 0..3 {
            if !matches!(disk, Disk::Unread(_)) {
                break;
            }
            std::thread::sleep(std::time::Duration::from_millis(50));
            disk = read_disk(path);
        }
        let (health, notice) = match disk {
            Disk::Missing => return false,
            Disk::Unread(_) => (Health::Unread, NOTICE_UNREAD),
            Disk::Present { value: Some(_), bad, .. } if !bad.iter().any(|b| PRIVACY_KEYS.contains(&b.as_str())) => {
                return false;
            }
            Disk::Present { .. } => (Health::Damaged, NOTICE_DAMAGED),
        };
        (self.health, self.halted, self.notice) = (health, true, notice.into());
        // 켜 둔 일시정지는 파일을 지우거나 고쳐 다시 읽은 뒤에도 지킨다.
        self.pause_requested = self.paused;
        true
    }

    /// 열지 못했거나 기록을 멈춘 설정을 다시 읽는다. 믿을 수 있게 읽히면(파일을 지운 것 포함) 파일의 값으로 바꾼다.
    /// 이번에 기록 중지가 풀렸으면 true.
    pub fn recover(&mut self, path: &str) -> bool {
        if !self.halted && self.health != Health::Unread {
            return false;
        }
        let mut fresh = Settings::load(path);
        if !fresh.halted {
            let resumed = self.halted;
            // 파일을 지워 재개한 것은 첫 설치가 아니다: 이번 실행에서는 기본 한도로 기존 기록을 지우지 않는다.
            if resumed && matches!(read_disk(path), Disk::Missing) {
                fresh.unknown_limits = LIMIT_KEYS.iter().fold(0, |m, (_, bit)| m | bit);
            }
            fresh.paused |= self.pause_requested;
            *self = fresh;
            return resumed;
        }
        // 열리게 됐지만 여전히 믿을 수 없으면, 읽은 값과 해결 방법으로 바꾼다.
        if self.health == Health::Unread && fresh.health != Health::Unread {
            if self.pause_requested {
                fresh.request_paused(true);
            }
            *self = fresh;
        }
        false
    }

    /// 실행 중인 에이전트·설정 창의 저장. 기록을 멈춘 동안에는 파일을 쓰지 않는다
    /// (기본값이 섞인 값으로 덮으면 다음 실행부터 제외 설정 없이 기록한다).
    pub fn persist(&self, path: &str) -> std::io::Result<Option<String>> {
        if self.halted {
            return Err(std::io::Error::other(self.notice.clone()));
        }
        self.save(path)
    }

    /// 사용자가 설정 창에서 값을 보고 저장했다: 손상 원본을 사본으로 남기고 그 값으로 다시 기록한다.
    /// 열지 못한 파일은 덮지 않으며, 저장에 실패하면 멈춘 채로 둔다.
    pub fn confirm(&mut self, path: &str) -> std::io::Result<Option<String>> {
        let copy = self.save(path)?;
        (self.health, self.halted, self.pause_requested) = (Health::Ok, false, false);
        self.notice = String::new();
        Ok(copy)
    }

    /// 원자적으로 저장한다. 읽지 못한 파일은 덮어쓰지 않고, 온전히 해석하지 못하는 파일은
    /// 원본 사본을 남긴 뒤에만 바꾼다. 사본을 남겼으면 그 파일 이름을 돌려준다.
    pub fn save(&self, path: &str) -> std::io::Result<Option<String>> {
        use std::io::Write;
        if self.health == Health::Unread {
            return Err(std::io::Error::other(NOTICE_UNREAD));
        }
        let _guard = SAVE_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let copy = match read_disk(path) {
            Disk::Missing => None,
            Disk::Unread(e) => return Err(e),
            Disk::Present { bytes, value, bad } => {
                if value.is_none() || !bad.is_empty() { Some(keep_copy(path, &bytes)?) } else { None }
            }
        };
        let temp = format!("{path}.{}.tmp", std::process::id());
        let written = std::fs::File::create(&temp)
            .and_then(|mut f| f.write_all(json::to_string(&self.to_json()).as_bytes()).and_then(|_| f.sync_all()))
            .and_then(|_| std::fs::rename(&temp, path));
        if written.is_err() {
            let _ = std::fs::remove_file(&temp);
        }
        written.map(|_| copy)
    }
}

#[derive(Clone, Debug, PartialEq, Default)]
pub struct Summary {
    pub id: i64,
    pub kind: String,
    pub preview: String,
    pub pinned: bool,
    pub used: f64,
    pub size: i64,
    /// 빠른 목록 분류(전체·문서·그림·파일·폴더·웹·화면캡처, 겹칠 수 있음). 목록을 읽을 때 한 번 계산해 둔다.
    pub cats: CategorySet,
}

/// 분류·검색용 항목 정보(복호화 결과에서 만든 것, id별 캐시).
#[derive(Clone, Debug, Default)]
struct Info {
    cats: CategorySet,
    paths: Vec<String>,
    web_url: Option<String>,
}

/// 파일 항목 경로가 폴더인지. 네트워크 경로는 조회가 오래 걸릴 수 있어 확장자 추정(None)에 맡긴다.
fn path_kind(path: &str) -> Option<bool> {
    if path.starts_with("\\\\") {
        return None;
    }
    std::fs::metadata(path).ok().map(|m| m.is_dir())
}

impl Summary {
    pub fn to_json(&self) -> Value {
        Value::obj(vec![
            ("id", self.id.into()),
            ("kind", self.kind.as_str().into()),
            ("preview", self.preview.as_str().into()),
            ("pinned", self.pinned.into()),
            ("used", self.used.into()),
            ("size", self.size.into()),
            // 빠른 목록과 같은 분류(앱 화면이 경로만 저장한 캡처 항목도 같은 기준으로 거르고 미리보게).
            ("cats", Value::Arr(crate::category::Category::ALL.iter().filter(|c| self.cats.contains(**c))
                .map(|c| c.label().into()).collect())),
        ])
    }
}

pub struct Store {
    conn: Connection,
    /// 복호화한 미리보기(id → 글). 항목이 바뀔 때마다 50개를 다시 풀지 않도록 둔다.
    previews: HashMap<i64, String>,
    /// 분류·검색 정보(id → Info). 같은 내용을 다시 복사해 서식이 바뀌면 지운다.
    info: RefCell<HashMap<i64, Info>>,
}

/// FNV-1a 64비트(중복 판단용 — 길이와 종류를 함께 키로 쓴다).
pub fn content_hash(kind: &str, data: &[u8]) -> String {
    let mut h: u64 = 0xcbf29ce484222325;
    for b in kind.as_bytes().iter().chain(data) {
        h ^= *b as u64;
        h = h.wrapping_mul(0x100000001b3);
    }
    format!("{kind}:{}:{h:016x}", data.len())
}

impl Store {
    pub fn open(path: &str) -> Result<Store, String> {
        let conn = Connection::open(path)?;
        conn.exec(
            "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL; PRAGMA cache_size=-512;
             CREATE TABLE IF NOT EXISTS items(
                id INTEGER PRIMARY KEY, created REAL NOT NULL, used REAL NOT NULL, kind TEXT NOT NULL,
                hash TEXT NOT NULL UNIQUE, size INTEGER NOT NULL, pinned INTEGER NOT NULL DEFAULT 0,
                source TEXT NOT NULL DEFAULT '', preview BLOB NOT NULL, payload BLOB NOT NULL,
                extra BLOB NOT NULL DEFAULT x'');
             CREATE INDEX IF NOT EXISTS items_used ON items(used);",
        )?;
        // v1 → v2: HTML·RTF, v2 → v3: 전체 형식 묶음은 같은 extra 칸을 사용.
        let mut version = 0;
        conn.query("PRAGMA user_version", &[], |r| version = r.int(0))?;
        if version < 2 {
            let _ = conn.exec("ALTER TABLE items ADD COLUMN extra BLOB NOT NULL DEFAULT x''");
        }
        if version < 3 { conn.exec(&format!("PRAGMA user_version={SCHEMA_VERSION}"))?; }
        Ok(Store { conn, previews: HashMap::new(), info: RefCell::new(HashMap::new()) })
    }

    /// 새 항목이면 (id, true), 이미 있던 내용이면 (id, false)(순서만 앞으로, 서식은 새것으로).
    /// extra: 같은 내용의 다른 형식(HTML·RTF) 묶음 — 중복 판단에는 쓰지 않는다.
    pub fn insert(&self, kind: &str, data: &[u8], extra: &[u8], preview: &str, source: &str, now: f64)
                  -> Result<(i64, bool), String> {
        let hash = content_hash(kind, data);
        let mut existing = None;
        self.conn.query("SELECT id FROM items WHERE hash = ?", &[Arg::Text(&hash)], |r| existing = Some(r.int(0)))?;
        let sealed_extra = if extra.is_empty() { Vec::new() } else { crypt::protect(extra).ok_or("암호화 실패")? };
        if let Some(id) = existing {
            if extra.is_empty() {
                self.conn.run("UPDATE items SET used = ? WHERE id = ?", &[Arg::Real(now), Arg::Int(id)])?;
            } else {
                self.conn.run("UPDATE items SET used = ?, extra = ? WHERE id = ?",
                              &[Arg::Real(now), Arg::Blob(&sealed_extra), Arg::Int(id)])?;
                self.info.borrow_mut().remove(&id);
            }
            return Ok((id, false));
        }
        let sealed = crypt::protect(data).ok_or("암호화 실패")?;
        let sealed_preview = crypt::protect(preview.as_bytes()).ok_or("암호화 실패")?;
        self.conn.run(
            "INSERT INTO items(created, used, kind, hash, size, source, preview, payload, extra)              VALUES(?,?,?,?,?,?,?,?,?)",
            &[Arg::Real(now), Arg::Real(now), Arg::Text(kind), Arg::Text(&hash),
              Arg::Int((data.len() + extra.len()) as i64), Arg::Text(source), Arg::Blob(&sealed_preview),
              Arg::Blob(&sealed), Arg::Blob(&sealed_extra)],
        )?;
        Ok((self.conn.last_id(), true))
    }

    /// 같은 메모 파일의 후속 저장: 행 ID를 보존하고 내용·미리보기·크기·해시를 갱신한다.
    pub fn update_memo(&mut self, id: i64, data: &[u8], preview: &str, now: f64) -> Result<(), String> {
        if data.is_empty() || String::from_utf8_lossy(data).trim().is_empty() { return Ok(()); }
        let hash = content_hash("text", data);
        let sealed = crypt::protect(data).ok_or("암호화 실패")?;
        let sealed_preview = crypt::protect(preview.as_bytes()).ok_or("암호화 실패")?;
        self.conn.run("UPDATE items SET used=?, kind='text', hash=?, size=?, source='notepad.exe', preview=?, payload=?, extra=x'' WHERE id=?",
            &[Arg::Real(now), Arg::Text(&hash), Arg::Int(data.len() as i64), Arg::Blob(&sealed_preview), Arg::Blob(&sealed), Arg::Int(id)])?;
        self.previews.insert(id, preview.to_owned());
        self.info.borrow_mut().remove(&id);
        Ok(())
    }

    /// 자동 보관 정리(에이전트가 부르는 곳). 기록을 멈춘 동안에는 아무것도 지우지 않는다.
    pub fn enforce_recording(&self, s: &Settings, now: f64) -> Result<usize, String> {
        if s.halted { Ok(0) } else { self.enforce(s, now) }
    }

    /// 한도 정리: 보관 기간 → 개수 → 전체 용량 순서. 고정 항목은 지우지 않는다. 지운 개수.
    pub fn enforce(&self, s: &Settings, now: f64) -> Result<usize, String> {
        // 설정을 읽지 못해 알 수 없는 한도로는 지우지 않는다(기본값으로 기록을 잘라내지 않게).
        let known = |bit: u8| s.unknown_limits & bit == 0;
        let mut removed = 0;
        if known(4) {
            removed += self.conn.run("DELETE FROM items WHERE pinned = 0 AND used < ?",
                                     &[Arg::Real(now - s.max_age_days * 86400.0)])?;
        }
        if known(1) {
            removed += self.conn.run(
                "DELETE FROM items WHERE pinned = 0 AND id NOT IN \
                 (SELECT id FROM items WHERE pinned = 0 ORDER BY used DESC LIMIT ?)",
                &[Arg::Int(s.max_items)],
            )?;
        }
        while known(2) {
            let total = self.total_bytes()?;
            if total <= s.max_total_bytes {
                break;
            }
            let n = self.conn.run(
                "DELETE FROM items WHERE id = (SELECT id FROM items WHERE pinned = 0 ORDER BY used ASC LIMIT 1)", &[])?;
            if n == 0 {
                break;
            }
            removed += n;
        }
        Ok(removed)
    }

    pub fn total_bytes(&self) -> Result<i64, String> {
        let mut total = 0;
        self.conn.query("SELECT COALESCE(SUM(size), 0) FROM items", &[], |r| total = r.int(0))?;
        Ok(total)
    }

    pub fn count(&self) -> Result<i64, String> {
        let mut n = 0;
        self.conn.query("SELECT COUNT(*) FROM items", &[], |r| n = r.int(0))?;
        Ok(n)
    }

    /// 최근 사용 순. query가 있으면 미리보기에서 대소문자 무시 부분 일치(복호화 뒤 비교).
    pub fn recent(&mut self, limit: usize, query: Option<&str>) -> Result<Vec<Summary>, String> {
        let needle = query.map(|q| q.to_lowercase()).filter(|q| !q.is_empty());
        self.collect(limit, |s, _| {
            needle.as_ref().is_none_or(|n| s.preview.to_lowercase().contains(n.as_str()))
        })
    }

    /// 빠른 목록용: 분류에 속하고 키워드(공백 낱말 모두, 한글 조합 중 글자 포함)가 들어 있는 항목을
    /// 최근 사용 순으로 limit개까지. 검색 대상은 미리보기·파일 전체 경로·웹 주소(`category::matches_query`).
    pub fn list(&mut self, limit: usize, cat: Category, query: &str) -> Result<Vec<Summary>, String> {
        let query = query.trim();
        self.collect(limit, |s, info| {
            s.cats.contains(cat)
                && (query.is_empty() || category::matches_query(&Entry {
                    preview: s.preview.clone(), paths: info.paths.clone(), web_url: info.web_url.clone(),
                    ..Default::default()
                }, query))
        })
    }

    /// 최근 사용 순으로 훑으며 keep을 통과한 항목을 모은다. 미리보기·분류는 처음 볼 때만 복호화해 캐시한다.
    /// limit개를 채우면 멈춘다(그 뒤 항목은 복호화하지 않는다).
    fn collect(&mut self, limit: usize, mut keep: impl FnMut(&Summary, &Info) -> bool)
               -> Result<Vec<Summary>, String> {
        struct Row { id: i64, kind: String, pinned: bool, used: f64, size: i64, source: String, sealed: Option<Vec<u8>> }
        let mut rows = Vec::new();
        let cached = &self.previews;
        self.conn.query("SELECT id, kind, preview, pinned, used, size, source FROM items ORDER BY used DESC", &[], |r| {
            let id = r.int(0);
            let sealed = (!cached.contains_key(&id)).then(|| r.blob(2));
            rows.push(Row { id, kind: r.text(1), pinned: r.int(3) != 0, used: r.real(4), size: r.int(5), source: r.text(6), sealed });
        })?;
        let mut out = Vec::new();
        for row in &rows {
            if out.len() >= limit {
                break;
            }
            let preview = match &row.sealed {
                Some(sealed) => {
                    let p = crypt::unprotect(sealed).map(|b| String::from_utf8_lossy(&b).into_owned()).unwrap_or_default();
                    self.previews.insert(row.id, p.clone());
                    p
                }
                None => self.previews.get(&row.id).cloned().unwrap_or_default(),
            };
            let cached_info = self.info.borrow().get(&row.id).cloned();
            let info = match cached_info {
                Some(info) => info,
                None => {
                    let info = self.compute_info(row.id, &row.kind, &row.source, &preview);
                    self.info.borrow_mut().insert(row.id, info.clone());
                    info
                }
            };
            let summary = Summary { id: row.id, kind: row.kind.clone(), preview, pinned: row.pinned, used: row.used,
                                    size: row.size, cats: info.cats };
            if keep(&summary, &info) {
                out.push(summary);
            }
        }
        let seen: std::collections::HashSet<i64> = rows.iter().map(|r| r.id).collect();
        self.previews.retain(|id, _| seen.contains(id));
        self.info.borrow_mut().retain(|id, _| seen.contains(id));
        Ok(out)
    }

    /// 분류 판별(category.rs 규칙): 글·파일 항목만 내용을 풀어 본다(그림은 출처·미리보기로 충분).
    fn compute_info(&self, id: i64, kind: &str, source: &str, preview: &str) -> Info {
        let mut entry = Entry { id, kind: kind.to_string(), preview: preview.to_string(), source: source.to_string(),
                                ..Default::default() };
        if kind == "files" {
            if let Ok(Some((_, data, _))) = self.payload(id) {
                entry.paths = String::from_utf8_lossy(&data).lines().map(str::trim).filter(|p| !p.is_empty())
                    .map(str::to_owned).collect();
            }
        } else if kind == "text" {
            let mut sealed: Option<(Vec<u8>, Vec<u8>)> = None;
            let _ = self.conn.query("SELECT payload, extra FROM items WHERE id = ?", &[Arg::Int(id)], |r| {
                sealed = Some((r.blob(0), r.blob(1)));
            });
            if let Some((payload, extra)) = sealed {
                // 본문은 주소 한 개인지 볼 때만 쓴다. 긴 글(암호문 8KB 초과)은 주소일 수 없으므로 풀지 않는다.
                if payload.len() <= 8192 {
                    if let Some(data) = crypt::unprotect(&payload) {
                        entry.text = String::from_utf8_lossy(&data).into_owned();
                    }
                }
                if !extra.is_empty() {
                    let extra = crypt::unprotect(&extra).unwrap_or_default();
                    entry.web_url = crate::open_item::web_url_from_extra(&extra);
                    entry.formats = crate::open_item::formats_from_extra(&extra).into_iter().map(|(n, _)| n).collect();
                }
            }
        }
        let cats = category::classify(&entry, &path_kind);
        Info { cats, paths: entry.paths, web_url: entry.web_url }
    }

    /// (종류, 내용 지문) — 복호화 없이 읽는다(썸네일 디스크 캐시 키).
    pub fn kind_hash(&self, id: i64) -> Result<Option<(String, String)>, String> {
        let mut found = None;
        self.conn.query("SELECT kind, hash FROM items WHERE id = ?", &[Arg::Int(id)], |r| found = Some((r.text(0), r.text(1))))?;
        Ok(found)
    }

    /// 저장 크기(목록의 `size`와 같은 값 — 썸네일 메모리 캐시 키).
    pub fn size_of(&self, id: i64) -> Result<Option<i64>, String> {
        let mut found = None;
        self.conn.query("SELECT size FROM items WHERE id = ?", &[Arg::Int(id)], |r| found = Some(r.int(0)))?;
        Ok(found)
    }

    /// (종류, 내용, 서식 묶음).
    pub fn payload(&self, id: i64) -> Result<Option<(String, Vec<u8>, Vec<u8>)>, String> {
        let mut found = None;
        self.conn.query("SELECT kind, payload, extra FROM items WHERE id = ?", &[Arg::Int(id)], |r| {
            found = Some((r.text(0), r.blob(1), r.blob(2)))
        })?;
        Ok(match found {
            Some((kind, sealed, sealed_extra)) => {
                let extra = if sealed_extra.is_empty() { Vec::new() } else { crypt::unprotect(&sealed_extra).unwrap_or_default() };
                Some((kind, crypt::unprotect(&sealed).ok_or("복호화 실패")?, extra))
            }
            None => None,
        })
    }

    pub fn touch(&self, id: i64, now: f64) -> Result<bool, String> {
        Ok(self.conn.run("UPDATE items SET used = ? WHERE id = ?", &[Arg::Real(now), Arg::Int(id)])? == 1)
    }

    pub fn delete(&self, id: i64) -> Result<bool, String> {
        Ok(self.conn.run("DELETE FROM items WHERE id = ?", &[Arg::Int(id)])? == 1)
    }

    pub fn pin(&self, id: i64, pinned: bool) -> Result<bool, String> {
        Ok(self.conn.run("UPDATE items SET pinned = ? WHERE id = ?", &[Arg::Int(pinned as i64), Arg::Int(id)])? == 1)
    }

    pub fn clear(&self, keep_pinned: bool) -> Result<usize, String> {
        let n = if keep_pinned {
            self.conn.run("DELETE FROM items WHERE pinned = 0", &[])?
        } else {
            self.conn.run("DELETE FROM items", &[])?
        };
        // 지운 내용이 파일에 남지 않게 빈 공간을 정리한다(드물게만 실행).
        let _ = self.conn.exec("PRAGMA wal_checkpoint(TRUNCATE); VACUUM;");
        Ok(n)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn store() -> Store {
        Store::open(":memory:").unwrap()
    }

    impl Store {
        fn insert_plain(&self, kind: &str, data: &[u8], preview: &str, source: &str, now: f64)
                        -> Result<(i64, bool), String> {
            self.insert(kind, data, &[], preview, source, now)
        }
    }

    #[test]
    fn extra_formats_and_migration() {
        let s = store();
        let (id, _) = s.insert("text", b"hello", b"html-bytes", "hello", "", 1.0).unwrap();
        assert_eq!(s.payload(id).unwrap().unwrap().2, b"html-bytes".to_vec());
        let (again, new) = s.insert("text", b"hello", b"newer", "hello", "", 2.0).unwrap();
        assert!(!new && again == id);
        assert_eq!(s.payload(id).unwrap().unwrap().2, b"newer".to_vec());
        // v1 DB를 열면 extra 칸이 생긴다.
        let dir = std::env::temp_dir().join(format!("kagent-mig-{}", std::process::id()));
        let _ = std::fs::create_dir_all(&dir);
        let path = dir.join("v1.db");
        let _ = std::fs::remove_file(&path);
        {
            let c = Connection::open(path.to_str().unwrap()).unwrap();
            c.exec("CREATE TABLE items(id INTEGER PRIMARY KEY, created REAL NOT NULL, used REAL NOT NULL,                     kind TEXT NOT NULL, hash TEXT NOT NULL UNIQUE, size INTEGER NOT NULL, pinned INTEGER NOT NULL                     DEFAULT 0, source TEXT NOT NULL DEFAULT '', preview BLOB NOT NULL, payload BLOB NOT NULL);                     PRAGMA user_version=1;").unwrap();
        }
        let migrated = Store::open(path.to_str().unwrap()).unwrap();
        let (mid, _) = migrated.insert("text", b"x", b"y", "x", "", 1.0).unwrap();
        assert_eq!(migrated.payload(mid).unwrap().unwrap().2, b"y".to_vec());
        drop(migrated);
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn schema_v2_migration_preserves_legacy_rows_and_extra() {
        let dir = std::env::temp_dir().join(format!("kagent-mig-v2-{}", std::process::id()));
        let _ = std::fs::create_dir_all(&dir);
        let path = dir.join("v2.db");
        let _ = std::fs::remove_file(&path);
        {
            let c = Connection::open(path.to_str().unwrap()).unwrap();
            c.exec("CREATE TABLE items(id INTEGER PRIMARY KEY, created REAL NOT NULL, used REAL NOT NULL, kind TEXT NOT NULL, hash TEXT NOT NULL UNIQUE, size INTEGER NOT NULL, pinned INTEGER NOT NULL DEFAULT 0, source TEXT NOT NULL DEFAULT '', preview BLOB NOT NULL, payload BLOB NOT NULL, extra BLOB NOT NULL DEFAULT x''); PRAGMA user_version=2;").unwrap();
        }
        let migrated = Store::open(path.to_str().unwrap()).unwrap();
        let mut version = 0;
        migrated.conn.query("PRAGMA user_version", &[], |r| version = r.int(0)).unwrap();
        assert_eq!(version, 3);
        drop(migrated);
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn insert_dedupe_and_order() {
        let mut s = store();
        let (a, new_a) = s.insert_plain("text", "첫째".as_bytes(), "첫째", "notepad.exe", 1.0).unwrap();
        let (b, _) = s.insert_plain("text", "둘째".as_bytes(), "둘째", "", 2.0).unwrap();
        let (a2, new_a2) = s.insert_plain("text", "첫째".as_bytes(), "첫째", "", 3.0).unwrap();
        assert!(new_a && !new_a2);
        assert_eq!(a, a2);
        let ids: Vec<i64> = s.recent(10, None).unwrap().iter().map(|x| x.id).collect();
        assert_eq!(ids, vec![a, b]);
        assert_eq!(s.count().unwrap(), 2);
        assert_eq!(s.payload(a).unwrap().unwrap(), ("text".into(), "첫째".as_bytes().to_vec(), Vec::new()));
        assert_eq!(s.recent(10, Some("둘")).unwrap()[0].id, b);
    }

    #[test]
    fn memo_saves_update_one_encrypted_item_and_ignore_empty() {
        let mut s = store();
        let id = s.insert_plain("text", b"draft", "draft", "notepad.exe", 1.0).unwrap().0;
        s.update_memo(id, b"", "", 2.0).unwrap();
        s.update_memo(id, b"revised memo", "revised memo", 3.0).unwrap();
        assert_eq!(s.count().unwrap(), 1);
        assert_eq!(s.payload(id).unwrap().unwrap(), ("text".into(), b"revised memo".to_vec(), Vec::new()));
        assert_eq!(s.recent(10, None).unwrap()[0].id, id);
    }

    #[test]
    fn list_filters_by_category_and_keyword_newest_first() {
        let mut s = store();
        let doc = s.insert_plain("text", "분기 보고서".as_bytes(), "분기 보고서", "hwp.exe", 1.0).unwrap().0;
        let url = s.insert_plain("text", b"https://example.com/a", "https://example.com/a", "notepad.exe", 2.0).unwrap().0;
        let shot = s.insert_plain("image", b"png", "캡처 · 그림 1x1", "screenshot", 3.0).unwrap().0;
        let file = s.insert_plain("files", "C:\\없는폴더\\넷째.hwpx\nC:\\없는폴더\\사진.png".as_bytes(), "파일 2개", "explorer.exe", 4.0).unwrap().0;
        let ids = |v: Vec<Summary>| v.iter().map(|x| x.id).collect::<Vec<_>>();
        assert_eq!(ids(s.list(50, Category::All, "").unwrap()), vec![file, shot, url, doc]);
        assert_eq!(ids(s.list(50, Category::Document, "").unwrap()), vec![file, doc]);
        assert_eq!(ids(s.list(50, Category::Image, "").unwrap()), vec![file, shot]);
        assert_eq!(ids(s.list(50, Category::Capture, "").unwrap()), vec![shot]);
        assert_eq!(ids(s.list(50, Category::Web, "").unwrap()), vec![url]);
        assert_eq!(ids(s.list(50, Category::File, "").unwrap()), vec![file]);
        assert!(s.list(50, Category::Folder, "").unwrap().is_empty());
        // 키워드: 파일 전체 경로까지, 한글 조합 중 글자도
        assert_eq!(ids(s.list(50, Category::All, "넷ㅉ").unwrap()), vec![file]);
        assert_eq!(ids(s.list(50, Category::All, "보고 분기").unwrap()), vec![doc]);
        assert_eq!(ids(s.list(1, Category::All, "").unwrap()), vec![file]);
        // recent()도 분류를 채운다(빠른 목록이 메모리에서 거를 수 있게)
        let recent = s.recent(10, None).unwrap();
        assert!(recent.iter().find(|x| x.id == shot).unwrap().cats.contains(Category::Capture));
        // 지운 항목은 캐시에서도 빠진다
        s.delete(doc).unwrap();
        assert_eq!(ids(s.list(50, Category::Document, "").unwrap()), vec![file]);
    }

    #[test]
    fn limits_keep_pinned() {
        let mut s = store();
        let mut settings = Settings::default();
        settings.max_items = 3;
        let pinned = s.insert_plain("text", b"pinned", "p", "", 0.5).unwrap().0;
        s.pin(pinned, true).unwrap();
        for i in 0..6 {
            s.insert_plain("text", format!("t{i}").as_bytes(), "x", "", 10.0 + i as f64).unwrap();
        }
        assert_eq!(s.enforce(&settings, 20.0).unwrap(), 3);
        assert_eq!(s.count().unwrap(), 4); // 고정 1 + 최근 3
        settings.max_age_days = 1.0;
        assert_eq!(s.enforce(&settings, 10.0 + 86400.0 * 2.0).unwrap(), 3);
        assert_eq!(s.recent(10, None).unwrap()[0].id, pinned);
        settings.max_total_bytes = 0;
        s.insert_plain("text", &[1u8; 100], "big", "", 1e9).unwrap();
        s.enforce(&settings, 1e9).unwrap();
        assert_eq!(s.count().unwrap(), 1); // 고정만 남음
        assert_eq!(s.clear(true).unwrap(), 0);
        assert_eq!(s.clear(false).unwrap(), 1);
    }

    #[test]
    fn policy_2026_11_07_defaults_and_old_default_migration() {
        let s = Settings::default();
        assert_eq!((s.max_items, s.max_total_bytes, s.max_age_days as i64, s.watch_screenshots), (500, 200 * 1024 * 1024, 30, true));
        // 정책 전 파일에서 예전 기본값 50 → 500
        let mut old = Settings::default();
        old.apply_file(&json::parse(r#"{"max_items":50}"#).unwrap());
        assert_eq!(old.max_items, 500);
        // 사용자가 고른 다른 값은 유지
        let mut chosen = Settings::default();
        chosen.apply_file(&json::parse(r#"{"max_items":200}"#).unwrap());
        assert_eq!(chosen.max_items, 200);
        // 정책 반영 후 저장된 50은 사용자가 고른 값으로 보고 유지
        let mut kept = Settings::default();
        kept.apply_file(&json::parse(r#"{"max_items":50,"policy_rev":1}"#).unwrap());
        assert_eq!(kept.max_items, 50);
    }

    #[test]
    fn settings_ranges() {
        let mut st = Settings::default();
        st.apply(&json::parse(r#"{"max_items":5,"max_total_mb":100,"auto_paste":false,"excluded_apps":["A.EXE"]}"#)
            .unwrap());
        assert_eq!(st.max_items, 500); // 10 미만은 무시(기본값 500 유지)
        assert_eq!(st.max_total_bytes, 100 * 1024 * 1024);
        assert!(!st.auto_paste);
        assert_eq!(st.excluded_apps, vec!["a.exe"]);
        let back = Settings::default();
        let mut again = Settings::default();
        again.apply(&back.to_json());
        assert_eq!(again.max_items, back.max_items);
    }

    #[test]
    fn excel_target_paste_defaults_on_and_round_trips() {
        assert!(Settings::default().excel_target_paste, "기본 켬");
        // 예전 설정 파일(키 없음)도 켬
        assert!(Settings::load(&std::env::temp_dir().join("kagent-no-such-dir").join("settings.json").to_string_lossy()).excel_target_paste);
        let mut st = Settings::default();
        st.apply(&json::parse(r#"{"excel_target_paste":false}"#).unwrap());
        assert!(!st.excel_target_paste);
        st.apply(&json::parse(r#"{"excel_target_paste":"no"}"#).unwrap());
        assert!(!st.excel_target_paste, "참/거짓이 아니면 무시");
        let mut back = Settings::default();
        back.apply(&st.to_json());
        assert!(!back.excel_target_paste);
    }

    #[test]
    fn popup_geometry_round_trips_and_rejects_unreasonable_values() {
        let mut settings = Settings::default();
        settings.apply(&json::parse(r#"{"popup_x":120,"popup_y":80,"popup_width":520,"popup_height":460}"#).unwrap());
        assert_eq!((settings.popup_x, settings.popup_y, settings.popup_width, settings.popup_height), (120, 80, 520, 460));
        let mut loaded = Settings::default();
        loaded.apply(&settings.to_json());
        assert_eq!((loaded.popup_x, loaded.popup_y, loaded.popup_width, loaded.popup_height), (120, 80, 520, 460));
        loaded.apply(&json::parse(r#"{"popup_x":900000,"popup_width":10,"popup_height":99999}"#).unwrap());
        assert_eq!((loaded.popup_x, loaded.popup_width, loaded.popup_height), (120, 520, 460));
    }

    #[test]
    fn screenshot_watch_defaults_on_and_existing_value_is_preserved() {
        let mut settings = Settings::default();
        assert!(settings.watch_screenshots);
        settings.apply(&json::parse(r#"{"watch_screenshots":false}"#).unwrap());
        assert!(!settings.watch_screenshots);
        let mut roundtrip = Settings::default();
        roundtrip.apply(&settings.to_json());
        assert!(!roundtrip.watch_screenshots);
    }

    #[test]
    fn theme_defaults_to_system_round_trips_and_ignores_unknown_values() {
        assert_eq!(Settings::default().theme, "system");
        assert_eq!(Settings::load(&std::env::temp_dir().join("kagent-no-such-dir").join("settings.json").to_string_lossy()).theme, "system");
        let mut st = Settings::default();
        st.apply(&json::parse(r#"{"theme":"dark"}"#).unwrap());
        assert_eq!(st.theme, "dark");
        for bad in [r#"{"theme":"Dark"}"#, r#"{"theme":"blue"}"#, r#"{"theme":1}"#, r#"{"theme":""}"#] {
            st.apply(&json::parse(bad).unwrap());
            assert_eq!(st.theme, "dark", "{bad}");
        }
        let mut back = Settings::default();
        back.apply(&st.to_json());
        assert_eq!(back.theme, "dark");
        st.apply(&json::parse(r#"{"theme":"light"}"#).unwrap());
        assert_eq!(st.theme, "light");
        st.apply(&json::parse(r#"{"theme":"system"}"#).unwrap());
        assert_eq!(st.theme, "system");
    }

    #[test]
    fn collapsed_popup_setting_round_trips() {
        let mut settings = Settings::default();
        assert!(!settings.popup_collapsed);
        settings.apply(&json::parse(r#"{"popup_collapsed":true}"#).unwrap());
        assert!(settings.popup_collapsed);
        let mut loaded = Settings::default();
        loaded.apply(&settings.to_json());
        assert!(loaded.popup_collapsed);
    }

    #[test]
    fn preview_images_defaults_on_and_round_trips() {
        assert!(Settings::default().preview_images, "기본 켬");
        // 키가 없는 예전 설정 파일도 기본 켬
        assert!(Settings::load(&std::env::temp_dir().join("kagent-no-such-dir").join("settings.json").to_string_lossy()).preview_images);
        let mut st = Settings::default();
        st.apply(&json::parse(r#"{"preview_images":false}"#).unwrap());
        assert!(!st.preview_images, "끄기 적용");
        st.apply(&json::parse(r#"{"preview_images":"invalid"}"#).unwrap());
        assert!(!st.preview_images, "참/거짓이 아니면 무시");
        let mut back = Settings::default();
        back.apply(&st.to_json());
        assert!(!back.preview_images, "to_json -> apply 왕복");
        st.apply(&json::parse(r#"{"preview_images":true}"#).unwrap());
        assert!(st.preview_images, "다시 켜기 적용");
    }

    // ---- SETFIX2: 읽지 못한 settings.json 을 기본값으로 덮어쓰지 않는다(합성 자료) ----
    fn setting_dir(name: &str) -> std::path::PathBuf {
        let dir = std::env::temp_dir().join(format!("kagent-setfix2-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    fn copies(dir: &std::path::Path) -> Vec<Vec<u8>> {
        std::fs::read_dir(dir).unwrap().flatten()
            .filter(|e| e.file_name().to_string_lossy().starts_with("settings.json.broken-"))
            .map(|e| std::fs::read(e.path()).unwrap()).collect()
    }

    /// 다른 프로그램이 공유 없이 연 상태.
    fn exclusive(path: &std::path::Path) -> std::fs::File {
        use std::os::windows::fs::OpenOptionsExt;
        std::fs::OpenOptions::new().read(true).share_mode(0).open(path).unwrap()
    }

    #[test]
    fn damaged_settings_are_copied_before_overwrite() {
        for (i, original) in [&b"{\"max_items\":200,"[..], b"[1,2]", b"", b"\xff\xfe{}"].iter().enumerate() {
            let dir = setting_dir(&format!("damaged{i}"));
            let path = dir.join("settings.json");
            std::fs::write(&path, original).unwrap();
            let p = path.to_str().unwrap();
            let s = Settings::load(p);
            assert_eq!(std::fs::read(&path).unwrap(), *original, "읽기는 파일을 건드리지 않는다");
            s.save(p).unwrap();
            assert_eq!(copies(&dir), vec![original.to_vec()], "{i}");
            s.save(p).unwrap();
            assert_eq!(copies(&dir).len(), 1, "온전해진 뒤에는 사본을 더 만들지 않는다");
            let _ = std::fs::remove_dir_all(&dir);
        }
    }

    #[test]
    fn one_bad_value_keeps_the_others_and_the_original() {
        let dir = setting_dir("partial");
        let path = dir.join("settings.json");
        let original = br#"{"max_items":"many","hotkey":"Ctrl+Alt+K","timeline_roots":["D:\\work"],"paused":true,"policy_rev":1}"#;
        std::fs::write(&path, original).unwrap();
        let p = path.to_str().unwrap();
        let s = Settings::load(p);
        assert_eq!((s.hotkey.as_str(), s.paused, s.max_items), ("Ctrl+Alt+K", true, 500));
        assert_eq!(s.timeline_roots, vec!["D:\\work"]);
        s.save(p).unwrap();
        assert_eq!(copies(&dir), vec![original.to_vec()]);
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn missing_and_intact_settings_make_no_copy() {
        let dir = setting_dir("intact");
        let path = dir.join("settings.json");
        let p = path.to_str().unwrap();
        Settings::load(p).save(p).unwrap();
        Settings::load(p).save(p).unwrap();
        // 정책 전 파일의 예전 기본값 이전과 대문자 앱 이름은 손상이 아니다.
        std::fs::write(&path, br#"{"max_items":50,"excluded_apps":["A.EXE"],"future_key":1}"#).unwrap();
        Settings::load(p).save(p).unwrap();
        assert!(copies(&dir).is_empty());
        assert_eq!(std::fs::read_dir(&dir).unwrap().count(), 1, "임시 파일이 남지 않는다");
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn utf8_bom_settings_are_read() {
        let dir = setting_dir("bom");
        let path = dir.join("settings.json");
        std::fs::write(&path, b"\xef\xbb\xbf{\"hotkey\":\"Ctrl+Alt+K\"}").unwrap();
        assert_eq!(Settings::load(path.to_str().unwrap()).hotkey, "Ctrl+Alt+K");
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn locked_settings_are_never_replaced_by_defaults() {
        let dir = setting_dir("locked");
        let path = dir.join("settings.json");
        let original = br#"{"hotkey":"Ctrl+Alt+K","max_items":1000,"policy_rev":1}"#;
        std::fs::write(&path, original).unwrap();
        let p = path.to_str().unwrap();
        let lock = exclusive(&path);
        let s = Settings::load(p);
        assert!(s.save(p).is_err(), "잠긴 동안");
        drop(lock);
        assert!(s.save(p).is_err(), "잠금이 풀려도 읽지 못한 값으로는 덮지 않는다");
        assert_eq!(std::fs::read(&path).unwrap(), original);
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn locked_at_save_time_keeps_the_original() {
        let dir = setting_dir("locksave");
        let path = dir.join("settings.json");
        let p = path.to_str().unwrap();
        Settings::default().save(p).unwrap();
        let original = std::fs::read(&path).unwrap();
        let mut s = Settings::load(p);
        s.paused = true;
        let lock = exclusive(&path);
        assert!(s.save(p).is_err());
        drop(lock);
        assert_eq!(std::fs::read(&path).unwrap(), original);
        assert_eq!(std::fs::read_dir(&dir).unwrap().count(), 1);
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn recovers_the_file_values_once_it_opens_and_reports_notices() {
        let dir = setting_dir("recover");
        let path = dir.join("settings.json");
        let p = path.to_str().unwrap();
        let missing = Settings::load(p);
        assert_eq!((missing.health, missing.notice.as_str(), missing.unknown_limits), (Health::Ok, "", 0));
        std::fs::write(&path, br#"{"hotkey":"Ctrl+Alt+K","max_items":1000,"policy_rev":1}"#).unwrap();
        let lock = exclusive(&path);
        let mut s = Settings::load(p);
        assert_eq!((s.health, s.notice.as_str()), (Health::Unread, NOTICE_UNREAD));
        s.recover(p);
        assert_eq!(s.health, Health::Unread);
        drop(lock);
        s.recover(p);
        assert_eq!((s.health, s.hotkey.as_str(), s.max_items, s.unknown_limits), (Health::Ok, "Ctrl+Alt+K", 1000, 0));
        s.save(p).unwrap();
        std::fs::write(&path, b"{").unwrap();
        let damaged = Settings::load(p);
        assert_eq!((damaged.health, damaged.notice.as_str()), (Health::Damaged, NOTICE_DAMAGED));
        let copy = damaged.save(p).unwrap().expect("사본 이름");
        assert_eq!(std::fs::read(dir.join(copy)).unwrap(), b"{");
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn unknown_limits_never_prune_history() {
        let dir = setting_dir("prune");
        let path = dir.join("settings.json");
        let p = path.to_str().unwrap();
        for damaged in [&b"{broken"[..], br#"{"max_age_days":"forever"}"#] {
            std::fs::write(&path, damaged).unwrap();
            let s = store();
            s.insert("text", b"old", &[], "old", "", 1.0).unwrap();
            let mut settings = Settings::load(p);
            assert_eq!(s.enforce(&settings, 1e9).unwrap(), 0, "한도를 모르면 지우지 않는다");
            assert_eq!(s.count().unwrap(), 1);
            // 사용자가 한도를 직접 정하면 그때부터 적용한다.
            settings.apply(&json::parse(r#"{"max_age_days":30}"#).unwrap());
            assert_eq!(s.enforce(&settings, 1e9).unwrap(), 1);
        }
        // 한도와 무관한 값 하나만 틀리면 보관 정리는 그대로 한다.
        std::fs::write(&path, br#"{"theme":"blue"}"#).unwrap();
        let s = store();
        s.insert("text", b"old", &[], "old", "", 1.0).unwrap();
        assert_eq!(s.enforce(&Settings::load(p), 1e9).unwrap(), 1);
        let _ = std::fs::remove_dir_all(&dir);
    }

    // ---- KAGPAUSE1: 설정을 믿을 수 없으면 기록을 멈춘다(합성 자료) ----
    #[test]
    fn a_wrong_privacy_value_halts_and_other_wrong_values_do_not() {
        let dir = setting_dir("halt-keys");
        let path = dir.join("settings.json");
        let p = path.to_str().unwrap();
        assert_eq!(Settings::load(p).recording(), Recording::On, "파일 없음(첫 설치)");
        for bad in [r#"{"paused":"yes"}"#, r#"{"excluded_apps":"a.exe"}"#, r#"{"excluded_apps":["a.exe",1]}"#,
                    r#"{"excluded_apps":null}"#, r#"{"capture_text":0}"#, r#"{"capture_images":"no"}"#,
                    r#"{"capture_files":[]}"#, r#"{"watch_screenshots":"off"}"#, r#"{"capture_dirs_off":{}}"#,
                    "{", "[]", ""] {
            std::fs::write(&path, bad).unwrap();
            let s = Settings::load(p);
            assert_eq!((s.recording(), s.notice.as_str()), (Recording::Halted, NOTICE_DAMAGED), "{bad}");
        }
        for fine in [r#"{"max_items":"many"}"#, r#"{"max_item_mb":999}"#, r#"{"max_total_mb":1}"#,
                     r#"{"max_age_days":"forever"}"#, r#"{"hotkey":5}"#, r#"{"theme":"blue"}"#,
                     r#"{"auto_paste":"x"}"#, r#"{"popup_x":"x"}"#, r#"{"timeline_roots":"D:\\work"}"#] {
            std::fs::write(&path, fine).unwrap();
            let s = Settings::load(p);
            assert_eq!((s.recording(), s.notice.as_str()), (Recording::On, NOTICE_PARTIAL), "{fine}");
        }
        // 에이전트가 저장한 파일은 다음 실행에 멈춤이 되지 않는다.
        let mut own = Settings::default();
        own.apply(&json::parse(r#"{"paused":true,"excluded_apps":["A.EXE"],"capture_dirs_off":["D:\\Shot"],"capture_text":false}"#).unwrap());
        own.save(p).unwrap();
        assert_eq!(Settings::load(p).recording(), Recording::Paused);
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn halted_recording_resumes_by_itself_once_the_file_is_readable() {
        let dir = setting_dir("halt-resume");
        let path = dir.join("settings.json");
        let p = path.to_str().unwrap();
        std::fs::write(&path, br#"{"excluded_apps":["secret.exe"],"policy_rev":1}"#).unwrap();
        let lock = exclusive(&path);
        let mut s = Settings::load(p);
        assert_eq!((s.recording(), s.notice.as_str()), (Recording::Halted, NOTICE_UNREAD));
        assert!(!s.recover(p), "잠긴 동안");
        assert_eq!(s.recording(), Recording::Halted);
        drop(lock);
        assert!(s.recover(p));
        assert_eq!((s.recording(), s.excluded_apps.clone()), (Recording::On, vec!["secret.exe".to_string()]));
        assert!(!s.recover(p), "이미 풀린 뒤");

        // 손상 → 사용자가 고치거나 지우면 자동 재개.
        for fix in [Some(&br#"{"paused":false}"#[..]), None] {
            std::fs::write(&path, b"{").unwrap();
            let mut s = Settings::load(p);
            assert!(!s.recover(p));
            match fix {
                Some(bytes) => std::fs::write(&path, bytes).unwrap(),
                None => std::fs::remove_file(&path).unwrap(),
            }
            assert!(s.recover(p));
            assert_eq!(s.recording(), Recording::On);
            if fix.is_none() {
                // 지워서 재개: 기본 한도(30일)로 예전 기록을 바로 잘라내지 않는다.
                let history = store();
                history.insert("text", b"old", &[], "old", "", 1.0).unwrap();
                assert_eq!(history.enforce_recording(&s, 1e9).unwrap(), 0);
                assert_eq!(history.count().unwrap(), 1);
            }
        }

        // 멈춘 동안 고른 일시정지는 파일 값(false)보다 우선한다. 다시 '기록'을 고르면 취소된다.
        for (choices, want) in [(&[true][..], Recording::Paused), (&[true, false][..], Recording::On)] {
            std::fs::write(&path, br#"{"paused":false}"#).unwrap();
            let lock = exclusive(&path);
            let mut s = Settings::load(p);
            for paused in choices {
                s.request_paused(*paused);
                assert_eq!(s.recording(), Recording::Halted);
            }
            drop(lock);
            assert!(s.recover(p));
            assert_eq!(s.recording(), want);
        }
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn a_runtime_halt_keeps_the_pause_and_the_values_already_read() {
        let dir = setting_dir("halt-runtime");
        let path = dir.join("settings.json");
        let p = path.to_str().unwrap();
        std::fs::write(&path, br#"{"paused":true,"excluded_apps":["secret.exe"],"policy_rev":1}"#).unwrap();
        let mut s = Settings::load(p);
        assert!(!s.halt_if_untrusted(p), "온전한 파일");
        std::fs::write(&path, b"{").unwrap();
        assert!(s.halt_if_untrusted(p));
        assert!(!s.halt_if_untrusted(p), "이미 멈춘 뒤");
        assert_eq!((s.recording(), s.excluded_apps.clone()), (Recording::Halted, vec!["secret.exe".to_string()]));
        // 파일을 지워 재개해도 켜 둔 일시정지는 남는다.
        std::fs::remove_file(&path).unwrap();
        assert!(s.recover(p));
        assert_eq!(s.recording(), Recording::Paused);
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn halted_settings_are_written_only_after_the_user_confirms() {
        let dir = setting_dir("halt-confirm");
        let path = dir.join("settings.json");
        let p = path.to_str().unwrap();
        let original = br#"{"excluded_apps":"secret.exe","max_items":10,"policy_rev":1}"#;
        std::fs::write(&path, original).unwrap();
        let mut s = Settings::load(p);
        let history = store();
        for i in 0..12 {
            history.insert("text", format!("t{i}").as_bytes(), &[], "x", "", 1.0).unwrap();
        }
        assert_eq!(history.enforce_recording(&s, 1e9).unwrap(), 0, "읽힌 한도(10개·30일)로도 지우지 않는다");
        assert!(s.persist(p).is_err());
        assert_eq!(std::fs::read(&path).unwrap(), original);

        let lock = exclusive(&path);
        assert!(s.confirm(p).is_err(), "열지 못하는 파일은 확인해도 덮지 않는다");
        assert_eq!(s.recording(), Recording::Halted);
        drop(lock);

        let copy = s.confirm(p).unwrap().expect("원본 사본");
        assert_eq!(std::fs::read(dir.join(copy)).unwrap(), original);
        assert_eq!((s.recording(), s.notice.as_str()), (Recording::On, ""));
        assert_eq!(Settings::load(p).recording(), Recording::On);
        assert!(s.persist(p).is_ok());
        let _ = std::fs::remove_dir_all(&dir);
    }
}
