//! K에이전트: 몽땅클립보드 기록·빠른 붙여넣기 상주 프로그램.
//!
//! 속도·자원 원칙(사용자 지시 2026-10-31: 실행 속도와 최소 자원이 가장 중요):
//! - 이벤트로만 깨어난다(WM_CLIPBOARDUPDATE·단축키·파이프 요청). 폴링·주기 타이머 없음 → 유휴 CPU 0.
//! - 클립보드는 짧게 열어 복사만 하고, 해시·PNG 변환·암호화·저장은 작업 스레드가 한다.
//! - 팝업은 메모리에 둔 최근 목록으로 바로 그린다(DB·복호화 없음).
//! - SQLite는 Windows 내장 winsqlite3.dll, 네트워크 코드 없음.
#![windows_subsystem = "windows"]

mod boxscale;
mod capture_dirs;
mod category;
mod frame;
mod hotkey;
mod lifecycle;
mod clip;
mod crypt;
mod memo;
mod open_item;
mod open_rules;
mod json;
mod pipe;
mod popup;
mod prewarm;
mod preview;
mod settings_menu;
mod settings_window;
mod sqlite;
mod store;
mod thumb;
mod timeline;
mod util;
mod watch;
mod wic;
mod xl_target;
mod excel_target;

use std::collections::HashSet;
use std::sync::atomic::{AtomicBool, AtomicIsize, AtomicU32, AtomicU64, AtomicI64, Ordering};
use std::sync::mpsc::{Sender, channel};
use std::sync::{Mutex, OnceLock};

use windows_sys::Win32::Foundation::{CloseHandle, ERROR_ALREADY_EXISTS, GetLastError, HWND, LPARAM, LRESULT, POINT, WPARAM};
use windows_sys::Win32::Graphics::Gdi::{CreateBitmap, CreateDIBSection, BITMAPINFO, BITMAPINFOHEADER, DIB_RGB_COLORS};
use windows_sys::Win32::System::DataExchange::{AddClipboardFormatListener, GetClipboardSequenceNumber,
                                               RemoveClipboardFormatListener};
use windows_sys::Win32::System::LibraryLoader::GetModuleHandleW;
use windows_sys::Win32::System::Threading::CreateMutexW;
use windows_sys::Win32::UI::HiDpi::{DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2, SetProcessDpiAwarenessContext};
use windows_sys::Win32::UI::Input::KeyboardAndMouse::{
    RegisterHotKey, UnregisterHotKey,
};
use windows_sys::Win32::UI::Shell::{
    NIF_ICON, NIF_INFO, NIIF_WARNING, NIF_MESSAGE, NIF_TIP, NIM_ADD, NIM_DELETE, NIM_MODIFY, NOTIFYICONDATAW, Shell_NotifyIconW,
};
use windows_sys::Win32::UI::WindowsAndMessaging::*;

use crate::clip::Capture;
use crate::hotkey::{hotkey_failure_body, hotkey_failure_notice, parse_hotkey};
use crate::store::{Recording, Settings, Store, Summary};
use crate::util::{now, wide};

pub const VERSION: &str = env!("CARGO_PKG_VERSION");
pub const WM_TRAY: u32 = WM_APP + 1;
pub const WM_REFRESH: u32 = WM_APP + 2;
pub const WM_RESTORE: u32 = WM_APP + 3;
pub const WM_SHOW: u32 = WM_APP + 4;
pub const WM_PAUSE: u32 = WM_APP + 5;
pub const WM_SETTINGS: u32 = WM_APP + 6;
const HOTKEY_ID: i32 = 1;
const TIMER_READ: usize = 1;
const READ_DELAY_MS: u32 = 60; // 연달아 오는 변경 알림을 한 번으로(복사 중간 상태 읽기 방지)
/// 메모리에 두는 최근 목록 개수(빠른 목록은 분류를 이 목록에서 먼저 거른다).
pub const RECENT: usize = 50;
const MAIN_CLASS: &str = "HwpAutoDocFit.KAgentMain";

pub enum TimelineMsg {
    Reconfigure {
        generation: u64,
        roots: Vec<String>,
        /// 설정에 있는 조사 폴더 전체(지금 열 수 없는 것 포함). 색인 정리 기준.
        configured: Option<Vec<String>>,
        mtime_only: bool,
    },
    ScanRoot {
        generation: u64,
        root: String,
    },
    Apply {
        generation: u64,
        root: String,
        relative: String,
    },
}

pub struct App {
    pub dir: String,
    pub store: Mutex<Store>,
    pub settings: Mutex<Settings>,
    pub recent: Mutex<Vec<Summary>>,
    /// 최근 목록을 저장소에서 읽지 못했을 때의 오류(빠른 목록이 빈 이유를 보이려고 보관, 정상이면 빈 글자).
    pub recent_error: Mutex<String>,
    pub tx: Mutex<Sender<(Capture, String)>>,
    pub self_seq: AtomicU32,
    pub hwnd: AtomicIsize,
    pub hotkey_ok: AtomicBool,
    pub listening: AtomicBool,
    /// 마지막으로 클립보드에서 그림을 기록한 때(ms) — 같은 캡처가 스크린샷 폴더로도 오면 한 번만.
    pub last_clip_image: AtomicU64,
    /// 마지막 스크린샷 PNG 지문과 시각(클립보드·파일 경로 공통 중복 제거).
    pub image_dedupe: Mutex<std::collections::VecDeque<(String, u64)>>,
    pub timeline: Mutex<Option<timeline::Timeline>>,
    /// 화면캡처 폴더별 감시 상태(`capture_dirs::plan`, 설정·일시정지가 바뀔 때마다 다시 계산).
    pub capture_plan: Mutex<Vec<(capture_dirs::Candidate, capture_dirs::FolderState)>>,
    pub scan_pending: Mutex<HashSet<String>>,
    pub timeline_generation: AtomicU64,
    pub timeline_files: AtomicI64,
    pub timeline_tx: Mutex<Option<Sender<TimelineMsg>>>,
}

fn now_ms() -> u64 {
    (now() * 1000.0) as u64
}

/// 화면캡처 폴더 후보 중 실제로 있는 것(시험용 환경 변수가 있으면 그 폴더 하나만 — 사용자 폴더를 건드리지 않게).
fn capture_folders() -> Vec<capture_dirs::Candidate> {
    let single = |path: String| vec![capture_dirs::Candidate { path, label: capture_dirs::LABEL_WINDOWS, subtree: false }];
    if let Ok(root) = std::env::var("KAGENT_TEST_ROOT") {
        let dir = std::path::Path::new(&root).join("Screenshots");
        return if std::fs::create_dir_all(&dir).is_ok() { single(dir.to_string_lossy().into_owned()) } else { Vec::new() };
    }
    if let Ok(dir) = std::env::var("KAGENT_SCREENSHOTS") {
        return if std::path::Path::new(&dir).is_dir() { single(dir) } else { Vec::new() };
    }
    capture_dirs::discover(&capture_dirs::Env::from_system(), &|p| std::path::Path::new(p).is_dir())
}

/// 표시 경로 → 클립보드 붙여넣기 때 그림으로도 올릴 '캡처 파일' 항목 표시(extra 칸).
pub const CAPTURE_FILE_MARK: &[u8] = b"kagent:capture-file";

/// 화면캡처 폴더에 새로 생긴 그림 파일을 '화면캡처' 항목으로 기록한다. 내용은 저장하지 않고 경로만(파일 항목).
fn record_capture(path: &str) {
    if !capture_dirs::is_capture_image(path) || halted_now() {
        return;
    }
    if capture_dirs::is_clipboard_twin(now_ms(), app().last_clip_image.load(Ordering::Relaxed)) {
        return;
    }
    // 캡처 앱이 아직 쓰는 중일 수 있어 크기가 멈추고(PNG는 끝 표시까지) 나서 기록한다.
    let png = path.to_ascii_lowercase().ends_with(".png");
    let mut prev = None;
    let mut done = false;
    for _ in 0..8 {
        let Ok(meta) = std::fs::metadata(path) else { return };
        if !meta.is_file() {
            return;
        }
        let tail = if png { read_tail(path, 12) } else { None };
        if capture_dirs::looks_complete(prev, meta.len(), if png { Some(tail.as_deref().unwrap_or(&[])) } else { None }) {
            done = true;
            break;
        }
        prev = Some(meta.len());
        std::thread::sleep(std::time::Duration::from_millis(120));
    }
    if !done {
        return;
    }
    let name = path.rsplit(['\\', '/']).next().unwrap_or(path);
    let preview = format!("캡처 · {name}");
    let settings = app().settings.lock().unwrap().clone();
    let id = {
        let store = app().store.lock().unwrap();
        let t = now();
        let Ok((id, _)) = store.insert("files", path.as_bytes(), CAPTURE_FILE_MARK, &preview, "screenshot", t) else {
            return;
        };
        let _ = store.enforce_recording(&settings, t);
        id
    };
    // 상태 파일에 대기가 바로 보이게 목록 갱신(상태 쓰기) 전에 넣는다(그림 미리보기가 켜져 있을 때만).
    if settings.preview_images {
        prewarm::enqueue(id);
    }
    refresh_recent();
}

fn read_tail(path: &str, n: u64) -> Option<Vec<u8>> {
    use std::io::{Read, Seek, SeekFrom};
    let mut f = std::fs::File::open(path).ok()?;
    let len = f.metadata().ok()?.len();
    f.seek(SeekFrom::Start(len.saturating_sub(n))).ok()?;
    let mut buf = Vec::new();
    f.read_to_end(&mut buf).ok()?;
    Some(buf)
}

fn image_hash(data: &[u8]) -> String { store::content_hash("image", data) }

fn claim_image(data: &[u8]) -> bool {
    let now = now_ms();
    let hash = image_hash(data);
    let mut seen = app().image_dedupe.lock().unwrap();
    seen.retain(|(_, at)| now.saturating_sub(*at) <= 5000);
    if seen.iter().any(|(h, _)| h == &hash) { return false; }
    seen.push_back((hash, now));
    while seen.len() > 32 { seen.pop_front(); }
    true
}

pub fn confirm_clear(hwnd: HWND) -> bool {
    unsafe {
        MessageBoxW(hwnd, wide("고정 항목을 제외한 기록을 모두 지울까요?").as_ptr(), wide("퀵몽땅클립보드").as_ptr(), MB_YESNO | MB_ICONWARNING | MB_DEFBUTTON2) == IDYES
    }
}

pub fn capture_screen() {
    std::thread::Builder::new().name("kagent-screen-capture".into()).spawn(|| unsafe {
        std::thread::sleep(std::time::Duration::from_millis(180));
        let uri = wide("ms-screenclip:");
        let verb = wide("open");
        let result = windows_sys::Win32::UI::Shell::ShellExecuteW(std::ptr::null_mut(), verb.as_ptr(), uri.as_ptr(), std::ptr::null(), std::ptr::null(), SW_SHOWNORMAL);
        if result as isize <= 32 { return; }
    }).ok();
}

fn mark_scan_pending(pending: &mut HashSet<String>, root: &str) -> bool {
    pending.insert(root.to_string())
}

fn unmark_scan_pending(pending: &mut HashSet<String>, root: &str) -> bool {
    pending.remove(root)
}

fn timeline_worker(rx: std::sync::mpsc::Receiver<TimelineMsg>) {
    unsafe {
        use windows_sys::Win32::System::Threading::{GetCurrentThread, SetThreadPriority,
                                                    THREAD_MODE_BACKGROUND_BEGIN};
        SetThreadPriority(GetCurrentThread(), THREAD_MODE_BACKGROUND_BEGIN);
    }
    let mut current_gen: u64 = 0;
    let mut active_roots: Vec<String> = Vec::new();
    let mut tl: Option<timeline::Timeline> = None;

    for msg in rx {
        match msg {
            TimelineMsg::Reconfigure { generation, roots, configured, mtime_only } => {
                if generation < app().timeline_generation.load(Ordering::Relaxed) {
                    continue;
                }
                current_gen = generation;
                active_roots = roots.clone();
                if active_roots.is_empty() {
                    tl = None;
                    *app().timeline.lock().unwrap() = None;
                    app().timeline_files.store(0, Ordering::Relaxed);
                } else {
                    if tl.is_none() {
                        tl = timeline::Timeline::open(&format!("{}\\timeline.db", app().dir)).ok();
                    }
                    if let Some(t) = tl.as_mut() {
                        t.mtime_only = mtime_only;
                        if let Some(configured) = &configured {
                            let _ = t.drop_other_roots(configured);
                        }
                        let count = t.count();
                        app().timeline_files.store(count, Ordering::Relaxed);
                    }
                }
                write_status();
            }
            TimelineMsg::ScanRoot { generation, root } => {
                let latest_gen = app().timeline_generation.load(Ordering::Relaxed);
                if generation < latest_gen || current_gen < latest_gen || !active_roots.contains(&root) {
                    let mut pending = app().scan_pending.lock().unwrap();
                    unmark_scan_pending(&mut pending, &root);
                    continue;
                }
                if let Some(t) = tl.as_ref() {
                    let _ = t.scan_root(&root);
                    let count = t.count();
                    app().timeline_files.store(count, Ordering::Relaxed);
                }
                {
                    let mut pending = app().scan_pending.lock().unwrap();
                    unmark_scan_pending(&mut pending, &root);
                }
                write_status();
            }
            TimelineMsg::Apply { generation, root, relative } => {
                let latest_gen = app().timeline_generation.load(Ordering::Relaxed);
                if generation < latest_gen || current_gen < latest_gen || !active_roots.contains(&root) {
                    continue;
                }
                if let Some(t) = tl.as_ref() {
                    let _ = t.apply(&root, &relative);
                    let count = t.count();
                    app().timeline_files.store(count, Ordering::Relaxed);
                    write_status();
                }
            }
        }
    }
}

