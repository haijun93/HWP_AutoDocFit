"""VERIFY1: 합성 문서에 '한 번에 적용'을 저장소 소스로 돌리고 전후를 잰다(Windows + 한/글).

사용: python scripts/verify1_apply_pc.py --docs <verify1_make_docs.py 출력 폴더> --out <결과 폴더>
      [--only d1_issue,d2_plan] [--combo all,format,notable,nofit] [--timeout 2400]
- 실행마다 별도 프로세스·별도 한/글 인스턴스(DispatchEx). 시간 초과하면 그 실행이 띄운 한/글 PID만 종료한다.
- 설정은 격리한 APPDATA에 조합별로 만든다. APPDATA가 시험 폴더가 아니면 실행하지 않는다.
- 처리는 scripts/regression_pc.py(화면과 같은 설정 규칙)를 재사용한다. 준말·상용구·서식예시 폴더는 빈 시험 폴더로
  돌리고, 보안 모듈 설치·레지스트리 등록(이미 설치된 것)은 건드리지 않는다.
- 이어 하기: 결과(result.json)가 있는 조합은 건너뛴다.
"""
from __future__ import annotations

import argparse
import faulthandler
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

FULL_LOCK = Path(r"C:\HWP_AUTODOCFIT\.full-test.lock")
COMBOS = {
    "all": {},                                       # 한 번에 적용 기본(자간 포함·표 포함·쪽 맞춤)
    "format": {"all_include_spacing": False},        # 자간 조정 제외
    "notable": {"all_exclude_tables": True},         # 표 제외
    "nofit": {"all_exclude_pagefit": True},          # 페이지 맞춤 제외
}


def layout(app, path: Path, pdf: Path | None = None) -> dict:
    """한/글로 열어 쪽 수와 본문 문단별 시작 쪽·글을 잰다."""
    if not app.Open(str(path), "HWPX", "forceopen:true"):
        raise RuntimeError("열기 실패")
    try:
        paragraphs = []
        number = 0
        while True:
            app.SetPos(0, number, 0)
            if tuple(app.GetPos()[:2]) != (0, number):
                break
            page = app.KeyIndicator()[3]
            app.Run("MoveSelParaEnd")
            text = app.GetTextFile("TEXT", "saveblock") or ""
            app.Run("Cancel")
            paragraphs.append({"page": page, "text": text.strip("\r\n")[:60]})
            number += 1
        result = {"pages": app.PageCount, "paragraphs": paragraphs}
        if pdf:
            result["pdf"] = bool(app.SaveAs(str(pdf), "PDF", ""))
        return result
    finally:
        app.Clear(1)


def child(source: Path, folder: Path, combo: str) -> None:
    appdata = Path(os.environ["APPDATA"]).resolve()
    if folder.parent.parent.resolve() not in appdata.parents:
        raise SystemExit("APPDATA가 시험 결과 폴더 아래가 아닙니다.")
    import pythoncom
    import win32com.client
    import regression_pc
    from docfit_core import hwp_process

    settings = appdata / "HwpAutoDocFit" / "settings.json"
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text(json.dumps({"abbreviation_source": "settings", **COMBOS[combo]}), encoding="utf-8")

    # 한/글 PID 기록: 부모가 시간 초과 때 이 실행이 띄운 것만 종료한다.
    original_register = hwp_process.register_owned

    def register(pids):
        with open(folder / "pids.txt", "a", encoding="ascii") as stream:
            stream.writelines(f"{pid}\n" for pid in pids)
        original_register(pids)

    hwp_process.register_owned = register

    g = regression_pc.앱_불러오기()
    fake_home = folder / "docfit_home"
    fake_home.mkdir(exist_ok=True)
    g["HWP_AUTOMATION_DIR"] = fake_home
    g["보안모듈_초기화"] = lambda: None
    work = folder / "work"
    work.mkdir(exist_ok=True)
    started = time.time()
    with open(folder / "engine.log", "w", encoding="utf-8") as log:
        copy, output, seconds, score, used = regression_pc.처리(g, source, work, None, False, log)
    errors = []
    while not g["gui_queue"].empty():
        event = g["gui_queue"].get_nowait()
        if event and event[0] in ("fatal_error", "document_error"):
            errors.append([str(item) for item in event])
    report = {"document": source.stem, "combo": combo, "seconds": seconds, "score": score, "errors": errors,
              "settings": used, "output": None, "copy_unchanged": copy.read_bytes() == source.read_bytes(),
              "app_version": g.get("APP_VERSION"), "total_seconds": round(time.time() - started, 1)}
    if output:
        report["output"] = str(folder / "result.hwpx")
        shutil.copyfile(output, folder / "result.hwpx")
        pythoncom.CoInitialize()
        before = hwp_process.hwp_pids()
        app = win32com.client.DispatchEx("HwpFrame.HwpObject")
        register(hwp_process.hwp_pids() - before)
        try:
            app.RegisterModule(g["REGISTER_MODULE_NAME"], g["REGISTER_MODULE_VALUE"])
            report["before"] = layout(app, copy, folder / "before.pdf")
            report["after"] = layout(app, folder / "result.hwpx", folder / "after.pdf")
        finally:
            app.Quit()
            app = None
            pythoncom.CoUninitialize()
    (folder / "result.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")


