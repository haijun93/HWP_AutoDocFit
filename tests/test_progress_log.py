"""단계별 진행·시간 기록(PROGLOG1): 기록만 남기고 한/글 호출과 처리 순서는 바꾸지 않는다."""
from pathlib import Path
import runpy
import threading
import unittest
from unittest.mock import patch


class FakeClock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class RecorderTest(unittest.TestCase):
    def setUp(self):
        from docfit_core import progress_log
        self.module = progress_log
        self.clock = FakeClock()
        self.lines = []
        self.recorder = progress_log.Recorder(self.lines.append, clock=self.clock, interval=30)

    def test_stage_start_and_end_with_duration_and_counts(self):
        self.recorder.stage('본문 자간·단어 분리 조정')
        for position in ((0, 3, 0), (0, 3, 40), (0, 4, 0)):
            self.recorder.tick(position)
        self.clock.advance(12.5)
        self.recorder.stage('짧은 마지막 줄 병합')
        self.assertIn('[진행] 시작: 본문 자간·단어 분리 조정', self.lines[0])
        self.assertEqual(self.lines[1], '[진행] 끝: 본문 자간·단어 분리 조정 12.5초 (순회 3회·문단 2개)')
        self.assertIn('[진행] 시작: 짧은 마지막 줄 병합', self.lines[2])
        self.assertIn('문서 시작 뒤 12초', self.lines[2])

    def test_same_stage_marked_again_is_one_stage(self):
        self.recorder.stage('제목·개요·붙임 선행 서식')
        self.clock.advance(3)
        self.recorder.stage('제목·개요·붙임 선행 서식')
        self.clock.advance(4)
        self.recorder.close()
        self.assertEqual(len(self.lines), 2)
        self.assertIn('7.0초', self.lines[1])

    def test_alive_record_only_after_interval_and_tells_slow_from_stuck(self):
        self.recorder.stage('짧은 마지막 줄 병합')
        self.recorder.command('MoveNextChar')
        self.recorder.tick((0, 7, 0))
        self.clock.advance(29)
        self.recorder.beat()
        self.assertEqual(len(self.lines), 1)
        self.clock.advance(1)
        self.recorder.beat()
        self.assertEqual(self.lines[1], '[진행] 계속: 짧은 마지막 줄 병합 30초 경과, 순회 1회·문단 1개, '
                                        '현재 목록 0·문단 7, 한/글 명령 1회(마지막 MoveNextChar, 30초 전)')
        self.assertTrue(self.lines[1].startswith(self.module.ALIVE_PREFIX))
        self.recorder.beat()                       # 방금 기록했으면 다시 쓰지 않는다.
        self.assertEqual(len(self.lines), 2)
        self.clock.advance(30)
        self.recorder.beat()                       # 명령 수가 그대로이고 '초 전'이 늘면 한 호출에서 멈춘 것이다.
        self.assertIn('명령 1회(마지막 MoveNextChar, 60초 전)', self.lines[2])

    def test_failing_log_port_never_breaks_processing(self):
        def broken(_line):
            raise OSError('로그 실패')

        recorder = self.module.Recorder(broken, clock=self.clock)
        recorder.stage('저장')
        self.clock.advance(60)
        recorder.beat()
        recorder.close()

    def test_lines_are_masked(self):
        self.recorder.stage(r'열기 C:\Users\someone\a.hwp someone@example.com')
        self.assertNotIn('someone', self.lines[0])

    def test_background_thread_writes_alive_record_while_work_blocks(self):
        written = threading.Event()
        lines = []

        def emit(line):
            lines.append(line)
            if line.startswith(self.module.ALIVE_PREFIX):
                written.set()

        self.module.start(emit, interval=0.02)
        try:
            self.module.stage('저장')
            self.assertTrue(written.wait(5), lines)   # 처리 스레드가 아무것도 하지 않아도 기록이 남는다.
        finally:
            self.module.stop()
        count = len(lines)
        self.assertFalse(any(t.name == self.module.THREAD_NAME and t.is_alive() for t in threading.enumerate()))
        self.module.tick((0, 1, 0))                   # 끝난 뒤의 호출은 아무 일도 하지 않는다.
        self.module.command('MoveDocEnd')
        self.assertEqual(len(lines), count)


