"""BENCHEV4: 비교용 Everything(별도 인스턴스)의 색인 범위 안전 장치 시험.

Everything·kfind 를 띄우지 않는다. 실제 `EverythingEngine` 코드를 그대로 쓰되 프로세스(Popen)와 IPC 클라이언트만
가짜로 바꾼다. 가짜 IPC 는 합성 폴더의 항목을 돌려주고, 시험에 따라 '대상 밖' 가짜 경로(존재하지 않는 드라이브
이름)를 섞는다. 실제 사용자 폴더·드라이브는 읽지 않는다.
"""
from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bench"))
sys.path.insert(0, str(ROOT))


def _load(name: str, path: Path):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


ipc = _load("everything_ipc", ROOT / "bench" / "everything_ipc.py")
bench = _load("search_vs_everything", ROOT / "bench" / "search_vs_everything.py")

OUTSIDE = r"Q:\밖\비밀문서.hwp"  # 존재하지 않는 가짜 경로(대상 밖 항목 흉내)


def make_corpus(base: Path, n: int = 12) -> Path:
    root = base / "합성" / "docs"
    (root / "가람시").mkdir(parents=True)
    (root / "나래군").mkdir()
    for i in range(n):
        sub = root / ("가람시" if i % 2 else "나래군")
        (sub / f"보고서{i:02d}.hwp").write_bytes(b"x")
    return root


def items_of(roots) -> list:
    out = []
    for r in roots:
        r = Path(r)
        out.append(ipc.Item(r.name, str(r.parent), True))
        for dirpath, dirs, files in os.walk(r):
            for d in dirs:
                out.append(ipc.Item(d, dirpath, True))
            for f in files:
                out.append(ipc.Item(f, dirpath, False, 1))
    return out


class FakeIpc:
    """가짜 Everything IPC. items 는 '색인된' 항목, leak_on_query 는 일반 질의에만 섞일 대상 밖 항목."""

    calls: list = []

    def __init__(self, items, leak_on_query=None):
        self.items = list(items)
        self.leak_on_query = list(leak_on_query or [])
        self.queries = []

    def find(self):
        return "EVERYTHING_TASKBAR_NOTIFICATION_(fake)"

    def version(self):
        return "1.4.1.0"

    def query(self, text, max_results, sort="name", timeout=30.0, flags=None, offset=0):
        self.queries.append((text, max_results, offset))
        pool = self.items
        if text not in ("", "*"):
            pool = [i for i in self.items if text.casefold() in i.name.casefold()] + self.leak_on_query
        return len(pool), pool[offset:offset + max_results]

    def close(self):
        pass


class FakeProc:
    def __init__(self, args, **kw):
        self.args = args
        self.pid = 424242
        self.running = True
        self.terminated = False

    def poll(self):
        return None if self.running else 0

    def terminate(self):
        self.running, self.terminated = False, True

    def wait(self, timeout=None):
        return 0

    def kill(self):
        self.running = False


class Harness:
    """EverythingEngine 를 가짜 Popen·IPC 로 띄운다."""

    def __init__(self, test: unittest.TestCase, base: Path):
        self.base = base
        self.exe = base / "src" / "Everything.exe"
        self.exe.parent.mkdir(parents=True)
        self.exe.write_bytes(b"MZ")
        self.procs: list[FakeProc] = []
        self.ipc: FakeIpc | None = None
        self.items_fn = None
        self.leak = None
        p1 = mock.patch.object(bench.subprocess, "Popen", side_effect=self._popen)
        p2 = mock.patch.object(bench.ipc, "IpcClient", side_effect=self._client)
        p3 = mock.patch.object(bench.time, "sleep", lambda *_: None)
        for p in (p1, p2, p3):
            p.start()
            test.addCleanup(p.stop)

    def _popen(self, args, **kw):
        p = FakeProc(args, **kw)
        self.procs.append(p)
        return p

    def _client(self, instance, pid):
        self.ipc = FakeIpc(self.items_fn(), self.leak)
        return self.ipc

    def engine(self):
        return bench.EverythingEngine(self.exe, self.base / "engines")


