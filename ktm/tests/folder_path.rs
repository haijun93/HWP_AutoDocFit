//! FOLDERQ1: 파일명 경로 일치와 SEARCHQ3 넓히기가 함께 있을 때의 순서(합성 줄만).
use ktm::backend::Row;
use ktm::backend::unified::{append_before_path_matches, name_matches};

fn row(path: &str, path_match: bool) -> Row {
    Row { path: path.into(), name: path.rsplit('\\').next().unwrap().into(), path_match, ..Row::default() }
}

fn paths(rows: &[Row]) -> Vec<&str> {
    rows.iter().map(|r| r.path.as_str()).collect()
}

#[test]
fn variant_name_matches_go_before_path_matches() {
    let mut rows = vec![row("C:\\a\\계획안.hwp", false), row("C:\\계획안 폴더\\메모.txt", true)];
    assert_eq!(name_matches(&rows), 1);
    let more = vec![
        row("C:\\a\\계획案.hwp", false),
        row("C:\\A\\계획안.HWP", false),
        row("C:\\계획案 폴더\\표.xlsx", true),
        row("C:\\계획안 폴더\\메모.txt", true),
    ];
    append_before_path_matches(&mut rows, more, 0);
    assert_eq!(paths(&rows), [
        "C:\\a\\계획안.hwp",
        "C:\\a\\계획案.hwp",
        "C:\\계획안 폴더\\메모.txt",
        "C:\\계획案 폴더\\표.xlsx",
    ]);
}

#[test]
fn without_path_matches_it_is_the_old_append() {
    let mut rows = vec![row("C:\\x\\1.hwp", false)];
    append_before_path_matches(&mut rows, vec![row("C:\\x\\2.hwp", false), row("C:\\x\\3.hwp", false)], 2);
    assert_eq!(paths(&rows), ["C:\\x\\1.hwp", "C:\\x\\2.hwp"]);
}
