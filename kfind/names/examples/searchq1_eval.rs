//! SEARCHQ1: 합성 업무 문서 말뭉치(`scripts/searchq1_corpus.py`)로 파일명·본문·위계 검색 적중률을 잰다.
//!
//! - 파일명: `docs.tsv`의 폴더·이름으로 메모리 안 이름 색인을 만들고 `parse` → `search`(관련도 순, 상위 1000).
//! - 본문: `sents.tsv`의 문장(위계 포함)으로 임시 폴더에 kfind-core 색인을 만들고 퀵몽땅검색과 같은 꼴
//!   (`search_groups_by`, 붙여 쓴 검색어 나누기 기본값, 전부)으로 찾는다.
//! - 위계: 같은 본문 색인에서 `Order::Hierarchy`(비교용으로 `Order::Relevance`도 `hier-rel`로 적는다).
//!
//! 지표(질의마다): top1 = 첫 결과가 정답, top5 = 상위 5건 안에 정답, 재현율 = 결과에 든 정답 수 / 정답 수.
//! 출력: 표준 출력에 유형·엔진별 표(마크다운), `--out` 파일에 질의별 줄(TSV).
//!
//! cargo run --release --example searchq1_eval -- <말뭉치 폴더> <색인 임시 폴더> [--out 결과.tsv]
use std::collections::{BTreeMap, HashMap, HashSet};
use std::path::PathBuf;
use std::time::Instant;

use kfind_core::{Index, Order, SearchOptions, Sentence, Writer, WriterOptions};
use kfind_names::query::{Options, search};
use kfind_names::{Builder, parse};

fn read_rows(path: &PathBuf) -> Vec<Vec<String>> {
    std::fs::read_to_string(path)
        .unwrap_or_else(|e| panic!("{}: {e}", path.display()))
        .lines()
        .filter(|l| !l.is_empty() && !l.starts_with('#'))
        .map(|l| l.split('\t').map(str::to_string).collect())
        .collect()
}

#[derive(Default, Clone)]
struct Score {
    n: usize,
    top1: usize,
    top5: usize,
    recall: f64,
    zero: usize,
    ms: f64,
}

