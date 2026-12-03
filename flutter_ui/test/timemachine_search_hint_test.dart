// SEARCHQ2: 초성·조사 대체로 찾았을 때 결과 위 한 줄 안내(백엔드 `search_hint`, 합성 응답).
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:docfit_ui/features/timemachine/timemachine_screen.dart';

const _fileRow = {
  'name': '보고서.hwp', 'path': 'C:\\synthetic\\보고서.hwp', 'kind': 'hwp', 'size': 10, 'mtime': 1.0,
  'extension': 'hwp', 'folder': 'C:\\synthetic',
};
const _contentRow = {'name': '예산서.hwp', 'path': 'C:\\synthetic\\예산서.hwp', 'snippet': '예산 편성 계획'};

Future<Object?> _api(String method, List<Object?> args) async {
  if (method == 'get_settings') {
    return {'api_version': 1, 'ok': true, 'data': {'values': {'developer_mode': false}}, 'developer_mode': false};
  }
  if (method != 'timemachine') return {'ok': true};
  final action = args[0] as String;
  final payload = Map<String, Object?>.from(args.length > 1 ? args[1] as Map : {});
  final query = payload['query'];
  switch (action) {
    case 'settings_get':
    case 'settings':
      return {'ok': true, 'settings': {'roots': ['C:\\synthetic'], 'enabled': true, 'time_mode': 'max'}};
    case 'status':
      return {'ok': true, 'enabled': true, 'stats': {'files': 1}, 'scan': {'running': false}};
    case 'file_search':
      return {
        'ok': true,
        'names_index': 'ok',
        'items': [if (query != '없는이름을') _fileRow],
        if (query == 'ㅂㄱㅅ') 'search_hint': '초성으로 찾았어요',
        if (query == '보고서의') 'search_hint': '조사를 떼고 찾았어요: 보고서',
      };
    case 'content_search':
      return {
        'ok': true,
        'items': [_contentRow],
        if (query == '예산을') 'search_hint': '조사를 떼고 찾았어요: 예산',
      };
    default:
      return {'ok': true, 'items': <Object?>[]};
  }
}

Future<void> _type(WidgetTester tester, String text) async {
  await tester.enterText(find.byKey(const ValueKey('tm-file-search')), text);
  await tester.pump(const Duration(milliseconds: 400));
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('이름 찾기 열 보기: 초성·조사 대체 안내를 결과 위에 보이고 보통 검색에는 없다', (tester) async {
    tester.view.physicalSize = const Size(1400, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(const MaterialApp(home: Scaffold(body: TimemachineScreen(api: _api))));
    await tester.pumpAndSettle();
    await _type(tester, 'ㅂㄱㅅ');
    final table = find.byTooltip('열 보기');
    await tester.ensureVisible(table);
    await tester.tap(table);
    await tester.pumpAndSettle();

    final hint = find.byKey(const ValueKey('tm-search-hint'));
    expect(hint, findsOneWidget);
    expect(find.text('초성으로 찾았어요'), findsOneWidget);
    // 오류 안내 줄이 아니다.
    expect(find.byKey(const ValueKey('tm-query-notice')), findsNothing);

    await _type(tester, '보고서의');
    expect(find.text('조사를 떼고 찾았어요: 보고서'), findsOneWidget);

    await _type(tester, '보고서');
    expect(hint, findsNothing);

    await _type(tester, '');
    expect(hint, findsNothing);
  });

  testWidgets('본문검색: 조사를 떼고 찾았으면 결과 위에 안내한다', (tester) async {
    tester.view.physicalSize = const Size(1400, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(const MaterialApp(home: Scaffold(body: TimemachineScreen(api: _api))));
    await tester.pumpAndSettle();
    await tester.tap(find.text('본문검색'));
    await tester.pumpAndSettle();

    await _type(tester, '예산을');
    expect(find.text('조사를 떼고 찾았어요: 예산'), findsOneWidget);

    await _type(tester, '예산');
    expect(find.byKey(const ValueKey('tm-search-hint')), findsNothing);
  });
}
