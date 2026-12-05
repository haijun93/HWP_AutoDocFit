import 'dart:io';
import 'dart:ui' as ui;

import 'package:docfit_ui/core/theme/app_theme.dart';
import 'package:docfit_ui/features/search_compare/search_compare_screen.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

/// BENCHEV3 검색 성능 비교 화면 캡처 도구(합성 데이터). 환경 변수 BENCHEV3_CAPTURE_DIR(저장 폴더)가 있을 때만
/// PNG 를 만든다. 아이콘 글꼴은 FLUTTER_ROOT 에서 읽는다.
Map<String, Object?> _ok(Object? data) => {'api_version': 1, 'ok': true, 'data': data};

const _view = {
  'summary': '합성 자료 10,000개 파일에서 응답 시간 중앙값은 몽땅검색 9.8 ms, Everything 30.2 ms 로 몽땅검색이 약 3.1배 빨랐어요. '
      '결과 건수가 같은 질의는 18/20개예요.',
  'note': "Everything 은 이 비교를 위해 따로 띄운 '폴더 색인' 인스턴스로 잽니다(평소 쓰는 Everything 과 색인 방식이 달라요).",
  'rows': [
    {'kind': '한 낱말(흔함)', 'kfind_ms': 12.1, 'everything_ms': 41.0, 'same_count': 1, 'compared': 1, 'overlap': 0.97},
    {'kind': '여러 낱말', 'kfind_ms': 6.2, 'everything_ms': 22.4, 'same_count': 2, 'compared': 2, 'overlap': 1.0},
    {'kind': '붙여 쓴 말(이름은 띄어 씀)', 'kfind_ms': 7.5, 'everything_ms': 20.3, 'same_count': 0, 'compared': 1, 'overlap': 0.0},
    {'kind': '초성', 'kfind_ms': 3.1, 'everything_ms': null, 'same_count': 0, 'compared': 0, 'overlap': null},
  ],
  'memory': {
    'kfind': {'private_mb': 5.7},
    'everything': {'private_mb': 5.5},
  },
};

Future<Object?> Function(String, List<Object?>) apiFor(String scene, bool everything) =>
    (String method, List<Object?> args) async {
      final action = (args.first as Map)['action'];
      if (action == 'detect') {
        return _ok({
          'kfind': true,
          'everything': everything,
          'message': everything
              ? '비교하는 동안 비교용 Everything 을 따로 잠깐 띄워요. 평소 쓰는 Everything 과 그 설정·색인은 그대로 둡니다.'
              : '이 PC에서 Everything 을 찾지 못했어요. 몽땅검색만 측정합니다.',
        });
      }
      if (scene == 'off') return _ok({'enabled': false});
      return _ok({
        'enabled': true,
        'state': scene,
        'state_text': {'running': '비교하는 중', 'done': '비교를 마쳤어요', 'idle': '준비됨'}[scene],
        'running': scene == 'running',
        'progress': {'done': 412, 'total': 1012, 'phase': '규모 10,000: 측정'},
        if (scene == 'done') 'view': _view,
      });
    };

void main() {
  final dir = Platform.environment['BENCHEV3_CAPTURE_DIR'];
  final flutterRoot = Platform.environment['FLUTTER_ROOT'];
  final skip = dir == null || flutterRoot == null;

  testWidgets('capture search compare screen', (tester) async {
    Future<void> font(String family, String path) async {
      final bytes = File(path).readAsBytesSync();
      final loader = FontLoader(family)..addFont(Future.value(ByteData.view(bytes.buffer)));
      await tester.runAsync(loader.load);
    }

    await font('NotoSansKR', r'C:\Windows\Fonts\malgun.ttf');
    await font('MaterialIcons', '$flutterRoot/bin/cache/artifacts/material_fonts/materialicons-regular.otf');
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    Directory(dir!).createSync(recursive: true);
    final boundaryKey = GlobalKey();
    for (final (theme, themeName) in [(lightAppTheme, 'light'), (darkAppTheme, 'dark')]) {
      for (final (scene, everything, height) in [
        ('off', true, 400.0),
        ('idle', true, 760.0),
        ('idle', false, 760.0),
        ('running', true, 820.0),
        ('done', true, 1280.0),
      ]) {
        tester.view.physicalSize = Size(900, height);
        await tester.pumpWidget(const SizedBox());
        await tester.pumpWidget(RepaintBoundary(
          key: boundaryKey,
          child: MaterialApp(
            debugShowCheckedModeBanner: false,
            theme: theme,
            home: SearchCompareScreen(api: apiFor(scene, everything), pollInterval: const Duration(days: 1)),
          ),
        ));
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull);
        final boundary = boundaryKey.currentContext!.findRenderObject()! as RenderRepaintBoundary;
        await tester.runAsync(() async {
          final image = await boundary.toImage();
          final png = await image.toByteData(format: ui.ImageByteFormat.png);
          File('$dir/${themeName}_$scene${everything ? '' : '_noeverything'}.png')
              .writeAsBytesSync(png!.buffer.asUint8List());
        });
        await tester.pumpWidget(const SizedBox());
      }
    }
  }, skip: skip);
}
