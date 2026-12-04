"""BENCHEV2 검색 비교 벤치마크 도구 시험 — Everything·kfind 없이 모의 엔진과 합성 자료만 쓴다."""
from __future__ import annotations

import importlib.util
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bench"))


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


ipc = _load("everything_ipc", ROOT / "bench" / "everything_ipc.py")
bench = _load("search_vs_everything", ROOT / "bench" / "search_vs_everything.py")


def list2(items, flags, total=None):
    """SDK 배치대로 LIST2 응답을 만든다: 머리 5 DWORD, 항목 (flags, data_offset), 자료(길이+UTF-16+NUL, 8바이트 값)."""
    head = 20 + 8 * len(items)
    data = b""
    table = b""
    for is_dir, name, path, size, ft in items:
        table += struct.pack("<2I", 1 if is_dir else 0, head + len(data))
        for bit, s in ((ipc.REQUEST_NAME, name), (ipc.REQUEST_PATH, path)):
            if flags & bit:
                data += struct.pack("<I", len(s)) + s.encode("utf-16-le") + b"\0\0"
        if flags & ipc.REQUEST_SIZE:
            data += struct.pack("<q", size)
        if flags & ipc.REQUEST_DATE_MODIFIED:
            data += struct.pack("<q", ft)
    return struct.pack("<5I", total if total is not None else len(items), len(items), 0, flags, 1) + table + data


class IpcTest(unittest.TestCase):
    def test_instance_name_required_and_never_default_class(self):
        for bad in ("", "  "):
            with self.assertRaises(ValueError):
                ipc.instance_classes(bad)
        classes = ipc.instance_classes("benchev2-1")
        self.assertNotIn(ipc.BASE_CLASS, classes)
        self.assertNotIn("EVERYTHING", classes)
        self.assertIn("EVERYTHING_TASKBAR_NOTIFICATION_(benchev2-1)", classes)

    def test_query2_layout(self):
        buf = ipc.build_query2(0x1234, 77, "보고서 ext:hwp", 1000, ipc.REQUEST_NAME | ipc.REQUEST_PATH, 1)
        self.assertEqual(struct.unpack_from("<7I", buf), (0x1234, 77, 0, 0, 1000, 3, 1))
        self.assertEqual(buf[28:].decode("utf-16-le"), "보고서 ext:hwp\0")

    def test_list2_parse_with_length_prefixed_strings_size_and_date(self):
        flags = ipc.REQUEST_NAME | ipc.REQUEST_PATH | ipc.REQUEST_SIZE | ipc.REQUEST_DATE_MODIFIED
        ft = 116444736000000000 + 1_700_000_000 * 10_000_000
        raw = list2([(False, "예산 집행.hwp", r"E:\자료\2026", 4096, ft), (True, "회의록", r"E:\자료", -1, 0)],
                    flags, total=5)
        total, items = ipc.parse_list2(raw)
        self.assertEqual(total, 5)
        self.assertEqual(items[0].full, r"E:\자료\2026\예산 집행.hwp")
        self.assertEqual((items[0].size, items[0].is_dir), (4096, False))
        self.assertAlmostEqual(items[0].mtime, 1_700_000_000, places=3)
        self.assertTrue(items[1].is_dir)
        self.assertIsNone(items[1].size)

    def test_list2_truncated_rejected(self):
        with self.assertRaises(ValueError):
            ipc.parse_list2(b"\0" * 10)
        with self.assertRaises(ValueError):
            ipc.parse_list2(struct.pack("<5I", 3, 3, 0, 1, 1))


