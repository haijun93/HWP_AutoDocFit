import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:docfit_ui/features/kclip/kclip_dialog.dart';
import 'package:docfit_ui/features/kclip/kclip_ffi.dart';

class _FakeKClipFfi extends KClipFfi {
  _FakeKClipFfi(this.handler) : super.forTesting();
  final Map<String, Object?> Function(Map<String, Object?>) handler;
  @override
  Map<String, Object?> call(Map<String, Object?> request) => handler(request);
}

void main() {
  for (final notice in ['설정 파일(settings.json)을 열지 못해 기본값을 씁니다.', '']) {
    testWidgets('설정 읽기 안내 ${notice.isEmpty ? "없음" : "표시"}', (tester) async {
      tester.view.physicalSize = const Size(1200, 1000);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      Future<Object?> api(String method, List<Object?> args) async {
        if (method == 'window_control') return {'ok': true, 'maximized': false};
        if (args.first == 'status') return {'ok': true, 'running': true, 'status': {}};
        if (args.first == 'list') return {'ok': true, 'items': []};
        if (args.first == 'settings_get') return {'ok': true, 'settings': {}, 'settings_notice': notice};
        return {'ok': true};
      }

      await tester.pumpWidget(MaterialApp(home: Scaffold(body: KClipPanel(api: api))));
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey('kclip-settings-notice')), notice.isEmpty ? findsNothing : findsOneWidget);
      if (notice.isNotEmpty) expect(find.text(notice), findsOneWidget);
    });
  }

  for (final halted in [true, false]) {
    testWidgets('설정을 못 읽어 멈춘 상태 ${halted ? "표시" : "아님"}', (tester) async {
      tester.view.physicalSize = const Size(1200, 1000);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      const notice = '설정을 읽지 못해 기록을 멈췄습니다. settings.json 을 고치거나 지우세요.';
      Future<Object?> api(String method, List<Object?> args) async {
        if (method == 'window_control') return {'ok': true, 'maximized': false};
        if (args.first == 'status') {
          return {'ok': true, 'running': true, 'status': {'recording_halted': halted, 'items': 3}};
        }
        if (args.first == 'list') return {'ok': true, 'items': []};
        if (args.first == 'settings_get') {
          return {'ok': true, 'settings': {}, 'recording_halted': halted, 'settings_notice': halted ? notice : ''};
        }
        return {'ok': true};
      }

      await tester.pumpWidget(MaterialApp(home: Scaffold(body: KClipPanel(api: api))));
      await tester.pumpAndSettle();
      expect(find.text('기록 멈춤'), halted ? findsOneWidget : findsNothing);
      expect(find.textContaining('기록 중 ·'), halted ? findsNothing : findsOneWidget);
      expect(find.text(notice), halted ? findsOneWidget : findsNothing);
    });
  }

  testWidgets('설정 창 방식 기본 대화상자와 Windows 창 선택을 저장하고 연다', (tester) async {
    tester.view.physicalSize = const Size(1200, 1000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final calls = <String>[];
    Future<Object?> api(String method, List<Object?> args) async {
      final action = args.first as String;
      calls.add('$method:$action');
      if (method == 'window_control') return {'ok': true, 'maximized': false};
      if (method == 'kclip_window' && action == 'settings_mode') return {'ok': true, 'mode': 'dialog'};
      if (method == 'kclip') {
        if (action == 'status') return {'ok': true, 'running': true, 'status': {}};
        if (action == 'list') return {'ok': true, 'items': []};
        if (action == 'settings_get') return {'ok': true, 'settings': {}};
      }
      return {'ok': true, 'mode': 'native'};
    }
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: KClipPanel(api: api))));
    await tester.pumpAndSettle();
    expect(find.text('설정 창: 앱 대화상자'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('kclip-settings-window-mode')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('설정 창: Windows 창').last);
    await tester.pumpAndSettle();
    expect(calls, contains('kclip_window:open_settings'));
    expect(calls.where((c) => c == 'kclip_window:settings_mode').length, 2);
  });

  testWidgets('켜기 성공 시 자동 닫고, 제한 시간 실패를 안내한다', (tester) async {
    tester.view.physicalSize = const Size(1000, 800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    Future<Object?> api(String method, List<Object?> args) async {
      if (method == 'window_control') return {'ok': true, 'maximized': false};
      if (args.first == 'status') return {'ok': true, 'running': false, 'available': true, 'status': {}};
      if (args.first == 'enable') return {'ok': true, 'running': true, 'autostart': false};
      if (args.first == 'list') return {'ok': true, 'items': []};
      if (args.first == 'settings_get') return {'ok': true, 'settings': {}};
      return {'ok': true};
    }
    var closed = false;
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: KClipPanel(api: api, onClose: () => closed = true))));
    await tester.pump();
    await tester.tap(find.byKey(const ValueKey('kclip-consent')));
    await tester.pump();
    await tester.tap(find.byKey(const ValueKey('kclip-enable')));
    await tester.pumpAndSettle();
    expect(closed, isTrue);
    expect(find.textContaining('몽땅클립보드를 켰습니다.'), findsOneWidget);
  });

  testWidgets('Rust FFI가 실패하면 목록을 Python 중계로 자동 대체한다', (tester) async {
    final fallback = <String>[];
    Future<Object?> api(String method, List<Object?> args) async {
      if (method == 'window_control') return {'ok': true, 'maximized': false};
      final action = args[0] as String;
      fallback.add(action);
      if (action == 'status') return {'ok': true, 'running': true, 'available': true, 'status': {}};
      if (action == 'list') return {'ok': true, 'items': []};
      if (action == 'settings_get') return {'ok': true, 'settings': {}};
      return {'ok': true};
    }
    final ffi = _FakeKClipFfi((_) => {'ok': false, 'message': 'DB 잠김'});
    await tester.pumpWidget(MaterialApp(home: Scaffold(
      body: SizedBox(height: 760, child: KClipPanel(api: api, ffi: ffi)),
    )));
    await tester.pumpAndSettle();
    expect(fallback, contains('list'));
  });

  testWidgets('동의해야 켤 수 있고, 켜면 목록·고정·되돌려 올리기가 보인다', (tester) async {
    tester.view.physicalSize = const Size(1200, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    var running = false;
    final calls = <String>[];
    Future<Object?> api(String method, List<Object?> args) async {
      if (method == 'window_control') return {'ok': true, 'maximized': false};
      expect(method, 'kclip');
      final action = args[0] as String;
      calls.add(action);
      switch (action) {
        case 'status':
          return {
            'ok': true,
            'running': running,
            'available': true,
            'consent': '동의 안내',
            'status': running
                ? {
                    'items': 2,
                    'hotkey': 'Ctrl+Shift+V',
                    'hotkey_ok': true,
                    'paused': false,
                  }
                : {},
          };
        case 'enable':
          expect((args[1] as Map)['consent'], true);
          running = true;
          return {'ok': true, 'running': true};
        case 'list':
          return {
            'ok': true,
            'items': [
              {'id': 1, 'kind': 'text', 'preview': '업무보고(안)', 'pinned': false},
              {
                'id': 2,
                'kind': 'image',
                'preview': '그림 640×480',
                'pinned': true,
              },
            ],
          };
        case 'settings_get':
          return {
            'ok': true,
            'settings': {
              'max_items': 50,
              'max_total_mb': 200,
              'max_age_days': 30,
              'auto_paste': true,
            },
          };
        case 'get':
          return {
            'ok': true,
            'id': 2,
            'kind': 'image',
            'data':
                'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/pV8AAAAASUVORK5CYII=',
          };
      }
      return {'ok': true};
    }

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: SizedBox(height: 760, child: KClipPanel(api: api)),
        ),
      ),
    );
    await tester.pump(const Duration(milliseconds: 20));
    expect(find.text('동의 안내'), findsOneWidget);
    final enable = find.byKey(const ValueKey('kclip-enable'));
    expect(tester.widget<FilledButton>(enable).onPressed, isNull);
    await tester.tap(find.byKey(const ValueKey('kclip-consent')));
    await tester.pump();
    await tester.tap(enable);
    await tester.pump(const Duration(milliseconds: 20));
    expect(calls, contains('enable'));
    expect(find.text('업무보고(안)'), findsOneWidget);
    expect(find.textContaining('기록 중 · 2개'), findsOneWidget);
    final itemTiles = tester
        .widgetList<ListTile>(
          find.descendant(
            of: find.byType(ListView),
            matching: find.byType(ListTile),
          ),
        )
        .toList();
    expect((itemTiles.first.title as Text).data, '그림 640×480');
    expect((itemTiles.first.leading as Tooltip).message, '그림');
    await tester.tap(find.byKey(const ValueKey('kclip-item-2')));
    await tester.pumpAndSettle();
    expect(calls, contains('get'));
    expect(find.byType(Image), findsNWidgets(2));
    await tester.tap(find.text('닫기'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('업무보고(안)'));
    await tester.pumpAndSettle();
    expect(find.text('업무보고(안)'), findsWidgets);
    expect(calls, isNot(contains('restore')));
    await tester.tap(find.text('다시 복사'));
    await tester.pumpAndSettle();
    expect(calls, contains('restore'));
    await tester.tap(find.byTooltip('고정(지워지지 않음)'));
    await tester.pumpAndSettle();
    expect(calls, contains('pin'));
    calls.clear();
    await tester.tap(find.byKey(const ValueKey('kclip-clear-all')));
    await tester.pumpAndSettle();
    expect(find.textContaining('고정한 항목 1개는 남고'), findsOneWidget);
    await tester.tap(find.text('취소'));
    await tester.pumpAndSettle();
    expect(calls, isNot(contains('clear')));

    await tester.tap(find.byKey(const ValueKey('kclip-clear-all')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('지우기'));
    await tester.pumpAndSettle();
    expect(calls, contains('clear'));
  });

  testWidgets('표 항목에만 항목 메뉴가 보이고 음영 없이 복사를 호출한다', (tester) async {
    tester.view.physicalSize = const Size(1200, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final calls = <String>[];
    Map? copyPayload;
    Future<Object?> api(String method, List<Object?> args) async {
      if (method == 'window_control') return {'ok': true, 'maximized': false};
      final action = args[0] as String;
      calls.add(action);
      switch (action) {
        case 'status':
          return {
            'ok': true,
            'running': true,
            'available': true,
            'consent': '동의 안내',
            'status': {'items': 3, 'hotkey': 'Ctrl+Shift+V', 'hotkey_ok': true, 'paused': false},
          };
        case 'list':
          return {
            'ok': true,
            'items': [
              {'id': 1, 'kind': 'text', 'preview': 'a b 1 2 · 서식 포함', 'pinned': false},
              {'id': 2, 'kind': 'text', 'preview': '웹에서 복사한 글 · 서식 포함', 'pinned': false},
              {'id': 3, 'kind': 'text', 'preview': '일반 글', 'pinned': false},
            ],
          };
        case 'is_table':
          return {'ok': true, 'table': (args[1] as Map)['id'] == 1};
        case 'copy_no_shade':
          copyPayload = args[1] as Map;
          return {'ok': true, 'removed': 3, 'message': '셀 배경을 지웠습니다. 한/글에서 Ctrl+V로 붙여넣으세요.'};
        case 'settings_get':
          return {'ok': true, 'settings': {'max_items': 50, 'max_total_mb': 200, 'max_age_days': 30, 'auto_paste': true}};
      }
      return {'ok': true};
    }

    await tester.pumpWidget(
      MaterialApp(home: Scaffold(body: SizedBox(height: 760, child: KClipPanel(api: api)))),
    );
    await tester.pumpAndSettle();
    // 서식 포함 글 항목 둘만 표 여부를 묻고, 표인 1번에만 메뉴가 생긴다.
    expect(calls.where((c) => c == 'is_table').length, 2);
    expect(find.byKey(const ValueKey('kclip-item-menu-1')), findsOneWidget);
    expect(find.byKey(const ValueKey('kclip-item-menu-2')), findsNothing);
    expect(find.byKey(const ValueKey('kclip-item-menu-3')), findsNothing);
    await tester.tap(find.byKey(const ValueKey('kclip-item-menu-1')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('음영 없이 복사'));
    await tester.pumpAndSettle();
    expect(copyPayload?['id'], 1);
    expect(find.textContaining('셀 배경을 지웠습니다'), findsOneWidget);
  });

  testWidgets('몽땅클립보드 Excel 표는 전용 음영 제거 경로를 사용한다', (tester) async {
    final sentActions = <String>[];
    Future<Object?> api(String method, List<Object?> args) async {
      if (method == 'excel_table') {
        sentActions.add(args[0] as String);
        return {'ok': true, 'rows': 1, 'cols': 1, 'cleaned': {}};
      }
      switch (args[0]) {
        case 'status':
          return {
            'ok': true,
            'running': true,
            'available': true,
            'status': {'paused': false},
          };
        case 'list':
          return {'ok': true, 'items': []};
        case 'settings_get':
          return {'ok': true, 'settings': {}};
      }
      return {'ok': true};
    }

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: SizedBox(height: 760, child: KClipPanel(api: api)),
        ),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('kclip-excel-table')), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('kclip-excel-table')));
    await tester.pumpAndSettle();
    expect(sentActions, ['paste_clean']);
  });

  testWidgets('사이드바 진입에서는 메모와 드롭 안내를 숨긴다', (tester) async {
    Future<Object?> api(String method, List<Object?> args) async {
      if (method == 'set_drop_target') return {'ok': true};
      if (args[0] == 'status') return {'ok': true, 'running': true, 'available': true, 'status': {}};
      if (args[0] == 'list') return {'ok': true, 'items': []};
      if (args[0] == 'settings_get') return {'ok': true, 'settings': {}};
      return {'ok': true};
    }
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: SizedBox(width: 360, height: 760, child: KClipPanel(api: api)))));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('kclip-memo')), findsNothing);
    expect(find.byKey(const ValueKey('kclip-drop-zone')), findsNothing);
    for (final c in const ['전체', '문서', '그림', '파일', '폴더', '웹', '화면캡처']) {
      expect(find.byKey(ValueKey('kclip-category-$c')), findsOneWidget);
    }
  });

  testWidgets('메모 입력을 에이전트 항목 추가 명령으로 보내고 창 제어를 제공한다', (tester) async {
    final sent = <(String, Map)>[];
    Future<Object?> api(String method, List<Object?> args) async {
      if (method == 'set_drop_target') return {'ok': true};
      if (method == 'kclip') {
        final action = args[0] as String;
        final payload = Map<String, Object?>.from(args[1] as Map);
        if (action == 'add_text') sent.add((action, payload));
        switch (action) {
          case 'status':
            return {
              'ok': true,
              'running': true,
              'available': true,
              'status': {'paused': false},
            };
          case 'list':
            return {'ok': true, 'items': []};
          case 'settings_get':
            return {'ok': true, 'settings': {}};
          case 'add_text':
            return {'ok': true, 'created': true};
        }
      }
      return {'ok': true};
    }

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: SizedBox(height: 760, child: KClipPanel(api: api, mode: KClipEntryMode.hotkey)),
        ),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('kclip-memo')), findsOneWidget);
    expect(find.byTooltip('최소화'), findsOneWidget);
    expect(find.byTooltip('항상 위'), findsOneWidget);
    await tester.enterText(
      find.byKey(const ValueKey('kclip-memo')),
      '회의 일정 메모',
    );
    await tester.tap(find.byTooltip('메모 추가'));
    await tester.pumpAndSettle();
    expect(sent.single.$1, 'add_text');
    expect(sent.single.$2['text'], '회의 일정 메모');
    expect(find.text('메모를 클립보드 항목에 추가했습니다.'), findsOneWidget);
  });

  testWidgets('단축키 진입에서만 네이티브 끌어 놓기 영역을 표시한다', (tester) async {
    Future<Object?> api(String method, List<Object?> args) async {
      if (method == 'set_drop_target') return {'ok': true};
      if (method != 'kclip') return {'ok': true};
      final action = args[0] as String;
      switch (action) {
        case 'status':
          return {'ok': true, 'running': true, 'available': true, 'status': {}};
        case 'list':
          return {'ok': true, 'items': []};
        case 'settings_get':
          return {'ok': true, 'settings': {}};
      }
      return {'ok': true};
    }

    await tester.pumpWidget(MaterialApp(home: Scaffold(
      body: SizedBox(height: 760, child: KClipPanel(api: api, mode: KClipEntryMode.hotkey)),
    )));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('kclip-drop-zone')), findsOneWidget);
    expect(find.text('파일·폴더·이미지·웹 링크를 여기에 끌어 놓으세요'), findsOneWidget);
  });

  testWidgets('최대화/복원 단추는 네이티브 창 명령을 보내고 대화상자를 창 전체로 펼친다', (tester) async {
    tester.view.physicalSize = const Size(1400, 1000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    var maximized = false;
    final windowCalls = <String>[];
    Future<Object?> api(String method, List<Object?> args) async {
      if (method == 'window_control') {
        final action = args[0] as String;
        windowCalls.add(action);
        if (action == 'toggle_maximize') maximized = !maximized;
        return {'ok': true, 'maximized': maximized};
      }
      if (method != 'kclip') return {'ok': true};
      switch (args[0]) {
        case 'status':
          return {'ok': true, 'running': true, 'available': true, 'status': {}};
        case 'list':
          return {'ok': true, 'items': []};
        case 'settings_get':
          return {'ok': true, 'settings': {}};
      }
      return {'ok': true};
    }

    await tester.pumpWidget(MaterialApp(home: Builder(
      builder: (context) => TextButton(
        onPressed: () => showKClipDialog(context, api),
        child: const Text('열기'),
      ),
    )));
    await tester.tap(find.text('열기'));
    await tester.pumpAndSettle();
    expect(windowCalls, ['state']);
    final panel = find.byType(KClipPanel);
    expect(tester.getSize(panel).width, lessThanOrEqualTo(720));
    expect(find.byTooltip('최대화'), findsOneWidget);

    await tester.tap(find.byKey(const ValueKey('kclip-maximize')));
    await tester.pumpAndSettle();
    expect(windowCalls, ['state', 'toggle_maximize']);
    expect(find.byTooltip('이전 크기로 복원'), findsOneWidget);
    expect(tester.getSize(panel), const Size(1400, 1000));

    await tester.tap(find.byKey(const ValueKey('kclip-maximize')));
    await tester.pumpAndSettle();
    expect(windowCalls.last, 'toggle_maximize');
    expect(find.byTooltip('최대화'), findsOneWidget);
    expect(tester.getSize(panel).width, lessThanOrEqualTo(720));
  });

  group('스티커 메모형 관리창', () {
    late List<(String, String, Map)> calls;
    late Map<String, Object?> saved;

    Future<Object?> api(String method, List<Object?> args) async {
      final action = args.isEmpty ? '' : '${args[0]}';
      final payload = args.length > 1 && args[1] is Map ? Map.from(args[1] as Map) : <dynamic, dynamic>{};
      calls.add((method, action, payload));
      if (method == 'kclip_window') {
        if (action == 'set') saved = {...saved, ...payload.cast<String, Object?>()};
        return {'ok': true, 'window': saved};
      }
      if (method == 'window_control') return {'ok': true, 'maximized': false};
      if (method != 'kclip') return {'ok': true};
      switch (action) {
        case 'status':
          return {'ok': true, 'running': true, 'available': true, 'status': {}};
        case 'list':
          return {'ok': true, 'items': []};
        case 'settings_get':
          return {'ok': true, 'settings': {}};
      }
      return {'ok': true};
    }

    Future<void> pumpHost(WidgetTester tester, ValueChanged<bool> onClosed) async {
      tester.view.physicalSize = const Size(1200, 900);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      var hits = 0;
      await tester.pumpWidget(MaterialApp(home: Scaffold(body: Builder(
        builder: (context) => Column(children: [
          TextButton(
            onPressed: () => showKClipStickyWindow(context, api).then((_) => onClosed(true)),
            child: const Text('열기'),
          ),
          StatefulBuilder(builder: (context, set) => TextButton(
            key: const ValueKey('app-behind'),
            onPressed: () => set(() => hits++),
            child: Text('앱 단추 $hits'),
          )),
        ]),
      ))));
    }

    setUp(() {
      calls = [];
      saved = {'x': 300, 'y': 120, 'width': 500, 'height': 560, 'always_on_top': false};
    });

    testWidgets('저장된 위치·크기로 열리고 뒤의 앱 화면을 계속 쓸 수 있다', (tester) async {
      var closed = false;
      await pumpHost(tester, (v) => closed = v);
      await tester.tap(find.text('열기'));
      await tester.pumpAndSettle();
      final window = find.byKey(const ValueKey('kclip-sticky-window'));
      expect(window, findsOneWidget);
      expect(tester.getTopLeft(window), const Offset(300, 120));
      expect(tester.getSize(window), const Size(500, 560));
      expect(calls.where((c) => c.$1 == 'kclip_window').first.$2, 'open');
      // 모달이 아니므로 창 밖의 앱 단추가 눌린다.
      await tester.tap(find.byKey(const ValueKey('app-behind')));
      await tester.pumpAndSettle();
      expect(find.text('앱 단추 1'), findsOneWidget);
      expect(closed, isFalse);
    });

    testWidgets('머리글 끌기·모서리 크기 조절·항상 위를 저장한다', (tester) async {
      await pumpHost(tester, (_) {});
      await tester.tap(find.text('열기'));
      await tester.pumpAndSettle();
      final window = find.byKey(const ValueKey('kclip-sticky-window'));

      await tester.drag(find.byKey(const ValueKey('kclip-header')), const Offset(-100, 60));
      await tester.pumpAndSettle();
      expect(tester.getTopLeft(window).dx, closeTo(200, 0.5));
      expect(tester.getTopLeft(window).dy, closeTo(180, 0.5));
      expect(saved['x'], 200);
      expect(saved['y'], 180);

      await tester.drag(find.byKey(const ValueKey('kclip-resize')), const Offset(80, -100));
      await tester.pumpAndSettle();
      expect(tester.getSize(window).width, closeTo(580, 0.5));
      expect(tester.getSize(window).height, closeTo(460, 0.5));
      expect(saved['width'], 580);
      expect(saved['height'], 460);

      await tester.tap(find.byKey(const ValueKey('kclip-always-on-top-toggle')));
      await tester.pumpAndSettle();
      expect(saved['always_on_top'], isTrue);
      expect(find.byTooltip('항상 위 해제'), findsOneWidget);
    });

    testWidgets('앱 창 밖으로 나간 저장 위치는 보이는 곳으로 옮기고 최소 크기를 지킨다', (tester) async {
      saved = {'x': 5000, 'y': -300, 'width': 100, 'height': 9000, 'always_on_top': true};
      await pumpHost(tester, (_) {});
      await tester.tap(find.text('열기'));
      await tester.pumpAndSettle();
      final window = find.byKey(const ValueKey('kclip-sticky-window'));
      final rect = tester.getRect(window);
      expect(rect.width, KClipStickyWindow.minWidth);
      expect(rect.height, 900);
      expect(rect.right, lessThanOrEqualTo(1200));
      expect(rect.top, 0);
      expect(find.byTooltip('항상 위 해제'), findsOneWidget);
    });

    testWidgets('닫기는 관리창만 닫고 기록 에이전트에는 명령을 보내지 않는다', (tester) async {
      var closed = false;
      await pumpHost(tester, (v) => closed = v);
      await tester.tap(find.text('열기'));
      await tester.pumpAndSettle();
      final kclipBefore = calls.where((c) => c.$1 == 'kclip').map((c) => c.$2).toList();
      await tester.tap(find.byKey(const ValueKey('kclip-close')));
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey('kclip-sticky-window')), findsNothing);
      expect(closed, isTrue);
      expect(calls.where((c) => c.$1 == 'kclip_window').last.$2, 'close');
      final kclipAfter = calls.where((c) => c.$1 == 'kclip').map((c) => c.$2).toList();
      expect(kclipAfter, kclipBefore);
      expect(kclipAfter, isNot(contains('disable')));
      expect(kclipAfter, isNot(contains('pause')));
    });
  });

  testWidgets('창 명령이 거절되면 상태를 유지하고 이유를 보여준다', (tester) async {
    Future<Object?> api(String method, List<Object?> args) async {
      if (method == 'window_control') {
        return args[0] == 'state'
            ? {'ok': true, 'maximized': false}
            : {'ok': false, 'maximized': false, 'message': '사이드메뉴 모드에서는 창 크기를 바꿀 수 없습니다.'};
      }
      if (args[0] == 'status') return {'ok': true, 'running': false, 'available': true};
      return {'ok': true};
    }
    await tester.pumpWidget(MaterialApp(home: Scaffold(
      body: SizedBox(height: 760, child: KClipPanel(api: api)),
    )));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('kclip-maximize')));
    await tester.pumpAndSettle();
    expect(find.byTooltip('최대화'), findsOneWidget);
    expect(find.text('사이드메뉴 모드에서는 창 크기를 바꿀 수 없습니다.'), findsOneWidget);
  });

  testWidgets('엑셀 표 목표 결과 설정: 값이 없으면 켬, 끄고 켜면 settings_set으로 보낸다', (tester) async {
    tester.view.physicalSize = const Size(1200, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final patches = <Map>[];
    var current = <String, Object?>{'max_items': 500};
    Future<Object?> api(String method, List<Object?> args) async {
      if (method == 'window_control') return {'ok': true, 'maximized': false};
      if (method != 'kclip') return {'ok': true};
      switch (args[0]) {
        case 'status':
          return {'ok': true, 'running': true, 'available': true, 'status': {'paused': false}};
        case 'list':
          return {'ok': true, 'items': []};
        case 'settings_get':
          return {'ok': true, 'settings': current};
        case 'settings_set':
          final patch = Map<String, Object?>.from((args[1] as Map)['settings'] as Map);
          patches.add(patch);
          current = {...current, ...patch};
          return {'ok': true, 'settings': current};
      }
      return {'ok': true};
    }

    await tester.pumpWidget(MaterialApp(home: Scaffold(
      body: SizedBox(height: 760, child: KClipPanel(api: api)),
    )));
    await tester.pumpAndSettle();
    final toggle = find.byKey(const ValueKey('kclip-excel-target'));
    expect(toggle, findsOneWidget);
    expect(find.text('엑셀 표는 목표 결과로 붙이기'), findsOneWidget);
    expect(tester.widget<Switch>(toggle).value, isTrue, reason: '예전 에이전트(키 없음)도 기본 켬');

    await tester.ensureVisible(toggle);
    await tester.tap(toggle);
    await tester.pumpAndSettle();
    expect(patches.last, {'excel_target_paste': false});
    expect(tester.widget<Switch>(toggle).value, isFalse);

    await tester.tap(toggle);
    await tester.pumpAndSettle();
    expect(patches.last, {'excel_target_paste': true});
    expect(tester.widget<Switch>(toggle).value, isTrue);
  });

  testWidgets('단축키 진입(빠른 관리창)에는 설정 줄이 없다', (tester) async {
    Future<Object?> api(String method, List<Object?> args) async {
      if (method != 'kclip') return {'ok': true};
      switch (args[0]) {
        case 'status':
          return {'ok': true, 'running': true, 'available': true, 'status': {}};
        case 'list':
          return {'ok': true, 'items': []};
        case 'settings_get':
          return {'ok': true, 'settings': {}};
      }
      return {'ok': true};
    }
    await tester.pumpWidget(MaterialApp(home: Scaffold(
      body: SizedBox(height: 760, child: KClipPanel(api: api, mode: KClipEntryMode.hotkey)),
    )));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('kclip-excel-target')), findsNothing);
  });

  testWidgets('항목별 삭제·고정 해제와 모두 지우기(고정 보존 안내)', (tester) async {
    tester.view.physicalSize = const Size(1200, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final sent = <List<Object?>>[];
    Future<Object?> api(String method, List<Object?> args) async {
      if (method == 'window_control') return {'ok': true, 'maximized': false};
      final action = args[0] as String;
      final payload = args.length > 1 ? args[1] : null;
      sent.add([action, payload]);
      switch (action) {
        case 'status':
          return {
            'ok': true,
            'running': true,
            'available': true,
            'consent': '동의 안내',
            'status': {'items': 2, 'paused': false},
          };
        case 'list':
          return {
            'ok': true,
            'items': [
              {'id': 1, 'kind': 'text', 'preview': '일반', 'pinned': false},
              {'id': 2, 'kind': 'text', 'preview': '고정됨', 'pinned': true},
            ],
          };
        case 'settings_get':
          return {'ok': true, 'settings': {'max_items': 50}};
      }
      return {'ok': true};
    }

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: SizedBox(height: 760, child: KClipPanel(api: api)),
        ),
      ),
    );
    await tester.pump(const Duration(milliseconds: 20));
    await tester.pumpAndSettle();

    await tester.tap(find.byTooltip('고정 풀기'));
    await tester.pumpAndSettle();
    expect(sent.any((c) => c[0] == 'pin' &&
        (c[1] as Map)['id'] == 2 && (c[1] as Map)['pinned'] == false), isTrue);

    await tester.tap(find.byTooltip('지우기').first);
    await tester.pumpAndSettle();
    expect(sent.any((c) => c[0] == 'delete' && (c[1] as Map)['id'] == 2 ||
        c[0] == 'delete' && (c[1] as Map)['id'] == 1), isTrue);

    sent.clear();
    await tester.tap(find.byKey(const ValueKey('kclip-clear-all')));
    await tester.pumpAndSettle();
    expect(find.textContaining('고정한 항목 1개는 남고'), findsOneWidget);
    await tester.tap(find.text('지우기'));
    await tester.pumpAndSettle();
    final clear = sent.firstWhere((c) => c[0] == 'clear');
    expect((clear[1] as Map)['keep_pinned'], true);
  });

  group('몽땅클립보드 켜기 후 화면 전환', () {
    testWidgets('켜기 성공→관리 창으로 전환되고 소개 창 위젯은 사라진다', (tester) async {
      tester.view.physicalSize = const Size(1200, 900);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      var isRunning = false;
      final calls = <String>[];
      Future<Object?> api(String method, List<Object?> args) async {
        if (method == 'window_control') return {'ok': true, 'maximized': false};
        if (method != 'kclip') return {'ok': true};
        final action = args[0] as String;
        calls.add(action);
        switch (action) {
          case 'status':
            return {
              'ok': true,
              'running': isRunning,
              'available': true,
              'consent': '복사 기록 안내문',
              'status': isRunning ? {'items': 5, 'paused': false} : {},
            };
          case 'enable':
            isRunning = true;
            return {'ok': true, 'running': true};
          case 'list':
            return {'ok': true, 'items': []};
          case 'settings_get':
            return {'ok': true, 'settings': {}};
        }
        return {'ok': true};
      }

      await tester.pumpWidget(MaterialApp(home: Scaffold(
        body: SizedBox(height: 760, child: KClipPanel(api: api)),
      )));
      await tester.pumpAndSettle();

      // 소개·동의 화면 확인
      expect(find.text('복사 기록 안내문'), findsOneWidget);
      expect(find.byKey(const ValueKey('kclip-consent')), findsOneWidget);
      expect(find.byKey(const ValueKey('kclip-enable')), findsOneWidget);
      expect(find.byKey(const ValueKey('kclip-clear-all')), findsNothing);
      expect(find.byKey(const ValueKey('kclip-disable')), findsNothing);

      // 동의 체크 및 켜기 단추 누름
      await tester.tap(find.byKey(const ValueKey('kclip-consent')));
      await tester.pump();
      await tester.tap(find.byKey(const ValueKey('kclip-enable')));
      await tester.pumpAndSettle();

      // 성공 시 소개 창 위젯은 닫히고(사라지고) 관리 창 위젯이 뜸
      expect(calls, contains('enable'));
      expect(find.byKey(const ValueKey('kclip-consent')), findsNothing);
      expect(find.byKey(const ValueKey('kclip-enable')), findsNothing);
      expect(find.byKey(const ValueKey('kclip-clear-all')), findsOneWidget);
      expect(find.byKey(const ValueKey('kclip-disable')), findsOneWidget);
      expect(find.textContaining('기록 중 · 5개'), findsOneWidget);
      expect(find.text('몽땅클립보드를 켰습니다.'), findsOneWidget);
    });

    testWidgets('켜기 실패→소개 창 유지 및 오류 표시', (tester) async {
      tester.view.physicalSize = const Size(1200, 900);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      final calls = <String>[];
      Future<Object?> api(String method, List<Object?> args) async {
        if (method == 'window_control') return {'ok': true, 'maximized': false};
        if (method != 'kclip') return {'ok': true};
        final action = args[0] as String;
        calls.add(action);
        switch (action) {
          case 'status':
            return {
              'ok': true,
              'running': false,
              'available': true,
              'consent': '복사 기록 안내문',
              'status': {},
            };
          case 'enable':
            return {
              'ok': false,
              'code': 'KCLIP_INTEGRITY',
              'message': '몽땅클립보드 프로그램 파일이 손상됐습니다.',
            };
        }
        return {'ok': true};
      }

      await tester.pumpWidget(MaterialApp(home: Scaffold(
        body: SizedBox(height: 760, child: KClipPanel(api: api)),
      )));
      await tester.pumpAndSettle();

      // 동의 체크 후 켜기 단추 누름
      await tester.tap(find.byKey(const ValueKey('kclip-consent')));
      await tester.pump();
      await tester.tap(find.byKey(const ValueKey('kclip-enable')));
      await tester.pumpAndSettle();

      // 실패 시 소개 창 유지 및 오류 문구 표시
      expect(calls, contains('enable'));
      expect(find.byKey(const ValueKey('kclip-consent')), findsOneWidget);
      expect(find.byKey(const ValueKey('kclip-enable')), findsOneWidget);
      expect(find.byKey(const ValueKey('kclip-clear-all')), findsNothing);
      expect(find.byKey(const ValueKey('kclip-disable')), findsNothing);
      expect(find.text('몽땅클립보드 프로그램 파일이 손상됐습니다.'), findsOneWidget);
    });

    testWidgets('이미 켜져 있으면 진입 시 바로 기록 관리 창', (tester) async {
      tester.view.physicalSize = const Size(1200, 900);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      Future<Object?> api(String method, List<Object?> args) async {
        if (method == 'window_control') return {'ok': true, 'maximized': false};
        if (method != 'kclip') return {'ok': true};
        final action = args[0] as String;
        switch (action) {
          case 'status':
            return {
              'ok': true,
              'running': true,
              'available': true,
              'consent': '복사 기록 안내문',
              'status': {'items': 10, 'paused': false},
            };
          case 'list':
            return {'ok': true, 'items': []};
          case 'settings_get':
            return {'ok': true, 'settings': {}};
        }
        return {'ok': true};
      }

      await tester.pumpWidget(MaterialApp(home: Scaffold(
        body: SizedBox(height: 760, child: KClipPanel(api: api)),
      )));
      await tester.pumpAndSettle();

      // 진입 시 바로 관리 창 표시, 소개 창 위젯은 없음
      expect(find.byKey(const ValueKey('kclip-consent')), findsNothing);
      expect(find.byKey(const ValueKey('kclip-enable')), findsNothing);
      expect(find.byKey(const ValueKey('kclip-clear-all')), findsOneWidget);
      expect(find.byKey(const ValueKey('kclip-disable')), findsOneWidget);
      expect(find.textContaining('기록 중 · 10개'), findsOneWidget);
    });
    testWidgets('켜기는 느리게 시작해도 설정 화면으로 전환되고 이중 클릭은 한 번만 보낸다', (tester) async {
      tester.view.physicalSize = const Size(1200, 900);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      var statusCalls = 0;
      var enableCalls = 0;
      var started = false;
      Future<Object?> api(String method, List<Object?> args) async {
        if (method == 'window_control') return {'ok': true, 'maximized': false};
        if (method != 'kclip') return {'ok': true};
        switch (args[0] as String) {
          case 'status':
            if (started) statusCalls++;
            // 켜기 응답 뒤 3초가 지나서야 상주 프로그램이 응답한다.
            final up = started && statusCalls > 60;
            return {
              'ok': true,
              'running': up,
              'available': true,
              'consent': '복사 기록 안내문',
              'status': up ? {'items': 1, 'paused': false} : {},
            };
          case 'enable':
            enableCalls++;
            started = true;
            return {'ok': true, 'running': false};
          case 'list':
            return {'ok': true, 'items': []};
          case 'settings_get':
            return {'ok': true, 'settings': {}};
        }
        return {'ok': true};
      }

      await tester.pumpWidget(MaterialApp(home: Scaffold(
        body: SizedBox(height: 760, child: KClipPanel(api: api)),
      )));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('kclip-consent')));
      await tester.pump();
      await tester.tap(find.byKey(const ValueKey('kclip-enable')));
      await tester.pump(const Duration(milliseconds: 100));
      // 켜는 중에는 진행 표시가 보이고 단추는 눌리지 않는다.
      expect(find.byKey(const ValueKey('kclip-enable-progress')), findsOneWidget);
      expect(tester.widget<FilledButton>(find.byKey(const ValueKey('kclip-enable'))).onPressed, isNull);
      await tester.tap(find.byKey(const ValueKey('kclip-enable')), warnIfMissed: false);
      await tester.pump(const Duration(milliseconds: 100));
      await tester.pumpAndSettle();
      expect(enableCalls, 1);
      expect(find.byKey(const ValueKey('kclip-enable')), findsNothing);
      expect(find.byKey(const ValueKey('kclip-disable')), findsOneWidget);
      expect(find.byKey(const ValueKey('kclip-autostart-running')), findsOneWidget);
    });

    // ---- KCLIPSLOW1: 즉시 응답 + 상태 조회 ----
    Future<void> openEnable(WidgetTester tester, Future<Object?> Function(String, List<Object?>) api) async {
      tester.view.physicalSize = const Size(1200, 900);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      await tester.pumpWidget(MaterialApp(home: Scaffold(
        body: SizedBox(height: 760, child: KClipPanel(api: api)),
      )));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('kclip-consent')));
      await tester.pump();
    }

    testWidgets('켜기는 async 로 즉시 응답을 받고 단계 이름을 보여 준 뒤 완료되면 설정 화면으로 간다', (tester) async {
      var progressCalls = 0;
      var up = false;
      Map<String, Object?>? enablePayload;
      Future<Object?> api(String method, List<Object?> args) async {
        if (method == 'window_control') return {'ok': true, 'maximized': false};
        if (method != 'kclip') return {'ok': true};
        switch (args[0] as String) {
          case 'status':
            return {'ok': true, 'running': up, 'available': true, 'consent': '안내문', 'status': up ? {'items': 1} : {}};
          case 'enable':
            enablePayload = (args[1] as Map).cast<String, Object?>();
            return {'ok': true, 'starting': true, 'state': 'running', 'phase': '준비 중', 'running': false};
          case 'enable_progress':
            progressCalls++;
            if (progressCalls < 3) return {'ok': true, 'state': 'running', 'phase': 'kagent --enable'};
            up = true;
            return {'ok': true, 'state': 'done', 'running': true, 'autostart': true};
          case 'list':
            return {'ok': true, 'items': []};
          case 'settings_get':
            return {'ok': true, 'settings': {}};
        }
        return {'ok': true};
      }

      await openEnable(tester, api);
      await tester.tap(find.byKey(const ValueKey('kclip-enable')));
      await tester.pump(const Duration(milliseconds: 400));
      expect(enablePayload?['async'], true);
      expect(find.textContaining('켜는 중…'), findsOneWidget);
      expect(find.textContaining('kagent --enable'), findsOneWidget);
      await tester.pump(const Duration(seconds: 3));
      await tester.pumpAndSettle();
      expect(progressCalls, 3);
      expect(find.byKey(const ValueKey('kclip-disable')), findsOneWidget);
    });

    testWidgets('켜기 실패는 구체적 사유·단계·진단을 보여 주고 단추를 다시 누를 수 있다', (tester) async {
      Future<Object?> api(String method, List<Object?> args) async {
        if (method == 'window_control') return {'ok': true, 'maximized': false};
        if (method != 'kclip') return {'ok': true};
        switch (args[0] as String) {
          case 'status':
            return {'ok': true, 'running': false, 'available': true, 'consent': '안내문', 'status': {}};
          case 'enable':
            return {'ok': true, 'starting': true, 'state': 'running', 'phase': '준비 중'};
          case 'enable_progress':
            return {
              'ok': false, 'state': 'failed', 'message': '다른 설치 작업이 끝나기를 기다리다 시간이 지났습니다.',
              'diagnostic': 'update busy', 'failed_phase': 'kagent --enable',
            };
        }
        return {'ok': true};
      }

      await openEnable(tester, api);
      await tester.tap(find.byKey(const ValueKey('kclip-enable')));
      await tester.pump(const Duration(seconds: 1));
      await tester.pumpAndSettle();
      expect(find.textContaining('기다리다 시간이 지났습니다'), findsOneWidget);
      expect(find.textContaining('update busy'), findsOneWidget);
      expect(find.textContaining('kagent --enable'), findsOneWidget);
      expect(find.byKey(const ValueKey('kclip-enable')), findsOneWidget);
      expect(tester.widget<FilledButton>(find.byKey(const ValueKey('kclip-enable'))).onPressed, isNotNull);
    });

    testWidgets('조회 제한(60초)이 지나도 실제로 떠 있으면 실패로 단정하지 않고 성공 처리한다', (tester) async {
      var progressCalls = 0;
      var up = false;
      Future<Object?> api(String method, List<Object?> args) async {
        if (method == 'window_control') return {'ok': true, 'maximized': false};
        if (method != 'kclip') return {'ok': true};
        switch (args[0] as String) {
          case 'status':
            return {'ok': true, 'running': up, 'available': true, 'consent': '안내문', 'status': up ? {'items': 1} : {}};
          case 'enable':
            return {'ok': true, 'starting': true, 'state': 'running', 'phase': '준비 중'};
          case 'enable_progress':
            if (++progressCalls == 200) up = true; // 마지막 조회 직전에야 에이전트가 응답
            return {'ok': true, 'state': 'running', 'phase': 'kagent --enable'};
          case 'list':
            return {'ok': true, 'items': []};
          case 'settings_get':
            return {'ok': true, 'settings': {}};
        }
        return {'ok': true};
      }

      await openEnable(tester, api);
      await tester.tap(find.byKey(const ValueKey('kclip-enable')));
      await tester.pump(const Duration(seconds: 70));
      await tester.pumpAndSettle();
      expect(progressCalls, 200);
      expect(find.byKey(const ValueKey('kclip-disable')), findsOneWidget);
      expect(find.textContaining('enable poll timeout'), findsNothing);
    });

    testWidgets('조회 제한이 지나도 꺼져 있으면 마지막 단계와 진단을 알려 준다', (tester) async {
      Future<Object?> api(String method, List<Object?> args) async {
        if (method == 'window_control') return {'ok': true, 'maximized': false};
        if (method != 'kclip') return {'ok': true};
        switch (args[0] as String) {
          case 'status':
            return {'ok': true, 'running': false, 'available': true, 'consent': '안내문', 'status': {}};
          case 'enable':
            return {'ok': true, 'starting': true, 'state': 'running', 'phase': '준비 중'};
          case 'enable_progress':
            return {'ok': true, 'state': 'running', 'phase': '시작 확인'};
        }
        return {'ok': true};
      }

      await openEnable(tester, api);
      await tester.tap(find.byKey(const ValueKey('kclip-enable')));
      await tester.pump(const Duration(seconds: 70));
      await tester.pumpAndSettle();
      expect(find.textContaining('마지막 단계: 시작 확인'), findsOneWidget);
      expect(find.textContaining('enable poll timeout'), findsOneWidget);
    });

    testWidgets('동의 체크 없이는 켜기 단추가 눌리지 않아 enable을 보내지 않는다', (tester) async {
      tester.view.physicalSize = const Size(1200, 900);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      final calls = <String>[];
      Future<Object?> api(String method, List<Object?> args) async {
        if (method == 'window_control') return {'ok': true, 'maximized': false};
        if (method != 'kclip') return {'ok': true};
        calls.add(args[0] as String);
        return {'ok': true, 'running': false, 'available': true, 'consent': '안내', 'status': {}};
      }

      await tester.pumpWidget(MaterialApp(home: Scaffold(
        body: SizedBox(height: 760, child: KClipPanel(api: api)),
      )));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('kclip-enable')), warnIfMissed: false);
      await tester.pumpAndSettle();
      expect(calls, isNot(contains('enable')));
      expect(find.byKey(const ValueKey('kclip-enable')), findsOneWidget);
    });
  });
}
