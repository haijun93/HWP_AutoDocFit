// FOLDERQ1: '이름 찾기' 열 보기에서 경로 일치(낱말 일부가 폴더 이름에만 있음)는 이름 일치 뒤에 오고,
// 폴더 결과는 안의 파일 수를 보인다(합성 응답).
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:docfit_ui/features/timemachine/timemachine_screen.dart';

const _folder = {
  'name': '예산', 'path': 'C:\\synthetic\\예산', 'kind': 'folder', 'is_dir': true, 'size': null, 'mtime': 1.0,
  'extension': '', 'folder': 'C:\\synthetic', 'file_count': 3,
};
const _named = {
  'name': '예산 보고서.hwp', 'path': 'C:\\synthetic\\모음\\예산 보고서.hwp', 'kind': 'hwp', 'size': 2048, 'mtime': 1.0,
  'extension': 'hwp', 'folder': 'C:\\synthetic\\모음',
};
const _viaPath = {
  'name': '2026 보고서.hwp', 'path': 'C:\\synthetic\\예산\\2026 보고서.hwp', 'kind': 'hwp', 'size': 1024,
  'mtime': 1.0, 'extension': 'hwp', 'folder': 'C:\\synthetic\\예산', 'match': 'path',
};

Future<Object?> _api(String method, List<Object?> args) async {
  if (method == 'get_settings') {
    return {'api_version': 1, 'ok': true, 'data': {'values': {'developer_mode': false}}, 'developer_mode': false};
  }
  if (method != 'timemachine') return {'ok': true};
  final action = args[0] as String;
  switch (action) {
    case 'settings_get':
    case 'settings':
      return {'ok': true, 'settings': {'roots': ['C:\\synthetic'], 'enabled': true, 'time_mode': 'max'}};
    case 'status':
      return {'ok': true, 'enabled': true, 'stats': {'files': 1}, 'scan': {'running': false}};
    case 'file_search':
      return {'ok': true, 'names_index': 'ok', 'items': [_viaPath, _named, _folder]};
    default:
      return {'ok': true, 'items': <Object?>[]};
  }
}

double _top(WidgetTester tester, Map row) =>
    tester.getTopLeft(find.byKey(ValueKey('tm-file-row-${row['path']}'))).dy;

void main() {
  testWidgets('경로 일치는 이름 일치 뒤, 폴더는 안의 파일 수를 보인다', (tester) async {
    tester.view.physicalSize = const Size(1400, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(const MaterialApp(home: Scaffold(body: TimemachineScreen(api: _api))));
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const ValueKey('tm-file-search')), '예산 보고서');
    await tester.pump(const Duration(milliseconds: 400));
    await tester.pumpAndSettle();
    final table = find.byTooltip('열 보기');
    await tester.ensureVisible(table);
    await tester.tap(table);
    await tester.pumpAndSettle();

    // 이름순 정렬이어도 '2026 보고서.hwp'(경로 일치)는 이름 일치 둘 뒤에 온다.
    expect(_top(tester, _viaPath), greaterThan(_top(tester, _named)));
    expect(_top(tester, _viaPath), greaterThan(_top(tester, _folder)));
    expect(find.text('파일 3개'), findsOneWidget);
    expect(find.text('폴더'), findsWidgets);
  });
}
