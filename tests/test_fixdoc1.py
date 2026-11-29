"""FIXDOC1(2026-11-30): 붙임 연속 줄의 빈칸 폭, 붙임이 있는 공문의 번호 위계(COM 호출 없음)."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from defusedxml import ElementTree as ET

from docfit_core import continuation
from docfit_core.batch_format import plain_text, tag
from docfit_core.marker_prefix import expected_prefix
from docfit_core.marker_scheme import detect_hwpx_scheme, detect_scheme
from docfit_core.xml_hanging_indent import DEFAULT_SYMBOL_RULES
from tests import test_marker_scheme as c6
from tests.test_batch_format import HEADER, fixture, paragraph, roots, section, shapes


class ThirdSpaceFont:
    """한컴바탕처럼 글꼴의 빈칸이 1/3em인 대역(글자 크기 1000 기준). 그 밖의 글자는 숫자 반각·한글 전각."""

    def getlength(self, text):
        return sum(1000 / 3 if ch == " " else 500 if ord(ch) < 0x80 else 1000 for ch in text)


def char_pr(height=1500, ratio=100, hangul_spacing=0, latin_spacing=0, font_space=None):
    extra = "" if font_space is None else f' useFontSpace="{font_space}"'
    return ET.fromstring(
        f'<hh:charPr xmlns:hh="urn:head" id="0" height="{height}"{extra}><hh:fontRef hangul="0" latin="0"/>'
        f'<hh:ratio hangul="{ratio}" latin="100"/>'
        f'<hh:spacing hangul="{hangul_spacing}" latin="{latin_spacing}"/></hh:charPr>')


class SpaceWidthTest(unittest.TestCase):
    def width(self, text, shape, font=ThirdSpaceFont()):
        with patch.object(continuation, "_font", lambda face: font):
            return continuation.text_width(text, shape, {"0": "글꼴"})

    def test_space_is_half_em_not_the_font_advance(self):
        self.assertEqual(self.width(" ", char_pr()), 748)      # floor(375 × 0.5) × 4
        self.assertEqual(self.width(" ", char_pr(height=1600)), 800)
        self.assertEqual(self.width("붙", char_pr()), 1500)    # 빈칸이 아닌 글자는 그대로 TTF 폭

    def test_space_follows_ratio_and_latin_spacing(self):
        self.assertEqual(self.width(" ", char_pr(ratio=80)), 600)
        self.assertEqual(self.width(" ", char_pr(latin_spacing=-10)), 672)   # 자간은 영문 칸
        self.assertEqual(self.width(" ", char_pr(hangul_spacing=-10)), 748)

    def test_font_space_option_keeps_the_font_advance(self):
        self.assertEqual(self.width(" ", char_pr(font_space=1)), 500)

    def test_space_without_installed_font_uses_the_same_rule(self):
        self.assertEqual(self.width(" ", char_pr(latin_spacing=-10), font=None), 672)

    def test_attachment_second_number_uses_half_em_spaces(self):
        header = ET.fromstring(HEADER)
        root = ET.fromstring(section(paragraph("붙임  1. 계획서 1부.") + paragraph("      2. 현황 1부.  끝.")))
        with patch.object(continuation, "_font", lambda face: ThirdSpaceFont()):
            continuation.align_sections(header, {"section": root})
        pair = shapes(header, "paraPr")[root[1].get("paraPrIDRef")]
        left = int(next(x for x in pair.iter() if tag(x) == "left").get("value"))
        self.assertEqual(left, 2280 + 2 * 572)       # '붙임' 2자 + 빈칸 2개(12pt, 장평 95%)


BODY = ["가온시 푸른구", "수신  내부결재", "제목  운영 계획 알림",
        "1. 관련: 문화교육과-1234", "2. 위 호와 관련하여 협조하여 주시기 바랍니다.",
        "가. 운영 기간: 1월부터", "나. 운영 시간: 평일 저녁", "1) 열람실 운영", "가) 좌석 안내",
        "3. 협조 사항: 일정을 회신하여 주시기 바랍니다.",
        "붙임  1. 세부계획 1부.", "      2. 배치 현황 1부.  끝."]
ATTACHMENT = ["붙임 1  세부계획", "□ 운영 방향", "ㅇ 열람실과 자료실을 함께 개방", "ㅇ 안전요원을 상시 배치",
              "- 비상 연락 체계를 게시"]
OFFICIAL = {BODY[3]: 0, BODY[4]: 0, BODY[5]: 2, BODY[6]: 2, BODY[7]: 4, BODY[8]: 6, BODY[9]: 0}


def page(text):
    return paragraph(text).replace("<hp:p ", '<hp:p pageBreak="1" ', 1)


def contents(body, attachment, new_page=True):
    first = page if new_page else paragraph
    return "".join(map(paragraph, body)) + "".join(
        (first if i == 0 else paragraph)(text) for i, text in enumerate(attachment))


    def test_label_circle_layout_is_left_as_before(self):
        header = ET.fromstring(HEADER)
        root = ET.fromstring(section(paragraph("ㅇ 점검 대상: ① 주차장") + paragraph("② 화장실")))
        with patch.object(continuation, "_font", lambda face: ThirdSpaceFont()):
            continuation.align_sections(header, {"section": root})
            shape = ET.fromstring(HEADER).find(".//{urn:head}charPr")
            expected = sum(continuation.text_width(ch, shape, {}, fixed_space=False) for ch in "ㅇ 점검 대상: ① ")
        pair = shapes(header, "paraPr")[root[1].get("paraPrIDRef")]
        self.assertEqual(int(next(x for x in pair.iter() if tag(x) == "left").get("value")), expected)


class SchemeCase(unittest.TestCase):
    def detect(self, body, attachment, **kwargs):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "input.hwpx"
            fixture(source, contents(body, attachment, **kwargs))
            return detect_hwpx_scheme(source)


class OfficialNumberingTest(SchemeCase):
    def test_body_numbers_and_attachment_symbols_are_judged_separately(self):
        scheme = self.detect(BODY, ATTACHMENT)
        for text, indent in OFFICIAL.items():
            with self.subTest(text=text):
                self.assertIsNone(scheme.canonical(text))
                self.assertTrue(scheme.is_excluded(text))
                self.assertEqual(scheme.official_indent(text), indent)
        for text in ("□ 운영 방향", "ㅇ 안전요원을 상시 배치", "- 비상 연락 체계를 게시"):
            self.assertFalse(scheme.is_excluded(text))       # 기호 규칙을 그대로 받는다
        self.assertTrue(scheme)

    def test_indent_never_puts_an_upper_level_right_of_a_lower_one(self):
        for body in (["1. 첫째", "1) 셋째", "2. 첫째"], ["1. 첫째", "가. 둘째", "(1) 다섯째", "① 일곱째"]):
            scheme = self.detect(body, ATTACHMENT)
            found = [scheme.official_indent(t) for t in body]
            self.assertEqual(found, [0, 2, 0] if len(body) == 3 else [0, 2, 4, 6])

    def test_lookup_survives_space_normalisation(self):
        scheme = self.detect(BODY, ATTACHMENT)
        self.assertEqual(scheme.official_indent("  가.  운영 기간:  1월부터\r\n"), 2)

    def test_prefix_audit_leaves_official_paragraphs_alone(self):
        scheme = self.detect(BODY, ATTACHMENT)
        self.assertIsNone(expected_prefix(BODY[5], DEFAULT_SYMBOL_RULES, scheme))

    def test_two_numbers_only_need_the_receiver_line(self):
        body = ["1. 첫째 사항입니다.", "2. 둘째 사항입니다."]
        self.assertEqual(self.detect(body, ATTACHMENT), detect_scheme(body + ATTACHMENT))
        self.assertEqual(self.detect(["수신  내부결재"] + body, ATTACHMENT).official_indent(body[0]), 0)


class UnchangedDocumentsTest(SchemeCase):
    """붙임 쪽이 없는 문서·개조식 보고서·판단이 모호한 문서는 문서 전체를 한 체계로 보는 기존 결과."""

    def assertSame(self, body, attachment, **kwargs):
        self.assertEqual(self.detect(body, attachment, **kwargs), detect_scheme(body + attachment))

    def test_without_attachment_page(self):
        self.assertSame(BODY, [])
        self.assertSame(BODY, ATTACHMENT, new_page=False)
        self.assertSame(BODY, ["참고  세부계획"] + ATTACHMENT[1:])   # 새 쪽이지만 붙임 제목이 아님

    def test_dotted_report_with_attachment(self):
        for body in (["□ 추진 배경", "ㅇ 내용", "- 세부"], ["□ 개요", "1. 첫째", "2. 둘째", "가. 중제목"],
                     ["1. 첫째", "2. 둘째", "가. 세부", "- 항목"], ["◆ 제목", "1. 첫째", "2. 둘째", "가. 세부"],
                     ["Ⅰ. 개요", "1. 첫째", "가. 세부"], ["1.1. 첫째", "1.2. 둘째", "가. 세부"],
                     ["가. 앞 항목", "1. 첫째", "2. 둘째"], ["수신  내부결재", "본문만 있음"]):
            with self.subTest(body=body):
                self.assertSame(body, ATTACHMENT)

    def test_attachment_without_official_symbols(self):
        self.assertSame(BODY, ["붙임 1  세부계획", "열람실을 개방합니다."])

    def test_same_sentence_in_body_and_attachment_is_ambiguous(self):
        self.assertSame(["1. 첫째", "가. 세부"], ["붙임 1  자료", "□ 방향", "가. 세부"])

    def test_korean_midtitle_rule_is_kept_for_reports(self):
        self.assertIsNone(self.detect(["□ 개요", "가. 중제목"], ATTACHMENT).canonical("가. 중제목"))


class OfficialFormattingTest(SchemeCase):
    def test_xml_formatting_only_changes_the_leading_spaces_of_numbers(self):
        body = ["   1. 관련: 문서 번호", "가. 운영 기간", "      1) 열람실", "2. 협조 사항"]
        with tempfile.TemporaryDirectory() as folder:
            source, target = (Path(folder) / name for name in ("input.hwpx", "output.hwpx"))
            fixture(source, contents(body, ATTACHMENT))
            c6.MarkerSchemeHwpxTests._format(self, source, target)
            header, root = roots(target)
        self.assertEqual([plain_text(p) for p in list(root)[:4]],
                         ["1. 관련: 문서 번호", "  가. 운영 기간", "    1) 열람실", "2. 협조 사항"])
        for p in list(root)[:4]:                                   # 글자 모양·문단 모양 유지
            self.assertEqual({r.get("charPrIDRef") for r in p if tag(r) == "run"}, {"0"})
            self.assertEqual(p.get("paraPrIDRef"), "0")
        box = list(root)[5]                                        # 붙임의 □는 기호 서식을 받는다
        self.assertEqual(plain_text(box).lstrip(), "□ 운영 방향")
        self.assertNotEqual(box[0].get("charPrIDRef"), "0")

    def test_hangul_path_only_adjusts_the_leading_spaces(self):
        scheme = self.detect(BODY, ATTACHMENT)
        ns = c6.app_functions("표준서식_문단_처리")
        spaces, style = Mock(), Mock()
        ns.update(활성_항목기호_체계=scheme, 현재_한칸표인가=lambda: False, 현재문단_텍스트=lambda: BODY[5],
                  들여쓰기_공백_맞추기=spaces, 문자모양_적용_현재선택=style, 문단_줄간격_적용_현재선택=style,
                  문단_위간격_적용_현재선택=style, 표준서식_내어쓰기_사용=False, 표준서식_기호_사용=True,
                  hwp=Mock(GetPos=lambda: (0, 5, 0)))
        ns["표준서식_문단_처리"](1)
        spaces.assert_called_once_with(2)
        style.assert_not_called()

    def test_numbered_paragraph_is_not_pulled_under_an_inline_date(self):
        lines = ["가. 일시: 2027. 1. 4.부터", "3. 협조 사항"]
        header = ET.fromstring(HEADER)
        root = ET.fromstring(section("".join(map(paragraph, lines))))
        before = ET.tostring(root[1])
        continuation.align_sections(header, {"section": root}, measure=lambda *a: 500,
                                    independent=lambda text: text.startswith("3."))
        self.assertEqual(ET.tostring(root[1]), before)


if __name__ == "__main__":
    unittest.main()
