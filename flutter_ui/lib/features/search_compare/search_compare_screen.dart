import 'dart:async';

import 'package:flutter/material.dart';

import '../../core/api/abbreviation_api.dart' show ApiCall;

/// BENCHEV3: 검색 성능 비교(몽땅검색 대 Everything) 화면.
///
/// 설정 `search_compare_everything` 이 꺼져 있으면 서버가 `{'enabled': false}` 만 돌려주고, 이 화면은
/// '설정에서 켜 주세요' 안내만 보인다(탐색·실행·폴링 없음). 측정은 파이썬 서비스(`search_compare`)가 한다.
class SearchCompareScreen extends StatefulWidget {
  const SearchCompareScreen({
    super.key,
    required this.api,
    this.pollInterval = const Duration(milliseconds: 500),
  });
  final ApiCall api;
  final Duration pollInterval;

  @override
  State<SearchCompareScreen> createState() => _SearchCompareScreenState();
}

class _SearchCompareScreenState extends State<SearchCompareScreen> {
  bool? _enabled;
  Map<String, dynamic>? _detect;
  Map<String, dynamic> _state = const {};
  String _scope = 'quick';
  String? _folder;
  bool _showPaths = false;
  String? _error;
  String? _notice;
  Timer? _poll;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _poll?.cancel();
    super.dispose();
  }

  Future<Map<String, dynamic>> _call(Map<String, Object?> payload) async {
    final res = await widget.api('search_compare', [payload]);
    if (res is! Map) throw Exception('앱 연결을 확인해 주세요.');
    if (res['ok'] == false) {
      final err = res['error'];
      throw Exception(err is Map ? '${err['message']}' : '비교 명령을 처리하지 못했어요.');
    }
    final data = res.containsKey('data') ? res['data'] : res;
    return data is Map ? Map<String, dynamic>.from(data) : <String, dynamic>{};
  }

  Future<void> _load() async {
    try {
      final st = await _call({'action': 'state', 'show_paths': _showPaths});
      if (!mounted) return;
      if (st['enabled'] != true) {
        setState(() => _enabled = false);
        return;
      }
      final det = await _call({'action': 'detect'});
      if (!mounted) return;
      setState(() {
        _enabled = true;
        _detect = det;
        _state = st;
      });
      if (st['running'] == true) _startPolling();
    } catch (e) {
      if (mounted) setState(() => _error = _plain(e));
    }
  }

  String _plain(Object e) => '$e'.replaceFirst('Exception: ', '');

  void _startPolling() {
    _poll?.cancel();
    _poll = Timer.periodic(widget.pollInterval, (_) => _refresh());
  }

  Future<void> _refresh() async {
    try {
      final st = await _call({'action': 'state', 'show_paths': _showPaths});
      if (!mounted) return;
      if (st['enabled'] != true) {
        _poll?.cancel();
        setState(() => _enabled = false);
        return;
      }
      setState(() => _state = st);
      if (st['running'] != true) _poll?.cancel();
    } catch (e) {
      _poll?.cancel();
      if (mounted) setState(() => _error = _plain(e));
    }
  }

  Future<void> _pickFolder() async {
    try {
      final r = await _call({'action': 'pick_folder'});
      if (mounted && r['folder'] is String) setState(() => _folder = r['folder'] as String);
    } catch (e) {
      if (mounted) setState(() => _error = _plain(e));
    }
  }

  Future<void> _start() async {
    if (_scope == 'folder') {
      if (_folder == null) {
        setState(() => _error = '비교할 폴더를 먼저 골라 주세요.');
        return;
      }
      final ok = await showDialog<bool>(
        context: context,
        builder: (context) => AlertDialog(
          key: const ValueKey('search-compare-confirm'),
          title: const Text('선택한 폴더로 비교할까요?'),
          content: Text(
            '선택한 폴더를 읽어 색인을 만들어 비교해요.\n'
            '• 몽땅검색과 Everything 이 각각 이 폴더(와 앱이 만든 임시 시험 폴더)만 새로 색인해요. 평소 쓰는 Everything 과 몽땅검색 색인은 그대로예요.\n'
            '• 비교하는 동안 이 폴더 밖의 파일 이름이 하나라도 보이면 바로 멈추고 임시 색인을 지워요.\n'
            '• 폴더 안 파일은 바꾸지 않아요. 비교가 끝나면 임시 색인을 지워요.\n'
            '• 폴더가 크면 몇 분 걸리고 그동안 CPU 와 디스크를 써요.\n\n'
            '폴더: ${_showPaths ? _folder : '(경로 가림)'}',
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('그만두기')),
            FilledButton(
              key: const ValueKey('search-compare-confirm-ok'),
              onPressed: () => Navigator.pop(context, true),
              child: const Text('읽어서 비교하기'),
            ),
          ],
        ),
      );
      if (ok != true) return;
    }
    setState(() {
      _busy = true;
      _error = null;
      _notice = null;
    });
    try {
      await _call({
        'action': 'start',
        'scope': _scope,
        if (_scope == 'folder') 'folder': _folder,
        if (_scope == 'folder') 'confirmed': true,
      });
      await _refresh();
      _startPolling();
    } catch (e) {
      if (mounted) setState(() => _error = _plain(e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _cancel() async {
    try {
      await _call({'action': 'cancel'});
      await _refresh();
    } catch (e) {
      if (mounted) setState(() => _error = _plain(e));
    }
  }

  Future<void> _save(String format) async {
    try {
      final r = await _call({'action': 'save', 'format': format, 'show_paths': _showPaths});
      if (!mounted) return;
      setState(() {
        _notice = r['saved'] == true
            ? '저장했어요${r['paths_hidden'] == true ? '(경로·파일명은 가림)' : ''}: ${_showPaths ? r['path'] : (r['path'] as String? ?? '').split(RegExp(r'[\\/]')).last}'
            : null;
      });
    } catch (e) {
      if (mounted) setState(() => _error = _plain(e));
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Scaffold(
      appBar: AppBar(title: const Text('검색 성능 비교')),
      body: switch (_enabled) {
        null => _error == null
            ? const Center(child: CircularProgressIndicator())
            : Center(child: Text(_error!)),
        false => Center(
            key: const ValueKey('search-compare-off'),
            child: Padding(
              padding: const EdgeInsets.all(24),
              child: Text(
                '검색 성능 비교가 꺼져 있어요.\n설정 → 몽땅검색 → \'검색 성능 비교(Everything)\'를 켜면 쓸 수 있어요.',
                textAlign: TextAlign.center,
                style: theme.textTheme.bodyLarge,
              ),
            ),
          ),
        true => _content(theme),
      },
    );
  }

  Widget _content(ThemeData theme) {
    final running = _state['running'] == true;
    final progress = Map<String, dynamic>.from(_state['progress'] as Map? ?? const {});
    final done = (progress['done'] as num?)?.toInt() ?? 0;
    final total = (progress['total'] as num?)?.toInt() ?? 0;
    final view = _state['view'] is Map ? Map<String, dynamic>.from(_state['view'] as Map) : null;
    final everythingFound = _detect?['everything'] == true;
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        Text(
          '내 PC에서 몽땅검색과 Everything 의 검색 속도를 비교해 봅니다. 비교하는 동안 CPU 를 잠깐 씁니다.',
          style: theme.textTheme.bodyMedium,
        ),
        const SizedBox(height: 8),
        Card(
          child: ListTile(
            key: const ValueKey('search-compare-detect'),
            leading: Icon(everythingFound ? Icons.check_circle_outline : Icons.info_outline),
            title: Text(everythingFound ? 'Everything 을 찾았어요' : 'Everything 없이 몽땅검색만 측정해요'),
            subtitle: Text('${_detect?['message'] ?? ''}'),
          ),
        ),
        const SizedBox(height: 8),
        Text('비교 범위', style: theme.textTheme.titleSmall),
        RadioListTile<String>(
          key: const ValueKey('search-compare-scope-quick'),
          value: 'quick',
          groupValue: _scope,
          onChanged: running ? null : (v) => setState(() => _scope = v!),
          title: const Text('빠른 비교(합성 자료)'),
          subtitle: const Text('앱이 만든 가짜 파일 1만 개로 비교해요. 내 파일은 읽지 않아요. 1~3분쯤 걸려요.'),
        ),
        RadioListTile<String>(
          key: const ValueKey('search-compare-scope-folder'),
          value: 'folder',
          groupValue: _scope,
          onChanged: running ? null : (v) => setState(() => _scope = v!),
          title: const Text('내 폴더 선택'),
          subtitle: Text(_folder == null
              ? '고른 폴더를 두 프로그램이 각각 새로 색인해 비교해요.'
              : '고른 폴더: ${_showPaths ? _folder : '(경로 가림)'}'),
          secondary: OutlinedButton(
            key: const ValueKey('search-compare-pick-folder'),
            onPressed: running || _scope != 'folder' ? null : _pickFolder,
            child: const Text('폴더 고르기'),
          ),
        ),
        SwitchListTile(
          key: const ValueKey('search-compare-show-paths'),
          value: _showPaths,
          onChanged: (v) {
            setState(() => _showPaths = v);
            _refresh();
          },
          title: const Text('경로·파일명 보이기'),
          subtitle: const Text('기본은 가려요. 결과를 다른 사람과 나눌 때는 끈 채로 저장하세요.'),
        ),
        const SizedBox(height: 8),
        Row(
          children: [
            FilledButton.icon(
              key: const ValueKey('search-compare-start'),
              onPressed: running || _busy ? null : _start,
              icon: const Icon(Icons.play_arrow),
              label: const Text('비교 시작'),
            ),
            const SizedBox(width: 8),
            if (running)
              OutlinedButton.icon(
                key: const ValueKey('search-compare-cancel'),
                onPressed: _cancel,
                icon: const Icon(Icons.stop),
                label: const Text('취소'),
              ),
          ],
        ),
        if (running || _state['state'] == 'cancelled' || _state['state'] == 'failed') ...[
          const SizedBox(height: 12),
          if (running)
            LinearProgressIndicator(
              key: const ValueKey('search-compare-progress'),
              value: total > 0 ? (done / total).clamp(0.0, 1.0) : null,
            ),
          const SizedBox(height: 4),
          Text(
            running
                ? '${_state['state_text'] ?? ''} · 질의 $done/$total · ${progress['phase'] ?? ''}'
                : '${_state['state_text'] ?? ''}${(_state['message'] ?? '') == '' ? '' : ' — ${_state['message']}'}',
            key: const ValueKey('search-compare-status'),
            // BENCHEV4: 실패(범위 위반 포함)는 오류 색으로 보인다.
            style: !running && _state['state'] == 'failed' ? TextStyle(color: theme.colorScheme.error) : null,
          ),
        ],
        if (_error != null)
          Padding(
            padding: const EdgeInsets.only(top: 8),
            child: Text(_error!, style: TextStyle(color: theme.colorScheme.error)),
          ),
        if (_notice != null)
          Padding(padding: const EdgeInsets.only(top: 8), child: Text(_notice!)),
        if (view != null) ..._result(theme, view),
      ],
    );
  }

  String _ms(Object? v) => v is num ? (v < 10 ? v.toStringAsFixed(2) : v.toStringAsFixed(1)) : '—';

  List<Widget> _result(ThemeData theme, Map<String, dynamic> view) {
    final rows = [for (final r in view['rows'] as List? ?? const []) Map<String, dynamic>.from(r as Map)];
    final memory = Map<String, dynamic>.from(view['memory'] as Map? ?? const {});
    String mem(String key) {
      final m = memory[key] is Map ? memory[key] as Map : const {};
      return m['private_mb'] == null ? '측정 못 함' : '${m['private_mb']} MB';
    }

    final examples = [for (final e in view['examples'] as List? ?? const []) e as Map];
    return [
      const SizedBox(height: 16),
      Text('결과', style: theme.textTheme.titleMedium),
      const SizedBox(height: 4),
      Text('${view['summary'] ?? ''}', key: const ValueKey('search-compare-summary')),
      const SizedBox(height: 4),
      Text('${view['note'] ?? ''}', style: theme.textTheme.bodySmall),
      const SizedBox(height: 8),
      SingleChildScrollView(
        scrollDirection: Axis.horizontal,
        child: DataTable(
          key: const ValueKey('search-compare-table'),
          columns: const [
            DataColumn(label: Text('질의 종류')),
            DataColumn(label: Text('몽땅검색(ms)'), numeric: true),
            DataColumn(label: Text('Everything(ms)'), numeric: true),
            DataColumn(label: Text('같은 건수')),
            DataColumn(label: Text('겹침')),
          ],
          rows: [
            for (final r in rows)
              DataRow(cells: [
                DataCell(Text('${r['kind']}')),
                DataCell(Text(_ms(r['kfind_ms']))),
                DataCell(Text(r['everything_ms'] == null ? '해당 없음' : _ms(r['everything_ms']))),
                DataCell(Text(r['compared'] == 0 ? '—' : '${r['same_count']}/${r['compared']}')),
                DataCell(Text(r['overlap'] == null ? '—' : '${((r['overlap'] as num) * 100).round()}%')),
              ]),
          ],
        ),
      ),
      const SizedBox(height: 8),
      Text('메모리(색인 직후 전용 메모리): 몽땅검색 ${mem('kfind')} · Everything ${mem('everything')}'),
      if (examples.isNotEmpty) ...[
        const SizedBox(height: 8),
        Text('한쪽에만 나온 파일 예시', style: theme.textTheme.titleSmall),
        for (final e in examples.take(10)) Text('${e['query']} · ${e['side']}: ${e['path']}'),
      ],
      const SizedBox(height: 12),
      Wrap(
        spacing: 8,
        children: [
          OutlinedButton.icon(
            key: const ValueKey('search-compare-save-json'),
            onPressed: () => _save('json'),
            icon: const Icon(Icons.save_alt),
            label: const Text('결과 저장(JSON)'),
          ),
          OutlinedButton.icon(
            key: const ValueKey('search-compare-save-md'),
            onPressed: () => _save('md'),
            icon: const Icon(Icons.description_outlined),
            label: const Text('결과 저장(문서 .md)'),
          ),
        ],
      ),
    ];
  }
}
