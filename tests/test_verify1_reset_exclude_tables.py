"""'표 제외'(표_자간조정_사용 끔)면 XML 자간 초기화(자간초기화_hwpx_처리)도 표 칸 문단을 건너뛴다.

VERIFY1에서 찾은 결함의 회귀 시험이다. 경계는 "문단을 바로 담은 목록(subList)이 표 칸(tc)의 것인가"이며,
한/글 방식의 현재_표셀인가(커서가 있는 목록에 셀 주소가 있는가)에 대응한다.
- 건너뜀: 표 칸 문단(한 칸 표, 중첩 표의 안팎 칸, 글상자·머리말·꼬리말·각주 안에 든 표의 칸 포함)
- 초기화: 본문, 표를 품은 본문 문단, 글상자·머리말·꼬리말·각주·표 캡션 문단(표 칸 안에 놓인 글상자·각주 포함)
합성 자료만 쓰며 한/글은 필요 없다.
"""
from pathlib import Path
import runpy
import tempfile
import unittest
import zipfile
from unittest.mock import Mock, patch

from defusedxml import ElementTree as ET

HH = 'xmlns:hh="http://www.hancom.co.kr/hwpml/2011/head"'
HP = 'xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph"'
HS = 'xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section"'


def _char(cid, spacing):
    values = ' '.join(f'{k}="{spacing}"' for k in ('hangul', 'latin', 'hanja', 'japanese', 'other', 'symbol', 'user'))
    return f'<hh:charPr id="{cid}" height="1500"><hh:spacing {values}/></hh:charPr>'


HEADER = (f'<hh:head {HH}><hh:refList><hh:charProperties itemCnt="2">{_char(0, -10)}{_char(1, 0)}'
          '</hh:charProperties></hh:refList></hh:head>')


def _p(text, char=0, inner=''):
    """글 run 하나(자간 -10)와, inner가 있으면 개체를 담는 run(자간 0)으로 된 문단."""
    body = f'<hp:run charPrIDRef="{char}"><hp:t>{text}</hp:t></hp:run>' if text else ''
    if inner:
        body += f'<hp:run charPrIDRef="1">{inner}</hp:run>'
    return f'<hp:p paraPrIDRef="0">{body}<hp:linesegarray><hp:lineseg textpos="0"/></hp:linesegarray></hp:p>'


def _sub(*paragraphs):
    return f'<hp:subList>{"".join(paragraphs)}</hp:subList>'


def _table(*cells, caption=''):
    cap = f'<hp:caption>{_sub(caption)}</hp:caption>' if caption else ''
    row = ''.join(f'<hp:tc>{_sub(cell)}</hp:tc>' for cell in cells)
    return f'<hp:tbl>{cap}<hp:tr>{row}</hp:tr></hp:tbl>'


def _textbox(paragraph):
    return f'<hp:rect><hp:drawText>{_sub(paragraph)}</hp:drawText></hp:rect>'


def _ctrl(kind, paragraph):
    return f'<hp:ctrl><hp:{kind}>{_sub(paragraph)}</hp:{kind}></hp:ctrl>'


# (글, '표 제외'일 때 기대 자간) — 문서 한 개에 모든 경계를 담는다.
SECTION = ''.join([
    _p('본문'),
    _p('표를 품은 본문', inner=_table(_p('한 칸 표'))),
    _p('', inner=_table(_p('첫 칸'), _p('둘째 칸'), caption=_p('표 캡션'))),
    _p('', inner=_table(_p('바깥 칸', inner=_table(_p('안쪽 칸'))))),
    _p('', inner=_textbox(_p('글상자'))),
    _p('', inner=_textbox(_p('표를 품은 글상자', inner=_table(_p('글상자 속 칸'))))),
    _p('', inner=_table(_p('글상자를 품은 칸', inner=_textbox(_p('칸 속 글상자'))))),
    _p('', inner=_ctrl('header', _p('머리말'))),
    _p('', inner=_ctrl('footer', _p('꼬리말', inner=_table(_p('꼬리말 속 칸'))))),
    _p('', inner=_ctrl('footNote', _p('각주'))),
    _p('', inner=_table(_p('각주를 품은 칸', inner=_ctrl('footNote', _p('칸 속 각주'))))),
])