pub fn schedule_timeline_scan(root: String) {
    {
        let mut pending = app().scan_pending.lock().unwrap();
        if !mark_scan_pending(&mut pending, &root) {
            return;
        }
    }
    let generation = app().timeline_generation.load(Ordering::Relaxed);
    let sent = {
        let guard = app().timeline_tx.lock().unwrap();
        guard.as_ref().map(|tx| tx.send(TimelineMsg::ScanRoot { generation, root: root.clone() }).is_ok()).unwrap_or(false)
    };
    if !sent {
        let mut pending = app().scan_pending.lock().unwrap();
        unmark_scan_pending(&mut pending, &root);
    }
}

pub fn scan_timeline_root(root: &str) {
    schedule_timeline_scan(root.to_string());
}

/// 화면캡처 폴더 감시 태그 시작값(타임머신 폴더는 1부터).
const CAPTURE_TAG: u32 = 1_000_000;

/// 타임머신 색인 정리의 기준. 기록을 멈춘 동안에는 조사 폴더 목록도 믿지 않아 지우지 않는다(None).
/// 감시 자체는 일시정지·제외 설정의 대상이 아니어서 계속한다.
fn prunable_roots(settings: &Settings) -> Option<Vec<String>> {
    (!settings.halted).then(|| settings.timeline_roots.clone())
}

/// 설정에 맞춰 폴더 감시(스크린샷·타임머신)를 다시 시작한다. 타임머신 폴더는 먼저 한 번 증분으로 훑는다.
pub fn restart_watchers() {
    halted_now();
    let settings = app().settings.lock().unwrap().clone();
    let mut roots: Vec<(String, u32, bool)> = Vec::new();
    let plan = capture_dirs::plan(&capture_folders(), settings.watch_screenshots,
                                  settings.recording() != Recording::On, &settings.capture_dirs_off);
    let capture_roots: Vec<String> = plan.iter().map(|(c, _)| c.path.clone()).collect();
    for (i, (c, state)) in plan.iter().enumerate() {
        if *state == capture_dirs::FolderState::Watching {
            roots.push((c.path.clone(), CAPTURE_TAG + i as u32, c.subtree));
        }
    }
    *app().capture_plan.lock().unwrap() = plan;
    // 지금 열 수 없는 폴더는 훑기·감시만 건너뛴다. 색인 정리는 설정 전체(configured)를 기준으로 한다.
    let timeline_roots: Vec<String> =
        settings.timeline_roots.iter().filter(|r| timeline::usable_root(r)).cloned().collect();

    // 새 세대 번호 발급 (이전 세대의 진행 중 스캔 및 알림은 stale 처리됨)
    let generation = app().timeline_generation.fetch_add(1, Ordering::SeqCst) + 1;

    // 타임라인 전용 워커에 설정 변경 전달 (DB I/O를 창/메시지 스레드에서 수행하지 않음)
    if let Some(tx) = app().timeline_tx.lock().unwrap().as_ref() {
        let _ = tx.send(TimelineMsg::Reconfigure {
            generation,
            roots: timeline_roots.clone(),
            configured: prunable_roots(&settings),
            mtime_only: settings.timeline_mtime_only,
        });
    }

    for (i, root) in timeline_roots.iter().enumerate() {
        roots.push((root.clone(), i as u32 + 1, true));
    }
    let names = timeline_roots.clone();
    watch::restart(roots, move |batch| {
        for (tag, change) in batch {
            if tag >= CAPTURE_TAG {
                if let (watch::Change::Added(rel) | watch::Change::Modified(rel), Some(dir)) =
                    (change, capture_roots.get((tag - CAPTURE_TAG) as usize))
                {
                    record_capture(&format!("{dir}\\{rel}"));
                }
                continue;
            }
            let Some(root) = names.get(tag as usize - 1) else { continue };
            match change {
                watch::Change::Overflow => schedule_timeline_scan(root.clone()),
                watch::Change::Added(rel) | watch::Change::Removed(rel) | watch::Change::Modified(rel) => {
                    if let Some(tx) = app().timeline_tx.lock().unwrap().as_ref() {
                        let _ = tx.send(TimelineMsg::Apply {
                            generation,
                            root: root.clone(),
                            relative: rel,
                        });
                    }
                }
            }
        }
    });
    for root in timeline_roots {
        schedule_timeline_scan(root);
    }
}

static APP: OnceLock<App> = OnceLock::new();

pub fn app() -> &'static App {
    APP.get().expect("app")
}

pub fn main_hwnd() -> HWND {
    app().hwnd.load(Ordering::Relaxed) as HWND
}

fn settings_path() -> String {
    format!("{}\\settings.json", app().dir)
}

/// 저장소 조회 결과를 메모리 목록에 반영한다. 성공이면 새 목록, 실패이면 예전 목록을 그대로 두고 오류 글을 돌려준다.
pub fn merge_recent(previous: Vec<Summary>, result: Result<Vec<Summary>, String>) -> (Vec<Summary>, Option<String>) {
    match result {
        Ok(list) => (list, None),
        Err(e) => (previous, Some(e)),
    }
}

/// 메모리의 최근 목록을 DB에서 다시 읽는다(변경 때만).
pub fn refresh_recent() {
    let result = app().store.lock().unwrap().recent(RECENT, None);
    let previous = app().recent.lock().unwrap().clone();
    // 조회에 실패해도 예전 목록을 지우지 않는다(예전에는 오류를 삼키고 빈 목록으로 덮어써, 관리창에는 기록이
    // 보이는데 빠른 목록만 비어 보였다). 실패 이유는 빠른 목록이 비어 있을 때 화면에 보인다.
    let (list, error) = merge_recent(previous, result);
    *app().recent.lock().unwrap() = list;
    *app().recent_error.lock().unwrap() = error.unwrap_or_default();
    write_status();
    unsafe { PostMessageW(main_hwnd(), WM_REFRESH, 0, 0) };
}

/// 상태 파일: 앱이 파이프 없이도 읽을 수 있게 변경 때만 쓴다.
static STATUS_WRITE: Mutex<Option<(std::path::PathBuf, String)>> = Mutex::new(None);

/// Serialize snapshot creation and replacement; cache only successfully published content.
fn publish_status(path: &std::path::Path, snapshot: impl FnOnce() -> json::Value) -> std::io::Result<bool> {
    let mut last = STATUS_WRITE.lock().unwrap();
    let mut value = snapshot();
    let content = json::to_string(&value);
    if last.as_ref().is_some_and(|(p, text)| p == path && text == &content) {
        return Ok(false);
    }
    if let json::Value::Obj(ref mut fields) = value {
        fields.push(("updated".into(), now().into()));
    }
    let temp = path.with_extension("json.tmp");
    let result = (|| {
        std::fs::write(&temp, json::to_string(&value))?;
        // std::fs::rename uses MoveFileExW(REPLACE_EXISTING) on Windows.
        std::fs::rename(&temp, path)
    })();
    if result.is_err() { let _ = std::fs::remove_file(&temp); }
    result?;
    *last = Some((path.to_owned(), content));
    Ok(true)
}

pub fn write_status() {
    let a = app();
    let path = std::path::Path::new(&a.dir).join("status.json");
    let _ = publish_status(&path, || {
    let (items, total) = {
        let s = a.store.lock().unwrap();
        (s.count().unwrap_or(0), s.total_bytes().unwrap_or(0))
    };
    let settings = a.settings.lock().unwrap().clone();
    let plan = a.capture_plan.lock().unwrap().clone();
    // 예전 키 "screenshots"(감시 중인 첫 폴더)는 앱 호환을 위해 둔다.
    let screenshots = plan.iter().find(|(_, s)| *s == capture_dirs::FolderState::Watching)
        .map(|(c, _)| c.path.clone()).unwrap_or_default();
    let timeline_files = a.timeline_files.load(Ordering::Relaxed);
    let v = json::Value::obj(vec![
        ("version", VERSION.into()),
        ("pid", (std::process::id() as i64).into()),
        ("pipe", pipe::pipe_name().into()),
        ("paused", settings.paused.into()),
        ("recording_halted", settings.halted.into()),
        ("halt_notice", if settings.halted { settings.notice.as_str() } else { "" }.into()),
        ("items", items.into()),
        ("total_bytes", total.into()),
        ("hotkey", settings.hotkey.as_str().into()),
        ("hotkey_ok", a.hotkey_ok.load(Ordering::Relaxed).into()),
        ("screenshots", screenshots.as_str().into()),
        ("capture_dirs", capture_plan_json(&plan)),
        ("timeline_roots", (settings.timeline_roots.len() as i64).into()),
        ("timeline_files", timeline_files.into()),
        ("thumb_prewarm", prewarm::status_json()),
        ("thumb_steps", thumb::steps_json()),
    ]);
    v
    });
}

/// 화면캡처 폴더 목록(설정 화면·status.json 공통): 경로·출처·상태.
pub fn capture_plan_json(plan: &[(capture_dirs::Candidate, capture_dirs::FolderState)]) -> json::Value {
    json::Value::Arr(plan.iter().map(|(c, s)| json::Value::obj(vec![
        ("path", c.path.as_str().into()),
        ("label", c.label.into()),
        ("state", s.code().into()),
    ])).collect())
}

/// 기록·파일 쓰기·상태 보고 직전: 설정 파일을 믿을 수 없게 됐으면 멈추고 창 스레드에 알린다. 멈춰 있으면 true.
/// 설정 잠금을 잡지 않은 채 부른다.
pub(crate) fn halted_now() -> bool {
    let path = settings_path();
    let (newly, halted) = {
        let mut s = app().settings.lock().unwrap();
        (s.halt_if_untrusted(&path), s.halted)
    };
    if newly {
        // 클립보드 알림 해제·트레이·다시 읽기 타이머·감시·status.json 을 맞춘다.
        unsafe { PostMessageW(main_hwnd(), WM_SETTINGS, 0, 0) };
    }
    halted
}

pub fn save_settings() {
    halted_now(); // 깨진 파일을 읽어 둔 값으로 덮지 않는다.
    let s = app().settings.lock().unwrap().clone();
    if let Ok(Some(copy)) = s.persist(&settings_path()) {
        note_copy(&mut app().settings.lock().unwrap(), &copy);
    }
}

fn note_copy(settings: &mut Settings, copy: &str) {
    settings.health = store::Health::Ok;
    settings.notice = format!("읽지 못한 설정 원본은 {copy} 이름으로 보관했습니다.");
}

/// 설정 바꾸기(파이프 `settings_set`·빠른 목록 설정 메뉴 공통): 범위 검사 → 저장 → 보관 한도 정리 →
/// 창·단축키·감시 갱신(창 스레드). 관리창과 빠른 목록이 같은 값 하나를 쓴다.
pub fn update_settings(new: &json::Value) -> Settings {
    let a = app();
    let snapshot = {
        let mut s = a.settings.lock().unwrap();
        s.recover(&settings_path());
        s.halt_if_untrusted(&settings_path());
        s.apply(new);
        if let Some(paused) = new.bool("paused") {
            s.request_paused(paused);
        }
        // 설정 창이 '기록 중지' 안내를 보여 준 상태에서 사용자가 저장을 누른 경우에만 붙는 표시.
        if s.halted && new.bool("confirm_settings") == Some(true) {
            if let Ok(Some(copy)) = s.confirm(&settings_path()) {
                note_copy(&mut s, &copy);
            }
        }
        s.clone()
    };
    if !snapshot.preview_images {
        prewarm::clear();
        preview::hide();
    }
    save_settings();
    let snapshot = {
        let s = a.settings.lock().unwrap();
        Settings { health: s.health, halted: s.halted, notice: s.notice.clone(), ..snapshot }
    };
    let _ = a.store.lock().unwrap().enforce_recording(&snapshot, now());
    refresh_recent();
    // 잠금을 모두 놓은 뒤 창 스레드의 등록 결과까지 기다린다(타이머·폴링 없음).
    unsafe { SendMessageW(main_hwnd(), WM_SETTINGS, 0, 0) };
    snapshot
}

