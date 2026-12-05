import 'package:docfit_ui/features/search_compare/search_compare_screen.dart';
import 'package:docfit_ui/features/settings/settings_dialog.dart';
import 'package:docfit_ui/features/workspace/tab_navigation_shell.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

Map<String, Object?> ok(Object? data) => {'api_version': 1, 'ok': true, 'data': data, 'error': null};

const doneView = {
  'summary': '합성 자료 1,000개 파일에서 응답 시간 중앙값은 몽땅검색 1.2 ms, Everything 3.4 ms 로 몽땅검색이 약 2.8배 빨랐어요.',
  'note': '평소 쓰는 Everything 과 색인 방식이 달라요.',
  'rows': [
    {'kind': '한 낱말(흔함)', 'queries': 1, 'kfind_ms': 1.2, 'everything_ms': 3.4, 'same_count': 1, 'compared': 1, 'overlap': 1.0},
    {'kind': '초성', 'queries': 1, 'kfind_ms': 0.8, 'everything_ms': null, 'same_count': 0, 'compared': 0, 'overlap': null},
  ],
  'memory': {
    'kfind': {'private_mb': 5.7},
    'everything': {'private_mb': 5.5},
  },
};

class FakeCompare {
  FakeCompare({this.enabled = true, this.everything = true});
  bool enabled;
  bool everything;
  final calls = <Map>[];
  String state = 'idle';
  String failMessage = '';
  int done = 0;

  Future<Object?> call(String method, List<Object?> args) async {
    expect(method, 'search_compare');
    final p = args.first as Map;
    calls.add(p);
    switch (p['action']) {
      case 'state':
        if (!enabled) return ok({'enabled': false});
        return ok({
          'enabled': true,
          'state': state,
          'state_text': state == 'done' ? '비교를 마쳤어요' : (state == 'failed' ? '비교하지 못했어요' : '비교하는 중'),
          'message': state == 'failed' ? failMessage : '',
          'running': state == 'running',
          'progress': {'done': done, 'total': 10, 'phase': '측정'},
          if (state == 'done') 'view': doneView,
        });
      case 'detect':
        return ok({
          'kfind': true,
          'everything': everything,
          'message': everything ? 'Everything 을 찾았어요.' : '이 PC에서 Everything 을 찾지 못했어요. 몽땅검색만 측정합니다.',
        });
      case 'start':
        state = 'running';
        done = 3;
        return ok({'started': true});
      case 'cancel':
        state = 'cancelled';
        return ok({'cancelled': true});
      case 'pick_folder':
        return ok({'folder': r'C:\합성\폴더'});
      case 'save':
        return ok({'saved': true, 'path': r'C:\합성\결과.json', 'paths_hidden': true});
    }
    return ok(null);
  }
}

