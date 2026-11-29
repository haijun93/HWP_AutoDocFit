"""VERIFY1: 업무 문서 형태의 합성 HWPX 7종을 한/글로 만든다(가짜 기관·인명, 사용자 자료 없음).

사용: python scripts/verify1_make_docs.py --out <폴더>
- Windows + 한/글 COM 필요. DispatchEx 새 인스턴스만 쓰고 끝나면 종료한다. COM 시험 잠금을 잡는다.
- 일부 문단은 처음부터 자간을 좁혀 둔다(좁음 표식 목록은 <폴더>/manifest.json). 처리 뒤 남았는지 보려는 것이다.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

ORG = "가온시 푸른구"
NARROW = -10


class Writer:
    def __init__(self, hwp):
        self.h = hwp
        self.narrow = []   # 처음부터 자간을 좁힌 글(어디: body/cell)

    def shape(self, size=15, bold=False, spacing=0):
        h = self.h
        act, cs = h.HAction, h.HParameterSet.HCharShape
        act.GetDefault("CharShape", cs.HSet)
        cs.Height = int(size * 100)
        cs.Bold = 1 if bold else 0
        for lang in ("Hangul", "Latin", "Hanja", "Japanese", "Other", "Symbol", "User"):
            setattr(cs, "Spacing" + lang, spacing)
        act.Execute("CharShape", cs.HSet)

    def text(self, value):
        h = self.h
        act, it = h.HAction, h.HParameterSet.HInsertText
        act.GetDefault("InsertText", it.HSet)
        it.Text = value
        act.Execute("InsertText", it.HSet)

    def para(self, value="", size=15, bold=False, narrow=False, where="body"):
        self.shape(size, bold, NARROW if narrow else 0)
        if value:
            self.text(value)
        if narrow:
            self.narrow.append({"where": where, "text": value})
        self.h.HAction.Run("BreakPara")

    def page_break(self):
        self.h.HAction.Run("BreakPage")

    def table(self, rows, size=12, narrow_cells=()):
        h = self.h
        self.shape(size)
        act, tc = h.HAction, h.HParameterSet.HTableCreation
        act.GetDefault("TableCreate", tc.HSet)
        tc.Rows, tc.Cols = len(rows), len(rows[0])
        tc.WidthType, tc.HeightType = 0, 0   # 너비: 단에 맞춤
        tc.TableProperties.TreatAsChar = 1   # 글자처럼 취급
        act.Execute("TableCreate", tc.HSet)
        cells = [(r, c, v) for r, row in enumerate(rows) for c, v in enumerate(row)]
        for index, (r, c, value) in enumerate(cells):
            narrow = (r, c) in narrow_cells
            for number, line in enumerate(value.split("\n")):
                if number:
                    act.Run("BreakPara")
                self.shape(size, r == 0 and len(rows) > 1, NARROW if narrow else 0)
                self.text(line)
                if narrow:
                    self.narrow.append({"where": "cell", "text": line})
            if index + 1 < len(cells):
                act.Run("TableRightCell")
        act.Run("CloseEx")
        act.Run("MoveDocEnd")
        act.Run("BreakPara")

    def footnote(self, before, note, after="", size=15):
        h = self.h
        self.shape(size)
        self.text(before)
        h.HAction.Run("InsertFootnote")
        self.text(note)
        h.HAction.Run("CloseEx")
        if after:
            self.shape(size)
            self.text(after)
        h.HAction.Run("BreakPara")

    def picture(self, path, width_mm=90, height_mm=45):
        ctrl = self.h.InsertPicture(str(path), True, 1, False, False, 0, width_mm, height_mm)
        if ctrl is None:
            raise RuntimeError("그림 삽입 실패")
        try:
            props = ctrl.Properties
            props.SetItem("TreatAsChar", 1)
            ctrl.Properties = props
        except Exception as exc:
            print("그림 글자처럼 취급 설정 실패:", exc)
        self.h.HAction.Run("MoveDocEnd")
        self.h.HAction.Run("BreakPara")


# ── 문서 7종 ───────────────────────────────────────────────
def d1_current_issue(w, _picture):
    """현안보고: 1쪽을 조금 넘기는 분량(1쪽 맞춤 확인)."""
    w.para("푸른공원 야간 조명 개선 현안보고", 20, True)
    w.para("2026. 11. 30.  시설관리과 김가상 주무관", 12)
    w.para("□ 추진 배경", 15, True)
    w.para("ㅇ 공원 산책로 조명이 낡아 야간 보행 불편 민원이 지속적으로 접수되고 있음", narrow=True)
    w.para("ㅇ 지난해 대비 야간 이용객이 크게 늘어 안전사고 예방을 위한 선제적인 조치가 필요한 상황임")
    w.para("- 조도 측정 결과 전체 24개 구간 중 9개 구간이 권장 기준에 미달하는 것으로 확인됨")
    w.para("- 노후 등기구는 부품 단종으로 수리가 어려워 고장이 날 때마다 장기간 소등 상태가 반복됨")
    w.para("※ 조도 측정은 해 진 뒤 1시간 이후 보행면 기준으로 실시")
    w.para("□ 현황 및 문제점", 15, True)
    w.para("ㅇ (시설 현황) 보안등 112본, 잔디등 46개를 운영 중이며 설치 후 10년 이상 경과한 시설이 대부분임")
    w.para("ㅇ (민원 현황) 최근 6개월 조명 관련 민원 38건 접수, 이 가운데 절반 이상이 동일 구간에서 반복 발생")
    w.para("ㅇ (관리 문제) 점검 주기가 길어 고장 발견이 늦고, 주민 신고에 의존하는 방식으로 대응하고 있음")
    w.para("□ 개선 방안", 15, True)
    w.para("ㅇ 고효율 발광다이오드 등기구로 단계적 교체하고 점멸 제어기를 설치하여 에너지 사용량을 절감")
    w.para("- 1단계는 조도 미달 9개 구간을 우선 교체하고 2단계에서 나머지 구간을 순차적으로 정비")
    w.para("- 교체 공사 기간에는 임시 조명을 설치하여 야간 통행에 지장이 없도록 조치")
    w.para("ㅇ 월 1회 정기 야간점검을 실시하고 점검 결과를 관리대장에 기록하여 이력 관리 강화")
    w.para("□ 향후 계획", 15, True)
    w.para("ㅇ 2026. 12. 설계 용역 착수, 2027. 3. 공사 발주, 2027. 6. 준공 및 점등 확인")
    w.para("ㅇ 주민설명회를 열어 공사 일정과 우회 동선을 안내하고 의견을 수렴하여 설계에 반영")
    w.para("ㅇ 소요 예산은 추가경정예산에 반영하되 부족분은 다음 연도 본예산으로 확보 추진")
    w.para("ㅇ 준공 후 3개월간 야간 모니터링을 실시하여 눈부심과 빛 공해 민원이 없는지 확인")


def d7_one_page(w, picture):
    """한 쪽을 몇 줄 넘길 만한 현안보고(처리 뒤 쪽 수가 어떻게 되는지 확인)."""
    class Cut(Writer):
        count = 0

        def para(self, *args, **kwargs):
            Cut.count += 1
            if Cut.count <= 20:       # d1의 앞 20문단(마지막 '□ 향후 계획' 아래 두 줄까지)만
                super().para(*args, **kwargs)

    cut = Cut(w.h)
    Cut.count = 0
    d1_current_issue(cut, picture)
    w.narrow.extend(cut.narrow)


def d2_deep_plan(w, _picture):
    """개조식 위계가 깊은 계획서."""
    w.para("2027년 생활안전 마을 만들기 추진계획", 20, True)
    w.para(f"2026. 11.  {ORG} 안전정책과", 12)
    chapters = [("Ⅰ. 추진 개요", "추진 목표"), ("Ⅱ. 현황 분석", "여건 분석"), ("Ⅲ. 세부 추진계획", "중점 과제"),
                ("Ⅳ. 행정 사항", "협조 체계")]
    for number, (title, sub) in enumerate(chapters, 1):
        w.para(title, 16, True)
        for box in (sub, "기대 효과"):
            w.para(f"□ {box}", 15, True)
            w.para("ㅇ 주민이 직접 참여하여 생활 주변의 위험 요소를 발굴하고 개선하는 상시 체계를 마련함",
                   narrow=(number == 2))
            w.para("- 동별 안전지킴이를 구성하고 분기마다 합동 점검을 실시하여 발견 사항을 즉시 공유")
            w.para("· 점검 대상은 어린이 보호구역, 노후 계단, 급경사 보행로, 어두운 골목길 등으로 정함")
            w.para("* 합동 점검에는 관할 지구대와 소방서가 함께 참여하며 필요하면 전문가 자문을 받음", 13)
            w.para("- 발굴한 위험 요소는 처리 기한을 정해 관리하고 완료 여부를 주민에게 알림")
            w.para("※ 긴급한 위험은 절차와 관계없이 우선 조치한 뒤 사후 보고", 13)
    w.para("□ 추진 일정", 15, True)
    w.para("ㅇ 1분기 계획 수립, 2분기 대상지 선정, 3분기 시설 개선, 4분기 성과 평가 및 다음 연도 반영")


def d3_tables(w, _picture):
    """한 칸 표 개요 상자와 여러 칸 표가 섞인 보고서."""
    w.para("전통시장 시설 현대화 사업 결과보고", 20, True)
    w.table([["전통시장 이용 편의를 높이기 위해 추진한 시설 현대화 사업의 결과를 정리하고, 남은 과제와 "
              "내년도 추진 방향을 보고드림. 사업 기간은 2026년 3월부터 10월까지이며 대상은 가온중앙시장 일원임"]],
            size=13, narrow_cells={(0, 0)})
    w.para("□ 사업 개요", 15, True)
    w.para("ㅇ 사업비 4억 2천만 원, 아케이드 보수와 바닥 정비, 공용 화장실 개선을 한 번에 추진")
    w.table([["구분", "계획", "실적", "비고"],
             ["아케이드 보수", "180m", "180m", "누수 구간 전면 교체"],
             ["바닥 정비", "950㎡", "902㎡", "점포 앞 일부는 상인회와 협의 후 제외"],
             ["화장실 개선", "2곳", "2곳", "장애인 편의시설 설치"],
             ["안내 표지", "14개", "16개", "추가 요청 반영"]], narrow_cells={(3, 3)})
    w.para("□ 추진 성과", 15, True)
    w.para("ㅇ 비 오는 날 누수 민원이 사라지고 보행 공간이 넓어져 방문객 만족도가 높아진 것으로 조사됨", narrow=True)
    w.table([["조사 항목", "사업 전", "사업 후"],
             ["이용 편의 만족도", "62점", "81점"],
             ["청결 만족도", "58점", "79점"],
             ["재방문 의향", "67%", "84%"]])
    w.para("□ 향후 과제", 15, True)
    w.para("ㅇ 주차 공간 부족 문제는 인근 공영주차장 이용 시간 지원 방안을 검토하여 해결하겠음")
    w.table([["※ 상세 정산 내역은 회계 부서의 확인을 거쳐 별도로 보고할 예정이며 집행 잔액은 반납 처리함"]], size=12)


def d4_official_attach(w, _picture):
    """쪽 나눔(Ctrl+Enter)과 붙임이 있는 공문형."""
    w.para(f"{ORG}", 18, True)
    w.para("수신  내부결재")
    w.para("제목  2027년 공공도서관 야간 연장 운영 계획 알림", 15, True)
    w.para("1. 관련: 문화교육과-1234(2026. 11. 2.)")
    w.para("2. 위 호와 관련하여 직장인과 학생의 도서관 이용 편의를 높이기 위해 아래와 같이 야간 연장 운영을 "
           "추진하고자 하니 관련 부서에서는 협조하여 주시기 바랍니다.")
    w.para("가. 운영 기간: 2027. 1. 4.부터 2027. 12. 30.까지")
    w.para("나. 운영 시간: 평일 18:00 ~ 22:00(월요일 휴관일 제외)")
    w.para("다. 대상 시설: 가온도서관, 푸른숲도서관 등 2개소", narrow=True)
    w.para("3. 협조 사항: 야간 근무 인력 배치와 보안 점검 일정을 12월 15일까지 회신하여 주시기 바랍니다.")
    w.para("붙임  1. 야간 연장 운영 세부계획 1부.")
    w.para("      2. 근무자 배치 현황 1부.  끝.")
    w.page_break()
    w.para("붙임 1  야간 연장 운영 세부계획", 16, True)
    w.para("□ 운영 방향", 15, True)
    w.para("ㅇ 열람실과 자료실을 함께 개방하되 이용이 적은 어린이실은 기존 시간대로 운영")
    w.para("ㅇ 안전요원 1명을 상시 배치하고 비상 연락 체계를 출입구에 게시")
    w.page_break()
    w.para("붙임 2  근무자 배치 현황", 16, True)
    w.table([["시설", "근무자", "요일"], ["가온도서관", "이모의", "월·수·금"], ["푸른숲도서관", "박예시", "화·목"]])


def d5_review(w, _picture):
    """긴 문장·영문·숫자·괄호가 많은 검토보고."""
    w.para("통합 예약 시스템 도입 검토보고", 20, True)
    w.para("□ 검토 배경", 15, True)
    w.para("ㅇ (현행) 체육시설·강의실·회의실 예약이 부서별 3개 시스템(Web 2개, 전화 접수 1개)으로 나뉘어 있어 "
           "이용자가 회원가입을 반복해야 하고, 담당자는 월 평균 1,250건의 예약을 수기로 대조하고 있는 실정임")
    w.para("ㅇ (요청) 2026년 상반기 주민참여예산 제안(접수번호 2026-PB-0117)에서 Single Sign-On(SSO) 기반의 "
           "통합 예약 창구를 구축해 달라는 의견이 제출되었으며, 선호도 조사 결과 응답자의 72.5%가 찬성함",
           narrow=True)
    w.para("□ 대안 비교", 15, True)
    w.para("ㅇ (1안: 자체 구축) 초기 비용 약 2억 8,000만 원, 연간 유지관리비 3,200만 원(구축비의 11.4%)이며 "
           "API 연계와 개인정보 영향평가(PIA)를 직접 수행해야 하므로 구축 기간이 10개월 이상 필요할 것으로 예상")
    w.para("ㅇ (2안: SaaS 임차) 월 이용료 450만 원(VAT 별도), 5년 총비용 약 2억 7,000만 원으로 도입 기간은 "
           "3개월 내외이나 데이터 반출 조건(CSV/JSON export)과 계약 종료 시 파기 절차를 명확히 해야 함")
    w.para("- 보안 요건: TLS 1.2 이상, 접속 기록 1년 이상 보관, 관리자 2단계 인증(OTP) 적용 여부를 확인")
    w.para("- 성능 요건: 동시 접속 500명 기준 응답 시간 3초 이내(95th percentile), 가용률 99.5% 이상")
    w.para("□ 검토 의견", 15, True)
    w.para("ㅇ 비용 차이는 크지 않으나 도입 기간과 유지 인력을 고려하면 2안이 유리하다고 판단되며, 다만 "
           "3년 차에 이용 실적(예약 건수, 취소율, no-show 비율)을 재평가하여 계속 임차 여부를 결정할 필요가 있음")
    w.para("ㅇ 개인정보 처리 위탁 계약서에 재위탁 제한, 사고 통지 기한(24시간 이내), 손해배상 범위를 반드시 명시")
    w.para("□ 향후 일정", 15, True)
    w.para("ㅇ '26. 12. 제안요청서(RFP) 작성 → '27. 2. 업체 선정(협상에 의한 계약) → '27. 5. 시범 운영")


def d6_picture_footnote(w, picture):
    """그림·각주 포함 문서."""
    w.para("보행환경 개선 사업 현장점검 보고", 20, True)
    w.para("□ 점검 개요", 15, True)
    w.footnote("ㅇ 점검은 보행자 통행이 많은 학교 주변 5개 구간을 대상으로 실시함", "구간 선정은 최근 3년 사고 이력을 기준으로 함")
    w.para("ㅇ 점검 방법은 담당자 현장 확인과 주민 면담을 병행하였음", narrow=True)
    w.para("□ 현장 사진(모식도)", 15, True)
    w.picture(picture)
    w.para("< 점검 구간 위치 모식도 >", 12)
    w.para("□ 확인 결과", 15, True)
    w.footnote("ㅇ 보도 폭이 유효 폭 기준에 미달하는 구간이 2곳 확인되었으며", "유효 폭은 가로수와 시설물을 뺀 실제 통행 폭을 말함",
               " 시설물 이전을 검토할 필요가 있음")
    w.para("ㅇ 횡단보도 앞 점자블록이 파손된 곳은 즉시 보수를 요청하여 이번 주 안에 정비 완료 예정")
    w.para("□ 조치 계획", 15, True)
    w.para("ㅇ 단기 과제는 올해 안에 마무리하고 중장기 과제는 내년 예산에 반영하여 추진")


DOCS = {
    "d1_issue": d1_current_issue,
    "d2_plan": d2_deep_plan,
    "d3_tables": d3_tables,
    "d4_official": d4_official_attach,
    "d5_review": d5_review,
    "d6_picture": d6_picture_footnote,
    "d7_onepage": d7_one_page,
}


def make_picture(path):
    from PIL import Image, ImageDraw
    image = Image.new("RGB", (900, 450), "#e8eef5")
    draw = ImageDraw.Draw(image)
    draw.rectangle((60, 180, 840, 270), fill="#9aa5b1")
    for x in range(100, 840, 120):
        draw.rectangle((x, 220, x + 60, 232), fill="white")
    draw.ellipse((400, 80, 480, 160), fill="#3875ab")
    image.save(path)


def build(out: Path, only=()) -> dict:
    import pythoncom
    import win32com.client
    from docfit_core import hwp_process
    from docfit_core.format_samples import REGISTRY_VALUE

    out.mkdir(parents=True, exist_ok=True)
    picture = out / "diagram.png"
    make_picture(picture)
    record = out / "manifest.json"
    manifest = json.loads(record.read_text(encoding="utf-8")) if only and record.is_file() else {}
    pythoncom.CoInitialize()
    before = hwp_process.hwp_pids()
    hwp = win32com.client.DispatchEx("HwpFrame.HwpObject")
    mine = hwp_process.hwp_pids() - before
    try:
        if not hwp.RegisterModule("FilePathCheckDLL", REGISTRY_VALUE):
            raise RuntimeError("보안 모듈 등록 실패")
        for name, make in DOCS.items():
            if only and name not in only:
                continue
            writer = Writer(hwp)
            make(writer, picture)
            target = out / f"{name}.hwpx"
            if not hwp.SaveAs(str(target), "HWPX", ""):
                raise RuntimeError(f"저장 실패: {name}")
            manifest[name] = {"pages": hwp.PageCount, "narrow": writer.narrow,
                              "description": make.__doc__}
            print(name, "pages", hwp.PageCount, flush=True)
            hwp.Clear(1)
    finally:
        try:
            hwp.Quit()
        finally:
            hwp = None
            pythoncom.CoUninitialize()
            print("started pids", sorted(mine), flush=True)
    record.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--only", default="", help="쉼표로 나눈 문서 이름(없으면 전부)")
    args = parser.parse_args()
    from docfit_core.save_guard import com_test_lock
    with com_test_lock("verify1_make_docs", "합성 문서 생성"):
        build(args.out.resolve(), tuple(filter(None, args.only.split(","))))


if __name__ == "__main__":
    main()
