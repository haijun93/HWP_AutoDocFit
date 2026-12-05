import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

/// SEARCH2A: 몽땅검색 결과 줄의 공통 동작. 이름 찾기·본문·위계·통합 보기가 같은 메뉴를 쓴다.
/// 이름과 순서는 퀵몽땅검색 창의 오른쪽 클릭 메뉴(`ktm/src/actions.rs`: 열기 → 폴더 열기 → 경로 복사 → 이름 복사)와 같다.
/// 열기는 더블클릭과 같고, 폴더 결과의 열기는 그 폴더를 연다(폴더 열기는 상위 폴더에서 그 폴더를 보인다).
enum ResultAction { open, reveal, copyPath, copyName }

String resultActionLabel(ResultAction action, {required bool isDir}) => switch (action) {
      ResultAction.open => '열기',
      ResultAction.reveal => isDir ? '상위 폴더에서 보기' : '폴더 열기',
      ResultAction.copyPath => '경로 복사',
      ResultAction.copyName => '이름 복사',
    };

/// 경로가 없는 결과(본문 색인 번호만 아는 줄)는 경로 복사를 끈다. 폴더 열기는 번호로도 되므로 `canReveal`로 따로 받는다.
Future<void> showResultMenu(
  BuildContext context,
  Offset position, {
  required String path,
  required String name,
  required bool isDir,
  required VoidCallback onOpen,
  required VoidCallback onReveal,
  bool? canReveal,
}) async {
  final overlay = Overlay.of(context).context.findRenderObject() as RenderBox;
  final reveal = canReveal ?? path.isNotEmpty;
  final picked = await showMenu<ResultAction>(
    context: context,
    position: RelativeRect.fromRect(position & const Size(1, 1), Offset.zero & overlay.size),
    items: [
      for (final action in ResultAction.values)
        PopupMenuItem(
          key: ValueKey('tm-result-menu-${action.name}'),
          value: action,
          enabled: switch (action) {
            ResultAction.open => true,
            ResultAction.reveal => reveal,
            ResultAction.copyPath => path.isNotEmpty,
            ResultAction.copyName => name.isNotEmpty,
          },
          child: Text(resultActionLabel(action, isDir: isDir)),
        ),
    ],
  );
  if (picked == null || !context.mounted) return;
  switch (picked) {
    case ResultAction.open:
      onOpen();
    case ResultAction.reveal:
      onReveal();
    case ResultAction.copyPath:
      await copyResultText(context, path, '경로를');
    case ResultAction.copyName:
      await copyResultText(context, name, '이름을');
  }
}

Future<void> copyResultText(BuildContext context, String text, String what) async {
  await Clipboard.setData(ClipboardData(text: text));
  if (!context.mounted) return;
  ScaffoldMessenger.maybeOf(context)?.showSnackBar(
    SnackBar(content: Text('$what 복사했습니다'), duration: const Duration(seconds: 2)),
  );
}
