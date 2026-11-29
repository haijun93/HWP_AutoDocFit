import 'dart:async';
import 'dart:collection';
import 'dart:convert';
import 'dart:math' as math;
import 'dart:io';
import 'dart:typed_data';
import 'package:flutter/material.dart';

import '../../core/api/abbreviation_api.dart' show ApiCall;
import '../../core/theme/app_theme.dart';
import 'kclip_category.dart';
import 'kclip_category_prefs.dart';
import 'kclip_colors.dart';
import 'kclip_ffi.dart';
import 'kclip_preview.dart';

/// 몽땅클립보드 관리: 켜기(동의)·끄기·상태·목록(검색·고정·지우기·클립보드에 올리기)·설정.
/// 빠른 붙여넣기는 상주 프로그램의 단축키 팝업(기본 Ctrl+Shift+V)이 맡고, 이 화면은 관리용이다.
enum KClipEntryMode { sidebar, hotkey }

Future<void> showKClipDialog(BuildContext context, ApiCall api,
    {KClipEntryMode mode = KClipEntryMode.sidebar}) {
  var fill = false;
  return showDialog<void>(
    context: context,
    barrierDismissible: false,
    builder: (_) => StatefulBuilder(
      // 앱 창을 최대화하면 몽땅클립보드 창도 앱 창 전체를 채운다.
      builder: (context, setDialogState) => Dialog(
        insetPadding: fill ? EdgeInsets.zero : const EdgeInsets.all(28),
        clipBehavior: Clip.antiAlias,
        shape: const RoundedRectangleBorder(borderRadius: BorderRadius.zero),
        child: ConstrainedBox(
          constraints: fill
              ? const BoxConstraints.expand()
              : const BoxConstraints(maxWidth: 720, maxHeight: 820),
          child: KClipPanel(
            api: api,
            mode: mode,
            onMaximizedChanged: (value) {
              if (value != fill) setDialogState(() => fill = value);
            },
          ),
        ),
      ),
    ),
  );
}

/// 스티커 메모형 관리창: 앱 창 안에 떠 있는 이동·크기 조절 가능한 창(모달 아님)으로 연다.
/// 위치·크기·항상 위 설정은 `kclip_window` 명령으로 저장·복원한다.
/// 닫아도 상주 기록 프로그램(kagent)에는 아무 명령도 보내지 않아 백그라운드 기록은 계속된다.
Future<void> showKClipStickyWindow(BuildContext context, ApiCall api,
    {KClipEntryMode mode = KClipEntryMode.sidebar}) {
  final overlay = Overlay.of(context, rootOverlay: true);
  final done = Completer<void>();
  late final OverlayEntry entry;
  entry = OverlayEntry(
    builder: (_) => KClipStickyWindow(
      api: api,
      mode: mode,
      onClosed: () {
        if (entry.mounted) entry.remove();
        WidgetsBinding.instance.addPostFrameCallback((_) => entry.dispose());
        if (!done.isCompleted) done.complete();
      },
    ),
  );
  overlay.insert(entry);
  return done.future;
}

class KClipStickyWindow extends StatefulWidget {
  const KClipStickyWindow({
    super.key,
    required this.api,
    required this.onClosed,
    this.mode = KClipEntryMode.sidebar,
  });

  final ApiCall api;
  final KClipEntryMode mode;
  final VoidCallback onClosed;

  static const double minWidth = 320;
  static const double minHeight = 240;

  @override
  State<KClipStickyWindow> createState() => _KClipStickyWindowState();
}

class _KClipStickyWindowState extends State<KClipStickyWindow> {
  double? _x;
  double? _y;
  double _width = 460;
  double _height = 620;
  bool _top = false;
  bool _fill = false;
  bool _closing = false;
  Size _area = Size.zero;

  @override
  void initState() {
    super.initState();
    unawaited(_open());
  }

  Future<Map> _window(String action, [Map<String, Object?>? payload]) async {
    try {
      final result = await widget.api('kclip_window', [action, payload ?? const {}]);
      if (result is Map && result['window'] is Map) {
        return result['window'] as Map;
      }
    } catch (_) {}
    return const {};
  }

  Future<void> _open() async {
    final saved = await _window('open');
    if (!mounted || saved.isEmpty) return;
    setState(() {
      double? number(Object? v) => v is num ? v.toDouble() : null;
      _x = number(saved['x']);
      _y = number(saved['y']);
      _width = number(saved['width']) ?? _width;
      _height = number(saved['height']) ?? _height;
      _top = saved['always_on_top'] == true;
      _clamp();
    });
  }

  /// 저장된 위치가 지금 앱 창 밖이면(창 크기를 줄였거나 다른 화면) 보이는 곳으로 옮긴다.
  void _clamp() {
    if (_area.isEmpty) return;
    final maxW = _area.width;
    final maxH = _area.height;
    _width = _width.clamp(math.min(KClipStickyWindow.minWidth, maxW), maxW).toDouble();
    _height = _height.clamp(math.min(KClipStickyWindow.minHeight, maxH), maxH).toDouble();
    _x = (_x ?? (maxW - _width - 24)).clamp(0.0, maxW - _width).toDouble();
    _y = (_y ?? 24.0).clamp(0.0, maxH - _height).toDouble();
  }

  Future<void> _save() async {
    if (_closing) return;
    await _window('set', {
      if (_x != null) 'x': _x!.round(),
      if (_y != null) 'y': _y!.round(),
      'width': _width.round(),
      'height': _height.round(),
      'always_on_top': _top,
    });
  }

  void _setTop(bool value) {
    setState(() => _top = value);
    unawaited(_save());
  }

