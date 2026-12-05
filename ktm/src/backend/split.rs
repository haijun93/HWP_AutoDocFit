//! SEARCH2A '이름과 본문에 나뉜 낱말': 낱말 일부는 파일 이름·폴더 이름에, 나머지는 위계·본문 문장에 있는 문서.
//!
//! 규칙(퀵몽땅검색 통합 보기와 앱 통합 보기가 같은 코드를 쓴다):
//! - 일치: 모든 낱말이 {파일 이름, 폴더 이름, 위계 문장, 본문 문장} 가운데 어딘가에 있고, 적어도 하나는 이름·폴더에,
//!   적어도 하나는 이름·폴더에 없어 문장에서만 맞는 문서(본문 색인에 있는 문서만). 이름·폴더에 모두 있으면 파일명 단,
//!   한 문장에 모두 있으면 위계·본문 단이 이미 찾으므로 여기서 내지 않는다(기존 결과·순서 그대로).
//! - 단과 순서: 이름 직접 일치(파일명 단) > 한 위계 문장(위계 단) > **이름+위계**(위계 단 뒤) > **이름+본문**(본문 단 앞)
//!   > 한 본문 문장(본문 단). '이름+위계'는 이름에 없는 낱말이 모두 제목·항목(위계 0~7) 문장에 있는 것, 하나라도 일반
//!   본문에만 있으면 '이름+본문'. 같은 종류 안에서는 이름·폴더에 맞은 낱말이 많은 것, 문장 위계가 높은 것, 최근 것 순.
//! - 표시: 위치 줄에 `나뉜 일치 · 이름: 확충 · 본문: 공영주차장`(낱말마다 맞은 곳), `Row::split`에 같은 내용.
//! - 비교: 낱말과 이름·폴더 이름은 비교형(`kfind_core::fold`, 공백·기호 무시)으로 부분 일치. 폴더는 경로의 각 폴더
//!   이름을 따로 본다(두 폴더에 걸친 글자는 맞지 않음). 문장 쪽은 본문 색인의 '붙어 있는 그대로'(초성 설정 따름).
//! - 하지 않는 질의: 낱말이 2개 미만, `;` 묶음, 파일명 문법(`*`·`(a|b)`·`size:` 등), 따옴표 구문, 연관 검색 모드.
use super::{Backend, Result, Row};
use std::collections::HashMap;

/// 낱말이 맞은 곳.
pub const NAME: &str = "이름";
pub const FOLDER: &str = "폴더";
pub const HIERARCHY: &str = "위계";
pub const BODY: &str = "본문";

/// 종류마다 내는 상한(본문 색인 문서 수가 많아도 한 질의가 끝없이 커지지 않게).
pub const SPLIT_LIMIT: usize = 10_000;

/// 위치 줄 머리.
pub const SPLIT_LABEL: &str = "나뉜 일치";

/// 위계 단 뒤에 붙일 '이름+위계'와 본문 단 앞에 둘 '이름+본문'.
#[derive(Clone, Debug, Default)]
pub struct SplitRows {
    pub hierarchy: Vec<Row>,
    pub body: Vec<Row>,
}

/// 나뉜 낱말을 찾을 질의의 낱말(원래 꼴). 해당하지 않는 질의는 None.
pub fn split_words(query: &str) -> Option<Vec<String>> {
    if query.contains(';') || kfind_core::name_syntax::uses_name_syntax(query) {
        return None;
    }
    let syntax = kfind_core::parse_query_syntax(query);
    if !syntax.phrases.is_empty() || !syntax.wildcards.is_empty() {
        return None;
    }
    let mut words: Vec<String> = Vec::new();
    for w in syntax.clean_text.split_whitespace() {
        let f = kfind_core::fold(w);
        if !f.is_empty() && !words.iter().any(|x| kfind_core::fold(x) == f) {
            words.push(w.to_owned());
        }
    }
    (words.len() >= 2).then_some(words)
}