@unittest.skipUnless(sys.platform == "win32", "EverythingEngine 은 Windows 에서만 쓸 수 있음")
class EverythingScopeGuardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.root = make_corpus(self.base)
        self.h = Harness(self, self.base)
        self.expected = len(bench.walk(self.root))

    def test_in_scope_index_passes_and_records_scope_check(self):
        self.h.items_fn = lambda: items_of([self.root])
        e = self.h.engine()
        info = e.start([self.root], self.expected)
        self.assertEqual(info["scope_check"]["outside"], 0)
        self.assertEqual(info["scope_check"]["total"], self.expected)
        self.assertEqual(info["scope_check"]["expected"], self.expected)
        r = e.query("보고서", 100)
        self.assertIsNone(r.error)
        self.assertTrue(r.rels and all(not x.startswith("!") for x in r.rels))
        e.stop()

    def test_extra_items_beyond_tolerance_abort_kill_and_remove_temp(self):
        self.h.items_fn = lambda: items_of([self.root]) + [ipc.Item(f"남의파일{i}.txt", r"Q:\밖", False) for i in range(50)]
        e = self.h.engine()
        with self.assertRaises(bench.ScopeViolation) as cm:
            e.start([self.root], self.expected)
        msg = str(cm.exception)
        self.assertIn("범위가 맞지 않아 중단했어요", msg)
        self.assertNotIn("Q:", msg)  # 대상 밖 경로는 오류 문구에도 남기지 않는다
        self.assertNotIn("남의파일", msg)
        self.assertTrue(self.h.procs[0].terminated)
        self.assertFalse((self.base / "engines" / "everything").exists())
        self.assertIsNone(e.proc)

    def test_same_count_but_outside_path_is_caught_by_path_check(self):
        def swapped():
            items = items_of([self.root])
            items[-1] = ipc.Item("비밀문서.hwp", r"Q:\밖", False)
            return items
        self.h.items_fn = swapped
        e = self.h.engine()
        with self.assertRaises(bench.ScopeViolation):
            e.start([self.root], self.expected)
        self.assertTrue(self.h.procs[0].terminated)
        self.assertFalse((self.base / "engines" / "everything").exists())

    def test_sibling_folder_with_same_prefix_is_outside(self):
        # 'docs' 와 이름 앞부분만 같은 'docs2' 는 대상 밖이다(문자열 앞부분 비교 함정).
        def sibling():
            items = items_of([self.root])
            items[-1] = ipc.Item("x.hwp", str(self.root) + "2", False)
            return items
        self.h.items_fn = sibling
        with self.assertRaises(bench.ScopeViolation):
            self.h.engine().start([self.root], self.expected)

    def test_too_few_items_also_abort(self):
        self.h.items_fn = lambda: items_of([self.root])[:3]
        e = self.h.engine()
        with self.assertRaises(bench.ScopeViolation):
            e.start([self.root], self.expected)

    def test_query_returning_outside_item_aborts_without_recording_path(self):
        self.h.items_fn = lambda: items_of([self.root])
        self.h.leak = [ipc.Item("비밀문서.hwp", r"Q:\밖", False)]
        e = self.h.engine()
        e.start([self.root], self.expected)
        with self.assertRaises(bench.ScopeViolation) as cm:
            e.query("보고서", 100)
        self.assertNotIn("비밀문서", str(cm.exception))
        self.assertTrue(self.h.procs[0].terminated)
        self.assertFalse((self.base / "engines" / "everything").exists())

    def test_no_result_paths_are_requested_before_count_check(self):
        # ③ 전체 항목 수 확인 전에는 경로가 담긴 응답(상한 > 0)을 받지 않는다.
        self.h.items_fn = lambda: items_of([self.root]) + [ipc.Item(f"남{i}", r"Q:\밖", False) for i in range(50)]
        e = self.h.engine()
        with self.assertRaises(bench.ScopeViolation):
            e.start([self.root], self.expected)
        self.assertTrue(all(limit == 0 for _, limit, _ in self.h.ipc.queries), self.h.ipc.queries)

    def test_ini_and_command_line_force_folder_only_and_no_service(self):
        self.h.items_fn = lambda: items_of([self.root])
        e = self.h.engine()
        e.start([self.root], self.expected)
        ini = next((self.base / "engines" / "everything").glob("*.ini")).read_text(encoding="utf-8")
        for key in ("auto_include_fixed_volumes=0", "auto_include_removable_volumes=0",
                    "auto_include_fixed_refs_volumes=0", "auto_include_removable_refs_volumes=0",
                    "ntfs_volume_guids=\n", "ntfs_volume_paths=\n", "ntfs_volume_includes=\n",
                    "refs_volume_guids=\n", "refs_volume_includes=\n", "filelists=\n"):
            self.assertIn(key, ini)
        self.assertIn(f"service_pipe_name={e.service_pipe}", ini)
        self.assertNotIn("Everything Service", e.service_pipe)
        args = self.h.procs[0].args
        # 명령줄 '-service-pipe-name' 은 1.4.1.1032 에서 인스턴스를 바로 끝내므로 ini 로만 준다(실측).
        self.assertNotIn("-service-pipe-name", args)
        self.assertEqual(args[args.index("-instance") + 1], e.instance)
        self.assertNotIn("-rescan-all", args)
        self.assertNotIn("-admin", args)
        e.stop()

    def test_folder_mode_allows_only_chosen_folder_and_app_realtime_folder(self):
        # ④ 내 폴더 선택(real 모드): 대상 = 고른 폴더 + 앱이 만든 실시간 시험 폴더. 기대 건수는 직접 훑어 센다.
        rt = self.base / "work" / "realtime"
        rt.mkdir(parents=True)
        self.h.items_fn = lambda: items_of([self.root, rt])
        e = self.h.engine()
        info = e.start([self.root, rt], 0)
        self.assertEqual(info["scope_check"]["outside"], 0)
        e.stop()
        self.h.items_fn = lambda: items_of([self.root, rt]) + [ipc.Item("부모의파일.txt", str(self.root.parent), False)]
        with self.assertRaises(bench.ScopeViolation):
            self.h.engine().start([self.root, rt], 0)

    def test_run_aborts_whole_compare_and_stops_other_engine(self):
        self.h.items_fn = lambda: items_of([self.root])
        self.h.leak = [ipc.Item("비밀문서.hwp", r"Q:\밖", False)]
        kfind = bench.FakeEngine("kfind", "모의 몽땅검색", "folded")
        stopped = []
        orig = kfind.stop
        kfind.stop = lambda: (stopped.append(True), orig())
        cfg = bench.Config(scales=[0], rounds=1, repeats=1, realtime_files=0, idle_s=0.0, mode="real",
                           real_roots=[str(self.root)])
        work = self.base / "runwork"
        with self.assertRaises(bench.ScopeViolation):
            bench.run(cfg, work, None, None, log=lambda *_: None,
                      engine_factory=lambda: [kfind, bench.EverythingEngine(self.h.exe, work / "engines")])
        self.assertTrue(stopped)
        self.assertTrue(all(p.terminated for p in self.h.procs))