Future<void> pumpScreen(WidgetTester tester, FakeCompare fake) async {
  tester.view.physicalSize = const Size(1200, 1600);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(MaterialApp(
    home: SearchCompareScreen(api: fake.call, pollInterval: const Duration(milliseconds: 20)),
  ));
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('설정이 꺼져 있으면 안내만 보이고 상태 확인 외에 아무 명령도 보내지 않는다', (tester) async {
    final fake = FakeCompare(enabled: false);
    await pumpScreen(tester, fake);
    expect(find.byKey(const ValueKey('search-compare-off')), findsOneWidget);
    expect(find.byKey(const ValueKey('search-compare-start')), findsNothing);
    await tester.pump(const Duration(seconds: 1));
    expect(fake.calls.map((c) => c['action']).toList(), ['state']);
  });

  testWidgets('빠른 비교: 시작 → 진행(질의 n/N·취소 단추) → 결과 표·요약·저장', (tester) async {
    final fake = FakeCompare();
    await pumpScreen(tester, fake);
    expect(find.text('Everything 을 찾았어요'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('search-compare-start')));
    await tester.pump();
    await tester.pump();
    expect(find.byKey(const ValueKey('search-compare-progress')), findsOneWidget);
    expect(find.textContaining('질의 3/10'), findsOneWidget);
    expect(find.byKey(const ValueKey('search-compare-cancel')), findsOneWidget);
    expect(fake.calls.firstWhere((c) => c['action'] == 'start')['scope'], 'quick');
    fake.state = 'done';
    await tester.pump(const Duration(milliseconds: 50));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('search-compare-table')), findsOneWidget);
    expect(find.textContaining('약 2.8배'), findsOneWidget);
    expect(find.text('해당 없음'), findsOneWidget);
    expect(find.textContaining('5.7 MB'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('search-compare-save-json')));
    await tester.pumpAndSettle();
    final save = fake.calls.lastWhere((c) => c['action'] == 'save');
    expect(save['format'], 'json');
    expect(save['show_paths'], false);
    // 경로 가림이 기본: 저장 안내에 폴더 경로를 보이지 않는다.
    expect(find.textContaining(r'C:\합성'), findsNothing);
    expect(find.textContaining('결과.json'), findsOneWidget);
  });

  testWidgets('취소 단추가 취소 명령을 보낸다', (tester) async {
    final fake = FakeCompare();
    await pumpScreen(tester, fake);
    await tester.tap(find.byKey(const ValueKey('search-compare-start')));
    await tester.pump();
    await tester.pump();
    await tester.tap(find.byKey(const ValueKey('search-compare-cancel')));
    await tester.pumpAndSettle();
    expect(fake.calls.any((c) => c['action'] == 'cancel'), isTrue);
    expect(find.byKey(const ValueKey('search-compare-cancel')), findsNothing);
  });

  testWidgets('내 폴더: 확인 창에서 그만두면 시작하지 않고, 동의하면 confirmed 로 시작한다(경로는 가림)', (tester) async {
    final fake = FakeCompare();
    await pumpScreen(tester, fake);
    await tester.tap(find.byKey(const ValueKey('search-compare-scope-folder')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('search-compare-pick-folder')));
    await tester.pumpAndSettle();
    expect(find.textContaining('(경로 가림)'), findsOneWidget);
    expect(find.textContaining(r'C:\합성\폴더'), findsNothing);
    await tester.tap(find.byKey(const ValueKey('search-compare-start')));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('search-compare-confirm')), findsOneWidget);
    expect(find.textContaining('선택한 폴더를 읽어 색인을 만들어 비교해요'), findsOneWidget);
    // BENCHEV4: '이 폴더만'은 안전 장치로 지킨다 — 밖이 보이면 멈춘다는 것과 앱의 임시 시험 폴더도 함께 알린다.
    expect(find.textContaining('폴더 밖의 파일 이름이 하나라도 보이면 바로 멈추고 임시 색인을 지워요'), findsOneWidget);
    expect(find.textContaining('앱이 만든 임시 시험 폴더'), findsOneWidget);
    await tester.tap(find.text('그만두기'));
    await tester.pumpAndSettle();
    expect(fake.calls.any((c) => c['action'] == 'start'), isFalse);
    await tester.tap(find.byKey(const ValueKey('search-compare-start')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('search-compare-confirm-ok')));
    await tester.pump();
    final start = fake.calls.firstWhere((c) => c['action'] == 'start');
    expect(start['scope'], 'folder');
    expect(start['confirmed'], true);
    expect(start['folder'], r'C:\합성\폴더');
    fake.state = 'done';
    await tester.pumpAndSettle();
  });

  testWidgets('범위 위반으로 멈추면 쉬운 말 안내를 오류 색으로 보인다(경로 없음)', (tester) async {
    final fake = FakeCompare();
    await pumpScreen(tester, fake);
    await tester.tap(find.byKey(const ValueKey('search-compare-start')));
    await tester.pump();
    await tester.pump();
    fake.state = 'failed';
    fake.failMessage = '범위가 맞지 않아 중단했어요. 비교용 프로그램이 고른 범위 밖의 파일 이름까지 읽으려 해서 바로 끄고 임시 색인을 지웠어요. 평소 쓰는 Everything 과 내 파일은 그대로예요.';
    await tester.pump(const Duration(milliseconds: 50));
    await tester.pumpAndSettle();
    final status = find.byKey(const ValueKey('search-compare-status'));
    expect(status, findsOneWidget);
    final text = tester.widget<Text>(status);
    expect(text.data, contains('비교하지 못했어요 — 범위가 맞지 않아 중단했어요'));
    final theme = Theme.of(tester.element(status));
    expect(text.style?.color, theme.colorScheme.error);
    expect(find.byKey(const ValueKey('search-compare-table')), findsNothing);
    expect(find.byKey(const ValueKey('search-compare-cancel')), findsNothing);
  });

  testWidgets('경로·파일명 보이기를 켜면 고른 폴더가 보인다', (tester) async {
    final fake = FakeCompare();
    await pumpScreen(tester, fake);
    await tester.tap(find.byKey(const ValueKey('search-compare-scope-folder')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('search-compare-pick-folder')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('search-compare-show-paths')));
    await tester.pumpAndSettle();
    expect(find.textContaining(r'C:\합성\폴더'), findsOneWidget);
    expect(fake.calls.last['show_paths'], true);
  });

  testWidgets('Everything 이 없으면 몽땅검색만 측정한다고 알리고 설치를 권하지 않는다', (tester) async {
    final fake = FakeCompare(everything: false);
    await pumpScreen(tester, fake);
    expect(find.text('Everything 없이 몽땅검색만 측정해요'), findsOneWidget);
    expect(find.textContaining('설치'), findsNothing);
  });

  Future<Object?> Function(String, List<Object?>) settingsApi(bool on, List<String> methods) => (method, args) async {
        methods.add(method);
        return ok({
          'revision': 'r1',
          'running': false,
          'fields': [
            {'key': 'search_compare_everything', 'label': '검색 성능 비교(Everything)', 'type': 'boolean', 'default': false, 'group': '몽땅검색'},
          ],
          'values': {'search_compare_everything': on},
        });
      };

  testWidgets('설정 화면: 저장된 설정이 꺼져 있으면 비교 열기 단추가 없고 비교 서비스를 부르지 않는다', (tester) async {
    final methods = <String>[];
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: SettingsDialog(api: settingsApi(false, methods)))));
    await tester.pumpAndSettle();
    expect(find.textContaining('검색 성능 비교(Everything)'), findsWidgets);
    expect(find.byKey(const ValueKey('open-search-compare')), findsNothing);
    expect(methods.contains('search_compare'), isFalse);
  });

  testWidgets('설정 화면: 켜져 있으면 비교 열기 단추로 비교 화면이 열린다', (tester) async {
    tester.view.physicalSize = const Size(1400, 1300);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final methods = <String>[];
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: SettingsDialog(api: settingsApi(true, methods)))));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('open-search-compare')), findsOneWidget);
    expect(methods.contains('search_compare'), isFalse);
    await tester.ensureVisible(find.byKey(const ValueKey('open-search-compare')));
    await tester.tap(find.byKey(const ValueKey('open-search-compare')));
    await tester.pumpAndSettle();
    expect(find.byType(SearchCompareScreen), findsOneWidget);
    expect(methods.last, 'search_compare');
  });

  test('퀵몽땅검색이 여는 전용 창 번호는 17이고 탭 번호와 겹치지 않는다', () {
    expect(kSearchCompareScreen, 17);
    expect(isSearchCompareScreen(Uri.parse('http://x/index.html#screen=17')), isTrue);
    expect(isSearchCompareScreen(Uri.parse('http://x/index.html#screen=15')), isFalse);
    expect(soloTabFrom(Uri.parse('http://x/index.html#screen=17')), isNull);
    expect(kSearchCompareScreen >= kTabCount, isTrue);
  });
}
