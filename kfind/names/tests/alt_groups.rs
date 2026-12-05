//! SEARCH2A: 1차 낱말 없이 `(a|b)` 묶음만 있는 질의(약어 넓히기 `(기재부|기획재정부)`, 혼용 갈래)는 갈래마다 SIMD로
//! 후보를 찾는다. 결과는 '갈래 하나씩 찾은 결과의 합집합'과 같아야 한다(예전 모든 항목 확인과 같은 뜻). 합성 이름만.
use kfind_names::query::{ScanKind, Sort, scan_kind, search};
use kfind_names::source::attr;
use kfind_names::{Builder, Names, Options, parse};

fn index() -> Names {
    let words = ["기재부", "기획재정부", "보고", "결과", "報告", "보고서", "초안", "예산", "memo", "기획"];
    let exts = ["hwp", "hwpx", "pdf", "txt"];
    let mut b = Builder::new();
    b.add_volume("C:", 5);
    b.push(0, 10, 5, "업무", attr::DIRECTORY);
    b.push(0, 11, 10, "기재부 자료", attr::DIRECTORY);
    b.push(0, 12, 10, "숨김", attr::DIRECTORY | attr::HIDDEN);
    let mut rec = 100u64;
    for i in 0..3000usize {
        let a = words[i % words.len()];
        let c = words[(i / 7) % words.len()];
        // 이름 경계에 걸친 글자(…기재 + 부…)도 만든다.
        let name = match i % 5 {
            0 => format!("{a} {c} {i}.{}", exts[i % exts.len()]),
            1 => format!("{a}{c}_{i}.{}", exts[(i / 3) % exts.len()]),
            2 => format!("부 {i} {c}.{}", exts[i % exts.len()]),
            3 => format!("자료 {i} 기재.{}", exts[(i / 5) % exts.len()]),
            _ => format!("{c} {i}"),
        };
        let parent = [10, 11, 12][i % 3];
        let attrs = if i % 11 == 0 { attr::DIRECTORY } else { 0 };
        rec += 1;
        b.push(0, rec, parent, &name, attrs);
    }
    b.finish()
}

fn ids(names: &Names, text: &str) -> (usize, Vec<u32>) {
    let v = names.view();
    let opts = Options { limit: usize::MAX, sort: Sort::Path, ..Default::default() };
    let r = search(&v, &parse(text), &opts).unwrap();
    (r.total, r.top)
}

#[test]
fn alternative_groups_equal_the_union_of_their_words() {
    let names = index();
    let pairs = [("기재부", "기획재정부"), ("보고", "결과"), ("報告", "보고서"), ("memo", "예산"), ("기재", "부")];
    for (a, b) in pairs {
        for cond in ["", " ext:hwp", " file:", " folder:", " -초안", " path:업무"] {
            let (total, got) = ids(&names, &format!("({a}|{b}){cond}"));
            let mut want: Vec<u32> = ids(&names, &format!("{a}{cond}")).1;
            want.extend(ids(&names, &format!("{b}{cond}")).1);
            want.sort_unstable();
            want.dedup();
            assert_eq!(got, want, "({a}|{b}){cond}");
            assert_eq!(total, want.len(), "({a}|{b}){cond}");
            assert!(!want.is_empty() || cond == " folder:", "사례에 결과가 있어야 의미가 있다: ({a}|{b}){cond}");
        }
    }
}

#[test]
fn alternative_only_queries_no_longer_check_every_item() {
    let names = index();
    let v = names.view();
    let kind = |t: &str| scan_kind(&v, &parse(t), &Options::default());
    assert_eq!(kind("(기재부|기획재정부)"), ScanKind::Alternatives);
    assert_eq!(kind("(報告|보고서) ext:hwp"), ScanKind::Alternatives);
    // 다른 낱말이 있으면 예전처럼 그 낱말로 좁힌다. 와일드카드 갈래가 섞인 묶음은 모든 항목을 본다(예전 그대로).
    assert_eq!(kind("(기재부|기획재정부) 예산"), ScanKind::Word);
    assert_eq!(kind("(기재*|보고서)"), ScanKind::Every);
}

#[test]
fn relevance_top_matches_the_old_full_scan_order() {
    // 상위 N건(관련도)도 합집합을 관련도 열쇠로 고른 것과 같다: 같은 질의를 상한 없이 찾아 앞 N개를 비교.
    let names = index();
    let v = names.view();
    for text in ["(기재부|기획재정부)", "(보고|결과) ext:hwpx", "(報告|보고서)"] {
        let q = parse(text);
        let all = search(&v, &q, &Options { limit: usize::MAX, sort: Sort::Relevance, ..Default::default() }).unwrap();
        let top = search(&v, &q, &Options { limit: 50, sort: Sort::Relevance, ..Default::default() }).unwrap();
        assert_eq!(top.total, all.total, "{text}");
        assert_eq!(top.top[..], all.top[..50.min(all.top.len())], "{text}");
    }
}
