import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:docfit_ui/features/timemachine/timemachine_screen.dart';
import 'package:docfit_ui/core/hierarchy_ffi.dart';

void main() {
  _labelsTest();
  for (final mode in ['파일명', '본문검색', '위계검색']) {
    for (final withId in [true, false]) {
      if (mode == '파일명' && !withId) continue;
      testWidgets('$mode 문서 열기는 더블클릭과 미리보기 버튼에서 ${withId ? 'id' : 'path'}를 보내고 실패 이유를 표시한다', (tester) async {
        await tester.binding.setSurfaceSize(const Size(1400, 1000));
        addTearDown(() => tester.binding.setSurfaceSize(null));
        const path = r'C:\TM\보고서.hwpx';
        final result = <String, Object?>{
          if (withId) 'id': 42, 'name': '보고서.hwpx', 'file_name': '보고서.hwpx',
          'path': path, 'folder': r'C:\TM', 'kind': 'hwpx', 'snippet': '검색 본문',
          'size': 10, 'mtime': 1000.0, 'ctime': 1000.0, 'work_time': 1000.0,
        };
        final api = _FakeApi(enabled: true, contentSearchResults: [result], fileSearchResults: [result]);
        api.relatedResponse = {'ok': true, 'items': [result]};
        var fail = false;
        var throwOpen = false;
        Future<Object?> call(String method, List<Object?> args) async {
          if (method == 'timemachine' && args[0] == 'open') {
            await api.call(method, args);
            if (throwOpen) throw StateError('connection lost');
            return fail ? {'ok': false, 'message': '활성 검색 폴더 밖의 파일입니다.'} : {'ok': true};
          }
          return api.call(method, args);
        }
        await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: call))));
        await tester.pumpAndSettle();
        if (mode != '파일명') {
          await tester.tap(find.text(mode));
        } else {
          await tester.tap(find.byTooltip('열 보기'));
        }
        await tester.pumpAndSettle();
        await tester.enterText(find.byKey(const ValueKey('tm-file-search')), '보고서');
        await tester.pump(const Duration(milliseconds: 400));
        await tester.pumpAndSettle();
        final row = find.byKey(ValueKey(mode == '파일명' ? 'tm-file-row-42' : 'tm-content-row-${withId ? 42 : path}'));
        await tester.tap(row);
        await tester.pump(const Duration(milliseconds: 350));
        await tester.pumpAndSettle();
        await tester.tap(find.text('문서 열기'));
        await tester.pumpAndSettle();
        final payload = withId ? {'id': 42} : {'path': path};
        expect(api.calls.where((c) => c.$1 == 'open').single.$2, payload);
        fail = true;
        await tester.tap(row);
        await tester.pump(const Duration(milliseconds: 50));
        await tester.tap(row);
        await tester.pumpAndSettle();
        expect(api.calls.where((c) => c.$1 == 'open').length, 2);
        expect(api.calls.where((c) => c.$1 == 'open').last.$2, payload);
        expect(find.text('활성 검색 폴더 밖의 파일입니다.'), findsOneWidget);
        throwOpen = true;
        await tester.tap(find.text('문서 열기'));
        await tester.pumpAndSettle();
        expect(find.text('파일을 열지 못했습니다. 앱 연결을 확인해 주세요.'), findsOneWidget);
        expect(tester.takeException(), isNull);
      });
    }
  }

  // SEARCH2A: 이름 찾기·본문·위계 결과 줄은 같은 오른쪽 클릭 메뉴(퀵몽땅검색 창과 같은 이름·순서)를 쓴다.
  for (final mode in ['파일명', '본문검색', '위계검색']) {
    testWidgets('$mode 결과 줄 오른쪽 클릭: 열기·폴더 열기·경로 복사·이름 복사', (tester) async {
      await tester.binding.setSurfaceSize(const Size(1400, 1000));
      addTearDown(() => tester.binding.setSurfaceSize(null));
      final copied = <String>[];
      tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(SystemChannels.platform, (call) async {
        if (call.method == 'Clipboard.setData') copied.add('${(call.arguments as Map)['text']}');
        return null;
      });
      addTearDown(() => tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(SystemChannels.platform, null));
      const path = r'C:\TM\보고서.hwpx';
      final result = <String, Object?>{
        'id': 42, 'name': '보고서.hwpx', 'file_name': '보고서.hwpx',
        'path': path, 'folder': r'C:\TM', 'kind': 'hwpx', 'snippet': '검색 본문',
        'size': 10, 'mtime': 1000.0, 'ctime': 1000.0, 'work_time': 1000.0,
      };
      final api = _FakeApi(enabled: true, contentSearchResults: [result], fileSearchResults: [result]);
      api.relatedResponse = {'ok': true, 'items': [result]};
      await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api.call))));
      await tester.pumpAndSettle();
      if (mode != '파일명') {
        await tester.tap(find.text(mode));
      } else {
        await tester.tap(find.byTooltip('열 보기'));
      }
      await tester.pumpAndSettle();
      await tester.enterText(find.byKey(const ValueKey('tm-file-search')), '보고서');
      await tester.pump(const Duration(milliseconds: 400));
      await tester.pumpAndSettle();
      final row = find.byKey(ValueKey(mode == '파일명' ? 'tm-file-row-42' : 'tm-content-row-42'));
      Future<void> menu(String item) async {
        await tester.tap(row, buttons: kSecondaryButton);
        await tester.pumpAndSettle();
        await tester.tap(find.byKey(ValueKey('tm-result-menu-$item')));
        await tester.pumpAndSettle();
      }
      await tester.tap(row, buttons: kSecondaryButton);
      await tester.pumpAndSettle();
      final labels = ['open', 'reveal', 'copyPath', 'copyName']
          .map((k) => tester.widget<Text>(find.descendant(of: find.byKey(ValueKey('tm-result-menu-$k')), matching: find.byType(Text))).data)
          .toList();
      expect(labels, ['열기', '폴더 열기', '경로 복사', '이름 복사']);
      await tester.tapAt(const Offset(5, 5));
      await tester.pumpAndSettle();
      await menu('copyPath');
      await menu('copyName');
      expect(copied, [path, '보고서.hwpx']);
      await menu('reveal');
      expect(api.calls.where((c) => c.$1 == 'reveal').single.$2, {'id': 42});
      await menu('open');
      expect(api.calls.where((c) => c.$1 == 'open').single.$2, {'id': 42});
      expect(tester.takeException(), isNull);
    });
  }

  for (final phase in ['indexing', 'reindexing']) {
    testWidgets('화면 진입 시 $phase 상태를 읽고 자동 진행을 폴링한다', (tester) async {
      final api = _FakeApi(enabled: true, developerMode: false);
      api.contentStatus = {'ok': true, 'phase': phase, 'seen': 5, 'indexed': 3, 'errors': 0};
      await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api.call))));
      await tester.pumpAndSettle();
      expect(api.calls.any((c) => c.$1 == 'content_index_status'), true);
      await tester.tap(find.text('본문검색'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 100));
      expect(find.byType(LinearProgressIndicator), findsOneWidget);
      expect(find.text('5건 확인 · 3건 색인 · 실패 0건'), findsOneWidget);
      expect(api.calls.any((c) => c.$1 == 'content_index_start'), false);
      final before = api.calls.where((c) => c.$1 == 'content_index_status').length;
      api.contentStatus = {'ok': true, 'phase': 'finished', 'running': false, 'errors': 0};
      await tester.pump(const Duration(seconds: 1));
      await tester.pumpAndSettle();
      expect(api.calls.where((c) => c.$1 == 'content_index_status').length, greaterThan(before));
      expect(find.byType(LinearProgressIndicator), findsNothing);
    });
  }

  testWidgets('자동 색인 진행률 배너가 n/N을 표시하고 완료 시 사라진다', (tester) async {
    final api = _FakeApi(enabled: true, developerMode: false);
    api.contentStatus = {
      'ok': true, 'phase': 'indexing', 'trigger': 'auto', 'processed': 2,
      'total': 5, 'seen': 2, 'indexed': 2, 'errors': 0,
    };
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api.call))));
    await tester.pumpAndSettle();
    await tester.tap(find.text('본문검색'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.text('색인 중 2/5'), findsOneWidget);
    api.contentStatus = {'ok': true, 'phase': 'finished', 'trigger': 'auto', 'running': false,
      'processed': 5, 'total': 5, 'needs_reindex': false, 'needs_reindex_count': 0};
    await tester.pump(const Duration(seconds: 1));
    await tester.pumpAndSettle();
    expect(find.text('색인 중 2/5'), findsNothing);
    expect(find.byType(LinearProgressIndicator), findsNothing);
  });

  testWidgets('검색에서 자동 재색인을 발견하고 취소 요청도 진행 상태로 유지한다', (tester) async {
    final api = _FakeApi(enabled: true);
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api.call))));
    await tester.pumpAndSettle();
    await tester.tap(find.text('본문검색'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    api.contentStatus = {'ok': true, 'phase': 'reindexing', 'seen': 7, 'indexed': 4, 'errors': 1};
    await tester.enterText(find.byKey(const ValueKey('tm-file-search')), '회의');
    await tester.pump(const Duration(milliseconds: 400));
    await tester.pump();
    expect(find.text('7건 확인 · 4건 색인 · 실패 1건'), findsOneWidget);
    expect(find.byType(LinearProgressIndicator), findsOneWidget);
    api.contentStatus = {'ok': true, 'phase': 'cancel_requested', 'running': true};
    await tester.pump(const Duration(seconds: 1));
    await tester.pump();
    expect(find.byType(LinearProgressIndicator), findsOneWidget);
    api.contentStatus = {'ok': true, 'phase': 'cancelled', 'running': false};
    await tester.pump(const Duration(seconds: 1));
    await tester.pumpAndSettle();
    expect(find.byType(LinearProgressIndicator), findsNothing);
  });

  testWidgets('재색인 안내를 상태에서 읽고 완료 시 지운다', (tester) async {
    final api = _FakeApi(enabled: true);
    api.contentStatus = {'ok': true, 'phase': 'idle', 'needs_reindex': true,
      'needs_reindex_count': 2, 'reindex_guide': '기존 본문 색인은 위계 정보가 없어 재색인이 필요합니다.'};
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api.call))));
    await tester.pumpAndSettle();
    await tester.tap(find.text('본문검색'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    await tester.enterText(find.byKey(const ValueKey('tm-file-search')), '회의');
    await tester.pump(const Duration(milliseconds: 400));
    await tester.pumpAndSettle();
    expect(find.textContaining('재색인 필요: 2건'), findsOneWidget);
    api.contentStatus = {'ok': true, 'phase': 'finished', 'needs_reindex': false, 'needs_reindex_count': 0};
    await tester.enterText(find.byKey(const ValueKey('tm-file-search')), '사업');
    await tester.pump(const Duration(milliseconds: 400));
    await tester.pumpAndSettle();
    expect(find.textContaining('재색인 필요: 2건'), findsNothing);
  });

  testWidgets('상태 통신 실패 후 진행을 유지하고 폴링으로 복구한다', (tester) async {
    final api = _FakeApi(enabled: true);
    api.contentStatus = {'ok': true, 'phase': 'reindexing'};
    var failStatus = false;
    Future<Object?> call(String method, List<Object?> args) async {
      if (failStatus && method == 'timemachine' && args[0] == 'content_index_status') {
        throw StateError('temporary connection failure');
      }
      return api.call(method, args);
    }
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: call))));
    await tester.pumpAndSettle();
    await tester.tap(find.text('본문검색'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    failStatus = true;
    await tester.pump(const Duration(seconds: 1));
    await tester.pump();
    expect(find.byType(LinearProgressIndicator), findsOneWidget);
    failStatus = false;
    api.contentStatus = {'ok': true, 'phase': 'failed', 'running': false, 'failure_reason': 'test failure'};
    await tester.pump(const Duration(seconds: 1));
    await tester.pumpAndSettle();
    expect(find.byType(LinearProgressIndicator), findsNothing);
  });

  test('DLL이 없는 환경에서 위계 FFI는 기존 백엔드 대체 경로를 선택한다', () {
    if (!Platform.isWindows) {
      expect(HierarchyFfi.instance.analyze([{'text': '1. 항목'}]), isNull);
    }
  });
  testWidgets('켜기 후 목록과 날짜 머리글 표시', (tester) async {
    final api = _FakeApi();
    await tester.pumpWidget(MaterialApp(home:Scaffold(body:TimemachineScreen(api:api.call))));
    await tester.pumpAndSettle();
    expect(find.text('켜기'),findsOneWidget);
    expect(api.calls.any((call)=>call.$1=='scan'),false);
    await tester.tap(find.text('켜기'));
    await tester.pumpAndSettle();
    expect(api.calls.any((call)=>call.$1=='settings_set'),true);
    expect(api.calls.any((call)=>call.$1=='scan'),true);
    expect(find.text('보고서.pdf'),findsOneWidget);
    expect(find.textContaining('오늘 ·'),findsOneWidget);
  });

  testWidgets('일반 모드에서도 본문검색·위계검색 진입과 요청이 가능하다', (tester) async {
    final api = _FakeApi(enabled: true, developerMode: false);
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api.call))));
    await tester.pumpAndSettle();
    expect(find.text('파일명'), findsOneWidget);
    expect(find.text('본문검색'), findsAtLeastNWidgets(1));
    expect(find.text('위계검색'), findsOneWidget);
    await tester.tap(find.text('본문검색'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    await tester.enterText(find.byKey(const ValueKey('tm-file-search')), '회의');
    await tester.pump(const Duration(milliseconds: 400));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('tm-content-sort-dropdown')), findsOneWidget);
    await tester.tap(find.text('위계검색'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const ValueKey('tm-file-search')), '사업');
    await tester.pump(const Duration(milliseconds: 400));
    await tester.pumpAndSettle();
    expect(api.calls.any((c) => c.$1 == 'related_search'), true);
  });

  testWidgets('일반 모드에서 검색 후 개발자 모드를 꺼도 본문검색·위계검색이 유지된다', (tester) async {
    final api = _FakeApi(enabled: true, developerMode: false);
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api.call))));
    await tester.pumpAndSettle();
    await tester.tap(find.text('본문검색'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.byKey(const ValueKey('tm-content-sort-dropdown')), findsOneWidget);

    api.developerMode = false;
    await tester.pump(const Duration(milliseconds: 1100));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('tm-content-sort-dropdown')), findsOneWidget);

    api.developerMode = true;
    await tester.pump(const Duration(milliseconds: 1100));
    await tester.pumpAndSettle();
    expect(find.text('본문검색'), findsAtLeastNWidgets(1));
    expect(find.text('위계검색'), findsOneWidget);
  });

  testWidgets('상단 메뉴는 여러 창 너비에서 잘리지 않고 좁으면 접힌다', (tester) async {
    final api = _FakeApi(enabled: true);
    addTearDown(() => tester.binding.setSurfaceSize(null));
    // 320px 미만은 본문 달력(7칸×36px)이 먼저 넘치므로 상단 메뉴 시험은 320px부터 본다.
    for (final width in [320.0, 340.0, 360.0, 480.0, 600.0, 640.0, 800.0, 900.0, 1024.0, 1400.0]) {
      await tester.binding.setSurfaceSize(Size(width, 900));
      await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(key: ValueKey(width), api: api.call))));
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull, reason: '너비 $width');
      final inner = width - 24; // 메뉴 줄 좌우 여백 12px
      // 확장자·검색·검색 방식은 어느 너비에서나 화면 안에 온전히 보인다.
      final always = <Finder>[
        find.byKey(const ValueKey('tm-extensions')),
        find.byKey(const ValueKey('tm-file-search')),
        inner < 340 ? find.byKey(const ValueKey('tm-search-mode-menu')) : find.byKey(const ValueKey('tm-search-mode')),
        if (inner < 600) find.byKey(const ValueKey('tm-kind-menu')),
        if (inner < 900) find.byKey(const ValueKey('tm-more-menu')),
        if (inner >= 900) find.byKey(const ValueKey('tm-clear-thumb-cache')),
        if (inner >= 900) find.text('다시 훑기'),
      ];
      for (final finder in always) {
        expect(finder, findsOneWidget, reason: '너비 $width: $finder');
        final rect = tester.getRect(finder);
        expect(rect.left >= 0 && rect.right <= width + 0.5, true, reason: '너비 $width: $finder 잘림 $rect');
      }
      expect(find.byType(FilterChip), inner < 600 ? findsNothing : findsNWidgets(6), reason: '너비 $width');
      if (inner < 900) {
        expect(find.byKey(const ValueKey('tm-clear-thumb-cache')), findsNothing);
        await tester.tap(find.byKey(const ValueKey('tm-more-menu')));
        await tester.pumpAndSettle();
        expect(find.text('다시 훑기'), findsWidgets);
        expect(find.text('썸네일 캐시 지우기'), findsOneWidget);
        await tester.tap(find.text('썸네일 캐시 지우기'));
        await tester.pumpAndSettle();
        expect(api.calls.where((c) => c.$1 == 'thumbnail_cache_clear').isNotEmpty, true, reason: '너비 $width');
      }
    }
  });

  testWidgets('좁은 창의 종류 메뉴와 검색 방식 메뉴가 필터·모드를 바꾼다', (tester) async {
    final api = _FakeApi(enabled: true, developerMode: true);
    addTearDown(() => tester.binding.setSurfaceSize(null));
    await tester.binding.setSurfaceSize(const Size(300, 900));
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api.call))));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('tm-kind-menu')));
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(CheckedPopupMenuItem<String>, 'PDF'));
    await tester.pumpAndSettle();
    expect(api.calls.where((c) => c.$1 == 'range').last.$2['kinds'], ['pdf']);
    expect(find.text('종류 1'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('tm-search-mode-menu')));
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(CheckedPopupMenuItem<String>, '본문검색'));
    await tester.pumpAndSettle();
    expect(find.descendant(of: find.byKey(const ValueKey('tm-search-mode-menu')), matching: find.text('본문검색')), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('달력 날짜를 누르면 조회 기간이 바뀐다', (tester) async {
    final api=_FakeApi(enabled:true);
    await tester.pumpWidget(MaterialApp(home:Scaffold(body:TimemachineScreen(api:api.call))));
    await tester.pumpAndSettle();
    final day=DateTime.now().day;
    await tester.tap(find.byKey(ValueKey('tm-day-$day'))); await tester.pumpAndSettle();
    final range=api.calls.where((call)=>call.$1=='range').last.$2;
    expect(range['limit'],200); expect(range['offset'],0);
    expect((range['end'] as double)-(range['start'] as double),closeTo(86400,1));
  });

  testWidgets('달력 요일과 월 날짜 칸은 일요일부터 시작한다', (tester) async {
    final api = _FakeApi(enabled: true);
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api.call))));
    await tester.pumpAndSettle();
    final weekdays = find.byKey(const ValueKey('tm-calendar-weekdays'));
    final sunday = find.descendant(of: weekdays, matching: find.text('일'));
    final monday = find.descendant(of: weekdays, matching: find.text('월'));
    final firstDay = find.byKey(const ValueKey('tm-day-1'));
    expect(sunday, findsOneWidget);
    expect(monday, findsOneWidget);
    final first = DateTime(DateTime.now().year, DateTime.now().month, 1);
    final sundayColumn = first.weekday % 7;
    final columnWidth = tester.getCenter(monday).dx - tester.getCenter(sunday).dx;
    final actualFirstDay = tester.getCenter(firstDay).dx;
    // Compare the first date's position with the Sunday column's weekday step.
    expect(actualFirstDay - tester.getCenter(sunday).dx,
        closeTo(sundayColumn * columnWidth, 2));
  });

  testWidgets('이번 주 빠른 범위도 일요일부터 계산한다', (tester) async {
    final api = _FakeApi(enabled: true);
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api.call))));
    await tester.pumpAndSettle();
    await tester.tap(find.text('이번 주'));
    await tester.pumpAndSettle();
    final range = api.calls.where((call) => call.$1 == 'range').last.$2;
    final now = DateTime.now();
    final sunday = DateTime(now.year, now.month, now.day)
        .subtract(Duration(days: now.weekday % 7));
    expect(range['start'], closeTo(sunday.millisecondsSinceEpoch / 1000, 1));
    expect(range['end'], closeTo(sunday.add(const Duration(days: 7)).millisecondsSinceEpoch / 1000, 1));
  });

  testWidgets('기간 프리셋과 직접 일수는 달력 범위 및 세 검색 API에 동기화된다', (tester) async {
    final api = _FakeApi(enabled: true);
    addTearDown(() => tester.binding.setSurfaceSize(null));
    await tester.binding.setSurfaceSize(const Size(1400, 1000));
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api.call))));
    await tester.pumpAndSettle();
    final dropdown = find.byKey(const ValueKey('tm-period-dropdown'));
    for (final entry in <(String, int)>[('7일',7),('30일',30),('90일',90),('6개월',183),('1년',365)]) {
      await tester.tap(dropdown); await tester.pumpAndSettle();
      await tester.tap(find.text(entry.$1).last); await tester.pumpAndSettle();
      final range = api.calls.where((c) => c.$1 == 'range').last.$2;
      final now = DateTime.now(); final today = DateTime(now.year,now.month,now.day);
      final expectedStart = entry.$1 == '6개월'
          ? DateTime(today.year,today.month-6,today.day)
          : entry.$1 == '1년' ? DateTime(today.year-1,today.month,today.day)
          : today.subtract(Duration(days:entry.$2-1));
      expect(range['start'],closeTo(expectedStart.millisecondsSinceEpoch/1000,1),reason:entry.$1);
      expect(range['end'],closeTo(today.add(const Duration(days:1)).millisecondsSinceEpoch/1000,1),reason:entry.$1);
    }
    await tester.tap(dropdown); await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const ValueKey('tm-custom-days')), '12');
    await tester.tap(find.byKey(const ValueKey('tm-custom-days-apply'))); await tester.pumpAndSettle();
    expect(find.descendant(of: dropdown, matching: find.text('12일')), findsOneWidget);
    final today = DateTime.now(); final midnight = DateTime(today.year,today.month,today.day);
    final customRange = api.calls.where((c) => c.$1 == 'range').last.$2;
    expect(customRange['start'],closeTo(midnight.subtract(const Duration(days:11)).millisecondsSinceEpoch/1000,1));
    expect(customRange['end'],closeTo(midnight.add(const Duration(days:1)).millisecondsSinceEpoch/1000,1));

    await tester.enterText(find.byKey(const ValueKey('tm-file-search')), '보고서');
    await tester.pump(const Duration(milliseconds:400)); await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('열 보기')); await tester.pumpAndSettle();
    expect(api.calls.where((c)=>c.$1=='file_search').last.$2['start'],customRange['start']);
    await tester.tap(find.text('본문검색')); await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const ValueKey('tm-file-search')), '회의');
    await tester.pump(const Duration(milliseconds:400)); await tester.pumpAndSettle();
    expect(api.calls.where((c)=>c.$1=='content_search').last.$2['start'],customRange['start']);
    await tester.tap(find.text('위계검색')); await tester.pumpAndSettle();
    expect(api.calls.where((c)=>c.$1=='related_search').last.$2['end'],customRange['end']);

    await tester.tap(dropdown); await tester.pumpAndSettle();
    await tester.tap(find.text('기간 없음 (전체)').last); await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const ValueKey('tm-file-search')), '전체');
    await tester.pump(const Duration(milliseconds:400)); await tester.pumpAndSettle();
    expect(api.calls.where((c)=>c.$1=='file_search').last.$2.containsKey('start'),isFalse);
    await tester.tap(find.text('본문검색')); await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const ValueKey('tm-file-search')), '전체');
    await tester.pump(const Duration(milliseconds:400)); await tester.pumpAndSettle();
    expect(api.calls.where((c)=>c.$1=='content_search').last.$2.containsKey('end'),isFalse);
    await tester.tap(find.text('위계검색')); await tester.pumpAndSettle();
    expect(api.calls.where((c)=>c.$1=='related_search').last.$2.containsKey('start'),isFalse);
  });

  testWidgets('카드 누르기와 폴더 열기가 각 명령을 호출한다', (tester) async {
    final api=_FakeApi(enabled:true);
    await tester.pumpWidget(MaterialApp(home:Scaffold(body:TimemachineScreen(api:api.call)))); await tester.pumpAndSettle();
    await tester.tap(find.text('보고서.pdf')); await tester.pumpAndSettle();
    expect(api.calls.any((call)=>call.$1=='open'&&call.$2['id']==42),true);
    await tester.tap(find.text('폴더 열기')); await tester.pumpAndSettle();
    expect(api.calls.any((call)=>call.$1=='reveal'&&call.$2['id']==42),true);
  });

  testWidgets('종류와 이름 필터 변경은 첫 페이지부터 조회한다', (tester) async {
    final api=_FakeApi(enabled:true);
    await tester.pumpWidget(MaterialApp(home:Scaffold(body:TimemachineScreen(api:api.call)))); await tester.pumpAndSettle();
    await tester.tap(find.text('PDF')); await tester.pumpAndSettle();
    expect(api.calls.where((call)=>call.$1=='range').last.$2['offset'],0);
    await tester.enterText(find.byKey(const ValueKey('tm-file-search')),'보고서'); await tester.pump(const Duration(milliseconds:400)); await tester.pumpAndSettle();
    final payload=api.calls.where((call)=>call.$1=='range').last.$2;
    expect(payload['offset'],0); expect(payload['query'],'보고서'); expect(payload['kinds'],['pdf']);
  });

  testWidgets('본문 모드에서 색인하고 본문 검색 결과를 표시한다', (tester) async {
    final api=_FakeApi(enabled:true, developerMode:true);
    await tester.binding.setSurfaceSize(const Size(1400, 1000));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    await tester.pumpWidget(MaterialApp(home:Scaffold(body:TimemachineScreen(api:api.call)))); await tester.pumpAndSettle();
    await tester.tap(find.text('본문검색')); await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const ValueKey('tm-file-search')),'회의'); await tester.pump(const Duration(milliseconds:400)); await tester.pumpAndSettle();
    expect(api.calls.any((c)=>c.$1=='content_search'&&c.$2['query']=='회의'),true);
    expect(find.text('본문포함.docx'),findsOneWidget);
    final snippet=tester.widget<RichText>(find.textContaining('회의 결과',findRichText:true));
    TextSpan? hit; snippet.text.visitChildren((s){ if(s is TextSpan&&s.text=='회의'){hit=s; return false;} return true; });
    expect(hit!.style!.backgroundColor,const Color(0xFFFFEB3B));
    await tester.tap(find.text('본문 색인').last); await tester.pumpAndSettle();
    expect(api.calls.any((c)=>c.$1=='content_index_start'),true);
    // 사용자 지시(2026-11-12): '추출 실패 N건'은 표시하지 않는다(글 없는 파일을 오류로 오해).
    expect(find.textContaining('추출 실패'),findsNothing);
  });

  testWidgets('본문 검색 결과를 Markdown으로 내보낸다', (tester) async {
    final api = _FakeApi(enabled: true, developerMode: true);
    await tester.binding.setSurfaceSize(const Size(1400, 900));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api.call))));
    await tester.pumpAndSettle();
    await tester.tap(find.text('본문검색'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    await tester.enterText(find.byKey(const ValueKey('tm-file-search')), '회의');
    await tester.pump(const Duration(milliseconds: 400));
    await tester.pumpAndSettle();

    await tester.tap(find.byKey(const ValueKey('tm-export-markdown')));
    await tester.pumpAndSettle();
    final export = api.calls.lastWhere((call) => call.$1 == 'content_export_markdown');
    expect(export.$2['query'], '회의');

  });

  testWidgets('썸네일이 오면 그림을 보이고 같은 항목은 다시 요청하지 않는다', (tester) async {
    final api=_FakeApi(enabled:true,thumbnail:{'ok':true,'data':_jpeg});
    await tester.pumpWidget(MaterialApp(home:Scaffold(body:TimemachineScreen(api:api.call)))); await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('tm-thumb-42')),findsOneWidget);
    expect(api.thumbnailCalls,1);
    await tester.tap(find.text('PDF')); await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('tm-thumb-42')),findsOneWidget);
    expect(api.thumbnailCalls,1);
  });

  testWidgets('썸네일이 없거나 실패하면 종류 아이콘을 유지한다', (tester) async {
    for (final answer in <Object?>[{'ok':true,'data':null},{'ok':false,'code':'TM_NOT_FOUND'},{'ok':true,'data':'깨진 값'},Exception('연결 끊김')]) {
      final api=_FakeApi(enabled:true,thumbnail:answer);
      await tester.pumpWidget(MaterialApp(home:Scaffold(body:TimemachineScreen(key:UniqueKey(),api:api.call)))); await tester.pumpAndSettle();
      expect(api.thumbnailCalls,1);
      expect(find.byKey(const ValueKey('tm-thumb-icon-42')),findsOneWidget);
      expect(find.byKey(const ValueKey('tm-thumb-42')),findsNothing);
    }
  });

  testWidgets('깨진 JPEG는 그리다 실패해도 아이콘으로 돌아온다', (tester) async {
    final api=_FakeApi(enabled:true,thumbnail:{'ok':true,'data':base64Encode([0xFF,0xD8,0xFF,0,1,2,3])});
    await tester.pumpWidget(MaterialApp(home:Scaffold(body:TimemachineScreen(api:api.call)))); await tester.pumpAndSettle();
    await tester.runAsync(()=>Future<void>.delayed(const Duration(milliseconds:200))); await tester.pump();
    expect(tester.takeException(),isNull);
    expect(find.byIcon(Icons.picture_as_pdf_outlined),findsOneWidget);
  });

  testWidgets('클라우드 전용 항목은 썸네일을 요청하지 않는다', (tester) async {
    final api=_FakeApi(enabled:true,cloud:true,thumbnail:{'ok':true,'data':_jpeg});
    await tester.pumpWidget(MaterialApp(home:Scaffold(body:TimemachineScreen(api:api.call)))); await tester.pumpAndSettle();
    expect(api.thumbnailCalls,0);
    expect(find.byKey(const ValueKey('tm-thumb-icon-42')),findsOneWidget);
  });

  testWidgets('보이는 항목만 요청하고 동시에 2개까지만 보낸다', (tester) async {
    final api=_FakeApi(enabled:true,itemCount:150,thumbnail:{'ok':true,'data':null},thumbnailDelay:const Duration(milliseconds:10));
    await tester.pumpWidget(MaterialApp(home:Scaffold(body:TimemachineScreen(api:api.call))));
    for(var i=0;i<40;i++) { await tester.pump(const Duration(milliseconds:10)); }
    await tester.pumpAndSettle();
    expect(api.thumbnailCalls,greaterThan(0));
    expect(api.thumbnailCalls,lessThan(60));
    expect(api.maxThumbnailInFlight,lessThanOrEqualTo(2));
  });

  testWidgets('앱을 열면 색인을 요청하고 감시 주체를 표시한다', (tester) async {
    final app=_FakeApi(enabled:true);
    await tester.pumpWidget(MaterialApp(home:Scaffold(body:TimemachineScreen(api:app.call)))); await tester.pumpAndSettle();
    expect(app.calls.where((call)=>call.$1=='scan').length,1);
    await tester.tap(find.byKey(const ValueKey('tm-more-menu')));
    await tester.pumpAndSettle();
    expect(find.text('실시간 감시: 앱을 열 때만'),findsOneWidget);
    await tester.tapAt(const Offset(5,5));
    await tester.pumpAndSettle();
    final agent=_FakeApi(enabled:true,scanBy:'agent');
    await tester.pumpWidget(MaterialApp(home:Scaffold(body:TimemachineScreen(key:UniqueKey(),api:agent.call)))); await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('tm-more-menu')));
    await tester.pumpAndSettle();
    expect(find.text('실시간 감시: K에이전트'),findsOneWidget);
  });

  testWidgets('앱 색인이 끝나면 목록을 새로 읽는다', (tester) async {
    final api=_FakeApi(enabled:true,scanRunning:true);
    await tester.pumpWidget(MaterialApp(home:Scaffold(body:TimemachineScreen(api:api.call)))); await tester.pumpAndSettle();
    final before=api.calls.where((call)=>call.$1=='range').length;
    await tester.pump(const Duration(seconds:1)); await tester.pumpAndSettle();
    expect(api.calls.where((call)=>call.$1=='range').length,greaterThan(before));
  });

  testWidgets('groups_only_when_hour_has_more_than_five_files', (tester) async {
    final now = DateTime.now();
    final baseTime = DateTime(now.year, now.month, now.day, 10, 30).millisecondsSinceEpoch ~/ 1000;
    // 5개: 개별 카드
    final items5 = [
      for (var i = 0; i < 5; i++)
        {'id': 100 + i, 'name': '파일$i.pdf', 'kind': 'pdf', 'size': 10, 'mtime': 1000.0, 'ctime': 1000.0, 'work_time': baseTime.toDouble(), 'flags': <String>[], 'cloud': false, 'folder': 'C:\\TM'}
    ];
    final api5 = _FakeApi(enabled: true, items: items5);
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api5.call))));
    await tester.pumpAndSettle();
    expect(find.text('파일0.pdf'), findsOneWidget);
    expect(find.text('파일4.pdf'), findsOneWidget);
    expect(find.textContaining('파일 5개'), findsNothing);

    // 6개: 그룹 카드 1개
    final items6 = [
      for (var i = 0; i < 6; i++)
        {'id': 200 + i, 'name': '육$i.pdf', 'kind': 'pdf', 'size': 10, 'mtime': 1000.0, 'ctime': 1000.0, 'work_time': baseTime.toDouble(), 'flags': <String>[], 'cloud': false, 'folder': 'C:\\TM'}
    ];
    final api6 = _FakeApi(enabled: true, items: items6);
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(key: const ValueKey(6), api: api6.call))));
    await tester.pumpAndSettle();
    expect(find.textContaining('파일 6개'), findsOneWidget);
    expect(find.text('육0.pdf'), findsNothing); // 접혀있음

    // 12개: 레이블 "파일 12개", 펼침 후 12개 파일 렌더, 다시 접힘 복원
    final items12 = [
      for (var i = 0; i < 12; i++)
        {'id': 300 + i, 'name': '열둘$i.pdf', 'kind': 'pdf', 'size': 10, 'mtime': 1000.0, 'ctime': 1000.0, 'work_time': baseTime.toDouble(), 'flags': <String>[], 'cloud': false, 'folder': 'C:\\TM'}
    ];
    final api12 = _FakeApi(enabled: true, items: items12);
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(key: const ValueKey(12), api: api12.call))));
    await tester.pumpAndSettle();
    final groupFinder = find.textContaining('파일 12개');
    expect(groupFinder, findsOneWidget);
    expect(find.text('열둘0.pdf'), findsNothing);

    // 펼치기
    await tester.tap(groupFinder);
    await tester.pumpAndSettle();
    expect(find.text('열둘0.pdf'), findsOneWidget);
    expect(find.text('열둘11.pdf'), findsOneWidget);

    // 접기 복원
    await tester.tap(groupFinder);
    await tester.pumpAndSettle();
    expect(find.text('열둘0.pdf'), findsNothing);
  });

  testWidgets('hour_groups_split_at_midnight_and_on_the_hour', (tester) async {
    final now = DateTime.now();
    // 09:59:59 파일 6개, 10:00:00 파일 6개
    final t0959 = DateTime(now.year, now.month, now.day, 9, 59, 59).millisecondsSinceEpoch ~/ 1000;
    final t1000 = DateTime(now.year, now.month, now.day, 10, 0, 0).millisecondsSinceEpoch ~/ 1000;
    // 23:30 파일 6개, 다음 날 00:30 파일 6개
    final t23 = DateTime(now.year, now.month, now.day, 23, 30).millisecondsSinceEpoch ~/ 1000;
    final t00 = DateTime(now.year, now.month, now.day + 1, 0, 30).millisecondsSinceEpoch ~/ 1000;

    final items = [
      for (var i = 0; i < 6; i++)
        {'id': 10 + i, 'name': '오전9시$i.pdf', 'kind': 'pdf', 'size': 1, 'mtime': 1.0, 'ctime': 1.0, 'work_time': t0959.toDouble(), 'flags': <String>[], 'cloud': false, 'folder': 'C:\\TM'},
      for (var i = 0; i < 6; i++)
        {'id': 20 + i, 'name': '오전10시$i.pdf', 'kind': 'pdf', 'size': 1, 'mtime': 1.0, 'ctime': 1.0, 'work_time': t1000.toDouble(), 'flags': <String>[], 'cloud': false, 'folder': 'C:\\TM'},
      for (var i = 0; i < 6; i++)
        {'id': 30 + i, 'name': '자정전$i.pdf', 'kind': 'pdf', 'size': 1, 'mtime': 1.0, 'ctime': 1.0, 'work_time': t23.toDouble(), 'flags': <String>[], 'cloud': false, 'folder': 'C:\\TM'},
      for (var i = 0; i < 6; i++)
        {'id': 40 + i, 'name': '자정후$i.pdf', 'kind': 'pdf', 'size': 1, 'mtime': 1.0, 'ctime': 1.0, 'work_time': t00.toDouble(), 'flags': <String>[], 'cloud': false, 'folder': 'C:\\TM'},
    ];
    final api = _FakeApi(enabled: true, items: items);
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api.call))));
    await tester.pumpAndSettle();

    // 09:00~10:00, 10:00~11:00 분리 확인
    expect(find.textContaining('09:00~10:00 파일 6개'), findsOneWidget);
    expect(find.textContaining('10:00~11:00 파일 6개'), findsOneWidget);
    // 23:00~24:00, 00:00~01:00 자정 분리 확인
    expect(find.textContaining('23:00~24:00 파일 6개'), findsOneWidget);
    expect(find.textContaining('00:00~01:00 파일 6개'), findsOneWidget);
  });

  testWidgets('group_boundary_at_page_edge_does_not_merge_unloaded_rows', (tester) async {
    final now = DateTime.now();
    final t10 = DateTime(now.year, now.month, now.day, 10, 30).millisecondsSinceEpoch ~/ 1000;
    // 200개 아이템 중 마지막 3개가 10시
    final firstPage = [
      for (var i = 0; i < 197; i++)
        {'id': 1 + i, 'name': '기타$i.pdf', 'kind': 'pdf', 'size': 1, 'mtime': 1.0, 'ctime': 1.0, 'work_time': (t10 + 3600 + 196 - i).toDouble(), 'flags': <String>[], 'cloud': false, 'folder': 'C:\\TM'},
      for (var i = 0; i < 3; i++)
        {'id': 198 + i, 'name': '끝파일$i.pdf', 'kind': 'pdf', 'size': 1, 'mtime': 1.0, 'ctime': 1.0, 'work_time': t10.toDouble(), 'flags': <String>[], 'cloud': false, 'folder': 'C:\\TM'},
    ];
    final api = _FakeApi(enabled: true, items: firstPage);
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api.call))));
    await tester.pumpAndSettle();

    // 페이지 내에서 3개뿐이므로 그룹 카드가 생성되지 않음
    expect(find.textContaining('파일 3개'), findsNothing);
    // 묶음으로 목록이 짧아져 스크롤이 안 되어도 다음 쪽으로 갈 수 있어야 한다.
    expect(find.text('더 불러오기'), findsOneWidget);
  });

  testWidgets('hour_density_requests_current_range_and_filters', (tester) async {
    final api = _FakeApi(enabled: true, hours: {10: 5, 14: 12});
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api.call))));
    await tester.pumpAndSettle();

    final densityCalls = api.calls.where((c) => c.$1 == 'hour_density').toList();
    expect(densityCalls.isNotEmpty, true);
    final payload = densityCalls.last.$2;
    expect(payload.containsKey('start'), true);
    expect(payload.containsKey('end'), true);
    expect(payload.containsKey('roots'), true);
    expect(payload.containsKey('kinds'), true);
    expect(payload.containsKey('query'), true);

    expect(find.bySemanticsLabel('10시, 5개'), findsOneWidget);
    expect(find.bySemanticsLabel('14시, 12개'), findsOneWidget);
  });

  testWidgets('hour_density_stale_response_is_ignored', (tester) async {
    final api = _FakeApi(enabled: true, hours: {10: 8});
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api.call))));
    await tester.pumpAndSettle();
    expect(find.bySemanticsLabel('10시, 8개'), findsOneWidget);

    // 필터 변경 -> 새 요청 발송
    await tester.tap(find.text('PDF'));
    await tester.pumpAndSettle();
    expect(api.calls.where((c) => c.$1 == 'hour_density').length, greaterThanOrEqualTo(2));
  });

  testWidgets('card_send_menu_calls_service_with_id_only', (tester) async {
    final api = _FakeApi(enabled: true);
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api.call))));
    await tester.pumpAndSettle();

    // 메뉴 열기
    await tester.tap(find.byKey(const ValueKey('tm-send-menu-42')));
    await tester.pumpAndSettle();

    // 파일명 일괄변경 목록에 추가
    await tester.tap(find.text('파일명 일괄변경 목록에 추가'));
    await tester.pumpAndSettle();

    final sendCalls = api.calls.where((c) => c.$1 == 'send_to_feature').toList();
    expect(sendCalls.isNotEmpty, true);
    final payload = sendCalls.last.$2;
    expect(payload['feature'], 'rename_batch');
    expect(payload['ids'], [42]);
    expect(payload.containsKey('path'), false);
    expect(payload.containsKey('folder'), false);

    // 스낵바 확인
    expect(find.text('목록에 추가했습니다.'), findsOneWidget);

    // open 및 reveal 버튼 독립성 확인
    await tester.tap(find.text('보고서.pdf'));
    await tester.pumpAndSettle();
    expect(api.calls.any((c) => c.$1 == 'open' && c.$2['id'] == 42), true);

    await tester.tap(find.text('폴더 열기'));
    await tester.pumpAndSettle();
    expect(api.calls.any((c) => c.$1 == 'reveal' && c.$2['id'] == 42), true);
  });


  testWidgets('연관 문서 메뉴에 점수·근거·기준일 없음 및 제외를 표시한다', (tester) async {
    final api = _FakeApi(enabled: true);
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api.call))));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('tm-send-menu-42')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('연관 문서 찾기'));
    await tester.pumpAndSettle();
    expect(api.calls.any((c) => c.$1 == 'related_search' && c.$2['path'] == 'C:\\Temp\\TM\\보고서.pdf'), isTrue);
    expect(find.textContaining('기준일 못 찾음'), findsNWidgets(2));
    expect(find.textContaining('점수 82'), findsOneWidget);
    expect(find.text('공통 단어: 사업'), findsOneWidget);
    await tester.tap(find.text('관련 없음'));
    await tester.pumpAndSettle();
    expect(api.calls.any((c) => c.$1 == 'related_exclude' && c.$2['related_path'] == 'C:\\Temp\\TM\\연관.docx'), isTrue);
    // 제외 후 대화상자를 닫지 않고 다시 조회한다.
    expect(api.calls.where((c) => c.$1 == 'related_search').length, 2);
  });

  Future<void> openRelated(WidgetTester tester, _FakeApi api) async {
    await tester.binding.setSurfaceSize(const Size(1200, 2000));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api.call))));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('tm-send-menu-42')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('연관 문서 찾기'));
    await tester.pumpAndSettle();
  }

  final richRelated = <String, Object?>{
    'ok': true,
    'reference_date': '2026-06-30', 'reference_date_found': true, 'reference_date_precision': 'day',
    'reference_date_basis': 'explicit', 'reference_date_evidence': '작성 기준일: 2026-06-30', 'reference_date_note': null,
    'items': [
      {'name': '없음.hwpx', 'folder': 'C:\\Temp\\TM\\하위', 'score': 90, 'reasons': [], 'related_reasons': ['같은 문서 유형: 업무추진실적'],
       'user_added': false, 'reference_date': null, 'reference_date_found': false, 'reference_date_note': '본문에서 기준일을 찾지 못함'},
      {'name': '1분기.hwpx', 'folder': 'C:\\Temp\\TM\\하위', 'score': 40,
       'reasons': [{'type': 'department', 'label': '같은 부서명', 'values': ['정보화과']}],
       'related_reasons': ['같은 부서명: 정보화과', '인접한 기간 패턴'], 'user_added': false,
       'reference_date': '2026-03-31', 'reference_date_found': true, 'reference_date_precision': 'quarter',
       'reference_date_basis': 'period', 'reference_date_evidence': '2026년 1분기'},
      {'name': '3분기.hwpx', 'folder': 'C:\\Temp\\TM\\하위', 'score': 10, 'reasons': [],
       'related_reasons': ['사용자가 연관 자료로 추가'], 'user_added': true,
       'reference_date': '2026-09-30', 'reference_date_found': true, 'reference_date_precision': 'day',
       'reference_date_basis': 'explicit', 'reference_date_evidence': '2026. 9. 30. 기준'},
    ],
    'series': {
      'key': '주요업무추진실적', 'label': '주요업무추진실적', 'period': {'kind': 'quarter', 'year': 2026, 'value': 2, 'label': '2026년 2분기'},
      'reference_date': '2026-06-30', 'reference_date_found': true, 'total': 3,
      'previous': [{'name': '1분기.hwpx', 'period_label': '2026년 1분기', 'reference_date': '2026-03-31', 'reference_date_found': true}],
      'next': [{'name': '3분기.hwpx', 'period_label': '2026년 3분기', 'reference_date': '2026-09-30', 'reference_date_found': true}],
      'same': [],
      'undated': [{'name': '4분기.hwpx', 'period_label': '2026년 4분기', 'reference_date': null, 'reference_date_found': false}],
    },
  };

  testWidgets('연관검색: 기준일·정밀도·근거와 못 찾음 표시, 기준일 순 정렬과 점수순 전환', (tester) async {
    final api = _FakeApi(enabled: true)..relatedResponse = richRelated;
    await openRelated(tester, api);
    expect(find.text('선택 문서 기준일 2026-06-30 (일 단위·본문 명시) · 근거 “작성 기준일: 2026-06-30”'), findsOneWidget);
    expect(find.text('기준일 2026-03-31 (분기 단위·기간 표기) · 근거 “2026년 1분기”'), findsOneWidget);
    expect(find.text('기준일 못 찾음 (본문에서 기준일을 찾지 못함)'), findsOneWidget);
    // 근거 칩
    expect(find.widgetWithText(Chip, '같은 부서명: 정보화과'), findsOneWidget);
    expect(find.widgetWithText(Chip, '인접한 기간 패턴'), findsOneWidget);
    expect(find.text('직접 추가'), findsOneWidget);

    double top(String name) => tester.getTopLeft(find.byKey(ValueKey('tm-related-item-$name'))).dy;
    // 기본: 기준일 최신순, 기준일 없는 문서는 맨 뒤
    expect(top('3분기.hwpx') < top('1분기.hwpx'), isTrue);
    expect(top('1분기.hwpx') < top('없음.hwpx'), isTrue);

    await tester.tap(find.byKey(const ValueKey('tm-related-sort')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('기준일 오래된순').last);
    await tester.pumpAndSettle();
    expect(top('1분기.hwpx') < top('3분기.hwpx'), isTrue);
    expect(top('3분기.hwpx') < top('없음.hwpx'), isTrue);

    await tester.tap(find.byKey(const ValueKey('tm-related-sort')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('점수순').last);
    await tester.pumpAndSettle();
    expect(top('없음.hwpx') < top('1분기.hwpx'), isTrue);
    expect(top('1분기.hwpx') < top('3분기.hwpx'), isTrue);

    // folder만 오는 실제 응답에서도 '관련 없음'이 경로를 만들어 보낸다.
    await tester.tap(find.byKey(const ValueKey('tm-related-exclude-1분기.hwpx')));
    await tester.pumpAndSettle();
    final excluded = api.calls.lastWhere((c) => c.$1 == 'related_exclude').$2;
    expect(excluded['selected_path'], 'C:\\Temp\\TM\\보고서.pdf');
    expect(excluded['related_path'], 'C:\\Temp\\TM\\하위\\1분기.hwpx');
  });

  testWidgets('연관검색: 정기 문서 계열 이전·다음·기준일 없음 묶음', (tester) async {
    final api = _FakeApi(enabled: true)..relatedResponse = richRelated;
    await openRelated(tester, api);
    expect(find.text('정기 문서 계열: 주요업무추진실적 (이 문서 2026년 2분기) · 3건'), findsOneWidget);
    expect(find.text('이전 기간 (1)'), findsOneWidget);
    expect(find.text('다음 기간 (1)'), findsOneWidget);
    expect(find.text('기준일 없음 (1)'), findsOneWidget);
    expect(find.byKey(const ValueKey('tm-related-series-same')), findsNothing);
    expect(find.text('2026년 1분기 · 1분기.hwpx · 2026-03-31'), findsOneWidget);
    expect(find.text('2026년 4분기 · 4분기.hwpx · 기준일 못 찾음'), findsOneWidget);
    expect(find.descendant(of: find.byKey(const ValueKey('tm-related-series-next')), matching: find.textContaining('3분기.hwpx')), findsOneWidget);
  });

  testWidgets('연관검색: 계열이 없으면 안내하고 연관 자료 추가는 목록 문서를 related_include로 보낸다', (tester) async {
    final api = _FakeApi(enabled: true, itemCount: 2);
    await openRelated(tester, api);
    expect(find.text('같은 계열(정기 문서) 자료를 찾지 못했습니다.'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('tm-related-include')));
    await tester.pumpAndSettle();
    // 선택 문서 자신은 고를 수 없다.
    expect(find.byKey(const ValueKey('tm-related-include-42')), findsNothing);
    await tester.tap(find.byKey(const ValueKey('tm-related-include-43')));
    await tester.pumpAndSettle();
    final included = api.calls.lastWhere((c) => c.$1 == 'related_include').$2;
    expect(included, {'selected_path': 'C:\\Temp\\TM\\보고서.pdf', 'related_path': 'C:\\Temp\\TM\\보고서1.pdf', 'included': true});
    expect(api.calls.where((c) => c.$1 == 'related_search').length, 2);
  });

  testWidgets('cache_clear_clears_service_and_memory_cache', (tester) async {
    final api = _FakeApi(enabled: true);
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api.call))));
    await tester.pumpAndSettle();

    final clearBtn = find.byKey(const ValueKey('tm-clear-thumb-cache'));
    expect(clearBtn, findsNothing);
    await tester.tap(find.byKey(const ValueKey('tm-more-menu')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('썸네일 캐시 지우기'));
    await tester.pumpAndSettle();

    expect(api.calls.any((c) => c.$1 == 'thumbnail_cache_clear'), true);
    expect(find.text('썸네일 캐시를 지웠습니다.'), findsOneWidget);
  });

  testWidgets('본문검색 경로 표시는 발췌문 위에 놓인다', (tester) async {
    final api = _FakeApi(enabled: true, contentSearchResults: [
      {'id': 53, 'file_name': '본문경로.txt', 'folder_path': r'C:\Docs', 'kind': 'txt', 'mtime': 1791000000.0, 'snippet': '위치 발췌문', 'breadcrumb': ['제1장'], 'breadcrumb_text': '제1장'},
    ]);
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api.call))));
    await tester.pumpAndSettle();
    await tester.tap(find.text('본문검색'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    await tester.enterText(find.byType(TextField), '본문경로');
    await tester.pump(const Duration(milliseconds: 400));
    await tester.pumpAndSettle();
    final path = find.text('제1장');
    expect(path, findsOneWidget);
    expect(tester.getTopLeft(path).dy, lessThan(tester.getTopLeft(find.text('위치 발췌문')).dy));
  });

  testWidgets('같은 절에서 여러 곳인 묶음만 최대 두 개 표시한다', (tester) async {
    final api = _FakeApi(enabled: true, contentSearchResults: [
      {
        'id': 54, 'file_name': '절묶음.txt', 'folder_path': r'C:\Docs',
        'kind': 'txt', 'mtime': 1791000000.0, 'snippet': '절 묶음 발췌',
        'sections': [
          {'parent_text': '제1절 목적', 'count': 4},
          {'parent_text': '제2절 적용', 'count': 2},
          {'parent_text': '제3절 제외', 'count': 8},
        ],
      },
      {
        'id': 55, 'file_name': '절없음.txt', 'folder_path': r'C:\Docs',
        'kind': 'txt', 'mtime': 1791000000.0, 'snippet': '묶음 없는 발췌',
        'sections': [],
      },
      {
        'id': 56, 'file_name': '한곳.txt', 'folder_path': r'C:\Docs',
        'kind': 'txt', 'mtime': 1791000000.0, 'snippet': '한 곳 발췌',
        'sections': [
          {'parent_text': '제4절 한 곳뿐', 'count': 1},
          {'parent_text': '', 'count': 3},
        ],
      },
    ]);
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api.call))));
    await tester.pumpAndSettle();
    await tester.tap(find.text('본문검색'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    // ISUI1: 1글자는 실시간 검색 기준(2글자) 미만이라 Enter로 찾는다.
    await tester.enterText(find.byType(TextField), '절');
    await tester.testTextInput.receiveAction(TextInputAction.done);
    await tester.pumpAndSettle();

    expect(find.text('「제1절 목적」에서 4곳'), findsOneWidget);
    expect(find.text('「제2절 적용」에서 2곳'), findsOneWidget);
    expect(find.text('「제3절 제외」에서 8곳'), findsNothing);
    expect(find.text('「제4절 한 곳뿐」에서 1곳'), findsNothing);
    expect(find.text('절 묶음 발췌'), findsOneWidget);
    expect(find.text('묶음 없는 발췌'), findsOneWidget);
    expect(find.text('한 곳 발췌'), findsOneWidget);
  });

  testWidgets('위계 경로를 발췌문 위에 표시하고 경로가 비면 표시하지 않는다', (tester) async {
    final api = _FakeApi(enabled: true, contentSearchResults: [
      {
        'id': 51,
        'file_name': '경로있음.hwpx',
        'folder_path': 'C:\\문서',
        'kind': 'hwpx',
        'mtime': 1791000000.0,
        'snippet': '첫 번째 발췌문',
        'breadcrumb': ['제2장 총칙', '제3절 적용', '제1항 범위'],
        'breadcrumb_text': '제2장 총칙 > 제3절 적용 > 제1항 범위',
        'context_hits': ['총칙'],
        'hierarchy': '제2장 총칙',
      },
      {
        'id': 52,
        'file_name': '경로없음.hwpx',
        'folder_path': 'C:\\문서',
        'kind': 'hwpx',
        'mtime': 1791000000.0,
        'snippet': '두 번째 발췌문',
        'breadcrumb': [],
        'breadcrumb_text': '',
        'context_hits': [],
      },
    ]);
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api.call))));
    await tester.pumpAndSettle();
    await tester.tap(find.text('본문검색'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    await tester.enterText(find.byType(TextField), '범위');
    await tester.pump(const Duration(milliseconds: 400));
    await tester.pumpAndSettle();

    final pathFinder = find.text('제2장 총칙 > 제3절 적용 > 제1항 범위');
    expect(pathFinder, findsOneWidget);
    expect(find.text('제2장 총칙'), findsWidgets); // 기존 가장 높은 위계 표시 유지
    final pathY = tester.getTopLeft(pathFinder).dy;
    final excerptY = tester.getTopLeft(find.text('첫 번째 발췌문')).dy;
    expect(pathY, lessThan(excerptY));
    expect(find.text('경로없음.hwpx'), findsOneWidget);
    expect(find.text('두 번째 발췌문'), findsOneWidget);
  });

  testWidgets('본문 검색 신형 응답의 폴더, 전체 경로, 횟수, 위치, 위계를 표시한다', (tester) async {
    final api = _FakeApi(enabled: true, contentSearchResults: [
      {'id':42,'file_name':'예산안.hwpx','folder_name':'기획팀','folder_path':'C:\\문서\\기획팀','path':'C:\\문서\\기획팀\\예산안.hwpx','kind':'hwpx','size':10240,'mtime':1791000000.0,'ctime':1789000000.0,'snippet':'2026년 예산 집행 보고','match_counts':{'예산':12,'집행':5},'total_matches':17,'page':3,'hierarchy':'제2장 예산','hierarchy_rank':1,'bm25':0.82}
    ]);
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api.call))));
    await tester.pumpAndSettle();
    await tester.tap(find.text('본문검색'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    await tester.enterText(find.byType(TextField), '예산 집행');
    await tester.pump(const Duration(milliseconds: 400));
    await tester.pumpAndSettle();
    expect(find.text('예산안.hwpx'), findsOneWidget);
    expect(find.textContaining('기획팀'), findsWidgets);
    expect(find.textContaining('예산 12'), findsOneWidget);
    expect(find.textContaining('합계 17'), findsOneWidget);
    expect(find.text('3p'), findsOneWidget);
    expect(find.textContaining('제2장 예산'), findsOneWidget);
  });
  testWidgets('본문 검색 구형 응답 name path snippet을 계속 표시한다', (tester) async {
    final api = _FakeApi(
      enabled: true,
      contentSearchResults: [
        {
          'name': '구형문서.txt',
          'path': 'C:\\레거시폴더\\구형문서.txt',
          'snippet': '구형 응답 스니펫 테스트 내용',
        }
      ],
    );
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api.call))));
    await tester.pumpAndSettle();
    await tester.tap(find.text('본문검색'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    await tester.enterText(find.byType(TextField), '테스트');
    await tester.pump(const Duration(milliseconds: 400));
    await tester.pumpAndSettle();

    expect(find.text('구형문서.txt'), findsOneWidget);
    expect(find.textContaining('레거시폴더'), findsWidgets);
    expect(find.textContaining('구형 응답 스니펫 테스트 내용'), findsOneWidget);
  });

  testWidgets('본문 검색은 기본 정렬을 관련도순로 매번 초기화한다', (tester) async {
    final api = _FakeApi(
      enabled: true,
      contentSearchResults: [
        {
          'id': 1,
          'file_name': '문서1.hwpx',
          'snippet': '내용 1',
          'match_counts': {'내용': 1},
          'total_matches': 1,
          'hierarchy_rank': 1,
        }
      ],
    );
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api.call))));
    await tester.pumpAndSettle();
    await tester.tap(find.text('본문검색'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));

    expect(find.text('관련도순'), findsWidgets);

    // 다른 정렬 선택
    await tester.tap(find.byKey(const ValueKey('tm-content-sort-dropdown')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('수정일순').last);
    await tester.pumpAndSettle();
    expect(find.text('수정일순'), findsWidgets);

    // 새 검색 시작 -> 기본 정렬 '관련도순'로 매번 초기화
    await tester.enterText(find.byType(TextField), '새검색');
    await tester.pump(const Duration(milliseconds: 400));
    await tester.pumpAndSettle();
    expect(find.text('관련도순'), findsWidgets);

    // 모드 전환 시에는 기본 정렬 '관련도순'로 복구
    await tester.tap(find.text('파일명'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('본문검색'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.text('관련도순'), findsWidgets);
  });

  testWidgets('본문 관련도순는 검색 점수가 높은 문서를 먼저 둔다', (tester) async {
    final api = _FakeApi(
      enabled: true,
      contentSearchResults: [
        {
          'id': 1,
          'file_name': '오래된문서.hwpx',
          'snippet': '내용',
          'match_counts': {'단어': 5},
          'total_matches': 5,
          'hierarchy': '1장',
          'hierarchy_rank': 1,
          'mtime': 1000.0,
          'ctime': 1000.0,
          'bm25': 0.9,
        },
        {
          'id': 2,
          'file_name': '최신문서.hwpx',
          'snippet': '내용',
          'match_counts': {'단어': 5},
          'total_matches': 5,
          'hierarchy': '1장',
          'hierarchy_rank': 1,
          'mtime': 2000.0,
          'ctime': 2000.0,
          'bm25': 0.1,
        },
        {
          'id': 3,
          'file_name': '낮은위계문서.hwpx',
          'snippet': '내용',
          'match_counts': {'단어': 50},
          'total_matches': 50,
          'hierarchy': '2장',
          'hierarchy_rank': 2,
          'mtime': 3000.0,
          'ctime': 3000.0,
          'bm25': 1.0,
        },
      ],
    );
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api.call))));
    await tester.pumpAndSettle();
    await tester.tap(find.text('본문검색'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    await tester.enterText(find.byType(TextField), '단어');
    await tester.pump(const Duration(milliseconds: 400));
    await tester.pumpAndSettle();

    final yOld = tester.getTopLeft(find.text('오래된문서.hwpx')).dy;
    final yRecent = tester.getTopLeft(find.text('최신문서.hwpx')).dy;
    final yLower = tester.getTopLeft(find.text('낮은위계문서.hwpx')).dy;

    expect(yOld < yRecent, isTrue);
    expect(yRecent < yLower, isTrue);
  });

  testWidgets('개발자 모드의 본문 언급 횟수 정렬은 총 언급 많은 순이다', (tester) async {
    final api = _FakeApi(
      enabled: true,
      developerMode: true,
      contentSearchResults: [
        {
          'id': 1,
          'file_name': '언급적음.hwpx',
          'snippet': '내용',
          'match_counts': {'단어': 3},
          'total_matches': 3,
          'hierarchy_rank': 1,
        },
        {
          'id': 2,
          'file_name': '언급많음.hwpx',
          'snippet': '내용',
          'match_counts': {'단어': 30},
          'total_matches': 30,
          'hierarchy_rank': 2,
        },
      ],
    );
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api.call))));
    await tester.pumpAndSettle();
    await tester.tap(find.text('본문검색'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    await tester.enterText(find.byType(TextField), '단어');
    await tester.pump(const Duration(milliseconds: 400));
    await tester.pumpAndSettle();

    await tester.tap(find.byKey(const ValueKey('tm-content-sort-dropdown')).last);
    await tester.pumpAndSettle();
    await tester.tap(find.text('언급 횟수 많은 순').last);
    await tester.pumpAndSettle();

    final yMany = tester.getTopLeft(find.text('언급많음.hwpx')).dy;
    final yFew = tester.getTopLeft(find.text('언급적음.hwpx')).dy;
    expect(yMany < yFew, isTrue);
  });

  testWidgets('검색 연산자 도움말은 본문 모드에서 표시되고 파일명 모드에서는 숨긴다', (tester) async {
    final api = _FakeApi(enabled: true);
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api.call))));
    await tester.pumpAndSettle();

    expect(find.byTooltip('검색 연산자 도움말'), findsNothing);

    await tester.tap(find.text('본문검색'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    final helpBtn = find.byTooltip('검색 연산자 도움말');
    expect(helpBtn, findsOneWidget);

    await tester.ensureVisible(helpBtn);
    await tester.tap(helpBtn);
    await tester.pumpAndSettle();

    expect(find.textContaining('"구문"'), findsOneWidget);
    expect(find.textContaining('-낱말'), findsOneWidget);
    expect(find.textContaining('ext:'), findsOneWidget);
    expect(find.textContaining('path:'), findsOneWidget);
    expect(find.textContaining('after:'), findsOneWidget);
    expect(find.textContaining('before:'), findsOneWidget);
    expect(find.textContaining('~N'), findsOneWidget);
    expect(find.textContaining('AND'), findsOneWidget);

    await tester.tap(find.byTooltip('닫기'));
    await tester.pumpAndSettle();
    expect(find.textContaining('"구문"'), findsNothing);
  });

  testWidgets('본문 결과 클릭은 일치 위치 미리보기, 더블클릭은 문서 열기를 호출한다', (tester) async {
    final api = _FakeApi(
      enabled: true,
      contentSearchResults: [
        {
          'id': 42,
          'file_name': '보고서.hwpx',
          'path': 'C:\\TM\\보고서.hwpx',
          'snippet': '본문 스니펫',
          'match_counts': {'키워드': 2},
          'total_matches': 2,
          'page': 5,
        }
      ],
      previewHandler: (_) async => {'ok': true, 'snippet': '키워드 본문 키워드'},
    );
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api.call))));
    await tester.pumpAndSettle();
    await tester.tap(find.text('본문검색'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    await tester.enterText(find.byType(TextField), '키워드');
    await tester.pump(const Duration(milliseconds: 400));
    await tester.pumpAndSettle();

    // 단일 클릭 -> preview 호출
    await tester.tap(find.text('보고서.hwpx').first);
    await tester.pump(const Duration(milliseconds: 350));
    await tester.pumpAndSettle();
    expect(api.calls.any((c) => c.$1 == 'preview' && c.$2['id'] == 42 && c.$2['page'] == 5), isTrue);
    expect(find.text('일치 위치 본문 미리보기'), findsOneWidget);

    await tester.enterText(find.byKey(const ValueKey('tm-preview-find')), '키워드');
    await tester.pumpAndSettle();
    expect(find.text('1 / 2'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('tm-preview-find-next')));
    await tester.pumpAndSettle();
    expect(find.text('2 / 2'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('tm-preview-find-previous')));
    await tester.pumpAndSettle();
    expect(find.text('1 / 2'), findsOneWidget);

    // 더블클릭 -> open 호출
    await tester.tap(find.text('보고서.hwpx').first);
    await tester.pump(const Duration(milliseconds: 50));
    await tester.tap(find.text('보고서.hwpx').first);
    await tester.pumpAndSettle();
    expect(api.calls.any((c) => c.$1 == 'open' && c.$2['id'] == 42), isTrue);
  });

  testWidgets('오래된 미리보기 응답은 새 선택을 덮지 않는다', (tester) async {
    final completer1 = Completer<Map<String, Object?>>();
    final completer2 = Completer<Map<String, Object?>>();

    final api = _FakeApi(
      enabled: true,
      contentSearchResults: [
        {
          'id': 101,
          'file_name': '첫번째.hwpx',
          'snippet': '첫번째 요약',
          'total_matches': 1,
        },
        {
          'id': 102,
          'file_name': '두번째.hwpx',
          'snippet': '두번째 요약',
          'total_matches': 1,
        },
      ],
      previewHandler: (payload) {
        if (payload['id'] == 101) return completer1.future;
        return completer2.future;
      },
    );

    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api.call))));
    await tester.pumpAndSettle();
    await tester.tap(find.text('본문검색'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    await tester.enterText(find.byType(TextField), '단어');
    await tester.pump(const Duration(milliseconds: 400));
    await tester.pumpAndSettle();

    // 첫 번째 문서 클릭 (느린 응답)
    await tester.tap(find.text('첫번째.hwpx'));
    await tester.pump(const Duration(milliseconds: 350));
    await tester.pump();

    // 두 번째 문서 클릭 (빠른 응답)
    await tester.tap(find.text('두번째.hwpx'));
    await tester.pump(const Duration(milliseconds: 350));
    await tester.pump();

    // 두 번째 응답 완료
    completer2.complete({'ok': true, 'snippet': '두번째의 최신 미리보기 내용'});
    await tester.pumpAndSettle();
    expect(find.textContaining('두번째의 최신 미리보기 내용'), findsOneWidget);

    // 첫 번째 오래된 응답 도착 -> 덮어쓰지 않아야 함
    completer1.complete({'ok': true, 'snippet': '오래된 첫번째 응답 내용'});
    await tester.pumpAndSettle();
    expect(find.textContaining('두번째의 최신 미리보기 내용'), findsOneWidget);
    expect(find.textContaining('오래된 첫번째 응답 내용'), findsNothing);
  });

  testWidgets('파일명 결과 열 정렬과 너비 조절을 지원한다', (tester) async {
    final api = _FakeApi(
      enabled: true,
      items: [
        {
          'id': 1,
          'name': '가가가.pdf',
          'kind': 'pdf',
          'size': 2048,
          'mtime': 1000.0,
          'ctime': 1000.0,
          'work_time': 1000.0,
          'flags': [],
          'cloud': false,
          'folder': 'C:\\TM',
        },
        {
          'id': 2,
          'name': '나나나.pdf',
          'kind': 'pdf',
          'size': 1024,
          'mtime': 2000.0,
          'ctime': 2000.0,
          'work_time': 2000.0,
          'flags': [],
          'cloud': false,
          'folder': 'C:\\TM',
        },
      ],
    );
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api.call))));
    await tester.pumpAndSettle();

    final tableBtn = find.byTooltip('열 보기');
    await tester.ensureVisible(tableBtn);
    await tester.tap(tableBtn);
    await tester.pumpAndSettle();

    expect(find.byKey(const ValueKey('tm-col-header-name')), findsOneWidget);
    expect(find.byKey(const ValueKey('tm-col-header-folder')), findsOneWidget);
    expect(find.byKey(const ValueKey('tm-col-header-size')), findsOneWidget);
    expect(find.byKey(const ValueKey('tm-col-header-mtime')), findsOneWidget);
    expect(find.byKey(const ValueKey('tm-col-header-kind')), findsOneWidget);

    await tester.tap(find.byKey(const ValueKey('tm-col-header-name')));
    await tester.pumpAndSettle();
    final yNa = tester.getTopLeft(find.text('나나나.pdf')).dy;
    final yGa = tester.getTopLeft(find.text('가가가.pdf')).dy;
    expect(yNa < yGa, isTrue);

    final resizer = find.byKey(const ValueKey('tm-col-resizer-name'));
    final beforeWidth = tester.getSize(find.byKey(const ValueKey('tm-col-header-name'))).width;
    await tester.drag(resizer, const Offset(60, 0));
    await tester.pumpAndSettle();
    final afterWidth = tester.getSize(find.byKey(const ValueKey('tm-col-header-name'))).width;
    expect(afterWidth, greaterThan(beforeWidth));
  });

  testWidgets('기존 타임라인 카드 클릭은 여전히 열기 명령을 보낸다', (tester) async {
    final api = _FakeApi(enabled: true);
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api.call))));
    await tester.pumpAndSettle();
    await tester.tap(find.text('보고서.pdf'));
    await tester.pumpAndSettle();
    expect(api.calls.any((call) => call.$1 == 'open' && call.$2['id'] == 42), isTrue);
  });

  testWidgets('열 보기에서 검색어가 비어 있으면 타임라인 기간의 항목을 표로 표시한다', (tester) async {
    final api = _FakeApi(enabled: true);
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api.call))));
    await tester.pumpAndSettle();

    await tester.tap(find.byTooltip('열 보기'));
    await tester.pumpAndSettle();

    expect(find.byKey(const ValueKey('tm-col-header-name')), findsOneWidget);
    expect(find.text('보고서.pdf'), findsOneWidget);
    expect(api.calls.any((call) => call.$1 == 'file_search'), isFalse);
  });

  for (final (state, hasResult, notice) in [
    ('unavailable', false, '파일 이름 색인을 조회하지 못했습니다'),
    ('partial', false, '파일 이름 색인을 일부만 조회했습니다'),
    ('unavailable', true, null),
    ('ok', false, null),
    ('skipped', false, null),
    (null, false, null),
  ]) {
    testWidgets('이름 찾기 안내: names_index=$state, 결과 ${hasResult ? '있음' : '0건'}', (tester) async {
      final api = _FakeApi(enabled: true, namesIndex: state, fileSearchResults: [
        if (hasResult)
          {'id': 100, 'name': '검색결과파일.pdf', 'kind': 'pdf', 'size': 1, 'mtime': 1.0, 'ctime': 1.0,
           'work_time': 1.0, 'flags': [], 'cloud': false, 'folder': 'C:\\Results'},
      ]);
      await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api.call))));
      await tester.pumpAndSettle();
      await tester.enterText(find.byKey(const ValueKey('tm-file-search')), '검색결과');
      await tester.pump(const Duration(milliseconds: 350));
      await tester.pumpAndSettle();
      final table = find.byTooltip('열 보기');
      await tester.ensureVisible(table);
      await tester.tap(table);
      await tester.pumpAndSettle();
      expect(api.calls.any((call) => call.$1 == 'file_search'), isTrue);

      final shown = find.byKey(const ValueKey('tm-names-index-notice'));
      if (notice == null) {
        expect(shown, findsNothing);
      } else {
        expect(shown, findsOneWidget);
        expect(find.textContaining(notice), findsOneWidget);
        // 검색어를 지우면 안내도 사라진다.
        await tester.enterText(find.byKey(const ValueKey('tm-file-search')), '');
        await tester.pump(const Duration(milliseconds: 350));
        await tester.pumpAndSettle();
        expect(shown, findsNothing);
      }
    });
  }

  testWidgets('파일명 모드 열 보기는 file_search 결과를 공급받고 구형 서비스는 시간순 화면으로 폴백한다', (tester) async {
    // 1. 신형 서비스: file_search 성공
    final apiNew = _FakeApi(
      enabled: true,
      fileSearchResults: [
        {
          'id': 100,
          'name': '검색결과파일.pdf',
          'kind': 'pdf',
          'size': 4096,
          'mtime': 1234.0,
          'ctime': 1234.0,
          'work_time': 1234.0,
          'flags': [],
          'cloud': false,
          'folder': 'C:\\Results',
        }
      ],
    );
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: apiNew.call))));
    await tester.pumpAndSettle();

    await tester.enterText(find.byKey(const ValueKey('tm-file-search')), '검색결과');
    await tester.pump(const Duration(milliseconds: 350));
    await tester.pumpAndSettle();

    // 열 보기 누르기
    final tableBtn = find.byTooltip('열 보기');
    await tester.ensureVisible(tableBtn);
    await tester.tap(tableBtn);
    await tester.pumpAndSettle();

    // file_search 호출 및 표에 검색결과 표시 확인
    expect(apiNew.calls.any((c) => c.$1 == 'file_search'), isTrue);
    expect(find.text('검색결과파일.pdf'), findsOneWidget);

    // 2. 구형 서비스: file_search 미지원 시 시간순 화면으로 폴백
    final apiOld = _FakeApi(
      enabled: true,
      fileSearchSupported: false,
    );
    await tester.pumpWidget(MaterialApp(
      home: Scaffold(
        body: TimemachineScreen(
          key: const ValueKey('old-api-screen'),
          api: apiOld.call,
        ),
      ),
    ));
    await tester.pumpAndSettle();

    final tableBtnOld = find.byTooltip('열 보기');
    await tester.ensureVisible(tableBtnOld);
    await tester.tap(tableBtnOld);
    await tester.pumpAndSettle();

    // file_search 미지원 감지 후 열 보기 버튼이 숨겨지고 시간순 타임라인 화면 유지/폴백 확인
    expect(find.byTooltip('열 보기'), findsNothing);
    expect(find.text('보고서.pdf'), findsOneWidget);
  });

  testWidgets('항목 번호가 없는 이름 검색 결과는 경로로 열고 폴더는 미리보기를 부르지 않는다', (tester) async {
    final api = _FakeApi(
      enabled: true,
      fileSearchResults: [
        {'name': '묶음', 'kind': 'folder', 'folder': 'C:\\Results', 'path': 'C:\\Results\\묶음', 'is_dir': true, 'size': null, 'mtime': 1234.0},
        {'name': '문서.pdf', 'kind': 'pdf', 'folder': 'C:\\Results', 'path': 'C:\\Results\\문서.pdf', 'size': 4096, 'mtime': 1234.0},
      ],
    );
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api.call))));
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const ValueKey('tm-file-search')), '검색');
    await tester.pump(const Duration(milliseconds: 350));
    await tester.pumpAndSettle();
    final tableBtn = find.byTooltip('열 보기');
    await tester.ensureVisible(tableBtn);
    await tester.tap(tableBtn);
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);

    for (final name in ['묶음', '문서.pdf']) {
      final row = find.text(name);
      await tester.ensureVisible(row);
      await tester.tap(row);
      await tester.pump(const Duration(milliseconds: 50));
      await tester.tap(row);
      await tester.pumpAndSettle();
    }
    final opened = api.calls.where((c) => c.$1 == 'open').map((c) => c.$2).toList();
    expect(opened, [
      {'path': 'C:\\Results\\묶음'},
      {'path': 'C:\\Results\\문서.pdf'},
    ]);

    final before = api.calls.where((c) => c.$1 == 'preview').length;
    await tester.tap(find.text('묶음').first);
    await tester.pump(const Duration(milliseconds: 400));
    await tester.pumpAndSettle();
    expect(api.calls.where((c) => c.$1 == 'preview').length, before);
  });

  testWidgets('본문 검색 응답에 손상된 항목이 섞여 있어도 정상 항목을 파싱하여 표시한다', (tester) async {
    final api = _FakeApi(
      enabled: true,
      contentSearchResults: [
        {
          'id': '손상된ID_문자열',
          'file_name': '손상문서.hwpx',
          'size': '잘못된크기',
          'mtime': '잘못된날짜',
          'match_counts': {'키': '문자열횟수'},
          'total_matches': '문자열합계',
        },
        {
          'id': 42,
          'file_name': '정상문서.hwpx',
          'folder_name': '정상폴더',
          'folder_path': 'C:\\Normal\\정상폴더',
          'path': 'C:\\Normal\\정상폴더\\정상문서.hwpx',
          'snippet': '정상 스니펫 내용',
          'match_counts': {'정상': 3},
          'total_matches': 3,
          'page': 2,
        },
      ],
    );
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api.call))));
    await tester.pumpAndSettle();
    await tester.tap(find.text('본문검색'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    await tester.enterText(find.byType(TextField), '정상');
    await tester.pump(const Duration(milliseconds: 400));
    await tester.pumpAndSettle();

    expect(find.text('정상문서.hwpx'), findsOneWidget);
    expect(find.textContaining('정상폴더'), findsWidgets);
    expect(find.textContaining('정상 3'), findsOneWidget);
    expect(find.text('2p'), findsOneWidget);
  });
}