class KfindScopeGuardTest(unittest.TestCase):
    def test_kfind_query_outside_item_aborts(self):
        with tempfile.TemporaryDirectory() as t:
            k = bench.KfindEngine(Path(t) / "kfind.exe", Path(t))
            k.root_norm = bench.norm_path(r"E:\합성\docs")
            k.allowed = bench.scope_roots([Path(r"E:\합성\docs")])
            k._req = lambda payload, timeout=30.0: {"total": 1, "items": [{"dir": r"Q:\밖", "name": "비밀.hwp"}]}
            with self.assertRaises(bench.ScopeViolation) as cm:
                k.query("비밀", 10)
            self.assertNotIn("비밀.hwp", str(cm.exception))


class ScopeHelpersTest(unittest.TestCase):
    def test_in_scope_rules(self):
        allowed = bench.scope_roots([Path(r"E:\합성\docs")])
        self.assertTrue(bench.in_scope(r"E:\합성\docs", allowed))
        self.assertTrue(bench.in_scope(r"e:\합성\DOCS\가람시\a.hwp", allowed))
        self.assertFalse(bench.in_scope(r"E:\합성\docs2\a.hwp", allowed))
        self.assertFalse(bench.in_scope(r"E:\합성", allowed))
        self.assertFalse(bench.in_scope(r"E:\합성\docs\..\x", allowed))
        self.assertFalse(bench.in_scope("", allowed))

    def test_cli_reports_scope_abort_plainly(self):
        with tempfile.TemporaryDirectory() as t, \
                mock.patch.object(bench, "run", side_effect=bench.ScopeViolation("Everything", "시험")):
            import io
            import contextlib
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = bench.main(["--mock", "--work", t, "--out", str(Path(t) / "out")])
            self.assertEqual(code, 3)
            self.assertIn("범위가 맞지 않아 중단했어요", buf.getvalue())
            self.assertFalse((Path(t) / "out").exists())


class ServiceScopeAbortTest(unittest.TestCase):
    """앱 서비스: 범위 위반이면 '실패'와 쉬운 말 안내, 결과 없음, 임시 폴더 정리."""

    def test_service_reports_plain_message_and_cleans(self):
        import time
        from docfit_app import search_compare_service as scs

        class Leaky(bench.FakeEngine):
            def query(self, text, limit, sort="name"):
                raise bench.ScopeViolation(self.label, "질의 결과에 대상 폴더 밖 항목이 보임")

        with tempfile.TemporaryDirectory() as t:
            def factory(work, kexe, eexe):
                return [bench.FakeEngine("kfind", "모의 몽땅검색", "folded"), Leaky("everything", "모의 Everything", "literal")]
            svc = scs.SearchCompareService(
                lambda: True, work_base=Path(t) / "work", bench_loader=lambda: bench,
                everything_finder=lambda: Path("C:/fake/Everything.exe"), kfind_finder=lambda: Path("C:/fake/kfind.exe"),
                busy=lambda: False, engine_factory=factory,
                configs={"quick": bench.Config(scales=[700], rounds=1, repeats=1, realtime_files=0, idle_s=0.0,
                                               mode="mock")},
                register_atexit=False, poll_s=0.01)
            svc.start({"scope": "quick"})
            t0 = time.time()
            while svc.state()["running"] and time.time() - t0 < 60:
                time.sleep(0.05)
            st = svc.state()
            self.assertEqual(st["state"], "failed")
            self.assertTrue(st["message"].startswith("범위가 맞지 않아 중단했어요"), st["message"])
            self.assertNotIn("ScopeViolation", st["message"])
            self.assertNotIn("view", st)
            self.assertEqual([p for p in (Path(t) / "work").iterdir()], [])


if __name__ == "__main__":
    unittest.main()
