import 'package:docfit_ui/features/timemachine/timemachine_screen.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

/// 색인 초기화는 확인 대화상자를 거친다. 모든 경로는 합성 자료다.
void main() {
  testWidgets('색인 초기화는 확인해야만 보내고 취소하면 아무것도 지우지 않는다', (tester) async {
    final actions = <String>[];
    Future<Object?> api(String method, List<Object?> args) async {
      if (method == 'get_settings') return {'developer_mode': false};
      if (method != 'timemachine') return {'ok': true};
      final action = args[0] as String;
      actions.add(action);
      return switch (action) {
        'status' => {'ok': true, 'watch': 'app', 'scan': {'running': false}},
        'scan' => {'ok': true, 'by': 'app'},
        'settings_get' => {
            'ok': true,
            'settings': {'enabled': true, 'roots': [r'Z:\합성'], 'time_mode': 'max'},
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
    await tester.tap(find.text('본문검색'));
    await tester.pumpAndSettle();

    await tester.tap(find.byKey(const ValueKey('tm-reset-index')));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('tm-reset-index-dialog')), findsOneWidget);
    expect(find.textContaining('원본 파일은 건드리지 않아요'), findsOneWidget);
    await tester.tap(find.text('취소'));
    await tester.pumpAndSettle();
    expect(actions, isNot(contains('content_index_reset')));

    await tester.tap(find.byKey(const ValueKey('tm-reset-index')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('tm-reset-index-confirm')));
    await tester.pumpAndSettle();
    expect(actions.where((a) => a == 'content_index_reset'), hasLength(1));

    await tester.pumpWidget(const SizedBox());
  });

  // 창을 띄울 때의 연결 상태를 알린다. 화면을 연 뒤에 끊긴 폴더도 잡아야 한다.
  for (final (name, atOpen, atReset, shown) in [
    ('화면을 연 뒤 끊긴 폴더를 알린다', <String>[], <String>[r'Y:\합성 USB'], <String>[r'Y:\합성 USB']),
    ('다시 연결된 폴더는 알리지 않는다', <String>[r'Y:\합성 USB'], <String>[], <String>[]),
    ('상태를 확인하지 못하면 마지막으로 안 폴더를 알린다', <String>[r'Y:\합성 USB'], null, <String>[r'Y:\합성 USB']),
  ]) {
    testWidgets('색인 초기화 확인 창: $name', (tester) async {
      var resetting = false;
      Future<Object?> api(String method, List<Object?> args) async {
        if (method == 'get_settings') return {'developer_mode': false};
        if (method != 'timemachine') return {'ok': true};
        final action = args[0] as String;
        if (action == 'status' && resetting) {
          if (atReset == null) throw StateError('합성 통신 실패');
          return {'ok': true, 'watch': 'app', if (atReset.isNotEmpty) 'offline_roots': atReset};
        }
        return switch (action) {
          'status' => {'ok': true, 'watch': 'app', 'scan': {'running': false}},
          'scan' => {'ok': true, 'by': 'app'},
          'settings_get' => {
              'ok': true,
              'settings': {
                'enabled': true,
                'roots': [r'Z:\합성', r'Y:\합성 USB'],
                'time_mode': 'max',
                if (atOpen.isNotEmpty) 'offline_roots': atOpen,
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
      await tester.tap(find.text('본문검색'));
      await tester.pumpAndSettle();

      resetting = true;
      await tester.tap(find.byKey(const ValueKey('tm-reset-index')));
      await tester.pumpAndSettle();
      final warning = find.byKey(const ValueKey('tm-reset-index-offline'));
      if (shown.isEmpty) {
        expect(warning, findsNothing);
      } else {
        final text = tester.widget<Text>(warning).data!;
        expect(text, contains('본문 색인도 지워지고'));
        expect(text, contains('다시 연결할 때까지 만들 수 없어요'));
        for (final root in shown) {
          expect(text, contains(root));
        }
        expect(text, isNot(contains(r'Z:\합성')));
      }
      await tester.tap(find.text('취소'));
      await tester.pumpAndSettle();
      await tester.pumpWidget(const SizedBox());
    });
  }
}