// 1×1 JPEG
const _jpeg='/9j/4AAQSkZJRgABAQEASABIAAD/2wBDAP//////////////////////////////////////////////////////////////////////////////////////wgALCAABAAEBAREA/8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQABPxA=';

void _labelsTest() {
  testWidgets('ISUI1: 검색어는 파일명·본문검색·위계검색이 공유하고 탭을 바꾸면 그 검색어로 바로 찾는다', (tester) async {
    final api = _FakeApi(enabled: true);
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api.call))));
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const ValueKey('tm-file-search')), '보고');
    await tester.pump(const Duration(milliseconds: 200));
    await tester.pumpAndSettle();
    expect(api.calls.where((c) => c.$1 == 'range').last.$2['query'], '보고');

    await tester.tap(find.text('본문검색'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(tester.widget<TextField>(find.byKey(const ValueKey('tm-file-search'))).controller!.text, '보고');
    expect(api.calls.where((c) => c.$1 == 'content_search').single.$2['query'], '보고');
    expect(find.text('본문포함.docx'), findsOneWidget);

    await tester.tap(find.text('위계검색'));
    await tester.pumpAndSettle();
    expect(api.calls.where((c) => c.$1 == 'related_search').single.$2['query'], '보고');

    await tester.tap(find.text('파일명'));
    await tester.pumpAndSettle();
    expect(tester.widget<TextField>(find.byKey(const ValueKey('tm-file-search'))).controller!.text, '보고');
    expect(api.calls.where((c) => c.$1 == 'range').last.$2['query'], '보고');
  });

  testWidgets('ISUI1: 1글자는 실시간으로 찾지 않고 Enter는 바로 찾는다', (tester) async {
    final api = _FakeApi(enabled: true);
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: api.call))));
    await tester.pumpAndSettle();
    await tester.tap(find.text('본문검색'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    await tester.enterText(find.byKey(const ValueKey('tm-file-search')), '회');
    await tester.pump(const Duration(milliseconds: 400));
    await tester.pumpAndSettle();
    expect(api.calls.any((c) => c.$1 == 'content_search'), isFalse);
    expect(find.textContaining('2글자 이상'), findsOneWidget);

    await tester.testTextInput.receiveAction(TextInputAction.done);
    await tester.pumpAndSettle();
    expect(api.calls.where((c) => c.$1 == 'content_search').single.$2['query'], '회');

    // 2글자가 되면 Enter 없이 짧은 지연(150ms) 뒤 찾는다.
    await tester.enterText(find.byKey(const ValueKey('tm-file-search')), '회의');
    await tester.pump(const Duration(milliseconds: 100));
    expect(api.calls.where((c) => c.$1 == 'content_search').length, 1);
    await tester.pump(const Duration(milliseconds: 60));
    await tester.pumpAndSettle();
    expect(api.calls.where((c) => c.$1 == 'content_search').last.$2['query'], '회의');
  });

  testWidgets('종류 필터는 확장자 이름으로 보인다', (tester) async {
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: TimemachineScreen(api: _FakeApi(enabled: true).call))));
    await tester.pumpAndSettle();
    for (final label in ['hwpx', 'docx', 'xlsx', 'ppt', 'PDF', '이미지']) {
      expect(find.widgetWithText(FilterChip, label), findsOneWidget);
    }
    expect(find.widgetWithText(FilterChip, '한/글'), findsNothing);
  });
}

