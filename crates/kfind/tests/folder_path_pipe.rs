//! FOLDERQ1: 색인 서비스의 파일명 질의가 폴더 이름도 함께 찾는다(경로 일치, 이름 일치 뒤). 임시 폴더의 합성 파일만 쓴다.
use kfind::pipe::{Handler, decode};
use serde_json::{Value, json};
use std::time::{Duration, Instant};

fn names(result: &Value) -> Vec<(String, bool, bool)> {
    result["items"]
        .as_array()
        .unwrap()
        .iter()
        .map(|i| (i["name"].as_str().unwrap().to_owned(), i["is_dir"] == true, i["path_match"] == true))
        .collect()
}

#[test]
fn names_query_matches_folder_and_file_words_together() {
    let index = tempfile::tempdir().unwrap();
    let data = tempfile::tempdir().unwrap();
    let root = data.path();
    std::fs::create_dir_all(root.join("예산").join("회의")).unwrap();
    std::fs::create_dir_all(root.join("모음")).unwrap();
    std::fs::write(root.join("예산").join("2026 보고서.txt"), "").unwrap();
    std::fs::write(root.join("예산").join("집행.txt"), "").unwrap();
    std::fs::write(root.join("예산").join("회의").join("결과 보고.txt"), "").unwrap();
    std::fs::write(root.join("모음").join("예산 보고서.txt"), "").unwrap();
    let handler = Handler::new(index.path().into());
    let call = |value| handler.handle("S-1-5-21-7", decode(&serde_json::to_vec(&value).unwrap()).unwrap());
    call(json!({"command":"names_build","roots":[root]})).unwrap();
    let start = Instant::now();
    while call(json!({"command":"names_status"})).unwrap()["state"] != "ready" {
        assert!(start.elapsed() < Duration::from_secs(30));
        std::thread::sleep(Duration::from_millis(10));
    }
    let r = call(json!({"command":"names_query","id":1,"text":"예산 보고 file:","limit":50})).unwrap();
    let got = names(&r);
    assert_eq!(r["total"], 3);
    assert_eq!(got[0], ("예산 보고서.txt".to_owned(), false, false));
    let mut tail: Vec<_> = got[1..].to_vec();
    tail.sort();
    assert_eq!(tail, [("2026 보고서.txt".to_owned(), false, true), ("결과 보고.txt".to_owned(), false, true)]);
    // 폴더 결과에는 안의 파일 수(하위 폴더 포함)가 붙는다.
    let r = call(json!({"command":"names_query","id":2,"text":"예산 folder:","limit":50})).unwrap();
    let dirs = r["items"].as_array().unwrap();
    assert_eq!(dirs[0]["name"], "예산");
    assert_eq!(dirs[0]["files"], 3);
    assert!(dirs.iter().any(|d| d["name"] == "회의" && d["path_match"] == true && d["files"] == 1), "{dirs:?}");
    // 전수 조회도 이름 일치 + 경로 일치를 모두 담는다(total == items).
    let s = call(json!({"command":"names_snapshot","id":3,"text":"예산","related":false})).unwrap();
    assert_eq!(s["complete"], true);
    assert_eq!(s["total"].as_u64().unwrap() as usize, s["items"].as_array().unwrap().len());
    let snap = names(&s);
    let first_path = snap.iter().position(|x| x.2).unwrap();
    assert!(snap[..first_path].iter().all(|x| !x.2) && snap[first_path..].iter().all(|x| x.2), "{snap:?}");
    assert!(snap.contains(&("집행.txt".to_owned(), false, true)), "{snap:?}");
}
