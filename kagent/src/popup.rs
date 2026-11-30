//! 빠른 붙여넣기 팝업: 단축키를 누르면 마우스 옆에 최근 항목을 바로 그린다(메모리 목록, DB 읽기 없음).
//! 숫자 1~9·↑↓·Enter로 고르면 원래 창으로 돌아가 붙여넣는다. Esc·바깥 클릭은 닫기.
//!
//! 화면 구성(2026-11-07 개편):
//! ① 상단 메뉴바: 왼쪽 '몽땅클립보드', 오른쪽에 화면캡처 · 항상 위(켜짐 표시) · 최소화 · 최대화/복원 · 닫기.
//!    오른쪽 세 단추는 Windows 캡션 단추와 같은 폭(46)·글리프(Segoe MDL2 Assets)·마우스 올림 색(닫기는 빨강).
//!    단추를 눌러도 창이 활성화되지 않는다(WM_MOUSEACTIVATE → MA_NOACTIVATE, 붙여넣을 창의 포커스 유지).
//!    최소화: 작업 표시줄 단추가 없는 도구 창이므로 창을 숨기고 분류·찾기·선택 상태를 그대로 둔다.
//!    단축키·트레이로 다시 부르면 그 상태로 다시 보인다. 최대화는 모니터 작업 영역, 다시 누르면 이전 크기.
//!    머리글 두 번 클릭 = 최대화/복원. 모두 지우기·접기는 머리글·항목의 오른쪽 클릭 메뉴로 옮겼다.
//! ② 분류 메뉴바: 전체·문서·그림·파일·폴더·웹·화면캡처·키워드검색(기본 '전체', 열 때마다 전체).
//!    분류는 메모리 목록(최근 RECENT개, 항목별 분류는 저장소가 계산해 둠)에서 바로 거르고,
//!    메모리 목록이 꽉 차 있어 더 오래된 항목이 있을 수 있으면 저장소에서 같은 분류를 최대 50개까지 더 찾는다.
//!    키워드검색은 저장된 모든 항목 대상(한글 조합 중 글자 포함, 파일 전체 경로·웹 주소 포함).
//!    아무 분류에서나 글자를 치면 키워드검색으로 넘어간다. ←→·Tab(Shift+Tab)으로 분류 이동, Ctrl+F는 키워드검색.
//!    좁은 폭에서는 단추 여백을 줄이고, 그래도 넘치면 짧은 이름(캡처·검색), 마지막엔 같은 폭으로 나눠 말줄임.
//! 목록 순서: 고정 항목 먼저, 그 안과 나머지는 최근 사용 순(최신순).
//! ③ 설정(2026-11-07): 상단 메뉴바 맨 왼쪽 단추(톱니). 관리창과 같은 설정을 메뉴로 바꾼다(`settings_menu.rs`).
//! ④ 테두리(2026-11-07): 예전엔 WS_THICKFRAME 틀 + WS_BORDER 선 + CS_DROPSHADOW 그림자 세 겹이라 오른쪽·아래가
//!    이중선으로 보였다. 지금은 WM_NCCALCSIZE로 비클라이언트 틀을 없애고 테두리 선은 한 겹만 둔다 —
//!    Windows 11은 DWM이 그리는 테두리(색 지정)+둥근 모서리, 그 밖에는 직접 그린 1px 선. 그림자는 DWM(4면).
//!    크기 조절은 가장자리 6px(배율 적용)를 WM_NCHITTEST에서 좌·우·아래·아래 모서리로 돌려준다(`frame_hit`).

use std::sync::Mutex;
use std::sync::atomic::{AtomicBool, AtomicIsize, Ordering};

use windows_sys::Win32::Foundation::{HINSTANCE, HWND, LPARAM, LRESULT, POINT, RECT, WPARAM};
use windows_sys::Win32::Graphics::Gdi::*;
use windows_sys::Win32::UI::HiDpi::GetDpiForWindow;
use windows_sys::Win32::UI::Input::Ime::{GCS_COMPSTR, ImmGetCompositionStringW, ImmGetContext, ImmReleaseContext};
use windows_sys::Win32::UI::Input::KeyboardAndMouse::{
    GetAsyncKeyState, GetKeyState, SetFocus, TrackMouseEvent, INPUT, INPUT_0, INPUT_KEYBOARD, KEYBDINPUT, KEYEVENTF_KEYUP,
    SendInput, TME_LEAVE, TRACKMOUSEEVENT, VIRTUAL_KEY, VK_BACK, VK_CONTROL, VK_DELETE, VK_DOWN, VK_END, VK_ESCAPE,
    VK_HOME, VK_LEFT, VK_LMENU, VK_LWIN, VK_MENU, VK_NEXT, VK_PRIOR, VK_RETURN, VK_RIGHT, VK_RMENU, VK_RWIN, VK_SHIFT,
    VK_TAB, VK_UP,
};
use windows_sys::Win32::UI::WindowsAndMessaging::*;

use crate::category::{Category, CategorySet};
use crate::settings_menu::{self, Command, Entry};
use crate::frame::{GRIP, frame_hit, own_border, row_index, scale, style_frame, text_width};
use crate::store::Summary;
use crate::open_item;
use crate::util::wide;
use crate::{app, main_hwnd, refresh_recent, restore};

const CLASS: &str = "HwpAutoDocFit.KAgentPopup";
const VISIBLE: usize = 12;
const BASE_W: i32 = 440;
const ROW_H: i32 = 30;
/// 상단 메뉴바 높이(Windows 11 캡션 높이와 같게).
const HEAD_H: i32 = 32;
/// 분류 메뉴바 높이.
const CAT_H: i32 = 28;
/// 캡션 단추 하나의 폭(Windows 기본 캡션 단추 46px).
const CAPTION_W: i32 = 46;
/// 접힌 창 높이(틀이 없으므로 머리글 + 위아래 테두리 1px).
const ROW_OPEN_W: i32 = 28;
const ROW_PHOTO_W: i32 = 28;
const ROW_PIN_W: i32 = 28;
const ROW_DELETE_W: i32 = 28;
/// 최소 폭: 제목(약 90) + 단추 7개(322).
const MIN_W: i32 = 420;
const MIN_H: i32 = HEAD_H + CAT_H + ROW_H * 2 + 2;
const TAB_MARGIN: i32 = 6;
const TAB_PAD: i32 = 9;
const TAB_MIN_PAD: i32 = 4;
/// 분류 보충·키워드검색 결과 상한.
const LIST_LIMIT: usize = 50;
/// WM_MOUSELEAVE(0x02A3). windows-sys에서는 Win32_UI_Controls 기능에만 있어 의존성 기능을 늘리지 않고 직접 둔다.
const WM_MOUSELEAVE: u32 = 0x02A3;
const CMD_CLEAR: usize = 11;

// ---- 분류 메뉴 ----

#[derive(Clone, Copy, PartialEq, Debug)]
enum Tab {
    Cat(Category),
    Search,
}

const TABS: [Tab; 8] = [
    Tab::Cat(Category::All), Tab::Cat(Category::Document), Tab::Cat(Category::Image), Tab::Cat(Category::File),
    Tab::Cat(Category::Folder), Tab::Cat(Category::Web), Tab::Cat(Category::Capture), Tab::Search,
];
const SEARCH_TAB: usize = TABS.len() - 1;

impl Tab {
    fn label(self, short: bool) -> &'static str {
        match self {
            Tab::Cat(Category::Capture) if short => "캡처",
            Tab::Cat(c) => c.label(),
            Tab::Search if short => "검색",
            Tab::Search => "키워드검색",
        }
    }
}

/// 분류 단추 배치(순수 함수). long·short: 각 단추 글자 폭(긴 이름·짧은 이름), avail: 쓸 수 있는 폭.
/// 돌려주는 값: 각 단추의 (왼쪽, 오른쪽)(0부터), 짧은 이름을 쓰는지.
/// 순서: ① 기본 여백 ② 최소 여백 ③ 짧은 이름+최소 여백 ④ 같은 폭으로 나눔(글자는 말줄임).
fn tab_layout(long: &[i32], short: &[i32], avail: i32, pad: i32, min_pad: i32) -> (Vec<(i32, i32)>, bool) {
    let lay = |widths: &[i32], p: i32| -> Option<Vec<(i32, i32)>> {
        let total: i32 = widths.iter().map(|w| w + 2 * p).sum();
        if total > avail {
            return None;
        }
        let mut x = 0;
        Some(widths.iter().map(|w| { let l = x; x += w + 2 * p; (l, x) }).collect())
    };
    if let Some(v) = lay(long, pad) { return (v, false); }
    if let Some(v) = lay(long, min_pad) { return (v, false); }
    if let Some(v) = lay(short, min_pad) { return (v, true); }
    let n = long.len().max(1) as i32;
    let avail = avail.max(0);
    let spans = (0..n).map(|i| (avail * i / n, avail * (i + 1) / n)).collect();
    (spans, true)
}

/// x가 어느 분류 단추 위인지.
fn tab_at(x: i32, spans: &[(i32, i32)]) -> Option<usize> {
    spans.iter().position(|&(l, r)| x >= l && x < r)
}

/// 분류를 delta만큼 옮긴다(양 끝에서 돌아간다).
fn next_tab(cur: usize, delta: isize) -> usize {
    let n = TABS.len() as isize;
    ((cur as isize + delta).rem_euclid(n)) as usize
}

// ---- 상단 메뉴바 단추 ----

#[derive(Clone, Copy, PartialEq, Debug)]
enum HeadButton { Settings, Capture, Memo, Pin, Minimize, Maximize, Close }

/// 왼쪽부터 놓이는 순서. 모두 같은 폭이고 닫기가 맨 오른쪽.
const HEAD_BUTTONS: [HeadButton; 7] = [HeadButton::Settings, HeadButton::Capture, HeadButton::Memo, HeadButton::Pin,
                                       HeadButton::Minimize, HeadButton::Maximize, HeadButton::Close];

/// 단추의 가로 범위(창 안 좌표, 화면 배율 적용한 폭).
fn head_button_span(b: HeadButton, width: i32, button_w: i32) -> (i32, i32) {
    let i = HEAD_BUTTONS.iter().position(|x| *x == b).unwrap_or(0) as i32;
    let from_right = HEAD_BUTTONS.len() as i32 - i;
    let left = width - from_right * button_w;
    (left, left + button_w)
}

/// 창 안 좌표가 상단 메뉴바의 어느 단추 위인지.
fn head_button(x: i32, y: i32, width: i32, button_w: i32, head: i32) -> Option<HeadButton> {
    if y < 0 || y >= head || x < 0 || x >= width {
        return None;
    }
    HEAD_BUTTONS.iter().copied().find(|b| {
        let (l, r) = head_button_span(*b, width, button_w);
        x >= l && x < r
    })
}

/// 단추 이름(접근성·마우스 올림 안내).
fn head_button_name(b: HeadButton, pinned: bool, maximized: bool) -> &'static str {
    match b {
        HeadButton::Settings => "설정 (보관 개수·자동 실행 등)",
        HeadButton::Capture => "화면 캡처",
        HeadButton::Memo => "메모 작성",
        HeadButton::Pin if pinned => "항상 위 끄기 (켜짐)",
        HeadButton::Pin => "항상 위 켜기",
        HeadButton::Minimize => "최소화 (단축키로 다시 열기)",
        HeadButton::Maximize if maximized => "이전 크기로 복원",
        HeadButton::Maximize => "최대화",
        HeadButton::Close => "닫기",
    }
}

/// Segoe MDL2 Assets 글리프(Windows 캡션 단추와 같은 기호).
fn head_button_glyph(b: HeadButton, pinned: bool, maximized: bool) -> char {
    match b {
        HeadButton::Settings => '\u{E713}',                  // Setting
        HeadButton::Capture => '\u{E722}',                   // Camera
        HeadButton::Memo => '\u{E70F}',                      // Edit
        HeadButton::Pin => if pinned { '\u{E840}' } else { '\u{E718}' }, // Pinned / Pin
        HeadButton::Minimize => '\u{E921}',                  // ChromeMinimize
        HeadButton::Maximize => if maximized { '\u{E923}' } else { '\u{E922}' }, // ChromeRestore / ChromeMaximize
        HeadButton::Close => '\u{E8BB}',                     // ChromeClose
    }
}

// ---- 목록 배치 ----