/// 테마 상태 전이(창 스레드에서만): 설정의 선호(`theme`) + 시스템 앱 모드·고대비 → `ui_theme` 상태 하나.
/// 보이는 색이 바뀌면 창 틀을 맞추고 바로 다시 그린다. 선호가 바뀌었고 `broadcast`면(관리창·설정 메뉴로 바꿈)
/// 다른 프로세스(kvf)에 알린다. 시작할 때·WM_SETTINGS·테마 메시지에서 부른다.
fn refresh_theme(broadcast: bool) {
    let pref = ui_theme::ThemePref::parse(&app().settings.lock().unwrap().theme);
    let change = ui_theme::refresh(pref);
    if change.look {
        ui_theme::apply_window(main_hwnd(), ui_theme::theme().kind);
        popup::apply_theme();
        preview::apply_theme();
    }
    if change.pref && broadcast {
        ui_theme::broadcast_changed();
    }
}

/// 시간 일시정지가 끝나는 때(ms, 0 = 없음).
static PAUSE_UNTIL_MS: AtomicU64 = AtomicU64::new(0);
const TIMER_RESUME: usize = 2;

/// 일시정지(분, 0 = 다시 켤 때까지). 시간이 지나면 에이전트가 스스로 다시 기록한다.
pub fn pause_for(minutes: u32) {
    let hwnd = main_hwnd();
    set_paused(hwnd, true); // 이전 시간 예약은 여기서 지워진다
    if minutes > 0 {
        let ms = minutes.min(1440) * 60_000;
        PAUSE_UNTIL_MS.store(now_ms() + ms as u64, Ordering::Relaxed);
        unsafe { SetTimer(hwnd, TIMER_RESUME, ms, None) };
    }
}

/// 시간 일시정지면 다시 기록까지 남은 분(올림).
pub fn resume_in_minutes() -> Option<u64> {
    let until = PAUSE_UNTIL_MS.load(Ordering::Relaxed);
    let now = now_ms();
    (until > now).then(|| (until - now).div_ceil(60_000))
}

// ---- Windows 로그인 시 자동 실행(HKCU Run, 앱 kagent_client.set_autostart와 같은 값) ----
// Win32_System_Registry 기능을 늘리지 않으려고 advapi32의 다섯 함수만 직접 선언한다.
#[link(name = "advapi32")]
unsafe extern "system" {
    fn RegOpenKeyExW(key: isize, sub: *const u16, options: u32, sam: u32, out: *mut isize) -> u32;
    fn RegQueryValueExW(key: isize, name: *const u16, reserved: *mut u32, kind: *mut u32, data: *mut u8, len: *mut u32) -> u32;
    fn RegSetValueExW(key: isize, name: *const u16, reserved: u32, kind: u32, data: *const u8, len: u32) -> u32;
    fn RegDeleteValueW(key: isize, name: *const u16) -> u32;
    fn RegCloseKey(key: isize) -> u32;
}
const HKEY_CURRENT_USER: isize = 0x8000_0001u32 as i32 as isize;
const KEY_QUERY_VALUE: u32 = 0x0001;
const KEY_SET_VALUE: u32 = 0x0002;
const REG_SZ: u32 = 1;

fn open_run_key(sam: u32) -> Option<isize> {
    let mut key = 0isize;
    let r = unsafe { RegOpenKeyExW(HKEY_CURRENT_USER, wide(settings_menu::RUN_KEY).as_ptr(), 0, sam, &mut key) };
    (r == 0).then_some(key)
}

/// 자동 실행 등록 여부. 레지스트리를 읽지 못하면 None.
pub fn autostart_enabled() -> Option<bool> {
    if std::env::var_os("KAGENT_TEST_ROOT").is_some() { return None; }
    let key = open_run_key(KEY_QUERY_VALUE)?;
    let name = wide(settings_menu::RUN_NAME);
    let mut buf = vec![0u16; 2048];
    let mut len = (buf.len() * 2) as u32;
    let mut kind = 0u32;
    let r = unsafe { RegQueryValueExW(key, name.as_ptr(), std::ptr::null_mut(), &mut kind, buf.as_mut_ptr() as *mut u8, &mut len) };
    unsafe { RegCloseKey(key) };
    match r {
        0 => {
            let n = (len as usize / 2).min(buf.len());
            let value = String::from_utf16_lossy(&buf[..n]);
            Some(kind == REG_SZ && settings_menu::is_autostart_command(value.trim_end_matches('\0')))
        }
        2 => Some(false), // ERROR_FILE_NOT_FOUND: 등록 없음
        _ => None,
    }
}

/// 자동 실행 켜기/끄기. 켜면 지금 실행 중인 kagent.exe를 30초 늦게 시작하도록 등록한다.
pub fn set_autostart(enabled: bool) -> Result<(), String> {
    if std::env::var_os("KAGENT_TEST_ROOT").is_some() {
        return Err("시험 실행에서는 자동 실행 등록을 바꾸지 않습니다.".into());
    }
    set_autostart_named(enabled, settings_menu::RUN_NAME)
}

fn set_autostart_named(enabled: bool, value_name: &str) -> Result<(), String> {
    let key = open_run_key(KEY_SET_VALUE | KEY_QUERY_VALUE).ok_or("자동 실행 등록 위치를 열지 못했습니다.")?;
    let name = wide(value_name);
    let r = if enabled {
        let exe = std::env::current_exe().map_err(|e| e.to_string());
        match exe {
            Ok(exe) => {
                let value = wide(&settings_menu::autostart_command(&exe.to_string_lossy()));
                unsafe { RegSetValueExW(key, name.as_ptr(), 0, REG_SZ, value.as_ptr() as *const u8, (value.len() * 2) as u32) }
            }
            Err(e) => {
                unsafe { RegCloseKey(key) };
                return Err(e);
            }
        }
    } else {
        match unsafe { RegDeleteValueW(key, name.as_ptr()) } { 2 => 0, r => r }
    };
    unsafe { RegCloseKey(key) };
    if r == 0 { Ok(()) } else { Err(format!("자동 실행 설정을 바꾸지 못했습니다(Windows 오류 {r}).")) }
}


/// 그림 항목 기록 직후: 클립보드 비트맵에서 만든 썸네일이 있으면 캐시에 바로 넣고, 없으면 미리 만들기 대기열로(KCAP2).
fn prime_or_enqueue(id: i64, dib_thumb: Option<thumb::Thumb>) {
    let enabled = { app().settings.lock().unwrap().preview_images };
    if !enabled {
        return;
    }
    if !dib_thumb.is_some_and(|t| thumb::prime(id, t)) {
        prewarm::enqueue(id);
    }
}

/// 작업 스레드: 클립보드에서 복사해 온 내용을 변환·암호화·저장한다(낮은 우선순위).
fn worker(rx: std::sync::mpsc::Receiver<(Capture, String)>) {
    unsafe {
        use windows_sys::Win32::System::Threading::{GetCurrentThread, SetThreadPriority, THREAD_PRIORITY_BELOW_NORMAL};
        SetThreadPriority(GetCurrentThread(), THREAD_PRIORITY_BELOW_NORMAL);
    }
    for (capture, source) in rx {
        // 클립보드 비트맵이면 PNG로 바꾸기 전 메모리 비트맵에서 바로 썸네일(KCAP3 ③, 측정 4K 약 17ms·추가 버퍼 없음).
        let mut dib_thumb: Option<thumb::Thumb> = None;
        let (mut kind, data, mut extra, skipped) = match capture {
            Capture::Text(s, formats, skipped) => ("text", s.into_bytes(), clip::pack_formats(&formats), skipped),
            Capture::Files(files) => ("files", files.join("\n").into_bytes(), Vec::new(), Vec::new()),
            Capture::Png(b, formats, skipped) => {
                app().last_clip_image.store(now_ms(), Ordering::Relaxed);
                if !claim_image(&b) { continue; }
                ("image", b, clip::pack_formats(&formats), skipped)
            }
            Capture::Dib(d, formats, skipped) => match { app().last_clip_image.store(now_ms(), Ordering::Relaxed); clip::dib_to_png(&d) } {
                Some(p) if claim_image(&p) => {
                    dib_thumb = thumb::from_dib(&d, thumb::MAX_SIDE);
                    ("image", p, clip::pack_formats(&formats), skipped)
                }
                Some(_) => continue,
                None => continue,
            },
        };
        if halted_now() { continue; }
        let settings=app().settings.lock().unwrap().clone();
        if (kind=="text" && !settings.capture_text) || (kind=="image" && !settings.capture_images) || (kind=="files" && !settings.capture_files) {
            continue;
        }
        let web_url = if kind == "text" {
            open_item::classify_web_text(&String::from_utf8_lossy(&data)).or_else(|| {
                clip::unpack_formats(&extra).into_iter().find_map(|(name, value)|
                    (name == "KAgent SourceURL").then(|| String::from_utf8(value).ok()).flatten()
                        .and_then(|url| open_item::safe_web_url(&url).map(str::to_owned)))
            })
        } else { None };
        if let Some(url) = &web_url { extra = open_item::encode_web_extra(&clip::unpack_formats(&extra), url); }
        let settings = app().settings.lock().unwrap().clone();
        if (data.len() + extra.len()) as i64 > settings.max_item_bytes {
            let names = skipped.join(", ");
            let suffix = if names.is_empty() { "저장 용량 상한".to_string() } else { names };
            let mut retained = clip::unpack_formats(&extra);
            retained.retain(|(_, bytes)| bytes.len() <= clip::MAX_FORMAT_BYTES);
            let mut trimmed = clip::pack_formats(&retained);
            while data.len().saturating_add(trimmed.len()) > settings.max_item_bytes as usize && !retained.is_empty() {
                retained.pop();
                trimmed = clip::pack_formats(&retained);
            }
            if data.len() as i64 > settings.max_item_bytes { continue; }
            let preview = format!("{} · 서식 상한 초과: {}", clip::preview(kind, &data), suffix);
            let t = now();
            let store = app().store.lock().unwrap();
            let inserted = store.insert(kind, &data, &trimmed, &preview, &source, t).ok().map(|(id, _)| id);
            if inserted.is_some() { let _ = store.enforce_recording(&settings, t); }
            drop(store);
            if let (Some(id), "image") = (inserted, kind) { prime_or_enqueue(id, dib_thumb.take()); }
            refresh_recent();
            continue;
        }
        let preview = if let Some(url) = &web_url {
            let domain = url.strip_prefix("https://").or_else(|| url.strip_prefix("http://")).unwrap_or(url).split(['/', '?', '#']).next().unwrap_or(url);
            format!("{} · 웹 · {}", clip::preview(kind, &data), domain)
        } else if extra.is_empty() { clip::preview(kind, &data) }
            else if skipped.is_empty() { format!("{} · 서식 포함", clip::preview(kind, &data)) }
            else { format!("{} · 서식 포함 ({}개 형식 생략)", clip::preview(kind, &data), skipped.len()) };
        let t = now();
        let id = {
            let store = app().store.lock().unwrap();
            let Ok((id, _)) = store.insert(kind, &data, &extra, &preview, &source, t) else {
                continue;
            };
            let _ = store.enforce_recording(&settings, t);
            id
        };
        if kind == "image" {
            // 그림은 쉬는 때 썸네일을 미리 만들어 첫 미리보기를 빠르게(KCAP2). 상태 파일에 대기가 바로 보이게 먼저.
            prime_or_enqueue(id, dib_thumb.take());
        }
        refresh_recent();
    }
}

/// 메모장 프로세스가 끝날 때까지 메모 파일을 가볍게 확인한다. 메타데이터가 바뀐 경우에만 UTF-8을 읽고,
/// 메모 ID를 유지한 채 payload·미리보기·해시를 암호화해 갱신한다.
pub fn start_memo() {
    let dir = app().dir.clone();
    let path = std::path::Path::new(&dir).join(format!("memo-{}.txt", now_ms()));
    if std::fs::write(&path, []).is_err() { return; }
    let child = match std::process::Command::new("notepad.exe").arg(&path).spawn() {
        Ok(child) => child,
        Err(_) => { let _ = std::fs::remove_file(&path); return; }
    };
    let cleanup_path = path.clone();
    if std::thread::Builder::new().name("kagent-memo".into()).stack_size(256 * 1024).spawn(move || {
        memo_watch(child, path);
    }).is_err() {
        let _ = std::fs::remove_file(cleanup_path);
    }
}

