"""VERIFY1 전후 비교 도구가 글 유실·공백만 달라짐·남은 좁은 자간을 구분하는지(한/글 없이)."""
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import verify1_compare  # noqa: E402

NS = ('xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph" '
      'xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section" '
      'xmlns:hh="http://www.hancom.co.kr/hwpml/2011/head"')
HEADER = (f'<hh:head {NS}><hh:charPr id="0"><hh:spacing hangul="0"/></hh:charPr>'
          '<hh:charPr id="1"><hh:spacing hangul="-10"/></hh:charPr></hh:head>')


def paragraph(*runs):
    body = "".join(f'<hp:run charPrIDRef="{char}"><hp:t>{text}</hp:t></hp:run>' for char, text in runs)
    return f'<hp:p paraPrIDRef="0">{body}</hp:p>'


def cell(text):
    return (f'<hp:p paraPrIDRef="0"><hp:run charPrIDRef="0"><hp:tbl><hp:tr><hp:tc><hp:subList>'
            f'{paragraph((0, text))}</hp:subList></hp:tc></hp:tr></hp:tbl></hp:run></hp:p>')


class CompareTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def document(self, name, *paragraphs):
        path = self.folder / name
        with ZipFile(path, "w") as archive:
            archive.writestr("Contents/header.xml", HEADER)
            archive.writestr("Contents/section0.xml", f'<hs:sec {NS}>{"".join(paragraphs)}</hs:sec>')
        return path

    def test_space_only_change_is_not_loss(self):
        before = self.document("a.hwpx", paragraph((1, "ㅇ 점검 결과")), cell("표 안 글"))
        after = self.document("b.hwpx", paragraph((1, " ㅇ "), (0, "점검  결과")), cell("표 안 글"))
        result = verify1_compare.compare(before, after, [{"where": "body", "text": "ㅇ 점검 결과"}])
        self.assertTrue(all(item["same_ignoring_space"] for item in result["text"].values()))
        self.assertEqual(result["text"]["body"]["space_changes"], [["ㅇ 점검 결과", " ㅇ 점검  결과"]])
        self.assertEqual(result["narrow"][0]["original_value_text"], " ㅇ ")
        self.assertEqual(result["objects"]["tbl"], [1, 1])

    def test_lost_characters_are_reported(self):
        before = self.document("a.hwpx", paragraph((0, "첫 문장")), cell("표 안 글"))
        after = self.document("b.hwpx", paragraph((0, "첫 문장")), cell("표 안"))
        result = verify1_compare.compare(before, after, [])
        self.assertTrue(result["text"]["body"]["same_ignoring_space"])
        self.assertFalse(result["text"]["cell"]["same_ignoring_space"])


if __name__ == "__main__":
    unittest.main()
