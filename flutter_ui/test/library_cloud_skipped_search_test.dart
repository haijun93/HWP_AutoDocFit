import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:docfit_ui/features/library/library_api.dart';
import 'package:docfit_ui/features/library/library_document_search.dart';
import 'package:docfit_ui/features/library/library_screen.dart';

/// CLOUDFIX2: 자료함 검색에서 읽지 않은 온라인 전용 자료를 화면이 알린다.
const _notice = '온라인 전용이라 내용은 찾지 못함';

Future<void> _search(WidgetTester tester, {required int skipped, required bool named, String? mode}) async {
  tester.view.physicalSize = const Size(1800, 1000);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  final item = {'id': 7, 'box_id': 2, 'kind': 'file', 'display_name': '예산.hwpx',
    'source_path': r'C:\synthetic\예산.hwpx', 'managed_path': '', 'space': 'core', 'x': 16, 'y': 16};
  Future<Object?> call(String method, List<Object?> args) async {
    final request = args.isEmpty ? const {} : args.first;
    if (method != 'library' || request is! Map) return {'ok': false};
    final query = '${request['query'] ?? ''}';
    return switch (request['cmd']) {
      'box_list' => {'ok': true, 'boxes': [{'id': 2, 'name': '자료'}]},
      'item_search' => {'ok': true,
        'items': query.isEmpty ? [item] : [if (named) {...item, 'snippet': _notice, 'cloud_only': true}],
        if (query.isNotEmpty) 'cloud_skipped': skipped},
      'search' => {'ok': true, 'engine': 'kfind', 'generation': 1, 'total_docs': 0, 'total_sentences': 0,
        'cloud_skipped': skipped, 'results': [if (named) {'path': item['source_path'], 'title': item['display_name'],
          'item_ids': [7], 'snippet': _notice, 'cloud_only': true}]},
      _ => {'ok': true, 'relations': [], 'items': [], 'boxes': []},
    };
  }

  await tester.pumpWidget(MaterialApp(home: LibraryScreen(api: BridgeLibraryApi(call),
    scopedDocumentSearch: scopedLibraryDocumentSearch(call))));
  await tester.pumpAndSettle();
  if (mode != null) await tester.tap(find.byKey(ValueKey('librarySearchMode-$mode')));
  await tester.enterText(find.byKey(const ValueKey('librarySearch')), '예산');
  await tester.pump(const Duration(milliseconds: 300));
  await tester.pumpAndSettle();
}

String _status(WidgetTester tester) {
  final finder = find.byKey(const ValueKey('libraryStatus'));
  return finder.evaluate().isEmpty ? '' : tester.widget<Text>(finder).data ?? '';
}

void main() {
  for (final mode in <String?>[null, 'content', 'related']) {
    final label = mode ?? 'file';
    testWidgets('$label 검색: 읽지 않은 온라인 전용 자료 수를 알린다', (tester) async {
      await _search(tester, skipped: 2, named: false, mode: mode);
      expect(_status(tester), contains('온라인 전용 2개는 내용을 찾지 못함'));
      expect(tester.takeException(), isNull);
    });

    testWidgets('$label 검색: 이름이 맞는 온라인 전용 자료는 안내와 함께 보인다', (tester) async {
      await _search(tester, skipped: 0, named: true, mode: mode);
      expect(find.byKey(const ValueKey('librarySearchResult-0')), findsOneWidget);
      expect(find.text(_notice), findsOneWidget);
      expect(_status(tester), isNot(contains('내용을 찾지 못함')));
      expect(tester.takeException(), isNull);
    });
  }
}
