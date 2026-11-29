import 'package:docfit_ui/features/timemachine/extra_folders_dialog.dart';
import 'package:docfit_ui/features/timemachine/timemachine_api.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('상태 글과 결과 항목의 오프라인 표시', () {
    expect(extraFolderStateText(null), '대기');
    expect(extraFolderStateText({'state': 'offline', 'reason': 'timeout'}), '오프라인 (응답 없음)');
    expect(extraFolderStateText({'state': 'ready', 'entries': 3}), '준비됨 · 3개');
    expect(TimemachineItem.fromJson({'name': 'a', 'offline': true}).offline, isTrue);
    expect(TimemachineItem.fromJson({'name': 'a'}).offline, isFalse);
  });

  testWidgets('추가 폴더를 넣고 빼며 오프라인과 저장 실패를 보인다', (tester) async {
    const share = r'\\server\share';
    final saved = <List<Object?>>[];
    var fail = false;
    final api = TimemachineApi((method, args) async => {
      'ok': true,
      'extra_folders': [
        {'path': share, 'state': 'offline', 'reason': 'unreachable', 'entries': 2},
      ],
    });
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: ExtraFoldersDialog(
      api: api,
      settings: const {'enabled': true},
      save: (next) async {
        if (fail) return (settings: null, error: '존재하고 열 수 있는 폴더를 선택해 주세요.');
        saved.add(List<Object?>.from(next['extra_name_folders'] as List));
        return (settings: next, error: null);
      },
    ))));
    await tester.pumpAndSettle();
    expect(find.text('추가한 폴더가 없습니다.'), findsOneWidget);
    await tester.enterText(find.byKey(const ValueKey('tm-extra-path')), share);
    await tester.tap(find.byKey(const ValueKey('tm-extra-add')));
    await tester.pumpAndSettle();
    expect(saved.single, [share]);
    expect(find.text('오프라인'), findsOneWidget);
    fail = true;
    await tester.enterText(find.byKey(const ValueKey('tm-extra-path')), r'Z:\none');
    await tester.tap(find.byKey(const ValueKey('tm-extra-add')));
    await tester.pumpAndSettle();
    expect(find.text('존재하고 열 수 있는 폴더를 선택해 주세요.'), findsOneWidget);
    expect(find.text(r'Z:\none'), findsOneWidget); // 입력은 남는다
    fail = false;
    await tester.tap(find.byTooltip('추가 폴더 삭제'));
    await tester.pumpAndSettle();
    expect(saved.last, isEmpty);
    expect(tester.takeException(), isNull);
  });
}