class StatsAndClassifyTest(unittest.TestCase):
    def test_percentile_linear(self):
        self.assertIsNone(bench.percentile([], 0.5))
        self.assertEqual(bench.percentile([5.0], 0.95), 5.0)
        self.assertEqual(bench.percentile([1, 2, 3, 4], 0.5), 2.5)
        self.assertAlmostEqual(bench.percentile(list(range(1, 21)), 0.95), 19.05)
        s = bench.summarize([3, 1, 2])
        self.assertEqual((s["n"], s["median"], s["min"], s["max"]), (3, 2, 1, 3))

    def test_classify_reasons(self):
        c = bench.classify
        self.assertEqual(c("", "docs", "everything", "보고서", "한 낱말", False), "scope_root")
        self.assertEqual(c("a\\예산 집행.hwp", "예산 집행.hwp", "kfind", "예산집행", "붙여 쓴 말", False), "fold_rule")
        self.assertEqual(c("a\\무더위쉼터 운영.hwp", "무더위쉼터 운영.hwp", "kfind", "ㅁㄷㅇㅅㅌ", "초성", False), "ext_syntax")
        self.assertEqual(c("a\\x.hwp", "x.hwp", "everything", "복지정책과\\ 회의록", "경로 조건", False), "path_rule")
        self.assertEqual(c("a\\x.hwp", "보고서.hwp", "kfind", "보고서 size:<1kb", "크기", False), "size_rule")
        self.assertEqual(c("a\\x.hwp", "x.hwp", "kfind", "보고서", "한 낱말", True), "truncated")
        self.assertEqual(c("a\\보고서.hwp", "보고서.hwp", "kfind", "보고서", "한 낱말", False), "unknown")
        self.assertEqual(c("보고서\\x.hwp", "x.hwp", "everything", "보고서", "한 낱말", False), "path_rule")

    def test_oracle_explains_count_difference_by_folding(self):
        E = bench.Entry
        listing = [E("", "docs", True, None, None), E("a\\x 2026.hwp", "x 2026.hwp", False, 1, 0),
                   E("a\\붙임2-026.hwp", "붙임2-026.hwp", False, 1, 0), E("a\\memo.txt", "memo.txt", False, 1, 0)]
        q = {"id": "q", "kind": "숫자", "kfind": "2026", "everything": "2026"}
        self.assertEqual(bench.oracle_counts(q, listing), {"literal": 1, "folded": 2})
        self.assertIsNone(bench.oracle_counts({"kfind": "보고서 -최종", "everything": "보고서 !최종"}, listing))
        data = {"consistency": {"q": {"kfind_total": 2, "everything_total": 1, "count_diff": 1}}}
        bench.annotate_oracle(data, [q], listing)
        self.assertTrue(data["consistency"]["q"]["explained_by_fold"])

    def test_order_avoids_query_extension_adjacency(self):
        qs = [{"kfind": t} for t in ("보고서", "보고서 -최종", "보고서 size:<1kb", "예산", "예산 집행", "2026", "회의록")]
        for seed in range(20):
            order = bench.order_avoiding_extension(qs, seed)
            self.assertEqual(sorted(q["kfind"] for q in order), sorted(q["kfind"] for q in qs))
            for a, b in zip(order, order[1:]):
                self.assertFalse(b["kfind"].startswith(a["kfind"]), (a, b))


class SafetyTest(unittest.TestCase):
    def test_child_env_forbids_real_data_and_drops_onedrive(self):
        old = dict(os.environ)
        try:
            os.environ["OneDrive"] = r"C:\Users\someone\OneDrive"
            os.environ["OneDriveConsumer"] = r"C:\Users\someone\OneDrive"
            with tempfile.TemporaryDirectory() as t:
                env = bench.child_env(Path(t))
                self.assertEqual(env["DOCFIT_FORBID_REAL_DATA"], "1")
                self.assertFalse([k for k in env if "onedrive" in k.lower()])
                for k in ("USERPROFILE", "APPDATA", "LOCALAPPDATA"):
                    self.assertTrue(env[k].startswith(t), k)
        finally:
            os.environ.clear()
            os.environ.update(old)

    def test_everything_ini_indexes_only_given_folders(self):
        with tempfile.TemporaryDirectory() as t:
            e = bench.EverythingEngine(Path(t) / "없음.exe", Path(t))
            self.assertFalse(e.available)
            self.assertTrue(e.instance.startswith("benchev2-"))
            ini = Path(t) / "x.ini"
            e._write_ini([Path(r"E:\합성\docs")], ini)
            text = ini.read_text(encoding="utf-8")
            self.assertIn('folders="E:\\\\합성\\\\docs"', text)  # ini 는 '\'를 이스케이프로 읽는다
            for key in ("auto_include_fixed_volumes=0", "auto_include_removable_volumes=0",
                        "auto_include_fixed_refs_volumes=0", "app_data=0", "allow_http_server=0",
                        "allow_etp_server=0", "check_for_updates_on_startup=0"):
                self.assertIn(key, text)
            self.assertNotIn("run_on_system_startup", text)  # 자동 실행 설정은 아예 쓰지 않는다

    def test_kfind_missing_exe_is_unavailable_not_guessed(self):
        with tempfile.TemporaryDirectory() as t:
            k = bench.KfindEngine(Path(t) / "kfind.exe", Path(t))
            self.assertFalse(k.available)
            self.assertTrue(k.pipe.startswith("\\\\.\\pipe\\benchev2-"))
            self.assertNotIn("HwpAutoDocFit.Index", k.pipe)

    def test_real_mode_needs_roots_and_exact_confirmation(self):
        with tempfile.TemporaryDirectory() as t:
            out = Path(t) / "out"
            self.assertEqual(bench.main(["--real", "--work", t, "--out", str(out)]), 2)
            self.assertEqual(bench.main(["--real", "--roots", t, "--yes", "예", "--work", t, "--out", str(out)]), 1)
            self.assertFalse(out.exists())


class MockRunTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cfg = bench.Config(scales=[700], rounds=2, repeats=2, realtime_files=1, idle_s=0.0, mode="mock")
        cls.result = bench.run(cfg, Path(cls.tmp.name), None, None, log=lambda *_: None)
        cls.md = bench.render_markdown(cls.result)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_latency_rounds_and_na(self):
        d = self.result["scales"]["700"]
        self.assertEqual(d["files"], 700)
        self.assertEqual(len(d["rounds"]), 2)
        k, e = d["latency"]["kfind"], d["latency"]["everything"]
        self.assertEqual(k["q01"]["cold"]["n"], 2)  # 회차마다 차가운 1회
        self.assertEqual(k["q01"]["warm"]["n"], 4)  # 회차 × 반복
        self.assertEqual(k["q01"]["first"]["n"], 4)
        self.assertEqual(e["q08"]["warm"]["n"], 0)  # 초성: Everything 해당 없음 → 보내지 않음
        self.assertEqual(k["q22"]["warm"]["n"], 0)  # 정규식: 몽땅검색 해당 없음
        self.assertIn("해당 없음", self.md)
        self.assertIn("모의 실행", self.md)

    def test_consistency_reason_and_top1(self):
        d = self.result["scales"]["700"]
        c = d["consistency"]["q05"]  # '예산집행' — 모의 몽땅검색(접어 비교)만 띄어 쓴 이름을 찾는다
        self.assertGreater(c["kfind_total"], 0)
        self.assertEqual(c["everything_total"], 0)
        self.assertEqual(c["reasons"], {"kfind:fold_rule": c["only_kfind"]})
        self.assertEqual(d["consistency"]["q01"]["count_diff"], 0)
        self.assertIn("kfind", d["top1"])
        self.assertEqual(d["top1"]["kfind"]["sort"], "relevance")
        self.assertEqual(d["top1"]["everything"]["sort"], "name")
        rt = d["rounds"][0]["realtime"]
        self.assertEqual(rt["kfind"]["timeouts"] + len(rt["kfind"]["ms"]), 1)

    def test_raw_result_has_no_absolute_paths(self):
        import json
        blob = json.dumps(self.result, ensure_ascii=False)
        self.assertNotIn(self.tmp.name, blob)
        self.assertNotIn(self.tmp.name.replace("\\", "\\\\"), blob)


class EverythingUnavailableTest(unittest.TestCase):
    def test_failing_everything_is_reported_unmeasured_and_kfind_still_measured(self):
        with tempfile.TemporaryDirectory() as t:
            cfg = bench.Config(scales=[650], rounds=1, repeats=1, realtime_files=0, idle_s=0.0, mode="mock")
            factory = lambda: [bench.FakeEngine("kfind", "모의 몽땅검색", "folded"),  # noqa: E731
                               bench.FakeEngine("everything", "모의 Everything", "literal",
                                                fail_start="별도 인스턴스를 만들 수 없음")]
            r = bench.run(cfg, Path(t), None, None, log=lambda *_: None, engine_factory=factory)
            self.assertFalse(r["engines"]["everything"]["available"])
            self.assertIn("별도 인스턴스", r["engines"]["everything"]["reason"])
            d = r["scales"]["650"]
            self.assertNotIn("everything", d["latency"])
            self.assertEqual(d["latency"]["kfind"]["q01"]["warm"]["n"], 1)
            md = bench.render_markdown(r)
            self.assertIn("**측정 못 함**", md)
            self.assertNotIn("Every 건수 | 0", md)
            row = next(line for line in md.splitlines() if line.startswith("| `보고서` | 한 낱말"))
            self.assertIn("측정 못 함", row)


if __name__ == "__main__":
    unittest.main()