  Future<void> _close() async {
    if (_closing) return;
    _closing = true;
    // 창 항상 위만 앱 본래 설정으로 되돌린다. 기록 에이전트는 건드리지 않는다.
    await _window('close');
    widget.onClosed();
  }

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        final area = constraints.biggest;
        if (area != _area) {
          _area = area;
          _clamp();
        }
        final left = _fill ? 0.0 : (_x ?? 0);
        final top = _fill ? 0.0 : (_y ?? 0);
        final width = _fill ? area.width : _width;
        final height = _fill ? area.height : _height;
        return Stack(
          children: [
            Positioned(
              left: left,
              top: top,
              width: width,
              height: height,
              child: Material(
                key: const ValueKey('kclip-sticky-window'),
                elevation: 12,
                clipBehavior: Clip.antiAlias,
                shape: RoundedRectangleBorder(
                  side: BorderSide(color: Theme.of(context).colorScheme.outlineVariant),
                ),
                child: Stack(
                  children: [
                    Positioned.fill(
                      child: KClipPanel(
                        api: widget.api,
                        mode: widget.mode,
                        onClose: () => unawaited(_close()),
                        alwaysOnTop: _top,
                        onAlwaysOnTopChanged: _setTop,
                        onMaximizedChanged: (value) {
                          if (value != _fill) setState(() => _fill = value);
                        },
                        onHeaderDragUpdate: _fill
                            ? null
                            : (details) => setState(() {
                                  _x = (_x ?? 0) + details.delta.dx;
                                  _y = (_y ?? 0) + details.delta.dy;
                                  _clamp();
                                }),
                        onHeaderDragEnd: (_) => unawaited(_save()),
                      ),
                    ),
                    if (!_fill)
                      Positioned(
                        right: 0,
                        bottom: 0,
                        child: MouseRegion(
                          cursor: SystemMouseCursors.resizeDownRight,
                          child: GestureDetector(
                            key: const ValueKey('kclip-resize'),
                            behavior: HitTestBehavior.opaque,
                            onPanUpdate: (details) => setState(() {
                              _width += details.delta.dx;
                              _height += details.delta.dy;
                              _clamp();
                            }),
                            onPanEnd: (_) => unawaited(_save()),
                            child: const SizedBox(
                              width: 18,
                              height: 18,
                              child: Icon(Icons.south_east, size: 14),
                            ),
                          ),
                        ),
                      ),
                  ],
                ),
              ),
            ),
          ],
        );
      },
    );
  }
}

class KClipPanel extends StatefulWidget {
  const KClipPanel({
    super.key,
    required this.api,
    this.mode = KClipEntryMode.sidebar,
    this.onMaximizedChanged,
    this.onClose,
    this.alwaysOnTop,
    this.onAlwaysOnTopChanged,
    this.onHeaderDragUpdate,
    this.onHeaderDragEnd,
    this.categoryPrefs,
    this.ffi,
  });

  final ApiCall api;
  final KClipEntryMode mode;
  final ValueChanged<bool>? onMaximizedChanged;

  /// 스티커 창에서 닫기. 없으면 대화상자처럼 경로를 닫는다.
  final VoidCallback? onClose;

  /// 스티커 창의 항상 위 상태(저장값). 콜백이 없으면 화면 안 상태만 바꾼다.
  final bool? alwaysOnTop;
  final ValueChanged<bool>? onAlwaysOnTopChanged;

  /// 머리글을 끌어 스티커 창을 옮긴다.
  final GestureDragUpdateCallback? onHeaderDragUpdate;
  final GestureDragEndCallback? onHeaderDragEnd;
  final KClipCategoryPrefs? categoryPrefs;
  final KClipFfi? ffi;

  @override
  State<KClipPanel> createState() => _KClipPanelState();
}

class _KClipPanelState extends State<KClipPanel> {
  Map status = const {};
  List<Map> items = const [];
  Map settings = const {};
  /// 에이전트가 settings.json 을 온전히 읽지 못했을 때의 안내(없으면 빈 글).
  String settingsNotice = '';
  /// 에이전트가 설정을 믿을 수 없어 기록을 멈췄는지(settings_get 의 recording_halted, 읽기 전에는 null).
  bool? recordingHalted;
  /// 자동 인식한 화면캡처 폴더(에이전트 settings_get의 capture_dirs: 경로·출처·상태).
  List<Map> captureDirs = const [];
  bool consent = false;
  bool autostart = false;
  String settingsMode = 'dialog';
  bool minimized = false;
  bool isTop = false;
  bool maximized = false;
  final TextEditingController _memo = TextEditingController();
  bool busy = false;
  String message = '';
  String enablePhase = '';
  String query = '';
  String category = '전체';
  Timer? _debounce;
  final LinkedHashMap<int, Uint8List?> _images = LinkedHashMap();
  final Set<int> _loadingImages = {};
  // 항목 id → 엑셀 표(HTML 서식 포함) 여부. 서식 포함 글 항목만 한 번씩 물어 둔다.
  final Map<int, bool> _tableItems = {};
  final Set<int> _checkingTables = {};
  KClipFfi? _ffi;
  // 그림 미리보기(마우스 오버·키보드 포커스): 상태 기계는 빠른 목록과 같은 규칙(kclip_preview.dart).
  final KClipPreviewMachine _previewMachine = KClipPreviewMachine();
  final LinkedHashMap<String, Uint8List?> _thumbs = LinkedHashMap();
  ({double right, double left, double top})? _previewAnchor;
  OverlayEntry? _previewEntry;

  bool get running => status['running'] == true;
  Map get agent => (status['status'] as Map?) ?? const {};
  bool get hotkeyMode => widget.mode == KClipEntryMode.hotkey;
  KClipCategoryPrefs get _categoryPrefs => widget.categoryPrefs ?? const DefaultKClipCategoryPrefs();
  /// 분류 기준은 빠른 목록(kagent `category.rs`)과 같다(`kclip_category.dart`).
  List<Map> get visibleItems => items.where((item) => kclipItemIn(item, category)).toList();

  bool _isWeb(Map item) => '${item['preview'] ?? ''}'.contains('· 웹 ·');
  bool _isWebText(Map item) => _isWeb(item) || RegExp(r'^https?://[^\s]+$', caseSensitive: false)
      .hasMatch('${item['preview'] ?? ''}'.trim());
  Future<void> _openWeb(Map item) async {
    final result = await widget.api('kclip', ['open_web', {'id': item['id']}]);
    if (result is Map && result['ok'] == false && mounted) {
      setState(() => message = '${result['message'] ?? '웹 링크를 열지 못했습니다.'}');
    }
  }

  @override
  void initState() {
    super.initState();
    unawaited(_restoreCategory());
    unawaited(_reload());
    unawaited(_windowControl('state'));
  }

  Future<void> _restoreCategory() async {
    final saved = await _categoryPrefs.read();
    if (!mounted || saved == null || !kclipCategories.contains(saved)) return;
    setState(() => category = saved);
  }

  void _selectCategory(String value) {
    setState(() => category = value);
    unawaited(_categoryPrefs.write(value));
  }

