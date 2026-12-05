// FOLDERQ2: 타임라인 목록의 이름 검색에서 폴더 이름으로 맞은 '경로 일치' 파일은 이름 일치 뒤 따로 묶인
// 구역에 오고, '경로 일치' 표지와 폴더별 '폴더 · 파일 N개'를 보인다(합성 응답).
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:docfit_ui/features/timemachine/timemachine_screen.dart';

final _now = DateTime.now().millisecondsSinceEpoch / 1000;

Map<String, Object?> _row(int id, String name, String folder, double workTime, {bool viaPath = false}) => {
  'id': id, 'name': name, 'kind': 'hwp', 'size': 2048, 'mtime': workTime, 'ctime': workTime,
  'work_time': workTime, 'flags': <String>[], 'cloud': false, 'folder': folder,
  if (viaPath) 'match': 'path',
};

// 서비스 순서: 이름 일치(시간순) 다음 경로 일치(시간순). 경로 일치 쪽이 더 최근이어도 뒤에 온다.
final _named = _row(1, '예산 보고서.hwp', 'C:\\synthetic\\모음', _now - 7200);
final _viaPath1 = _row(2, '2026 보고서.hwp', 'C:\\synthetic\\예산', _now - 60, viaPath: true);
final _viaPath2 = _row(3, '최종 보고서.hwp', 'C:\\synthetic\\예산', _now - 120, viaPath: true);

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
      return {'ok': true, 'enabled': true, 'stats': {'files': 3}, 'scan': {'running': false}};
    case 'range':
      if ((payload['offset'] as int? ?? 0) > 0) return {'ok': true, 'items': <Object?>[]};
      final query = '${payload['query'] ?? ''}';
      return {'ok': true, 'items': query.isEmpty ? [_viaPath1, _viaPath2, _named].map((r) => {...r}..remove('match')).toList()
          : [_named, _viaPath1, _viaPath2]};
    default:
      return {'ok': true, 'items': <Object?>[]};
  }
}

double _top(WidgetTester tester, Map row) => tester.getTopLeft(find.byKey(ValueKey('tm-row-${row['id']}'))).dy;

void main() {
  testWidgets('경로 일치 파일은 이름 일치 뒤 구역에 표지·폴더별 파일 수와 함께 온다', (tester) async {
    tester.view.physicalSize = const Size(1400, 1400);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(const MaterialApp(home: Scaffold(body: TimemachineScreen(api: _api))));
    await tester.pumpAndSettle();
    // 검색어가 없으면 구역·표지가 없다.
    expect(find.byKey(const ValueKey('tm-path-section')), findsNothing);
    expect(find.text('경로 일치'), findsNothing);

    await tester.enterText(find.byKey(const ValueKey('tm-file-search')), '예산 보고서');
    await tester.pump(const Duration(milliseconds: 400));
    await tester.pumpAndSettle();

    final section = find.byKey(const ValueKey('tm-path-section'));
    expect(section, findsOneWidget);
    expect(find.text('폴더 이름으로 찾은 파일 · 경로 일치'), findsOneWidget);
    expect(find.text('예산 · 폴더 · 파일 2개'), findsOneWidget);
    expect(find.text('경로 일치'), findsNWidgets(2));
    // 이름 일치(더 오래됨) → 구역 머리 → 경로 일치(최신 먼저).
    final sectionTop = tester.getTopLeft(section).dy;
    expect(_top(tester, _named), lessThan(sectionTop));
    expect(_top(tester, _viaPath1), greaterThan(sectionTop));
    expect(_top(tester, _viaPath2), greaterThan(_top(tester, _viaPath1)));
  });
}
