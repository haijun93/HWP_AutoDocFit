import 'package:docfit_ui/features/timemachine/realtime_index_tile.dart';
import 'package:docfit_ui/features/timemachine/timemachine_api.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

Future<List<bool>> _pump(WidgetTester tester, Map<String, Object?>? status, {bool value = false}) async {
  final changes = <bool>[];
  var current = value;
  final api = TimemachineApi((method, args) async => {'ok': true, 'realtime': ?status});
  await tester.pumpWidget(MaterialApp(home: Scaffold(body: StatefulBuilder(builder: (context, update) =>
      RealtimeIndexTile(api: api, value: current, onChanged: (next) {
        changes.add(next);
        update(() => current = next);
      })))));
  await tester.pumpAndSettle();
  return changes;
}

void main() {
  testWidgets('꺼짐 상태를 보이고 켤 수 있다', (tester) async {
    final changes = await _pump(tester, {'supported': true, 'text': '꺼짐'});
    expect(tester.widget<SwitchListTile>(find.byKey(const ValueKey('tm-realtime'))).value, isFalse);
    expect(find.textContaining('상태: 꺼짐'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('tm-realtime')));
    await tester.pumpAndSettle();
    expect(changes, [true]);
  });

  testWidgets('켤 수 없는 실행에서는 스위치를 막고 이유를 보인다', (tester) async {
    final changes = await _pump(tester, {'supported': false, 'text': '꺼짐'});
    expect(tester.widget<SwitchListTile>(find.byKey(const ValueKey('tm-realtime'))).onChanged, isNull);
    expect(find.textContaining('설치한 앱에서만'), findsOneWidget);
    expect(changes, isEmpty);
  });

  testWidgets('켜져 있으면 대기·오류 상태를 보인다', (tester) async {
    await _pump(tester, {'supported': true, 'text': '오류 · 설정을 읽지 못해 색인하지 않음'}, value: true);
    expect(find.textContaining('상태: 오류 · 설정을 읽지 못해'), findsOneWidget);
  });

  testWidgets('상태를 모르면 스위치를 보이지 않는다', (tester) async {
    await _pump(tester, null);
    expect(find.byKey(const ValueKey('tm-realtime')), findsNothing);
  });
}