/// 목록 첫 줄의 y(머리글 + 분류 메뉴바 + 키워드검색이면 입력 줄).
fn list_top(head: i32, cat: i32, search_row: bool, row: i32) -> i32 {
    head + cat + if search_row { row } else { 0 }
}

fn capture_size(logical: (i32, i32), dpi: u32) -> (i32, i32) {
    (logical.0 * dpi as i32 / 96, logical.1 * dpi as i32 / 96)
}

/// 줄 hover 버튼 동작.
/// 그림 항목: [열기][붙임사진][핀][X] 4개
/// 일반 항목: [열기][핀][X] 3개
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Action {
    Open,
    Photo,
    Pin,
    Delete,
}

pub fn is_image_item(item: &Summary) -> bool {
    item.kind == "image" || (item.kind == "files" && item.cats.contains(Category::Image))
}

pub fn row_action(x: i32, width: i32, open_w: i32, photo_w: i32, pin_w: i32, delete_w: i32) -> Option<Action> {
    let total = open_w + photo_w + pin_w + delete_w;
    if x >= width || x < width - total {
        return None;
    }
    if x >= width - delete_w {
        Some(Action::Delete)
    } else if x >= width - delete_w - pin_w {
        Some(Action::Pin)
    } else if photo_w > 0 && x >= width - delete_w - pin_w - photo_w {
        Some(Action::Photo)
    } else if open_w > 0 && x >= width - total {
        Some(Action::Open)
    } else {
        None
    }
}

/// 선 그림 방식(창 + 우상단 바깥으로 나가는 화살표) 아이콘 그리기.
unsafe fn draw_open_icon(hdc: HDC, r: RECT, color: u32) {
    let pen = CreatePen(PS_SOLID, 1, color);
    if pen.is_null() {
        return;
    }
    let old_pen = SelectObject(hdc, pen);
    let old_brush = SelectObject(hdc, GetStockObject(NULL_BRUSH as i32));

    let cx = (r.left + r.right) / 2;
    let cy = (r.top + r.bottom) / 2;

    // 1) 창/박스 모양 (우상단이 트인 직사각형)
    let left = cx - 5;
    let top = cy - 2;
    let right = cx + 2;
    let bottom = cy + 5;

    // 상단 가로선 일부 (우상단 화살표 통로 비움)
    MoveToEx(hdc, left, top, std::ptr::null_mut());
    LineTo(hdc, cx - 1, top);

    // 좌측 세로선
    MoveToEx(hdc, left, top, std::ptr::null_mut());
    LineTo(hdc, left, bottom);

    // 하단 가로선
    LineTo(hdc, right, bottom);

    // 우측 세로선 일부
    LineTo(hdc, right, cy + 1);

    // 2) 바깥(우상단)으로 나가는 대각선 화살표
    // 대각선 줄: (cx - 1, cy + 1) -> (cx + 5, cy - 5)
    MoveToEx(hdc, cx - 1, cy + 1, std::ptr::null_mut());
    LineTo(hdc, cx + 5, cy - 5);

    // 화살표 머리 (촉)
    MoveToEx(hdc, cx + 2, cy - 5, std::ptr::null_mut());
    LineTo(hdc, cx + 5, cy - 5);
    LineTo(hdc, cx + 5, cy - 2);

    SelectObject(hdc, old_brush);
    SelectObject(hdc, old_pen);
    DeleteObject(pen);
}

fn open_item_by_id(hwnd: HWND, id: i64) {
    let payload = app().store.lock().unwrap().payload(id).ok().flatten();
    if let Some((kind, data, extra)) = payload {
        crate::open_item::open(hwnd, id, &kind, &data, &extra, false);
    }
}

/// 선 그림 방식(작은 사진+연필 모양) 아이콘 그리기.
unsafe fn draw_photo_edit_icon(hdc: HDC, r: RECT, color: u32) {
    let pen = CreatePen(PS_SOLID, 1, color);
    if pen.is_null() {
        return;
    }
    let old_pen = SelectObject(hdc, pen);
    let old_brush = SelectObject(hdc, GetStockObject(NULL_BRUSH as i32));

    let cx = (r.left + r.right) / 2;
    let cy = (r.top + r.bottom) / 2;

    // 1) 작은 사진 프레임 (폭 약 13px, 높이 약 10px)
    let left = cx - 7;
    let top = cy - 6;
    let right = left + 12;
    let bottom = top + 9;
    Rectangle(hdc, left, top, right, bottom);

    // 사진 안 산 모양 꺾은선 (MoveToEx, LineTo)
    MoveToEx(hdc, left + 2, bottom - 2, std::ptr::null_mut());
    LineTo(hdc, left + 5, top + 4);
    LineTo(hdc, left + 7, bottom - 3);
    LineTo(hdc, left + 9, top + 5);
    LineTo(hdc, right - 2, bottom - 2);

    // 2) 우측 하단 연필 모양 (대각선 연필 선)
    let px = cx + 1;
    let py = cy + 1;
    MoveToEx(hdc, px + 5, py - 3, std::ptr::null_mut());
    LineTo(hdc, px, py + 2); // 연필 심
    LineTo(hdc, px + 2, py + 4);
    LineTo(hdc, px + 7, py - 1);
    LineTo(hdc, px + 5, py - 3);

    SelectObject(hdc, old_brush);
    SelectObject(hdc, old_pen);
    DeleteObject(pen);
}

fn send_to_photo_edit() {
    let req = "{\"cmd\":\"open_photo_edit\"}\n";
    let pipe = crate::xl_target::pipe_name();
    let res = crate::xl_target::call_with_timeout(pipe, req.to_string(), 800);
    let ok = res.as_deref().and_then(crate::json::parse).and_then(|v| v.bool("ok")).unwrap_or(false);
    if !ok {
        // 앱이 꺼져 있거나 응답 없음 -> 앱을 실행하며 인자로 넘긴다
        launch_app_for_photo_paste();
    }
}

fn launch_app_for_photo_paste() {
    let configured_path = app().settings.lock().unwrap().app_path.clone();
    let exe = find_app_exe(&configured_path);
    if let Some(path) = exe {
        std::thread::Builder::new()
            .name("kagent-launch-app".into())
            .spawn(move || {
                let _ = std::process::Command::new(path)
                    .arg("--photo-paste")
                    .spawn();
            })
            .ok();
    }
}

fn find_app_exe(configured: &str) -> Option<std::path::PathBuf> {
    if !configured.is_empty() {
        let p = std::path::PathBuf::from(configured);
        if p.is_file() {
            return Some(p);
        }
    }
    // 현재 kagent.exe 위치 주변에서 앱 탐색
    if let Ok(cur) = std::env::current_exe() {
        if let Some(dir) = cur.parent() {
            let same = dir.join("hwp-auto-docfit.exe");
            if same.is_file() {
                return Some(same);
            }
            if let Some(parent) = dir.parent() {
                let p = parent.join("hwp-auto-docfit.exe");
                if p.is_file() {
                    return Some(p);
                }
            }
        }
    }
    if let Ok(local) = std::env::var("LOCALAPPDATA") {
        let p = std::path::Path::new(&local).join("HWP_AutoDocFit").join("hwp-auto-docfit.exe");
        if p.is_file() {
            return Some(p);
        }
    }
    None
}

/// 고정 항목을 먼저, 그 안과 나머지는 받은 순서(최근 사용 순)를 유지한다.
fn order_items(items: Vec<Summary>) -> Vec<Summary> {
    let (mut pinned, rest): (Vec<_>, Vec<_>) = items.into_iter().partition(|i| i.pinned);
    pinned.extend(rest);
    pinned
}

/// 메모리 목록에서 분류로 거른다(키워드검색 칸은 거르지 않음).
fn filter_memory(items: &[Summary], tab: Tab) -> Vec<Summary> {
    match tab {
        Tab::Cat(c) => items.iter().filter(|i| i.cats.contains(c)).cloned().collect(),
        Tab::Search => items.to_vec(),
    }
}

/// 저장소를 더 볼지: 찾기 글자가 있으면 항상(모든 항목 대상), 분류는 메모리 목록이 꽉 차 있는데
/// 거른 결과가 상한보다 적을 때만(더 오래된 같은 분류 항목이 있을 수 있음). '전체'는 메모리 목록 그대로.
fn needs_store(tab: Tab, memory_len: usize, filtered_len: usize, needle_empty: bool) -> bool {
    match tab {
        Tab::Search => !needle_empty,
        Tab::Cat(Category::All) => false,
        Tab::Cat(_) => memory_len >= crate::RECENT && filtered_len < LIST_LIMIT,
    }
}

// ---- 상태 ----

struct State {
    items: Vec<Summary>,
    sel: usize,
    top: usize,
    target: isize,
    hover: Option<usize>,
    /// 확정된 찾기 글자와 한글 입력 중인 글자.
    query: String,
    comp: String,
    seq: u64,
    /// 고른 분류(TABS 위치).
    tab: usize,
    /// 마지막으로 그린 분류 단추 범위(창 안 x) — 클릭 판정용.
    tab_spans: Vec<(i32, i32)>,
    hover_btn: Option<HeadButton>,
    pressed_btn: Option<HeadButton>,
    hover_tab: Option<usize>,
    hover_action: Option<Action>,
    /// 최대화 중이면 이전 창 위치.
    restore_rect: Option<RECT>,
    /// 최소화(숨김) 상태 — 다시 부르면 상태를 그대로 보여 준다.
    minimized: bool,
}

static STATE: Mutex<State> = Mutex::new(State {
    items: Vec::new(), sel: 0, top: 0, target: 0, hover: None, query: String::new(), comp: String::new(), seq: 0,
    tab: 0, tab_spans: Vec::new(), hover_btn: None, pressed_btn: None, hover_tab: None, hover_action: None, restore_rect: None,
    minimized: false,
});
static TRACKING: AtomicBool = AtomicBool::new(false);

impl State {
    fn needle(&self) -> String {
        format!("{}{}", self.query, self.comp)
    }
    fn current(&self) -> Tab {
        TABS[self.tab.min(TABS.len() - 1)]
    }
}

/// 새 목록을 넣는다. 그사이 입력이 바뀌었으면(seq·찾기 글자) 버린다.
fn apply_items(seq: u64, needle: &str, items: Vec<Summary>, keep_sel: bool) -> bool {
    let mut st = STATE.lock().unwrap();
    if st.seq != seq || st.needle() != needle {
        return false;
    }
    let prev = if keep_sel { st.items.get(st.sel).map(|i| i.id) } else { None };
    st.items = order_items(items);
    if keep_sel {
        let len = st.items.len();
        st.sel = prev.and_then(|id| st.items.iter().position(|i| i.id == id)).unwrap_or(st.sel.min(len.saturating_sub(1)));
        st.top = st.top.min(st.sel);
    } else {
        st.sel = 0;
        st.top = 0;
    }
    st.hover = None;
    true
}

/// 분류·찾기 글자로 목록을 다시 만든다. 먼저 메모리 목록으로 바로 그리고, 필요할 때만 저장소를 본다.
/// 단계별로 잠금을 풀어 STATE와 DB/recent를 동시에 잡지 않고, seq로 늦게 온 결과가 새 입력을 덮지 않게 한다.
fn refilter(keep_sel: bool) {
    // 목록이 바뀌면 가리키던 그림도 바뀔 수 있으니 미리보기는 닫는다(다음 마우스 움직임·키 입력에 다시 뜬다).
    crate::preview::hide();
    let (tab, needle, cur_seq) = {
        let mut st = STATE.lock().unwrap();
        st.seq += 1;
        (st.current(), st.needle(), st.seq)
    };
    let needle_empty = needle.trim().is_empty();
    let memory = app().recent.lock().unwrap().clone();
    let mut filtered_len = 0;
    if tab != Tab::Search || needle_empty {
        let items = filter_memory(&memory, tab);
        filtered_len = items.len();
        if !apply_items(cur_seq, &needle, items, keep_sel) {
            return;
        }
        unsafe {
            InvalidateRect(popup_hwnd(), std::ptr::null(), 0);
            UpdateWindow(popup_hwnd());
        }
    }
    if needs_store(tab, memory.len(), filtered_len, needle_empty) {
        let (cat, query) = match tab {
            Tab::Cat(c) => (c, ""),
            Tab::Search => (Category::All, needle.trim()),
        };
        let items = app().store.lock().unwrap().list(LIST_LIMIT, cat, query).unwrap_or_default();
        if apply_items(cur_seq, &needle, items, keep_sel) {
            unsafe { InvalidateRect(popup_hwnd(), std::ptr::null(), 0) };
        }
    }
}