  /// 네이티브 앱 창 최대화/복원(desktop_web_ui.window_control). 실패하면 화면 상태를 바꾸지 않는다.
  Future<void> _windowControl(String action) async {
    Object? result;
    try {
      result = await widget.api('window_control', [action]);
    } catch (_) {
      return;
    }
    if (!mounted || result is! Map) return;
    final map = result;
    setState(() {
      if (map['maximized'] is bool) maximized = map['maximized'] as bool;
      if (action != 'state' && map['ok'] == false) {
        message = '${map['message'] ?? '창 크기를 바꾸지 못했습니다.'}';
      }
    });
    widget.onMaximizedChanged?.call(maximized);
  }

  Future<void> _toggleMaximize() => _windowControl('toggle_maximize');

  @override
  void dispose() {
    _previewEntry?.remove();
    _previewEntry = null;
    _debounce?.cancel();
    _memo.dispose();
    unawaited(_setNativeDropTarget('documents'));
    super.dispose();
  }

  Future<Map> _call(String action, [Map<String, Object?>? payload]) async {
    final ffi = _ffi;
    if (ffi != null && const {'list', 'get', 'pin', 'delete'}.contains(action)) {
      try {
        final dbPath = status['db_path'] as String? ??
            '${Platform.environment['KAGENT_DATA'] ?? '${Platform.environment['LOCALAPPDATA'] ?? ''}\\HwpAutoDocFit\\kagent'}\\clip.db';
        final native = ffi.call({
          'action': action == 'get' ? 'detail' : action,
          'db_path': dbPath,
          if (action == 'list') ...{
            'category': const {
              '전체': '전체', '문서': '문서', '그림': '그림', '파일': '파일',
              '폴더': '폴더', '웹': '웹', '화면캡처': '화면캡처',
            }[category] ?? category,
            'query': query,
            'page': payload?['page'] ?? 0,
            'limit': payload?['limit'] ?? 200,
          },
          if (action != 'list') ...?payload,
        });
      if (native['ok'] == true) {
          if (action == 'get') {
            return {
              'ok': true,
              ...((native['item'] as Map?)?.cast<String, Object?>() ?? const {}),
            };
          }
          return native;
        }
      } catch (_) {
        // DLL 누락·저장소 접근 실패는 기존 Python 중계로 자동 대체한다.
      }
    }
    final response = await widget.api('kclip', [action, payload ?? const {}]);
    final map = response is Map
        ? response
        : {'ok': false, 'message': '올바르지 않은 응답입니다.'};
    if (map['ok'] == false && mounted) {
      final failMsg = (map['message'] as String?)?.isNotEmpty == true
          ? map['message'] as String
          : (action == 'enable' ? '몽땅클립보드를 켜지 못했습니다.' : '');
      setState(() => message = failMsg);
    }
    return map;
  }

  Future<void> _reload() async {
    final s = await _call('status');
    try {
      final mode = await widget.api('kclip_window', ['settings_mode', const {}]);
      if (mode is Map && (mode['mode'] == 'native' || mode['mode'] == 'dialog')) {
        settingsMode = mode['mode'] as String;
      }
    } catch (_) {}
    if (!mounted) return;
    setState(() {
      status = s;
      autostart = s['autostart'] == true;
    });
    _ffi ??= widget.ffi ?? KClipFfi.tryOpen(libraryPath: s['ffi_library'] as String?);
          if (running) {
      final list = await _call('list', {
        'limit': 200,
        if (query.isNotEmpty) 'query': query,
      });
      final conf = await _call('settings_get');
      if (!mounted) return;
      setState(() {
        items = [
          for (final i in (list['items'] as List? ?? const [])) i as Map,
        ];
        items.sort(
          (a, b) => (b['pinned'] == true ? 1 : 0).compareTo(
            a['pinned'] == true ? 1 : 0,
          ),
        );
        settings = (conf['settings'] as Map?) ?? const {};
        captureDirs = [for (final d in (conf['capture_dirs'] as List? ?? const [])) if (d is Map) d];
        settingsNotice = '${conf['settings_notice'] ?? ''}';
        recordingHalted = conf['recording_halted'] as bool?;
      });
    }
  }

  Future<Uint8List?> _imageFor(int id) async {
    if (_images.containsKey(id)) return _images[id];
    if (!_loadingImages.add(id)) return null;
    final result = await _call('get', {'id': id});
    Uint8List? bytes;
    try {
      if (result['kind'] == 'image' && result['data'] is String) {
        bytes = base64Decode(result['data'] as String);
      }
    } catch (_) {}
    _loadingImages.remove(id);
    if (!mounted) return bytes;
    setState(() {
      _images[id] = bytes;
      while (_images.length > 24) {
        _images.remove(_images.keys.first);
      }
    });
    return bytes;
  }

  /// 마우스·키보드가 가리키는 항목이 바뀌거나 움직일 때. 그림이 아니거나 null이면 숨긴다.
  void _pointPreview(Map? item, ({double right, double left, double top}) anchor) {
    final target = item == null ? null : kclipPreviewTarget(item);
    _previewAnchor = anchor;
    final cached = target != null && _thumbs[target.key] != null;
    _runPreview(_previewMachine.point(target, cached: cached));
  }

  void _hidePreview() => _runPreview(_previewMachine.hide());

  void _runPreview(KClipPreviewAction action) {
    switch (action) {
      case KClipPreviewAction.nothing:
        break;
      case KClipPreviewAction.hide:
        _previewEntry?.remove();
        _previewEntry = null;
      case KClipPreviewAction.request:
        _previewEntry?.remove();
        _previewEntry = null;
        unawaited(_loadThumb(_previewMachine.target!));
      case KClipPreviewAction.show:
      case KClipPreviewAction.move:
        _showPreview();
    }
  }

  /// 에이전트의 thumb 명령(빠른 목록과 같은 메모리·디스크 캐시). 실패해도 화면 알림은 띄우지 않는다.
  Future<void> _loadThumb(KClipPreviewTarget target) async {
    Uint8List? bytes;
    try {
      final result = await widget.api('kclip', ['thumb', {'id': target.id, 'size': target.size}]);
      if (result is Map && result['ok'] == true && result['png'] is String) {
        bytes = base64Decode(result['png'] as String);
      }
    } catch (_) {}
    if (!mounted) return;
    _thumbs[target.key] = bytes;
    while (_thumbs.length > 40) {
      _thumbs.remove(_thumbs.keys.first);
    }
    _runPreview(_previewMachine.ready(target, ok: bytes != null));
  }