CELLS = {'한 칸 표', '첫 칸', '둘째 칸', '바깥 칸', '안쪽 칸', '글상자 속 칸', '글상자를 품은 칸', '꼬리말 속 칸',
         '각주를 품은 칸'}
OUTSIDE = {'본문', '표를 품은 본문', '표 캡션', '글상자', '표를 품은 글상자', '칸 속 글상자', '머리말', '꼬리말', '각주',
           '칸 속 각주'}


def tag(element):
    return element.tag.rsplit('}', 1)[-1]


class ResetExcludeTablesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ns = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'hwp-auto-docfit.py'))

    def reset(self, section, table_spacing):
        """처리 결과의 {글: (자간, 줄 배치 캐시 남음)}과 새 header의 글자 모양 수."""
        fn = self.ns['자간초기화_hwpx_처리']
        with tempfile.TemporaryDirectory() as folder:
            source, target = Path(folder) / 'in.hwpx', Path(folder) / 'out.hwpx'
            with zipfile.ZipFile(source, 'w') as archive:
                archive.writestr('mimetype', 'application/hwp+zip')
                archive.writestr('Contents/header.xml', HEADER)
                archive.writestr('Contents/section0.xml', f'<hs:sec {HS} {HP}>{section}</hs:sec>')
            with patch.dict(fn.__globals__, {'로그': Mock(), '표_자간조정_사용': table_spacing}):
                count = fn(source, target, fn(source))
            with zipfile.ZipFile(target) as archive:
                result = ET.fromstring(archive.read('Contents/section0.xml'))
                header = ET.fromstring(archive.read('Contents/header.xml'))
            same_bytes = source.read_bytes() == target.read_bytes()
        chars = [c for c in header.iter() if tag(c) == 'charPr']
        spacing = {c.get('id'): int(next(x for x in c if tag(x) == 'spacing').get('hangul')) for c in chars}
        values = {}
        for p in (x for x in result.iter() if tag(x) == 'p'):
            cached = any(tag(x) == 'linesegarray' for x in p)
            for run in (x for x in p if tag(x) == 'run'):
                text = ''.join(t.text or '' for t in run if tag(t) == 't')
                if text:
                    values[text] = (spacing[run.get('charPrIDRef')], cached)
        return values, count, same_bytes

    def test_table_cells_keep_spacing_when_tables_are_excluded(self):
        values, count, _ = self.reset(SECTION, table_spacing=False)
        self.assertEqual(set(values), CELLS | OUTSIDE)
        for text in CELLS:
            with self.subTest(cell=text):
                self.assertEqual(values[text], (-10, True))    # 자간도 줄 배치 캐시도 그대로
        for text in OUTSIDE:
            with self.subTest(outside=text):
                self.assertEqual(values[text], (0, False))
        self.assertEqual(count, len(OUTSIDE))

    def test_all_paragraphs_are_reset_when_tables_are_included(self):
        values, count, _ = self.reset(SECTION, table_spacing=True)
        self.assertEqual(values, {text: (0, False) for text in CELLS | OUTSIDE})
        self.assertEqual(count, len(CELLS | OUTSIDE))

    def test_file_is_copied_when_only_table_cells_are_narrow(self):
        section = _p('본문', char=1, inner=_table(_p('칸')))
        values, count, same_bytes = self.reset(section, table_spacing=False)
        self.assertEqual((count, same_bytes), (0, True))
        self.assertEqual(values['칸'], (-10, True))


if __name__ == '__main__':
    unittest.main()