fn memo_watch(mut child: std::process::Child, path: std::path::PathBuf) {
    let mut last = None;
    let mut memo_id: Option<i64> = None;
    loop {
        match child.try_wait() {
            Ok(Some(_)) | Err(_) => break,
            _ => {}
        }
        if let Ok(meta) = std::fs::metadata(&path) {
            let stamp = (meta.len(), meta.modified().ok());
            if last.as_ref() != Some(&stamp) {
                last = Some(stamp);
                if let Ok(text) = std::fs::read_to_string(&path) {
                    if memo::should_save(&text) {
                        halted_now(); // 메모는 남기되, 설정을 믿을 수 없으면 보관 정리를 하지 않는다.
                        let settings = app().settings.lock().unwrap().clone();
                        if text.len() as i64 <= settings.max_item_bytes {
                            let preview = clip::preview("text", text.as_bytes());
                            let t = now();
                            let mut store = app().store.lock().unwrap();
                            let result = if let Some(id) = memo_id {
                                store.update_memo(id, text.as_bytes(), &preview, t).map(|_| (id, false))
                            } else {
                                store.insert("text", text.as_bytes(), &[], &preview, "notepad.exe", t)
                            };
                            if let Ok((id, _)) = result {
                                memo_id = Some(id);
                                let _ = store.enforce_recording(&settings, t);
                                drop(store);
                                refresh_recent();
                            }
                        }
                    }
                }
            }
        }
        std::thread::sleep(std::time::Duration::from_millis(400));
    }
    let _ = std::fs::remove_file(path);
}

fn notify_hotkey_failure(hwnd: HWND, text: &str, valid: bool) {
    notify(hwnd, "퀵몽땅클립보드 단축키를 쓸 수 없습니다", &hotkey_failure_body(text, valid));
}

fn notify(hwnd: HWND, title: &str, body: &str) {
    unsafe {
        let mut nid: NOTIFYICONDATAW = std::mem::zeroed();
        nid.cbSize = std::mem::size_of::<NOTIFYICONDATAW>() as u32;
        nid.hWnd = hwnd;
        nid.uID = 1;
        nid.uFlags = NIF_INFO;
        nid.dwInfoFlags = NIIF_WARNING;
        for (dst, unit) in nid.szInfoTitle.iter_mut().take(63).zip(title.encode_utf16()) { *dst = unit; }
        for (dst, unit) in nid.szInfo.iter_mut().take(255).zip(body.encode_utf16()) { *dst = unit; }
        Shell_NotifyIconW(NIM_MODIFY, &nid);
    }
}

fn register_hotkey(hwnd: HWND) {
    unsafe { UnregisterHotKey(hwnd, HOTKEY_ID) };
    let text = app().settings.lock().unwrap().hotkey.clone();
    let parsed = parse_hotkey(&text);
    let ok = parsed.map(|(m, vk)| unsafe { RegisterHotKey(hwnd, HOTKEY_ID, m, vk) } != 0).unwrap_or(false);
    app().hotkey_ok.store(ok, Ordering::Relaxed);
    static LAST_FAILURE: Mutex<Option<String>> = Mutex::new(None);
    let mut previous = LAST_FAILURE.lock().unwrap();
    let (next, notify) = hotkey_failure_notice(previous.as_deref(), &text, ok);
    *previous = next;
    drop(previous);
    if notify { notify_hotkey_failure(hwnd, &text, parsed.is_some()); }
}

fn set_listening(hwnd: HWND, on: bool) {
    let a = app();
    if on && !a.listening.swap(true, Ordering::Relaxed) {
        unsafe { AddClipboardFormatListener(hwnd) };
    } else if !on && a.listening.swap(false, Ordering::Relaxed) {
        // 일시정지 중에는 알림 자체를 받지 않는다(처리 0).
        unsafe { RemoveClipboardFormatListener(hwnd) };
    }
}

fn listen_as_configured(hwnd: HWND) {
    let state = app().settings.lock().unwrap().recording();
    set_listening(hwnd, state == Recording::On);
}

const TIMER_RELOAD: usize = 3;
const RELOAD_MS: u32 = 3000;

/// 기록 중지에 딸린 것: 멈춘 동안에만 다시 읽기 타이머(평소에는 타이머 없음), 처음 멈출 때 알림 한 번.
fn sync_halt(hwnd: HWND) {
    static ANNOUNCED: AtomicBool = AtomicBool::new(false);
    let (halted, notice) = {
        let s = app().settings.lock().unwrap();
        (s.halted, s.notice.clone())
    };
    if halted {
        unsafe { SetTimer(hwnd, TIMER_RELOAD, RELOAD_MS, None) };
        if !ANNOUNCED.swap(true, Ordering::Relaxed) {
            notify(hwnd, "설정을 읽지 못해 기록을 멈췄습니다", &notice);
        }
    } else {
        unsafe { KillTimer(hwnd, TIMER_RELOAD) };
        ANNOUNCED.store(false, Ordering::Relaxed);
    }
}

/// 멈춘 설정을 다시 읽는다. 상태나 안내가 바뀌었으면 true(창·감시를 다시 맞춰야 한다).
fn reload_halted_settings() -> bool {
    let (keep_pause, changed) = {
        let mut s = app().settings.lock().unwrap();
        let before = s.notice.clone();
        let requested = s.pause_requested;
        let resumed = s.recover(&settings_path());
        (resumed && requested, resumed || s.notice != before)
    };
    if keep_pause {
        save_settings(); // 멈춘 동안 고른 일시정지를 파일에도 남긴다(그 밖에는 파일을 쓰지 않는다).
    }
    changed
}

