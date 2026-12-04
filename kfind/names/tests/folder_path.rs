//! FOLDERQ1: 경로 일치(폴더 이름 + 파일 이름)가 실시간 변경(새 항목·폴더 이름 바꿈·옮김)·정렬·상한·제외 폴더에서도
//! 부모 사슬로 센 정답과 같은지 본다. 합성 항목만 쓴다.
use kfind_names::query::{Options, PATH_LIMIT, Searcher, Sort, hits, parse_groups};
use kfind_names::{Builder, Names};

fn build() -> Names {
    let mut b = Builder::new();
    let vol = b.add_volume("Z:\\synthetic", 5);
    let t = 134_000_000_000_000_000;
    b.push_meta(vol, 10, 5, "예산", 0x10, u64::MAX, t);
    b.push_meta(vol, 11, 10, "2026 보고서.hwp", 32, 300, t);
    b.push_meta(vol, 12, 10, "회의", 0x10, u64::MAX, t);
    b.push_meta(vol, 13, 12, "결과 보고.hwp", 32, 100, t + 10);
    b.push_meta(vol, 20, 5, "기타", 0x10, u64::MAX, t);
    b.push_meta(vol, 21, 20, "메모 보고.txt", 32, 200, t + 20);
    b.push_meta(vol, 22, 5, "예산 보고서.hwp", 32, 50, t);
    b.finish()
}

fn ask(names: &Names, text: &str, opts: &Options) -> (usize, Vec<String>, Vec<String>) {
    let v = names.view();
    let r = Searcher::new().search_groups(&v, names.generation(), &parse_groups(text), opts).unwrap();
    let paths: Vec<String> = hits(&v, &r.top).iter().map(|h| format!("{}\\{}", h.dir, h.name)).collect();
    let via: Vec<String> = hits(&v, &r.via_path).iter().map(|h| format!("{}\\{}", h.dir, h.name)).collect();
    (r.total, paths, via)
}

fn on() -> Options {
    Options { match_path: true, ..Options::default() }
}

#[test]
fn path_matches_follow_name_matches_and_report_via_path() {
    let names = build();
    let (total, got, via) = ask(&names, "예산 보고", &on());
    assert_eq!(total, 3);
    assert_eq!(got[0], "Z:\\synthetic\\예산 보고서.hwp");
    let mut tail = got[1..].to_vec();
    tail.sort();
    assert_eq!(tail, ["Z:\\synthetic\\예산\\2026 보고서.hwp", "Z:\\synthetic\\예산\\회의\\결과 보고.hwp"]);
    let mut via = via;
    via.sort();
    assert_eq!(via, tail);
    // 끄면 예전과 같다.
    let (total, got, via) = ask(&names, "예산 보고", &Options::default());
    assert_eq!((total, got, via.len()), (1, vec!["Z:\\synthetic\\예산 보고서.hwp".to_owned()], 0));
}

#[test]
fn limit_sort_and_path_limit() {
    let names = build();
    // 상위 1건을 이름 일치가 채우면 경로 일치는 세지 않는다(보이지 않으므로). 2건이면 하나가 붙고 모두 센다.
    let (total, got, via) = ask(&names, "예산 보고", &Options { limit: 1, ..on() });
    assert_eq!((total, got.len(), via.len()), (1, 1, 0));
    let (total, got, via) = ask(&names, "예산 보고", &Options { limit: 2, ..on() });
    assert_eq!((total, got.len(), via.len()), (3, 2, 1));
    // 크기 순(큰 것 먼저)에서도 경로 일치는 이름 일치 뒤, 그 안에서는 크기 순이다.
    let (_, got, _) = ask(&names, "예산 보고", &Options { sort: Sort::Size, ..on() });
    assert_eq!(got, [
        "Z:\\synthetic\\예산 보고서.hwp",
        "Z:\\synthetic\\예산\\2026 보고서.hwp",
        "Z:\\synthetic\\예산\\회의\\결과 보고.hwp",
    ]);
    // 경로 일치 상한.
    let (total, got, _) = ask(&names, "예산 보고", &Options { path_limit: 1, ..on() });
    assert_eq!((total, got.len()), (2, 2));
    assert_eq!(PATH_LIMIT, 10_000);
    // 묶음이 2개 이상이면 경로 일치를 하지 않는다.
    let (total, _, _) = ask(&names, "예산; 보고", &on());
    assert_eq!(total, 1);
}

#[test]
fn live_changes_use_the_parent_chain() {
    let mut names = build();
    // 새 항목(덧붙인 구간)과 새 폴더.
    names.upsert(0, 30, 20, "예산 메모.txt", 32);
    names.upsert(0, 31, 5, "2027 예산", 0x10);
    names.upsert(0, 32, 31, "편성 보고.hwp", 32);
    let (_, got, via) = ask(&names, "예산 보고", &on());
    assert!(got.contains(&"Z:\\synthetic\\2027 예산\\편성 보고.hwp".to_owned()), "{got:?}");
    assert_eq!(via.len(), 3, "{via:?}");
    // 폴더 이름을 바꾸면(옮김과 같은 처리) 그 아래 기본판 항목은 새 이름으로 맞는다.
    names.upsert(0, 10, 5, "결산", 0x10);
    let (_, got, _) = ask(&names, "예산 보고", &on());
    assert!(!got.iter().any(|p| p.contains("2026 보고서")), "{got:?}");
    let (_, got, _) = ask(&names, "결산 보고", &on());
    let mut got = got;
    got.sort();
    assert_eq!(got, ["Z:\\synthetic\\결산\\2026 보고서.hwp", "Z:\\synthetic\\결산\\회의\\결과 보고.hwp"]);
    // 폴더를 다른 폴더 아래로 옮기면 새 조상 이름으로 맞는다.
    names.upsert(0, 12, 20, "회의", 0x10);
    let (_, got, _) = ask(&names, "기타 결과", &on());
    assert_eq!(got, ["Z:\\synthetic\\기타\\회의\\결과 보고.hwp"]);
    let (_, got, _) = ask(&names, "결산 결과", &on());
    assert!(got.is_empty(), "{got:?}");
}

#[test]
fn denied_folders_stay_out() {
    let names = build();
    let v = names.view();
    let deny = vec![(0..v.len() as u32).find(|&i| v.name_of(i) == "회의").unwrap()];
    let (_, got, _) = ask(&names, "예산 보고", &Options { deny, ..on() });
    assert!(!got.iter().any(|p| p.contains("결과 보고")), "{got:?}");
}
