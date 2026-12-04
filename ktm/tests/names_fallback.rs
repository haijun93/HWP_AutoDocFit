//! SEARCHDEC1: 퀵몽땅검색 창의 '파일명 먼저' 모드와 파일명 원천 실패 때의 위계·본문 표시.
//! 합성 줄만 쓰는 가짜 원천으로 `unified::collect_opts`의 호출 순서와 결과 단을 본다(창·파이프 없음).
use ktm::backend::unified::{self, CollectOptions, SessionState};
use ktm::backend::{Answer, Row};
use ktm::tm_state::ResultKind;
use std::sync::atomic::AtomicBool;

fn row(path: &str, level: u8) -> Row {
    Row { path: path.into(), name: path.rsplit('\\').next().unwrap().into(), level, ..Row::default() }
}

/// 원천: 파일명 `names`건(실패면 Err), 위계 문서 1건(위계 0 문장), 본문 문서 1건(위계 8 문장).
fn fetch(names: Result<usize, &'static str>, calls: &mut Vec<(ResultKind, usize)>, kind: ResultKind, top: usize)
    -> Result<Answer, String> {
    calls.push((kind, top));
    let rows = match kind {
        ResultKind::Names => {
            let n = names.map_err(str::to_owned)?;
            (0..n).map(|i| row(&format!("Z:\\합성\\예산 {i}.hwpx"), 8)).collect()
        }
        // 본문 색인의 위계·본문 질의는 같은 일치 집합을 준다(수집기가 위계 단을 거른다).
        _ => vec![row("Z:\\합성\\상반기 보고.hwpx", 0), row("Z:\\합성\\회의 결과.txt", 8)],
    };
    Ok(Answer { rows, ..Answer::default() })
}

fn run(options: CollectOptions, names: Result<usize, &'static str>)
    -> (unified::Session, Vec<(ResultKind, usize)>, Vec<(ResultKind, bool)>) {
    let mut calls = Vec::new();
    let mut published = Vec::new();
    let session = unified::collect_opts(80, &AtomicBool::new(false), options,
        |kind, top| fetch(names, &mut calls, kind, top),
        |s| published.push((s.completed, s.final_part))).unwrap();
    (session, calls, published)
}

const NAMES_FIRST: CollectOptions = CollectOptions { keep_lower_without_names: true, names_first: true };

#[test]
fn names_first_shows_only_file_names_when_there_are_some() {
    let (session, calls, published) = run(NAMES_FIRST, Ok(3));
    assert_eq!(session.totals(), [3, 0, 0]);
    assert_eq!(session.state, SessionState::Ready);
    // 위계·본문은 묻지 않는다(첫 화면이 느려지지 않는다).
    assert_eq!(calls, [(ResultKind::Names, 20), (ResultKind::Names, 0)]);
    assert_eq!(published.last(), Some(&(ResultKind::Names, true)), "파일명 전수로 끝낸다");
}

#[test]
fn names_first_continues_with_hierarchy_and_body_when_names_are_empty() {
    let (session, calls, published) = run(NAMES_FIRST, Ok(0));
    assert_eq!(session.totals(), [0, 1, 1]);
    assert_eq!(session.state, SessionState::Ready);
    assert_eq!(calls, [(ResultKind::Names, 20), (ResultKind::Names, 0), (ResultKind::Hierarchy, 0), (ResultKind::Body, 0)]);
    assert_eq!(published.last(), Some(&(ResultKind::Body, true)));
}

#[test]
fn names_first_continues_when_the_name_source_fails() {
    let (session, calls, _) = run(NAMES_FIRST, Err("검색 서비스에 연결할 수 없습니다"));
    assert_eq!(session.totals(), [0, 1, 1]);
    assert_eq!(session.state, SessionState::Incomplete);
    assert!(session.errors[0].starts_with("파일명"), "{:?}", session.errors);
    assert_eq!(calls.len(), 4);
}

/// 기본 켬(통합)의 창 경로: 파일명 원천이 실패해도 위계·본문을 보인다(앱 통합 보기와 같은 안전 경로).
#[test]
fn window_unified_path_keeps_lower_tiers_when_names_fail() {
    let options = unified::window_options(false);
    assert_eq!(options, CollectOptions { keep_lower_without_names: true, names_first: false });
    let (session, _, _) = run(options, Err("names index unavailable (building)"));
    assert_eq!(session.totals(), [0, 1, 1]);
    assert_eq!(session.state, SessionState::Incomplete);
    // 통합 켬은 파일명이 있어도 세 단을 모두 찾는다(지금처럼).
    let (session, calls, _) = run(options, Ok(2));
    assert_eq!(session.totals(), [2, 1, 1]);
    assert_eq!(calls.len(), 4);
    assert_eq!(unified::window_options(true), NAMES_FIRST);
}

/// 옛 API(`collect`)의 뜻은 그대로: 상위 원천 실패 때 아래 단을 확정하지 않는다.
#[test]
fn plain_collect_still_stops_after_a_failed_name_source() {
    let mut calls = Vec::new();
    let session = unified::collect(80, &AtomicBool::new(false),
        |kind, top| fetch(Err("x"), &mut calls, kind, top), |_| {}).unwrap();
    assert_eq!(session.totals(), [0, 0, 0]);
}