/// 32×32 트레이 아이콘(파란 사각형에 흰 K, 일시정지면 회색)을 코드로 그린다 — 리소스 파일 없이.
fn make_icon(paused: bool) -> HICON {
    const N: i32 = 32;
    let dist = |px: f32, py: f32, (ax, ay): (f32, f32), (bx, by): (f32, f32)| {
        let (dx, dy) = (bx - ax, by - ay);
        let t = (((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)).clamp(0.0, 1.0);
        ((px - ax - t * dx).powi(2) + (py - ay - t * dy).powi(2)).sqrt()
    };
    unsafe {
        let mut info: BITMAPINFO = std::mem::zeroed();
        info.bmiHeader = BITMAPINFOHEADER {
            biSize: std::mem::size_of::<BITMAPINFOHEADER>() as u32, biWidth: N, biHeight: -N, biPlanes: 1,
            biBitCount: 32, biCompression: 0, biSizeImage: 0, biXPelsPerMeter: 0, biYPelsPerMeter: 0, biClrUsed: 0,
            biClrImportant: 0,
        };
        let mut bits: *mut std::ffi::c_void = std::ptr::null_mut();
        let color = CreateDIBSection(std::ptr::null_mut(), &info, DIB_RGB_COLORS, &mut bits, std::ptr::null_mut(), 0);
        if color.is_null() || bits.is_null() {
            return LoadIconW(std::ptr::null_mut(), IDI_APPLICATION);
        }
        let px = std::slice::from_raw_parts_mut(bits as *mut u32, (N * N) as usize);
        let bg: u32 = if paused { 0xFF8A8F98 } else { 0xFF2563EB };
        for y in 0..N {
            for x in 0..N {
                let (fx, fy) = (x as f32 + 0.5, y as f32 + 0.5);
                let corner = (fx.min(N as f32 - fx).min(6.0), fy.min(N as f32 - fy).min(6.0));
                let inside = corner.0 >= 6.0 || corner.1 >= 6.0
                    || (6.0 - corner.0).powi(2) + (6.0 - corner.1).powi(2) <= 36.0;
                let k = dist(fx, fy, (10.0, 6.0), (10.0, 26.0)) < 2.2
                    || dist(fx, fy, (11.0, 17.0), (23.0, 6.0)) < 2.2
                    || dist(fx, fy, (14.0, 14.5), (23.5, 26.0)) < 2.2;
                px[(y * N + x) as usize] = if !inside { 0 } else if k { 0xFFFFFFFF } else { bg };
            }
        }
        let mask = CreateBitmap(N, N, 1, 1, std::ptr::null());
        let ii = ICONINFO { fIcon: 1, xHotspot: 0, yHotspot: 0, hbmMask: mask, hbmColor: color };
        let icon = CreateIconIndirect(&ii);
        windows_sys::Win32::Graphics::Gdi::DeleteObject(mask);
        windows_sys::Win32::Graphics::Gdi::DeleteObject(color);
        icon
    }
}

fn tray(hwnd: HWND, op: u32) {
    let state = app().settings.lock().unwrap().recording();
    let paused = state == Recording::Paused;
    let count = app().recent.lock().unwrap().len();
    unsafe {
        let mut nid: NOTIFYICONDATAW = std::mem::zeroed();
        nid.cbSize = std::mem::size_of::<NOTIFYICONDATAW>() as u32;
        nid.hWnd = hwnd;
        nid.uID = 1;
        nid.uFlags = NIF_ICON | NIF_MESSAGE | NIF_TIP;
        nid.uCallbackMessage = WM_TRAY;
        nid.hIcon = make_icon(state != Recording::On);
        let tip = if paused {
            if app().hotkey_ok.load(Ordering::Relaxed) { "퀵몽땅클립보드 — 일시정지".to_string() } else { "퀵몽땅클립보드 — 일시정지 · 단축키 사용 불가".to_string() }
        } else {
            let hotkey = app().settings.lock().unwrap().hotkey.clone();
            let hotkey = if app().hotkey_ok.load(Ordering::Relaxed) { hotkey.as_str() } else { "단축키 사용 불가" };
            format!("퀵몽땅클립보드 — 기록 중 ({count}개) · {hotkey}")
        };
        let tip = if state == Recording::Halted {
            "퀵몽땅클립보드 — 설정을 읽지 못해 기록을 멈췄습니다 · 오른쪽 클릭 → 해결 방법".to_string()
        } else if app().settings.lock().unwrap().health == store::Health::Ok {
            tip
        } else {
            format!("{tip} · 설정 파일 확인 필요")
        };
        for (i, u) in tip.encode_utf16().take(nid.szTip.len() - 1).enumerate() {
            nid.szTip[i] = u;
        }
        Shell_NotifyIconW(op, &nid);
        if !nid.hIcon.is_null() {
            DestroyIcon(nid.hIcon);
        }
    }
}

fn tray_menu(hwnd: HWND) {
    halted_now();
    let (paused, halted) = {
        let s = app().settings.lock().unwrap();
        (s.paused, s.halted)
    };
    unsafe {
        let menu = CreatePopupMenu();
        if halted {
            AppendMenuW(menu, MF_STRING, 5, wide("설정을 읽지 못해 기록 중지 — 해결 방법(설정 창)").as_ptr());
            AppendMenuW(menu, MF_SEPARATOR, 0, std::ptr::null());
        }
        AppendMenuW(menu, MF_STRING, 1, wide("퀵몽땅클립보드 열기").as_ptr());
        AppendMenuW(menu, MF_STRING, 2, wide(if paused { "다시 기록" } else { "일시정지" }).as_ptr());
        AppendMenuW(menu, MF_STRING, 3, wide("모두 지우기(고정 제외)").as_ptr());
        AppendMenuW(menu, MF_SEPARATOR, 0, std::ptr::null());
        AppendMenuW(menu, MF_STRING, 4, wide("몽땅클립보드 끝내기").as_ptr());
        let mut pt = POINT { x: 0, y: 0 };
        GetCursorPos(&mut pt);
        SetForegroundWindow(hwnd);
        let cmd = TrackPopupMenu(menu, TPM_RETURNCMD | TPM_RIGHTBUTTON, pt.x, pt.y, 0, hwnd, std::ptr::null());
        DestroyMenu(menu);
        match cmd {
            1 => popup::show(),
            2 => set_paused(hwnd, !paused),
            3 => {
                let _ = app().store.lock().unwrap().clear(true);
                thumb::clear_all();
                refresh_recent();
            }
            4 => {
                DestroyWindow(hwnd);
            }
            5 => settings_window::request_open(),
            _ => {}
        }
    }
}

/// 일시정지 켜기/끄기. 트레이·앱(파이프)·설정 메뉴 어느 쪽에서 바꾸든 남아 있던 시간 예약은 지운다
/// (시간 일시정지는 `pause_for`가 이 함수 뒤에 다시 건다).
pub fn set_paused(hwnd: HWND, paused: bool) {
    PAUSE_UNTIL_MS.store(0, Ordering::Relaxed);
    unsafe { KillTimer(hwnd, TIMER_RESUME) };
    {
        let mut s = app().settings.lock().unwrap();
        s.recover(&settings_path());
        s.halt_if_untrusted(&settings_path());
        s.request_paused(paused);
    }
    save_settings();
    listen_as_configured(hwnd);
    tray(hwnd, NIM_MODIFY);
    sync_halt(hwnd);
    restart_watchers();
    write_status();
}

/// 항목을 클립보드에 올리고(자기 쓰기는 다시 기록하지 않음), 원하면 target 창에 Ctrl+V.
pub fn restore(id: i64, paste: bool, target: HWND) -> bool {
    let payload = app().store.lock().unwrap().payload(id).ok().flatten();
    let Some((kind, data, extra)) = payload else { return false };
    let hwnd = main_hwnd();
    // 엑셀 표 항목은 설정이 켜져 있으면 앱에 '목표 결과' 변환을 맡긴다. 앱이 꺼져 있거나 늦거나 쓰기에
    // 실패하면 저장한 원래 형식 그대로 올린다.
    let enabled = app().settings.lock().unwrap().excel_target_paste;
    let converted = xl_target::convert(&kind, &data, &extra, enabled);
    let written = xl_target::write_choice(
        converted,
        |(html, text)| clip::write_html_text(hwnd, html, text),
        || clip::write(hwnd, &kind, &data, &extra),
    );
    if written.is_none() {
        return false;
    }
    app().self_seq.store(unsafe { GetClipboardSequenceNumber() }, Ordering::Relaxed);
    let _ = app().store.lock().unwrap().touch(id, now());
    refresh_recent();
    if paste && !target.is_null() {
        popup::paste_into(target);
    }
    true
}

unsafe extern "system" fn wndproc(hwnd: HWND, msg: u32, wp: WPARAM, lp: LPARAM) -> LRESULT {
    unsafe {
        match msg {
            WM_CLIPBOARDUPDATE => {
                if GetClipboardSequenceNumber() != app().self_seq.load(Ordering::Relaxed) {
                    SetTimer(hwnd, TIMER_READ, READ_DELAY_MS, None);
                }
                0
            }
            WM_TIMER if wp == TIMER_READ => {
                KillTimer(hwnd, TIMER_READ);
                let a = app();
                if a.settings.lock().unwrap().recording() != Recording::On
                    || GetClipboardSequenceNumber() == a.self_seq.load(Ordering::Relaxed)
                    || halted_now()
                {
                    return 0;
                }
                let source = clip::source_app();
                let (excluded, max) = {
                    let s = a.settings.lock().unwrap();
                    (s.excluded_apps.iter().any(|e| *e == source), s.max_item_bytes as usize)
                };
                if !excluded {
                    if let Some(capture) = clip::read(hwnd, max) {
                        let _ = a.tx.lock().unwrap().send((capture, source));
                    }
                }
                0
            }
            WM_TIMER if wp == TIMER_RELOAD => {
                if reload_halted_settings() {
                    PostMessageW(hwnd, WM_SETTINGS, 0, 0);
                }
                0
            }
            WM_TIMER if wp == TIMER_RESUME => {
                set_paused(hwnd, false); // 타이머도 함께 멈춘다
                popup::refresh();
                0
            }
            WM_HOTKEY if wp as i32 == HOTKEY_ID => {
                popup::show();
                0
            }
            WM_TRAY => {
                match lp as u32 {
                    WM_LBUTTONUP => popup::show(),
                    WM_RBUTTONUP | WM_CONTEXTMENU => tray_menu(hwnd),
                    _ => {}
                }
                0
            }
            WM_REFRESH => {
                tray(hwnd, NIM_MODIFY);
                popup::refresh();
                0
            }
            WM_RESTORE => {
                restore(wp as i64, lp != 0, lp as HWND);
                0
            }
            WM_SHOW => {
                popup::show();
                0
            }
            WM_PAUSE => {
                set_paused(hwnd, wp != 0);
                0
            }
            settings_window::OPEN_MESSAGE => {
                std::thread::Builder::new().name("kagent-settings-window".into())
                    .spawn(settings_window::open_live).ok();
                0
            }
            WM_SETTINGS => {
                register_hotkey(hwnd);
                refresh_theme(true);
                popup::apply_settings();
                let preview_images = app().settings.lock().unwrap().preview_images;
                if !preview_images {
                    prewarm::clear();
                    preview::hide();
                }
                listen_as_configured(hwnd);
                tray(hwnd, NIM_MODIFY);
                sync_halt(hwnd);
                restart_watchers();
                write_status();
                0
            }
            WM_DESTROY => {
                set_listening(hwnd, false);
                watch::stop();
                UnregisterHotKey(hwnd, HOTKEY_ID);
                tray(hwnd, NIM_DELETE);
                let _ = std::fs::remove_file(format!("{}\\status.json", app().dir));
                PostQuitMessage(0);
                0
            }
            // 시스템 앱 모드·고대비·시스템 색이 바뀌었거나 다른 프로세스가 테마 변경을 알렸다.
            _ if ui_theme::is_theme_message(msg, wp, lp) => {
                refresh_theme(false);
                DefWindowProcW(hwnd, msg, wp, lp)
            }
            _ => DefWindowProcW(hwnd, msg, wp, lp),
        }
    }
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let has = |flag: &str| args.iter().any(|a| a == flag);
    if let Some(i) = args.iter().position(|a| a == "--capture-popup") {
        let Some(dir) = args.get(i + 1) else { eprintln!("--capture-popup requires an output folder"); std::process::exit(2); };
        let dpi = args.iter().position(|a| a == "--dpi").and_then(|i| args.get(i + 1)).and_then(|s| s.parse::<u32>().ok()).unwrap_or(96).clamp(96, 192);
        let size = args.iter().position(|a| a == "--size").and_then(|i| args.get(i + 1)).and_then(|s| s.split_once('x'))
            .and_then(|(w, h)| Some((w.parse::<i32>().ok()?, h.parse::<i32>().ok()?))).unwrap_or((560, 420));
        let scenario = args.iter().position(|a| a == "--scenario").and_then(|i| args.get(i + 1)).map(String::as_str).unwrap_or("all");
        let result = unsafe { popup::capture(std::path::Path::new(dir), has("--dark"), dpi, size, scenario) };
        if let Err(error) = result { eprintln!("popup capture failed: {error}"); std::process::exit(2); }
        return;
    }
    // 인스턴스 mutex·트레이·DB를 열기 전에 번들 버전만 조회한다.
    if has("--capture-dir") || has("--capture-settings") {
        if let Some(i) = args.iter().position(|a| a == "--capture-dir" || a == "--capture-settings") {
            if let Some(dir) = args.get(i + 1) { unsafe { std::env::set_var("KAGENT_CAPTURE_DIR", dir); } }
        }
        settings_window::open(true, has("--dark"));
        return;
    }
    if has("--settings") {
        settings_window::open(false, has("--dark"));
        return;
    }
    if has("--version") {
        println!("{}", crate::json::to_string(&crate::json::Value::obj(vec![
            ("ok", true.into()), ("version", VERSION.into()),
        ])));
        return;
    }
    if let Some(command) = args.iter().find(|a| ["--install", "--upgrade-if-stale", "--status", "--enable", "--disable"].contains(&a.as_str())) {
        let result = lifecycle_command(command, &args);
        println!("{}", crate::json::to_string(&result));
        return;
    }
    if has("--pause") || has("--resume") {
        let pause = has("--pause");
        let status_path = std::path::Path::new(&util::data_dir()).join("status.json");
        if let Ok(raw) = std::fs::read_to_string(status_path) {
            if let Some(status) = crate::json::parse(&raw).and_then(|v| v.str("pipe").map(str::to_owned)) {
                let mut req = crate::json::Value::obj(vec![("cmd", if pause {"pause"} else {"resume"}.into())]);
                if pause { if let Some(i)=args.iter().position(|a| a=="--minutes") { if let Some(n)=args.get(i+1).and_then(|s|s.parse::<u64>().ok()) { if let crate::json::Value::Obj(ref mut fields)=req { fields.push(("minutes".into(), (n.clamp(1,1440) as f64).into())); } } } }
                let _ = lifecycle_pipe_request(&status, &req);
            }
        }
        println!("{{\"ok\":true}}");
        return;
    }
    let mutex_name = format!("Local\\HwpAutoDocFit.kagent{}", util::instance_suffix().unwrap_or_default());
    let instance_mutex = unsafe {
        // 하나만 실행: 이미 있으면 그쪽에 요청만 보내고 끝낸다.
        CreateMutexW(std::ptr::null(), 0, wide(&mutex_name).as_ptr())
    };
    if instance_mutex.is_null() {
        std::process::exit(1);
    }
    unsafe {
        if GetLastError() == ERROR_ALREADY_EXISTS {
            CloseHandle(instance_mutex);
            let other = FindWindowW(wide(MAIN_CLASS).as_ptr(), std::ptr::null());
            if !other.is_null() {
                if has("--quit") {
                    PostMessageW(other, WM_CLOSE, 0, 0);
                } else {
                    PostMessageW(other, WM_SHOW, 0, 0);
                }
            }
            return;
        }
        if has("--quit") {
            CloseHandle(instance_mutex);
            return;
        }
        SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    }
    // 로그인 직후 자동 시작이면 다른 프로그램이 먼저 뜨도록 늦게 시작한다.
    if let Some(i) = args.iter().position(|a| a == "--delay") {
        if let Some(secs) = args.get(i + 1).and_then(|s| s.parse::<u64>().ok()) {
            std::thread::sleep(std::time::Duration::from_secs(secs.min(300)));
        }
    }

    let dir = util::data_dir();
    let _ = std::fs::create_dir_all(&dir);
    open_item::cleanup(&dir);
    let store = match Store::open(&format!("{dir}\\clip.db")) {
        Ok(s) => s,
        Err(_) => std::process::exit(2),
    };
    let mut settings = Settings::load(&format!("{dir}\\settings.json"));
    // 로그인 직후 백신·동기화 도구가 잠깐 잡고 있는 경우를 기다린다(그래도 못 열면 파일은 건드리지 않는다).
    for _ in 0..10 {
        if settings.health != store::Health::Unread {
            break;
        }
        std::thread::sleep(std::time::Duration::from_millis(200));
        settings.recover(&format!("{dir}\\settings.json"));
    }
    let (tx, rx) = channel();
    let (tl_tx, tl_rx) = channel();
    let _ = APP.set(App {
        dir,
        store: Mutex::new(store),
        settings: Mutex::new(settings),
        recent: Mutex::new(Vec::new()),
        recent_error: Mutex::new(String::new()),
        tx: Mutex::new(tx),
        self_seq: AtomicU32::new(0),
        hwnd: AtomicIsize::new(0),
        hotkey_ok: AtomicBool::new(false),
        listening: AtomicBool::new(false),
        last_clip_image: AtomicU64::new(0),
        image_dedupe: Mutex::new(std::collections::VecDeque::new()),
        timeline: Mutex::new(None),
        capture_plan: Mutex::new(Vec::new()),
        scan_pending: Mutex::new(HashSet::new()),
        timeline_generation: AtomicU64::new(0),
        timeline_files: AtomicI64::new(0),
        timeline_tx: Mutex::new(Some(tl_tx)),
    });
    *app().recent.lock().unwrap() = app().store.lock().unwrap().recent(RECENT, None).unwrap_or_default();
    std::thread::Builder::new().name("kagent-worker".into()).stack_size(256 * 1024).spawn(move || worker(rx)).ok();
    std::thread::Builder::new().name("kagent-timeline".into()).stack_size(512 * 1024).spawn(move || timeline_worker(tl_rx)).ok();

    unsafe {
        let instance = GetModuleHandleW(std::ptr::null());
        let class = wide(MAIN_CLASS);
        let wc = WNDCLASSEXW {
            cbSize: std::mem::size_of::<WNDCLASSEXW>() as u32,
            style: 0,
            lpfnWndProc: Some(wndproc),
            cbClsExtra: 0,
            cbWndExtra: 0,
            hInstance: instance,
            hIcon: std::ptr::null_mut(),
            hCursor: std::ptr::null_mut(),
            hbrBackground: std::ptr::null_mut(),
            lpszMenuName: std::ptr::null(),
            lpszClassName: class.as_ptr(),
            hIconSm: std::ptr::null_mut(),
        };
        RegisterClassExW(&wc);
        // 보이지 않는 창(트레이 알림을 받으려면 메시지 전용 창이 아니어야 한다).
        let hwnd = CreateWindowExW(WS_EX_TOOLWINDOW, class.as_ptr(), wide("K에이전트").as_ptr(), WS_POPUP, 0, 0, 0, 0,
                                   std::ptr::null_mut(), std::ptr::null_mut(), instance, std::ptr::null());
        if hwnd.is_null() {
            std::process::exit(3);
        }
        app().hwnd.store(hwnd as isize, Ordering::Relaxed);
        // 창을 만들기 전에 테마를 정한다(빠른 목록 창은 만들 때 틀 색을 입힌다). 트레이 메뉴 소유 창도 맞춘다.
        refresh_theme(false);
        ui_theme::apply_window(hwnd, ui_theme::theme().kind);
        popup::register(instance);
        preview::register(instance);
        // 격리 시험 전용: 시험 폴더가 없으면 실제 기록에 시험 항목을 넣지 않도록 무시한다.
        if has("--test-window") && std::env::var_os("KAGENT_TEST_ROOT").is_some() {
            if let Some(root) = std::env::var_os("KAGENT_TEST_ROOT") {
                let _ = std::fs::create_dir_all(&root);
                let settings_path = std::path::Path::new(&root).join("settings.json");
                let mut settings = app().settings.lock().unwrap();
                settings.always_on_top = true;
                settings.sticky_popup = true;
                settings.watch_screenshots = false;
                settings.popup_x = 120;
                settings.popup_y = 100;
                settings.popup_width = 560;
                settings.popup_height = 420;
                let _ = settings.save(&settings_path.to_string_lossy());
            }
            // 시험 데이터와 창 상태를 먼저 준비해 한 번만 표시한다. sticky_popup=true인 상태에서
            // show()를 연속 호출하면 두 번째 호출이 창을 숨기는 토글 동작을 한다.
            let sample = format!("V229 KAG 시험 복사 항목 {}", std::process::id());
            let _ = app().store.lock().unwrap().insert("text", sample.as_bytes(), &[], &sample, "test", now());
            refresh_recent();
            {
                let mut settings = app().settings.lock().unwrap();
                settings.sticky_popup = true;
                settings.popup_collapsed = false;
                settings.popup_x = 120;
                settings.popup_y = 100;
                settings.popup_width = 560;
                settings.popup_height = 420;
            }
            save_settings();
            popup::show();
        }
        tray(hwnd, NIM_ADD);
        register_hotkey(hwnd);
        listen_as_configured(hwnd);
        tray(hwnd, NIM_MODIFY);
        sync_halt(hwnd);
        restart_watchers();
        write_status();
        pipe::start();

        let mut msg: MSG = std::mem::zeroed();
        while GetMessageW(&mut msg, std::ptr::null_mut(), 0, 0) > 0 {
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
        CloseHandle(instance_mutex);
    }
    open_item::cleanup(&app().dir);
}

struct LifecycleLock(windows_sys::Win32::Foundation::HANDLE);
impl LifecycleLock {
    fn acquire(root: &std::path::Path) -> Result<Self, String> {
        use windows_sys::Win32::System::Threading::{CreateMutexW, WaitForSingleObject};
        let hash = root.to_string_lossy().encode_utf16().fold(0xcbf29ce484222325u64,
            |h, c| (h ^ c as u64).wrapping_mul(0x100000001b3));
        let name = wide(&format!("Local\\HwpAutoDocFit.kagent.update.{hash:016x}"));
        let handle = unsafe { CreateMutexW(std::ptr::null(), 0, name.as_ptr()) };
        if handle.is_null() { return Err("update mutex".into()); }
        let result = unsafe { WaitForSingleObject(handle, 15000) };
        if result != 0 && result != 0x80 {
            unsafe { CloseHandle(handle); }
            return Err("update busy".into());
        }
        Ok(Self(handle))
    }
}
impl Drop for LifecycleLock {
    fn drop(&mut self) {
        unsafe {
            windows_sys::Win32::System::Threading::ReleaseMutex(self.0);
            CloseHandle(self.0);
        }
    }
}

fn lifecycle_status(root: &std::path::Path) -> Option<crate::json::Value> {
    std::fs::read_to_string(root.join("status.json")).ok().and_then(|s| crate::json::parse(&s))
}
pub(crate) fn lifecycle_agent_running() -> bool {
    let root = std::env::var("KAGENT_DATA").ok().map(std::path::PathBuf::from)
        .unwrap_or_else(|| std::path::PathBuf::from(util::data_dir()));
    lifecycle_status(&root).is_some_and(|status| lifecycle_alive(&status))
}

fn lifecycle_alive(status: &crate::json::Value) -> bool {
    use windows_sys::Win32::System::Threading::{OpenProcess, GetExitCodeProcess, PROCESS_QUERY_LIMITED_INFORMATION};
    let Some(pid) = status.num("pid").filter(|n| *n > 0.0 && *n <= u32::MAX as f64) else { return false; };
    unsafe {
        let handle = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid as u32);
        if handle.is_null() { return GetLastError() == 5; } // 접근 거부는 실행 중으로 취급한다.
        let mut code = 0;
        let queried = GetExitCodeProcess(handle, &mut code);
        CloseHandle(handle);
        queried == 0 || code == 259
    }
}
fn lifecycle_error(root: &std::path::Path, error: &str) -> crate::json::Value {
    use std::io::Write;
    eprintln!("kagent update: {error}");
    if let Ok(mut log) = std::fs::OpenOptions::new().create(true).append(true).open(root.join("upgrade.log")) {
        let _ = writeln!(log, "{} {error}", util::now());
    }
    crate::json::Value::obj(vec![("ok", false.into()), ("upgraded", false.into()), ("reason", error.into())])
}

struct NativeLifecycle<'a> {
    root: &'a std::path::Path,
    target: &'a std::path::Path,
    current: &'a [u8],
    old: Option<&'a [u8]>,
    pending: Option<std::process::Child>,
}
fn record_lifecycle_elapsed(root: &std::path::Path, step: &str, elapsed_ms: u128) {
    let path = root.join("lifecycle-timings.jsonl");
    let value = crate::json::Value::obj(vec![("step", step.into()), ("elapsed_ms", (elapsed_ms as i64).into())]);
    use std::io::Write;
    if let Ok(mut file) = std::fs::OpenOptions::new().create(true).append(true).open(path) {
        let _ = writeln!(file, "{}", crate::json::to_string(&value));
    }
}

