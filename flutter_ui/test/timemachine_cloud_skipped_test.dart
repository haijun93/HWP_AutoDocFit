import 'package:docfit_ui/features/timemachine/timemachine_screen.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

/// 본문 색인이 내려받지 않고 건너뛴 온라인 전용 문서 수를 상태 줄에 보인다. 모든 경로는 합성 자료다.
void main() {
  Future<void> open(WidgetTester tester, Map<String, Object?> content) async {
    Future<Object?> api(String method, List<Object?> args) async {
      if (method == 'get_settings') return {'developer_mode': false};
      if (method != 'timemachine') return {'ok': true};
      return switch (args[0] as String) {
        'status' => {'ok': true, 'watch': 'app', 'scan': {'running': false}},
        'scan' => {'ok': true, 'by': 'app'},
        'settings_get' => {
            'ok': true,
            'settings': {'enabled': true, 'roots': [r'Z:\합성'], 'time_mode': 'max'},
          },
        'content_index_status' => {'ok': true, ...content},
        'day_counts' => {'ok': true, 'days': {}},
        'hour_density' => {'ok': true, 'hours': {}},
        _ => {'ok': true, 'items': []},
      };
    }

    await tester.binding.setSurfaceSize(const Size(1400, 900));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api))));
    await tester.pumpAndSettle();
    await tester.tap(find.text('본문검색'));
    await tester.pumpAndSettle();
  }

  const key = ValueKey('tm-content-skipped-cloud');

  testWidgets('건너뛴 온라인 전용 문서 수를 보인다', (tester) async {
    await open(tester, {'running': false, 'phase': 'finished', 'skipped_cloud': 3});
    expect(find.byKey(key), findsOneWidget);
    expect(find.textContaining('온라인 전용 3개'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('건너뛴 것이 없거나 옛 응답이면 보이지 않는다', (tester) async {
    await open(tester, {'running': false, 'phase': 'finished', 'skipped_cloud': 0});
    expect(find.byKey(key), findsNothing);
    await tester.pumpWidget(const SizedBox());
    await open(tester, {'running': false});
    expect(find.byKey(key), findsNothing);
    await tester.pumpWidget(const SizedBox());
  });
}