/// 위치 줄 글: `나뉜 일치 · 이름: 확충 · 본문: 공영주차장`(같은 곳은 낱말을 `·` 없이 이어 쓴다).
pub fn describe(parts: &[(String, &'static str)]) -> String {
    let mut out = SPLIT_LABEL.to_owned();
    for place in [NAME, FOLDER, HIERARCHY, BODY] {
        let words: Vec<&str> = parts.iter().filter(|(_, p)| *p == place).map(|(w, _)| w.as_str()).collect();
        if !words.is_empty() {
            out.push_str(&format!(" · {place}: {}", words.join(" ")));
        }
    }
    out
}

/// 한 문서의 판정(순수 함수, 시험·공용 사례표용). `content[i]`는 낱말 i가 든 가장 높은 문장 위계(없으면 None).
/// 일치하면 (낱말마다 맞은 곳, 이름+위계인가)를 낸다.
pub fn classify(words: &[String], name: &str, folders: &[&str], content: &[Option<u8>]) -> Option<(Vec<(String, &'static str)>, bool)> {
    let name = kfind_core::fold(name);
    let folders: Vec<String> = folders.iter().map(|f| kfind_core::fold(f)).collect();
    classify_folded(words, &name, &folders, content)
}

fn classify_folded(words: &[String], name: &str, folders: &[String], content: &[Option<u8>]) -> Option<(Vec<(String, &'static str)>, bool)> {
    let mut parts = Vec::with_capacity(words.len());
    let (mut named, mut sentence_only, mut all_heading) = (false, false, true);
    for (w, level) in words.iter().zip(content) {
        let f = kfind_core::fold(w);
        let place = if !f.is_empty() && name.contains(&f) {
            NAME
        } else if !f.is_empty() && folders.iter().any(|x| x.contains(&f)) {
            FOLDER
        } else if let Some(level) = level {
            sentence_only = true;
            if *level >= super::unified::BODY_LEVEL {
                all_heading = false;
                BODY
            } else {
                HIERARCHY
            }
        } else {
            return None;
        };
        named |= place == NAME || place == FOLDER;
        parts.push((w.clone(), place));
    }
    (named && sentence_only).then_some((parts, all_heading))
}

impl Backend {
    /// 통합 검색의 '나뉜 일치'. 범위(기간·폴더·확장자)는 본문 검색과 같다. 해당하지 않는 질의는 빈 결과.
    #[allow(clippy::too_many_arguments)]
    pub fn split_matches(
        &mut self,
        query: &str,
        date_range: Option<(i64, i64)>,
        folder: Option<&str>,
        ext: Option<&str>,
        cancel: Option<std::sync::Arc<std::sync::atomic::AtomicBool>>,
    ) -> Result<SplitRows> {
        let Some(words) = (!self.related_queries).then(|| split_words(query)).flatten() else {
            return Ok(SplitRows::default());
        };
        self.index.reload().map_err(|e| e.to_string())?;
        let syntax = kfind_core::parse_query_syntax(query);
        let mut opts = kfind_core::SearchOptions {
            top: 0,
            cancel,
            start_date: date_range.map(|d| d.0),
            end_date: date_range.map(|d| d.1),
            folder: folder.map(str::to_owned),
            initials: self.initials,
            time_limit: None,
            ..kfind_core::SearchOptions::default()
        };
        self.index.apply_syntax(&syntax, &mut opts).map_err(|e| e.to_string())?;
        if let Some(types) = ext.and_then(kfind_core::parse_ext_term) {
            let mut list = opts.file_types.take().unwrap_or_default();
            for t in types {
                if !list.contains(&t) {
                    list.push(t);
                }
            }
            opts.file_types = Some(list);
        }
        let found = self.index.word_docs(&words, &opts).map_err(|e| e.to_string())?;
        self.refresh_paths()?;
        let mut candidates: Vec<u64> = found.words.iter().flat_map(|m| m.keys().copied()).collect();
        candidates.sort_unstable();
        candidates.dedup();
        let folded: Vec<String> = words.iter().map(|w| kfind_core::fold(w)).collect();
        let mut parents: HashMap<String, Vec<String>> = HashMap::new();
        // (이름+위계인가, 이름·폴더 낱말 수, 가장 높은 문장 위계, 날짜, 경로, Row)
        let mut picked: Vec<(bool, usize, u8, i64, Row)> = Vec::new();
        for doc in candidates {
            if found.together.contains(&doc) {
                continue;
            }
            let Some(path) = self.paths.get(&doc) else { continue };
            let content: Vec<Option<u8>> = found.words.iter().map(|m| m.get(&doc).map(|d| d.level)).collect();
            // 문장에 없는 낱말은 이름·폴더에 있어야 한다. 비교형을 만들기 전에 원래 경로 글자로 빨리 거른다: 첫 글자가
            // 완성형 한글이면 비교형도 그 글자 그대로라, 경로에 그 글자가 없으면 맞을 수 없다(조합형 자모 경로는 거르지 않음).
            let composed = !path.chars().any(|c| ('\u{1100}'..='\u{11FF}').contains(&c));
            if composed
                && folded.iter().zip(&content).any(|(f, c)| {
                    c.is_none() && f.chars().next().is_some_and(|ch| ('가'..='힣').contains(&ch) && !path.contains(ch))
                })
            {
                continue;
            }
            let (parent, name) = match path.rfind(['\\', '/']) {
                Some(i) => (&path[..i], &path[i + 1..]),
                None => ("", path.as_str()),
            };
            let folders = parents.entry(parent.to_owned()).or_insert_with(|| {
                parent.split(['\\', '/']).filter(|c| !c.is_empty() && !c.ends_with(':')).map(kfind_core::fold).collect()
            });
            let Some((parts, heading)) = classify_folded(&words, &kfind_core::fold(name), folders, &content) else { continue };
            let best = found
                .words
                .iter()
                .zip(&parts)
                .filter(|(_, (_, p))| *p == HIERARCHY || *p == BODY)
                .filter_map(|(m, _)| m.get(&doc))
                .min_by_key(|d| (d.level, d.para))
                .copied();
            let named = parts.iter().filter(|(_, p)| *p == NAME || *p == FOLDER).count();
            let date = found.dates.get(&doc).copied().unwrap_or(0);
            let row = Row {
                doc_id: doc,
                path: path.clone(),
                name: name.to_owned(),
                parent: parent.to_owned(),
                location: describe(&parts),
                level: best.map_or(super::unified::BODY_LEVEL, |d| d.level),
                para: best.map(|d| d.para),
                count: parts.iter().filter(|(_, p)| *p == HIERARCHY || *p == BODY).count() as u32,
                date,
                split: parts,
                ..Row::default()
            };
            picked.push((heading, named, row.level, date, row));
        }
        picked.sort_by(|a, b| {
            b.1.cmp(&a.1).then(a.2.cmp(&b.2)).then(b.3.cmp(&a.3)).then_with(|| a.4.path.to_lowercase().cmp(&b.4.path.to_lowercase()))
        });
        let mut out = SplitRows::default();
        for (heading, _, _, _, row) in picked {
            let list = if heading { &mut out.hierarchy } else { &mut out.body };
            if list.len() < SPLIT_LIMIT {
                list.push(row);
            }
        }
        Ok(out)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn w(list: &[&str]) -> Vec<String> {
        list.iter().map(|s| s.to_string()).collect()
    }

    #[test]
    fn words_and_unsupported_queries() {
        assert_eq!(split_words("공영주차장 확충"), Some(w(&["공영주차장", "확충"])));
        assert_eq!(split_words("확충"), None);
        assert_eq!(split_words("공영주차장; 확충"), None);
        assert_eq!(split_words("\"공영주차장 확충\""), None);
        assert_eq!(split_words("주차* 확충"), None);
        assert_eq!(split_words("예산 예산"), None);
    }

    #[test]
    fn classify_places_each_word() {
        let words = w(&["공영주차장", "확충"]);
        let (parts, heading) = classify(&words, "주차장 확충.hwp", &["자료"], &[Some(8), None]).unwrap();
        assert_eq!(parts, [("공영주차장".to_owned(), BODY), ("확충".to_owned(), NAME)]);
        assert!(!heading);
        assert_eq!(describe(&parts), "나뉜 일치 · 이름: 확충 · 본문: 공영주차장");
        let (_, heading) = classify(&words, "주차장 확충.hwp", &[], &[Some(1), Some(8)]).unwrap();
        assert!(heading, "이름에 없는 낱말이 위계 문장에 있으면 이름+위계");
        // 폴더 이름도 이름 쪽.
        let (parts, _) = classify(&words, "계획.hwp", &["확충 사업"], &[Some(2), None]).unwrap();
        assert_eq!(parts[1].1, FOLDER);
        // 모두 이름에 있거나, 어디에도 없거나, 이름에 하나도 없으면 아님.
        assert!(classify(&words, "공영주차장 확충.hwp", &[], &[None, None]).is_none());
        assert!(classify(&words, "계획.hwp", &[], &[Some(8), None]).is_none());
        assert!(classify(&words, "계획.hwp", &[], &[Some(8), Some(8)]).is_none());
        // 두 폴더에 걸친 글자는 맞지 않는다.
        assert!(classify(&w(&["예산집행", "결과"]), "결과.hwp", &["예산", "집행"], &[None, None]).is_none());
    }
}
