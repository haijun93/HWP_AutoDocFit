import 'package:file_selector/file_selector.dart';
import 'package:flutter/material.dart';
import 'timemachine_api.dart';

/// 추가 폴더(이동식·네트워크) 상태를 화면 말로.
String extraFolderStateText(Map<String, Object?>? status) {
  if (status == null) return '대기';
  final state = status['state'];
  final reason = status['reason'];
  final count = status['entries'];
  if (state == 'offline') {
    final why = reason == 'timeout' ? ' (응답 없음)' : reason == 'link' ? ' (링크 폴더)' : '';
    return '오프라인$why';
  }
  if (state == 'scanning') return '훑는 중';
  if (state == 'ready') return '준비됨 · $count개';
  if (state == 'partial') {
    return reason == 'entry_limit' ? '일부만 담음(항목 상한) · $count개' : '일부만 담음(시간 초과) · $count개';
  }
  return '대기';
}

/// 사용자가 고른 폴더를 파일명 검색에만 더한다. 저장은 [save]가 맡고 실패하면 이유를 돌려준다.
class ExtraFoldersDialog extends StatefulWidget {
  const ExtraFoldersDialog({super.key, required this.api, required this.settings, required this.save});
  final TimemachineApi api;
  final Map<String, Object?> settings;
  final Future<({Map<String, Object?>? settings, String? error})> Function(Map<String, Object?> next) save;

  @override
  State<ExtraFoldersDialog> createState() => _ExtraFoldersDialogState();
}

class _ExtraFoldersDialogState extends State<ExtraFoldersDialog> {
  late Map<String, Object?> _settings = widget.settings;
  final _path = TextEditingController();
  Map<String, Map<String, Object?>> _status = const {};
  String? _error;
  bool _busy = false;

  List<String> get _folders => [for (final p in (_settings['extra_name_folders'] as List?) ?? const []) '$p'];

  @override
  void initState() {
    super.initState();
    _refresh();
  }

  @override
  void dispose() {
    _path.dispose();
    super.dispose();
  }

  Future<void> _refresh() async {
    try {
      final response = await widget.api.command('extra_folders_status');
      final raw = response['extra_folders'];
      if (!mounted || raw is! List) return;
      setState(() => _status = {
        for (final item in raw)
          if (item is Map) '${item['path']}': Map<String, Object?>.from(item),
      });
    } catch (_) {
      // 상태를 못 읽어도 목록 편집은 할 수 있다.
    }
  }

  Future<bool> _apply(List<String> folders) async {
    setState(() { _busy = true; _error = null; });
    final result = await widget.save({..._settings, 'extra_name_folders': folders});
    if (!mounted) return false;
    setState(() {
      _busy = false;
      _error = result.error;
      if (result.settings != null) _settings = result.settings!;
    });
    await _refresh();
    return result.error == null;
  }

  Future<void> _addTyped() async {
    final value = _path.text.trim();
    if (value.isEmpty || _busy) return;
    if (await _apply([..._folders, value]) && mounted) _path.clear();
  }

  Future<void> _pick() async {
    final path = await getDirectoryPath();
    if (path == null || !mounted) return;
    await _apply([..._folders, path]);
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: const Text('추가 폴더 (이동식·네트워크)'),
    content: SizedBox(
      width: 520,
      child: SingleChildScrollView(
        child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
          const Text('여기 넣은 폴더는 파일 이름 검색에만 쓰고 파일 내용은 읽지 않습니다. 몽땅검색이 켜져 있고 앱이 실행 중일 때 훑습니다.'),
          const SizedBox(height: 12),
          if (_folders.isEmpty) const Text('추가한 폴더가 없습니다.'),
          for (final folder in _folders)
            ListTile(
              contentPadding: EdgeInsets.zero,
              title: Text(folder),
              subtitle: Text(widget.settings['enabled'] == true ? extraFolderStateText(_status[folder]) : '몽땅검색이 꺼져 있음'),
              trailing: IconButton(
                tooltip: '추가 폴더 삭제',
                icon: const Icon(Icons.close),
                onPressed: _busy ? null : () => _apply([..._folders]..remove(folder)),
              ),
            ),
          const SizedBox(height: 8),
          TextField(
            key: const ValueKey('tm-extra-path'),
            controller: _path,
            decoration: const InputDecoration(labelText: r'경로 직접 입력 (예: \\서버\공유\폴더, E:\자료)'),
            onSubmitted: (_) => _addTyped(),
          ),
          const SizedBox(height: 8),
          Wrap(spacing: 8, children: [
            OutlinedButton(key: const ValueKey('tm-extra-add'), onPressed: _busy ? null : _addTyped, child: const Text('경로 추가')),
            OutlinedButton.icon(onPressed: _busy ? null : _pick, icon: const Icon(Icons.folder_open), label: const Text('폴더 선택')),
            TextButton(onPressed: _refresh, child: const Text('상태 새로 고침')),
          ]),
          if (_busy) const LinearProgressIndicator(),
          if (_error != null) Text(_error!, style: TextStyle(color: Theme.of(context).colorScheme.error)),
        ]),
      ),
    ),
    actions: [TextButton(onPressed: () => Navigator.pop(context), child: const Text('닫기'))],
  );
}