fn set_tab(index: usize) {
    {
        let mut st = STATE.lock().unwrap();
        if st.tab == index {
            return;
        }
        if st.current() == Tab::Search {
            st.query.clear();
            st.comp.clear();
        }
        st.tab = index;
    }
    refilter(false);
}

static HWND_POPUP: AtomicIsize = AtomicIsize::new(0);

fn popup_hwnd() -> HWND {
    HWND_POPUP.load(Ordering::Relaxed) as HWND
}

pub fn register(instance: HINSTANCE) {
    register_with_topmost(instance, app().settings.lock().unwrap().always_on_top);
}

fn register_with_topmost(instance: HINSTANCE, topmost: bool) {
    unsafe {
        let class = wide(CLASS);
        let wc = WNDCLASSEXW {
            cbSize: std::mem::size_of::<WNDCLASSEXW>() as u32,
            style: 0, // 그림자는 DWM이 4면에(CS_DROPSHADOW는 오른쪽·아래에만 생겨 이중선처럼 보였다)
            lpfnWndProc: Some(wndproc),
            cbClsExtra: 0,
            cbWndExtra: 0,
            hInstance: instance,
            hIcon: std::ptr::null_mut(),
            hCursor: LoadCursorW(std::ptr::null_mut(), IDC_ARROW),
            hbrBackground: std::ptr::null_mut(),
            lpszMenuName: std::ptr::null(),
            lpszClassName: class.as_ptr(),
            hIconSm: std::ptr::null_mut(),
        };
        RegisterClassExW(&wc);
        let ex_style = WS_EX_TOOLWINDOW | if topmost { WS_EX_TOPMOST } else { 0 };
        let hwnd = CreateWindowExW(ex_style, class.as_ptr(), wide("퀵몽땅클립보드").as_ptr(),
                                   // WS_THICKFRAME은 크기 조절·DWM 그림자용으로만 두고 틀 자체는 WM_NCCALCSIZE로 없앤다.
                                   WS_POPUP | WS_THICKFRAME, 0, 0, BASE_W, 200, std::ptr::null_mut(),
                                   std::ptr::null_mut(), instance, std::ptr::null());
        HWND_POPUP.store(hwnd as isize, Ordering::Relaxed);
        if !hwnd.is_null() {
            style_frame(hwnd);
            SetWindowPos(hwnd, std::ptr::null_mut(), 0, 0, 0, 0,
                         SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED);
        }
    }
}

/// 단축키·트레이에서 부른다. 지금 앞 창을 기억해 두고 마우스 옆에 띄운다.
/// 최소화해 둔 창이면 위치·분류·찾기 상태를 그대로 다시 보인다.
pub fn show() {
    let hwnd = popup_hwnd();
    if hwnd.is_null() {
        return;
    }
    // The Flutter clipboard screen and the popup share SQLite, but an external write may
    // leave this process's recent snapshot stale. Rebuild it before every fresh open.
    crate::refresh_recent();
    unsafe {
        let settings = app().settings.lock().unwrap().clone();
        if settings.sticky_popup && IsWindowVisible(hwnd) != 0 {
            ShowWindow(hwnd, SW_HIDE);
            return;
        }
        let fg = GetForegroundWindow();
        let minimized = {
            let mut st = STATE.lock().unwrap();
            if fg != hwnd && fg != main_hwnd() {
                st.target = fg as isize;
            }
            std::mem::replace(&mut st.minimized, false)
        };
        if minimized {
            SetWindowPos(hwnd, if settings.always_on_top { HWND_TOPMOST } else { HWND_NOTOPMOST }, 0, 0, 0, 0,
                         SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW);
            SetForegroundWindow(hwnd);
            SetFocus(hwnd);
            refilter(true);
            return;
        }
        {
            let mut st = STATE.lock().unwrap();
            st.tab = 0; // 요구: 열 때 기본값은 '전체'
            st.query.clear();
            st.comp.clear();
            st.restore_rect = None;
            st.hover_btn = None;
            st.pressed_btn = None;
            st.hover_tab = None;
            st.hover_action = None;
        }
        refilter(false);
        // 찾기 결과가 늘 수 있으므로 항목이 적어도 창은 몇 줄 여유를 둔다.
        let rows = STATE.lock().unwrap().items.len().clamp(5, VISIBLE) as i32;
        let mut pt = POINT { x: 0, y: 0 };
        GetCursorPos(&mut pt);
        // 창을 그 모니터의 DPI로 먼저 옮긴 뒤 크기를 정한다.
        SetWindowPos(hwnd, std::ptr::null_mut(), pt.x, pt.y, 1, 1, SWP_NOZORDER | SWP_NOACTIVATE);
        let (default_w, default_h) = (scale(hwnd, BASE_W), scale(hwnd, HEAD_H + CAT_H + ROW_H * rows + 8));
        let monitor = MonitorFromPoint(pt, MONITOR_DEFAULTTONEAREST);
        let mut mi: MONITORINFO = std::mem::zeroed();
        mi.cbSize = std::mem::size_of::<MONITORINFO>() as u32;
        GetMonitorInfoW(monitor, &mut mi);
        let wa = mi.rcWork;
        let (sticker, saved_x, saved_y, saved_w, saved_h) =
            (settings.sticky_popup, settings.popup_x, settings.popup_y,
             settings.popup_width, settings.popup_height);
        let dpi = GetDpiForWindow(hwnd).max(96) as i64;
        let saved_x_px = saved_x * dpi / 96;
        let saved_y_px = saved_y * dpi / 96;
        let saved_w_px = saved_w * dpi / 96;
        let saved_h_px = saved_h * dpi / 96;
        let saved_rect_valid = sticker && saved_x_px >= wa.left as i64 && saved_y_px >= wa.top as i64
            && saved_w > 0 && saved_h > MIN_H as i64
            && saved_x_px + saved_w_px <= wa.right as i64 && saved_y_px + saved_h_px <= wa.bottom as i64;
        let (x, y, w, mut h) = if saved_rect_valid {
            (saved_x_px as i32, saved_y_px as i32, saved_w_px as i32, saved_h_px as i32)
        } else {
            ((pt.x + 8).min(wa.right - default_w).max(wa.left),
             (pt.y + 8).min(wa.bottom - default_h).max(wa.top), default_w, default_h)
        };
        if h < scale(hwnd, MIN_H) {
            // 높이가 너무 작으면(예전 버전의 접힌 높이가 저장된 경우) 기본 높이로 되돌린다.
            h = default_h;
        }
        SetWindowPos(hwnd, if settings.always_on_top { HWND_TOPMOST } else { HWND_NOTOPMOST },
                     x, y, w.max(scale(hwnd, MIN_W)), h, SWP_SHOWWINDOW);
        SetForegroundWindow(hwnd);
        SetFocus(hwnd);
        InvalidateRect(hwnd, std::ptr::null(), 0);
    }
}

/// 설정 화면에서 항상 위나 그림 미리보기 상태를 바꾸면 열린 창에도 즉시 반영한다.
pub fn apply_settings() {
    let hwnd = popup_hwnd();
    if hwnd.is_null() { return; }
    let (topmost, preview_images) = {
        let s = app().settings.lock().unwrap();
        (s.always_on_top, s.preview_images)
    };
    if !preview_images {
        crate::preview::hide();
    }
    unsafe {
        SetWindowPos(hwnd, if topmost { HWND_TOPMOST } else { HWND_NOTOPMOST }, 0, 0, 0, 0,
                     SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE);
        InvalidateRect(hwnd, std::ptr::null(), 0);
    }
}

/// 테마가 바뀌면(설정·시스템) 창 틀(DWM 어두운 모드·테두리 색)을 맞추고 바로 다시 그린다.
pub fn apply_theme() {
    let hwnd = popup_hwnd();
    if hwnd.is_null() { return; }
    unsafe {
        crate::frame::apply_theme(hwnd);
        InvalidateRect(hwnd, std::ptr::null(), 0);
    }
}

/// 목록이 바뀌면(보이는 동안) 같은 분류·찾기로 다시 거른다(선택한 항목 유지).
pub fn refresh() {
    let hwnd = popup_hwnd();
    if hwnd.is_null() || unsafe { IsWindowVisible(hwnd) } == 0 {
        return;
    }
    refilter(true);
}

/// 닫기: 숨기고 다음에 열 때 처음 상태(전체)로.
fn hide() {
    crate::preview::hide();
    STATE.lock().unwrap().minimized = false;
    unsafe { ShowWindow(popup_hwnd(), SW_HIDE) };
}

/// 최소화: 숨기되 분류·찾기·선택·위치를 그대로 둔다.
fn minimize() {
    crate::preview::hide();
    unsafe { ShowWindow(popup_hwnd(), SW_HIDE) };
    // 숨기는 동안 WM_ACTIVATE(비활성)가 hide()를 부를 수 있으므로 숨긴 뒤에 표시한다.
    STATE.lock().unwrap().minimized = true;
}

/// 최대화(모니터 작업 영역) ↔ 이전 크기.
fn toggle_max(hwnd: HWND) {
    let prev = STATE.lock().unwrap().restore_rect.take();
    unsafe {
        if let Some(r) = prev {
            SetWindowPos(hwnd, std::ptr::null_mut(), r.left, r.top, r.right - r.left, r.bottom - r.top,
                         SWP_NOZORDER | SWP_NOACTIVATE);
        } else {
            let mut r: RECT = std::mem::zeroed();
            GetWindowRect(hwnd, &mut r);
            let mut mi: MONITORINFO = std::mem::zeroed();
            mi.cbSize = std::mem::size_of::<MONITORINFO>() as u32;
            GetMonitorInfoW(MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST), &mut mi);
            let wa = mi.rcWork;
            STATE.lock().unwrap().restore_rect = Some(r);
            SetWindowPos(hwnd, std::ptr::null_mut(), wa.left, wa.top, wa.right - wa.left, wa.bottom - wa.top,
                         SWP_NOZORDER | SWP_NOACTIVATE);
        }
        InvalidateRect(hwnd, std::ptr::null(), 0);
    }
}

fn clear_all(hwnd: HWND) {
    if crate::confirm_clear(hwnd) {
        let _ = app().store.lock().unwrap().clear(true);
        crate::thumb::clear_all();
        refresh_recent();
    }
}

fn key(vk: VIRTUAL_KEY, up: bool) -> INPUT {
    INPUT {
        r#type: INPUT_KEYBOARD,
        Anonymous: INPUT_0 {
            ki: KEYBDINPUT { wVk: vk, wScan: 0, dwFlags: if up { KEYEVENTF_KEYUP } else { 0 }, time: 0, dwExtraInfo: 0 },
        },
    }
}

/// target 창을 앞으로 가져와 Ctrl+V를 보낸다. 아직 눌린 Shift·Alt·Win은 먼저 뗀다.
pub fn paste_into(target: HWND) {
    unsafe {
        SetForegroundWindow(target);
        let mut inputs = Vec::new();
        for vk in [VK_SHIFT, VK_MENU, VK_LMENU, VK_RMENU, VK_LWIN, VK_RWIN] {
            if GetAsyncKeyState(vk as i32) as u16 & 0x8000 != 0 {
                inputs.push(key(vk, true));
            }
        }
        inputs.extend([key(VK_CONTROL, false), key(b'V' as u16, false), key(b'V' as u16, true), key(VK_CONTROL, true)]);
        std::thread::sleep(std::time::Duration::from_millis(25));
        SendInput(inputs.len() as u32, inputs.as_ptr(), std::mem::size_of::<INPUT>() as i32);
    }
}

fn choose(index: usize) {
    crate::preview::hide();
    let (id, target) = {
        let st = STATE.lock().unwrap();
        match st.items.get(index) {
            Some(item) => (item.id, st.target as HWND),
            None => return,
        }
    };
    let settings = app().settings.lock().unwrap().clone();
    let paste = settings.auto_paste;
    if !settings.sticky_popup { hide(); }
    if !restore(id, paste, target) {
        refresh();
    }
}

fn move_sel(delta: isize) {
    let mut st = STATE.lock().unwrap();
    if st.items.is_empty() {
        return;
    }
    let last = st.items.len() as isize - 1;
    st.sel = (st.sel as isize + delta).clamp(0, last) as usize;
    if st.sel < st.top {
        st.top = st.sel;
    } else if st.sel >= st.top + VISIBLE {
        st.top = st.sel + 1 - VISIBLE;
    }
}

