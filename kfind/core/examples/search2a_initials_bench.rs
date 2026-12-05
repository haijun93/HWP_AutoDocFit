//! SEARCH2A: 본문·위계 초성 검색 비용 측정(합성 자료만).
//!
//! 어휘가 다양한 합성 문서(기본 30,000문서 × 12문장, 합성 낱말 약 20만 개 + 업무 낱말)를 만들어
//! - 색인 크기(초성 검색은 색인을 바꾸지 않으므로 켬/끔이 같은 색인을 쓴다 — 크기 증가 0을 확인)
//! - 어절 사전 낱말 수
//! - 질의 p50·최대(초성 켬/끔 번갈아 `rounds`회): 초성 무늬 질의, 초성이 없는 기존 질의
//! 를 적는다.
//! cargo run --release --example search2a_initials_bench -- <임시 폴더> [문서 수] [반복]
use kfind_core::{Index, Order, SearchOptions, Sentence, Writer, WriterOptions};
use std::time::Instant;

struct Rng(u64);
impl Rng {
    fn next(&mut self) -> u64 {
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 7;
        self.0 ^= self.0 << 17;
        self.0
    }
    fn pick(&mut self, n: usize) -> usize {
        (self.next() % n as u64) as usize
    }
}

fn syllable(r: &mut Rng) -> char {
    // 흔한 초성·중성 위주의 완성형 음절.
    let cho = [0, 2, 3, 5, 6, 7, 9, 11, 12, 14, 16, 17, 18][r.pick(13)];
    let jung = [0, 4, 8, 13, 18, 20, 1, 6][r.pick(8)];
    let jong = [0, 0, 0, 4, 8, 16, 21][r.pick(7)];
    char::from_u32(0xAC00 + (cho * 21 + jung) * 28 + jong).unwrap()
}

const WORK: &[&str] = &[
    "보고서", "보건소", "예산집행", "공영주차장", "무더위쉼터", "주민참여예산", "도시재생", "전통시장", "확충", "계획",
    "추진", "현황", "결과", "운영", "점검", "협의", "확보", "지원", "사업", "개선",
];
const TAILS: &[&str] = &["", "", "", "을", "를", "의", "에", "은", "는", "과", "으로", "에서"];

fn p50(v: &mut [f64]) -> (f64, f64) {
    v.sort_by(|a, b| a.partial_cmp(b).unwrap());
    (v[v.len() / 2], *v.last().unwrap())
}

fn dir_size(p: &std::path::Path) -> u64 {
    std::fs::read_dir(p).unwrap().filter_map(|e| e.ok()).map(|e| e.metadata().map(|m| m.len()).unwrap_or(0)).sum()
}

fn main() {
    let mut args = std::env::args().skip(1);
    let dir = std::path::PathBuf::from(args.next().expect("임시 폴더"));
    let n_docs: usize = args.next().and_then(|s| s.parse().ok()).unwrap_or(30_000);
    let rounds: usize = args.next().and_then(|s| s.parse().ok()).unwrap_or(21);
    let mut r = Rng(0x2026_1205);
    let vocab: Vec<String> = (0..200_000).map(|_| (0..2 + r.pick(3)).map(|_| syllable(&mut r)).collect()).collect();
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).unwrap();
    let t = Instant::now();
    let mut w = Writer::create(&dir, WriterOptions::default()).unwrap();
    for d in 0..n_docs {
        let texts: Vec<String> = (0..12)
            .map(|_| {
                (0..6)
                    .map(|_| {
                        let base = if r.pick(5) == 0 { WORK[r.pick(WORK.len())].to_owned() } else { vocab[r.pick(vocab.len())].clone() };
                        base + TAILS[r.pick(TAILS.len())]
                    })
                    .collect::<Vec<_>>()
                    .join(" ")
            })
            .collect();
        let s: Vec<Sentence> = texts
            .iter()
            .enumerate()
            .map(|(p, t)| Sentence { para: p as u32, level: if p % 4 == 0 { 1 } else { 8 }, text: t })
            .collect();
        w.add_document(d as u64 + 1, 20260101, &s).unwrap();
    }
    w.commit().unwrap();
    drop(w);
    println!("색인 만들기 {:.1}s, 색인 크기 {} 바이트(초성 켬/끔 같은 색인)", t.elapsed().as_secs_f64(), dir_size(&dir));
    let index = Index::open(&dir).unwrap();
    // 어절 사전 낱말 수: 모든 음절 초성 'ㅇ'·'ㄱ'… 대신 2글자 무늬 하나의 구간 수로 대신하지 않고, 상한 없이 센다.
    println!("| 질의 | 문서 수 끔 → 켬 | 구간 수 | p50 끔 | p50 켬 | 최대 켬 |");
    println!("|---|---|---:|---:|---:|---:|");
    for q in ["ㅂㄱㅅ", "보고ㅅ", "ㄱㅇㅈㅊㅈ", "ㅇㅅㅈㅎ", "ㅁㄷㅇㅅㅌ", "ㅂㄱㅅ 운영", "ㄱㄱ", "보고서", "예산집행", "공영주차장 확충", "없는낱말"] {
        let (mut off, mut on) = (Vec::new(), Vec::new());
        let (mut n_off, mut n_on, mut spans) = (0, 0, 0);
        for _ in 0..rounds {
            for initials in [false, true] {
                let opts = SearchOptions { top: 0, initials, refs_per_doc: 1, ..SearchOptions::default() };
                let t = Instant::now();
                let res = index.search_by(q, &opts, Order::Hierarchy).unwrap();
                let ms = t.elapsed().as_secs_f64() * 1000.0;
                if initials {
                    on.push(ms);
                    n_on = res.total_docs;
                    spans = res.words.iter().filter_map(|w| w.alts.as_ref()).map(Vec::len).sum();
                } else {
                    off.push(ms);
                    n_off = res.total_docs;
                }
            }
        }
        let (a, _) = p50(&mut off);
        let (b, m) = p50(&mut on);
        println!("| `{q}` | {n_off} → {n_on} | {spans} | {a:.2} | {b:.2} | {m:.2} |");
    }
    let _ = std::fs::remove_dir_all(&dir);
}
