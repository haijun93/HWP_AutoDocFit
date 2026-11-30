// QSYNTAX1: '이름 찾기'의 문법 도움말과 백엔드가 보낸 문법 안내 표시(합성 응답).
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:docfit_ui/features/timemachine/timemachine_screen.dart';

Future<Object?> _api(String method, List<Object?> args) async {
  if (method == 'get_settings') {
    return {'api_version': 1, 'ok': true, 'data': {'values': {'developer_mode': false}}, 'developer_mode': false};
  }
  if (method != 'timemachine') return {'ok': true};
  final action = args[0] as String;
  final payload = Map<String, Object?>.from(args.length > 1 ? args[1] as Map : {});
  switch (action) {
    case 'settings_get':
    case 'settings':
      return {'ok': true, 'settings': {'roots': ['C:\\synthetic'], 'enabled': true, 'time_mode': 'max'}};
    case 'status':
      return {'ok': true, 'enabled': true, 'stats': {'files': 1}, 'scan': {'running': false}};
    case 'range':
      return {
        'ok': true,
        'items': <Object?>[],
        if (payload['query'] == 'content:x') 'query_notice': '검색 문법: content: 는 지원하지 않습니다.',
      };
    default:
      return {'ok': true, 'items': <Object?>[]};
  }
}

void main() {
  testWidgets('이름 찾기 입력칸에 문법 도움말이 있고 지원하지 않는 문법은 안내한다', (tester) async {
    tester.view.physicalSize = const Size(1400, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(const MaterialApp(home: Scaffold(body: TimemachineScreen(api: _api))));
    await tester.pumpAndSettle();

    final help = find.byKey(const ValueKey('tm-name-syntax-help'));
    expect(help, findsOneWidget);
    expect(tester.widget<Tooltip>(help).message, allOf(contains('*.hwp'), contains('size:'), contains('dm:')));
    expect(find.byKey(const ValueKey('tm-query-notice')), findsNothing);

    await tester.enterText(find.byKey(const ValueKey('tm-file-search')), 'content:x');
    await tester.pump(const Duration(milliseconds: 350));
    await tester.pumpAndSettle();
    expect(find.text('검색 문법: content: 는 지원하지 않습니다.'), findsOneWidget);

    await tester.enterText(find.byKey(const ValueKey('tm-file-search')), '');
    await tester.pump(const Duration(milliseconds: 350));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('tm-query-notice')), findsNothing);
  });
}
