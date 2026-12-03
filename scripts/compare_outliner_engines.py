"""OUTPERF1: 두 아웃라이너 엔진의 응답·저장 파일이 바이트 단위로 같은지 합성 문서로 비교한다.

  python scripts/compare_outliner_engines.py <수정 전 outliner> <수정 후 outliner> [--documents 300]

무작위 문서(CRLF·마지막 줄바꿈 없음·불릿이 아닌 줄·속성 줄·여러 줄 블록)에 편집 명령을 이어서 적용한다.
전체 응답은 두 엔진이 같아야 하고, `slim` 응답은 문서를 빼면 전체 응답과 같아야 한다. 임시 폴더만 쓴다.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import random
import subprocess
import tempfile

KEYS = ('commit', 'enter', 'newline', 'backspace', 'delete', 'indent', 'outdent', 'move_up', 'move_down',
        'up', 'down', 'left', 'right', 'cycle_todo', 'collapse', 'expand', 'toggle_collapse',
        'delete_selection', 'copy', 'cut', 'paste')
EDITS = ('set_text', 'insert', 'delete', 'indent', 'outdent', 'fold', 'unfold', 'up', 'down', 'split',
         'merge', 'toggle_status')
WORDS = ('항목', '회의', '[[Home]]', '#태그', '((a-1))', 'key:: v', '😀', '- ', 'TODO ', '\\', '  ')


class Engine:
    def __init__(self, path):
        self.process = subprocess.Popen([str(path)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))

    def ask(self, request):
        self.process.stdin.write((json.dumps(request, ensure_ascii=False) + '\n').encode('utf-8'))
        self.process.stdin.flush()
        return self.process.stdout.readline()

    def close(self):
        self.process.stdin.close()
        self.process.wait(timeout=10)


def text(rng):
    return ' '.join(rng.choice(WORDS) for _ in range(rng.randint(0, 4)))


def document(rng):
    newline = rng.choice(('\n', '\r\n'))
    lines, depth = [], 0
    for _ in range(rng.randint(1, rng.choice((6, 20, 120)))):
        depth = max(0, min(depth + rng.choice((-2, -1, 0, 0, 1)), 5))
        pad = rng.choice(('  ', '\t')) * depth
        roll = rng.random()
        if roll < 0.07:
            lines.append(rng.choice(('# 제목', '', '```', '그냥 줄')))
            continue
        lines.append(f"{pad}- {rng.choice(('', 'TODO ', 'DONE '))}{text(rng)}")
        if roll > 0.9:
            lines.append(f'{pad}  id:: a-{rng.randint(1, 3)}')
        if roll > 0.85:
            lines.append(f'{pad}  이어지는 줄 {text(rng)}')
    return newline.join(lines) + rng.choice((newline, ''))


def request(rng, markdown, count):
    if rng.random() < 0.75:
        block = rng.randrange(count)
        start = rng.choice((0, rng.randint(0, 12), 999))
        args = {'action': rng.choice(KEYS), 'block': block, 'start': start,
                'end': rng.choice((start, start, start + 3)),
                'folded': sorted(rng.sample(range(count), min(count, rng.randint(0, 3)))),
                'selection': sorted(rng.sample(range(count), min(count, rng.choice((0, 0, 1, 3))))),
                'paste': rng.choice(('붙임', '- 하나\n  - 둘\n- 셋', '여러\n줄'))}
        if rng.random() < 0.5:
            args['text'] = text(rng)
        return {'id': 'x', 'op': 'key', 'document': markdown, 'args': args}
    args = {'action': rng.choice(EDITS), 'block_id': rng.randint(1, count), 'text': rng.choice((text(rng), ' '))}
    if rng.random() < 0.5:
        args['offset'] = rng.randint(0, 8)
    return {'id': 'x', 'op': 'edit', 'document': markdown, 'args': args}


def compare(old, new, documents, folder, seed=2026):
    rng = random.Random(seed)
    counts = {'commands': 0, 'succeeded': 0, 'saved': 0}
    first, second = Engine(old), Engine(new)
    try:
        for number in range(documents):
            markdown = document(rng)
            for step in range(12):
                parsed = json.loads(first.ask({'id': 'x', 'op': 'parse', 'document': markdown}))
                count = len(parsed['result']['blocks'])
                if not count:
                    break
                ask = request(rng, markdown, count)
                before, after = first.ask(ask), second.ask(ask)
                where = f'document {number} step {step}: {ask}'
                assert before == after, f'전체 응답이 다릅니다 ({where})\n{before!r}\n{after!r}'
                counts['commands'] += 1
                full = json.loads(after)
                slim = json.loads(second.ask({**ask, 'args': {**ask['args'], 'slim': True}}))
                if not full['ok']:
                    assert slim == full, where
                    continue
                counts['succeeded'] += 1
                result, small = full['result'], slim['result']
                assert [b['text'] for b in small['document']['blocks']] == \
                    [b['text'] for b in result['document']['blocks']], where
                small['document'] = result['document']
                assert small == result, f'slim 응답의 문서 밖 값이 다릅니다 ({where})'
                markdown = result['markdown']
            paths = [Path(folder) / 'old.md', Path(folder) / 'new.md']
            for engine, path in zip((first, second), paths):
                saved = json.loads(engine.ask({'id': 'x', 'op': 'save', 'args': {'path': str(path), 'markdown': markdown}}))
                assert saved['ok'], saved
            assert paths[0].read_bytes() == paths[1].read_bytes() == markdown.encode('utf-8'), number
            counts['saved'] += 1
    finally:
        first.close()
        second.close()
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('old', type=Path)
    parser.add_argument('new', type=Path)
    parser.add_argument('--documents', type=int, default=300)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='outperf1-') as folder:
        print(compare(args.old.resolve(), args.new.resolve(), args.documents, folder))


if __name__ == '__main__':
    main()
