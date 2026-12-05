//! SEARCH2A: '나뉜 일치'(이름·폴더 + 위계·본문) 계산 비용. 합성 자료만 쓴다.
//!
//! 합성 문서 N개(기본 30,000, 폴더 300개 × 100문서)의 본문 색인과 문서 표를 새 폴더에 만들고, 질의마다
//! - 위계 전수 조회(`search_snapshot`, 통합 보기의 위계 단과 같음)
//! - 나뉜 일치 계산(`split_matches`, 통합 보기가 위계 단에서 한 번 더 하는 일)
//! 의 p50·최대(반복 `rounds`회)와 나뉜 일치 수를 적는다.
//! cargo run --release --example search2a_split_bench -- NEW_DIR [문서 수] [반복]
use kfind_core::{Sentence, Writer, WriterOptions};
use ktm::backend::Backend;
use ktm::tm_state::MatchMode;
use serde_json::json;
use std::time::Instant;

const TOPICS: &[&str] = &["주차장", "보건소", "도서관", "체육관", "공원", "하천", "도로", "청사", "복지관", "시장"];
const ACTS: &[&str] = &["확충", "운영", "점검", "정비", "개선", "설계", "보수", "지원", "조성", "평가"];
const KINDS: &[&str] = &["계획", "결과", "보고", "현황", "검토"];

fn p50(v: &mut [f64]) -> (f64, f64) {
    v.sort_by(f64::total_cmp);
    (v[v.len() / 2], v[v.len() - 1])
}

fn main() -> Result<(), String> {
    let mut args = std::env::args().skip(1);
    let root = std::path::PathBuf::from(args.next().ok_or("NEW_DIR [문서 수] [반복]")?);
    let n: usize = args.next().and_then(|s| s.parse().ok()).unwrap_or(30_000);
    let rounds: usize = args.next().and_then(|s| s.parse().ok()).unwrap_or(11);
    if root.exists() {
        return Err("새 폴더를 주세요".into());
    }
    std::fs::create_dir_all(&root).map_err(|e| e.to_string())?;
    let mut writer = Writer::open(&root, WriterOptions::default()).map_err(|e| e.to_string())?;
    let mut table = String::new();
    let t = Instant::now();
    for i in 0..n {
        let (topic, act, kind) = (TOPICS[i % 10], ACTS[(i / 10) % 10], KINDS[(i / 100) % 5]);
        let folder = format!(r"Z:\업무\{} {}\{}", TOPICS[(i / 100) % 10], KINDS[(i / 1000) % 5], i / 100);
        let name = format!("{topic} {act} {kind} {i:05}.hwp");
        let texts = [
            format!("{} {} 추진 {}", TOPICS[(i + 3) % 10], ACTS[(i + 7) % 10], KINDS[(i + 1) % 5]),
            format!("□ {} 현황", TOPICS[(i + 5) % 10]),
            format!("공영{} {}곳을 새로 짓는다.", TOPICS[(i + 1) % 10], i % 7),
            format!("예산 {}백만 원을 집행한다.", i % 900),
            format!("관계 부서와 {} 일정을 협의한다.", ACTS[(i + 2) % 10]),
        ];
        let s: Vec<Sentence> = texts
            .iter()
            .enumerate()
            .map(|(p, t)| Sentence { para: p as u32, level: if p == 0 { 0 } else if p == 1 { 4 } else { 8 }, text: t })
            .collect();
        writer.add_document(i as u64 + 1, 20260101 + (i % 300) as i64, &s).map_err(|e| e.to_string())?;
        table.push_str(&format!("{}\n", json!({"op":"put","key":format!("s2a:{i}"),"id":i + 1,"meta":{"path":format!(r"{folder}\{name}")}})));
    }
    writer.commit().map_err(|e| e.to_string())?;
    drop(writer);
    std::fs::write(root.join("doctable.jsonl"), table).map_err(|e| e.to_string())?;
    println!("문서 {n}개 색인 {:.1}s", t.elapsed().as_secs_f64());
    let mut backend = Backend::open_readonly(&root)?;
    backend.set_initials(true);
    println!("| 질의 | 위계 전수 문서 | 나뉜 일치(이름+위계 / 이름+본문) | 위계 전수 p50 / 최대 ms | 나뉜 일치 p50 / 최대 ms |");
    println!("|---|---:|---|---|---|");
    for q in ["공영주차장 확충", "주차장 확충", "보건소 설계 계획", "예산 집행", "도서관 공원", "없는낱말 확충", "확충"] {
        let (mut a, mut b) = (Vec::new(), Vec::new());
        let (mut docs, mut split) = (0, (0, 0));
        for _ in 0..rounds {
            let t = Instant::now();
            let r = backend.search_snapshot(q, true, None, None, None, MatchMode::AllTerms, None, true)?;
            a.push(t.elapsed().as_secs_f64() * 1000.0);
            docs = r.rows.len();
            let t = Instant::now();
            let s = backend.split_matches(q, None, None, None, None)?;
            b.push(t.elapsed().as_secs_f64() * 1000.0);
            split = (s.hierarchy.len(), s.body.len());
        }
        let ((pa, ma), (pb, mb)) = (p50(&mut a), p50(&mut b));
        println!("| `{q}` | {docs} | {} / {} | {pa:.2} / {ma:.2} | {pb:.2} / {mb:.2} |", split.0, split.1);
    }
    let _ = std::fs::remove_dir_all(&root);
    Ok(())
}