  void _showPreview() {
    final target = _previewMachine.target;
    final bytes = target == null ? null : _thumbs[target.key];
    final anchor = _previewAnchor;
    if (bytes == null || anchor == null) return;
    final entry = OverlayEntry(builder: (context) {
      final screen = MediaQuery.sizeOf(context);
      const box = Size(248, 248);
      final at = kclipPreviewPlace(right: anchor.right, left: anchor.left, top: anchor.top, box: box, screen: screen);
      return Positioned(
        left: at.dx,
        top: at.dy,
        child: IgnorePointer(
          child: Material(
            key: const ValueKey('kclip-preview'),
            elevation: 6,
            color: context.colors.surface,
            shape: RoundedRectangleBorder(side: BorderSide(color: KclipColors.of(context).previewBorder)),
            child: Padding(
              padding: const EdgeInsets.all(4),
              child: ConstrainedBox(
                constraints: BoxConstraints.loose(const Size(240, 240)),
                child: Image.memory(bytes, fit: BoxFit.contain, gaplessPlayback: true),
              ),
            ),
          ),
        ),
      );
    });
    _previewEntry?.remove();
    _previewEntry = entry;
    Overlay.of(context).insert(entry);
  }

  bool _maybeTable(Map item) =>
      item['kind'] == 'text' && '${item['preview'] ?? ''}'.contains('서식 포함');

  Future<void> _checkTable(int id) async {
    if (_tableItems.containsKey(id) || !_checkingTables.add(id)) return;
    var table = false;
    try {
      final result = await widget.api('kclip', ['is_table', {'id': id}]);
      table = result is Map && result['ok'] == true && result['table'] == true;
    } catch (_) {}
    _checkingTables.remove(id);
    if (!mounted) return;
    setState(() => _tableItems[id] = table);
  }