fn score(ranked: &[u64], gold: &HashSet<u64>) -> (bool, bool, f64, Option<usize>) {
    let first = ranked.iter().position(|d| gold.contains(d));
    let found = ranked.iter().filter(|d| gold.contains(d)).count();
    (first == Some(0), first.is_some_and(|r| r < 5), found as f64 / gold.len() as f64, first)
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let corpus = PathBuf::from(args.first().expect("말뭉치 폴더"));
    let index_dir = PathBuf::from(args.get(1).expect("색인 임시 폴더"));
    let out = args.iter().position(|a| a == "--out").map(|i| PathBuf::from(&args[i + 1]));

    // ── 파일명 색인 ──
    let docs = read_rows(&corpus.join("docs.tsv"));
    let mut b = Builder::new();
    b.add_volume("C:", 5);
    let mut dirs: HashMap<String, u64> = HashMap::new();
    let mut next = 100u64;
    for r in &docs {
        let mut parent = 5u64;
        let mut path = String::new();
        for part in r[1].split('/') {
            path.push('/');
            path.push_str(part);
            parent = *dirs.entry(path.clone()).or_insert_with(|| {
                next += 1;
                b.push(0, next, parent, part, 0x10);
                next
            });
        }
        next += 1;
        b.push(0, next, parent, &r[2], 0x20);
    }
    let names = b.finish();
    let v = names.view();
    // 색인 번호 → 문서 번호(이름으로 되찾는다: 이름은 폴더 안에서 겹치지 않는다).
    let mut by_path: HashMap<String, u64> = HashMap::new();
    for r in &docs {
        by_path.insert(format!("C:\\{}\\{}", r[1].replace('/', "\\"), r[2]), r[0].parse().unwrap());
    }

    // ── 본문 색인 ──
    let _ = std::fs::remove_dir_all(&index_dir);
    std::fs::create_dir_all(&index_dir).unwrap();
    let mut w = Writer::create(&index_dir, WriterOptions::default()).unwrap();
    let mut by_doc: BTreeMap<u64, Vec<(u32, u8, String)>> = BTreeMap::new();
    for r in read_rows(&corpus.join("sents.tsv")) {
        by_doc.entry(r[0].parse().unwrap()).or_default().push((r[1].parse().unwrap(), r[2].parse().unwrap(), r[3].clone()));
    }
    for (id, sents) in &by_doc {
        let s: Vec<Sentence> = sents.iter().map(|(p, l, t)| Sentence { para: *p, level: *l, text: t }).collect();
        w.add_document(*id, 20260101, &s).unwrap();
    }
    w.commit().unwrap();
    drop(w);
    let index = Index::open(&index_dir).unwrap();

    let mut table: BTreeMap<(String, String), Score> = BTreeMap::new();
    let mut lines = vec!["qid\ttype\tengine\tquery\tgold\tfirst_rank\ttop1\ttop5\trecall\ttotal\tms".to_string()];
    let queries = read_rows(&corpus.join("queries.tsv"));
    let mut order_types: Vec<String> = Vec::new();
    for r in &queries {
        let (qid, ty, engine, text) = (&r[0], &r[1], &r[2], &r[3]);
        if !order_types.contains(ty) {
            order_types.push(ty.clone());
        }
        let gold: HashSet<u64> = r[4].split(',').map(|s| s.parse().unwrap()).collect();
        let runs: Vec<(&str, Option<Order>)> = match engine.as_str() {
            "name" => vec![("name", None)],
            "body" => vec![("body", Some(Order::Relevance))],
            _ => vec![("hier", Some(Order::Hierarchy)), ("hier-rel", Some(Order::Relevance))],
        };
        for (label, order) in runs {
            let t = Instant::now();
            let (ranked, total): (Vec<u64>, usize) = match order {
                None => {
                    let q = parse(text);
                    let opts = Options { limit: 1000, ..Options::default() };
                    match search(&v, &q, &opts) {
                        Ok(res) => {
                            let ids = res.top.iter().filter_map(|&i| by_path.get(&v.full_path(i)).copied()).collect();
                            (ids, res.total)
                        }
                        Err(_) => (Vec::new(), 0),
                    }
                }
                Some(o) => {
                    let opts = SearchOptions { top: 0, refs_per_doc: 0, ..SearchOptions::default() };
                    match index.search_groups_by(text, &opts, o) {
                        Ok(res) => (res.hits.iter().map(|h| h.doc_id).collect(), res.total_docs),
                        Err(_) => (Vec::new(), 0),
                    }
                }
            };
            let ms = t.elapsed().as_secs_f64() * 1000.0;
            let (t1, t5, rec, first) = score(&ranked, &gold);
            let s = table.entry((ty.clone(), label.to_string())).or_default();
            s.n += 1;
            s.top1 += t1 as usize;
            s.top5 += t5 as usize;
            s.recall += rec;
            s.zero += ranked.is_empty() as usize;
            s.ms += ms;
            lines.push(format!(
                "{qid}\t{ty}\t{label}\t{text}\t{}\t{}\t{}\t{}\t{rec:.3}\t{total}\t{ms:.3}",
                gold.len(),
                first.map_or("-".to_string(), |f| (f + 1).to_string()),
                t1 as u8,
                t5 as u8
            ));
        }
    }
    if let Some(p) = out {
        std::fs::write(&p, lines.join("\n") + "\n").unwrap();
    }
    println!("docs={} queries={}", docs.len(), queries.len());
    println!("| 유형 | 엔진 | 질의 수 | top1 | top5 | 재현율 | 0건 | 평균 ms |");
    println!("|---|---|---:|---:|---:|---:|---:|---:|");
    let mut totals: BTreeMap<String, Score> = BTreeMap::new();
    for ty in &order_types {
        for ((t, e), s) in &table {
            if t != ty {
                continue;
            }
            let n = s.n as f64;
            println!(
                "| {t} | {e} | {} | {:.1}% | {:.1}% | {:.1}% | {} | {:.2} |",
                s.n,
                100.0 * s.top1 as f64 / n,
                100.0 * s.top5 as f64 / n,
                100.0 * s.recall / n,
                s.zero,
                s.ms / n
            );
            let a = totals.entry(e.clone()).or_default();
            a.n += s.n;
            a.top1 += s.top1;
            a.top5 += s.top5;
            a.recall += s.recall;
            a.zero += s.zero;
            a.ms += s.ms;
        }
    }
    for (e, s) in &totals {
        let n = s.n as f64;
        println!(
            "| **전체** | {e} | {} | {:.1}% | {:.1}% | {:.1}% | {} | {:.2} |",
            s.n,
            100.0 * s.top1 as f64 / n,
            100.0 * s.top5 as f64 / n,
            100.0 * s.recall / n,
            s.zero,
            s.ms / n
        );
    }
}
