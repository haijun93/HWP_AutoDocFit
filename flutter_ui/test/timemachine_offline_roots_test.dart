import 'package:docfit_ui/features/timemachine/timemachine_screen.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

/// 열 수 없는 조사 폴더는 목록에 남고 '연결 안 됨'으로 보인다. 모든 경로는 합성 자료다.
void main() {
  Future<void> open(WidgetTester tester, {required bool enabled, required List<String> offline}) async {
    Future<Object?> api(String method, List<Object?> args) async {
      if (method == 'get_settings') return {'developer_mode': false};
      if (method != 'timemachine') return {'ok': true};
      return switch (args[0] as String) {
        'status' => {'ok': true, 'watch': 'app', 'scan': {'running': false}},
        'scan' => {'ok': true, 'by': 'app'},
        'settings_get' => {
            'ok': true,
            'settings': {
              'enabled': enabled, 'roots': [r'C:\합성', r'Z:\합성'], 'time_mode': 'max',
              if (offline.isNotEmpty) 'offline_roots': offline,
            },
          },
        'content_index_status' => {'ok': true, 'running': false},
        'day_counts' => {'ok': true, 'days': {}},
        'hour_density' => {'ok': true, 'hours': {}},
        _ => {'ok': true, 'items': []},
      };
    }

    await tester.binding.setSurfaceSize(const Size(1400, 900));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api))));
    await tester.pumpAndSettle();
  }

  testWidgets('꺼진 화면의 폴더 목록에 연결 안 됨을 붙인다', (tester) async {
    await open(tester, enabled: false, offline: [r'Z:\합성']);
    expect(find.text(r'• Z:\합성 (연결 안 됨)'), findsOneWidget);
    expect(find.text(r'• C:\합성'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('켜진 화면에는 연결 안 된 폴더를 한 줄로 알린다', (tester) async {
    await open(tester, enabled: true, offline: [r'Z:\합성']);
    expect(find.byKey(const ValueKey('tm-offline-roots')), findsOneWidget);
    expect(find.textContaining(r'연결 안 됨: Z:\합성'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('모두 연결되어 있으면 아무 표시도 없다', (tester) async {
    await open(tester, enabled: true, offline: const []);
    expect(find.textContaining('연결 안 됨'), findsNothing);
    await tester.pumpWidget(const SizedBox());
  });
}
