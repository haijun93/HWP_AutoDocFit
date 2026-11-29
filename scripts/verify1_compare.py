"""VERIFY1: 처리 전후 HWPX와 쪽 측정값을 비교한다(한/글 없이 실행).

사용: python scripts/verify1_compare.py --docs <합성 문서 폴더> --run <verify1_apply_pc.py 결과 폴더> [--json 파일]
- 글: 위치(본문·표 칸·각주)별로 공백을 뺀 글자 순서가 같은지, 공백만 달라진 문단은 몇 개인지.
- 모양: 문단별 줄 간격·첫 줄(내어쓰기)·왼쪽 여백·쪽 나눔, 글자 간격(자간).
- 개체: 표·그림·각주 수.
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
import zipfile
from collections import Counter
from pathlib import Path

from defusedxml.ElementTree import fromstring


def local(tag):
    return tag.rsplit("}", 1)[-1]


def squeeze(text):
    return re.sub(r"\s+", "", text)


def child(element, name):
    return next((c for c in element if local(c.tag) == name), None)


def default_branch(element):
    """paraPr의 hp:switch는 default(없으면 첫 가지)를 펼쳐 본다."""
    for node in element:
        if local(node.tag) == "switch":
            branch = child(node, "default")
            if branch is None:
                branch = node[0]
            yield from default_branch(branch)
        else:
            yield node


def read_header(archive):
    root = fromstring(archive.read("Contents/header.xml"))
    chars, paras = {}, {}
    for node in root.iter():
        name = local(node.tag)
        if name == "charPr":
            spacing = child(node, "spacing")
            chars[node.get("id")] = int(spacing.get("hangul", 0)) if spacing is not None else 0
        elif name == "paraPr":
            info = {"line": None, "intent": 0, "left": 0, "prev": 0, "next": 0, "break_before": False}
            for part in default_branch(node):
                kind = local(part.tag)
                if kind == "lineSpacing":
                    info["line"] = f"{part.get('type')}:{part.get('value')}"
                elif kind == "margin":
                    for item in part:
                        key = local(item.tag)
                        if key in info:
                            info[key] = int(item.get("value", 0))
                elif kind == "breakSetting":
                    info["break_before"] = part.get("pageBreakBefore") == "1"
            paras[node.get("id")] = info
    return chars, paras


def read_document(path):
    paragraphs, objects = [], Counter()
    with zipfile.ZipFile(path) as archive:
        chars, paras = read_header(archive)
        sections = sorted((n for n in archive.namelist() if re.fullmatch(r"Contents/section\d+\.xml", n)),
                          key=lambda n: int(re.search(r"\d+", n.split("/")[-1]).group()))

        def paragraph(node, where):
            entry = {"where": where, "runs": [], "page_break": node.get("pageBreak") == "1",
                     **paras.get(node.get("paraPrIDRef"), {})}
            paragraphs.append(entry)   # 문서 순서: 문단, 그다음 그 안의 표 칸·각주
            for run in node:
                if local(run.tag) != "run":
                    continue
                spacing = chars.get(run.get("charPrIDRef"), 0)
                for item in run:
                    if local(item.tag) == "t":
                        text = "".join(item.itertext()) if len(item) else (item.text or "")
                        if len(item):   # 글 사이의 탭·묶음 빈칸 등
                            text = item.text or ""
                            for inner in item:
                                text += {"tab": "\t", "fwSpace": " ", "nbSpace": " ",
                                         "lineBreak": "\n"}.get(local(inner.tag), "") + (inner.tail or "")
                        if text:
                            entry["runs"].append((spacing, text))
                    else:
                        nested(item, where)
            entry["text"] = "".join(text for _, text in entry["runs"])

        def nested(node, where):
            name = local(node.tag)
            if name in ("tbl", "pic", "footNote"):
                objects[name] += 1
            if name == "tbl":
                where = "cell"
            elif name == "footNote":
                where = "footnote"
            elif name in ("header", "footer", "endNote", "drawText"):
                where = name
            for item in node:
                if local(item.tag) == "p":
                    paragraph(item, where)
                else:
                    nested(item, where)

        for name in sections:
            for node in fromstring(archive.read(name)):
                if local(node.tag) == "p":
                    paragraph(node, "body")
    return paragraphs, objects


def compare_text(before, after):
    """위치별 글 비교. 공백을 뺀 글자열이 같으면 유실·변형 없음."""
    result = {}
    for where in sorted({p["where"] for p in before + after}):
        old = [p["text"] for p in before if p["where"] == where]
        new = [p["text"] for p in after if p["where"] == where]
        old_full, new_full = [t for t in old if squeeze(t)], [t for t in new if squeeze(t)]
        same = squeeze("".join(old)) == squeeze("".join(new))
        item = {"paragraphs": [len(old), len(new)], "nonempty": [len(old_full), len(new_full)],
                "chars": [len(squeeze("".join(old))), len(squeeze("".join(new)))], "same_ignoring_space": same,
                "space_changes": [], "differences": []}
        matcher = difflib.SequenceMatcher(None, [squeeze(t) for t in old_full], [squeeze(t) for t in new_full],
                                          autojunk=False)
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag == "equal":
                item["space_changes"] += [[a, b] for a, b in zip(old_full[i1:i2], new_full[j1:j2]) if a != b]
            else:
                item["differences"].append([tag, old_full[i1:i2], new_full[j1:j2]])
        result[where] = item
    return result


def paired(before, after):
    """공백을 뺀 글이 같은 비어 있지 않은 문단끼리 짝짓는다."""
    old = [p for p in before if squeeze(p["text"])]
    new = [p for p in after if squeeze(p["text"])]
    keys = lambda items: [p["where"] + "|" + squeeze(p["text"]) for p in items]
    matcher = difflib.SequenceMatcher(None, keys(old), keys(new), autojunk=False)
    for block in matcher.get_matching_blocks():
        for offset in range(block.size):
            yield old[block.a + offset], new[block.b + offset]


def spacing_values(paragraph):
    return sorted({value for value, text in paragraph["runs"] if squeeze(text)})


def compare(source, output, narrow):
    before, objects_before = read_document(source)
    after, objects_after = read_document(output)
    pairs = list(paired(before, after))
    shapes = [{"where": a["where"], "text": a["text"][:24],
               **{key: [a.get(key), b.get(key)] for key in ("line", "intent", "left", "prev", "next")}}
              for a, b in pairs]
    kept = []
    partner = {id(a): b for a, b in pairs}
    used = set()
    for item in narrow:
        key = squeeze(item["text"])
        # 같은 문장이 여러 번 나오면 처음부터 좁았던 문단을 순서대로 고르고, 그 짝을 결과에서 본다.
        matches = [p for p in before if key in squeeze(p["text"]) and id(p) not in used]
        old = next((p for p in matches if any(value < 0 for value in spacing_values(p))),
                   matches[0] if matches else None)
        used.add(id(old))
        new = partner.get(id(old)) or next((p for p in after if key in squeeze(p["text"])), None)
        left = "".join(t for value, t in new["runs"] if old and value in spacing_values(old)) if new else ""
        kept.append({"where": item["where"], "text": item["text"][:24],
                     "before": spacing_values(old) if old else None, "after": spacing_values(new) if new else None,
                     "original_value_chars": [len(squeeze(left)), len(squeeze(new["text"])) if new else 0],
                     "original_value_text": left[:30]})
    breaks = lambda items: [p["text"][:30] for p in items
                            if p["where"] == "body" and (p["page_break"] or p.get("break_before"))]
    all_spacing = [value for p in after for value, text in p["runs"] if squeeze(text)]
    return {"text": compare_text(before, after),
            "objects": {k: [objects_before[k], objects_after[k]] for k in ("tbl", "pic", "footNote")},
            "page_breaks": [breaks(before), breaks(after)], "narrow": kept,
            "min_spacing": min(all_spacing, default=0), "max_spacing": max(all_spacing, default=0),
            "line_before": dict(Counter(p.get("line") for p in before if squeeze(p["text"]))),
            "line_after": dict(Counter(p.get("line") for p in after if squeeze(p["text"]))),
            "shapes": shapes}


def page_starts(layout):
    """쪽마다 그 쪽에서 처음 시작하는 본문 문단."""
    starts, seen = [], set()
    for paragraph in layout["paragraphs"]:
        if paragraph["page"] not in seen and paragraph["text"].strip():
            seen.add(paragraph["page"])
            starts.append([paragraph["page"], paragraph["text"][:30]])
    return starts


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--docs", type=Path, required=True)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    manifest = json.loads((args.docs / "manifest.json").read_text(encoding="utf-8"))
    rows = []
    for name, info in sorted(manifest.items()):
        for path in sorted((args.run / name).glob("*/result.json")):
            run = json.loads(path.read_text(encoding="utf-8"))
            row = {key: run.get(key) for key in ("document", "combo", "seconds", "score", "errors", "copy_unchanged")}
            if run.get("output"):
                row.update(compare(args.docs / f"{name}.hwpx", path.parent / "result.hwpx", info["narrow"]))
                row["pages"] = [run["before"]["pages"], run["after"]["pages"]]
                row["page_starts"] = [page_starts(run["before"]), page_starts(run["after"])]
            rows.append(row)
    text = json.dumps(rows, ensure_ascii=False, indent=1)
    if args.json:
        args.json.write_text(text, encoding="utf-8")
    for row in rows:
        changed = {k: v for k, v in row.get("text", {}).items() if not v["same_ignoring_space"] or v["differences"]}
        print(row["document"], row["combo"], row.get("pages"), row["seconds"], row["score"],
              "글 다름:" + ",".join(changed) if changed else "글 같음", row.get("objects"),
              "min자간", row.get("min_spacing"), row["errors"] or "")
    return 0


if __name__ == "__main__":
    sys.exit(main())