class _FakeApi {
  _FakeApi({
    this.enabled = false,
    this.thumbnail = const {'ok': true, 'data': null},
    this.cloud = false,
    this.itemCount = 1,
    this.items,
    this.thumbnailDelay = Duration.zero,
    this.scanBy = 'app',
    this.scanRunning = false,
    this.hours,
    this.contentSearchResults,
    this.previewHandler,
    this.fileSearchResults,
    this.fileSearchSupported = true,
    this.namesIndex,
    this.developerMode = true,
  });

  final bool enabled, cloud, scanRunning;
  bool developerMode;
  Map<String, Object?>? contentStatus;
  final Object? thumbnail;
  Map<String, Object?>? relatedResponse;
  final int itemCount;
  final List<Map<String, Object?>>? items;
  final Duration thumbnailDelay;
  final String scanBy;
  final Map<int, int>? hours;
  final List<Map<String, Object?>>? contentSearchResults;
  final List<Map<String, Object?>>? fileSearchResults;
  final bool fileSearchSupported;
  final String? namesIndex;
  final Future<Map<String, Object?>> Function(Map<String, Object?> payload)? previewHandler;
  int thumbnailCalls = 0, _inFlight = 0, maxThumbnailInFlight = 0;
  final List<(String, Map<String, Object?>)> calls = [];