class FakeHwp:
    """문단 3개짜리 본문. 불린 COM 호출을 모두 적는다."""

    def __init__(self):
        self.calls = []
        self.pos = (0, 0, 0)

    def GetPos(self):
        self.calls.append('GetPos')
        return self.pos

    def Run(self, command):
        self.calls.append(command)
        if command == 'MoveParaEnd':
            self.pos = (0, self.pos[1], 10)
        elif command == 'MoveNextChar' and self.pos[1] < 2:
            self.pos = (0, self.pos[1] + 1, 0)
        return True


class EngineWiringTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ns = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'hwp-auto-docfit.py'))
        cls.g = cls.ns['단계시간_시작'].__globals__

    def run_document(self, hwp, clock=None):
        """실제 문서_처리 → 단계 표시 → 문단 순회 경로를 돌리고 진행 기록을 돌려준다."""
        from docfit_engine.pipeline import PipelineCallbacks
        g = self.g
        progress, summary = [], []

        def body(파일, index, total, 문장부호기능=True):
            g['단계표시']('본문 자간·단어 분리 조정')
            while g['다음_문단으로_진행']():
                pass
            g['단계표시']('저장')
            return True

        # 본문 함수와 로그 함수는 시험용으로 바꾸고, 문단 이동·hwp_run 은 실제 엔진 코드를 쓴다.
        with patch.dict(g, {'_문서_처리_본체': body, '로그': summary.append, 'hwp': hwp}):
            self.assertTrue(g['문서_처리'](r'C:\Users\someone\비밀 보고서.hwp', 1, 1,
                                      callbacks=PipelineCallbacks(log=progress.append)))
        return progress, summary

    def test_document_run_records_stages_and_paragraph_counts(self):
        progress, summary = self.run_document(FakeHwp())
        text = '\n'.join(progress)
        self.assertIn('[진행] 시작: 본문 자간·단어 분리 조정', text)
        self.assertRegex(text, r'\[진행\] 끝: 본문 자간·단어 분리 조정 \d+\.\d초 \(순회 3회·문단 3개\)')
        self.assertRegex(text, r'\[진행\] 끝: 저장 \d+\.\d초')
        self.assertNotIn('비밀', text)
        self.assertNotIn('someone', text)
        self.assertEqual(len(summary), 4)          # 기존 처리 시간 요약은 그대로다.

    def test_recording_does_not_add_hwp_calls(self):
        recorded, plain = FakeHwp(), FakeHwp()
        self.run_document(recorded)
        from docfit_core import progress_log
        with patch.object(progress_log, 'start', lambda *a, **k: None):
            progress, _ = self.run_document(plain)
        self.assertEqual(progress, [])
        self.assertEqual(recorded.calls, plain.calls)
        self.assertTrue(recorded.calls)


class StageBoardSignalTest(unittest.TestCase):
    def test_alive_record_does_not_count_as_processing_signal(self):
        # 생존 기록이 '마지막 처리 신호'를 새로 고치면 화면의 '한글 응답 대기' 안내가 가려진다.
        from docfit_core import progress_log
        self.assertFalse(progress_log.is_processing_signal(progress_log.ALIVE_PREFIX + ' 저장 30초 경과'))
        self.assertTrue(progress_log.is_processing_signal('[진행] 시작: 저장'))
        self.assertTrue(progress_log.is_processing_signal('본문 자간조정'))
        source = (Path(__file__).resolve().parents[1] / 'docfit_ui' / 'legacy.py').read_text(encoding='utf-8')
        self.assertIn('is_processing_signal', source)


if __name__ == '__main__':
    unittest.main()