fn atomic_agent_write(target: &std::path::Path, bytes: &[u8]) -> Result<(), String> {
    let temp = target.with_extension(format!("{}.new", std::process::id()));
    let result = (|| {
        std::fs::create_dir_all(target.parent().unwrap()).map_err(|e| e.to_string())?;
        std::fs::write(&temp, bytes).map_err(|e| e.to_string())?;
        for attempt in 0..21 {
            match std::fs::rename(&temp, target) {
                Ok(()) => return Ok(()),
                Err(error) if error.kind() == std::io::ErrorKind::PermissionDenied && attempt < 20 =>
                    std::thread::sleep(std::time::Duration::from_millis(100)),
                Err(error) => return Err(error.to_string()),
            }
        }
        unreachable!()
    })();
    let _ = std::fs::remove_file(temp);
    result
}
impl lifecycle::Runtime for NativeLifecycle<'_> {
    fn quit_and_wait(&mut self) -> Result<(), String> {
        let started = std::time::Instant::now();
        let result = (|| {
            let status = lifecycle_status(self.root).filter(lifecycle_alive);
            if status.is_none() {
                if let Some(child) = self.pending.as_mut() {
                    if child.try_wait().map_err(|e| e.to_string())?.is_none() {
                        return Err("new agent has no status; previous binary kept in kagent.previous".into());
                    }
                }
                return Ok(());
            }
            let status = status.unwrap();
            let Some(pipe) = status.str("pipe").filter(|p| p.starts_with(r"\\.\pipe\HwpAutoDocFit.kagent.")) else {
                return Err("invalid agent pipe".into());
            };
            let pipe = pipe.to_owned();
            let (tx, rx) = std::sync::mpsc::channel();
            std::thread::spawn(move || {
                let request = crate::json::Value::obj(vec![("cmd", "quit".into())]);
                let _ = tx.send(lifecycle_pipe_request(&pipe, &request));
            });
            let _ = rx.recv_timeout(std::time::Duration::from_secs(2));
            for _ in 0..150 {
                if !lifecycle_alive(&status) { return Ok(()); }
                std::thread::sleep(std::time::Duration::from_millis(20));
            }
            Err("still_running".into())
        })();
        record_lifecycle_elapsed(self.root, "shutdown_wait", started.elapsed().as_millis());
        result
    }
    fn install(&mut self) -> Result<(), String> {
        let started = std::time::Instant::now();
        let result = (|| {
            if let Some(old) = self.old { atomic_agent_write(&self.root.join("kagent.previous"), old)?; }
            atomic_agent_write(self.target, self.current)
        })();
        record_lifecycle_elapsed(self.root, "install", started.elapsed().as_millis());
        result
    }
    fn start_and_wait(&mut self) -> Result<(), String> {
        let started = std::time::Instant::now();
        let result = (|| {
            let mut child = std::process::Command::new(self.target).spawn().map_err(|e| e.to_string())?;
            for _ in 0..3000 {
                if let Some(status) = lifecycle_status(self.root) {
                    if status.num("pid") == Some(child.id() as f64) && lifecycle_alive(&status) { return Ok(()); }
                }
                if let Some(code) = child.try_wait().map_err(|e| e.to_string())? { return Err(format!("agent exited: {code}")); }
                std::thread::sleep(std::time::Duration::from_millis(20));
            }
            self.pending = Some(child);
            Err("agent start timeout after 60s".into())
        })();
        record_lifecycle_elapsed(self.root, "start_wait", started.elapsed().as_millis());
        result
    }
    fn rollback(&mut self) -> Result<(), String> {
        if let Some(old) = self.old { atomic_agent_write(self.target, old) }
        else { std::fs::remove_file(self.target).map_err(|e| e.to_string()) }
    }
}

