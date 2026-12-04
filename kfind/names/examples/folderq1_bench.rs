//! FOLDERQ1: 경로 일치(폴더 이름 + 파일 이름)를 켠 질의와 끈 질의(이전과 같은 경로)의 시간·결과 수·순간 메모리.
//!
//! 합성 폴더 나무: 뿌리 아래 `업무자료`(모든 것을 품은 큰 폴더) → 위 폴더 40개 → 아래 폴더 200개씩 → 파일 N개씩.
//! 끔/켬을 번갈아 `rounds`번씩 재고 p50·최대를 적는다. 상위 1000건(`names_query` 상한)과 전수(`names_snapshot`)를 따로 잰다.
//! 순간 메모리: 질의 하나가 더 잡는 힙 최고치(세는 할당기). 색인 자체는 바꾸지 않으므로 색인 메모리 증가는 0이다.
//! cargo run --release --example folderq1_bench -- [폴더당 파일 수(기본 250)] [반복(기본 11)]
use kfind_names::query::{Options, Searcher, parse_groups};
use kfind_names::{Builder, Names};
use std::alloc::{GlobalAlloc, Layout, System};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::time::Instant;

struct Counting;
static NOW: AtomicUsize = AtomicUsize::new(0);
static PEAK: AtomicUsize = AtomicUsize::new(0);

unsafe impl GlobalAlloc for Counting {
    unsafe fn alloc(&self, l: Layout) -> *mut u8 {
        let p = unsafe { System.alloc(l) };
        if !p.is_null() {
            let n = NOW.fetch_add(l.size(), Ordering::Relaxed) + l.size();
            PEAK.fetch_max(n, Ordering::Relaxed);
        }
        p
    }
    unsafe fn dealloc(&self, p: *mut u8, l: Layout) {
        unsafe { System.dealloc(p, l) };
        NOW.fetch_sub(l.size(), Ordering::Relaxed);
    }
}

#[global_allocator]
static A: Counting = Counting;

const TOPS: [&str; 8] = ["예산", "2026 민원", "회의 자료", "계약 관리", "보고서 모음", "인사", "홍보", "기타"];
const SUBS: [&str; 5] = ["2026 회의", "예산 집행", "자료", "민원 회신", "공문"];

fn name(i: usize) -> String {
    match i % 6 {
        0 => format!("보고서_2026_{i:07}.docx"),
        1 => format!("업무계획 (최종) {i:07}.hwp"),
        2 => format!("memo_{i:07}.txt"),
        3 => format!("예산 집행 결과 {i:07}.pdf"),
        4 => format!("Archive-{i:07}.zip"),
        _ => format!("공사 계약 {i:07}.hwpx"),
    }
}

fn build(per: usize) -> Names {
    let mut b = Builder::new();
    let vol = b.add_volume("Z:\\synthetic", 5);
    let mut rec = 10u64;
    let all = rec;
    b.push(vol, all, 5, "업무자료", 0x10);
    rec += 1;
    let mut i = 0usize;
    for t in 0..40 {
        let top = rec;
        rec += 1;
        b.push(vol, top, all, &format!("{} {t:02}", TOPS[t % TOPS.len()]), 0x10);
        for s in 0..200 {
            let sub = rec;
            rec += 1;
            b.push(vol, sub, top, &format!("{} {s:03}", SUBS[s % SUBS.len()]), 0x10);
            for _ in 0..per {
                b.push_meta(vol, rec, sub, &name(i), 32, (i % 5000) as u64 * 1024, 134_000_000_000_000_000 + i as i64);
                rec += 1;
                i += 1;
            }
        }
    }
    b.finish()
}

fn p50(ms: &mut [f64]) -> (f64, f64) {
    ms.sort_by(f64::total_cmp);
    (ms[ms.len() / 2], ms[ms.len() - 1])
}

const QUERIES: &[(&str, &str)] = &[
    ("이름만", "보고서"),
    ("이름만", "예산 집행"),
    ("이름만", "memo_00012"),
    ("이름만", "공사계약 ext:hwpx"),
    ("이름만", "*.hwp"),
    ("이름만", "없는이름"),
    ("폴더+파일", "민원 보고서"),
    ("폴더+파일", "2026 민원 회신 계약"),
    ("폴더+파일", "홍보 memo_00012"),
    ("폴더만", "인사"),
    ("폴더만", "민원 회신"),
    ("큰 폴더", "업무자료"),
];

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let per: usize = args.get(1).and_then(|s| s.parse().ok()).unwrap_or(250);
    let rounds: usize = args.get(2).and_then(|s| s.parse().ok()).unwrap_or(11);
    let started = Instant::now();
    let names = build(per);
    let v = names.view();
    println!(
        "{{\"items\":{},\"build_s\":{:.1},\"index_heap_bytes\":{},\"rounds\":{rounds},\"threads\":{}}}",
        v.len(),
        started.elapsed().as_secs_f64(),
        NOW.load(Ordering::Relaxed),
        rayon::current_num_threads()
    );
    for &(kind, q) in QUERIES {
        let groups = parse_groups(q);
        for (label, limit) in [("top1000", 1000usize), ("snapshot", usize::MAX)] {
            let mut off = Vec::new();
            let mut on = Vec::new();
            let mut totals = (0, 0, 0);
            let mut peak_extra = (0usize, 0usize);
            for r in 0..rounds + 1 {
                for path in [false, true] {
                    let opts = Options { limit, match_path: path, ..Options::default() };
                    let base = NOW.load(Ordering::Relaxed);
                    PEAK.store(base, Ordering::Relaxed);
                    let t = Instant::now();
                    // 입력마다 새 질의(좁히기 없이)로 잰다.
                    let res = Searcher::new().search_groups(&v, 0, &groups, &opts).unwrap();
                    let ms = t.elapsed().as_secs_f64() * 1000.0;
                    let extra = PEAK.load(Ordering::Relaxed) - base;
                    if r == 0 {
                        continue; // 덥히기
                    }
                    if path {
                        on.push(ms);
                        totals.1 = res.total;
                        totals.2 = res.via_path.len();
                        peak_extra.1 = peak_extra.1.max(extra);
                    } else {
                        off.push(ms);
                        totals.0 = res.total;
                        peak_extra.0 = peak_extra.0.max(extra);
                    }
                }
            }
            let (a, am) = p50(&mut off);
            let (b, bm) = p50(&mut on);
            println!(
                "{{\"kind\":\"{kind}\",\"query\":\"{q}\",\"mode\":\"{label}\",\"total_off\":{},\"total_on\":{},\"path_in_top\":{},\"p50_off\":{a:.2},\"max_off\":{am:.2},\"p50_on\":{b:.2},\"max_on\":{bm:.2},\"peak_extra_off_kb\":{},\"peak_extra_on_kb\":{}}}",
                totals.0,
                totals.1,
                totals.2,
                peak_extra.0 / 1024,
                peak_extra.1 / 1024
            );
        }
    }
}