def kill_recorded(folder: Path, log=print) -> None:
    """기록한 PID 가운데 아직 Hwp.exe인 것만 종료한다."""
    from docfit_core import hwp_process
    record = folder / "pids.txt"
    if not record.is_file():
        return
    alive = hwp_process.hwp_pids()
    for pid in {int(line) for line in record.read_text().split()} & alive:
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)
        log(f"시험이 띄운 한/글 종료: {pid}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--docs", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--only", default="")
    parser.add_argument("--combo", default=",".join(COMBOS))
    parser.add_argument("--timeout", type=int, default=2400)
    parser.add_argument("--child", nargs=3, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.child:
        # 시간 초과 직전에 파이썬 호출 위치를 stdout.log에 남긴다(어느 단계에서 멈췄는지).
        faulthandler.dump_traceback_later(max(30, args.timeout - 45), repeat=False)
        child(Path(args.child[0]), Path(args.child[1]), args.child[2])
        faulthandler.cancel_dump_traceback_later()
        return 0
    from docfit_core.save_guard import com_test_lock
    docs = sorted(args.docs.resolve().glob("*.hwpx"))
    if args.only:
        docs = [d for d in docs if d.stem in args.only.split(",")]
    out = args.out.resolve()
    failed = 0
    for source in docs:
        for combo in args.combo.split(","):
            folder = out / source.stem / combo
            if (folder / "result.json").is_file():
                continue
            folder.mkdir(parents=True, exist_ok=True)
            env = dict(os.environ, DOCFIT_FORBID_REAL_DATA="1", PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
            for name in [k for k in env if k.upper().startswith("ONEDRIVE")]:
                env.pop(name)
            # 가짜 사용자 폴더는 실행마다 새로 만든다(앞 실행의 설정·캐시가 섞이지 않게).
            home = out / "_home" / source.stem / combo
            env.update(USERPROFILE=str(home), APPDATA=str(home / "Roaming"), LOCALAPPDATA=str(home / "Local"))
            (home / "Roaming").mkdir(parents=True, exist_ok=True)
            (home / "Local").mkdir(parents=True, exist_ok=True)
            # 엔진의 '이전 작업 임시 폴더 정리'가 실제 임시 폴더를 건드리지 않게 임시 폴더도 따로 둔다.
            (home / "Temp").mkdir(exist_ok=True)
            env.update(TEMP=str(home / "Temp"), TMP=str(home / "Temp"))
            while FULL_LOCK.exists():
                print("전체 시험 잠금 대기", flush=True)
                time.sleep(20)
            with com_test_lock("verify1", f"{source.stem}/{combo}"):
                env["DOCFIT_COM_LOCK_PATH"] = os.environ["DOCFIT_COM_LOCK_PATH"]
                command = [sys.executable, str(Path(__file__).resolve()), "--docs", str(args.docs), "--out", str(out),
                           "--timeout", str(args.timeout), "--child", str(source), str(folder), combo]
                try:
                    with open(folder / "stdout.log", "w", encoding="utf-8") as stream:
                        code = subprocess.run(command, cwd=ROOT, env=env, stdout=stream, stderr=subprocess.STDOUT,
                                              timeout=args.timeout).returncode
                except subprocess.TimeoutExpired:
                    code = "timeout"
                finally:
                    kill_recorded(folder)
            ok = code == 0 and (folder / "result.json").is_file()
            failed += not ok
            summary = json.loads((folder / "result.json").read_text(encoding="utf-8")) if ok else {}
            print(source.stem, combo, code, summary.get("seconds"), summary.get("score"),
                  (summary.get("before") or {}).get("pages"), "->", (summary.get("after") or {}).get("pages"),
                  summary.get("errors"), flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
