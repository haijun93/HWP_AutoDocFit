// OUTPERF1: 블록이 많은 문서의 명령 반응 — 바뀌지 않은 줄은 다시 만들지 않되, 화면과 동작은 같아야 한다.
import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:docfit_ui/features/outliner/outliner_workspace.dart';

class _MemoryRecent implements RecentPagesStore {
  @override
  Future<List<String>> load() async => [];
  @override
  Future<void> save(List<String> pages) async {}
}

class _Engine {
  List<Map<String, Object?>> blocks = [
    {'id': 1, 'text': '하나', 'indent': 0},
    {'id': 2, 'text': '둘', 'indent': 0},
    {'id': 3, 'text': '셋', 'indent': 0},
  ];
  final List<Map<String, Object?>> requests = [];
  Completer<void>? gate; // 있으면 key 응답을 미룬다.
  void Function()? onKey;

  String get markdown => blocks.map((b) => '- ${b['text']}\n').join();
  List<Object?> get operations => [
    for (final p in requests)
      if (p['action'] == 'key') p['operation'],
  ];

  Future<Object?> call(String method, [List<Object?> args = const []]) async {
    final p = Map<String, Object?>.from(args.first as Map);
    requests.add(p);
    Map<String, Object?> data = {};
    switch (p['action']) {
      case 'list':
        data = {'pages': [{'name': '합성'}]};
      case 'daily':
        data = {
          'page': '합성',
          'markdown': markdown,
          'version': 'v0',
          'document': {'blocks': blocks},
        };
      case 'backlinks':
        data = {'block_ids': []};
      case 'save':
        data = {'version': 'v1'};
      case 'key':
        await gate?.future;
        onKey?.call();
        data = {
          'handled': true,
          'markdown': markdown,
          'document': {'blocks': blocks},
          'selection': p['selection'],
          'cursor': {'block': p['block'], 'start': 0, 'end': 0},
        };
    }
    return {'ok': true, 'data': data};
  }
}

Future<_Engine> _pump(WidgetTester tester) async {
  tester.view.physicalSize = const Size(1400, 900);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  final engine = _Engine();
  await tester.pumpWidget(MaterialApp(
    home: Scaffold(
      body: OutlinerWorkspace(api: engine.call, recentPagesStore: _MemoryRecent()),
    ),
  ));
  await tester.pumpAndSettle();
  return engine;
}

Finder _field(int id) => find.byKey(ValueKey('outliner-block-$id'));
TextField _widget(WidgetTester tester, int id) => tester.widget(_field(id));
bool _ignoring(WidgetTester tester, int id) => tester
    .widget<IgnorePointer>(
      find.ancestor(of: _field(id), matching: find.byType(IgnorePointer)).first,
    )
    .ignoring;

void main() {
  testWidgets('requests ask the engine for the slim document', (tester) async {
    final engine = await _pump(tester);
    await tester.tap(_field(2));
    await tester.pumpAndSettle();
    await tester.sendKeyEvent(LogicalKeyboardKey.tab);
    await tester.pumpAndSettle();
    for (final action in ['daily', 'key']) {
      expect(
        engine.requests.firstWhere((p) => p['action'] == action)['slim'],
        isTrue,
        reason: action,
      );
    }
  });

  testWidgets('a command rebuilds only the rows it changed', (tester) async {
    final engine = await _pump(tester);
    await tester.tap(_field(2));
    await tester.pumpAndSettle();
    final before = [for (var id = 1; id <= 3; id++) _widget(tester, id)];

    engine.gate = Completer<void>();
    engine.onKey = () => engine.blocks = [
      engine.blocks[0],
      {...engine.blocks[1], 'indent': 2},
      engine.blocks[2],
    ];
    await tester.sendKeyEvent(LogicalKeyboardKey.tab);
    await tester.pump();
    // 처리 중: 줄은 그대로 두고 클릭만 막는다.
    expect(_ignoring(tester, 1), isTrue);
    expect(identical(_widget(tester, 1), before[0]), isTrue, reason: '처리 시작');

    engine.gate!.complete();
    await tester.pumpAndSettle();
    expect(_ignoring(tester, 1), isFalse);
    expect(identical(_widget(tester, 1), before[0]), isTrue);
    expect(identical(_widget(tester, 3), before[2]), isTrue);
    expect(identical(_widget(tester, 2), before[1]), isFalse);
    expect(tester.getTopLeft(_field(2)).dx - tester.getTopLeft(_field(1)).dx, 48);
  });

  testWidgets('kept rows still show new text, status and fold and use the new block', (
    tester,
  ) async {
    final engine = await _pump(tester);
    await tester.tap(_field(2));
    await tester.pumpAndSettle();
    final first = _widget(tester, 1);

    engine.onKey = () => engine.blocks = [
      {'id': 1, 'text': '하나 바뀜', 'indent': 0},
      engine.blocks[1],
      {'id': 3, 'text': '셋', 'indent': 0, 'status': 'DONE', 'folded': true},
    ];
    await tester.sendKeyEvent(LogicalKeyboardKey.tab);
    await tester.pumpAndSettle();
    expect(identical(_widget(tester, 1), first), isTrue, reason: '글만 바뀐 줄은 칸 값만 바꾼다');
    expect(_widget(tester, 1).controller!.text, '하나 바뀜');
    expect(find.text('하나 바뀜'), findsOneWidget);
    expect(find.byIcon(Icons.check_box), findsOneWidget);
    expect(find.byIcon(Icons.chevron_right), findsWidgets);

    // 다시 만들지 않은 줄의 키 처리도 새 문서를 본다: 저장할 글이 없으므로 Esc 는 선택만 한다.
    engine.onKey = null;
    await tester.tap(_field(1));
    await tester.pumpAndSettle();
    final sent = engine.operations.length;
    await tester.sendKeyEvent(LogicalKeyboardKey.escape);
    await tester.pumpAndSettle();
    expect(find.text('1개 선택'), findsOneWidget);
    expect(engine.operations.length, sent);
    expect(_widget(tester, 1).readOnly, isTrue);
    expect(_widget(tester, 3).readOnly, isTrue);
  });

  testWidgets('row buttons pressed while a command runs do nothing', (tester) async {
    final engine = await _pump(tester);
    await tester.tap(_field(2));
    await tester.pumpAndSettle();
    engine.gate = Completer<void>();
    await tester.sendKeyEvent(LogicalKeyboardKey.tab);
    await tester.pump();
    await tester.tap(find.byTooltip('들여쓰기').first);
    await tester.tap(find.byTooltip('접기/펼치기').first);
    await tester.pump();
    engine.gate!.complete();
    await tester.pumpAndSettle();
    expect(engine.operations, ['indent']);
  });
}