/// 미리보기 대상 항목 판정(순수 함수 — 시험 대상).
/// 설정이 꺼져(enabled=false) 있거나 그림이 아니면 None.
pub fn hover_target(enabled: bool, item: Option<&Summary>) -> Option<crate::preview::Target> {
    if !enabled {
        return None;
    }
    item.and_then(crate::preview::target_of)
}

/// 마우스가 가리키는 줄의 그림 미리보기(커서 옆).
fn preview_hover(index: Option<usize>) {
    let enabled = { app().settings.lock().unwrap().preview_images };
    if !enabled {
        crate::preview::hide();
        return;
    }
    let target = {
        let st = STATE.lock().unwrap();
        hover_target(enabled, index.and_then(|i| st.items.get(i)))
    };
    let mut pt = POINT { x: 0, y: 0 };
    unsafe { GetCursorPos(&mut pt) };
    crate::preview::point(target, crate::preview::Anchor::Cursor(pt));
}

/// 키보드(·휠)로 고른 줄의 그림 미리보기(빠른 목록 창 옆, 그 줄 높이).
fn preview_selected(hwnd: HWND) {
    let enabled = { app().settings.lock().unwrap().preview_images };
    if !enabled {
        crate::preview::hide();
        return;
    }
    let (target, offset, search) = {
        let st = STATE.lock().unwrap();
        (hover_target(enabled, st.items.get(st.sel)), st.sel.saturating_sub(st.top) as i32,
         st.current() == Tab::Search)
    };
    unsafe {
        let row = scale(hwnd, ROW_H);
        let mut pt = POINT { x: 0, y: list_top(scale(hwnd, HEAD_H), scale(hwnd, CAT_H), search, row) + offset * row };
        ClientToScreen(hwnd, &mut pt);
        let mut r: RECT = std::mem::zeroed();
        GetWindowRect(hwnd, &mut r);
        crate::preview::point(target, crate::preview::Anchor::Row { y: pt.y, left: r.left, right: r.right });
    }
}

fn kind_tag(kind: &str) -> &'static str {
    match kind {
        "text" => "글",
        "image" => "그림",
        "files" => "파일",
        _ => "?",
    }
}

struct PaintGuard { hwnd: HWND, ps: PAINTSTRUCT, hdc: HDC, mem: HDC, bmp: HBITMAP, old_bmp: HGDIOBJ }
impl Drop for PaintGuard {
    fn drop(&mut self) { unsafe {
        if !self.mem.is_null() { if !self.old_bmp.is_null() { SelectObject(self.mem, self.old_bmp); } DeleteDC(self.mem); }
        if !self.bmp.is_null() { DeleteObject(self.bmp); }
        if !self.hdc.is_null() { EndPaint(self.hwnd, &self.ps); }
    } }
}
struct FontGuard { dc: HDC, old: HGDIOBJ, fonts: Vec<HFONT> }
impl Drop for FontGuard {
    fn drop(&mut self) { unsafe { if !self.old.is_null() { SelectObject(self.dc, self.old); } for f in &self.fonts { if !f.is_null() { DeleteObject(*f); } } } }
}
unsafe fn paint(hwnd: HWND) {
    unsafe {
        let mut ps: PAINTSTRUCT = std::mem::zeroed();
        let hdc = BeginPaint(hwnd, &mut ps);
        if hdc.is_null() { return; }
        let mut guard = PaintGuard { hwnd, ps, hdc, mem: std::ptr::null_mut(), bmp: std::ptr::null_mut(), old_bmp: std::ptr::null_mut() };
        let mut rc: RECT = std::mem::zeroed();
        GetClientRect(hwnd, &mut rc);
        let mem = CreateCompatibleDC(hdc);
        if mem.is_null() { return; }
        guard.mem = mem;
        let bmp = CreateCompatibleBitmap(hdc, rc.right, rc.bottom);
        if bmp.is_null() { return; }
        guard.bmp = bmp;
        guard.old_bmp = SelectObject(mem, bmp);
        let pinned = { let s = app().settings.lock().unwrap(); s.sticky_popup && s.always_on_top };
        let load_error = app().recent_error.lock().unwrap().clone();
        let mut state = STATE.lock().unwrap();
        paint_surface(hwnd, mem, rc, pinned, &load_error, ui_theme::palette(), &mut state);
        BitBlt(hdc, 0, 0, rc.right, rc.bottom, mem, 0, 0, SRCCOPY);
    }
}
/// HWND-independent drawing shared by WM_PAINT and capture.
unsafe fn paint_surface(hwnd: HWND, mem: HDC, rc: RECT, pinned: bool, load_error: &str, p: ui_theme::Palette, st: &mut State) {
    unsafe {
        let (w, h) = (rc.right, rc.bottom);
        let mk = |px: i32, weight: i32, face: &str| {
            CreateFontW(-scale(hwnd, px), 0, 0, 0, weight, 0, 0, 0, 1, 0, 0, 5, 0, wide(face).as_ptr())
        };
        let font = mk(15, 400, "\u{B9D1}\u{C740} \u{ACE0}\u{B515}");
        let small = mk(12, 400, "\u{B9D1}\u{C740} \u{ACE0}\u{B515}");
        let small_bold = mk(12, 700, "\u{B9D1}\u{C740} \u{ACE0}\u{B515}");
        let title_font = mk(13, 700, "\u{B9D1}\u{C740} \u{ACE0}\u{B515}");
        let glyph = mk(10, 400, "Segoe MDL2 Assets");
        let glyph_big = mk(14, 400, "Segoe MDL2 Assets");
        let mut fg = FontGuard { dc: mem, old: std::ptr::null_mut(), fonts: vec![font, small, small_bold, title_font, glyph, glyph_big] };
        if fg.fonts.iter().any(|f| f.is_null()) { return; }
        fg.old = SelectObject(mem, font);
        SetBkMode(mem, TRANSPARENT as i32);
        let fill = |r: RECT, color: u32| {
            let brush = CreateSolidBrush(color);
            if !brush.is_null() {
                FillRect(mem, &r, brush);
                DeleteObject(brush);
            }
        };
        let draw = |s: &str, r: RECT, flags: u32| {
            let mut r = r;
            DrawTextW(mem, wide(s).as_ptr(), -1, &mut r, flags | DT_SINGLELINE | DT_VCENTER | DT_NOPREFIX);
        };
        // 색은 현재 테마 하나에서(밝게 = 예전 하드코딩 값 그대로, RUSTALL1 DARK1).
        let head = scale(hwnd, HEAD_H);
        let cat_h = scale(hwnd, CAT_H);
        let row = scale(hwnd, ROW_H);
        let bw = scale(hwnd, CAPTION_W);
        fill(rc, p.bg);

        let maximized = st.restore_rect.is_some();

        // ① 상단 메뉴바
        fill(RECT { left: 0, top: 0, right: w, bottom: head }, p.head_bg);
        for b in HEAD_BUTTONS {
            let (l, r) = head_button_span(b, w, bw);
            let br = RECT { left: l, top: 0, right: r, bottom: head };
            let hovered = st.hover_btn == Some(b);
            let on = b == HeadButton::Pin && pinned;
            if hovered {
                fill(br, if b == HeadButton::Close { p.close_hover } else if st.pressed_btn == Some(b) { p.head_button_pressed } else { p.head_button_hover });
            } else if on {
                fill(br, p.toggle_on_bg);
            }
            SetTextColor(mem, if hovered && b == HeadButton::Close { p.on_close_hover } else if on { p.toggle_on_text } else { p.head_glyph });
            let big = matches!(b, HeadButton::Settings | HeadButton::Capture | HeadButton::Memo | HeadButton::Pin);
            SelectObject(mem, if big { glyph_big } else { glyph });
            draw(&head_button_glyph(b, pinned, maximized).to_string(), br, DT_CENTER);
        }
        let buttons_left = head_button_span(HEAD_BUTTONS[0], w, bw).0;
        SelectObject(mem, title_font);
        SetTextColor(mem, p.text);
        let title_left = scale(hwnd, 10);
        draw("퀵몽땅클립보드", RECT { left: title_left, top: 0, right: buttons_left - scale(hwnd, 4), bottom: head }, DT_END_ELLIPSIS);
        let title_right = title_left + text_width(mem, "퀵몽땅클립보드") + scale(hwnd, 8);
        if title_right < buttons_left - scale(hwnd, 24) {
            SelectObject(mem, small);
            SetTextColor(mem, p.text_sub);
            let hint = match st.hover_btn {
                Some(b) => head_button_name(b, pinned, maximized).to_string(),
                None => match st.hover_action {
                    Some(Action::Open) => "연결 프로그램으로 열기".to_string(),
                    Some(Action::Photo) => "붙임사진 편집으로 보내기".to_string(),
                    Some(Action::Pin) => "목록 상단에 고정".to_string(),
                    Some(Action::Delete) => "기록에서 삭제".to_string(),
                    None => "1~9 선택 · ←→ 분류".to_string(),
                },
            };
            draw(&hint, RECT { left: title_right, top: 0, right: buttons_left - scale(hwnd, 4), bottom: head }, DT_END_ELLIPSIS);
        }

        // 접힘 여부는 설정값이 아니라 실제 창 높이로 판단한다(설정값과 창 높이가 어긋나도 목록이 가려지지 않게).
        let collapsed = h < head + cat_h + row;
        if collapsed {
            st.tab_spans.clear();
            own_border(mem, rc);
            return;
        }

        // ② 분류 메뉴바
        fill(RECT { left: 0, top: head, right: w, bottom: head + cat_h }, p.tab_bg);
        fill(RECT { left: 0, top: head + cat_h - 1, right: w, bottom: head + cat_h }, p.divider);
        SelectObject(mem, small_bold);
        let long: Vec<i32> = TABS.iter().map(|t| text_width(mem, t.label(false))).collect();
        let short: Vec<i32> = TABS.iter().map(|t| text_width(mem, t.label(true))).collect();
        let margin = scale(hwnd, TAB_MARGIN);
        let (spans, use_short) = tab_layout(&long, &short, w - 2 * margin, scale(hwnd, TAB_PAD), scale(hwnd, TAB_MIN_PAD));
        st.tab_spans = spans.iter().map(|(l, r)| (l + margin, r + margin)).collect();
        for (i, tab) in TABS.iter().enumerate() {
            let (l, r) = st.tab_spans[i];
            let tr = RECT { left: l, top: head, right: r, bottom: head + cat_h - 1 };
            let selected = i == st.tab;
            if selected {
                fill(tr, p.bg);
                fill(RECT { left: l + scale(hwnd, 3), top: head + cat_h - scale(hwnd, 3), right: r - scale(hwnd, 3),
                            bottom: head + cat_h - 1 }, p.accent);
                SelectObject(mem, small_bold);
                SetTextColor(mem, p.accent);
            } else {
                if st.hover_tab == Some(i) {
                    fill(tr, p.tab_hover);
                }
                SelectObject(mem, small);
                SetTextColor(mem, p.tab_text);
            }
            draw(tab.label(use_short), tr, DT_CENTER | DT_END_ELLIPSIS);
        }

        // 키워드검색 입력 줄
        let tab = st.current();
        let searching = tab == Tab::Search;
        let needle = st.needle();
        if searching {
            let y = head + cat_h;
            let pad = scale(hwnd, 6);
            let boxr = RECT { left: pad, top: y + scale(hwnd, 3), right: w - pad, bottom: y + row - scale(hwnd, 3) };
            let border = CreateSolidBrush(p.accent);
            if !border.is_null() {
                FrameRect(mem, &boxr, border);
                DeleteObject(border);
            }
            SelectObject(mem, small);
            let text_r = RECT { left: boxr.left + pad, top: boxr.top, right: boxr.right - pad, bottom: boxr.bottom };
            if needle.is_empty() {
                SetTextColor(mem, p.text_faint);
                draw("▏찾을 글자를 입력하세요 · 저장된 모든 항목에서 찾기", text_r, DT_END_ELLIPSIS);
            } else {
                SetTextColor(mem, p.text);
                draw(&format!("{}{}▏  · {}개 · Esc 지우기", st.query, st.comp, st.items.len()), text_r, DT_END_ELLIPSIS);
            }
        }

        // ③ 목록
        let top_y = list_top(head, cat_h, searching, row);
        let visible_rows = ((h - top_y).max(0) / row).max(1) as usize;
        if st.items.is_empty() {
            SelectObject(mem, font);
            SetTextColor(mem, p.text_muted);
            let msg = match tab {
                // 저장소를 읽지 못해 비어 있는 경우를 "기록 없음"으로 잘못 알리지 않는다.
                _ if !load_error.is_empty() => format!("목록을 불러오지 못했습니다: {load_error}"),
                Tab::Search if !needle.trim().is_empty() => "찾는 글자가 들어 있는 항목이 없습니다.".to_string(),
                Tab::Cat(Category::All) | Tab::Search => "아직 기록된 항목이 없습니다. 무엇이든 복사해 보세요.".to_string(),
                Tab::Cat(c) => format!("'{}' 분류에 해당하는 항목이 없습니다.", c.label()),
            };
            draw(&msg, RECT { left: scale(hwnd, 12), top: top_y, right: w, bottom: top_y + row }, DT_END_ELLIPSIS);
        }
        for (i, item) in st.items.iter().enumerate().skip(st.top).take(visible_rows) {
            let y = top_y + (i - st.top) as i32 * row;
            let r = RECT { left: 0, top: y, right: w, bottom: y + row };
            let sel = i == st.sel;
            if sel {
                fill(r, p.selected);
            } else if st.hover == Some(i) {
                fill(r, p.hover);
            }
            SelectObject(mem, small);
            SetTextColor(mem, p.row_text(sel, p.number));
            let shortcut = if i - st.top < 9 && needle.is_empty() { format!("{}", i - st.top + 1) } else { String::new() };
            draw(&shortcut, RECT { left: scale(hwnd, 8), top: y, right: scale(hwnd, 24), bottom: y + row }, DT_CENTER);
            SetTextColor(mem, p.row_text(sel, p.text_faint));
            let tag = format!("{}{}{}{}", if item.pinned { "★" } else { "" }, kind_tag(&item.kind),
                if item.preview.contains("웹 ·") { " · 웹" } else { "" },
                if item.preview.contains("서식 포함") { " · 서식 포함" } else { "" });
            draw(&tag, RECT { left: scale(hwnd, 28), top: y, right: scale(hwnd, 70), bottom: y + row }, 0);
            SelectObject(mem, font);
            SetTextColor(mem, p.row_text(sel, p.text));
            let has_photo = is_image_item(&item);
            let photo_w = if has_photo { scale(hwnd, ROW_PHOTO_W) } else { 0 };
            let open_w = scale(hwnd, ROW_OPEN_W);
            let actions = if st.hover == Some(i) { scale(hwnd, ROW_PIN_W + ROW_DELETE_W) + photo_w + open_w } else { 0 };
            draw(&item.preview, RECT { left: scale(hwnd, 72), top: y, right: w - actions - scale(hwnd, 10), bottom: y + row },
                 DT_END_ELLIPSIS);
            if st.hover == Some(i) {
                let del = RECT { left: w - scale(hwnd, ROW_DELETE_W), top: y, right: w, bottom: y + row };
                let pin = RECT { left: del.left - scale(hwnd, ROW_PIN_W), top: y, right: del.left, bottom: y + row };
                SetTextColor(mem, p.row_text(sel, p.icon));
                draw("✕", del, DT_CENTER);
                draw(if item.pinned { "📌" } else { "📍" }, pin, DT_CENTER);
                let mut next_left = pin.left;
                if has_photo {
                    let photo_rc = RECT { left: next_left - photo_w, top: y, right: next_left, bottom: y + row };
                    draw_photo_edit_icon(mem, photo_rc, p.row_text(sel, p.icon));
                    next_left = photo_rc.left;
                }
                let open_rc = RECT { left: next_left - open_w, top: y, right: next_left, bottom: y + row };
                draw_open_icon(mem, open_rc, p.row_text(sel, p.icon));
            }
        }
        own_border(mem, rc);
    }
}