  Future<Object?> call(String method, List<Object?> args) async {
    if (method == 'get_settings') return {'api_version':1,'ok':true,'data':{'values':{'developer_mode':developerMode}}, 'developer_mode':developerMode};
    if (method != 'timemachine') return {'ok': true};
    final action = args[0] as String;
    final payload = Map<String, Object?>.from(args.length > 1 ? args[1] as Map : {});
    calls.add((action, payload));
    switch (action) {
      case 'status':
        return {
          'ok': true,
          'enabled': enabled,
          'stats': {'files': 1},
          'agent_running': scanBy == 'agent',
          'watch': scanBy,
          'scan': {'running': false}
        };
      case 'scan':
        return scanBy == 'agent' ? {'ok': true, 'by': 'agent'} : {'ok': true, 'by': 'app', if (scanRunning) 'running': true};
      case 'content_index_start':
        return {'ok':true,'running':false,'seen':5,'indexed':3,'errors':2};
      case 'content_index_status':
        return contentStatus ?? {'ok':true,'running':false,'seen':5,'indexed':3,'errors':2};
      case 'content_index_cancel':
        return {'ok':true,'running':false,'seen':5,'indexed':3,'errors':2};
      case 'file_search':
        if (!fileSearchSupported) {
          return {'ok': false, 'code': 'UNKNOWN_ACTION', 'message': '알 수 없는 명령입니다.'};
        }
        return {
          'ok': true,
          'names_index': ?namesIndex,
          'items': fileSearchResults ?? items ?? [
            {
              'id': 1,
              'name': '가가가.pdf',
              'kind': 'pdf',
              'size': 2048,
              'mtime': 1000.0,
              'ctime': 1000.0,
              'work_time': 1000.0,
              'flags': [],
              'cloud': false,
              'folder': 'C:\\TM',
            },
            {
              'id': 2,
              'name': '나나나.pdf',
              'kind': 'pdf',
              'size': 1024,
              'mtime': 2000.0,
              'ctime': 2000.0,
              'work_time': 2000.0,
              'flags': [],
              'cloud': false,
              'folder': 'C:\\TM',
            },
          ],
        };
      case 'content_search':
        return {
          'ok': true,
          'items': contentSearchResults ?? [
            {'name': '본문포함.docx', 'path': 'C:\\Temp\\TM\\본문포함.docx', 'snippet': '회의 결과'}
          ],
        };
      case 'preview':
        if (previewHandler != null) {
          return await previewHandler!(payload);
        }
        return {
          'ok': true,
          'snippet': '미리보기 본문 내용',
          'page': payload['page'],
          'sheet': payload['sheet'],
          'row': payload['row'],
        };
      case 'related_search':
        if (relatedResponse != null) return relatedResponse;
        return {'ok': true, 'reference_date_found': false, 'reference_date': null, 'items': [
          {'name': '연관.docx', 'path': 'C:\\Temp\\TM\\연관.docx', 'score': 82, 'reasons': ['공통 단어: 사업'], 'reference_date_found': false, 'reference_date': null},
        ]};
      case 'related_exclude':
        return {'ok': true, 'excluded': true};
      case 'related_include':
        return {'ok': true, 'included': true};
      case 'thumbnail':
        thumbnailCalls++;
        _inFlight++;
        if (_inFlight > maxThumbnailInFlight) maxThumbnailInFlight = _inFlight;
        if (thumbnailDelay > Duration.zero) await Future<void>.delayed(thumbnailDelay);
        _inFlight--;
        if (thumbnail is Exception) throw thumbnail as Exception;
        return thumbnail;
      case 'settings_get':
        return {
          'ok': true,
          'settings': {
            'enabled': enabled || calls.any((call) => call.$1 == 'settings_set' && call.$2['enabled'] == true),
            'time_mode': 'max',
            'roots': ['C:\\Temp\\TM'],
            'stats': {}
          }
        };
      case 'settings_set':
        return {'ok': true, 'settings': payload};
      case 'day_counts':
        return {
          'ok': true,
          'days': {DateTime.now().day: {'total': 1}}
        };
      case 'hour_density':
        return {'ok': true, 'hours': hours ?? {10: 5}};
      case 'send_to_feature':
        return {'ok': true, 'feature': payload['feature'], 'accepted_ids': payload['ids']};
      case 'thumbnail_cache_clear':
        return {'ok': true, 'removed': 3};
      case 'range':
        if (items != null) {
          final offset = (payload['offset'] as int?) ?? 0;
          final limit = (payload['limit'] as int?) ?? 200;
          if (offset >= items!.length) return {'ok': true, 'items': []};
          final end = (offset + limit < items!.length) ? offset + limit : items!.length;
          return {'ok': true, 'items': items!.sublist(offset, end)};
        }
        final seconds = DateTime.now().millisecondsSinceEpoch ~/ 1000;
        if ((payload['offset'] as int) > 0) return {'ok': true, 'items': []};
        return {
          'ok': true,
          'items': [
            for (var i = 0; i < itemCount; i++)
              {
                'id': 42 + i,
                'name': i == 0 ? '보고서.pdf' : '보고서$i.pdf',
                'kind': 'pdf',
                'size': 128,
                'mtime': 1000.0,
                'ctime': 1000.0,
                'work_time': (seconds - i * 3600).toDouble(),
                'flags': ['copied', 'new'],
                'cloud': cloud,
                'folder': 'C:\\Temp\\TM'
              }
          ]
        };
      default:
        return {'ok': true};
    }
  }
}