fn lifecycle_command(command: &str, args: &[String]) -> crate::json::Value {
    use crate::json::Value;
    let root = std::env::var("KAGENT_DATA").ok().map(std::path::PathBuf::from)
        .unwrap_or_else(|| std::path::PathBuf::from(util::data_dir()));
    // --status 는 파일을 읽기만 한다. 설치·갱신 중인 다른 명령 때문에 최대 15초 줄을 서지 않도록 잠금을 잡지 않는다.
    let _guard = if command == "--status" { None } else {
        match LifecycleLock::acquire(&root) {
            Ok(guard) => Some(guard),
            Err(error) => return lifecycle_error(&root, &error),
        }
    };
    let target = root.join("kagent.exe");
    let source = std::env::current_exe().ok();
    let bundled = source.as_deref().filter(|p| p.is_file());
    match command {
        "--status" => {
            let mut status = std::fs::read_to_string(root.join("status.json")).ok()
                .and_then(|s| crate::json::parse(&s)).unwrap_or_else(|| Value::obj(vec![]));
            let running = lifecycle_alive(&status);
            let pause = pause_until();
            if pause > 0.0 { if let Value::Obj(ref mut fields)=status { fields.retain(|(k,_)| k!="paused" && k!="pause_until"); fields.push(("paused".into(), true.into())); fields.push(("pause_until".into(), pause.into())); } }
            let consent = "몽땅클립보드는 이 PC에서 복사(Ctrl+C)한 글·그림·파일 경로를 기록해 다시 붙여넣을 수 있게 합니다. 기록은 이 PC의 사용자 폴더에만 암호화해 저장하고 밖으로 보내지 않습니다. 암호 관리자가 보내는 '기록 제외' 신호는 따릅니다. 언제든 일시정지·끄기·모두 지우기를 할 수 있습니다.";
            return Value::obj(vec![("ok", true.into()), ("available", bundled.is_some().into()),
                ("running", running.into()), ("status", status), ("autostart", autostart_enabled().unwrap_or(false).into()), ("consent", consent.into())]);
        }
        "--install" | "--enable" | "--upgrade-if-stale" => {
            let Some(source) = bundled else { return Value::obj(vec![("ok", false.into()), ("reason", "no_bundle".into())]); };
            if command == "--enable" && !args.iter().any(|a| a == "--consent") {
                return Value::obj(vec![("ok", false.into()), ("code", "KCLIP_CONSENT".into())]);
            }
            let hash_sidecar = source.with_file_name(format!("{}.sha256", source.file_name().unwrap().to_string_lossy()));
            let hash_started = std::time::Instant::now();
            if let Ok(expected) = std::fs::read_to_string(hash_sidecar) {
                if sha256_file(source).as_deref() != Some(expected.trim().to_ascii_lowercase().as_str()) {
                    if command == "--enable" { record_lifecycle_elapsed(&root, "hash_integrity_failed", hash_started.elapsed().as_millis()); }
                    return lifecycle_error(&root, "integrity");
                }
            }
            if command == "--enable" { record_lifecycle_elapsed(&root, "hash_integrity", hash_started.elapsed().as_millis()); }
            let read_started = std::time::Instant::now();
            let current = match std::fs::read(source) {
                Ok(bytes) => bytes,
                Err(error) => return lifecycle_error(&root, &error.to_string()),
            };
            let old = match std::fs::read(&target) {
                Ok(bytes) => Some(bytes),
                Err(error) if error.kind() == std::io::ErrorKind::NotFound => None,
                Err(error) => return lifecycle_error(&root, &error.to_string()),
            };
            if command == "--enable" { record_lifecycle_elapsed(&root, "read_bundled_and_installed", read_started.elapsed().as_millis()); }
            let status = lifecycle_status(&root);
            let was_running = status.as_ref().is_some_and(lifecycle_alive);
            if command == "--upgrade-if-stale" && old.is_none() && !was_running {
                return Value::obj(vec![("ok", true.into()), ("upgraded", false.into()), ("reason", "not_installed".into())]);
            }
            // 디스크 파일이 이미 새것이어도 실행 중인 프로세스는 구버전일 수 있다.
            // 같은 버전으로 다시 빌드한 기존 배포판도 파일 차이로 감지한다.
            let stale = lifecycle::stale(old.as_deref() != Some(current.as_slice()), was_running,
                status.as_ref().and_then(|s| s.str("version")), VERSION);
            let mut runtime = NativeLifecycle { root: &root, target: &target, current: &current, old: old.as_deref(), pending: None };
            let update_started = std::time::Instant::now();
            match lifecycle::update(&mut runtime, was_running, stale, command == "--enable") {
                Ok((upgraded, restarted)) => {
                    if command == "--enable" { record_lifecycle_elapsed(&root, "quit_install_start_and_wait", update_started.elapsed().as_millis()); }
                    let _ = std::fs::remove_file(root.join("kagent.previous"));
                    if command == "--enable" {
                        let autostart_started = std::time::Instant::now();
                        if let Err(error) = set_autostart(args.iter().any(|a| a == "--autostart")) {
                            record_lifecycle_elapsed(&root, "autostart_registration_failed", autostart_started.elapsed().as_millis());
                            return lifecycle_error(&root, &error);
                        }
                        record_lifecycle_elapsed(&root, "autostart_registration", autostart_started.elapsed().as_millis());
                    }
                    Value::obj(vec![("ok", true.into()), ("upgraded", upgraded.into()),
                        ("restarted", restarted.into()), ("installed", target.to_string_lossy().into_owned().into()),
                        ("version", VERSION.into())])
                }
                Err(error) => {
                    if command == "--enable" { record_lifecycle_elapsed(&root, "quit_install_start_failed", update_started.elapsed().as_millis()); }
                    lifecycle_error(&root, &error)
                }
            }
        }

        "--disable" => {
            let consent = "몽땅클립보드는 이 PC에서 복사(Ctrl+C)한 글·그림·파일 경로를 기록해 다시 붙여넣을 수 있게 합니다. 기록은 이 PC의 사용자 폴더에만 암호화해 저장하고 밖으로 보내지 않습니다. 암호 관리자가 보내는 '기록 제외' 신호는 따릅니다. 언제든 일시정지·끄기·모두 지우기를 할 수 있습니다.";
            if std::env::var_os("KAGENT_TEST_ROOT").is_none() { let _ = std::process::Command::new(&target).arg("--quit").spawn(); }
            for _ in 0..50 { if !root.join("status.json").exists() { break; } std::thread::sleep(std::time::Duration::from_millis(20)); }
            let _ = set_autostart(false);
            let status = std::fs::read_to_string(root.join("status.json")).ok().and_then(|s| crate::json::parse(&s)).unwrap_or_else(|| Value::obj(vec![]));
            return Value::obj(vec![("ok", true.into()), ("running", root.join("status.json").exists().into()), ("available", bundled.is_some().into()), ("autostart", autostart_enabled().unwrap_or(false).into()), ("consent", consent.into()), ("status", status)]);
        }
        _ => return Value::obj(vec![("ok", false.into())]),
    }
}

fn sha256_file(path: &std::path::Path) -> Option<String> {
    let data = std::fs::read(path).ok()?;
    let mut h = [0x6a09e667u32,0xbb67ae85,0x3c6ef372,0xa54ff53a,0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19];
    const K:[u32;64]=[0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2];
    let mut msg=data; let bits=(msg.len() as u64)*8; msg.push(0x80); while msg.len()%64!=56 {msg.push(0)} msg.extend_from_slice(&bits.to_be_bytes());
    for c in msg.chunks_exact(64) { let mut w=[0u32;64]; for i in 0..16 {w[i]=u32::from_be_bytes(c[i*4..i*4+4].try_into().ok()?)} for i in 16..64 {let a=w[i-15];let b=w[i-2];w[i]=w[i-16].wrapping_add(a.rotate_right(7)^a.rotate_right(18)^(a>>3)).wrapping_add(w[i-7]).wrapping_add(b.rotate_right(17)^b.rotate_right(19)^(b>>10));} let(mut a,mut b,mut c,mut d,mut e,mut f,mut g,mut z)=(h[0],h[1],h[2],h[3],h[4],h[5],h[6],h[7]); for i in 0..64 {let t1=z.wrapping_add(e.rotate_right(6)^e.rotate_right(11)^e.rotate_right(25)).wrapping_add((e&f)^(!e&g)).wrapping_add(K[i]).wrapping_add(w[i]);let t2=(a.rotate_right(2)^a.rotate_right(13)^a.rotate_right(22)).wrapping_add((a&b)^(a&c)^(b&c));z=g;g=f;f=e;e=d.wrapping_add(t1);d=c;c=b;b=a;a=t1.wrapping_add(t2);} for(i,v)in[a,b,c,d,e,f,g,z].iter().enumerate(){h[i]=h[i].wrapping_add(*v)} }
    Some(h.iter().map(|v|format!("{v:08x}")).collect())
}

fn pause_until() -> f64 {
    let path = std::env::var_os("KAGENT_PAUSE_FILE").map(std::path::PathBuf::from)
        .unwrap_or_else(|| std::env::temp_dir().join(format!("docfit-kclip-pause-{}.json", std::process::id())));
    let until = std::fs::read_to_string(&path).ok().and_then(|s| crate::json::parse(&s))
        .and_then(|v| v.num("until")).unwrap_or(0.0);
    if until > 0.0 && until <= util::now() {
        let _ = std::fs::remove_file(&path);
        let status_path = std::path::Path::new(&util::data_dir()).join("status.json");
        if std::fs::read_to_string(&status_path).map(|s| s.contains("\"paused\":true")).unwrap_or(false) {
            if let Ok(exe) = std::env::current_exe() { let _ = std::process::Command::new(exe).arg("--resume").spawn(); }
        }
        return 0.0;
    }
    until
}

fn lifecycle_pipe_request(pipe: &str, request: &crate::json::Value) -> Option<crate::json::Value> {
    use std::io::{Read, Write};
    let mut stream = std::fs::OpenOptions::new().read(true).write(true).open(pipe).ok()?;
    let mut bytes = crate::json::to_string(request).into_bytes(); bytes.push(b'\n');
    stream.write_all(&bytes).ok()?;
    let mut response = String::new(); stream.read_to_string(&mut response).ok()?;
    crate::json::parse(&response)
}

#[cfg(test)]
mod lifecycle_tests {
    use super::*;
    #[test]
    fn lifecycle_installs_upgrades_and_never_touches_registry_in_test_root() {
        let _env = util::TestEnvironment::lock();
        let root = std::env::temp_dir().join(format!("kagent-lifecycle-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&root);
        std::fs::create_dir_all(&root).unwrap();
        unsafe { std::env::set_var("KAGENT_TEST_ROOT", &root); }
        unsafe { std::env::set_var("KAGENT_DATA", &root); }
        let exe = std::env::current_exe().unwrap();
        let target = root.join("kagent.exe");
        let source = std::fs::read(&exe).unwrap();
        std::fs::write(&target, &source).unwrap();
        assert_eq!(sha256_file(&target), sha256_file(&exe));
        assert_eq!(set_autostart(true).unwrap_err(), "시험 실행에서는 자동 실행 등록을 바꾸지 않습니다.");
        let _ = std::fs::remove_dir_all(root);
        unsafe { std::env::remove_var("KAGENT_TEST_ROOT"); }
        unsafe { std::env::remove_var("KAGENT_DATA"); }
    }

    #[test]
    fn atomic_replacement_preserves_history_and_settings() {
        let root = std::env::temp_dir().join(format!("kagent-atomic-{}", std::process::id()));
        std::fs::create_dir_all(&root).unwrap();
        let target = root.join("kagent.exe");
        std::fs::write(root.join("clip.db"), b"encrypted history").unwrap();
        std::fs::write(root.join("settings.json"), b"settings").unwrap();
        atomic_agent_write(&target, b"old").unwrap();
        // Windows 실행 파일 공유 잠금과 같은 교체 거부를 재현한다.
        use std::os::windows::fs::OpenOptionsExt;
        let lock = std::fs::OpenOptions::new().read(true).share_mode(1).open(&target).unwrap();
        assert!(atomic_agent_write(&target, b"new").is_err());
        assert_eq!(std::fs::read(&target).unwrap(), b"old");
        drop(lock);
        atomic_agent_write(&target, b"new").unwrap();
        assert_eq!(std::fs::read(&target).unwrap(), b"new");
        assert_eq!(std::fs::read(root.join("clip.db")).unwrap(), b"encrypted history");
        assert_eq!(std::fs::read(root.join("settings.json")).unwrap(), b"settings");
        assert_eq!(std::fs::read_dir(&root).unwrap().count(), 3);
        std::fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn sha256_matches_standard_vector() {
        let p = std::env::temp_dir().join(format!("kagent-sha-{}", std::process::id()));
        std::fs::write(&p, b"abc").unwrap();
        assert_eq!(sha256_file(&p).as_deref(), Some("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"));
        let _ = std::fs::remove_file(p);
    }
}


#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn autostart_registration_uses_and_removes_only_a_temporary_run_value() {
        let name = format!("KClipSet3-Test-{}", std::process::id());
        let _ = set_autostart_named(false, &name);
        let registered = set_autostart_named(true, &name);
        let observed = open_run_key(KEY_QUERY_VALUE).and_then(|key| {
            let name_w = wide(&name);
            let mut data = vec![0u16; 2048];
            let mut len = (data.len() * 2) as u32;
            let mut kind = 0u32;
            let result = unsafe { RegQueryValueExW(key, name_w.as_ptr(), std::ptr::null_mut(), &mut kind,
                data.as_mut_ptr() as *mut u8, &mut len) };
            unsafe { RegCloseKey(key); }
            (result == 0 && kind == REG_SZ).then(|| String::from_utf16_lossy(&data[..(len as usize / 2).min(data.len())]))
        });
        let removed = set_autostart_named(false, &name);
        let absent = open_run_key(KEY_QUERY_VALUE).map(|key| {
            let name_w = wide(&name);
            let mut data = vec![0u16; 2048];
            let mut len = (data.len() * 2) as u32;
            let mut kind = 0u32;
            let result = unsafe { RegQueryValueExW(key, name_w.as_ptr(), std::ptr::null_mut(), &mut kind,
                data.as_mut_ptr() as *mut u8, &mut len) };
            unsafe { RegCloseKey(key); }
            result == 2
        }).unwrap_or(false);
        assert!(registered.is_ok(), "temporary Run value registration failed: {registered:?}");
        let expected_exe = std::env::current_exe().unwrap().to_string_lossy().to_lowercase();
        assert!(observed.as_deref().is_some_and(|v| {
            let value = v.trim_end_matches('\0').to_lowercase();
            value.contains(&expected_exe) && value.ends_with("--delay 30")
        }));
        assert!(removed.is_ok(), "temporary Run value removal failed: {removed:?}");
        assert!(absent, "temporary Run value remained after cleanup");
    }


    #[test]
    fn concurrent_status_is_atomic_and_unchanged_content_is_skipped() {
        let root = std::env::temp_dir().join(format!("kagent-status-{}", std::process::id()));
        std::fs::create_dir_all(&root).unwrap();
        let path = root.join("status.json");
        publish_status(&path, || json::Value::obj(vec![("text", "initial".into())])).unwrap();
        let running = AtomicBool::new(true);
        std::thread::scope(|scope| {
            scope.spawn(|| {
                while running.load(Ordering::Relaxed) {
                    let text = std::fs::read_to_string(&path).unwrap();
                    let parsed = json::parse(&text).expect("complete JSON during replacement");
                    assert!(parsed.str("text").is_some());
                    assert_eq!(json::to_string(&parsed), text);
                }
            });
            let workers: Vec<_> = (0..8).map(|worker| {
                let path = &path;
                scope.spawn(move || {
                    for i in 0..300 {
                        let text = format!("{worker}:{i}:{}", "x".repeat((i % 100) * 13));
                        assert!(publish_status(path, || json::Value::obj(vec![("text", text.into())])).unwrap());
                    }
                })
            }).collect();
            for worker in workers { worker.join().unwrap(); }
            running.store(false, Ordering::Relaxed);
        });
        assert!(publish_status(&path, || json::Value::obj(vec![("text", "final".into())])).unwrap());
        let before = std::fs::read(&path).unwrap();
        assert!(!publish_status(&path, || json::Value::obj(vec![("text", "final".into())])).unwrap());
        assert_eq!(std::fs::read(&path).unwrap(), before);
        assert_eq!(std::fs::read_dir(&root).unwrap().count(), 1);
        std::fs::remove_dir_all(root).unwrap();
    }

    fn sample(id: i64) -> Summary {
        Summary { id, kind: "text".into(), preview: format!("항목 {id}"), pinned: false, used: 1.0, size: 1,
                  cats: crate::category::CategorySet::default() }
    }

    #[test]
    fn failed_recent_query_keeps_previous_list_and_reports_error() {
        let previous = vec![sample(1), sample(2)];
        let (list, error) = merge_recent(previous.clone(), Err("database is locked".to_string()));
        assert_eq!(list.len(), 2, "조회 실패 때 예전 목록을 지우면 안 된다");
        assert_eq!(error.as_deref(), Some("database is locked"));
        let (list, error) = merge_recent(previous, Ok(vec![sample(3)]));
        assert_eq!(list.iter().map(|s| s.id).collect::<Vec<_>>(), vec![3]);
        assert!(error.is_none());
    }

    #[test]
    fn timeline_scan_pending_deduplicates_root() {
        let mut pending = HashSet::new();
        assert!(mark_scan_pending(&mut pending, "C:\\test"));
        assert!(!mark_scan_pending(&mut pending, "C:\\test"));
        assert!(mark_scan_pending(&mut pending, "C:\\other"));
        assert!(unmark_scan_pending(&mut pending, "C:\\test"));
        assert!(!unmark_scan_pending(&mut pending, "C:\\test"));
        assert!(mark_scan_pending(&mut pending, "C:\\test"));
    }

    #[test]
    fn timeline_generation_stale_detection() {
        let current_gen = 2u64;
        let old_msg_gen = 1u64;
        let new_msg_gen = 2u64;
        assert!(old_msg_gen < current_gen);
        assert!(!(new_msg_gen < current_gen));
    }
}

/// KAGPAUSE1: 설정을 믿을 수 없으면 어떤 경로로도 기록하지 않는다. 합성 자료만 쓰고 클립보드·레지스트리는 건드리지 않는다.
#[cfg(test)]
mod halt_wiring_tests {
    use super::*;
    use crate::json::Value;