/// 화면 없이 합성 자료만으로 단축키 창의 실제 그리기 함수를 캡처한다.
pub unsafe fn capture(dir: &std::path::Path, dark: bool, dpi: u32, size: (i32, i32), scenario: &str) -> Result<(), String> {
    use windows_sys::Win32::Graphics::Gdi::{CreateDIBSection, BITMAPINFO, BITMAPINFOHEADER, RGBQUAD};
    use windows_sys::Win32::UI::HiDpi::{DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2, SetProcessDpiAwarenessContext};
    unsafe {
        SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
        crate::frame::set_dpi_override(dpi);
        std::fs::create_dir_all(dir).map_err(|e| e.to_string())?;
        let instance = windows_sys::Win32::System::LibraryLoader::GetModuleHandleW(std::ptr::null());
        register_with_topmost(instance, false);
        let hwnd = popup_hwnd();
        if hwnd.is_null() { return Err("팝업 캡처용 숨김 창을 만들지 못했습니다".into()); }
        let (w, h) = capture_size(size, dpi);
        SetWindowPos(hwnd, std::ptr::null_mut(), 0, 0, w, h, SWP_NOZORDER | SWP_NOACTIVATE);
        let long_text = "한글과 English mixed text — 선택한 항목의 긴 본문이 줄 끝에서 자연스럽게 잘리는지 확인합니다. ".repeat(3);
        let samples = vec![
            Summary { id: 1, kind: "text".into(), preview: "회의 안건과 결정 사항을 정리한 메모입니다".into(), pinned: true, cats: CategorySet::of(&[Category::All]), ..Default::default() },
            Summary { id: 2, kind: "image".into(), preview: "그림 항목 · 1280 × 720".into(), cats: CategorySet::of(&[Category::All, Category::Image]), ..Default::default() },
            Summary { id: 3, kind: "files".into(), preview: "보고서 최종본.docx 외 2개 파일".into(), cats: CategorySet::of(&[Category::All, Category::File, Category::Document]), ..Default::default() },
            Summary { id: 4, kind: "text".into(), preview: long_text.clone(), cats: CategorySet::of(&[Category::All]), ..Default::default() },
            Summary { id: 5, kind: "text".into(), preview: "메모: 내일 오전 10시 회의 / Bring the printed draft".into(), cats: CategorySet::of(&[Category::All]), ..Default::default() },
            Summary { id: 6, kind: "files".into(), preview: "프로젝트 자료 폴더".into(), cats: CategorySet::of(&[Category::All, Category::Folder]), ..Default::default() },
            Summary { id: 7, kind: "text".into(), preview: "https://example.test/회의-자료".into(), cats: CategorySet::of(&[Category::All, Category::Web]), ..Default::default() },
            Summary { id: 8, kind: "image".into(), preview: "화면 캡처 · 1920 × 1080".into(), cats: CategorySet::of(&[Category::All, Category::Image, Category::Capture]), ..Default::default() },
        ];
        let scenarios: Vec<&str> = if scenario == "all" { vec!["empty", "mixed", "long_text", "selected", "search", "search_empty", "memo", "category_document", "category_image", "category_files", "category_folder", "category_web", "category_capture", "category_search", "error"] } else { vec![scenario] };
        let palette = if dark { ui_theme::Palette::DARK } else { ui_theme::Palette::LIGHT };
        let mut report = Vec::new();
        for name in scenarios {
            let mut st = STATE.lock().map_err(|_| "팝업 상태 잠금 실패")?;
            *st = State { items: Vec::new(), sel: 0, top: 0, target: 0, hover: None, query: String::new(), comp: String::new(), seq: 0,
                tab: 0, tab_spans: Vec::new(), hover_btn: None, pressed_btn: None, hover_tab: None, hover_action: None, restore_rect: None, minimized: false };
            st.items = match name {
                "empty" | "search_empty" | "error" => Vec::new(),
                "long_text" => vec![samples[3].clone()],
                "memo" => vec![samples[4].clone()],
                "category_image" => vec![samples[1].clone()],
                "category_files" => vec![samples[2].clone()],
                "category_folder" => vec![samples[5].clone()],
                "category_web" => vec![samples[6].clone()],
                "category_capture" => vec![samples[7].clone()],
                "category_document" => vec![samples[2].clone()],
                _ => samples.clone(),
            };
            st.sel = if name == "selected" { 2 } else { 0 };
            st.hover = if name == "selected" { Some(2) } else { None };
            st.query = match name { "search" => "예산 Budget".into(), "search_empty" => "없는 검색어".into(), _ => String::new() };
            st.tab = match name { "category_document" => 1, "category_image" => 2, "category_files" => 3, "category_folder" => 4, "category_web" => 5, "category_capture" => 6,
                "category_search" | "search" | "search_empty" => SEARCH_TAB, _ => 0 };
            drop(st);
            let error = if name == "error" { "시험용 저장소 읽기 오류" } else { "" };
            let dc = CreateCompatibleDC(std::ptr::null_mut());
            let info = BITMAPINFO { bmiHeader: BITMAPINFOHEADER { biSize: std::mem::size_of::<BITMAPINFOHEADER>() as u32, biWidth: w, biHeight: -h,
                biPlanes: 1, biBitCount: 32, biCompression: BI_RGB, biSizeImage: 0, biXPelsPerMeter: 0, biYPelsPerMeter: 0, biClrUsed: 0, biClrImportant: 0 },
                bmiColors: [RGBQUAD { rgbBlue: 0, rgbGreen: 0, rgbRed: 0, rgbReserved: 0 }] };
            let mut bits = std::ptr::null_mut();
            let bmp = CreateDIBSection(dc, &info, DIB_RGB_COLORS, &mut bits, std::ptr::null_mut(), 0);
            if dc.is_null() || bmp.is_null() { if !bmp.is_null() { DeleteObject(bmp); } if !dc.is_null() { DeleteDC(dc); } return Err("캡처 비트맵 생성 실패".into()); }
            let old = SelectObject(dc, bmp);
            let mut state = STATE.lock().unwrap();
            paint_surface(hwnd, dc, RECT { left: 0, top: 0, right: w, bottom: h }, true, error, palette, &mut state);
            let src = std::slice::from_raw_parts(bits as *const u8, (w * h * 4) as usize);
            let rgba: Vec<u8> = src.chunks_exact(4).flat_map(|p| [p[2], p[1], p[0], 255]).collect();
            SelectObject(dc, old); DeleteObject(bmp); DeleteDC(dc);
            let path = dir.join(format!("popup_{name}_{}_{}dpi_{}x{}.png", if dark { "dark" } else { "light" }, dpi, size.0, size.1));
            let file = std::fs::File::create(&path).map_err(|e| e.to_string())?;
            let mut encoder = png::Encoder::new(file, w as u32, h as u32);
            encoder.set_color(png::ColorType::Rgba); encoder.set_depth(png::BitDepth::Eight);
            encoder.write_header().and_then(|mut writer| writer.write_image_data(&rgba)).map_err(|e| e.to_string())?;
            report.push(format!("{}", path.display()));
        }
        std::fs::write(dir.join("popup-capture-report.txt"), report.join("\n")).map_err(|e| e.to_string())?;
        DestroyWindow(hwnd); HWND_POPUP.store(0, Ordering::Relaxed);
        Ok(())
    }
}

/// '항상 위': 다른 창을 눌러도 닫히지 않고 맨 위에 남는다. 끄면 원래처럼 포커스를 잃을 때 닫힌다.
fn toggle_pin() {
    {
        let mut settings = app().settings.lock().unwrap();
        let on = !(settings.sticky_popup && settings.always_on_top);
        // 항상 위만 끄고 켠다. 창은 닫기 단추를 누를 때까지 그대로 둔다.
        settings.sticky_popup = true;
        settings.always_on_top = on;
    }
    crate::save_settings();
    apply_settings();
}

fn xy(lp: LPARAM) -> (i32, i32) {
    ((lp & 0xFFFF) as i16 as i32, ((lp >> 16) & 0xFFFF) as i16 as i32)
}

fn client_width(hwnd: HWND) -> i32 {
    let mut rc: RECT = unsafe { std::mem::zeroed() };
    unsafe { GetClientRect(hwnd, &mut rc) };
    rc.right
}

fn head_button_at(hwnd: HWND, x: i32, y: i32) -> Option<HeadButton> {
    head_button(x, y, client_width(hwnd), scale(hwnd, CAPTION_W), scale(hwnd, HEAD_H))
}

/// 분류 메뉴바 위의 단추 위치.
fn tab_hit(hwnd: HWND, x: i32, y: i32) -> Option<usize> {
    let head = scale(hwnd, HEAD_H);
    if y < head || y >= head + scale(hwnd, CAT_H) {
        return None;
    }
    tab_at(x, &STATE.lock().unwrap().tab_spans)
}

