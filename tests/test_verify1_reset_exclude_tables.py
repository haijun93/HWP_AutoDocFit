"""VERIFY1 재현: '표 제외'(표_자간조정_사용 끔)인데 XML 자간 초기화가 표 칸의 자간까지 0으로 푼다.

HANDOVER 8절 '자간 정리' 설명과 한/글 방식(문서_전체_자간_초기화의 표셀_자간_제외인가)은 표 칸을 초기화에서
뺀다. XML 방식(자간초기화_hwpx_처리)은 이 설정을 보지 않는다. 문서 결과가 달라지는 수정이라 VERIFY1에서는
고치지 않았다. 고친 뒤에는 expectedFailure 표시를 지운다. 합성 자료만 쓰며 한/글은 필요 없다.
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
    return f'<hp:p paraPrIDRef="0"><hp:run charPrIDRef="{char}">{inner}<hp:t>{text}</hp:t></hp:run></hp:p>'


def tag(element):
    return element.tag.rsplit('}', 1)[-1]


class ResetExcludeTablesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ns = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'hwp-auto-docfit.py'))

    @unittest.expectedFailure
    def test_table_cells_keep_spacing_when_tables_are_excluded(self):
        fn = self.ns['자간초기화_hwpx_처리']
        table = f'<hp:tbl><hp:tr><hp:tc><hp:subList>{_p("칸 안의 좁힌 글")}</hp:subList></hp:tc></hp:tr></hp:tbl>'
        section = f'<hs:sec {HS} {HP}>{_p("본문의 좁힌 글")}{_p("", 1, table)}</hs:sec>'
        with tempfile.TemporaryDirectory() as folder:
            source, target = Path(folder) / 'in.hwpx', Path(folder) / 'out.hwpx'
            with zipfile.ZipFile(source, 'w') as archive:
                archive.writestr('mimetype', 'application/hwp+zip')
                archive.writestr('Contents/header.xml', HEADER)
                archive.writestr('Contents/section0.xml', section)
            with patch.dict(fn.__globals__, {'로그': Mock(), '표_자간조정_사용': False}):
                fn(source, target, fn(source))
            with zipfile.ZipFile(target) as archive:
                result = ET.fromstring(archive.read('Contents/section0.xml'))
                header = ET.fromstring(archive.read('Contents/header.xml'))
        spacing = {c.get('id'): int(next(x for x in c if tag(x) == 'spacing').get('hangul'))
                   for c in header.iter() if tag(c) == 'charPr'}
        values = {''.join(t.text or '' for t in run if tag(t) == 't'): spacing[run.get('charPrIDRef')]
                  for run in result.iter() if tag(run) == 'run'}
        self.assertEqual(values['본문의 좁힌 글'], 0)           # 본문은 초기화
        self.assertEqual(values['칸 안의 좁힌 글'], -10)        # 표 칸은 그대로여야 한다


if __name__ == '__main__':
    unittest.main()
