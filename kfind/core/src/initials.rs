//! 본문·위계 초성 검색(SEARCH2A): `ㅂㄱㅅ`·`보고ㅅ` 같은 초성 무늬를 색인 어절 사전에서 실제 낱말 조각으로 바꾼다.
//!
//! 규칙은 파일명 초성(`kfind_names::query`의 `initials_pattern`, 앱 `korean_query.Initials`)과 같다.
//! - 무늬: 비교형이 2글자 이상이고 초성이 될 자음(호환 자모 ㄱ~ㅎ 19자)이 하나라도 있는 낱말.
//! - 자음 자리는 그 초성으로 시작하는 완성형 음절이나 같은 자음 글자에, 나머지 글자는 같은 글자에 맞는다.
//! - 이어진 구간이 맞으면 일치(`ㅂㄱㅅ` → 보고서, 보건소, `보고ㅅ` → 보고서).
//!
//! 색인 구조는 바꾸지 않는다: 조각마다 이미 있는 2·3글자 조각 사전(fst)에서 무늬에 맞는 조각을 자동기계로 찾고
//! (사전 전체를 훑지 않고 무늬 앞부분이 맞는 가지만 내려간다), 4글자 이상 무늬는 3글자 조각을 한 글자씩 이어 후보
//! 구간을 만든다. 그 구간들을 '또는'으로 찾는다(이어진 글인지는 본문 확인이 가린다). 색인 크기 증가는 0이다.

/// 초성이 될 자음(호환 자모). 순서는 완성형 음절의 초성 번호와 같다.
pub const CHOSEONG: [char; 19] = [
    'ㄱ', 'ㄲ', 'ㄴ', 'ㄷ', 'ㄸ', 'ㄹ', 'ㅁ', 'ㅂ', 'ㅃ', 'ㅅ', 'ㅆ', 'ㅇ', 'ㅈ', 'ㅉ', 'ㅊ', 'ㅋ', 'ㅌ', 'ㅍ', 'ㅎ',
];

/// 낱말 하나가 바뀔 수 있는 구간 수의 상한. 넘으면 추정 문장 수가 많은 구간부터 이만큼만 찾는다(드문 구간은 빠질 수 있다).
pub const MAX_SPANS: usize = 64;

fn choseong_index(c: char) -> Option<u32> {
    CHOSEONG.iter().position(|&x| x == c).map(|i| i as u32)
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Slot {
    Exact(char),
    Initial(u32, char),
}

impl Slot {
    fn admits(self, c: char) -> bool {
        match self {
            Slot::Exact(x) => x == c,
            Slot::Initial(i, jamo) => {
                c == jamo || ('가'..='힣').contains(&c) && (c as u32 - 0xAC00) / 588 == i
            }
        }
    }
}

/// 초성 무늬(비교형 낱말에서 만든다).
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Pattern {
    slots: Vec<Slot>,
    pub text: String,
}

impl Pattern {
    /// 비교형 낱말이 초성 무늬면 Some. 2글자 이상이고 초성 자음이 하나라도 있어야 한다.
    pub fn new(folded: &str) -> Option<Self> {
        let slots: Vec<Slot> = folded
            .chars()
            .map(|c| match choseong_index(c) {
                Some(i) => Slot::Initial(i, c),
                None => Slot::Exact(c),
            })
            .collect();
        (slots.len() >= 2 && slots.iter().any(|s| matches!(s, Slot::Initial(..))))
            .then(|| Self { slots, text: folded.to_owned() })
    }

    /// 낱말 안에서 무늬에 맞는 모든 구간(글자 단위로 이어진 부분 문자열).
    pub fn spans<'a>(&self, word: &'a str) -> Vec<&'a str> {
        let bounds: Vec<usize> = word.char_indices().map(|(i, _)| i).chain(std::iter::once(word.len())).collect();
        let chars: Vec<char> = word.chars().collect();
        let k = self.slots.len();
        let mut out = Vec::new();
        if chars.len() < k {
            return out;
        }
        for start in 0..=chars.len() - k {
            if self.slots.iter().zip(&chars[start..start + k]).all(|(s, &c)| s.admits(c)) {
                out.push(&word[bounds[start]..bounds[start + k]]);
            }
        }
        out
    }

    pub(crate) fn slots(&self) -> &[Slot] {
        &self.slots
    }

    /// 낱말(비교형)에 맞는 구간이 있는가.
    pub fn matches(&self, word: &str) -> bool {
        !self.spans(word).is_empty()
    }
}

/// fst 자동기계: 열쇠 전체가 정확히 `slots`(글자 자리마다 하나)에 맞는 열쇠. 앞부분이 어긋나면 그 가지를 버린다.
pub(crate) struct Exact<'a> {
    pub slots: &'a [Slot],
}

/// (맞춘 글자 수, 읽는 중인 글자 값, 남은 바이트). None은 어긋남.
type State = Option<(u8, u32, u8)>;

impl fst::Automaton for Exact<'_> {
    type State = State;

    fn start(&self) -> State {
        Some((0, 0, 0))
    }

    fn is_match(&self, state: &State) -> bool {
        matches!(state, Some((pos, _, 0)) if *pos as usize == self.slots.len())
    }

    fn can_match(&self, state: &State) -> bool {
        state.is_some()
    }

    fn accept(&self, state: &State, byte: u8) -> State {
        let (pos, cp, rem) = (*state)?;
        let (cp, rem) = if rem == 0 {
            if pos as usize >= self.slots.len() {
                return None;
            }
            match byte {
                0x00..=0x7F => (byte as u32, 0),
                0xC0..=0xDF => (byte as u32 & 0x1F, 1),
                0xE0..=0xEF => (byte as u32 & 0x0F, 2),
                0xF0..=0xF7 => (byte as u32 & 0x07, 3),
                _ => return None,
            }
        } else {
            if byte & 0xC0 != 0x80 {
                return None;
            }
            ((cp << 6) | (byte as u32 & 0x3F), rem - 1)
        };
        if rem > 0 {
            return Some((pos, cp, rem));
        }
        let c = char::from_u32(cp)?;
        self.slots[pos as usize].admits(c).then_some((pos + 1, 0, 0))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn patterns_need_two_chars_and_a_consonant() {
        assert!(Pattern::new("ㅂㄱㅅ").is_some());
        assert!(Pattern::new("보고ㅅ").is_some());
        assert!(Pattern::new("ㅂ").is_none());
        assert!(Pattern::new("보고서").is_none());
        assert!(Pattern::new("ㅏㅂ").is_some());
    }

    #[test]
    fn spans_follow_the_name_rule() {
        let p = Pattern::new("ㅂㄱㅅ").unwrap();
        assert_eq!(p.spans("보고서를"), ["보고서"]);
        assert_eq!(p.spans("주간보건소"), ["보건소"]);
        assert_eq!(p.spans("ㅂㄱㅅ"), ["ㅂㄱㅅ"]);
        assert!(p.spans("보고").is_empty());
        let p = Pattern::new("보고ㅅ").unwrap();
        assert_eq!(p.spans("업무보고서"), ["보고서"]);
        assert!(p.spans("보건소").is_empty());
        let p = Pattern::new("ㄱㄱ").unwrap();
        assert_eq!(p.spans("가계계획"), ["가계", "계계"]);
    }
}