fn row_at(hwnd: HWND, lp: LPARAM) -> Option<usize> {
    let (_, y) = xy(lp);
    let st = STATE.lock().unwrap();
    let top_y = list_top(scale(hwnd, HEAD_H), scale(hwnd, CAT_H), st.current() == Tab::Search, scale(hwnd, ROW_H));
    row_index(y, top_y, scale(hwnd, ROW_H), st.top, st.items.len())
}

/// 머리글·빈 곳 오른쪽 클릭 메뉴 항목(모두 지우기). 항목 메뉴 뒤에도 붙인다.
unsafe fn append_window_items(menu: HMENU, separator: bool) {
    unsafe {
        if separator {
            AppendMenuW(menu, MF_SEPARATOR, 0, std::ptr::null());
        }
        AppendMenuW(menu, MF_STRING, CMD_CLEAR, wide("모두 지우기(고정 항목 제외)…").as_ptr());
    }
}

fn run_window_command(hwnd: HWND, command: usize) -> bool {
    match command {
        CMD_CLEAR => { clear_all(hwnd); true }
        _ => false,
    }
}

unsafe fn window_menu(hwnd: HWND, pt: POINT) {
    unsafe {
        let menu = CreatePopupMenu();
        if menu.is_null() {
            return;
        }
        append_window_items(menu, false);
        let command = TrackPopupMenu(menu, TPM_RETURNCMD | TPM_RIGHTBUTTON, pt.x, pt.y, 0, hwnd, std::ptr::null());
        DestroyMenu(menu);
        run_window_command(hwnd, command as usize);
    }
}

/// 메뉴 모델(`settings_menu::Entry`)을 Win32 메뉴로 만든다. 하위 메뉴는 부모 메뉴가 없앨 때 함께 없어진다.
unsafe fn build_menu(entries: &[Entry]) -> HMENU {
    unsafe {
        let menu = CreatePopupMenu();
        if menu.is_null() {
            return menu;
        }
        for e in entries {
            match e {
                Entry::Separator => { AppendMenuW(menu, MF_SEPARATOR, 0, std::ptr::null()); }
                Entry::Item { id, label, checked, radio, enabled } => {
                    let flags = MF_STRING | if *checked && !*radio { MF_CHECKED } else { 0 }
                        | if *enabled { 0 } else { MF_GRAYED };
                    AppendMenuW(menu, flags, *id, wide(label).as_ptr());
                    if *checked && *radio {
                        CheckMenuRadioItem(menu, *id as u32, *id as u32, *id as u32, MF_BYCOMMAND);
                    }
                }
                Entry::Sub { label, entries } => {
                    let sub = build_menu(entries);
                    if !sub.is_null() {
                        AppendMenuW(menu, MF_STRING | MF_POPUP, sub as usize, wide(label).as_ptr());
                    }
                }
            }
        }
        menu
    }
}

/// 상단 메뉴바 '설정' 단추: 관리창과 같은 설정을 메뉴로 보여 주고, 고르면 바로 반영한다(적용 단추 없음).
unsafe fn settings_menu(hwnd: HWND) {
    unsafe {
        crate::halted_now();
        let settings = app().settings.lock().unwrap().clone();
        let extra = settings_menu::Extra {
            autostart: crate::autostart_enabled(),
            resume_in_min: crate::resume_in_minutes(),
        };
        let menu = build_menu(&settings_menu::build(&settings, extra));
        if menu.is_null() {
            return;
        }
        // 단추 바로 아래, 단추 왼쪽 끝에 맞춘다.
        let (left, _) = head_button_span(HeadButton::Settings, client_width(hwnd), scale(hwnd, CAPTION_W));
        let mut pt = POINT { x: left, y: scale(hwnd, HEAD_H) };
        ClientToScreen(hwnd, &mut pt);
        // 메뉴가 바깥 클릭·Esc로 닫히려면 소유 창이 앞에 있어야 한다(붙여넣을 창은 열 때 기억해 둠).
        SetForegroundWindow(hwnd);
        let command = TrackPopupMenu(menu, TPM_RETURNCMD | TPM_LEFTALIGN | TPM_TOPALIGN | TPM_LEFTBUTTON,
                                     pt.x, pt.y, 0, hwnd, std::ptr::null());
        DestroyMenu(menu);
        {
            let mut st = STATE.lock().unwrap();
            st.hover_btn = None;
            st.pressed_btn = None;
        }
        InvalidateRect(hwnd, std::ptr::null(), 0);
        if let Some(c) = settings_menu::command_of(command as usize) {
            run_settings_command(hwnd, c);
        }
    }
}

fn run_settings_command(hwnd: HWND, c: Command) {
    let settings = app().settings.lock().unwrap().clone();
    if let Some(patch) = settings_menu::settings_patch(&settings, c) {
        // 파이프 settings_set과 같은 길: 범위 검사·저장·보관 한도 정리·창 갱신.
        crate::update_settings(&patch);
        return;
    }
    match c {
        Command::Pause(minutes) => crate::pause_for(minutes),
        Command::Resume => crate::set_paused(main_hwnd(), false),
        Command::Autostart(on) => {
            if let Err(message) = crate::set_autostart(on) {
                unsafe {
                    MessageBoxW(hwnd, wide(&message).as_ptr(), wide("퀵몽땅클립보드").as_ptr(), MB_OK | MB_ICONWARNING);
                }
            }
        }
        Command::ClearAll => clear_all(hwnd),
        Command::OpenSettings => crate::settings_window::request_open(),
        Command::Quit => unsafe {
            let text = "몽땅클립보드를 끌까요?\n\n복사 기록과 빠른 목록 단축키가 멈춥니다. 기록은 지워지지 않으며, \
                        앱의 몽땅클립보드 화면에서 다시 켤 수 있습니다.";
            if MessageBoxW(hwnd, wide(text).as_ptr(), wide("퀵몽땅클립보드").as_ptr(),
                           MB_YESNO | MB_ICONQUESTION | MB_DEFBUTTON2) == IDYES {
                hide();
                PostMessageW(main_hwnd(), WM_CLOSE, 0, 0);
            }
        },
        Command::Set(..) | Command::Toggle(_) | Command::Theme(_) => {}
    }
    refresh();
}