  Future<void> _copyNoShade(Map item) async {
    if (busy) return;
    setState(() => busy = true);
    try {
      final result = await widget.api('kclip', [
        'copy_no_shade',
        {'id': item['id']},
      ]);
      if (!mounted) return;
      setState(() {
        message = '${(result is Map ? result['message'] : null) ?? '음영 없이 복사하지 못했습니다.'}';
      });
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  void _preview(Map item) {
    showDialog<void>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text(_kind(item['kind'])),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(),
            child: const Text('닫기'),
          ),
          FilledButton(
            onPressed: () {
              Navigator.of(context).pop();
              _act('restore', {
                'id': item['id'],
              }, '클립보드에 올렸습니다. Ctrl+V로 붙여넣으세요.');
            },
            child: const Text('다시 복사'),
          ),
        ],
        content: FutureBuilder<Uint8List?>(
          future: item['kind'] == 'image'
              ? _imageFor((item['id'] as num).toInt())
              : Future.value(null),
          builder: (context, snapshot) {
            if (item['kind'] == 'image') {
              if (snapshot.connectionState != ConnectionState.done) {
                return const SizedBox(
                  height: 160,
                  child: Center(child: CircularProgressIndicator()),
                );
              }
              return snapshot.data == null
                  ? const Text('그림을 불러오지 못했습니다.')
                  : Image.memory(snapshot.data!, fit: BoxFit.contain);
            }
            return SingleChildScrollView(
              child: SelectableText('${item['preview'] ?? ''}'),
            );
          },
        ),
      ),
    );
  }

  /// 실제로 상주 프로그램이 떠 있는지 한 번 확인한다(응답이 늦었을 때 '실패'로 단정하지 않기 위해).
  Future<bool> _confirmRunning() async {
    try {
      final s = await _call('status').timeout(const Duration(seconds: 10));
      return s['ok'] != false && s['running'] == true;
    } catch (_) {
      return false;
    }
  }

  String _enableFailure(Map r) {
    final base = (r['message'] as String?)?.isNotEmpty == true
        ? r['message'] as String
        : '몽땅클립보드를 켜지 못했습니다.';
    final diag = r['diagnostic'] ?? r['reason'];
    final phase = r['failed_phase'];
    return '$base${phase != null ? ' (단계: $phase)' : ''}${diag != null ? ' 진단: $diag' : ''}';
  }

  /// 켜기를 '즉시 응답 + 상태 조회'로 진행한다. 성공(또는 이미 실행 중)이면 상태 맵을, 실패하면 null 을 돌려준다.
  /// 실패 사유는 message 에 이미 채워 둔다.
  Future<Map?> _startEnable(Map<String, Object?>? payload) async {
    if (mounted) setState(() { enablePhase = '요청 중'; message = ''; });
    Map result;
    try {
      result = await _call('enable', {...?payload, 'async': true})
          .timeout(const Duration(seconds: 10));
    } on TimeoutException {
      if (await _confirmRunning()) {
        final s = await _call('status');
        return {...s, 'running': true};
      }
      if (mounted) setState(() => message = '켜기 요청에 10초 안에 응답이 없었습니다. 다시 시도해 주세요. 진단: enable request timeout');
      return null;
    } catch (error) {
      if (mounted) setState(() => message = '몽땅클립보드를 켜지 못했습니다. 진단: $error');
      return null;
    }
    if (result['ok'] == false) {
      if (mounted) setState(() => message = _enableFailure(result));
      return null;
    }
    if (result['starting'] != true) return result; // 이전 방식(동기) 응답과 호환
    // 최대 60초(0.3초 × 200회): 단계 이름을 보여 주며 상태를 묻는다. 시간이 지나면 실제 상태를 한 번 더 본다.
    for (var attempt = 0; attempt < 200 && mounted; attempt++) {
      if (mounted) setState(() => enablePhase = '${result['phase'] ?? '진행 중'}');
      await Future<void>.delayed(const Duration(milliseconds: 300));
      Map p;
      try {
        p = await _call('enable_progress').timeout(const Duration(seconds: 10));
      } catch (_) {
        continue; // 한 번의 조회 실패는 다음 조회로 넘긴다.
      }
      if (p['state'] == 'running') {
        result = p;
        continue;
      }
      if (p['ok'] == false) {
        // 실패 직전에도 에이전트가 실제로 떠 있으면 성공으로 본다.
        if (await _confirmRunning()) {
          final s = await _call('status');
          return {...s, 'running': true};
        }
        if (mounted) setState(() => message = _enableFailure(p));
        return null;
      }
      return p;
    }
    if (!mounted) return null;
    if (await _confirmRunning()) {
      final s = await _call('status');
      return {...s, 'running': true};
    }
    setState(() => message =
        '켜는 데 60초가 넘게 걸려 중단했습니다. 마지막 단계: ${result['phase'] ?? '알 수 없음'}. 잠시 뒤 다시 시도해 주세요. 진단: enable poll timeout');
    return null;
  }

  Future<void> _act(
    String action, [
    Map<String, Object?>? payload,
    String? done,
  ]) async {
    if (busy) return;
    setState(() => busy = true);
    try {
      Map result;
      if (action == 'enable') {
        final started = await _startEnable(payload);
        if (started == null) return;
        result = started;
      } else {
        try {
          result = await _call(action, payload).timeout(const Duration(seconds: 30));
        } on TimeoutException {
          if (mounted) setState(() => message = '요청 응답이 30초 안에 오지 않았습니다. 진단: $action timeout');
          return;
        } catch (error) {
          if (mounted) setState(() => message = '요청을 처리하지 못했습니다. 진단: $error');
          return;
        }
      }
      if (result['ok'] == false) return;
      if (action == 'enable') {
        if (result['running'] == true && mounted) {
          setState(() {
            status = result;
            autostart = result['autostart'] == true;
          });
        }
        // 상주 프로그램이 처음 뜰 때는 1.5초보다 오래 걸릴 수 있어 최대 10초까지 기다린다.
        for (var attempt = 0; attempt < 200; attempt++) {
          await _reload();
          if (result['running'] == true && !running && mounted) {
            setState(() => status = {...status, 'running': true});
          }
          if (running || !mounted) break;
          await Future<void>.delayed(const Duration(milliseconds: 50));
        }
        if (mounted) {
          if (running || result['running'] == true) {
            if (!running) setState(() => status = {...status, 'running': true});
            ScaffoldMessenger.maybeOf(context)?.showSnackBar(const SnackBar(content: Text('몽땅클립보드를 켰습니다.')));
            widget.onClose?.call();
            return;
          }
          setState(() => message = '몽땅클립보드 상주 프로그램을 시작하지 못했습니다.');
        }
      } else {
        if (result['ok'] != false && done != null && mounted) {
          setState(() => message = done);
        }
        await _reload();
      }
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> _convertExcel() async {
    if (busy) return;
    setState(() => busy = true);
    try {
      final result = await widget.api('excel_table', ['paste_clean', const {}]);
      if (!mounted) return;
      setState(() {
        if (result is Map && result['ok'] == true) {
          final counts = (result['cleaned'] as Map?) ?? const {};
            message = '${result['rows']}행 × ${result['cols']}열 표 구조·내용 유지, 배경 음영 제거 · 공백 ${counts['spaces'] ?? 0}, 기호 ${counts['symbols'] ?? 0} 정리. 한/글에서 Ctrl+V';
        } else {
          message =
              '${(result is Map ? result['message'] : null) ?? '클립보드에서 엑셀 표를 찾지 못했습니다.'}';
        }
      });
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> _addMemo() async {
    final text = _memo.text.trim();
    if (text.isEmpty || busy) return;
    await _act('add_text', {'text': text}, '메모를 클립보드 항목에 추가했습니다.');
    if (message.startsWith('메모를')) _memo.clear();
  }

  Future<void> _setNativeDropTarget(String target) async {
    try {
      await widget.api('set_drop_target', [target]);
    } catch (_) {}
  }

  Future<void> _confirmClearAll() async {
    final pinnedCount = items.where((i) => i['pinned'] == true).length;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        content: Text(
          pinnedCount > 0
              ? '고정한 항목 $pinnedCount개는 남고 나머지를 지웁니다.\n고정을 풀면 다음에 지워집니다.'
              : '고정한 항목은 남고 나머지를 지웁니다.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(false),
            child: const Text('취소'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(context).pop(true),
            child: const Text('지우기'),
          ),
        ],
      ),
    );
    if (confirmed == true && mounted) {
      await _act('clear', {'keep_pinned': true}, '고정하지 않은 항목을 지웠습니다.');
    }
  }

  String _kind(Object? kind) => switch (kind) {
    'text' => '글',
    'image' => '그림',
    'files' => '파일',
    _ => '?',
  };

  IconData _kindIcon(Object? kind) => switch (kind) {
    'image' => Icons.image_outlined,
    'files' => Icons.insert_drive_file_outlined,
    _ => Icons.notes,
  };

  Widget _off(BuildContext context) {
    final available = status['available'] != false;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: [
        Text('${status['consent'] ?? ''}'),
        const SizedBox(height: 12),
        const Text(
          '켜면 작은 상주 프로그램이 따로 실행됩니다(약 0.6MB, 메모리 2MB 안팎, 쉴 때 CPU 0%). '
          '아무 창에서나 Ctrl+Shift+V를 누르면 퀵몽땅클립보드가 바로 뜨고, 숫자나 Enter로 고르면 그 자리에 붙여넣습니다.',
          style: TextStyle(fontSize: 12),
        ),
        CheckboxListTile(
          key: const ValueKey('kclip-consent'),
          contentPadding: EdgeInsets.zero,
          value: consent,
          onChanged: (v) => setState(() => consent = v == true),
          title: const Text('위 안내를 읽었고 기록에 동의합니다'),
        ),
        CheckboxListTile(
          key: const ValueKey('kclip-autostart'),
          contentPadding: EdgeInsets.zero,
          value: autostart,
          onChanged: (v) => setState(() => autostart = v == true),
          title: const Text('Windows에 로그인하면 자동으로 켜기(30초 뒤)'),
        ),
        const SizedBox(height: 2),
        if (!available)
          Text(
            '이 버전에는 몽땅클립보드 프로그램이 들어 있지 않습니다.',
            style: TextStyle(color: Theme.of(context).colorScheme.error),
          ),
        FilledButton.icon(
          key: const ValueKey('kclip-enable'),
          onPressed: consent && available && !busy
              ? () => _act('enable', {
                  'consent': true,
                  'autostart': autostart,
                }, '몽땅클립보드를 켰습니다.')
              : null,
          icon: busy
              ? const SizedBox(
                  key: ValueKey('kclip-enable-progress'),
                  width: 18,
                  height: 18,
                  child: CircularProgressIndicator(strokeWidth: 2),
                )
              : const Icon(Icons.power_settings_new),
          label: Text(busy
              ? (enablePhase.isEmpty ? '켜는 중…' : '켜는 중… ($enablePhase)')
              : '몽땅클립보드 켜기'),
        ),
      ],
    );
  }

  Widget _settings(BuildContext context) {
    Widget number(String key, String label, List<int> choices) =>
        DropdownButton<int>(
          value: choices.contains((settings[key] as num?)?.toInt())
              ? (settings[key] as num).toInt()
              : null,
          hint: Text('${settings[key] ?? ''}'),
          items: [
            for (final c in choices)
              DropdownMenuItem(value: c, child: Text('$label $c')),
          ],
          onChanged: (v) => _act('settings_set', {
            'settings': {key: v},
          }),
        );
    return Wrap(
      spacing: 12,
      crossAxisAlignment: WrapCrossAlignment.center,
      children: [
        DropdownButton<String>(
          key: const ValueKey('kclip-settings-window-mode'),
          value: settingsMode,
          items: const [
            DropdownMenuItem(value: 'dialog', child: Text('설정 창: 앱 대화상자')),
            DropdownMenuItem(value: 'native', child: Text('설정 창: Windows 창')),
          ],
          onChanged: (mode) async {
            if (mode == null) return;
            final saved = await widget.api('kclip_window', ['settings_mode', {'value': mode}]);
            if (!mounted || saved is! Map || saved['ok'] != true) return;
            setState(() => settingsMode = mode);
            if (mode == 'native') {
              final opened = await widget.api('kclip_window', ['open_settings', const {}]);
              if (opened is Map && opened['ok'] == false) {
                setState(() => message = '${opened['message'] ?? 'Windows 설정 창을 열지 못했습니다.'}');
              }
            }
          },
        ),
        SizedBox(
          width: 300,
          child: CheckboxListTile(
            key: const ValueKey('kclip-autostart-running'),
            contentPadding: EdgeInsets.zero,
            value: autostart,
            onChanged: busy
                ? null
                : (value) async {
                    final result = await _call('autostart', {
                      'enabled': value == true,
                    });
                    if (mounted && result['ok'] != false) {
                      setState(() {
                        status = result;
                        autostart = result['autostart'] == true;
                      });
                    }
                  },
            title: const Text('Windows 로그인 시 자동 실행'),
          ),
        ),
        number('max_items', '보관 개수', const [20, 50, 100, 200, 500, 1000]),
        number('max_total_mb', '최대 MB', const [50, 100, 200, 500, 1000]),
        number('max_age_days', '보관 일', const [7, 30, 90, 365]),
        Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Switch(
              key: const ValueKey('kclip-sticky-popup'),
              value: settings['sticky_popup'] == true,
              onChanged: (v) => _act('settings_set', {
                'settings': {'sticky_popup': v},
              }),
            ),
            const Text('스티커 메모처럼 화면에 유지'),
          ],
        ),
        Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Switch(
              key: const ValueKey('kclip-always-on-top'),
              value: settings['always_on_top'] != false,
              onChanged: (v) => _act('settings_set', {
                'settings': {'always_on_top': v},
              }),
            ),
            const Text('항상 위'),
          ],
        ),
        Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Switch(
              value: settings['auto_paste'] != false,
              onChanged: (v) => _act('settings_set', {
                'settings': {'auto_paste': v},
              }),
            ),
            const Text('고르면 바로 붙여넣기'),
          ],
        ),
        Tooltip(
          message: '엑셀에서 복사한 표를 고르면 숫자 앞 공백·빈 칸·열 너비·칸 여백을 정리해 붙입니다. '
              '앱이 꺼져 있으면 원래대로 붙습니다.',
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              Switch(
                key: const ValueKey('kclip-excel-target'),
                value: settings['excel_target_paste'] != false,
                onChanged: (v) => _act('settings_set', {
                  'settings': {'excel_target_paste': v},
                }),
              ),
              // 좁은 스티커 창(최소 폭)에서도 넘치지 않게 글자는 줄을 바꾼다.
              const Flexible(child: Text('엑셀 표는 목표 결과로 붙이기')),
            ],
          ),
        ),
        Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Switch(
              key: const ValueKey('kclip-preview-images'),
              value: settings['preview_images'] != false,
              onChanged: (v) => _act('settings_set', {
                'settings': {'preview_images': v},
              }),
            ),
            const Text('그림 미리보기'),
          ],
        ),
      ],
    );
  }

  /// 화면캡처 폴더 자동 인식: 전체 켜기와 폴더별 끄기(capture_dirs_off, 소문자 경로).
  Widget _captureFolders(BuildContext context) {
    final allOn = settings['watch_screenshots'] != false;
    final off = [for (final p in (settings['capture_dirs_off'] as List? ?? const [])) '$p'.toLowerCase()];
    String stateText(Object? state) => switch (state) {
      'watching' => '감시 중',
      'off' => '끔',
      'paused' => '일시정지',
      'all_off' => '전체 꺼짐',
      _ => '',
    };
    return Column(
      key: const ValueKey('kclip-capture-dirs'),
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: [
        Row(mainAxisSize: MainAxisSize.min, children: [
          Switch(
            key: const ValueKey('kclip-capture-all'),
            value: allOn,
            onChanged: (v) => _act('settings_set', {'settings': {'watch_screenshots': v}}),
          ),
          const Flexible(child: Text('화면캡처 폴더 자동 인식(새 캡처 그림을 경로로 기록)')),
        ]),
        if (captureDirs.isEmpty)
          const Padding(
            padding: EdgeInsets.only(left: 12, bottom: 4),
            child: Text('찾은 화면캡처 폴더가 없습니다.', style: TextStyle(fontSize: 12)),
          ),
        for (final d in captureDirs)
          Padding(
            padding: const EdgeInsets.only(left: 12),
            child: Row(mainAxisSize: MainAxisSize.min, children: [
              Checkbox(
                key: ValueKey('kclip-capture-dir-${d['path']}'),
                value: !off.contains('${d['path']}'.toLowerCase()),
                onChanged: allOn
                    ? (v) {
                        final path = '${d['path']}'.toLowerCase();
                        final next = [...off.where((p) => p != path), if (v != true) path];
                        _act('settings_set', {'settings': {'capture_dirs_off': next}});
                      }
                    : null,
              ),
              Flexible(
                child: Tooltip(
                  message: '${d['path']}',
                  child: Text('${d['label']} · ${stateText(d['state'])}\n${d['path']}',
                      style: const TextStyle(fontSize: 12), overflow: TextOverflow.ellipsis, maxLines: 2),
                ),
              ),
            ]),
          ),
      ],
    );
  }

  Widget _on(BuildContext context) {
    final paused = agent['paused'] == true;
    final halted = recordingHalted ?? agent['recording_halted'] == true;
    final notice = settingsNotice.isNotEmpty || !halted
        ? settingsNotice
        : '설정을 읽지 못해 기록을 멈췄습니다. settings.json 을 고치거나 지우세요.';
    final hotkeyOk = agent['hotkey_ok'] != false;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Wrap(
          spacing: 8,
          runSpacing: 8,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            Chip(
              avatar: Icon(
                halted
                    ? Icons.error_outline
                    : paused ? Icons.pause_circle_outline : Icons.fiber_manual_record,
                size: 16,
                color: halted
                    ? Theme.of(context).colorScheme.error
                    : paused ? null : KclipColors.of(context).recording,
              ),
              label: Text(
                halted ? '기록 멈춤' : paused ? '일시정지' : '기록 중 · ${agent['items'] ?? items.length}개',
              ),
            ),
            Tooltip(
              message: hotkeyOk
                  ? '아무 창에서나 누르면 퀵몽땅클립보드가 뜹니다'
                  : '다른 프로그램이 이 단축키를 쓰고 있습니다',
              child: Chip(
                label: Text(
                  '${agent['hotkey'] ?? 'Ctrl+Shift+V'}${hotkeyOk ? '' : ' (사용 불가)'}',
                ),
              ),
            ),
            OutlinedButton(
              onPressed: busy ? null : () => _act(paused ? 'resume' : 'pause'),
              child: Text(paused ? '다시 기록' : '일시정지'),
            ),
            PopupMenuButton<int>(
              tooltip: '일시정지 시간',
              onSelected: (minutes) => _act('pause', {'minutes': minutes}),
              itemBuilder: (_) => const [
                PopupMenuItem(value: 30, child: Text('30분')),
                PopupMenuItem(value: 60, child: Text('1시간')),
              ],
              child: const Padding(
                padding: EdgeInsets.all(8),
                child: Text('일시정지 시간'),
              ),
            ),
            Tooltip(
              message: '고정한 항목은 유지됩니다.',
              child: OutlinedButton(
                key: const ValueKey('kclip-clear-all'),
                onPressed: busy ? null : _confirmClearAll,
                child: const Text('모두 지우기'),
              ),
            ),
            TextButton(
              key: const ValueKey('kclip-disable'),
              onPressed: busy
                  ? null
                  : () => _act('disable', null, '몽땅클립보드를 껐습니다.'),
              child: const Text('끄기'),
            ),
          ],
        ),
        if (notice.isNotEmpty)
          Text(notice, key: const ValueKey('kclip-settings-notice'),
              style: TextStyle(color: Theme.of(context).colorScheme.error)),
        const SizedBox(height: 4),
        if (!hotkeyMode) _settings(context),
        if (!hotkeyMode) _captureFolders(context),
        Wrap(spacing: 8, crossAxisAlignment: WrapCrossAlignment.center, children: [
          FilledButton.icon(
            key: const ValueKey('kclip-excel-table'),
            onPressed: busy ? null : _convertExcel,
            icon: const Icon(Icons.table_view),
            label: const Text('엑셀 표를 한/글 표로'),
          ),
        ]),
        Wrap(alignment: WrapAlignment.spaceBetween, crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            Wrap(spacing: 2, children: [for (final c in kclipCategories)
              TextButton(key: ValueKey('kclip-category-$c'), onPressed: () => _selectCategory(c),
                style: TextButton.styleFrom(padding: const EdgeInsets.symmetric(horizontal: 7)),
                child: Text(c, style: TextStyle(fontWeight: category == c ? FontWeight.bold : null))) ]),
            SizedBox(width: 210, child: TextField(
              decoration: const InputDecoration(prefixIcon: Icon(Icons.search), hintText: kclipSearchLabel, isDense: true),
              onChanged: (v) { query = v.trim(); _debounce?.cancel(); _debounce = Timer(const Duration(milliseconds: 200), () => unawaited(_reload())); },
            )),
          ],
        ),
        const SizedBox(height: 4),
        SizedBox(
          height: 220,
          child: visibleItems.isEmpty
              ? const Center(child: Text('기록된 항목이 없습니다.'))
              : ListView.builder(
              itemCount: visibleItems.length,
                  itemBuilder: (context, index) {
                    final item = visibleItems[index];
                    final pinned = item['pinned'] == true;
                    final id = (item['id'] as num).toInt();
                    final thumb = item['kind'] == 'image' ? _images[id] : null;
                    if (item['kind'] == 'image' &&
                        !_images.containsKey(id) &&
                        !_loadingImages.contains(id)) {
                      WidgetsBinding.instance.addPostFrameCallback((_) {
                        if (mounted) unawaited(_imageFor(id));
                      });
                    }
                    if (_maybeTable(item) && !_tableItems.containsKey(id)) {
                      WidgetsBinding.instance.addPostFrameCallback((_) {
                        if (mounted) unawaited(_checkTable(id));
                      });
                    }
                    final tile = GestureDetector(
                      onDoubleTap: _isWebText(item) ? () => unawaited(_openWeb(item)) : null,
                      child: ListTile(
                      key: ValueKey('kclip-item-${item['id']}'),
                      dense: true,
                      leading: Tooltip(
                        message: _kind(item['kind']),
                        child: thumb == null
                            ? Icon(_kindIcon(item['kind']))
                            : Image.memory(
                                thumb,
                                width: 48,
                                height: 48,
                                fit: BoxFit.cover,
                              ),
                      ),
                      title: Text(
                        '${item['preview'] ?? ''}',
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                      ),
                      onTap: () => _preview(item),
                      trailing: Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          if (_tableItems[id] == true)
                            PopupMenuButton<String>(
                              key: ValueKey('kclip-item-menu-$id'),
                              tooltip: '표 항목 메뉴',
                              icon: const Icon(Icons.more_vert),
                              onSelected: (value) {
                                if (value == 'no_shade') {
                                  unawaited(_copyNoShade(item));
                                }
                              },
                              itemBuilder: (context) => const [
                                PopupMenuItem(
                                  value: 'no_shade',
                                  child: Text('음영 없이 복사'),
                                ),
                              ],
                            ),
                          IconButton(
                            tooltip: pinned ? '고정 풀기' : '고정(지워지지 않음)',
                            onPressed: () => _act('pin', {
                              'id': item['id'],
                              'pinned': !pinned,
                            }),
                            icon: Icon(
                              pinned ? Icons.push_pin : Icons.push_pin_outlined,
                            ),
                          ),
                          IconButton(
                            tooltip: '지우기',
                            onPressed: () => _act('delete', {'id': item['id']}),
                            icon: const Icon(Icons.delete_outline),
                          ),
                        ],
                      ),
                      ),
                    );
                    // 그림 미리보기: 마우스는 커서 옆, 키보드 포커스는 그 줄 오른쪽(자리가 없으면 왼쪽).
                    return MouseRegion(
                      onHover: (e) => _pointPreview(item,
                          (right: e.position.dx + 4, left: e.position.dx - 4, top: e.position.dy + 16)),
                      onExit: (_) => _hidePreview(),
                      child: Builder(builder: (tileContext) => Focus(
                        canRequestFocus: false,
                        skipTraversal: true,
                        onFocusChange: (focused) {
                          final box = tileContext.findRenderObject();
                          if (!focused || box is! RenderBox || !box.hasSize) {
                            if (!focused) _hidePreview();
                            return;
                          }
                          final origin = box.localToGlobal(Offset.zero);
                          _pointPreview(item,
                              (right: origin.dx + box.size.width, left: origin.dx, top: origin.dy));
                        },
                        child: tile,
                      )),
                    );
                  },
                ),
        ),
      ],
    );
  }

  bool get _top => widget.onAlwaysOnTopChanged != null
      ? widget.alwaysOnTop == true
      : isTop;

  void _toggleTop() {
    final callback = widget.onAlwaysOnTopChanged;
    if (callback != null) {
      callback(!_top);
    } else {
      setState(() => isTop = !isTop);
    }
  }

  @override
  Widget build(BuildContext context) {
    if (hotkeyMode) unawaited(_setNativeDropTarget('kclip'));
    final draggable = widget.onHeaderDragUpdate != null;
    return Padding(
      padding: EdgeInsets.zero,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          GestureDetector(
            key: const ValueKey('kclip-header'),
            behavior: HitTestBehavior.opaque,
            onPanUpdate: widget.onHeaderDragUpdate,
            onPanEnd: widget.onHeaderDragEnd,
            child: MouseRegion(
              cursor: draggable ? SystemMouseCursors.move : MouseCursor.defer,
              child: Container(
            padding: const EdgeInsets.fromLTRB(6, 2, 2, 2),
            decoration: BoxDecoration(
              color: Theme.of(context).colorScheme.surfaceContainerHighest,
              border: Border(
                bottom: BorderSide(
                  color: Theme.of(context).colorScheme.outlineVariant,
                ),
              ),
            ),
            child: Row(
              children: [
                if (draggable)
                  const Padding(
                    padding: EdgeInsets.only(left: 4),
                    child: Text('몽땅클립보드', style: TextStyle(fontWeight: FontWeight.w600)),
                  ),
                const Spacer(),
                IconButton(
                  key: const ValueKey('kclip-always-on-top-toggle'),
                  tooltip: _top ? '항상 위 해제' : '항상 위',
                  onPressed: _toggleTop,
                  icon: Icon(_top ? Icons.push_pin : Icons.push_pin_outlined),
                ),
                IconButton(
                  tooltip: minimized ? '창 펼치기' : '최소화',
                  onPressed: () => setState(() => minimized = !minimized),
                  icon: Icon(minimized ? Icons.expand_more : Icons.minimize),
                ),
                IconButton(
                  key: const ValueKey('kclip-maximize'),
                  tooltip: maximized ? '이전 크기로 복원' : '최대화',
                  onPressed: _toggleMaximize,
                  icon: Icon(maximized ? Icons.filter_none : Icons.crop_square),
                ),
                IconButton(
                  key: const ValueKey('kclip-close'),
                  tooltip: '닫기',
                  onPressed: widget.onClose ?? () => Navigator.of(context).maybePop(),
                  icon: const Icon(Icons.close),
                ),
              ],
            ),
          ),
            ),
          ),
          if (!minimized)
        Expanded(
              child: SingleChildScrollView(
                child: Padding(
                  padding: const EdgeInsets.all(18),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      if (hotkeyMode) const SizedBox(height: 8),
                      if (hotkeyMode) TextField(
                        key: const ValueKey('kclip-memo'),
                        controller: _memo,
                        minLines: 1,
                        maxLines: 3,
                        decoration: InputDecoration(
                          labelText: '메모 작성',
                          hintText: '내용을 입력하고 추가를 누르세요',
                          suffixIcon: IconButton(
                            tooltip: '메모 추가',
                            onPressed: busy ? null : _addMemo,
                            icon: const Icon(Icons.add),
                          ),
                        ),
                        onSubmitted: (_) => _addMemo(),
                      ),
                      if (hotkeyMode) const SizedBox(height: 8),
                      if (hotkeyMode)
                      Container(
                          key: const ValueKey('kclip-drop-zone'),
                          padding: const EdgeInsets.symmetric(
                            vertical: 10,
                            horizontal: 12,
                          ),
                          decoration: BoxDecoration(
                            color: Theme.of(context).colorScheme.surfaceContainerHighest,
                            borderRadius: BorderRadius.circular(8),
                            border: Border.all(
                              color: Theme.of(context).colorScheme.outlineVariant,
                            ),
                          ),
                          child: const Row(
                            children: [
                              Icon(Icons.file_download_outlined),
                              SizedBox(width: 8),
                              Expanded(
                                child: Text('파일·폴더·이미지·웹 링크를 여기에 끌어 놓으세요'),
                              ),
                            ],
                          ),
                      ),
                      const SizedBox(height: 8),
                      if (status.isEmpty)
                        const Center(child: CircularProgressIndicator())
                      else if (running)
                        _on(context)
                      else
                        _off(context),
                      if (message.isNotEmpty)
                        Padding(
                          padding: const EdgeInsets.only(top: 8),
                          child: Text(
                            message,
                            key: const ValueKey('kclip-message'),
                          ),
                        ),
                    ],
                  ),
                ),
              ),
            ),
        ],
      ),
    );
  }
}
