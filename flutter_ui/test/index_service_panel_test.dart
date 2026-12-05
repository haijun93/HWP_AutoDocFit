import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:docfit_ui/features/settings/index_service_panel.dart';

void main() {
  Widget host(Future<Object?> Function(String, List<Object?>) api) =>
      MaterialApp(home: Scaffold(body: IndexServicePanel(api: api)));

  testWidgets('꺼짐 상태에서 안내 후 관리자 권한으로 켜기', (tester) async {
    final calls = <String>[];
    var installed = false;
    await tester.pumpWidget(host((method, args) async {
      expect(method, 'index_service');
      calls.add(args.first as String);
      if (args.first == 'install') installed = true;
      return {
        'ok': true,
        'supported': true,
        'installed': installed,
        'running': installed,
        'busy': null,
        'message': installed ? '서비스를 시작했습니다.' : '',
        'last_ok': installed ? true : null,
      };
    }));
    await tester.pumpAndSettle();
    expect(calls, ['status']);
    expect(find.textContaining('꺼짐'), findsWidgets);
    expect(find.byKey(const ValueKey('index-service-install')), findsOneWidget);

    await tester.tap(find.byKey(const ValueKey('index-service-install')));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('index-service-install-dialog')), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('index-service-install-confirm')));
    await tester.pumpAndSettle();
    expect(calls, ['status', 'install']);
    expect(find.textContaining('켜짐'), findsWidgets);
    expect(find.text('서비스를 시작했습니다.'), findsOneWidget);
    expect(find.byKey(const ValueKey('index-service-uninstall')), findsOneWidget);
    expect(find.byKey(const ValueKey('index-service-install')), findsNothing);
  });

  testWidgets('진단 줄: 서비스 판과 없는 검색 기능을 보인다(SEARCH2A)', (tester) async {
    var line = '진단: 서비스 0.1.0 · 검색 기능 3/5 · 없는 기능: 본문·위계 초성 찾기, 약어 빠른 찾기';
    var missing = <String>['body_initials', 'names_alt_scan'];
    await tester.pumpWidget(host((method, args) async => {
          'ok': true, 'supported': true, 'installed': true, 'running': true, 'busy': null, 'message': '',
          'last_ok': null, 'diagnostics': {'line': line, 'missing': missing},
        }));
    await tester.pumpAndSettle();
    final tile = find.byKey(const ValueKey('index-service-diagnostics'));
    expect(tile, findsOneWidget);
    expect(find.descendant(of: tile, matching: find.text(line)), findsOneWidget);
    expect(find.descendant(of: tile, matching: find.byIcon(Icons.info_outline)), findsOneWidget);
    line = '진단: 서비스 0.1.0 · 검색 기능 5/5 · 모두 있음';
    missing = [];
    await tester.tap(find.text('상태 새로고침'));
    await tester.pumpAndSettle();
    expect(find.descendant(of: tile, matching: find.byIcon(Icons.check_circle_outline)), findsOneWidget);
  });

  testWidgets('진단 줄이 없는 예전 응답은 줄을 보이지 않는다', (tester) async {
    await tester.pumpWidget(host((method, args) async =>
        {'ok': true, 'supported': true, 'installed': false, 'running': false, 'busy': null, 'message': '', 'last_ok': null}));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('index-service-diagnostics')), findsNothing);
  });

  testWidgets('승인을 거절하면 오류 메시지를 보이고 꺼짐 유지', (tester) async {
    await tester.pumpWidget(host((method, args) async {
      if (args.first == 'install') {
        return {'ok': true, 'supported': true, 'installed': false, 'running': false, 'busy': null,
            'message': '관리자 승인을 거절했습니다.', 'last_ok': false};
      }
      return {'ok': true, 'supported': true, 'installed': false, 'running': false, 'busy': null, 'message': '', 'last_ok': null};
    }));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('index-service-install')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('index-service-install-confirm')));
    await tester.pumpAndSettle();
    expect(find.text('관리자 승인을 거절했습니다.'), findsOneWidget);
    expect(find.byKey(const ValueKey('index-service-install')), findsOneWidget);
  });
}