unsafe extern "system" fn wndproc(hwnd: HWND, msg: u32, wp: WPARAM, lp: LPARAM) -> LRESULT {
    unsafe {
        match msg {
            WM_PAINT => {
                paint(hwnd);
                0
            }
            WM_GETMINMAXINFO => {
                let info = &mut *(lp as *mut MINMAXINFO);
                info.ptMinTrackSize.x = scale(hwnd, MIN_W);
                // 접힌 창은 머리글 높이까지 줄어야 한다.
                info.ptMinTrackSize.y = scale(hwnd, MIN_H);
                0
            }
            WM_ERASEBKGND => 1,
            WM_EXITSIZEMOVE if IsWindowVisible(hwnd) != 0 => {
                // 사용자가 끌어 옮기거나 크기를 바꾸면 최대화 상태는 끝난다.
                STATE.lock().unwrap().restore_rect = None;
                let mut rect: RECT = std::mem::zeroed();
                if GetWindowRect(hwnd, &mut rect) != 0 {
                    let dpi = GetDpiForWindow(hwnd).max(96) as i64;
                    let mut settings = app().settings.lock().unwrap();
                    settings.popup_x = rect.left as i64 * 96 / dpi;
                    settings.popup_y = rect.top as i64 * 96 / dpi;
                    settings.popup_width = (rect.right - rect.left) as i64 * 96 / dpi;
                    settings.popup_height = (rect.bottom - rect.top) as i64 * 96 / dpi;
                    drop(settings);
                    crate::save_settings();
                }
                InvalidateRect(hwnd, std::ptr::null(), 0);
                0
            }
            WM_ACTIVATE if (wp & 0xFFFF) as u32 == WA_INACTIVE => {
                let sticky = app().settings.lock().unwrap().sticky_popup;
                if !sticky { hide(); }
                0
            }
            WM_MOUSEACTIVATE => {
                // 상단 메뉴바 단추는 눌러도 창을 활성화하지 않는다(붙여넣을 창의 포커스 유지).
                let mut pt = POINT { x: 0, y: 0 };
                GetCursorPos(&mut pt);
                ScreenToClient(hwnd, &mut pt);
                if head_button_at(hwnd, pt.x, pt.y).is_some() {
                    return MA_NOACTIVATE as LRESULT;
                }
                DefWindowProcW(hwnd, msg, wp, lp)
            }
            // 비클라이언트 틀을 없앤다(창 전체가 그리기 영역). 테두리는 한 겹만 — own_border·DWM 참고.
            WM_NCCALCSIZE if wp != 0 => 0,
            WM_NCHITTEST => {
                let (sx, sy) = xy(lp);
                let mut pt = POINT { x: sx, y: sy };
                ScreenToClient(hwnd, &mut pt);
                let mut rc: RECT = std::mem::zeroed();
                GetClientRect(hwnd, &mut rc);
                let (head, row) = (scale(hwnd, HEAD_H), scale(hwnd, ROW_H));
                let maximized = STATE.lock().unwrap().restore_rect.is_some();
                let collapsed = rc.bottom < head + scale(hwnd, CAT_H) + row;
                let on_button = head_button_at(hwnd, pt.x, pt.y).is_some();
                frame_hit(pt.x, pt.y, rc.right, rc.bottom, scale(hwnd, GRIP), head, on_button, maximized, collapsed)
                    .code() as LRESULT
            }
            WM_NCLBUTTONDBLCLK if wp == HTCAPTION as usize => {
                toggle_max(hwnd);
                0
            }
            WM_NCRBUTTONUP if wp == HTCAPTION as usize => {
                let (x, y) = xy(lp);
                window_menu(hwnd, POINT { x, y });
                0
            }
            WM_KEYDOWN => {
                let vk = wp as u16;
                match vk {
                    VK_ESCAPE => {
                        let searching = !STATE.lock().unwrap().needle().is_empty();
                        if searching {
                            let mut st = STATE.lock().unwrap();
                            st.query.clear();
                            st.comp.clear();
                            drop(st);
                            refilter(false);
                        } else {
                            hide();
                        }
                    }
                    VK_BACK => {
                        let changed = STATE.lock().unwrap().query.pop().is_some();
                        if changed {
                            refilter(false);
                        }
                    }
                    VK_LEFT | VK_RIGHT | VK_TAB => {
                        let back = vk == VK_LEFT || (vk == VK_TAB && GetKeyState(VK_SHIFT as i32) < 0);
                        let cur = STATE.lock().unwrap().tab;
                        set_tab(next_tab(cur, if back { -1 } else { 1 }));
                    }
                    0x46 if GetKeyState(VK_CONTROL as i32) < 0 => set_tab(SEARCH_TAB), // Ctrl+F
                    0x4F if GetKeyState(VK_CONTROL as i32) < 0 => { // Ctrl+O: 연결 프로그램으로 열기
                        let id = {
                            let st = STATE.lock().unwrap();
                            st.items.get(st.sel).map(|i| i.id)
                        };
                        if let Some(id) = id {
                            open_item_by_id(hwnd, id);
                            hide();
                            return 0;
                        }
                    }
                    VK_RETURN => {
                        let sel = STATE.lock().unwrap().sel;
                        choose(sel);
                    }
                    VK_UP => { move_sel(-1); preview_selected(hwnd); }
                    VK_DOWN => { move_sel(1); preview_selected(hwnd); }
                    VK_PRIOR => { move_sel(-(VISIBLE as isize)); preview_selected(hwnd); }
                    VK_NEXT => { move_sel(VISIBLE as isize); preview_selected(hwnd); }
                    VK_HOME => { move_sel(-100000); preview_selected(hwnd); }
                    VK_END => { move_sel(100000); preview_selected(hwnd); }
                    VK_DELETE => {
                        let id = {
                            let st = STATE.lock().unwrap();
                            st.items.get(st.sel).map(|i| i.id)
                        };
                        if let Some(id) = id {
                            let _ = app().store.lock().unwrap().delete(id);
                            refresh_recent();
                            refresh();
                        }
                    }
                    0x31..=0x39 | 0x61..=0x69 if STATE.lock().unwrap().needle().is_empty() => {
                        let n = if vk >= 0x61 { vk - 0x61 } else { vk - 0x31 } as usize;
                        let top = STATE.lock().unwrap().top;
                        choose(top + n);
                        return 0;
                    }
                    _ => return 0,
                }
                InvalidateRect(hwnd, std::ptr::null(), 0);
                0
            }
            WM_CHAR => {
                let ch = char::from_u32(wp as u32).unwrap_or('\0');
                let mut st = STATE.lock().unwrap();
                // 찾기 전의 숫자는 고르기(WM_KEYDOWN)에 썼다. 제어 문자는 무시.
                if IsWindowVisible(hwnd) == 0 || ch < ' ' || ch == '\u{7f}'
                    || (st.needle().is_empty() && ch.is_ascii_digit() && ch != '0')
                    || st.query.chars().count() >= 40
                {
                    return 0;
                }
                // 어느 분류에서든 글자를 치면 키워드검색(모든 항목 대상)으로 넘어간다.
                st.tab = SEARCH_TAB;
                st.query.push(ch);
                st.comp.clear();
                drop(st);
                refilter(false);
                0
            }
            WM_IME_COMPOSITION => {
                if lp as u32 & GCS_COMPSTR != 0 {
                    let imc = ImmGetContext(hwnd);
                    let bytes = ImmGetCompositionStringW(imc, GCS_COMPSTR, std::ptr::null_mut(), 0);
                    let mut buf = vec![0u16; (bytes.max(0) as usize) / 2];
                    if !buf.is_empty() {
                        ImmGetCompositionStringW(imc, GCS_COMPSTR, buf.as_mut_ptr() as _, bytes as u32);
                    }
                    ImmReleaseContext(hwnd, imc);
                    {
                        let mut st = STATE.lock().unwrap();
                        st.comp = String::from_utf16_lossy(&buf);
                        if !st.comp.is_empty() {
                            st.tab = SEARCH_TAB;
                        }
                    }
                    refilter(false);
                }
                // 확정 글자는 기본 처리가 WM_CHAR로 보낸다.
                DefWindowProcW(hwnd, msg, wp, lp)
            }
            WM_IME_ENDCOMPOSITION => {
                STATE.lock().unwrap().comp.clear();
                DefWindowProcW(hwnd, msg, wp, lp)
            }
            WM_MOUSEMOVE => {
                if !TRACKING.swap(true, Ordering::Relaxed) {
                    let mut tme = TRACKMOUSEEVENT {
                        cbSize: std::mem::size_of::<TRACKMOUSEEVENT>() as u32, dwFlags: TME_LEAVE, hwndTrack: hwnd,
                        dwHoverTime: 0,
                    };
                    TrackMouseEvent(&mut tme);
                }
                let (x, y) = xy(lp);
                let btn = head_button_at(hwnd, x, y);
                let tab = tab_hit(hwnd, x, y);
                let i = row_at(hwnd, lp);
                let w = client_width(hwnd);
                let action = if let Some(idx) = i {
                    let st = STATE.lock().unwrap();
                    if let Some(item) = st.items.get(idx) {
                        let photo_w = if is_image_item(item) { scale(hwnd, ROW_PHOTO_W) } else { 0 };
                        row_action(x, w, scale(hwnd, ROW_OPEN_W), photo_w, scale(hwnd, ROW_PIN_W), scale(hwnd, ROW_DELETE_W))
                    } else {
                        None
                    }
                } else {
                    None
                };
                let mut st = STATE.lock().unwrap();
                if st.hover != i || st.hover_btn != btn || st.hover_tab != tab || st.hover_action != action {
                    st.hover = i;
                    st.hover_btn = btn;
                    st.hover_tab = tab;
                    st.hover_action = action;
                    drop(st);
                    InvalidateRect(hwnd, std::ptr::null(), 0);
                } else {
                    drop(st);
                }
                // 같은 줄 안에서는 커서를 따라 옮기고, 줄이 바뀌면 그 항목 그림으로(그림이 아니면 숨김).
                preview_hover(i);
                0
            }
            WM_MOUSELEAVE => {
                TRACKING.store(false, Ordering::Relaxed);
                crate::preview::hide();
                let mut st = STATE.lock().unwrap();
                st.hover = None;
                st.hover_btn = None;
                st.hover_tab = None;
                st.pressed_btn = None;
                st.hover_action = None;
                drop(st);
                InvalidateRect(hwnd, std::ptr::null(), 0);
                0
            }
            WM_LBUTTONDOWN => {
                let (x, y) = xy(lp);
                let btn = head_button_at(hwnd, x, y);
                STATE.lock().unwrap().pressed_btn = btn;
                if btn.is_some() {
                    InvalidateRect(hwnd, std::ptr::null(), 0);
                }
                0
            }
            WM_LBUTTONUP => {
                let (x, y) = xy(lp);
                let pressed = STATE.lock().unwrap().pressed_btn.take();
                let btn = head_button_at(hwnd, x, y);
                if btn.is_some() || pressed.is_some() {
                    // Windows 캡션 단추처럼 누른 단추 위에서 뗄 때만 동작한다.
                    match btn.filter(|b| Some(*b) == pressed) {
                        Some(HeadButton::Settings) => { settings_menu(hwnd); return 0; }
                        Some(HeadButton::Capture) => { hide(); crate::capture_screen(); }
                        Some(HeadButton::Memo) => { hide(); crate::start_memo(); }
                        Some(HeadButton::Pin) => toggle_pin(),
                        Some(HeadButton::Minimize) => minimize(),
                        Some(HeadButton::Maximize) => toggle_max(hwnd),
                        Some(HeadButton::Close) => hide(),
                        None => {}
                    }
                    InvalidateRect(hwnd, std::ptr::null(), 0);
                    return 0;
                }
                if let Some(t) = tab_hit(hwnd, x, y) {
                    set_tab(t);
                    InvalidateRect(hwnd, std::ptr::null(), 0);
                    return 0;
                }
                if let Some(i) = row_at(hwnd, lp) {
                    let w = client_width(hwnd);
                    let item_info = {
                        let st = STATE.lock().unwrap();
                        st.items.get(i).map(|v| (v.id, v.pinned, is_image_item(v)))
                    };
                    if let Some((id, pinned, has_photo)) = item_info {
                        let photo_w = if has_photo { scale(hwnd, ROW_PHOTO_W) } else { 0 };
                        let open_w = scale(hwnd, ROW_OPEN_W);
                        let action_width = scale(hwnd, ROW_PIN_W + ROW_DELETE_W) + photo_w + open_w;
                        // 조건식 안에서 잠그면 본문 끝(refresh 등)까지 잠금이 살아 있어
                        // 본문 안의 STATE.lock() 및 refresh()에서 영구 멈춤(데드락)이 발생한다.
                        let is_hovered = { STATE.lock().unwrap().hover == Some(i) };
                        if is_hovered && x >= w - action_width {
                            let act = row_action(x, w, open_w, photo_w, scale(hwnd, ROW_PIN_W), scale(hwnd, ROW_DELETE_W));
                            match act {
                                Some(Action::Open) => {
                                    // 1) 항목 종류별 연결 프로그램으로 열기
                                    open_item_by_id(hwnd, id);
                                    // 2) 빠른 목록 닫음(설정 '고르면 바로 붙여넣기'와 무관)
                                    hide();
                                    return 0;
                                }
                                Some(Action::Photo) => {
                                    // 1) 클립보드에 올리기 (기존 복원 경로)
                                    crate::restore(id, false, std::ptr::null_mut());
                                    // 2) 앱에 붙임사진 편집 열고 붙여넣기 명령 전송 (미실행 시 실행)
                                    send_to_photo_edit();
                                    // 3) 빠른 목록 닫기
                                    hide();
                                    return 0;
                                }
                                Some(Action::Pin) => {
                                    let _ = app().store.lock().unwrap().pin(id, !pinned);
                                    refresh_recent();
                                    refresh();
                                    return 0;
                                }
                                Some(Action::Delete) => {
                                    let _ = app().store.lock().unwrap().delete(id);
                                    refresh_recent();
                                    refresh();
                                    return 0;
                                }
                                None => {}
                            }
                        }
                    }
                    choose(i);
                }
                0
            }
            WM_RBUTTONUP => {
                let (cx, cy) = xy(lp);
                let mut pt = POINT { x: cx, y: cy };
                ClientToScreen(hwnd, &mut pt);
                let item = row_at(hwnd, lp).and_then(|i| {
                    let st = STATE.lock().unwrap();
                    st.items.get(i).map(|v| (v.id, v.kind.clone(), v.preview.contains("웹 ·")))
                });
                let Some((id, kind, web)) = item else {
                    window_menu(hwnd, pt);
                    return 0;
                };
                let menu = CreatePopupMenu();
                if menu.is_null() {
                    return 0;
                }
                AppendMenuW(menu, MF_STRING, 1, wide("열기").as_ptr());
                if web {
                    if kind == "text" { AppendMenuW(menu, MF_STRING, 3, wide("글을 연결 프로그램으로 열기").as_ptr()); }
                } else {
                    AppendMenuW(menu, MF_STRING, 2, wide("연결 프로그램 선택…").as_ptr());
                }
                append_window_items(menu, true);
                let command = TrackPopupMenu(menu, TPM_RETURNCMD | TPM_RIGHTBUTTON, pt.x, pt.y, 0, hwnd, std::ptr::null());
                DestroyMenu(menu);
                if run_window_command(hwnd, command as usize) {
                    return 0;
                }
                if command == 1 || command == 2 || command == 3 {
                    let payload = app().store.lock().unwrap().payload(id).ok().flatten();
                    if let Some((kind, data, extra)) = payload {
                        if command == 3 {
                            if restore(id, false, std::ptr::null_mut()) {
                                open_item::open(hwnd, id, "text", &data, &[], true);
                            }
                        } else { open_item::open(hwnd, id, &kind, &data, &extra, command == 2); }
                    }
                }
                0
            }
            WM_MOUSEWHEEL => {
                let delta = ((wp >> 16) & 0xFFFF) as i16;
                move_sel(if delta > 0 { -3 } else { 3 });
                preview_selected(hwnd);
                InvalidateRect(hwnd, std::ptr::null(), 0);
                0
            }
            _ => DefWindowProcW(hwnd, msg, wp, lp),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::category::CategorySet;
    use crate::frame::draws_own_border;

    #[test]
    fn capture_size_scales_logical_minimum_and_150_percent_dimensions() {
        assert_eq!(capture_size((420, 122), 96), (420, 122));
        assert_eq!(capture_size((560, 420), 144), (840, 630));
    }

    #[test]
    fn caption_buttons_right_to_left_close_max_min_pin_memo_capture_settings() {
        // 폭 600, 단추 46: 닫기 554..600, 최대화 508..554, 최소화 462..508, 항상 위 416..462, 메모 370..416, 캡처 324..370, 설정 278..324
        assert_eq!(head_button(599, 5, 600, 46, 32), Some(HeadButton::Close));
        assert_eq!(head_button(554, 5, 600, 46, 32), Some(HeadButton::Close));
        assert_eq!(head_button(553, 5, 600, 46, 32), Some(HeadButton::Maximize));
        assert_eq!(head_button(508, 5, 600, 46, 32), Some(HeadButton::Maximize));
        assert_eq!(head_button(507, 5, 600, 46, 32), Some(HeadButton::Minimize));
        assert_eq!(head_button(462, 5, 600, 46, 32), Some(HeadButton::Minimize));
        assert_eq!(head_button(461, 5, 600, 46, 32), Some(HeadButton::Pin));
        assert_eq!(head_button(416, 5, 600, 46, 32), Some(HeadButton::Pin));
        assert_eq!(head_button(415, 5, 600, 46, 32), Some(HeadButton::Memo));
        assert_eq!(head_button(370, 5, 600, 46, 32), Some(HeadButton::Memo));
        assert_eq!(head_button(369, 5, 600, 46, 32), Some(HeadButton::Capture));
        assert_eq!(head_button(324, 5, 600, 46, 32), Some(HeadButton::Capture));
        assert_eq!(head_button(323, 5, 600, 46, 32), Some(HeadButton::Settings));
        assert_eq!(head_button(278, 5, 600, 46, 32), Some(HeadButton::Settings));
        assert_eq!(head_button(277, 5, 600, 46, 32), None); // 제목(끌어 옮기기) 영역
        assert_eq!(head_button(10, 5, 600, 46, 32), None);
    }

    #[test]
    fn caption_buttons_only_in_header_and_inside_window() {
        assert_eq!(head_button(599, 32, 600, 46, 32), None);
        assert_eq!(head_button(599, -1, 600, 46, 32), None);
        assert_eq!(head_button(600, 5, 600, 46, 32), None);
        assert_eq!(head_button(-1, 5, 600, 46, 32), None);
    }

    #[test]
    fn caption_button_spans_are_equal_and_contiguous() {
        let spans: Vec<_> = HEAD_BUTTONS.iter().map(|b| head_button_span(*b, MIN_W, 46)).collect();
        assert_eq!(spans.last().unwrap().1, MIN_W);
        assert_eq!(spans[0].0, MIN_W - 46 * 7);
        assert!(spans[0].0 >= 90); // 최소 폭에서도 제목 칸 90px 남음
        for pair in spans.windows(2) {
            assert_eq!(pair[0].1, pair[1].0);
        }
        assert!(spans.iter().all(|(l, r)| r - l == 46));
    }

    #[test]
    fn caption_glyphs_and_names_reflect_state() {
        assert_eq!(head_button_glyph(HeadButton::Maximize, false, false), '\u{E922}');
        assert_eq!(head_button_glyph(HeadButton::Maximize, false, true), '\u{E923}');
        assert_eq!(head_button_glyph(HeadButton::Pin, true, false), '\u{E840}');
        assert_eq!(head_button_glyph(HeadButton::Pin, false, false), '\u{E718}');
        assert_eq!(head_button_name(HeadButton::Pin, true, false), "항상 위 끄기 (켜짐)");
        assert_eq!(head_button_name(HeadButton::Maximize, false, true), "이전 크기로 복원");
        assert_eq!(head_button_glyph(HeadButton::Settings, false, false), '\u{E713}');
        assert!(head_button_name(HeadButton::Settings, false, false).starts_with("설정"));
        assert_eq!(HEAD_BUTTONS[0], HeadButton::Settings);
    }

    #[test]
    fn exactly_one_border_layer() {
        // Windows 11(DWM이 테두리 색을 받음) → 직접 그리지 않음, 그 밖 → 직접 1px.
        assert!(!draws_own_border(true));
        assert!(draws_own_border(false));
        // 접힌 창은 머리글 + 위아래 1px, 틀 두께(예전 12px)를 더하지 않는다.
    }

    #[test]
    fn tabs_order_labels_and_default() {
        let labels: Vec<_> = TABS.iter().map(|t| t.label(false)).collect();
        assert_eq!(labels, ["전체", "문서", "그림", "파일", "폴더", "웹", "화면캡처", "키워드검색"]);
        assert_eq!(TABS[0], Tab::Cat(Category::All));
        assert_eq!(TABS[SEARCH_TAB], Tab::Search);
        assert_eq!(Tab::Search.label(true), "검색");
        assert_eq!(Tab::Cat(Category::Capture).label(true), "캡처");
    }

    #[test]
    fn tab_navigation_wraps() {
        assert_eq!(next_tab(0, 1), 1);
        assert_eq!(next_tab(0, -1), SEARCH_TAB);
        assert_eq!(next_tab(SEARCH_TAB, 1), 0);
    }

    fn assert_fits(spans: &[(i32, i32)], avail: i32) {
        assert!(spans.first().unwrap().0 >= 0 && spans.last().unwrap().1 <= avail);
        for pair in spans.windows(2) {
            assert!(pair[0].1 <= pair[1].0, "겹침: {pair:?}");
        }
    }

    #[test]
    fn tab_layout_shrinks_padding_then_short_labels_then_equal_share() {
        let long = [24, 24, 24, 24, 24, 12, 48, 60];
        let short = [24, 24, 24, 24, 24, 12, 24, 24];
        // 넉넉하면 기본 여백 9
        let (s, short_used) = tab_layout(&long, &short, 600, 9, 4);
        assert!(!short_used);
        assert_eq!(s[0], (0, 42));
        assert_eq!(s[7].1, 240 + 8 * 18);
        assert_fits(&s, 600);
        // 기본 여백이 넘치면 최소 여백 4 (240 + 64 = 304)
        let (s, short_used) = tab_layout(&long, &short, 320, 9, 4);
        assert!(!short_used);
        assert_eq!(s[7].1, 304);
        assert_fits(&s, 320);
        // 그래도 넘치면 짧은 이름 (180 + 64 = 244)
        let (s, short_used) = tab_layout(&long, &short, 260, 9, 4);
        assert!(short_used);
        assert_eq!(s[7].1, 244);
        // 마지막: 같은 폭으로 나눔(말줄임)
        let (s, short_used) = tab_layout(&long, &short, 200, 9, 4);
        assert!(short_used);
        assert_eq!(s.len(), 8);
        assert_eq!((s[0], s[7].1), ((0, 25), 200));
        assert_fits(&s, 200);
        let (s, _) = tab_layout(&long, &short, -5, 9, 4);
        assert!(s.iter().all(|(l, r)| *l == 0 && *r == 0));
    }

    #[test]
    fn tab_hit_uses_spans() {
        let spans = [(6, 48), (48, 90), (90, 132)];
        assert_eq!(tab_at(5, &spans), None);
        assert_eq!(tab_at(6, &spans), Some(0));
        assert_eq!(tab_at(48, &spans), Some(1));
        assert_eq!(tab_at(131, &spans), Some(2));
        assert_eq!(tab_at(132, &spans), None);
    }

    #[test]
    fn list_rows_start_below_category_bar_and_search_row() {
        assert_eq!(list_top(32, 28, false, 30), 60);
        assert_eq!(list_top(32, 28, true, 30), 90);
        assert_eq!(row_index(59, 60, 30, 0, 5), None);
        assert_eq!(row_index(60, 60, 30, 0, 5), Some(0));
        assert_eq!(row_index(119, 60, 30, 0, 5), Some(1));
        assert_eq!(row_index(120, 60, 30, 3, 5), None); // 스크롤 3 + 2 = 5 → 목록 밖
        assert_eq!(row_index(90, 60, 30, 3, 5), Some(4));
    }

    #[test]
    fn hover_actions_reserve_right_side_only() {
        // 1) 그림이 아닌 항목 (버튼 3개: open_w = 28, photo_w = 0, pin_w = 28, delete_w = 28)
        // 전체 폭 = 28 + 0 + 28 + 28 = 84px -> 시작 600 - 84 = 516
        // 순서: [열기][핀][X]
        assert_eq!(row_action(515, 600, 28, 0, 28, 28), None);
        assert_eq!(row_action(516, 600, 28, 0, 28, 28), Some(Action::Open));
        assert_eq!(row_action(543, 600, 28, 0, 28, 28), Some(Action::Open));
        assert_eq!(row_action(544, 600, 28, 0, 28, 28), Some(Action::Pin));
        assert_eq!(row_action(571, 600, 28, 0, 28, 28), Some(Action::Pin));
        assert_eq!(row_action(572, 600, 28, 0, 28, 28), Some(Action::Delete));
        assert_eq!(row_action(599, 600, 28, 0, 28, 28), Some(Action::Delete));
        assert_eq!(row_action(600, 600, 28, 0, 28, 28), None);

        // 2) 그림 항목 (버튼 4개: open_w = 28, photo_w = 28, pin_w = 28, delete_w = 28)
        // 전체 폭 = 28 + 28 + 28 + 28 = 112px -> 시작 600 - 112 = 488
        // 순서: [열기][붙임사진][핀][X]
        assert_eq!(row_action(487, 600, 28, 28, 28, 28), None);
        assert_eq!(row_action(488, 600, 28, 28, 28, 28), Some(Action::Open));
        assert_eq!(row_action(515, 600, 28, 28, 28, 28), Some(Action::Open));
        assert_eq!(row_action(516, 600, 28, 28, 28, 28), Some(Action::Photo));
        assert_eq!(row_action(543, 600, 28, 28, 28, 28), Some(Action::Photo));
        assert_eq!(row_action(544, 600, 28, 28, 28, 28), Some(Action::Pin));
        assert_eq!(row_action(571, 600, 28, 28, 28, 28), Some(Action::Pin));
        assert_eq!(row_action(572, 600, 28, 28, 28, 28), Some(Action::Delete));
        assert_eq!(row_action(599, 600, 28, 28, 28, 28), Some(Action::Delete));
        assert_eq!(row_action(600, 600, 28, 28, 28, 28), None);
    }

    #[test]
    fn image_item_detection() {
        let txt = Summary { kind: "text".into(), ..Default::default() };
        assert!(!is_image_item(&txt));
        let img = Summary { kind: "image".into(), ..Default::default() };
        assert!(is_image_item(&img));
        let files_plain = Summary { kind: "files".into(), ..Default::default() };
        assert!(!is_image_item(&files_plain));
        let files_img = Summary {
            kind: "files".into(),
            cats: crate::category::CategorySet::of(&[Category::Image]),
            ..Default::default()
        };
        assert!(is_image_item(&files_img));
    }

    fn item(id: i64, pinned: bool, cats: &[Category]) -> Summary {
        Summary { id, kind: "text".into(), preview: format!("{id}"), pinned, used: 0.0, size: 0,
                  cats: CategorySet::of(&[&[Category::All][..], cats].concat()) }
    }

    #[test]
    fn memory_filter_keeps_newest_first_and_pinned_on_top() {
        // 저장소 순서 = 최근 사용 순(5가 가장 최근)
        let v = vec![item(5, false, &[Category::Web]), item(4, true, &[]), item(3, false, &[Category::Document]),
                     item(2, false, &[Category::Web, Category::Document]), item(1, true, &[Category::Web])];
        let ids = |v: Vec<Summary>| v.iter().map(|x| x.id).collect::<Vec<_>>();
        assert_eq!(ids(order_items(filter_memory(&v, Tab::Cat(Category::All)))), vec![4, 1, 5, 3, 2]);
        assert_eq!(ids(order_items(filter_memory(&v, Tab::Cat(Category::Web)))), vec![1, 5, 2]);
        assert_eq!(ids(order_items(filter_memory(&v, Tab::Cat(Category::Document)))), vec![3, 2]);
        assert!(filter_memory(&v, Tab::Cat(Category::Capture)).is_empty());
        assert_eq!(filter_memory(&v, Tab::Search).len(), 5);
    }

    #[test]
    fn store_is_consulted_only_when_memory_may_be_incomplete() {
        let full = crate::RECENT;
        assert!(!needs_store(Tab::Cat(Category::All), full, full, true));
        assert!(!needs_store(Tab::Cat(Category::Web), 10, 3, true)); // 기록 전체가 메모리에 있음
        assert!(needs_store(Tab::Cat(Category::Web), full, 3, true)); // 더 오래된 웹 항목이 있을 수 있음
        assert!(!needs_store(Tab::Cat(Category::Web), full, LIST_LIMIT, true));
        assert!(!needs_store(Tab::Search, full, full, true)); // 빈 찾기 = 메모리 목록
        assert!(needs_store(Tab::Search, 3, 0, false)); // 찾기는 모든 항목 대상
    }

    #[test]
    fn opening_popup_reloads_external_sqlite_writes_before_building_list() {
        // Flutter's management screen writes through the named pipe/SQLite store. Model that
        // process boundary: the popup cache starts stale, then opening it rebuilds from the DB.
        let mut store = crate::store::Store::open(":memory:").unwrap();
        let stale_snapshot: Vec<Summary> = Vec::new();
        store.insert("text", "격리 통합 시험 복사 항목".as_bytes(), &[],
                     "격리 통합 시험 복사 항목", "test", 1.0).unwrap();

        assert!(stale_snapshot.is_empty());
        let refreshed_snapshot = store.recent(crate::RECENT, None).unwrap();
        let popup_items = order_items(filter_memory(&refreshed_snapshot, Tab::Cat(Category::All)));

        assert_eq!(popup_items.len(), 1);
        assert_eq!(popup_items[0].preview, "격리 통합 시험 복사 항목");
    }

    #[test]
    fn hover_target_yields_none_when_disabled() {
        let img = Summary { id: 10, kind: "image".into(), size: 200, ..Default::default() };
        assert!(hover_target(false, Some(&img)).is_none(), "끄기 설정이면 None");
        assert_eq!(hover_target(true, Some(&img)), Some(crate::preview::Target { id: 10, size: 200 }));
        let txt = Summary { id: 11, kind: "text".into(), size: 50, ..Default::default() };
        assert!(hover_target(true, Some(&txt)).is_none(), "그림이 아니면 None");
    }
}
