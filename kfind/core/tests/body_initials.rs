//! SEARCH2A: 본문·위계 초성 검색. 공용 사례표 `tests/fixtures/body_initials_cases.json`(Python 시험과 같은 표).
//! `SearchOptions::initials`를 켜면 초성 무늬 낱말을 색인 어절에서 찾은 구간 '또는'으로 찾고, 끄면 예전과 같다.
use kfind_core::{Index, SearchOptions, Sentence, Writer, WriterOptions};
use serde_json::Value;

fn cases() -> Value {
    let path = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../tests/fixtures/body_initials_cases.json");
    serde_json::from_str(&std::fs::read_to_string(path).unwrap()).unwrap()
}

fn build(name: &str, docs: &Value) -> Index {
    let dir = std::env::temp_dir().join(format!("kfind-search2a-{name}-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).unwrap();
    let mut w = Writer::create(&dir, WriterOptions::default()).unwrap();
    for doc in docs.as_array().unwrap() {
        let texts: Vec<(u8, String)> = doc["sentences"]
            .as_array()
            .unwrap()
            .iter()
            .map(|s| (s["level"].as_u64().unwrap() as u8, s["text"].as_str().unwrap().to_owned()))
            .collect();
        let s: Vec<Sentence> = texts.iter().enumerate().map(|(p, (l, t))| Sentence { para: p as u32, level: *l, text: t }).collect();
        w.add_document(doc["id"].as_u64().unwrap(), 20260101, &s).unwrap();
    }
    w.commit().unwrap();
    drop(w);
    Index::open(&dir).unwrap()
}

fn ids(index: &Index, q: &str, initials: bool) -> Vec<u64> {
    let opts = SearchOptions { top: 0, initials, ..SearchOptions::default() };
    let r = index.search(q, &opts).unwrap();
    let c = index.count(q, &opts).unwrap();
    assert_eq!((c.total_docs, c.total_sentences), (r.total_docs, r.total_sentences), "{q}: count 와 search 가 같아야 한다");
    let g = index.search_groups(q, &opts).unwrap();
    let mut gi: Vec<u64> = g.hits.iter().map(|h| h.doc_id).collect();
    let mut out: Vec<u64> = r.hits.iter().map(|h| h.doc_id).collect();
    gi.sort();
    out.sort();
    assert_eq!(gi, out, "{q}: 묶음 검색도 같아야 한다");
    out
}

#[test]
fn shared_span_cases() {
    for case in cases()["spans"].as_array().unwrap() {
        let pattern = kfind_core::initials::Pattern::new(&kfind_core::fold(case["pattern"].as_str().unwrap())).unwrap();
        let want: Vec<&str> = case["spans"].as_array().unwrap().iter().map(|s| s.as_str().unwrap()).collect();
        assert_eq!(pattern.spans(case["word"].as_str().unwrap()), want, "{case}");
    }
}

#[test]
fn shared_query_cases_on_and_off() {
    let cases = cases();
    let index = build("cases", &cases["docs"]);
    for case in cases["queries"].as_array().unwrap() {
        let q = case["query"].as_str().unwrap();
        let want = |k: &str| case[k].as_array().unwrap().iter().map(|v| v.as_u64().unwrap()).collect::<Vec<_>>();
        assert_eq!(ids(&index, q, true), want("on"), "켬: {q}");
        assert_eq!(ids(&index, q, false), want("off"), "끔: {q}");
    }
}

#[test]
fn initials_words_report_their_spans_for_highlighting() {
    let index = build("words", &cases()["docs"]);
    let opts = SearchOptions { top: 0, initials: true, ..SearchOptions::default() };
    let r = index.search("ㅂㄱㅅ", &opts).unwrap();
    assert_eq!(r.words[0].alts.as_deref(), Some(&["보건소".to_owned(), "보고서".to_owned()][..]));
    // 위계 순서: 위계 2 문장(보건소 운영 현황)이 일반 본문(보고서)보다 앞.
    let r = index.search_by("ㅂㄱㅅ", &opts, kfind_core::Order::Hierarchy).unwrap();
    assert_eq!(r.hits.iter().map(|h| h.doc_id).collect::<Vec<_>>(), [3, 2]);
}