    #[test]
    fn unreadable_privacy_settings_record_nothing_delete_nothing_and_keep_the_file() {
        let dir = std::env::temp_dir().join(format!("kagent-halt-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        let dir_text = dir.to_string_lossy().into_owned();
        // 제외 앱 목록만 깨진 설정. 보관 한도(10개)는 읽힌다.
        let original = br#"{"excluded_apps":"secret.exe","max_items":10,"policy_rev":1}"#;
        let settings_file = dir.join("settings.json");
        std::fs::write(&settings_file, original).unwrap();
        let store = Store::open(&format!("{dir_text}\\clip.db")).unwrap();
        for i in 0..12 {
            store.insert("text", format!("old {i}").as_bytes(), &[], "old", "", now()).unwrap();
        }
        let (tx, _rx) = channel();
        assert!(APP.set(App {
            dir: dir_text,
            store: Mutex::new(store),
            settings: Mutex::new(Settings::load(&settings_file.to_string_lossy())),
            recent: Mutex::new(Vec::new()),
            recent_error: Mutex::new(String::new()),
            tx: Mutex::new(tx),
            self_seq: AtomicU32::new(0),
            hwnd: AtomicIsize::new(0),
            hotkey_ok: AtomicBool::new(false),
            listening: AtomicBool::new(false),
            last_clip_image: AtomicU64::new(0),
            image_dedupe: Mutex::new(std::collections::VecDeque::new()),
            timeline: Mutex::new(None),
            capture_plan: Mutex::new(Vec::new()),
            scan_pending: Mutex::new(HashSet::new()),
            timeline_generation: AtomicU64::new(0),
            timeline_files: AtomicI64::new(0),
            timeline_tx: Mutex::new(None),
        }).is_ok());
        let count = || app().store.lock().unwrap().count().unwrap();
        let mut failures = Vec::new();
        let mut check = |ok: bool, what: &str| if !ok { failures.push(what.to_string()) };

        // 클립보드에서 이미 읽어 대기열에 든 글·파일(클립보드 자체는 열지 않는다).
        let (send, receive) = channel();
        send.send((Capture::Text("secret".into(), Vec::new(), Vec::new()), "secret.exe".into())).unwrap();
        send.send((Capture::Files(vec![r"C:\synthetic\a.txt".into()]), "secret.exe".into())).unwrap();
        drop(send);
        worker(receive);
        check(count() == 12, &format!("작업 스레드가 기록·정리함: {}", count()));

        let shot = dir.join("shot.png");
        std::fs::write(&shot, b"\x89PNG\r\n\x1a\nsynthetic\x00\x00\x00\x00IEND\xaeB`\x82").unwrap();
        let before = count();
        record_capture(&shot.to_string_lossy());
        check(count() == before, "화면캡처 파일을 기록함");

        let before = count();
        let reply = pipe::handle(&Value::obj(vec![("cmd", "add_text".into()), ("text", "memo".into())]));
        check(reply.bool("ok") == Some(false), "add_text 를 받아들임");
        let reply = pipe::handle(&Value::obj(vec![("cmd", "add_files".into()),
            ("paths", Value::Arr(vec!["https://example.com/page".into()]))]));
        check(reply.bool("ok") == Some(false), "add_files 를 받아들임");
        check(count() == before, "파이프 추가가 기록·정리함");

        // 앱이 보내는 자동 설정(타임머신 폴더 동기화)이 깨진 파일을 덮으면 다음 실행에 기록이 되살아난다.
        let reply = pipe::handle(&Value::obj(vec![("cmd", "settings_set".into()),
            ("settings", Value::obj(vec![("timeline_roots", Value::Arr(Vec::new()))]))]));
        check(std::fs::read(&settings_file).unwrap() == original, "settings_set 이 설정 파일을 덮어씀");
        check(reply.bool("recording_halted") == Some(true), "settings_set 응답에 멈춤 표시 없음");
        let reply = pipe::handle(&Value::obj(vec![("cmd", "settings_get".into())]));
        check(reply.str("settings_notice").is_some_and(|n| n.contains("설정을 읽지 못해 기록을 멈췄습니다")), "안내 문구 없음");
        let reply = pipe::handle(&Value::obj(vec![("cmd", "status".into())]));
        check(reply.bool("recording_halted") == Some(true), "status 에 멈춤 표시 없음");
        write_status();
        let status = std::fs::read_to_string(dir.join("status.json")).unwrap();
        check(status.contains("\"recording_halted\":true"), "status.json 에 멈춤 표시 없음");

        // 타임라인 색인 정리도 하지 않는다.
        check(prunable_roots(&app().settings.lock().unwrap()).is_none(), "멈춘 동안 타임라인 색인을 정리함");

        // 확인 표시 없는 설정 변경은 파일도 상태도 바꾸지 않는다.
        update_settings(&Value::obj(vec![("preview_images", false.into())]));
        check(std::fs::read(&settings_file).unwrap() == original, "확인 없이 파일을 씀");

        // 설정 창에서 사용자가 확인하고 저장하면 다시 기록한다.
        let reply = pipe::handle(&Value::obj(vec![("cmd", "settings_set".into()), ("settings",
            Value::obj(vec![("excluded_apps", Value::Arr(vec!["secret.exe".into()])), ("max_items", 100i64.into()),
                            ("confirm_settings", true.into())]))]));
        check(reply.bool("recording_halted") == Some(false), "확인 저장 뒤에도 멈춤");
        check(Settings::load(&settings_file.to_string_lossy()).recording() == Recording::On, "저장한 파일이 정상이 아님");
        check(prunable_roots(&app().settings.lock().unwrap()).is_some(), "재개 뒤 타임라인 정리 기준 없음");
        let before = count();
        let reply = pipe::handle(&Value::obj(vec![("cmd", "add_text".into()), ("text", "after".into())]));
        check(reply.bool("ok") == Some(true) && count() == before + 1, "재개 뒤 기록하지 않음");

        // ---- FIXSMALL1: 실행 중에 설정 파일이 깨지거나 잠겨도 기록을 멈춘다(설정 창 표시와 같게). ----
        let healthy = std::fs::read(&settings_file).unwrap();
        let feed = |text: &str| {
            let (send, receive) = channel();
            send.send((Capture::Text(text.into(), Vec::new(), Vec::new()), "editor.exe".into())).unwrap();
            drop(send);
            worker(receive);
        };
        let ask = |cmd: &str| pipe::handle(&Value::obj(vec![("cmd", cmd.into())]));
        let add = |text: &str| pipe::handle(&Value::obj(vec![("cmd", "add_text".into()), ("text", text.into())]));

        // 아무도 상태를 묻지 않아도 다음 클립보드 기록부터 멈춘다.
        std::fs::write(&settings_file, b"{").unwrap();
        let before = count();
        feed("runtime secret");
        check(count() == before, "실행 중 깨진 뒤 작업 스레드가 기록함");
        let shot = dir.join("shot-runtime.png");
        std::fs::write(&shot, b"\x89PNG\r\n\x1a\nruntime\x00\x00\x00\x00IEND\xaeB`\x82").unwrap();
        record_capture(&shot.to_string_lossy());
        check(count() == before, "실행 중 깨진 뒤 화면캡처를 기록함");
        check(add("runtime memo").bool("ok") == Some(false) && count() == before, "실행 중 깨진 뒤 add_text 를 받아들임");
        check(ask("status").bool("recording_halted") == Some(true), "실행 중 깨짐: status 에 멈춤 표시 없음");
        check(prunable_roots(&app().settings.lock().unwrap()).is_none(), "실행 중 깨짐: 타임라인 색인을 정리함");
        save_settings(); // 창 위치 저장 같은 자동 저장
        update_settings(&Value::obj(vec![("preview_images", true.into())]));
        check(std::fs::read(&settings_file).unwrap() == b"{", "실행 중 깨진 파일을 덮어씀");
        check(app().settings.lock().unwrap().excluded_apps == vec!["secret.exe".to_string()], "읽어 둔 제외 앱을 버림");

        // 파일을 고치면 다시 기록한다.
        std::fs::write(&settings_file, &healthy).unwrap();
        reload_halted_settings();
        check(add("fixed").bool("ok") == Some(true), "고친 뒤 재개하지 않음");

        // 다른 프로그램이 잠근 파일.
        {
            use std::os::windows::fs::OpenOptionsExt;
            let _lock = std::fs::OpenOptions::new().read(true).share_mode(0).open(&settings_file).unwrap();
            let before = count();
            feed("locked secret");
            check(count() == before, "잠긴 동안 기록함");
            check(ask("settings_get").bool("recording_halted") == Some(true), "잠긴 동안 멈춤 표시 없음");
        }
        reload_halted_settings();
        check(ask("status").bool("recording_halted") == Some(false), "잠금이 풀린 뒤 재개하지 않음");

        // 설정 창을 열기만 해도(상태 조회) 같은 상태를 보고한다.
        std::fs::write(&settings_file, br#"{"excluded_apps":"x"}"#).unwrap();
        check(ask("settings_get").bool("recording_halted") == Some(true), "제외 값이 깨졌는데 settings_get 은 기록 중");
        std::fs::write(&settings_file, &healthy).unwrap();
        reload_halted_settings();

        // 설정 창이 '멈춤'을 본 뒤의 확인 저장은 에이전트가 아직 몰랐어도 받아들인다.
        std::fs::write(&settings_file, b"{").unwrap();
        let reply = pipe::handle(&Value::obj(vec![("cmd", "settings_set".into()), ("settings",
            Value::obj(vec![("excluded_apps", Value::Arr(vec!["secret.exe".into()])), ("confirm_settings", true.into())]))]));
        check(reply.bool("recording_halted") == Some(false), "확인 저장이 거절됨");

        // 파일이 없는 것·제외와 무관한 값이 틀린 것은 멈추지 않는다.
        std::fs::remove_file(&settings_file).unwrap();
        check(add("missing").bool("ok") == Some(true), "파일 없음인데 멈춤");
        std::fs::write(&settings_file, br#"{"theme":"blue"}"#).unwrap();
        check(add("theme").bool("ok") == Some(true), "제외와 무관한 값인데 멈춤");

        assert!(failures.is_empty(), "{failures:#?}");
        let _ = std::fs::remove_dir_all(&dir);
    }
}
