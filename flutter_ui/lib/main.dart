import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math' as math;
import 'package:flutter/foundation.dart' show kIsWeb, listEquals;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'app/conversion_tab.dart';
import 'app/document_artwork.dart';
import 'app/lifecycle_redraw.dart';
import 'app/rename_format_dialog.dart';

import 'bridge.dart' as bridge;
import 'core/api/abbreviation_api.dart';
import 'core/close_guards.dart';
import 'core/theme/app_theme.dart';
import 'core/drop_events.dart';
import 'core/window_focus_stub.dart'
    if (dart.library.js_interop) 'core/window_focus_web.dart';
import 'features/preview/option_images.dart';
import 'features/abbreviations/abbreviation_manager.dart';
import 'features/formats/table_template_panel.dart';
import 'features/formats/profile_editor.dart';
import 'features/tools/document_tools_workspace.dart';
import 'features/tools/backend_dialog.dart';
import 'features/conversion/conversion_workspace.dart';
import 'features/conversion/floating_format_picker.dart';
import 'features/conversion/merge_order_dialog.dart';
import 'features/progress/live_progress.dart';
import 'features/settings/settings_dialog.dart';
import 'features/settings/settings_ui_gate.dart';
import 'features/settings/update_panel.dart';
import 'features/stages/stage_board.dart';
import 'features/workspace/workspace_adapters.dart';
import 'features/workspace/tab_navigation_shell.dart';
import 'features/search_compare/search_compare_screen.dart';
import 'features/workspace/sidebar_menu_settings.dart';
import 'features/workspace/dock_mode_controller.dart';
import 'features/workspace/tab_open_events.dart';
import 'features/common/file_handoff.dart';
import 'features/kclip/kclip_dialog.dart';
import 'features/workspace/quick_action_bar.dart';

export 'core/api/abbreviation_api.dart' show ApiCall;

void main() => runApp(const LifecycleRedraw(child: DocFitApp()));

/// 문서편집 작업 화면에만 쓰는 색(AppColors에 맞는 토큰이 없는 것, DARK1 2026-11-13).
/// 라이트 값은 예전 하드코딩 값 그대로, 다크 값은 AppColors.dark 바탕 위 4.5:1 이상,
/// 고대비는 AppColors 토큰(시스템 색)으로 대체한다.
@immutable
class _ShellColors {
  const _ShellColors({
    required this.faint,
    required this.barrier,
    required this.pickerSurface,
    required this.panelBorder,
    required this.panelShadow,
    required this.notice,
    required this.tabSelected,
    required this.stepNumber,
    required this.stepLabel,
    required this.note,
    required this.hwpBadge,
    required this.onHwpBadge,
    required this.welcomeStart,
    required this.welcomeEnd,
    required this.welcomeText,
    required this.dropBorder,
    required this.track,
    required this.dangerFill,
    required this.strongText,
    required this.failText,
    required this.errorSoft,
  });

  /// 흐린 설명 글자(#8b98ad).
  final Color faint;
  /// 포맷 선택 창 뒤 가림막.
  final Color barrier;
  /// 포맷 선택 창 바탕.
  final Color pickerSurface;
  /// 카드 테두리·사이드바 구분선.
  final Color panelBorder;
  final Color panelShadow;
  /// 연결 오류 띠 바탕.
  final Color notice;
  /// 좁은 창 상단 탭 선택 바탕.
  final Color tabSelected;
  /// 사이드바 단계 번호·이름.
  final Color stepNumber;
  final Color stepLabel;
  /// 안내 보조 글자(#738299).
  final Color note;
  /// HWP 확장자 표시 바탕과 글자.
  final Color hwpBadge;
  final Color onHwpBadge;
  /// 첫 화면 안내 그라데이션과 글자.
  final Color welcomeStart;
  final Color welcomeEnd;
  final Color welcomeText;
  /// 서식 끌어놓기 영역 테두리.
  final Color dropBorder;
  /// 진행 막대 바탕·대기 단계 원 바탕.
  final Color track;
  /// 삭제·오류 단추와 알림 바탕(그 위 글자는 테마 기본 글자색).
  final Color dangerFill;
  /// 절약 안내 진한 글자.
  final Color strongText;
  /// 실패·불일치 글자.
  final Color failText;
  /// 비교 오류 띠 바탕.
  final Color errorSoft;

  static const light = _ShellColors(
    faint: Color(0xff8b98ad),
    barrier: Color(0x480f172a),
    pickerSurface: Color(0xfff6f7fc),
    panelBorder: Color(0xffe8edf4),
    panelShadow: Color(0x050f172a),
    notice: Color(0xfffff1da),
    tabSelected: Color(0xffe4edff),
    stepNumber: Color(0xffa5afbd),
    stepLabel: Color(0xff66748a),
    note: Color(0xff738299),
    hwpBadge: Color(0xfffff4e5),
    onHwpBadge: Color(0xffb45309),
    welcomeStart: Color(0xffeaf0ff),
    welcomeEnd: Color(0xffedf8f5),
    welcomeText: Color(0xff4b5f7c),
    dropBorder: Color(0xff93c5fd),
    track: Color(0xffedf2f7),
    dangerFill: Color(0xffdc2626),
    strongText: Color(0xff111827),
    failText: Color(0xffb42318),
    errorSoft: Color(0xfffee2e2),
  );

  static const dark = _ShellColors(
    faint: Color(0xff8e9bad),
    barrier: Color(0x99000000),
    pickerSurface: Color(0xff1b222c),
    panelBorder: Color(0xff2e3846),
    panelShadow: Color(0x33000000),
    notice: Color(0xff3a2e14),
    tabSelected: Color(0xff1d2d4a),
    stepNumber: Color(0xff8e9bad),
    stepLabel: Color(0xffb4c0cf),
    note: Color(0xff9eabbb),
    hwpBadge: Color(0xff3a2e14),
    onHwpBadge: Color(0xfff0b94a),
    welcomeStart: Color(0xff1c2a44),
    welcomeEnd: Color(0xff16302c),
    welcomeText: Color(0xffcbd5e1),
    dropBorder: Color(0xff4a6fae),
    track: Color(0xff2e3846),
    // 다크 테마 단추·알림 글자는 어두운 색이라 밝은 빨강 바탕을 쓴다.
    dangerFill: Color(0xffff7b7b),
    strongText: Color(0xfff1f5f9),
    failText: Color(0xffff9c9c),
    errorSoft: Color(0xff3a1d20),
  );

  factory _ShellColors.highContrast(AppColors c) => _ShellColors(
    faint: c.faint,
    barrier: c.scrim,
    pickerSurface: c.surface,
    panelBorder: c.line,
    panelShadow: c.shadow,
    notice: c.surfaceSubtle,
    tabSelected: c.surfaceSubtle,
    stepNumber: c.faint,
    stepLabel: c.text,
    note: c.muted,
    hwpBadge: c.surfaceSubtle,
    onHwpBadge: c.text,
    welcomeStart: c.surface,
    welcomeEnd: c.surface,
    welcomeText: c.text,
    dropBorder: c.line,
    track: c.surfaceSubtle,
    dangerFill: c.accentFill,
    strongText: c.textStrong,
    failText: c.danger,
    errorSoft: c.dangerSoft,
  );

  static _ShellColors of(BuildContext context) {
    final c = context.colors;
    if (c.highContrast) return _ShellColors.highContrast(c);
    return c.isDark ? dark : light;
  }
}

class DocFitApp extends StatelessWidget {
  const DocFitApp({
    super.key,
    this.api = bridge.callApi,
    this.useIntegratedShell = true,
    this.soloTab,
  });
  final ApiCall api;
  final bool useIntegratedShell;

  /// 전용 창의 화면 번호. 보통은 주소에서 읽는다(시험에서만 직접 준다).
  final int? soloTab;
  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: appThemeListenable(),
    builder: (context, _) {
      // 고대비가 켜져 있으면 Flutter가 highContrast(Dark)Theme을 고른다(시스템 색 우선).
      final highContrast = highContrastAppTheme();
      // BENCHEV3: 퀵몽땅검색 메뉴가 여는 '검색 성능 비교' 전용 창(#screen=17, 탭이 아님).
      final compareOnly = soloTab == null && isSearchCompareScreen(Uri.base);
      final solo = compareOnly ? kSearchCompareScreen : (soloTab ?? soloTabFrom(Uri.base));
      final Widget home = compareOnly
          ? SearchCompareScreen(api: api)
          : useIntegratedShell
          ? _IntegratedHome(api: api, soloTab: solo)
          : Workspace(api: api);
      return MaterialApp(
        // 전용 창의 주소 조각(#screen=N)은 화면 경로가 아니므로 첫 경로로 해석하지 않는다.
        // home 과 onGenerateInitialRoutes 는 함께 줄 수 없다(디버그 단언).
        onGenerateInitialRoutes: solo == null ? null : (_) => [MaterialPageRoute<void>(builder: (_) => home)],
        onGenerateRoute: solo == null ? null : (_) => MaterialPageRoute<void>(builder: (_) => home),
        title: '한글편집 후처리',
        debugShowCheckedModeBanner: false,
        theme: lightAppTheme,
        darkTheme: darkAppTheme,
        highContrastTheme: highContrast,
        highContrastDarkTheme: highContrast,
        themeMode: appThemeChoice.value.mode,
        home: solo == null ? home : null,
      );
    },
  );
}

/// 6탭 작업 공간. 파일변환 탭은 문서편집 화면의 '파일 변환' 흐름(키패드 포맷 선택 → 진행 → 4. 결과 확인)을
/// 그대로 쓰고, 탭에는 파일을 놓는 영역만 둔다(2026-10-29 사용자 요청, 2.0.2).
/// 파일변환 탭: 문서편집 상태(_WorkspaceState)를 읽어 3단 화면을 그린다. 처음에는 상태가 만들어지길 기다린다.

class _IntegratedHome extends StatefulWidget {
  const _IntegratedHome({required this.api, this.soloTab});
  final ApiCall api;
  final int? soloTab;
  @override
  State<_IntegratedHome> createState() => _IntegratedHomeState();
}

class _IntegratedHomeState extends State<_IntegratedHome> {
  final savedSidebarExpanded = ValueNotifier<bool?>(null);
  final workspace = GlobalKey<_WorkspaceState>();
  int lastTab = 0;
  bool developerMode = false;
  void Function()? _stopPhotoEditEvent;
  List<void Function()> _stopTabOpenEvents = const [];
  List<void Function()> _stopTabCloseEvents = const [];

  /// 전용 창이 파일(5 는 붙여넣기 요청)을 받는 화면.
  static const _receivingScreens = {0, 5, 10, 11, 12, 13};
  Timer? _handoffTimer;
  bool _taking = false;

  /// 이 창의 수신함을 비워 앱 안 보내기와 같은 길([_sendFiles])로 넘긴다.
  /// 받을 준비가 안 됐으면(상태를 아직 못 읽음·작업 중·닫는 중) 가져가지 않는다: 요청은 남아 있다.
  Future<void> _takeHandoff() async {
    final solo = widget.soloTab!;
    final host = workspace.currentState;
    if (_taking || host == null || host.appClosing) return;
    if ((solo == 0 || solo == kTabFileConversion) && host.locked) return;
    _taking = true;
    try {
      final raw = await widget.api('handoff', [
        {'action': 'take'},
      ]);
      final data = raw is Map ? raw['data'] : null;
      if (!mounted || data is! Map) return;
      if (data['photo_paste'] == true) photoPasteTrigger.value++;
      final paths = [for (final p in data['paths'] as List? ?? const []) '$p'];
      final rejected = (data['rejected'] as num?)?.toInt() ?? 0;
      String? message;
      if (paths.isNotEmpty) {
        final target = switch (solo) {
          0 => FileTarget.documentEditor,
          kTabFileConversion => FileTarget.conversion,
          kTabPdfEdit => FileTarget.pdfEdit,
          12 => FileTarget.virtualFolder,
          _ => FileTarget.notebook,
        };
        message = await _sendFiles(target, paths);
      }
      if (rejected > 0) {
        message = [?message, '넣을 수 없는 파일 $rejected개는 뺐습니다.'].join(' ');
      }
      if (message != null && mounted) {
        ScaffoldMessenger.maybeOf(context)?.showSnackBar(SnackBar(content: Text(message)));
      }
    } catch (_) {
      // 앱 연결이 아직이면 다음 차례에 다시 본다.
    } finally {
      _taking = false;
    }
  }

  @override
  void initState() {
    super.initState();
    if (_receivingScreens.contains(widget.soloTab)) {
      _handoffTimer = Timer.periodic(const Duration(milliseconds: 700), (_) => unawaited(_takeHandoff()));
    }
    unawaited(widget.api('get_state', []).then((value) {
      if (!mounted || value is! Map) return;
      // 전용 창은 저장된 하단 Dock 방식을 되살리지 않는다.
      if (widget.soloTab == null) {
        unawaited(DockModeController(
          api: widget.api,
          runtime: ProcessDockRuntime(widget.api),
          showSidebar: () async { sidebarModeVisible.value = true; },
          hideSidebar: () async { sidebarModeVisible.value = false; },
        ).restore(value['menu_display_mode'] as String?));
      }
      setState(() {
        developerMode = value['developer_mode'] == true;
      });
      appThemeChoice.value = AppThemeChoice.parse(value['theme_mode']);
      hiddenTabsNotifier.value = parseHiddenTabs(value['hidden_tabs']);
    }).catchError((_) {}));
    HardwareKeyboard.instance.addHandler(_onKClipHotkey);
    _stopPhotoEditEvent = watchWindowEvent(
      'docfit-open-photo-edit',
      () {
        tabRequest.value = null;
        tabRequest.value = kTabPaint;
        photoPasteTrigger.value++;
      },
    );
    _stopTabOpenEvents = watchTabOpenEvents(
      tabRequest: tabRequest,
      hiddenTabs: () => {...kDefaultHiddenTabs, ...hiddenTabsNotifier.value},
      bringToFront: bringWindowToFront,
    );
    _stopTabCloseEvents = watchTabCloseEvents(tabRequest: tabRequest);
  }

  @override
  void dispose() {
    _handoffTimer?.cancel();
    _stopPhotoEditEvent?.call();
    for (final stop in _stopTabOpenEvents) {
      stop();
    }
    for (final stop in _stopTabCloseEvents) {
      stop();
    }
    HardwareKeyboard.instance.removeHandler(_onKClipHotkey);
    super.dispose();
  }

  bool _kclipOpen = false;

  /// 앱 창 안에서 Ctrl+Shift+V를 누르면 단축키 전용 몽땅클립보드 화면(메모·끌어놓기)을 연다.
  /// 다른 프로그램에서는 상주 프로그램(kagent)의 빠른 붙여넣기 팝업이 그대로 맡는다.
  bool _onKClipHotkey(KeyEvent event) {
    if (event is! KeyDownEvent || event.logicalKey != LogicalKeyboardKey.keyV) {
      return false;
    }
    final keys = HardwareKeyboard.instance;
    if (!keys.isControlPressed || !keys.isShiftPressed || keys.isAltPressed || keys.isMetaPressed) {
      return false;
    }
    if (_kclipOpen || !mounted) return true;
    unawaited(openKClipFromHotkey());
    return true;
  }

  Future<void> openKClipFromHotkey() async {
    if (_kclipOpen) return;
    _kclipOpen = true;
    try {
      if (!mounted) return;
      await showKClipStickyWindow(context, widget.api, mode: KClipEntryMode.hotkey);
    } finally {
      _kclipOpen = false;
    }
  }

  final tabRequest = ValueNotifier<int?>(null);
  final photoPasteTrigger = ValueNotifier<int>(0);

  // 문서뷰·사진뷰에서 보낸 파일(CTXMENU1).
  final libraryInbox = FileInbox();
  final notebookInbox = FileInbox();
  final pdfInbox = FileInbox();

  static int _menuOf(FileTarget target) => switch (target) {
    FileTarget.virtualFolder => 12,
    FileTarget.notebook => 13,
    FileTarget.pdfEdit => kTabPdfEdit,
    FileTarget.conversion => kTabFileConversion,
    FileTarget.documentEditor => 0,
  };

  /// 숨긴 메뉴의 화면은 열 수 없다.
  String? _handoffBlocked(FileTarget target) {
    final tab = switch (target) {
      FileTarget.conversion => kTabFileConversion,
      FileTarget.pdfEdit => kTabPdfEdit,
      _ => null,
    };
    if (tab == null) return null;
    return {...kDefaultHiddenTabs, ...hiddenTabsNotifier.value}.contains(tab)
        ? '메뉴에서 숨긴 화면입니다(설정 > 쓸 메뉴 고르기)'
        : null;
  }

  void _openTab(int tab) {
    tabRequest.value = null;
    tabRequest.value = tab;
  }

  /// 고른 파일을 대상 기능의 기존 진입 경로에 넣고 그 화면을 연다. 원본은 여기서 바꾸지 않는다.
  Future<String?> _sendFiles(FileTarget target, List<String> paths) async {
    // 전용 창에서 다른 화면으로: 그 화면의 창에 보낸다(없으면 열린다).
    final solo = widget.soloTab;
    if (solo != null && _menuOf(target) != solo) {
      final raw = await widget.api('handoff', [
        {'action': 'send', 'menu': _menuOf(target), 'paths': paths},
      ]);
      if (raw is Map && raw['ok'] == true) return '파일 ${paths.length}개를 보냈습니다.';
      final error = raw is Map ? raw['error'] : null;
      return error is Map ? '${error['message']}' : '다른 창으로 보내지 못했습니다.';
    }
    switch (target) {
      case FileTarget.virtualFolder:
        libraryInbox.put(paths);
        _openTab(12);
        return null;
      case FileTarget.notebook:
        notebookInbox.put(paths);
        _openTab(13);
        return null;
      case FileTarget.pdfEdit:
        pdfInbox.put(paths);
        _openTab(kTabPdfEdit);
        return null;
      case FileTarget.documentEditor:
      case FileTarget.conversion:
        final conversion = target == FileTarget.conversion;
        if (conversion && solo == null && await _conversionUsesNativeWindow()) {
          return '파일변환이 새 창(Win32) 방식이라 파일을 넘길 수 없습니다. 파일변환 화면에서 ‘앱 안에서 변환’을 눌러 주세요.';
        }
        final host = workspace.currentState;
        if (host == null) return '문서편집 화면이 준비되지 않았습니다.';
        final result = await host.receiveFiles(paths, conversion: conversion);
        if (mounted && result.added > 0) {
          _openTab(conversion ? kTabFileConversion : 0);
        }
        return result.message;
    }
  }

  Future<bool> _conversionUsesNativeWindow() async {
    try {
      final raw = await widget.api('conversion_window', [
        {'action': 'ui_mode'},
      ]);
      final data = raw is Map ? raw['data'] : null;
      return data is Map && data['mode'] == 'native';
    } catch (_) {
      return false; // 파일변환 화면도 읽지 못하면 앱 안 화면을 쓴다.
    }
  }

  /// 표그림판 탭에서는 끌어 놓은 사진을 칸 배경 그림으로, 그림판 탭에서는 배경 사진으로 받고,
  /// 나가면 문서 목록으로 되돌린다.
  void routeDrops(int index) {
    if (index == 2) {
      unawaited(
        widget.api('set_drop_target', ['sketch_image']).catchError((_) => null),
      );
    } else if (index == 5) {
      unawaited(
        widget.api('set_drop_target', ['paint_image']).catchError((_) => null),
      );
    } else if (index == kTabFileRename) {
      unawaited(
        widget.api('set_drop_target', ['rename_files']).catchError((_) => null),
      );
    } else if (index == kTabFileConversion) {
      unawaited(
        widget.api('set_drop_target', ['conversion']).catchError((_) => null),
      );
    } else if (lastTab == 2 || lastTab == 5 || lastTab == kTabFileRename || lastTab == kTabTimemachine || lastTab == kTabDocGrid || lastTab == kTabPhotoAlbum || lastTab == kTabFileConversion) {
      unawaited(
        widget.api('set_drop_target', ['documents']).catchError((_) => null),
      );
    }
    lastTab = index;
  }

  @override
  Widget build(BuildContext context) => ValueListenableBuilder<Set<int>>(
    valueListenable: hiddenTabsNotifier,
    builder: (context, hiddenTabs, _) => ValueListenableBuilder<bool>(
      valueListenable: sidebarModeVisible,
      builder: (context, showSidebar, _) => FileHandoff(
        send: _sendFiles,
        blocked: _handoffBlocked,
        child: _workspace(hiddenTabs, showSidebar),
      ),
    ),
  );

  Widget _workspace(Set<int> hiddenTabs, bool showSidebar) => IntegratedWorkspace(
    api: widget.api,
    soloTab: widget.soloTab,
    hiddenTabs: {...kDefaultHiddenTabs, ...hiddenTabs},
    tabRequest: tabRequest,
    photoPasteTrigger: photoPasteTrigger,
    libraryInbox: libraryInbox,
    notebookInbox: notebookInbox,
    pdfInbox: pdfInbox,
    developerMode: developerMode,
    documentEditorWidget: Workspace(
      key: workspace,
      api: widget.api,
      developerMode: developerMode,
      showSidebar: showSidebar,
      onSidebarCollapsed: (collapsed) =>
          savedSidebarExpanded.value = collapsed == null ? null : !collapsed,
      onRenameOpen: () {
        tabRequest.value = null;
        tabRequest.value = kTabFileRename;
      },
      onPhotoEditOpen: () {
        tabRequest.value = null;
        tabRequest.value = kTabPaint;
        photoPasteTrigger.value++;
      },
    ),
    fileConversionWidget: ConversionTab(host: () => workspace.currentState),
    onTabChanged: (index) {
      final from = lastTab;
      routeDrops(index);
      if (index == kTabFileConversion) {
        workspace.currentState?.enterConversionMode();
      } else if (from == kTabFileConversion) {
        // 파일변환 탭을 그냥 떠나면 작업 방식을 원래 카드로 되돌린다(넣은 파일을 변환하러 가는 때는 제외).
        workspace.currentState?.leaveConversionMode();
      }
    },
    savedSidebarExpanded: savedSidebarExpanded,
    // 시작 때 호출을 늘리지 않으려 ☰을 누를 때만 저장한다.
    onSidebarExpandedChanged: (expanded) {
      unawaited(
        widget
            .api('set_sidebar_collapsed', [!expanded])
            .then<void>((_) {}, onError: (_) {}),
      );
    },
    // 오른쪽 빠른 실행 막대(자주 쓰는 동작). 알림 숫자의 데이터 출처가 정해지기 전까지 배지는 0(숨김).
    quickActions: [
      QuickAction(
        id: 'new-document',
        label: '새 문서',
        icon: Icons.note_add_outlined,
        onPressed: (context) => _showNewDocument(context, widget.api),
      ),
      QuickAction(
        id: 'kclip',
        label: '클립보드',
        icon: Icons.content_paste_search,
        tooltip: '몽땅클립보드 (복사 기록 · Ctrl+Shift+V)',
        onPressed: (context) async {
          if (_kclipOpen) return;
          _kclipOpen = true;
          try {
            await showKClipStickyWindow(context, widget.api);
          } finally {
            _kclipOpen = false;
          }
        },
      ),
      QuickAction(
        id: 'log',
        label: '작업 로그',
        icon: Icons.receipt_long_outlined,
        onPressed: (_) => workspace.currentState?.showLog(),
      ),
      QuickAction(
        id: 'help',
        label: '사용 방법',
        icon: Icons.help_outline_rounded,
        tooltip: '사용 방법 (F1)',
        onPressed: (_) => workspace.currentState?.showHelp(),
      ),
    ],
    // 앱 메뉴(사용 방법·작업 로그·설정)는 왼쪽 메뉴 아래쪽에 둔다.
    trailing: Builder(
      builder: (context) => LayoutBuilder(
        builder: (context, constraints) {
          final expanded = constraints.maxWidth >= 140;
          final actions = <({String label, IconData icon, VoidCallback onPressed, Key? key})>[
            (
              label: '새문서 열기',
              icon: Icons.note_add_outlined,
              onPressed: () => _showNewDocument(context, widget.api),
              key: const ValueKey('new-document-open'),
            ),
            (
              label: '몽땅클립보드',
              icon: Icons.content_paste_search,
              onPressed: () async {
                if (_kclipOpen) return;
                _kclipOpen = true;
                try {
                  await showKClipStickyWindow(context, widget.api);
                } finally {
                  _kclipOpen = false;
                }
              },
              key: const ValueKey('kclip-open'),
            ),
            (
              label: '사용 방법',
              icon: Icons.help_outline_rounded,
              onPressed: () => workspace.currentState?.showHelp(),
              key: null,
            ),
            (
              label: '작업 로그',
              icon: Icons.receipt_long_outlined,
              onPressed: () => workspace.currentState?.showLog(),
              key: null,
            ),
            (
              label: '설정',
              icon: Icons.settings_outlined,
              onPressed: () {
                WorkspaceTabScope.maybeOf(context)?.selectTab(0);
                WidgetsBinding.instance.addPostFrameCallback(
                  (_) => workspace.currentState?.openSettings(),
                );
              },
              key: null,
            ),
          ];
          String tipOf(String label) => switch (label) {
            '몽땅클립보드' => '몽땅클립보드 (복사 기록 · Ctrl+Shift+V)',
            '사용 방법' => '사용 방법 (F1)',
            _ => label,
          };
          return Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: expanded
                ? CrossAxisAlignment.stretch
                : CrossAxisAlignment.center,
            children: [
              for (final action in actions)
                if (expanded)
                  Tooltip(
                    message: tipOf(action.label),
                    child: TextButton.icon(
                    key: action.key,
                  onPressed: () {
                    action.onPressed();
                  },
                    icon: Icon(action.icon, size: 20),
                    label: Text(action.label),
                    style: TextButton.styleFrom(
                      alignment: Alignment.centerLeft,
                      visualDensity: VisualDensity.compact,
                      padding: const EdgeInsets.symmetric(horizontal: 10),
                    ),
                  ),
                  )
                else
                  IconButton(
                    key: action.key,
                    tooltip: tipOf(action.label),
                    visualDensity: VisualDensity.compact,
                    onPressed: () {
                      action.onPressed();
                    },
                    icon: Icon(action.icon, size: 20),
                  ),
            ],
          );
        },
      ),
    ),
  );
}

Future<void> _showNewDocument(BuildContext context, ApiCall api) async {
  final result = await api('new_document', ['list', const {}]);
  if (!context.mounted) return;
  final items = result is Map ? (result['items'] as List? ?? const []) : const [];
  await showDialog<void>(context: context, builder: (dialogContext) => AlertDialog(
    title: const Text('새문서 열기'),
    content: SizedBox(width: 420, child: Column(mainAxisSize: MainAxisSize.min, children: [
      ListTile(key: const ValueKey('new-document-blank'), leading: const Icon(Icons.note_add_outlined),
        title: const Text('새문서 작성(서식X)'), subtitle: const Text('빈 한/글 문서를 엽니다.'), onTap: () async {
          Navigator.pop(dialogContext);
          final opened = await api('new_document', ['blank', const {}]);
          if (context.mounted && opened is Map && opened['ok'] != true) {
            ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('${opened['message'] ?? '빈 문서를 열지 못했습니다.'}')));
          }
        }),
      if (items.isEmpty) const Padding(padding: EdgeInsets.all(16), child: Text('등록된 HWPX 서식이 없습니다.'))
      else Flexible(child: ListView(shrinkWrap: true, children: [for (final raw in items)
          ListTile(title: Text('${(raw as Map)['name'] ?? '서식'}'), subtitle: const Text('사본을 만들어 한/글에서 엽니다.'),
            leading: raw['preview'] is String
              ? Image.file(File(raw['preview'] as String), width: 52, height: 64, fit: BoxFit.cover,
                  errorBuilder: (_, _, _) => const Icon(Icons.description_outlined))
              : const Icon(Icons.description_outlined), onTap: () async {
              Navigator.pop(dialogContext);
              final opened = await api('new_document', ['create', {'id': raw['id']}]);
              if (context.mounted && opened is Map && opened['ok'] != true) {
                ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('${opened['message'] ?? '새문서를 만들지 못했습니다.'}')));
              }
            })]))
    ])),
    actions: [TextButton(onPressed: () => Navigator.pop(dialogContext), child: const Text('닫기'))],
  ));
}

class Workspace extends StatefulWidget {
  const Workspace({
    super.key,
    required this.api,
    this.onSidebarCollapsed,
    this.onRenameOpen,
    this.onPhotoEditOpen,
    this.developerMode = false,
    this.showSidebar = true,
  });
  final ApiCall api;

  /// 상태 응답에 실려 온 왼쪽 메뉴 접힘 저장값.
  final ValueChanged<bool?>? onSidebarCollapsed;

  /// 탐색기 보내기로 파일이 들어와 파일명 일괄변경 탭을 열어야 할 때.
  final VoidCallback? onRenameOpen;

  /// K에이전트로부터 붙임사진 편집 열기 요청이 들어왔을 때.
  final VoidCallback? onPhotoEditOpen;
  final bool developerMode;
  final bool showSidebar;
  @override
  State<Workspace> createState() => _WorkspaceState();
}

class _WorkspaceState extends State<Workspace> implements ConversionHost {
  /// 테마 색(DARK1). 라이트 값은 예전 하드코딩 값과 같다.
  AppColors get _c => context.colors;
  _ShellColors get _s => _ShellColors.of(context);

  Map<String, dynamic> state = {};
  int tab = 0;
  bool busy = false, polling = false, wasRunning = false;
  // 카드별 '고급 설정' 펼침 상태(화면이 떠 있는 동안 기억).
  final Map<String, bool> advancedOpen = {};
  int commandVersion = 0;

  /// 테마 저장은 [command]의 busy 검사를 거치지 않는다(다른 명령 처리 중에도 저장, DARK1-R).
  late final themeSaves = ThemeSaveQueue(
    (choice) => widget.api('set_theme_mode', [choice.key]),
    onError: (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text('화면 테마를 저장하지 못했어요: $e')));
    },
  );
  int jobEventSeq = 0;
  String? activeJobId;
  bool jobCancelled = false;
  String? error;
  Timer? timer;
  Timer? jobTimer;
  void Function()? stopWatchingDrops;
  bool dropRefreshQueued = false;
  bool settingsVisible = false;
  final profileDropKey = GlobalKey();
  List<double>? lastProfileBounds;
  String? lastQuickNotice;

  void reportProfileBounds() {
    if (!kIsWeb || !mounted) return;
    final box = profileDropKey.currentContext?.findRenderObject();
    if (box is! RenderBox || !box.hasSize) return;
    final point = box.localToGlobal(Offset.zero);
    final bounds = [
      point.dx,
      point.dy,
      point.dx + box.size.width,
      point.dy + box.size.height,
    ];
    if (listEquals(bounds, lastProfileBounds)) return;
    lastProfileBounds = bounds;
    unawaited(
      widget
          .api('set_profile_drop_bounds', [bounds])
          .then((_) {})
          .catchError((_) {}),
    );
  }

  bool _conversionPickerOpen = false;
  Offset? _conversionAnchor;
  final scaffoldKey = GlobalKey<ScaffoldState>();
  // 쪽 범위는 화면에서 바로 입력하고, 시작할 때 앱에 넘긴다.
  final rangeStart = TextEditingController(text: '1');
  final rangeEnd = TextEditingController(text: '1');
  bool rangeOn = false, rangeLoaded = false;
  // '서식 관리' 창은 별도 대화상자라 상태가 바뀔 때마다 다시 그리도록 알린다.
  @override
  final stateVersion = ValueNotifier<int>(0);
  // 서식 관리에서 안 된 이유(이름 중복 등)를 창 안에 보여 준다.
  String? formatNotice;
  int formatSection = 0;
  bool backendDialogOpen = false;
  bool appClosing = false;

  static const tabs = ['문서 선택', '작업 방식', '진행 과정', '결과 확인'];
  // (내부 모드, 이름, 설명, 아이콘, 결과 파일 접미사). 서식 적용(format)은
  // '한 번에 적용' 카드에서 '자간 조정 포함'을 끈 것이다.
  static const modes = [
    (
      'spacing',
      '자간 정리',
      '줄 끝에서 끊긴 단어와 짧은 마지막 줄을 글자 간격으로 정리해요.',
      Icons.space_bar_rounded,
      '자간조정',
    ),
    (
      'unify',
      '서식 통일',
      '문서에서 가장 많이 쓴 서식을 기준으로 다른 문장만 맞춰요.',
      Icons.rule_rounded,
      '서식통일',
    ),
    (
      'all',
      '한 번에 적용',
      '고른 서식 기준의 글꼴·문단·표 모양을 입히고 자간까지 정리해요.',
      Icons.auto_awesome_rounded,
      '일괄적용',
    ),
    // 파일 변환은 '파일변환' 탭으로 옮겼다(2026-10-30). '페이지 맞춤' 카드는 화면에서 뺐다(2026-11-10).
    // 쪽 맞춤은 자간 정리 카드의 '페이지 맞춤 제외' 스위치와 세부 작업(page_fit)으로 계속 쓴다.
  ];

  @override
  bool get running => state['running'] == true;
  @override
  bool get locked =>
      appClosing || busy || running || state.isEmpty || error != null;
  @override
  List get files => state['files'] as List? ?? [];
  @override
  List get results => state['results'] as List? ?? [];
  @override
  Map? get hwpBulk => state['hwp_bulk'] as Map?;
  @override
  bool get developerMode => widget.developerMode;
  @override
  Future<Object?> apiCall(String method, List<Object?> args) async {
    final value = await widget.api(method, args);
    if (mounted) unawaited(refresh());
    return value;
  }

  List get stages => state['stages'] as List? ?? [];
  List get profiles => state['profiles'] as List? ?? [];
  Map get quickOptions => state['options'] as Map? ?? {};
  String get mode => state['mode'] as String? ?? 'spacing';
  String get conversionTarget =>
      state['conversion_target'] as String? ?? 'hwpx';
  @override
  List get conversionTargets =>
      state['conversion_targets'] as List? ?? const [];
  bool get conversionTargetEnabled => conversionTargets.any(
    (item) =>
        item is Map &&
        item['format'] == conversionTarget &&
        item['enabled'] == true,
  );
  String get cardMode => mode == 'format' ? 'all' : mode;
  bool get includeSpacing => state['include_spacing'] != false;
  // '자간 정리' 카드 제외 옵션은 세부 작업 상태와 반대 의미다.
  bool get excludeResetSpacing => cardOption('spacing_exclude_reset');
  bool get resetSpacing => !excludeResetSpacing;
  bool get tableSpacing => state['table_spacing'] != false;
  bool get spacingEnabled =>
      (state['card_options'] as Map? ?? const {})['spacing_enabled'] != false;
  bool get excludePageFit => cardOption('spacing_exclude_pagefit');
  bool get spacingPageFit => !excludePageFit;
  // '한 번에 적용'의 '표 제외'(설정 all_exclude_tables, 기본 꺼짐).
  bool get excludeTables => state['exclude_tables'] == true;
  // 카드 옵션(한 번에 적용 '페이지 맞춤 제외', 서식 통일 '표 제외'·'자간 정리 제외'·'페이지 맞춤 제외').
  // 앱이 세부 작업과 연동해 돌려주는 상태를 그대로 보여 준다(서식 통일 '페이지 맞춤 제외'만 기본 켜짐).
  bool cardOption(String key) =>
      (state['card_options'] as Map? ?? const {})[key] == true;
  String get modeTitle => mode == 'format'
      ? '한 번에 적용(자간 조정 제외)'
      : mode == 'spacing' && !spacingEnabled && spacingPageFit
      ? '페이지 맞춤만'
      : mode == 'file_format'
      ? '파일 변환'
      : modes.firstWhere((m) => m.$1 == mode, orElse: () => modes.first).$2;
  int get stagesOn => stages.where((s) => s['on'] == true).length;
  bool get stagesChanged => stages.any((s) => s['on'] != s['default']);
  bool get usesProfile => mode == 'format' || mode == 'all';

  String? get rangeError {
    if (!rangeOn) return null;
    final a = int.tryParse(rangeStart.text.trim());
    final b = int.tryParse(rangeEnd.text.trim());
    if (a == null || b == null || a < 1 || b < a) {
      return '시작·끝 쪽을 올바르게 입력하세요. 끝 쪽은 시작 쪽보다 작을 수 없어요.';
    }
    return null;
  }

  String get rangeLabel =>
      rangeOn ? '${rangeStart.text.trim()}~${rangeEnd.text.trim()}쪽' : '문서 전체';
  bool get canStart =>
      !locked &&
      state['engine_ready'] != false &&
      files.isNotEmpty &&
      (mode != 'spacing' || spacingEnabled || spacingPageFit) &&
      (mode == 'file_format'
          ? state['can_start'] == true && conversionTargetEnabled
          : rangeError == null && state['can_start'] == true);

  @override
  void initState() {
    super.initState();
    stopWatchingDrops = watchDocumentDrops(() {
      if (!mounted) return;
      commandVersion++;
      dropRefreshQueued = true;
      unawaited(refresh());
    });
    unawaited(_enableCloseGuard());
    refresh();
    // 상태 새로고침은 기존대로 1초마다(시계 초에 묶으면 갱신이 들쭉날쭉해 화면·시험이 놓친다, 11-08).
    timer = Timer.periodic(const Duration(seconds: 1), (_) => refresh());
    // 작업 진행 이벤트만 350ms로 따로 빠르게 읽는다.
    jobTimer = Timer.periodic(const Duration(milliseconds: 350), (_) {
      if (activeJobId != null) unawaited(pollJobEvents());
    });
  }

  Future<void> _enableCloseGuard() async {
    try {
      await widget.api('enable_close_guard', []);
    } catch (_) {
      /* Older preview hosts have no OS window. */
    }
  }

  @override
  void dispose() {
    stopWatchingDrops?.call();
    timer?.cancel();
    jobTimer?.cancel();
    stateVersion.dispose();
    rangeStart.dispose();
    rangeEnd.dispose();
    super.dispose();
  }

  void apply(Map next, {bool syncRange = false}) {
    final documentDropped =
        (next['document_drop_revision'] as num? ?? 0) >
        (state['document_drop_revision'] as num? ?? 0);
    final previousRange = state['range'] as Map? ?? {};
    final range = next['range'] as Map? ?? {};
    final rangeChanged = [
      'enabled',
      'start',
      'end',
    ].any((key) => previousRange[key] != range[key]);
    final documentsChanged =
        jsonEncode(state['files'] ?? []) != jsonEncode(next['files'] ?? []);
    state = Map<String, dynamic>.from(next);
    final collapsed = next['sidebar_collapsed'];
    widget.onSidebarCollapsed?.call(collapsed is bool ? collapsed : null);
    if (next['rename_open'] == true) widget.onRenameOpen?.call();
    if (next['photo_edit_open'] == true) widget.onPhotoEditOpen?.call();
    // 입력 중인 값은 유지하되, 문서 변경·새 작업·백엔드 범위 변경은 반영한다.
    if (range.isNotEmpty &&
        (!rangeLoaded || syncRange || rangeChanged || documentsChanged)) {
      rangeLoaded = true;
      rangeOn = range['enabled'] == true;
      rangeStart.text = '${range['start'] ?? 1}';
      rangeEnd.text = '${range['end'] ?? 1}';
    }
    // 작업이 끝나면 진행 화면에서 결과 화면으로 넘어간다.
    if (wasRunning && !running && tab == 2) tab = 3;
    wasRunning = running;
    // 열린 '서식 관리' 창은 이 화면을 다 그린 뒤 다시 그린다(그리는 도중에 알리면 안 됨).
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      stateVersion.value++;
      reportProfileBounds();
      final quickNotice = state['quick_notice'] as Map? ?? const {};
      if (quickNotice['id'] is String && quickNotice['id'] != lastQuickNotice) {
        lastQuickNotice = quickNotice['id'] as String;
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text('${quickNotice['message']}')));
      }
      if (files.isNotEmpty &&
          !locked &&
          (documentDropped || (documentsChanged && mode == 'file_format')) &&
          !conversionTabActive) {
        setState(() => tab = 1);
        if (mode == 'file_format' && !conversionTabActive) {
          // 문서편집 화면에서 파일 변환을 하던 옛 흐름(파일변환 탭 밖)만 키패드 팝업을 연다.
          openConversionPicker();
        }
      }
    });
    checkBackendDialog();
  }

  Future<void> refresh() async {
    if (polling) return;
    if (busy) {
      try {
        final pending = await widget.api('get_pending_dialog', []);
        if (mounted && pending is Map && pending['id'] is String) {
          checkBackendDialog(pending);
        }
      } catch (_) {}
      return;
    }
    polling = true;
    dropRefreshQueued = false;
    final version = commandVersion;
    try {
      final next = await widget.api('get_state', []);
      if (mounted && version == commandVersion && next is Map) {
        setState(() {
          apply(next);
          final job = next['job'] as Map?;
          final id = job?['id'] ?? job?['job_id'];
          if (id is String && id.isNotEmpty &&
              {'queued', 'running'}.contains(job?['state'])) {
            if (activeJobId != id) jobEventSeq = 0;
            activeJobId = id;
            final progress = job?['progress'] as Map?;
            if (progress != null) {
              final live = Map<String, dynamic>.from(state['live'] as Map? ?? const {});
              final percent = (progress['percent'] as num?)?.toDouble();
              if (percent != null) {
                live['ratio'] = (percent / 100).clamp(0.0, 1.0);
              }
              final name = progress['name'];
              if (name is String && name.isNotEmpty) {
                live['now'] = name;
                live['message'] = name;
              }
              live['cancel_requested'] = job?['cancel_requested'] == true;
              state['live'] = live;
            } else if (job?['cancel_requested'] == true) {
              final live = Map<String, dynamic>.from(state['live'] as Map? ?? const {});
              live['cancel_requested'] = true;
              state['live'] = live;
            }
          } else if (job?['state'] == 'cancelled' &&
              (job?['id'] == activeJobId || job?['job_id'] == activeJobId)) {
            final live = Map<String, dynamic>.from(state['live'] as Map? ?? const {});
            live['running'] = false;
            live['cancelled'] = true;
            state['live'] = live;
            jobCancelled = true;
            activeJobId = null;
          }
          error = null;
        });
      }
    } catch (_) {
      if (mounted && version == commandVersion) {
        setState(() => error = '앱과 연결하지 못했어요. 잠시 후 다시 확인합니다.');
      }
    } finally {
      polling = false;
      if (mounted && dropRefreshQueued && !busy) unawaited(refresh());
    }
  }

  Future<void> pollJobEvents() async {
    final id = activeJobId;
    if (id == null || !mounted) return;
    try {
      final batch = await widget.api('get_events', [jobEventSeq]);
      if (!mounted || batch is! Map) return;
      final events = batch['events'] as List? ?? const [];
      final live = Map<String, dynamic>.from(state['live'] as Map? ?? const {});
      for (final event in events) {
        if (event is! Map || event['job_id'] != id) continue;
        final seq = event['seq'];
        if (seq is num && seq.toInt() > jobEventSeq) jobEventSeq = seq.toInt();
        final data = event['data'] as Map? ?? const {};
        if (event['type'] == 'conversion_summary') {
          live['conversion_summary'] = data;
          live['title'] = data['success'] == 0
              ? '변환된 파일이 없어요 — 건너뜀 ${data['skipped'] ?? 0}, 실패 ${data['failed'] ?? 0}'
              : live['title'];
          live['queue'] = [for (final item in (data['results'] as List? ?? const [])) {
            'name': '${item['source']}'.replaceAll('\\', '/').split('/').last,
            'state': item['status'] == 'converted' ? 'done' : item['status'],
            'note': [
              item['output'] ?? item['reason'] ?? '',
              if (item['text_preserved'] == false)
                '이미지 PDF: 글자 선택·검색 불가',
              if (item['reached_target'] == false) '목표 크기 미달',
            ].where((part) => '$part'.isNotEmpty).join(' · '),
            if (item['method'] != null) 'method': item['method'],
            if (item['text_preserved'] != null)
              'text_preserved': item['text_preserved'],
            if (item['reached_target'] != null)
              'reached_target': item['reached_target'],
          }];
        }
        if (event['type'] == 'item_done' || event['type'] == 'item_failed') {
          final queue = List<Map>.from((live['queue'] as List? ?? const []).map((item) => Map.from(item as Map)));
          final source = '${data['source'] ?? ''}'.replaceAll('\\', '/').split('/').last;
          final index = queue.indexWhere((item) => item['name'] == source);
          if (index >= 0) {
            queue[index]['state'] = data['status'] == 'skipped' ? 'skipped' : data['status'] == 'converted' ? 'done' : 'failed';
            queue[index]['note'] = [
              data['output'] ?? data['reason'] ?? '',
              if (data['text_preserved'] == false)
                '이미지 PDF: 글자 선택·검색 불가',
              if (data['reached_target'] == false) '목표 크기 미달',
            ].where((part) => '$part'.isNotEmpty).join(' · ');
            if (data['method'] != null) queue[index]['method'] = data['method'];
            if (data['text_preserved'] != null) {
              queue[index]['text_preserved'] = data['text_preserved'];
            }
            if (data['reached_target'] != null) {
              queue[index]['reached_target'] = data['reached_target'];
            }
          }
          live['queue'] = queue;
        }
        if (event['type'] == 'progress') {
          final percent = (data['percent'] as num?)?.toDouble();
          if (percent != null) {
            live['ratio'] = (percent / 100).clamp(0.0, 1.0);
          }
          final name = data['name'] ?? data['file'];
          if (name is String && name.isNotEmpty) {
            live['now'] = name;
            live['message'] = name;
            live['doc'] = {...(live['doc'] as Map? ?? const {}), 'name': name};
          }
          final total = data['total'];
          final index = data['file'];
          if (total is num || index is num) {
            live['doc'] = {...(live['doc'] as Map? ?? const {}),
              if (index is num) 'index': index,
              if (total is num) 'total': total};
          }
        } else if (event['type'] == 'cancelled') {
          jobCancelled = true;
          live['running'] = false;
          live['cancelled'] = true;
          live['cancel_requested'] = false;
          activeJobId = null;
        } else if (event['type'] == 'done' || event['type'] == 'failed') {
          live['running'] = false;
          live['finished'] = event['type'] == 'done';
          activeJobId = null;
        }
      }
      setState(() {
        state['live'] = live;
        if (batch['next_seq'] is num) jobEventSeq = batch['next_seq'] as int;
      });
      if (batch['gap'] == true) unawaited(refresh());
    } catch (_) {
      // 구형 WebView 호스트는 jobs 메서드가 없을 수 있어 기존 상태 폴링을 유지한다.
    }
  }

  Future<void> cancelActiveJob() async {
    final id = activeJobId;
    if (id == null || busy) return;
    try {
      await widget.api('cancel_job', [id]);
      if (mounted) {
        setState(() {
          final live = Map<String, dynamic>.from(state['live'] as Map? ?? const {});
          live['cancel_requested'] = true;
          state['live'] = live;
        });
      }
    } catch (_) {
      // 기존 stop 동작은 job API 미지원 호스트의 대체 경로다.
      await command('stop');
    }
  }

  @override
  Future<void> command(String method, [List<Object?> args = const []]) async {
    if (!mounted || busy) return;
    // 명령 전 시작된 조회는 명령 결과보다 오래된 상태일 수 있다.
    commandVersion++;
    setState(() {
      busy = true;
      error = null;
    });
    try {
      final response = await widget.api(method, args);
      if (mounted && response is Map) {
        final notice = response['notice'];
        setState(() {
          formatNotice = notice is String && notice.isNotEmpty ? notice : null;
          apply(response, syncRange: method == 'next_job');
        });
        if (formatNotice != null) {
          ScaffoldMessenger.of(
            context,
          ).showSnackBar(SnackBar(content: Text(formatNotice!)));
        }
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text('작업을 실행하지 못했어요: $e')));
      }
    } finally {
      if (mounted) setState(() => busy = false);
      if (mounted && dropRefreshQueued) unawaited(refresh());
    }
  }

  Future<void> startJob({List<String>? fileOrder}) async {
    if (!canStart) return;
    final args = (<Object?>[
      mode,
      rangeOn,
      rangeStart.text.trim(),
      rangeEnd.text.trim(),
    ]);
    if (fileOrder != null) {
      args.add(fileOrder);
    }
    await command('start', args);
    if (mounted && running) setState(() => tab = 2);
  }

  /// 파일변환 탭을 열면 작업 방식을 '파일 변환'으로 바꾸고 끌어 놓은 파일을 문서 목록으로 받는다.
  String _modeBeforeConversion = 'spacing';
  bool _conversionHandoff = false;

  /// 파일변환 탭이 열려 있는지(2.0.7: 그 탭 한 화면에서 넣기 → 고르기 → 결과까지).
  bool conversionTabActive = false;

  @override
  String get statusText => '${state['status'] ?? ''}';
  @override
  double? get progressValue => null;

  /// 포맷 칸을 누르면 바로 변환한다(PDF 합치기는 순서를 먼저 정한다).
  @override
  Future<void> convertTo(String format) async {
    if (locked) return;
    if (!conversionTargets.any(
      (item) =>
          item is Map && item['format'] == format && item['enabled'] == true,
    )) {
      return;
    }
    List<String>? mergeOrder;
    if (format == 'pdfm' && files.length >= 2) {
      final order = await showDialog<List<String>>(
        context: context,
        barrierDismissible: true,
        builder: (dialogContext) =>
            MergeOrderDialog(files: files.whereType<Map>().toList()),
      );
      if (!mounted || order == null) return;
      mergeOrder = order;
    }
    await command('set_conversion_target', [format]);
    if (mounted && mode == 'file_format' && canStart) {
      await startJob(fileOrder: mergeOrder);
    }
  }

  /// 파일 메뉴에서 호출하는 단일 변환. 공통 포맷 선택값과 파일 목록을 건드리지 않는다.
  @override
  Future<void> convertSingleFile(int index, String format) async {
    if (locked || index < 0 || index >= files.length) return;
    final target = conversionTargets.whereType<Map>().where(
      (item) => item['format'] == format,
    ).firstOrNull;
    if (target == null || target['enabled'] != true) return;
    await command('start_single_file_conversion', [index, format]);
  }

  @override
  int get pdfCompressTargetMb =>
      (state['pdf_compress_target_mb'] as num?)?.toInt() ?? 10;

  @override
  Future<void> setPdfCompressTargetMb(int mb) async {
    if (locked) return;
    await command('set_pdf_compress_target_mb', [mb]);
  }

  Future<void> enterConversionMode() async {
    conversionTabActive = true;
    if (locked) return;
    if (mode != 'file_format') {
      _modeBeforeConversion = mode == 'format' ? 'all' : mode;
      await command('set_mode', ['file_format']);
    }
    await setDropTarget('conversion');
  }

  /// 파일변환 탭의 '문서편집 목록의 문서 변환하기': 목록이 비었으면 파일 고르기, 아니면 포맷 고르기로.
  Future<void> convertListedFiles() async {
    if (files.isEmpty) return addConversionFiles();
    await enterConversionMode();
    if (!mounted || locked) return;
    _conversionHandoff = true;
    WorkspaceTabScope.maybeOf(context)?.selectTab(0);
    _conversionHandoff = false;
    setState(() => tab = 1);
    await openConversionPicker();
  }

  Future<void> leaveConversionMode() async {
    conversionTabActive = false;
    if (_conversionHandoff) {
      _conversionHandoff = false;
      return;
    }
    if (locked || mode != 'file_format') return;
    await command('set_mode', [_modeBeforeConversion]);
  }

  /// 문서뷰·사진뷰에서 보낸 파일을 목록에 더한다(탐색기 끌어 놓기와 같은 add_paths).
  /// [added]는 목록에 들어 있는 보낸 파일 수다.
  Future<({int added, String? message})> receiveFiles(
    List<String> paths, {
    required bool conversion,
  }) async {
    // 다른 명령이 처리 중이면 [command]가 조용히 버리므로 잠시 기다린다.
    for (var i = 0; i < 50 && mounted && (busy || state.isEmpty); i++) {
      await Future<void>.delayed(const Duration(milliseconds: 100));
    }
    if (!mounted || locked) {
      return (
        added: 0,
        message: running
            ? '문서 작업 중에는 파일을 넣을 수 없습니다. 끝난 뒤 다시 눌러 주세요.'
            : '앱이 아직 준비되지 않았습니다. 잠시 후 다시 눌러 주세요.',
      );
    }
    // 파일 변환 방식이 남아 있으면 목록이 바뀔 때 포맷 창이 뜬다. 변환 탭은 열 때 다시 바꾼다.
    if (mode == 'file_format') {
      await command('set_mode', [_modeBeforeConversion]);
    }
    await command('add_paths', [paths]);
    if (!mounted) return (added: 0, message: null);
    String key(Object? path) => '$path'.replaceAll('/', '\\').toLowerCase();
    final listed = {for (final file in files.whereType<Map>()) key(file['path'])};
    final added = paths.where((path) => listed.contains(key(path))).length;
    if (added > 0 && !conversion) setState(() => tab = 0);
    final missing = paths.length - added;
    return (
      added: added,
      message: missing == 0
          ? null
          : added == 0
          ? '파일을 목록에 넣지 못했습니다. 파일이 있는지, 지원하는 형식인지 확인해 주세요.'
          : '$missing개는 목록에 넣지 못했습니다.',
    );
  }

  /// 파일변환 탭의 '파일 선택'.
  @override
  Future<void> addConversionFiles() async {
    await enterConversionMode();
    if (!locked) await command('add_files');
  }

  Future<void> openConversionPicker() async {
    if (!mounted || locked || _conversionPickerOpen) return;
    _conversionPickerOpen = true;
    String? picked;
    try {
      picked = await showGeneralDialog<String>(
        context: context,
        barrierDismissible: true,
        barrierLabel: '포맷 선택창 닫기',
        barrierColor: _s.barrier,
        transitionDuration: const Duration(milliseconds: 160),
        pageBuilder: (dialogContext, animation, secondaryAnimation) =>
            LayoutBuilder(
              builder: (context, constraints) {
                // 키패드 포맷 선택 창(2026-10-29 사용자 요청: 30% 축소, 540×640 → 380×440).
                final width = math.min(380.0, constraints.maxWidth - 24);
                final height = math.min(440.0, constraints.maxHeight - 24);
                final anchor =
                    _conversionAnchor ??
                    Offset(constraints.maxWidth / 2, constraints.maxHeight / 2);
                final left = (anchor.dx - width / 2).clamp(
                  12.0,
                  math.max(12.0, constraints.maxWidth - width - 12),
                );
                final top = (anchor.dy - height / 2).clamp(
                  12.0,
                  math.max(12.0, constraints.maxHeight - height - 12),
                );
                return Stack(
                  children: [
                    Positioned(
                      left: left.toDouble(),
                      top: top.toDouble(),
                      width: width,
                      height: height,
                      child: CallbackShortcuts(
                        bindings: {
                          const SingleActivator(
                            LogicalKeyboardKey.escape,
                          ): () =>
                              Navigator.of(dialogContext).pop(),
                        },
                        child: Focus(
                          autofocus: true,
                          child: Material(
                            color: _s.pickerSurface,
                            borderRadius: BorderRadius.circular(28),
                            elevation: 16,
                            child: SingleChildScrollView(
                              padding: const EdgeInsets.all(12),
                              child: ValueListenableBuilder<int>(
                                valueListenable: stateVersion,
                                builder: (context, _, _) => FloatingFormatPicker(
                                  key: const Key('floatingConversionPicker'),
                                  targets: conversionTargets
                                      .whereType<Map>()
                                      .map(
                                        (item) => {
                                          ...item,
                                          'enabled':
                                              item['enabled'] == true &&
                                              !locked,
                                        },
                                      )
                                      .toList(),
                                  selected: conversionTarget,
                                  fileCount: files.length,
                                  fileNames: [
                                    for (final file in files.whereType<Map>())
                                      '${file['name'] ?? file['path'] ?? ''}',
                                  ],
                                  onSelected: (format) =>
                                      Navigator.of(dialogContext).pop(format),
                                  onCancel: () =>
                                      Navigator.of(dialogContext).pop(),
                                ),
                              ),
                            ),
                          ),
                        ),
                      ),
                    ),
                  ],
                );
              },
            ),
        transitionBuilder: (context, animation, secondaryAnimation, child) =>
            FadeTransition(opacity: animation, child: child),
      );
    } finally {
      _conversionPickerOpen = false;
    }
    if (!mounted || picked == null || locked) return;
    if (!conversionTargets.any(
      (item) =>
          item is Map && item['format'] == picked && item['enabled'] == true,
    )) {
      return;
    }
    List<String>? mergeOrder;
    if (picked == 'pdfm' && files.length >= 2) {
      final docFiles = files.whereType<Map>().toList();
      final order = await showDialog<List<String>>(
        context: context,
        barrierDismissible: true,
        builder: (dialogContext) => MergeOrderDialog(files: docFiles),
      );
      if (!mounted || order == null) return;
      mergeOrder = order;
    }
    await command('set_conversion_target', [picked]);
    // 결과 형식을 고르면 '변환 시작'을 기다리지 않고 바로 변환한다(사용자 지시, 2026-10-15).
    if (mounted && mode == 'file_format' && canStart) {
      await startJob(fileOrder: mergeOrder);
    }
  }

  Widget conversionPanel() {
    final target = conversionTargets.whereType<Map>().firstWhere(
      (item) => item['format'] == conversionTarget,
      orElse: () => {'reason': '변환할 문서를 추가하세요.'},
    );
    return panel(
      Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          sectionTitle(
            Icons.swap_horiz_rounded,
            '선택한 결과 형식: ${conversionTarget.toUpperCase()}',
            '결과 형식을 고르면 바로 변환을 시작해요.',
          ),
          const SizedBox(height: 16),
          Listener(
            onPointerDown: (event) => _conversionAnchor = event.position,
            child: OutlinedButton.icon(
              key: const Key('openConversionPicker'),
              onPressed: locked ? null : openConversionPicker,
              icon: const Icon(Icons.donut_large_rounded),
              label: const Text('변환 포맷 선택'),
            ),
          ),
          const SizedBox(height: 12),
          Text(
            '${target['reason'] ?? ''}',
            key: const Key('conversionSummaryNotice'),
            style: TextStyle(fontSize: 12, color: _c.muted),
          ),
          const SizedBox(height: 6),
          Text(
            '원본을 보존하고 결과를 원본 폴더에 새 파일로 저장해요.',
            style: TextStyle(fontSize: 12, color: _s.faint),
          ),
        ],
      ),
    );
  }

  /// Ctrl+Enter: 문서 선택 화면에서는 다음 단계로, 작업 방식 화면에서는 바로 시작한다.
  void primaryShortcut() {
    if (tab == 0 && !locked && files.isNotEmpty) {
      setState(() => tab = 1);
    } else if (tab == 1) {
      startJob();
    }
  }

  Widget panel(Widget child, {EdgeInsets padding = const EdgeInsets.all(24)}) =>
      Container(
        padding: padding,
        decoration: BoxDecoration(
          color: _c.surface,
          borderRadius: BorderRadius.circular(24),
          border: Border.all(color: _s.panelBorder),
          boxShadow: [
            BoxShadow(
              color: _s.panelShadow,
              blurRadius: 24,
              offset: Offset(0, 8),
            ),
          ],
        ),
        child: Material(type: MaterialType.transparency, child: child),
      );
  Widget heading(String title, String subtitle) => Padding(
    padding: const EdgeInsets.only(bottom: 24),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          title,
          style: Theme.of(
            context,
          ).textTheme.headlineMedium?.copyWith(fontWeight: FontWeight.w700),
        ),
        const SizedBox(height: 10),
        Text(subtitle, style: TextStyle(color: _c.muted, height: 1.6)),
      ],
    ),
  );
  Widget sectionTitle(IconData icon, String title, String subtitle) => Row(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      Container(
        padding: const EdgeInsets.all(8),
        decoration: BoxDecoration(
          color: _c.accentSoft,
          borderRadius: BorderRadius.circular(12),
        ),
        child: Icon(icon, size: 20, color: _c.accent),
      ),
      const SizedBox(width: 14),
      Expanded(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              title,
              style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w700),
            ),
            const SizedBox(height: 4),
            Text(
              subtitle,
              style: TextStyle(fontSize: 13, color: _c.muted, height: 1.5),
            ),
          ],
        ),
      ),
    ],
  );

  @override
  Widget build(BuildContext context) {
    WidgetsBinding.instance.addPostFrameCallback((_) => reportProfileBounds());
    return _closeLock(
      CallbackShortcuts(
        bindings: {
          const SingleActivator(LogicalKeyboardKey.keyO, control: true): () {
            if (!locked) command('add_files');
          },
          const SingleActivator(LogicalKeyboardKey.enter, control: true):
              primaryShortcut,
          const SingleActivator(LogicalKeyboardKey.f1): showHelp,
        },
        child: Focus(
          autofocus: true,
          child: Scaffold(
            key: scaffoldKey,
            endDrawer: settingsDrawer(),
            onEndDrawerChanged: (open) {
              settingsVisible = open;
              if (state['doc_hints'] is Map) {
                unawaited(setDropTarget('documents'));
              }
            },
            appBar: appBar(),
            body: SafeArea(
              child: LayoutBuilder(
                builder: (context, layout) => Row(
                  children: [
                    if (layout.maxWidth >= 1000 && widget.showSidebar) sidebar(),
                    Expanded(
                      child: Column(
                        children: [
                          if (busy) const LinearProgressIndicator(minHeight: 2),
                          if (error != null)
                            Material(
                              color: _s.notice,
                              child: ListTile(
                                leading: const Icon(Icons.wifi_off_rounded),
                                title: Text(error!),
                                trailing: IconButton(
                                  onPressed: state['native_backend'] == true
                                      ? () => command('restart_backend')
                                      : refresh,
                                  tooltip: '다시 연결',
                                  icon: const Icon(Icons.refresh),
                                ),
                              ),
                            ),
                          if (layout.maxWidth < 1000) topTabs(),
                          Expanded(
                            child: SingleChildScrollView(
                              padding: const EdgeInsets.fromLTRB(
                                20,
                                12,
                                20,
                                32,
                              ),
                              child: Center(
                                child: ConstrainedBox(
                                  constraints: const BoxConstraints(
                                    maxWidth: 960,
                                  ),
                                  child: AnimatedSwitcher(
                                    duration: const Duration(milliseconds: 160),
                                    child: KeyedSubtree(
                                      key: ValueKey(tab),
                                      child: [
                                        documents,
                                        options,
                                        progress,
                                        outcome,
                                      ][tab](),
                                    ),
                                  ),
                                ),
                              ),
                            ),
                          ),
                          bottomBar(),
                        ],
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }

  Widget _closeLock(Widget child) => ExcludeFocus(
    excluding: appClosing,
    child: AbsorbPointer(absorbing: appClosing, child: child),
  );

  PreferredSizeWidget appBar() => PreferredSize(
    preferredSize: const Size.fromHeight(72),
    child: LayoutBuilder(
      builder: (context, constraints) {
        final width = constraints.maxWidth;
        // 네 메뉴 버튼(서식 관리·다이어그램·마인드맵·표 템플릿)을 글과 함께 놓으려면 약 880이 필요하다(폭 800에서 79 넘침).
        // 상단 메뉴는 '서식 관리' 하나(다른 화면은 하단 탭, 2026-10-30). 좁으면 아이콘만(이름은 툴팁).
        final isNarrow = width < 760;
        // 탭 화면 안에서는 앱 이름·사용 방법·작업 로그·설정이 상단 탭 줄에 있으므로 여기서는 뺀다.
        final integrated = WorkspaceTabScope.maybeOf(context) != null;
        final showProfileBadge = width >= 1360;
        final currentProfileName =
            '${profiles.whereType<Map>().where((p) => p['id'] == state['profile']).firstOrNull?['name'] ?? '기본 보고서 서식'}';

        final formatButton = Tooltip(
          message: isNarrow
              ? '서식 관리 (현재: $currentProfileName)\nHWP/HWPX 예시를 놓으면 새 서식으로 등록해요.'
              : 'HWP/HWPX 예시를 여기에 놓으면 새 서식으로 등록·선택해요.',
          // 서식 관리를 누르면 하위 메뉴: 썸네일로 선택 · 서식예시 확인 · 서식예시 폴더 · 서식관리(2026-10-23 사용자 요청).
          // 서식 관리를 누르면 바로 '서식 고르기'(썸네일) — 카드마다 서식예시 확인·서식예시 폴더·서식관리(2026-10-23 사용자 요청).
          child: TextButton.icon(
            key: const Key('topMenu_format'),
            onPressed: locked ? null : openKiosk,
            icon: const Icon(Icons.style_outlined, size: 18),
            label: isNarrow ? const SizedBox.shrink() : const Text('서식 관리'),
            style: TextButton.styleFrom(
              visualDensity: VisualDensity.compact,
              padding: EdgeInsets.symmetric(horizontal: isNarrow ? 4 : 8),
              minimumSize: isNarrow ? const Size(36, 36) : null,
            ),
          ),
        );

        return AppBar(
          backgroundColor: _c.surface,
          surfaceTintColor: Colors.transparent,
          toolbarHeight: integrated ? 46 : 72,
          automaticallyImplyLeading: false,
          titleSpacing: isNarrow ? 8 : 16,
          title: Row(
            children: [
              if (!integrated)
                Container(
                  width: 38,
                  height: 38,
                  decoration: BoxDecoration(
                    color: _c.ink,
                    borderRadius: BorderRadius.circular(12),
                  ),
                  child: Icon(
                    Icons.description_rounded,
                    color: _c.surface,
                    size: 23,
                  ),
                ),
              // 아주 좁은 창(700 미만)에서는 앱 이름 글을 숨겨 메뉴 아이콘 자리를 확보한다(이름은 창 제목줄에 있다).
              if (!integrated && width >= 700) const SizedBox(width: 8),
              if (!integrated && width >= 700)
                Flexible(
                  child: Text(
                    '한글편집 후처리',
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(
                      fontSize: isNarrow ? 17 : 20,
                      fontWeight: FontWeight.w800,
                      letterSpacing: -.8,
                    ),
                  ),
                ),
              const SizedBox(width: 8),
              if (!showProfileBadge)
                KeyedSubtree(key: profileDropKey, child: formatButton)
              else
                formatButton,
              if (showProfileBadge) ...[
                const SizedBox(width: 4),
                Tooltip(
                  message: 'HWP/HWPX 예시를 여기에 놓으면 새 서식으로 등록·선택해요.',
                  child: ConstrainedBox(
                    key: profileDropKey,
                    constraints: const BoxConstraints(maxWidth: 130),
                    child: ActionChip(
                      key: const Key('quickProfileDropBadge'),
                      avatar: const Icon(Icons.check, size: 14),
                      label: Text(
                        currentProfileName,
                        overflow: TextOverflow.ellipsis,
                        style: const TextStyle(fontSize: 12),
                      ),
                      onPressed: locked ? null : openFormats,
                    ),
                  ),
                ),
              ],
              const SizedBox(width: 4),
            ],
          ),
          actions: integrated
              ? const [SizedBox.shrink()] // 빈 목록이면 설정 서랍 단추(≡)가 저절로 생긴다
              : [
                  IconButton(
                    tooltip: '사용 방법 (F1)',
                    visualDensity: isNarrow ? VisualDensity.compact : null,
                    padding: isNarrow ? EdgeInsets.zero : null,
                    constraints: isNarrow
                        ? const BoxConstraints(minWidth: 32, minHeight: 32)
                        : null,
                    onPressed: showHelp,
                    icon: const Icon(Icons.help_outline_rounded),
                  ),
                  IconButton(
                    tooltip: '작업 로그',
                    visualDensity: isNarrow ? VisualDensity.compact : null,
                    padding: isNarrow ? EdgeInsets.zero : null,
                    constraints: isNarrow
                        ? const BoxConstraints(minWidth: 32, minHeight: 32)
                        : null,
                    onPressed: () => showLog(),
                    icon: const Icon(Icons.receipt_long_outlined),
                  ),
                  // 오른쪽 클릭은 설정 방식과 관계없이 앱 안 설정 서랍을 연다(새 창 방식에서 기존 화면으로 돌아오는 길).
                  GestureDetector(
                    behavior: HitTestBehavior.translucent,
                    onSecondaryTap: () => scaffoldKey.currentState?.openEndDrawer(),
                    child: IconButton(
                      tooltip: '설정',
                      visualDensity: isNarrow ? VisualDensity.compact : null,
                      padding: isNarrow ? EdgeInsets.zero : null,
                      constraints: isNarrow
                          ? const BoxConstraints(minWidth: 32, minHeight: 32)
                          : null,
                      onPressed: () => openSettings(),
                      icon: const Icon(Icons.settings_outlined),
                    ),
                  ),
                  SizedBox(width: isNarrow ? 6 : 12),
                ],
        );
      },
    ),
  );

  /// 단계 메뉴에 붙이는 한 줄 요약. 어느 화면에서든 지금 상태를 알 수 있게 한다.
  String tabHint(int i) => switch (i) {
    0 => files.isEmpty ? '문서를 추가하세요' : '${files.length}개 문서',
    1 => '$modeTitle · $rangeLabel',
    2 => running ? '진행 중' : (results.isEmpty ? '대기 중' : '끝남'),
    _ => results.isEmpty ? '결과 없음' : '${results.length}개 저장',
  };

  Widget topTabs() => Padding(
    padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 12),
    child: Row(
      children: List.generate(
        tabs.length,
        (i) => Expanded(
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 3),
            child: Tooltip(
              message: tabHint(i),
              child: TextButton(
                style: TextButton.styleFrom(
                  padding: const EdgeInsets.symmetric(vertical: 14),
                  backgroundColor: tab == i
                      ? _s.tabSelected
                      : Colors.transparent,
                  foregroundColor: tab == i ? _c.accentDeep : _c.muted,
                ),
                onPressed: () => setState(() => tab = i),
                child: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    if (i == 2 && running) ...[
                      const SizedBox(
                        width: 12,
                        height: 12,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      ),
                      const SizedBox(width: 6),
                    ],
                    Flexible(
                      child: Text(
                        '${i + 1}. ${tabs[i]}',
                        textAlign: TextAlign.center,
                        overflow: TextOverflow.ellipsis,
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    ),
  );

  Widget sidebar() => Container(
    width: 232,
    decoration: BoxDecoration(
      color: _c.surface,
      border: Border(right: BorderSide(color: _s.panelBorder)),
    ),
    padding: const EdgeInsets.fromLTRB(20, 32, 20, 24),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Padding(
          padding: EdgeInsets.only(left: 12, bottom: 22),
          child: Text(
            '작업 순서',
            style: TextStyle(
              fontSize: 12,
              color: _s.faint,
              fontWeight: FontWeight.w700,
            ),
          ),
        ),
        for (var i = 0; i < tabs.length; i++)
          Padding(
            padding: const EdgeInsets.only(bottom: 10),
            child: Material(
              color: tab == i ? _c.accentSoft : Colors.transparent,
              borderRadius: BorderRadius.circular(14),
              child: InkWell(
                borderRadius: BorderRadius.circular(14),
                onTap: () => setState(() => tab = i),
                child: Padding(
                  padding: const EdgeInsets.symmetric(
                    vertical: 12,
                    horizontal: 12,
                  ),
                  child: Row(
                    children: [
                      Text(
                        '0${i + 1}',
                        style: TextStyle(
                          fontSize: 12,
                          color: tab == i ? _c.accent : _s.stepNumber,
                        ),
                      ),
                      const SizedBox(width: 13),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              tabs[i],
                              style: TextStyle(
                                fontWeight: tab == i
                                    ? FontWeight.w700
                                    : FontWeight.w500,
                                color: tab == i
                                    ? _c.accentDeep
                                    : _s.stepLabel,
                              ),
                            ),
                            const SizedBox(height: 2),
                            Text(
                              tabHint(i),
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: TextStyle(
                                fontSize: 11,
                                color: _s.faint,
                              ),
                            ),
                          ],
                        ),
                      ),
                      if (i == 2 && running)
                        const SizedBox(
                          width: 14,
                          height: 14,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      else if (tab == i)
                        Icon(
                          Icons.arrow_forward_rounded,
                          size: 16,
                          color: _c.accent,
                        ),
                    ],
                  ),
                ),
              ),
            ),
          ),
        const Spacer(),
        Container(
          padding: const EdgeInsets.all(16),
          decoration: BoxDecoration(
            color: _c.mintSoft,
            borderRadius: BorderRadius.circular(18),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Icon(Icons.verified_user_outlined, color: _c.mint, size: 24),
              SizedBox(height: 12),
              Text(
                '원본은 그대로 둬요',
                style: TextStyle(fontSize: 12, fontWeight: FontWeight.w700),
              ),
              SizedBox(height: 6),
              Text(
                '결과는 원본 폴더에 새 파일로 저장돼요.',
                style: TextStyle(fontSize: 11, color: _s.note),
              ),
            ],
          ),
        ),
        const SizedBox(height: 20),
        Text(
          '${state['version'] ?? '연결 중'}',
          style: TextStyle(fontSize: 10, color: _s.faint),
        ),
      ],
    ),
  );

  // ---- 1. 문서 선택 -------------------------------------------------

  Widget documents() => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      if (files.isEmpty) ...[welcome(), const SizedBox(height: 24)],
      dropZone(compact: files.isNotEmpty),
      if (files.isNotEmpty) ...[
        const SizedBox(height: 20),
        Row(
          children: [
            Text(
              '선택한 문서 ${files.length}개',
              style: const TextStyle(fontWeight: FontWeight.w700),
            ),
            const Spacer(),
            TextButton.icon(
              onPressed: locked ? null : () => command('clear_files'),
              icon: const Icon(Icons.delete_sweep_outlined, size: 18),
              label: const Text('전체 비우기'),
            ),
          ],
        ),
        const SizedBox(height: 8),
        panel(
          padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 8),
          Column(
            children: List.generate(
              files.length,
              (i) => ListTile(
                contentPadding: EdgeInsets.zero,
                leading: fileBadge('${files[i]['name'] ?? ''}'),
                title: Text(
                  files[i]['name'] ?? '',
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                ),
                subtitle: Text(
                  '${files[i]['folder'] ?? ''}',
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(fontSize: 12, color: _s.faint),
                ),
                trailing: IconButton(
                  tooltip: '목록에서 제거',
                  onPressed: locked ? null : () => command('remove_file', [i]),
                  icon: const Icon(Icons.close),
                ),
              ),
            ),
          ),
        ),
      ],
    ],
  );

  Widget fileBadge(String name) {
    final dot = name.lastIndexOf('.');
    final ext = dot < 0 ? '문서' : name.substring(dot + 1).toUpperCase();
    return Container(
      width: 48,
      padding: const EdgeInsets.symmetric(vertical: 6),
      decoration: BoxDecoration(
        color: ext == 'HWP' ? _s.hwpBadge : _c.accentSoft,
        borderRadius: BorderRadius.circular(10),
      ),
      child: Text(
        ext,
        textAlign: TextAlign.center,
        style: TextStyle(
          fontSize: 11,
          fontWeight: FontWeight.w700,
          color: ext == 'HWP' ? _s.onHwpBadge : _c.accentDeep,
        ),
      ),
    );
  }

  Widget addButtons() => Wrap(
    spacing: 12,
    runSpacing: 12,
    alignment: WrapAlignment.center,
    children: [
      FilledButton.icon(
        onPressed: locked ? null : () => command('add_files'),
        icon: const Icon(Icons.add),
        label: const Text('문서 추가'),
      ),
      OutlinedButton.icon(
        onPressed: locked ? null : () => command('add_folder'),
        icon: const Icon(Icons.folder_open),
        label: const Text('폴더 추가'),
      ),
      OutlinedButton.icon(
        onPressed: locked ? null : () => openTools('convert'),
        icon: const Icon(Icons.edit_note),
        label: const Text('텍스트 입력'),
      ),
    ],
  );

  /// 문서가 없으면 크게, 이미 있으면 한 줄로 줄여 목록이 잘 보이게 한다.
  Widget dropZone({required bool compact}) => panel(
    padding: EdgeInsets.all(compact ? 18 : 24),
    compact
        ? LayoutBuilder(
            builder: (context, box) {
              final hint = Text(
                '문서를 더 끌어다 놓거나 추가할 수 있어요.',
                style: TextStyle(color: _c.muted),
              );
              return box.maxWidth >= 760
                  ? Row(
                      children: [
                        Icon(Icons.upload_file_rounded, color: _c.accent),
                        const SizedBox(width: 12),
                        Expanded(child: hint),
                        addButtons(),
                      ],
                    )
                  : Column(
                      children: [
                        Icon(Icons.upload_file_rounded, color: _c.accent),
                        const SizedBox(height: 8),
                        hint,
                        const SizedBox(height: 14),
                        addButtons(),
                      ],
                    );
            },
          )
        : Column(
            children: [
              Container(
                padding: const EdgeInsets.all(15),
                decoration: BoxDecoration(
                  color: _c.accentSoft,
                  borderRadius: BorderRadius.circular(20),
                ),
                child: Icon(
                  Icons.upload_file_rounded,
                  size: 34,
                  color: _c.accent,
                ),
              ),
              const SizedBox(height: 18),
              const Text(
                '정리할 문서를 여기에 끌어다 놓으세요',
                textAlign: TextAlign.center,
                style: TextStyle(fontWeight: FontWeight.w700, fontSize: 19),
              ),
              const SizedBox(height: 8),
              Text(
                'HWP·HWPX 파일이나 폴더를 넣을 수 있어요. 여러 개를 한 번에 넣어도 돼요.',
                textAlign: TextAlign.center,
                style: TextStyle(color: _s.note, fontSize: 13),
              ),
              const SizedBox(height: 24),
              addButtons(),
              const SizedBox(height: 14),
              Text(
                '단축키 Ctrl+O로 문서를 바로 추가할 수 있어요.',
                style: TextStyle(fontSize: 12, color: _s.faint),
              ),
            ],
          ),
  );

  Widget welcome() => LayoutBuilder(
    builder: (context, layout) => Container(
      padding: EdgeInsets.all(layout.maxWidth < 500 ? 24 : 34),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(28),
        gradient: LinearGradient(
          colors: [_s.welcomeStart, _s.welcomeEnd],
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
        ),
      ),
      child: Row(
        children: [
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  '3 단계면 끝나요',
                  style: TextStyle(
                    fontSize: layout.maxWidth < 500 ? 26 : 32,
                    fontWeight: FontWeight.w800,
                    height: 1.35,
                    letterSpacing: -1.2,
                    color: _c.ink,
                  ),
                ),
                const SizedBox(height: 18),
                for (final (n, text) in const [
                  ('1', '정리할 문서를 넣어요.'),
                  ('2', '작업 방식을 고르고 필요하면 세부 작업을 조정해요.'),
                  ('3', '정리 시작을 누르면 결과가 새 파일로 저장돼요.'),
                ])
                  Padding(
                    padding: const EdgeInsets.only(bottom: 10),
                    child: Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        CircleAvatar(
                          radius: 11,
                          backgroundColor: _c.surface,
                          child: Text(
                            n,
                            style: TextStyle(
                              fontSize: 11,
                              fontWeight: FontWeight.w700,
                              color: _c.accent,
                            ),
                          ),
                        ),
                        const SizedBox(width: 10),
                        Expanded(
                          child: Text(
                            text,
                            style: TextStyle(
                              fontSize: 14,
                              height: 1.5,
                              color: _s.welcomeText,
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
              ],
            ),
          ),
          if (layout.maxWidth >= 580)
            const SizedBox(width: 210, height: 210, child: DocumentArtwork()),
        ],
      ),
    ),
  );

  // ---- 2. 작업 방식 -------------------------------------------------

  Widget options() => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      heading('어떻게 정리할까요?', '작업을 고르면 아래에서 세부 작업과 범위를 바로 조정할 수 있어요.'),
      LayoutBuilder(
        builder: (context, box) {
          final columns = box.maxWidth >= 1200
              ? modes.length
              : box.maxWidth >= 620
              ? 2
              : 1;
          return Wrap(
            spacing: 16,
            runSpacing: 16,
            children: modes
                .map(
                  (m) => SizedBox(
                    width: (box.maxWidth - 16 * (columns - 1)) / columns,
                    child: modeCard(m),
                  ),
                )
                .toList(),
          );
        },
      ),
      const SizedBox(height: 20),
      if (mode == 'file_format')
        conversionPanel()
      else ...[
        if (usesProfile) ...[
          panel(
            Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                sectionTitle(
                  Icons.style_outlined,
                  '서식 기준',
                  '서식 적용 단계에서 이 서식의 글꼴·문단·표 모양을 사용해요.',
                ),
                const SizedBox(height: 16),
                profilePicker(),
              ],
            ),
          ),
          const SizedBox(height: 16),
        ],
        stagePanel(),
        const SizedBox(height: 16),
        rangePanel(),
      ],
    ],
  );

  Widget modeCard((String, String, String, IconData, String) m) {
    final selected = cardMode == m.$1;
    final colors = _c.mode(m.$1);
    final isAll = m.$1 == 'all';
    final suffix = m.$1 == 'file_format'
        ? '${conversionTarget.toUpperCase()}변경'
        : m.$1 == 'spacing' && !spacingEnabled && spacingPageFit
        ? '페이지맞춤만'
        : isAll && !includeSpacing
        ? '서식적용'
        : m.$5;
    return Material(
      key: Key('modeCard-${m.$1}'),
      color: selected ? colors.selectedSurface : colors.surface,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(20),
        side: BorderSide(
          color: selected
              ? colors.accent
              : colors.accent.withValues(alpha: 0.28),
          width: selected ? 2 : 1,
        ),
      ),
      clipBehavior: Clip.antiAlias,
      child: Semantics(
        selected: selected,
        button: true,
        child: InkWell(
          onTapDown: (details) => _conversionAnchor = details.globalPosition,
          onTap: locked
              ? null
              : () async {
                  await command('set_mode', [m.$1]);
                  if (mounted &&
                      mode == 'file_format' &&
                      m.$1 == 'file_format') {
                    await openConversionPicker();
                  }
                },
          child: Padding(
            padding: const EdgeInsets.all(20),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Icon(m.$4, size: 36, color: colors.accent),
                    const SizedBox(width: 10),
                    Expanded(
                      child: Text(
                        m.$2,
                        style: const TextStyle(
                          fontSize: 19,
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                    ),
                    Icon(
                      selected
                          ? Icons.check_circle
                          : Icons.radio_button_unchecked,
                      size: 36,
                      color: selected ? colors.accent : _c.lineStrong,
                    ),
                  ],
                ),
                const SizedBox(height: 10),
                Text(m.$3, style: const TextStyle(height: 1.6)),
                if (selected &&
                    files.isNotEmpty &&
                    state['doc_hints'] is Map &&
                    state['user_overrode_mode'] != true)
                  Tooltip(
                    message: '${docHints['reason'] ?? ''}',
                    child: Chip(label: const Text('✨ 문서 자동 맞춤')),
                  ),
                if (selected && m.$1 != 'file_format') modeOptions(m.$1),
                const SizedBox(height: 12),
                Text(
                  '결과: 문서이름($suffix).hwpx',
                  style: TextStyle(fontSize: 12, color: _s.faint),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Map get docHints => state['doc_hints'] as Map? ?? const {};
  bool get showTableOptions => true;

  // 카드 옵션 한 줄(스위치). 키·문구·동작은 예전 화면 그대로다.
  Widget optionRow(
    Key key,
    String label,
    bool value,
    ValueChanged<bool>? onChanged, {
    String? imageKey,
  }) => Row(
    children: [
      Expanded(
        child: Text(label, style: const TextStyle(fontWeight: FontWeight.w600)),
      ),
      if (imageKey != null) OptionImageButton(imageKey),
      Switch(key: key, value: value, onChanged: onChanged),
    ],
  );

  Widget optionHint(String text) =>
      Text(text, style: TextStyle(fontSize: 12, color: _s.faint));

  // 카드의 '고급 설정' 접기. 핵심 옵션 1~2개만 바로 보이게 하고 나머지는 여기에 둔다.
  // 펼침 상태는 카드(작업 유형)별로 화면이 떠 있는 동안 기억하고, 접혀 있어도 켜 둔 옵션 수를 제목에 보여 준다.
  Widget advancedOptions(String optionMode, List<Widget> children, int onCount) {
    return Theme(
      data: Theme.of(context).copyWith(dividerColor: Colors.transparent),
      child: ExpansionTile(
        key: PageStorageKey('advancedOptions-$optionMode'),
        tilePadding: EdgeInsets.zero,
        childrenPadding: EdgeInsets.zero,
        dense: true,
        initiallyExpanded: advancedOpen[optionMode] ?? false,
        onExpansionChanged: (v) => advancedOpen[optionMode] = v,
        title: Text(
          onCount > 0 ? '고급 설정 · $onCount개 켜 둠' : '고급 설정',
          key: Key('advancedOptionsTitle-$optionMode'),
          style: const TextStyle(fontWeight: FontWeight.w600),
        ),
        children: children,
      ),
    );
  }

  Widget modeOptions(String optionMode) {
    ValueChanged<bool>? cardChange(String key) =>
        locked ? null : (on) => command('set_card_option', [key, on]);
    final cellImage = optionMode == 'spacing'
        ? 'spacing_cell_image_to_bg'
        : 'all_cell_image_to_bg';
    final cellImageKey = optionMode == 'spacing'
        ? 'spacingCellImageToBgSwitch'
        : 'allCellImageToBgSwitch';
    final cellImageOn = cardOption(cellImage);
    final core = <Widget>[];
    final advanced = <Widget>[];
    var advancedOn = 0;
    void adv(bool on) {
      if (on) advancedOn++;
    }

    if (optionMode == 'spacing') {
      core.addAll([
        optionRow(
          const Key('spacingEnabledSwitch'),
          '자간 정리',
          spacingEnabled,
          cardChange('spacing_enabled'),
          imageKey: 'spacing_enabled',
        ),
        optionRow(
          const Key('spacingExcludePagefitSwitch'),
          '페이지 맞춤 제외',
          excludePageFit,
          cardChange('spacing_exclude_pagefit'),
          imageKey: 'spacing_exclude_pagefit',
        ),
        if (!spacingEnabled)
          optionHint(
            spacingPageFit
                ? '자간·장평·줄 병합은 그대로 두고 문단·표의 세로 간격과 페이지 배치만 조정해요.'
                : '자간 정리를 끄고 페이지 맞춤도 제외하면 할 일이 없습니다.',
          ),
      ]);
      adv(cellImageOn);
      adv(excludeResetSpacing);
      adv(!tableSpacing);
      advanced.addAll([
        optionRow(
          Key(cellImageKey),
          '표 셀 그림을 배경으로 변경',
          cellImageOn,
          cardChange(cellImage),
        ),
        // 켜면 문서에 이미 있는 자간을 0%로 되돌리는 단계를 건너뛴다.
        optionRow(
          const Key('resetSpacingSwitch'),
          '기존 자간 초기화 제외',
          excludeResetSpacing,
          locked || !spacingEnabled
              ? null
              : (on) => command('set_card_option', ['spacing_exclude_reset', on]),
        ),
        if (spacingEnabled && excludeResetSpacing)
          optionHint('문서에 있던 자간은 그대로 두고 그 위에서 정리해요.'),
        // '표 제외'를 켜면 표 칸 안 문장은 자간 정리 대상에서 뺀다(설정 table_spacing의 반대 값).
        if (showTableOptions)
          optionRow(
            const Key('tableSpacingSwitch'),
            '표 제외',
            !tableSpacing,
            locked || !spacingEnabled
                ? null
                : (on) => command('set_table_spacing', [!on]),
          ),
        if (!tableSpacing) optionHint('표 칸 안 문장은 자간 정리에서 빼요.'),
      ]);
    } else if (optionMode == 'unify') {
      Widget unifyRow((String, String, String) o) => Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          optionRow(
            Key('${o.$1}Switch'),
            o.$2,
            cardOption(o.$1),
            cardChange(o.$1),
            imageKey: o.$1,
          ),
          if (cardOption(o.$1)) optionHint(o.$3),
        ],
      );
      const coreOptions = [
        ('unify_exclude_tables', '표 제외', '기본 표 서식·표 서식통일을 빼요.'),
        ('unify_exclude_spacing', '자간 정리 제외', '서식통일이 고친 문장의 자간은 그대로 둬요.'),
      ];
      const advancedOptionList = [
        ('unify_exclude_pagefit', '페이지 맞춤 제외', '문단 아래 간격 페이지 맞춤을 빼요.'),
        ('unify_keep_layout', '원본 쪽 구성 유지', '보고서별 쪽 수·시작 쪽을 원본과 같게 맞춰요.'),
        (
          'unify_full_format',
          '전체 서식 맞추기',
          '글꼴·크기뿐 아니라 색·밑줄·정렬·여백·내어쓰기도 맞춰요.',
        ),
      ];
      for (final o in coreOptions.where(
        (o) => o.$1 != 'unify_exclude_tables' || showTableOptions,
      )) {
        core.add(unifyRow(o));
      }
      for (final o in advancedOptionList) {
        adv(cardOption(o.$1));
        advanced.add(unifyRow(o));
      }
    } else if (optionMode == 'all') {
      // 끄면 기존 자간은 그대로 두고 서식만 적용한다(서식 적용).
      core.addAll([
        optionRow(
          const Key('includeSpacingSwitch'),
          '자간 조정 포함',
          includeSpacing,
          locked ? null : (on) => command('set_include_spacing', [on]),
          imageKey: 'all_include_spacing',
        ),
        if (!includeSpacing) optionHint('기존 자간은 그대로 두고 서식만 적용해요.'),
        // 켜면 표 관련 작업을 모두 빼고 정리한다(제목·개요 서식 표는 정리).
        if (showTableOptions)
          optionRow(
            const Key('excludeTablesSwitch'),
            '표 제외',
            excludeTables,
            locked ? null : (on) => command('set_exclude_tables', [on]),
          ),
        if (excludeTables)
          optionHint('표 관련 작업은 모두 빼고 정리해요. 제목·개요 서식 표는 정리해요.'),
      ]);
      adv(cellImageOn);
      adv(cardOption('all_exclude_linespacing'));
      adv(cardOption('all_exclude_pagefit'));
      advanced.addAll([
        optionRow(
          Key(cellImageKey),
          '표 셀 그림을 배경으로 변경',
          cellImageOn,
          cardChange(cellImage),
        ),
        optionRow(
          const Key('allLinespacingSwitch'),
          '줄 간격 적용 제외',
          cardOption('all_exclude_linespacing'),
          cardChange('all_exclude_linespacing'),
        ),
        // 켜면 문단 아래 간격 페이지 맞춤·관련 문단 페이지 배치를 뺀다.
        optionRow(
          const Key('allExcludePagefitSwitch'),
          '페이지 맞춤 제외',
          cardOption('all_exclude_pagefit'),
          cardChange('all_exclude_pagefit'),
        ),
        if (cardOption('all_exclude_pagefit'))
          optionHint('문단 아래 간격 페이지 맞춤·관련 문단 페이지 배치를 빼요.'),
      ]);
    }
    if (core.isEmpty && advanced.isEmpty) return const SizedBox.shrink();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const SizedBox(height: 8),
        ...core,
        if (advanced.isNotEmpty) advancedOptions(optionMode, advanced, advancedOn),
        optionHint('여기서 바꾼 값은 설정 화면과 아래 세부 작업에도 똑같이 반영돼요.'),
      ],
    );
  }

  // ---- 서식 관리: 예시 보고서를 끌어다 놓아 서식 복제, 이름 바꾸기·세부 수정·삭제 ----
  Map get formatTask => state['format_task'] as Map? ?? const {};

  Future<void> setDropTarget(String target) async {
    try {
      await widget.api('set_drop_target', [
        target == 'documents' && settingsVisible ? 'manual_documents' : target,
      ]);
    } catch (_) {}
  }

  // 키오스크에서 메뉴 사진을 보고 고르듯, 서식마다 예시 보고서 첫 쪽 그림(스틸컷)과 이름을 카드로 보여 주고 눌러 고른다(알파).
  Future<void> openKiosk() async {
    if (!mounted) return;
    Object? data;
    try {
      data = await widget.api('format_gallery', []);
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text('서식 그림을 불러오지 못했어요: $e')));
      }
      return;
    }
    if (!mounted || data is! List) return;
    final items = data.whereType<Map>().toList();
    final picked = await showDialog<String>(
      context: context,
      builder: (ctx) => Dialog(
        key: const Key('formatKioskDialog'),
        insetPadding: const EdgeInsets.all(24),
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 1000, maxHeight: 760),
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text('서식 고르기', style: Theme.of(ctx).textTheme.titleLarge),
                const SizedBox(height: 4),
                const Text(
                  '예시 보고서 첫 쪽 그림을 보고 원하는 서식 카드를 누르세요. 누르면 바로 그 서식으로 바뀌어요.',
                ),
                const SizedBox(height: 12),
                Expanded(
                  child: GridView.extent(
                    maxCrossAxisExtent: 240,
                    childAspectRatio: 0.5,
                    mainAxisSpacing: 12,
                    crossAxisSpacing: 12,
                    children: [for (final p in items) kioskCard(ctx, p)],
                  ),
                ),
                Align(
                  alignment: Alignment.centerRight,
                  child: TextButton(
                    onPressed: () => Navigator.pop(ctx),
                    child: const Text('닫기'),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
    if (picked == null) return;
    // 카드 아래 버튼은 'example:<id>'·'samples:<id>'·'manage:<id>', 카드 자체를 누르면 '<id>'.
    final cut = picked.indexOf(':');
    final action = cut < 0 ? 'select' : picked.substring(0, cut);
    final id = cut < 0 ? picked : picked.substring(cut + 1);
    if (action != 'samples' && id != '${state['profile'] ?? ''}') {
      await command('set_profile', [id]);
    }
    switch (action) {
      case 'example':
        await command('show_format_example');
      case 'samples':
        await command('open_format_samples');
      case 'manage':
        openFormats();
    }
  }

  Widget kioskCard(BuildContext ctx, Map p) {
    final active = p['active'] == true;
    final image = p['image'];
    final scheme = Theme.of(ctx).colorScheme;
    Widget picture;
    if (image is String && image.startsWith('data:image')) {
      picture = Image.memory(
        base64Decode(image.substring(image.indexOf(',') + 1)),
        fit: BoxFit.contain,
      );
    } else {
      picture = Container(
        color: scheme.surfaceContainerHighest,
        alignment: Alignment.center,
        padding: const EdgeInsets.all(12),
        child: const Text(
          "예시 그림 없음\n'서식 예시 확인'을 누르면 그림이 생겨요",
          textAlign: TextAlign.center,
        ),
      );
    }
    final organization = '${p['organization'] ?? ''}';
    return Card(
      key: Key('kioskCard-${p['id']}'),
      clipBehavior: Clip.antiAlias,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(12),
        side: BorderSide(
          color: active ? scheme.primary : scheme.outlineVariant,
          width: active ? 3 : 1,
        ),
      ),
      child: InkWell(
        onTap: () => Navigator.pop(ctx, '${p['id']}'),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Expanded(
              child: Padding(padding: const EdgeInsets.all(6), child: picture),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(8, 2, 8, 10),
              child: Text(
                '${active ? '✔ ' : ''}${p['title'] ?? p['name']}${organization.isNotEmpty ? '\n$organization' : ''}',
                textAlign: TextAlign.center,
                maxLines: 3,
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(fontWeight: FontWeight.bold),
              ),
            ),
            // 첫째 줄: 이 서식의 예시 확인 / 둘째 줄: 서식예시 폴더 · 서식관리 (2026-10-23 사용자 요청)
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: 8),
              child: OutlinedButton.icon(
                key: Key('kioskExample-${p['id']}'),
                onPressed: () => Navigator.pop(ctx, 'example:${p['id']}'),
                icon: const Icon(Icons.preview_outlined, size: 16),
                label: const Text('서식예시 확인'),
                style: OutlinedButton.styleFrom(
                  visualDensity: VisualDensity.compact,
                ),
              ),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(8, 4, 8, 8),
              child: Row(
                children: [
                  Expanded(
                    child: TextButton(
                      key: Key('kioskSamples-${p['id']}'),
                      onPressed: () => Navigator.pop(ctx, 'samples:${p['id']}'),
                      style: TextButton.styleFrom(
                        visualDensity: VisualDensity.compact,
                      ),
                      child: const FittedBox(child: Text('서식예시 폴더')),
                    ),
                  ),
                  Expanded(
                    child: TextButton(
                      key: Key('kioskManage-${p['id']}'),
                      onPressed: () => Navigator.pop(ctx, 'manage:${p['id']}'),
                      style: TextButton.styleFrom(
                        visualDensity: VisualDensity.compact,
                      ),
                      child: const FittedBox(child: Text('서식관리')),
                    ),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }

  void checkBackendDialog([Object? incoming]) {
    final pending = incoming ?? state['pending_dialog'];
    if (pending is Map && pending['kind'] == 'app_close') {
      if (!appClosing && !backendDialogOpen) {
        unawaited(_prepareHostClose(pending));
      }
      return;
    }
    if (backendDialogOpen || pending is! Map || pending['id'] is! String) {
      return;
    }
    backendDialogOpen = true;
    WidgetsBinding.instance.addPostFrameCallback((_) async {
      if (!mounted) return;
      await showDialog<void>(
        context: context,
        barrierDismissible: false,
        builder: (_) => BackendDialog(api: widget.api, data: pending),
      );
      backendDialogOpen = false;
      if (mounted) await refresh();
    });
  }

  Future<void> _prepareHostClose(Map request) async {
    setState(() => appClosing = true);
    var accepted = false;
    try {
      await widget.api('acknowledge_close', [request['id']]);
      accepted = !busy && mounted && await CloseGuards.confirmWork(context) && await CloseGuards.prepareAll();
      // An unregistered dialog may hold edits or a pending RPC: fail closed.
      if (!mounted) return;
      final route = ModalRoute.of(context);
      accepted = accepted && (route == null || route.isCurrent == true);
      final result = await widget.api('resolve_dialog', [
        request['id'],
        accepted,
      ]);
      accepted = accepted && result is Map && result['accepted'] == true;
    } catch (_) {
      accepted = false;
    }
    if (mounted && !accepted) {
      setState(() => appClosing = false);
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('종료를 취소했습니다. 저장 중이면 완료 후 다시 닫아 주세요.')),
      );
    }
  }

  Future<void> openTools(String name) async {
    if (!mounted) return;
    if (state['doc_hints'] is Map) await setDropTarget('manual_documents');
    if (!mounted) return;
    await Navigator.of(context).push(
      MaterialPageRoute<void>(
        builder: (_) => DocumentToolsWorkspace(api: widget.api, initial: name),
      ),
    );
    if (state['doc_hints'] is Map) await setDropTarget('documents');
    await refresh();
  }

  Future<void> openProfile(String identifier) async {
    await showDialog<void>(
      context: context,
      builder: (_) => ProfileEditor(api: widget.api, identifier: identifier),
    );
    await refresh();
  }

  Future<void> showStages() async {
    await showDialog<void>(
      context: context,
      builder: (ctx) => ValueListenableBuilder<int>(
        valueListenable: stateVersion,
        builder: (_, _, _) => AlertDialog(
          title: const Text('세부 작업 선택'),
          content: SizedBox(
            width: 620,
            height: 480,
            child: ListView(
              children: [
                for (final stage in state['stages'] as List? ?? [])
                  CheckboxListTile(
                    title: Text('${stage['label']}'),
                    value: stage['on'] == true || stage['enabled'] == true,
                    onChanged: locked
                        ? null
                        : (value) => command('set_stage', [
                            stage['key'],
                            value == true,
                          ]),
                  ),
              ],
            ),
          ),
          actions: [
            TextButton(
              onPressed: locked
                  ? null
                  : () => command('stage_config', [
                      'all',
                      {'enabled': true},
                    ]),
              child: const Text('전체 선택'),
            ),
            TextButton(
              onPressed: locked
                  ? null
                  : () => command('stage_config', [
                      'all',
                      {'enabled': false},
                    ]),
              child: const Text('전체 해제'),
            ),
            TextButton(
              onPressed: locked
                  ? null
                  : () => command('stage_config', ['defaults', {}]),
              child: const Text('기본값 복원'),
            ),
            TextButton(
              onPressed: locked
                  ? null
                  : () => command('set_stage_default', [true]),
              child: const Text('현재 구성을 기본값으로'),
            ),
            FilledButton(
              onPressed: () => Navigator.pop(ctx),
              child: const Text('닫기'),
            ),
          ],
        ),
      ),
    );
  }

  Future<void> openFormats() async {
    // 창이 열려 있는 동안 끌어 놓은 파일은 문서 목록이 아니라 서식 복제로 간다.
    await setDropTarget('format');
    if (!mounted) return;
    setState(() => formatNotice = null);
    await showDialog<void>(
      context: context,
      builder: (ctx) => ValueListenableBuilder<int>(
        valueListenable: stateVersion,
        builder: (ctx, _, _) => formatManager(ctx),
      ),
    );
    await setDropTarget('documents');
    refresh();
  }

  Future<void> renameFormat(Map p) async {
    final result = await showDialog<(String, String)>(
      context: context,
      builder: (ctx) => RenameFormatDialog(
        name: '${p['title'] ?? ''}',
        organization: '${p['organization'] ?? ''}',
      ),
    );
    if (result != null) {
      await command('rename_profile', [p['id'], result.$1, result.$2]);
    }
  }

  Future<void> deleteFormat(Map p) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('서식 삭제'),
        content: Text("'${p['name']}' 서식을 삭제할까요?\n삭제하면 되돌릴 수 없어요."),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx, false),
            child: const Text('취소'),
          ),
          FilledButton(
            key: const Key('confirmDeleteFormat'),
            style: FilledButton.styleFrom(
              backgroundColor: _s.dangerFill,
            ),
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('삭제'),
          ),
        ],
      ),
    );
    if (ok == true) await command('delete_profile', [p['id']]);
  }

  Widget formatRow(Map p) {
    final active = p['active'] == true;
    final builtin = p['builtin'] == true;
    final organization = '${p['organization'] ?? ''}';
    final source = '${p['source'] ?? ''}';
    return Container(
      margin: const EdgeInsets.only(bottom: 8),
      padding: const EdgeInsets.fromLTRB(14, 10, 8, 10),
      decoration: BoxDecoration(
        color: active ? _c.accentSoft : _c.surface,
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: active ? _c.accent : _c.line),
      ),
      child: Row(
        children: [
          Icon(
            active ? Icons.check_circle : Icons.description_outlined,
            color: active ? _c.accent : _s.faint,
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Wrap(
                  spacing: 6,
                  crossAxisAlignment: WrapCrossAlignment.center,
                  children: [
                    Text(
                      '${p['title'] ?? p['name']}',
                      style: const TextStyle(fontWeight: FontWeight.w700),
                    ),
                    if (organization.isNotEmpty)
                      Text(
                        '· $organization',
                        style: TextStyle(color: _c.muted, fontSize: 12),
                      ),
                    if (active)
                      Text(
                        '사용 중',
                        style: TextStyle(
                          color: _c.accent,
                          fontSize: 12,
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                  ],
                ),
                const SizedBox(height: 2),
                Text(
                  builtin
                      ? '앱에 들어 있는 기본 공문서 서식'
                      : (source.isNotEmpty ? '예시 보고서: $source' : '직접 만든 서식'),
                  style: TextStyle(fontSize: 12, color: _c.muted),
                  overflow: TextOverflow.ellipsis,
                ),
                if (p['coverage'] is Map)
                  Text(
                    '서식 요소 ${(p['coverage'] as Map)['total']}개 중 '
                    '${(p['coverage'] as Map)['applied']}개 복제',
                    style: TextStyle(fontSize: 11, color: _s.faint),
                  ),
              ],
            ),
          ),
          Wrap(
            spacing: 2,
            children: [
              if (!active)
                TextButton(
                  key: Key('useFormat-${p['id']}'),
                  onPressed: locked
                      ? null
                      : () => command('set_profile', [p['id']]),
                  child: const Text('사용'),
                ),
              TextButton(
                key: Key('editFormat-${p['id']}'),
                onPressed: locked ? null : () => openProfile('${p['id']}'),
                child: const Text('세부 수정'),
              ),
              if (!builtin) ...[
                TextButton(
                  key: Key('renameFormat-${p['id']}'),
                  onPressed: locked ? null : () => renameFormat(p),
                  child: const Text('이름 바꾸기'),
                ),
                TextButton(
                  key: Key('deleteFormat-${p['id']}'),
                  style: TextButton.styleFrom(
                    foregroundColor: _c.danger,
                  ),
                  onPressed: locked ? null : () => deleteFormat(p),
                  child: const Text('삭제'),
                ),
              ],
            ],
          ),
        ],
      ),
    );
  }

  Widget formatManager(BuildContext ctx) {
    final analyzing = formatTask['busy'] == true;
    final file = '${formatTask['file'] ?? ''}';
    final status = '${state['status'] ?? ''}';
    return Dialog(
      insetPadding: const EdgeInsets.all(20),
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 760, maxHeight: 680),
        child: Padding(
          padding: const EdgeInsets.fromLTRB(24, 20, 24, 16),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Row(
                children: [
                  Icon(Icons.style_outlined, color: _c.accent),
                  const SizedBox(width: 10),
                  const Expanded(
                    child: Text(
                      '서식 관리',
                      style: TextStyle(
                        fontSize: 20,
                        fontWeight: FontWeight.w800,
                      ),
                    ),
                  ),
                  IconButton(
                    tooltip: '닫기',
                    onPressed: () => Navigator.pop(ctx),
                    icon: const Icon(Icons.close),
                  ),
                ],
              ),
              const SizedBox(height: 12),
              SegmentedButton<int>(
                segments: const [
                  ButtonSegment(value: 0, label: Text('문단 계층')),
                  ButtonSegment(value: 1, label: Text('제목/개요 서식 표')),
                  ButtonSegment(value: 2, label: Text('기본 데이터 표')),
                ],
                selected: {formatSection},
                onSelectionChanged: (selection) {
                  formatSection = selection.first;
                  stateVersion.value++;
                },
              ),
              const SizedBox(height: 12),
              if (formatSection == 2)
                Flexible(
                  child: TableTemplatePanel(api: widget.api, running: running),
                )
              else ...[
                Text(
                  formatSection == 0
                      ? '프로파일의 세부 수정에서 문단 계층의 글꼴·크기·들여쓰기를 관리합니다.'
                      : '프로파일의 예시 보기와 세부 수정에서 제목·개요 표의 칸별 서식을 관리합니다.',
                ),
                const SizedBox(height: 12),
                Container(
                  key: const Key('formatDropZone'),
                  padding: const EdgeInsets.all(18),
                  decoration: BoxDecoration(
                    color: _c.accentSoft,
                    borderRadius: BorderRadius.circular(18),
                    border: Border.all(
                      color: _s.dropBorder,
                      width: 1.5,
                    ),
                  ),
                  child: Column(
                    children: [
                      Icon(
                        Icons.file_copy_outlined,
                        size: 30,
                        color: _c.accent,
                      ),
                      const SizedBox(height: 8),
                      const Text(
                        '예시 보고서(HWP·HWPX)를 이 창에 끌어다 놓으세요',
                        style: TextStyle(
                          fontWeight: FontWeight.w700,
                          fontSize: 15,
                        ),
                        textAlign: TextAlign.center,
                      ),
                      const SizedBox(height: 4),
                      Text(
                        '제목·개요 표, 항목기호 문장, 표의 글꼴·크기·문단 모양을 분석해 새 서식으로 복제해요. '
                        '분석이 끝나면 이름과 세부값을 확인하는 창이 열리고, 저장하면 바로 이 서식을 써요.',
                        style: TextStyle(
                          fontSize: 12,
                          color: _c.muted,
                          height: 1.5,
                        ),
                        textAlign: TextAlign.center,
                      ),
                      const SizedBox(height: 12),
                      Wrap(
                        spacing: 8,
                        runSpacing: 8,
                        alignment: WrapAlignment.center,
                        children: [
                          FilledButton.icon(
                            key: const Key('addFormatFile'),
                            onPressed: locked || analyzing
                                ? null
                                : () => command('add_format_file'),
                            icon: const Icon(
                              Icons.folder_open_outlined,
                              size: 18,
                            ),
                            label: const Text('파일에서 고르기'),
                          ),
                          OutlinedButton.icon(
                            key: const Key('writeFormatExample'),
                            onPressed: locked || analyzing
                                ? null
                                : () => command('write_format_example'),
                            icon: const Icon(Icons.edit_note_rounded, size: 18),
                            label: const Text('예시 직접 작성'),
                          ),
                        ],
                      ),
                      if (analyzing) ...[
                        const SizedBox(height: 14),
                        const LinearProgressIndicator(minHeight: 3),
                        const SizedBox(height: 6),
                        Text(
                          '서식 분석 중 · $file',
                          style: TextStyle(
                            fontSize: 12,
                            color: _c.accent,
                            fontWeight: FontWeight.w600,
                          ),
                        ),
                      ],
                    ],
                  ),
                ),
                if (formatNotice != null) ...[
                  const SizedBox(height: 8),
                  Text(
                    formatNotice!,
                    style: TextStyle(
                      color: _c.danger,
                      fontSize: 12,
                    ),
                  ),
                ] else if (!analyzing && status.contains('서식')) ...[
                  const SizedBox(height: 8),
                  Text(
                    status,
                    style: TextStyle(color: _c.muted, fontSize: 12),
                  ),
                ],
                const SizedBox(height: 16),
                Text(
                  '서식 목록 (${profiles.length}개)',
                  style: TextStyle(
                    fontWeight: FontWeight.w700,
                    color: _s.faint,
                    fontSize: 12,
                  ),
                ),
                const SizedBox(height: 8),
                Flexible(
                  child: ListView(
                    shrinkWrap: true,
                    children: [for (final p in profiles) formatRow(p as Map)],
                  ),
                ),
                const SizedBox(height: 8),
                Text(
                  '사용 중인 서식은 한 번에 적용(서식 적용) 작업에서 써요. 기본 서식은 지울 수 없고, 세부 수정하면 새 서식으로 저장돼요.',
                  style: TextStyle(fontSize: 12, color: _s.faint),
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }

  Widget profilePicker() {
    final ids = profiles.map((p) => '${p['id']}').toList();
    final current = '${state['profile'] ?? ''}';
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        InputDecorator(
          decoration: const InputDecoration(
            labelText: '적용할 서식',
            contentPadding: EdgeInsets.symmetric(horizontal: 14, vertical: 4),
          ),
          child: DropdownButtonHideUnderline(
            child: DropdownButton<String>(
              isExpanded: true,
              value: ids.contains(current) ? current : null,
              hint: const Text('서식을 불러오는 중이에요'),
              items: [
                for (final p in profiles)
                  DropdownMenuItem(
                    value: '${p['id']}',
                    child: Text(
                      '${p['name']}',
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
              ],
              onChanged: locked
                  ? null
                  : (v) {
                      if (v != null && v != current) {
                        command('set_profile', [v]);
                      }
                    },
            ),
          ),
        ),
        const SizedBox(height: 4),
        // 좁은 창(설정)에서도 잘리지 않게 버튼은 폭이 모자라면 다음 줄로 넘긴다.
        Wrap(
          spacing: 4,
          children: [
            Tooltip(
              message: '서식마다 예시 보고서 첫 쪽 그림을 보며 키오스크처럼 골라요',
              child: TextButton(
                key: const Key('formatKioskButton'),
                onPressed: locked ? null : openKiosk,
                child: const Text('썸네일로 선택'),
              ),
            ),
            // 고른 서식을 예시 보고서(제목·개요·중제목·항목기호 문장·표·붙임)에 입혀 한/글로 미리 보여 준다.
            Tooltip(
              message:
                  '고른 서식을 입힌 예시 보고서를 한/글로 보여 줘요(서식마다 처음 한 번 1분쯤 걸려 만들고, 그다음부터는 보관한 예시를 바로 열어요)',
              child: TextButton(
                key: const Key('formatExampleButton'),
                onPressed: locked ? null : () => command('show_format_example'),
                child: const Text('서식 예시 확인'),
              ),
            ),
            // 서식예시 폴더(C:\HWP_AUTODOCFIT\서식예시)를 연다. 예시 파일을 한/글에서 고쳐 저장하면 '한 번에 적용' 때 반영된다.
            Tooltip(
              message:
                  '서식마다 예시 HWPX가 든 폴더를 열어요. 예시 파일을 고쳐 저장하면 다음 한 번에 적용 때 바뀐 서식이 반영돼요',
              child: TextButton(
                key: const Key('formatSamplesButton'),
                onPressed: locked ? null : () => command('open_format_samples'),
                child: const Text('서식예시 폴더'),
              ),
            ),
            Tooltip(
              message: '예시 보고서를 끌어다 놓아 서식 복제 · 이름 바꾸기 · 세부 수정 · 삭제',
              child: TextButton(
                key: const Key('openFormatsButton'),
                onPressed: locked ? null : openFormats,
                child: const Text('서식 관리'),
              ),
            ),
          ],
        ),
      ],
    );
  }

  Widget stagePanel() {
    final saved = state['default_saved'] == true;
    return panel(
      Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          sectionTitle(
            Icons.checklist_rounded,
            '세부 작업  $stagesOn/${stages.length}',
            stagesChanged
                ? '처음 기본값과 다르게 조정했어요.${saved ? ' 다음 실행에도 이 구성을 써요.' : ''}'
                : '모든 세부 작업을 표시해요. 끄면 그 단계는 건너뛰어요.',
          ),
          const SizedBox(height: 8),
          Text(
            '${stages.length}개 중 $stagesOn개 사용',
            key: const Key('stageSummary'),
            style: const TextStyle(fontWeight: FontWeight.w600),
          ),
          Text(
            '묶음 제목을 눌러 펼치고, 묶음 전체 켜기·끄기로 한꺼번에 바꿀 수 있어요. 카드의 옵션과 같은 설정이라 어느 쪽에서 바꿔도 서로 맞춰져요.',
            style: TextStyle(fontSize: 12, color: _s.faint),
          ),
          const SizedBox(height: 12),
          const Divider(),
          const SizedBox(height: 8),
          StageBoard(
            stages: stages,
            locked: locked,
            onToggle: (key, on) => command('set_stage', [key, on]),
          ),
          const Divider(),
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            value: saved,
            onChanged: locked ? null : (v) => command('set_stage_default', [v]),
            title: const Text('다음 실행에도 이 구성 사용'),
            subtitle: Text(
              saved ? '바꾸는 즉시 저장돼요.' : '끄면 이번 실행에만 적용하고, 다음에는 처음 기본값으로 시작해요.',
              style: TextStyle(fontSize: 12, color: _c.muted),
            ),
          ),
          Wrap(
            spacing: 8,
            children: [
              TextButton.icon(
                onPressed: locked || !stagesChanged
                    ? null
                    : () => command('reset_stages'),
                icon: const Icon(Icons.restart_alt, size: 18),
                label: const Text('처음 기본값으로'),
              ),
              TextButton.icon(
                onPressed: locked ? null : showStages,
                icon: const Icon(Icons.tune, size: 18),
                label: const Text('단계별 수치 조정'),
              ),
            ],
          ),
        ],
      ),
    );
  }

  Widget rangePanel() {
    final problem = rangeError;
    return panel(
      Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Wrap(
            spacing: 16,
            runSpacing: 12,
            crossAxisAlignment: WrapCrossAlignment.center,
            alignment: WrapAlignment.spaceBetween,
            children: [
              ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 420),
                child: sectionTitle(
                  Icons.auto_stories_outlined,
                  '작업할 쪽 범위',
                  '보통은 문서 전체를 정리해요. 일부만 고칠 때 쪽을 지정하세요.',
                ),
              ),
              SegmentedButton<bool>(
                segments: const [
                  ButtonSegment(value: false, label: Text('문서 전체')),
                  ButtonSegment(value: true, label: Text('쪽 지정')),
                ],
                selected: {rangeOn},
                onSelectionChanged: locked
                    ? null
                    : (v) {
                        setState(() => rangeOn = v.first);
                        command('set_range', [
                          rangeOn,
                          rangeStart.text.trim(),
                          rangeEnd.text.trim(),
                        ]);
                      },
              ),
            ],
          ),
          if (rangeOn) ...[
            const SizedBox(height: 18),
            Row(
              children: [
                Expanded(child: pageField(rangeStart, '시작 쪽')),
                const Padding(
                  padding: EdgeInsets.symmetric(horizontal: 12),
                  child: Text('~'),
                ),
                Expanded(child: pageField(rangeEnd, '끝 쪽')),
              ],
            ),
            if (problem != null)
              Padding(
                padding: const EdgeInsets.only(top: 8),
                child: Text(
                  problem,
                  style: TextStyle(
                    color: _c.danger,
                    fontSize: 13,
                  ),
                ),
              ),
          ],
        ],
      ),
    );
  }

  Widget pageField(TextEditingController controller, String label) => TextField(
    controller: controller,
    enabled: !locked,
    keyboardType: TextInputType.number,
    inputFormatters: [FilteringTextInputFormatter.digitsOnly],
    decoration: InputDecoration(labelText: label, suffixText: '쪽'),
    onChanged: (_) => setState(() {}),
    onSubmitted: (_) => primaryShortcut(),
  );

  // ---- 3. 진행 과정 -------------------------------------------------

  Widget progress() {
    // 기능별 맞춤 진행 화면(알파). 예전 엔진처럼 live 값이 없으면 아래 단계 목록 화면을 그대로 쓴다.
    final live = state['live'];
    if (live is Map && live.isNotEmpty) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          heading(
            running || live['finished'] == true
                ? '${live['title']}'
                : '진행 상황을 확인하세요',
            '${live['message'] ?? ''}',
          ),
          panel(LiveProgress(live: live, onShowLog: showLog,
              onCancel: activeJobId == null ? null : cancelActiveJob)),
        ],
      );
    }
    final guide = state['guide'] as Map? ?? {};
    final steps = guide['steps'] as List? ?? [];
    final current = guide['current'] as int?;
    final done = (guide['done'] as List? ?? []).cast<int>();
    final finished = !running && results.isNotEmpty;
    final ratio = steps.isEmpty
        ? 0.0
        : finished
        ? 1.0
        : done.length / steps.length;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        heading(
          running
              ? '문서를 정리하고 있어요'
              : finished
              ? '정리가 끝났어요'
              : '진행 상황을 확인하세요',
          '${guide['message'] ?? '작업을 시작하면 지금 하는 일을 여기에서 알려 드려요.'}',
        ),
        panel(
          Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              if (steps.isNotEmpty) ...[
                Row(
                  children: [
                    Expanded(
                      child: ClipRRect(
                        borderRadius: BorderRadius.circular(8),
                        child: LinearProgressIndicator(
                          minHeight: 8,
                          value: running && ratio == 0 ? null : ratio,
                          backgroundColor: _s.track,
                        ),
                      ),
                    ),
                    const SizedBox(width: 14),
                    Text(
                      '${finished ? steps.length : done.length}/${steps.length} 단계',
                      style: TextStyle(fontSize: 12, color: _c.muted),
                    ),
                  ],
                ),
                const SizedBox(height: 20),
              ],
              for (var i = 0; i < steps.length; i++)
                guideStep(
                  i,
                  '${steps[i]}',
                  active: i == current,
                  finished:
                      done.contains(i) || (current != null && i < current),
                ),
              const SizedBox(height: 12),
              Text(
                '선택한 세부 작업에 따라 일부 단계는 건너뛸 수 있어요.',
                style: TextStyle(fontSize: 12, color: _s.faint),
              ),
              if (state['status'] != null && '${state['status']}'.isNotEmpty)
                Padding(
                  padding: const EdgeInsets.only(top: 6),
                  child: Text(
                    '${state['status']}',
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(fontSize: 12, color: _c.muted),
                  ),
                ),
              const SizedBox(height: 16),
              TextButton.icon(
                onPressed: showLog,
                icon: const Icon(Icons.receipt_long_outlined),
                label: const Text('상세 작업 로그'),
              ),
            ],
          ),
        ),
      ],
    );
  }

  Widget guideStep(
    int index,
    String text, {
    required bool active,
    required bool finished,
  }) => Container(
    margin: const EdgeInsets.only(bottom: 8),
    padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
    decoration: BoxDecoration(
      color: active ? _c.accentSoft : Colors.transparent,
      borderRadius: BorderRadius.circular(14),
    ),
    child: Row(
      children: [
        CircleAvatar(
          radius: 14,
          backgroundColor: active
              ? _c.accentFill
              : finished
              ? _c.successSoft
              : _s.track,
          child: active && running
              ? SizedBox(
                  width: 14,
                  height: 14,
                  child: CircularProgressIndicator(
                    strokeWidth: 2,
                    color: _c.onAccent,
                  ),
                )
              : finished
              ? Icon(Icons.check, size: 16, color: _c.mint)
              : Text(
                  '${index + 1}',
                  style: TextStyle(
                    fontSize: 12,
                    color: active ? _c.onAccent : _c.muted,
                  ),
                ),
        ),
        const SizedBox(width: 14),
        Expanded(
          child: Text(
            text,
            style: TextStyle(
              height: 1.5,
              fontWeight: active ? FontWeight.w700 : FontWeight.w500,
              color: active
                  ? _c.accentDeep
                  : finished
                  ? _c.textSecondary
                  : _c.faint,
            ),
          ),
        ),
      ],
    ),
  );

  // ---- 4. 결과 확인 -------------------------------------------------

  Widget _buildCatImage(String catImage) {
    try {
      final commaIndex = catImage.indexOf(',');
      final base64Str = commaIndex >= 0
          ? catImage.substring(commaIndex + 1)
          : catImage;
      final bytes = base64Decode(base64Str);
      return Image.memory(
        bytes,
        key: const Key('savingsCatImage'),
        height: 80,
        fit: BoxFit.contain,
      );
    } catch (_) {
      return const SizedBox.shrink();
    }
  }

  Widget _savingsCard() {
    final msg = completion['savings_message']?.toString() ?? '';
    if (msg.isEmpty) return const SizedBox.shrink();
    final catImage = completion['cat_image']?.toString() ?? '';
    return Padding(
      padding: const EdgeInsets.only(bottom: 16),
      child: panel(
        Center(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              if (catImage.isNotEmpty) _buildCatImage(catImage),
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 8),
                child: Text(
                  msg,
                  key: const Key('savingsMessageText'),
                  textAlign: TextAlign.center,
                  style: TextStyle(
                    fontSize: 16,
                    fontWeight: FontWeight.w700,
                    color: _s.strongText,
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget outcome() => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      heading('작업 결과를 확인하세요', '${state['status'] ?? '작업이 끝나면 저장된 문서가 표시됩니다.'}'),
      _savingsCard(),
      if (completion.isNotEmpty ||
          formatReview.isNotEmpty ||
          failures.isNotEmpty)
        panel(
          Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              sectionTitle(
                Icons.fact_check_outlined,
                '작업 메시지와 검수 결과',
                '완료 안내와 확인이 필요한 내용을 이 화면에서 확인할 수 있어요.',
              ),
              if ('${completion['message'] ?? ''}'.isNotEmpty)
                Padding(
                  padding: const EdgeInsets.only(top: 14),
                  child: Text(
                    '${completion['message']}',
                    style: const TextStyle(fontWeight: FontWeight.w700),
                  ),
                ),
              for (final line in completion['details'] as List? ?? const [])
                Padding(
                  padding: const EdgeInsets.only(top: 6),
                  child: Text('• $line', style: TextStyle(color: _c.muted)),
                ),
              if (completion['report'] is String &&
                  '${completion['report']}'.isNotEmpty)
                Padding(
                  padding: const EdgeInsets.only(top: 6),
                  child: Text(
                    '검수 보고서: ${completion['report']}',
                    style: TextStyle(color: _c.muted),
                  ),
                ),
              if (failures.isNotEmpty) ...[
                const Padding(
                  padding: EdgeInsets.only(top: 14),
                  child: Text(
                    '실패한 문서',
                    style: TextStyle(fontWeight: FontWeight.w700),
                  ),
                ),
                for (final entry in failures.entries)
                  Padding(
                    padding: const EdgeInsets.only(top: 5),
                    child: Text(
                      '• ${entry.key}: ${entry.value}',
                      style: TextStyle(color: _s.failText),
                    ),
                  ),
              ],
              if (formatReview.isNotEmpty) ...[
                const Padding(
                  padding: EdgeInsets.only(top: 14),
                  child: Text(
                    '서식 통일 저장 후 검수',
                    style: TextStyle(fontWeight: FontWeight.w700),
                  ),
                ),
                Text(
                  '${_formatReviewStatus(formatReview['status'])} · 검사 문장 ${formatReview['checked'] ?? 0}개 · 불일치 ${(formatReview['issues'] as List? ?? const []).length}개 · 판정 보류 ${(formatReview['not_checkable'] as List? ?? const []).length}개',
                  style: TextStyle(color: _c.muted),
                ),
                for (final item in formatReview['issues'] as List? ?? const [])
                  Text(
                    '• ${item['text'] ?? item}',
                    style: TextStyle(color: _s.failText),
                  ),
                for (final item
                    in formatReview['not_checkable'] as List? ?? const [])
                  Text(
                    '• 판정 보류: ${item['marker'] ?? ''} / ${item['role'] ?? ''} · ${(item['fields'] as List? ?? const []).join(', ')}',
                    style: TextStyle(color: _c.muted),
                  ),
                for (final item
                    in formatReview['unresolved'] as List? ?? const [])
                  Text(
                    '• 대표값 미확정: ${item['text'] ?? ''} · ${(item['fields'] as List? ?? const []).join(', ')}',
                    style: TextStyle(color: _s.failText),
                  ),
                if ('${formatReview['error'] ?? ''}'.isNotEmpty)
                  Text(
                    '검수 오류: ${formatReview['error']}',
                    style: TextStyle(color: _s.failText),
                  ),
              ],
            ],
          ),
        ),
      if (completion.isNotEmpty ||
          formatReview.isNotEmpty ||
          failures.isNotEmpty)
        const SizedBox(height: 16),
      panel(
        Column(
          children: [
            Icon(
              results.isEmpty ? Icons.inbox_outlined : Icons.task_alt_rounded,
              size: 56,
              color: _c.accent,
            ),
            const SizedBox(height: 18),
            Text(
              results.isEmpty
                  ? '아직 저장된 결과가 없어요.'
                  : '저장된 결과 ${results.length}개 · 원본은 그대로 있어요.',
            ),
            const SizedBox(height: 8),
            for (var i = 0; i < results.length; i++)
              ListTile(
                contentPadding: EdgeInsets.zero,
                leading: const Icon(Icons.description_outlined),
                title: Text(
                  '${results[i]['name'] ?? ''}',
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                ),
                subtitle: Text(
                  [
                    if ('${results[i]['source'] ?? ''}'.isNotEmpty)
                      '원본: ${results[i]['source']}',
                    if (results[i]['pages'] != null) '${results[i]['pages']}쪽',
                  ].join(' · '),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(fontSize: 12, color: _s.faint),
                ),
                trailing: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    IconButton(
                      tooltip: '결과 파일 열기',
                      onPressed: busy
                          ? null
                          : () => command('open_result', [i]),
                      icon: const Icon(Icons.open_in_new),
                    ),
                    IconButton(
                      tooltip: '폴더에서 보기',
                      onPressed: busy
                          ? null
                          : () => command('show_result', [i]),
                      icon: const Icon(Icons.folder_open_outlined),
                    ),
                  ],
                ),
              ),
            const SizedBox(height: 20),
            FilledButton.icon(
              onPressed: results.isEmpty || busy
                  ? null
                  : () => command('open_results'),
              icon: const Icon(Icons.open_in_new),
              label: Text(results.length > 1 ? '결과 모두 열기' : '결과 파일 열기'),
            ),
          ],
        ),
      ),
    ],
  );

  Map get completion => state['completion'] as Map? ?? const {};
  Map get formatReview => state['format_review'] as Map? ?? const {};
  @override
  Map get failures => state['failures'] as Map? ?? const {};

  String _formatReviewStatus(Object? status) => switch (status) {
    'passed' => '검수 통과',
    'failed' => '불일치 남음',
    'incomplete' => '일부 판정 보류',
    'error' => '검수 오류',
    'not_applicable' => '검사할 문장 없음',
    _ => '${status ?? '결과 확인'}',
  };

  // ---- 하단 실행 막대 ------------------------------------------------

  Widget bottomBar() => Container(
    color: _c.surface,
    padding: const EdgeInsets.fromLTRB(20, 12, 20, 16),
    child: Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        Row(
          children: [
            if (tab > 0)
              TextButton(
                onPressed: () => setState(() => tab--),
                child: const Text('이전'),
              ),
            // 시작 전에 무엇을 어떻게 정리할지 한 줄로 다시 보여 준다.
            Expanded(
              child: tab == 1 && files.isNotEmpty
                  ? Padding(
                      padding: const EdgeInsets.symmetric(horizontal: 12),
                      child: Text(
                        mode == 'file_format'
                            ? '${files.length}개 문서 · $modeTitle · ${conversionTarget.toUpperCase()}로 변환'
                            : '${files.length}개 문서 · $modeTitle · $rangeLabel · 세부 작업 $stagesOn/${stages.length}',
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                        textAlign: TextAlign.right,
                        style: TextStyle(fontSize: 13, color: _c.muted),
                      ),
                    )
                  : const SizedBox(),
            ),
            if (running)
              TextButton(
                onPressed: busy ? null : () => command('stop'),
                child: const Text('작업 중단'),
              ),
            if (tab == 0)
              FilledButton(
                onPressed: locked || files.isEmpty
                    ? null
                    : () => setState(() => tab = 1),
                child: const Text('작업 방식 선택'),
              ),
            if (tab == 1)
              FilledButton.icon(
                onPressed: canStart ? startJob : null,
                icon: const Icon(Icons.play_arrow_rounded),
                label: Text(mode == 'file_format' ? '변환 시작' : '정리 시작'),
              ),
            if (tab == 2)
              FilledButton(
                onPressed: () => setState(() => tab = 3),
                child: const Text('결과 확인'),
              ),
            if (tab == 3)
              FilledButton(
                onPressed: locked
                    ? null
                    : () async {
                        await command('next_job');
                        if (mounted) {
                          setState(() {
                            tab = 0;
                          });
                        }
                      },
                child: const Text('새 작업 시작'),
              ),
          ],
        ),
        const SizedBox(height: 8),
        Text(
          tab < 2
              ? '원본을 보존하고 결과를 별도 파일로 저장해요  ·  Ctrl+Enter로 다음 단계'
              : '원본을 보존하고 결과를 별도 파일로 저장해요  ·  ${state['version'] ?? '알파'}',
          textAlign: TextAlign.center,
          style: TextStyle(fontSize: 11, color: _c.muted),
        ),
      ],
    ),
  );

  // ---- 설정 서랍 ----------------------------------------------------

  /// [설정] 진입. 설정 `settings_ui` 가 'native' 이면 Win32 설정 창을 열고(앱 안 서랍은 열지 않음),
  /// 기본('flutter')이거나 창을 열지 못하면 기존 설정 서랍을 연다.
  Future<void> openSettings() async {
    final result = await openNativeSettingsIfEnabled(widget.api);
    if (!mounted) return;
    if (result.opened) return;
    if (result.message.isNotEmpty) {
      ScaffoldMessenger.maybeOf(context)?.showSnackBar(SnackBar(content: Text(result.message)));
    }
    scaffoldKey.currentState?.openEndDrawer();
  }

  Future<void> showLog() async {
    String logText;
    try {
      final value = await widget.api('get_log', const []);
      logText = value is String ? value : '';
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text('작업 로그를 불러오지 못했어요: $e')));
      }
      return;
    }
    if (!mounted) return;
    await showDialog<void>(
      context: context,
      builder: (dialogContext) => StatefulBuilder(
        builder: (dialogContext, setDialogState) => AlertDialog(
          title: Row(
            children: [
              Icon(Icons.receipt_long_outlined, color: _c.accent),
              SizedBox(width: 10),
              Text('작업 로그'),
            ],
          ),
          content: SizedBox(
            width: 760,
            height: 420,
            child: DecoratedBox(
              decoration: BoxDecoration(
                color: _c.surfaceMuted,
                border: Border.all(color: _c.line),
                borderRadius: BorderRadius.circular(12),
              ),
              child: Scrollbar(
                child: SingleChildScrollView(
                  padding: const EdgeInsets.all(14),
                  child: SelectableText(
                    logText.isEmpty ? '아직 기록된 내용이 없어요.' : logText,
                    key: const Key('flutterLogContents'),
                    style: const TextStyle(
                      fontFamily: 'Consolas',
                      fontSize: 12,
                      height: 1.5,
                    ),
                  ),
                ),
              ),
            ),
          ),
          actions: [
            TextButton.icon(
              key: const Key('copyLogButton'),
              onPressed: logText.isEmpty
                  ? null
                  : () async {
                      await Clipboard.setData(ClipboardData(text: logText));
                      if (mounted) {
                        ScaffoldMessenger.of(context).showSnackBar(
                          const SnackBar(content: Text('작업 로그를 복사했어요.')),
                        );
                      }
                    },
              icon: const Icon(Icons.copy_outlined),
              label: const Text('복사'),
            ),
            TextButton.icon(
              key: const Key('refreshLogButton'),
              onPressed: () async {
                try {
                  final value = await widget.api('get_log', const []);
                  if (dialogContext.mounted) {
                    setDialogState(
                      () => logText = value is String ? value : '',
                    );
                  }
                } catch (_) {
                  if (dialogContext.mounted) {
                    ScaffoldMessenger.of(dialogContext).showSnackBar(
                      const SnackBar(content: Text('로그를 새로 불러오지 못했어요.')),
                    );
                  }
                }
              },
              icon: const Icon(Icons.refresh),
              label: const Text('새로 고침'),
            ),
            TextButton.icon(
              key: const Key('clearLogButton'),
              onPressed: running
                  ? null
                  : () async {
                      try {
                        final value = await widget.api('clear_log', const []);
                        if (dialogContext.mounted) {
                          setDialogState(
                            () => logText = value is String ? value : '',
                          );
                        }
                      } catch (_) {
                        if (dialogContext.mounted) {
                          ScaffoldMessenger.of(dialogContext).showSnackBar(
                            const SnackBar(content: Text('로그를 지우지 못했어요.')),
                          );
                        }
                      }
                    },
              icon: const Icon(Icons.delete_outline),
              label: const Text('지우기'),
            ),
            FilledButton(
              onPressed: () => Navigator.pop(dialogContext),
              child: const Text('닫기'),
            ),
          ],
        ),
      ),
    );
  }

  Widget settingsDrawer() => Drawer(
    width: 400,
    backgroundColor: _c.surface,
    child: SafeArea(
      child: ListView(
        padding: const EdgeInsets.fromLTRB(24, 20, 24, 24),
        children: [
          Row(
            children: [
              const Expanded(
                child: Text(
                  '설정',
                  style: TextStyle(fontSize: 22, fontWeight: FontWeight.w800),
                ),
              ),
              IconButton(
                tooltip: '닫기',
                onPressed: () => scaffoldKey.currentState?.closeEndDrawer(),
                icon: const Icon(Icons.close),
              ),
            ],
          ),
          const SizedBox(height: 6),
          Text(
            running ? '작업 중에는 설정을 바꿀 수 없어요.' : '자주 바꾸는 설정만 모았어요. 바꾸면 바로 저장돼요.',
            style: TextStyle(color: _c.muted, fontSize: 13),
          ),
          settingsLabel('서식 기준'),
          profilePicker(),
          const SizedBox(height: 6),
          Text(
            '서식 적용·한 번에 적용 작업에서 사용해요.',
            style: TextStyle(fontSize: 12, color: _s.faint),
          ),
          settingsLabel('작업 뒤 처리'),
          optionSwitch(
            'autoclose',
            '작업이 끝나면 한/글 문서 창 닫기',
            '여러 문서를 처리할 때 창이 쌓이지 않아요.',
          ),
          optionSwitch(
            'verify',
            '저장 뒤 결과 검수',
            '본문·표·이미지가 원본과 같은지 다시 확인해요. 시간이 조금 더 걸려요.',
          ),
          settingsLabel('기록 파일'),
          optionSwitch(
            'log_file',
            '작업로그 파일 만들기',
            '다음 작업부터 첫 문서와 같은 폴더에 처리 기록을 저장해요.',
          ),
          optionSwitch(
            'integrity_report_file',
            '무결성검사 JSON 파일 만들기',
            '저장 뒤 결과 검수를 켰을 때 검사 세부 결과를 JSON으로 저장해요.',
          ),
          optionSwitch(
            'final_review_file',
            '최종검수 JSON 파일 만들기',
            '작업 목표 기준의 최종 점수와 판정을 파일로 저장해요.',
          ),
          settingsLabel('완료 화면'),
          optionSwitch(
            'unify_result_window',
            '서식 통일 결과 창 표시',
            '끄더라도 결과는 작업 기록과 최종 검수에 남아요.',
          ),
          settingsLabel('프로그램'),
          optionSwitch(
            'check_updates',
            '시작할 때 새 버전 확인',
            '시작할 때와 몇 시간마다 새 버전을 확인해요.',
          ),
          UpdatePanel(state: state, command: command),
          optionSwitch(
            'always_on_top',
            '앱 창을 항상 위에 표시',
            '다른 창을 사용해도 앱을 앞에 유지해요.',
          ),
          themeChoicePicker(),
          optionSwitch('developer_mode', '개발자 모드', '자세한 문서 처리 완료 안내를 표시해요.'),
          settingsLabel('더 보기'),
          ListTile(
            contentPadding: EdgeInsets.zero,
            leading: const Icon(Icons.tune),
            title: const Text('전체 설정 열기'),
            subtitle: Text(
              '글꼴·항목기호·자간 한도 등 모든 값을 바꿔요.',
              style: TextStyle(fontSize: 12, color: _c.muted),
            ),
            trailing: const Icon(Icons.open_in_new, size: 18),
            onTap: locked
                ? null
                : () async {
                    final saved = await showDialog<bool>(
                      context: context,
                      barrierDismissible: false,
                      builder: (_) => SettingsDialog(api: widget.api),
                    );
                    if (saved == true) await refresh();
                  },
          ),
          SettingsUiModeTile(api: widget.api),
          ListTile(
            key: const Key('sidebarMenuSettings'),
            contentPadding: EdgeInsets.zero,
            leading: const Icon(Icons.view_sidebar_outlined),
            title: const Text('쓸 메뉴 고르기'),
            subtitle: const Text('왼쪽 메뉴에서 쓰지 않는 메뉴를 끄거나 다시 켜요.'),
            onTap: () => showSidebarMenuDialog(context, widget.api),
          ),
          MenuDisplayModeSetting(
            api: widget.api,
            controller: DockModeController(
              api: widget.api,
              runtime: ProcessDockRuntime(widget.api),
              showSidebar: () async { sidebarModeVisible.value = true; },
              hideSidebar: () async { sidebarModeVisible.value = false; },
            ),
          ),
          ListTile(
            contentPadding: EdgeInsets.zero,
            leading: const Icon(Icons.text_fields_rounded),
            title: const Text('준말 등록·관리'),
            subtitle: const Text('준말과 본말을 검색하고 등록·수정·삭제해요.'),
            onTap: locked
                ? null
                : () => showDialog<void>(
                    context: context,
                    builder: (_) => AbbreviationManager(api: widget.api),
                  ),
          ),
          ListTile(
            contentPadding: EdgeInsets.zero,
            leading: const Icon(Icons.help_outline_rounded),
            title: const Text('사용 방법과 단축키'),
            onTap: showHelp,
          ),
        ],
      ),
    ),
  );

  /// 화면 테마 선택(DARK1). 작업 중에도 바꿀 수 있고, 바꾸면 바로 적용·저장한다.
  Widget themeChoicePicker() => Semantics(
    label: '화면 테마',
    container: true,
    child: Padding(
      padding: const EdgeInsets.symmetric(vertical: 8),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const Text('화면 테마'),
          const SizedBox(height: 8),
          ValueListenableBuilder<AppThemeChoice>(
            valueListenable: appThemeChoice,
            builder: (context, choice, _) => SegmentedButton<AppThemeChoice>(
              key: const Key('themeChoicePicker'),
              showSelectedIcon: false,
              segments: [
                for (final c in AppThemeChoice.values)
                  ButtonSegment(value: c, label: Text(c.label)),
              ],
              selected: {choice},
              onSelectionChanged: (v) => setThemeChoice(v.first),
            ),
          ),
          const SizedBox(height: 6),
          Text(
            '시스템 설정을 따르면 Windows 밝게/어둡게·고대비에 맞춰 바뀌어요.',
            style: TextStyle(fontSize: 12, color: _c.muted),
          ),
        ],
      ),
    ),
  );

  Future<void> setThemeChoice(AppThemeChoice choice) async {
    if (appThemeChoice.value == choice) return;
    appThemeChoice.value = choice;
    await themeSaves.save(choice);
  }

  Widget settingsLabel(String text) => Padding(
    padding: const EdgeInsets.only(top: 28, bottom: 10),
    child: Text(
      text,
      style: TextStyle(
        fontSize: 12,
        fontWeight: FontWeight.w700,
        color: _s.faint,
      ),
    ),
  );

  Widget optionSwitch(String name, String title, String subtitle) =>
      SwitchListTile(
        contentPadding: EdgeInsets.zero,
        value: quickOptions[name] == true,
        onChanged: locked || !quickOptions.containsKey(name)
            ? null
            : (v) => command('set_option', [name, v]),
        title: Text(title),
        subtitle: Text(
          subtitle,
          style: TextStyle(fontSize: 12, color: _c.muted),
        ),
      );

  void showHelp() => showDialog<void>(
    context: context,
    builder: (ctx) => AlertDialog(
      title: const Text('사용 방법'),
      content: SizedBox(
        width: 420,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text('1. 문서 선택에서 HWP·HWPX 문서나 폴더를 넣어요. 창에 끌어다 놓아도 돼요.'),
            SizedBox(height: 8),
            Text('2. 작업 방식에서 작업을 고르고, 필요하면 세부 작업과 쪽 범위를 조정해요.'),
            SizedBox(height: 8),
            Text('3. 정리 시작을 누르면 진행 과정이 보이고, 끝나면 결과 확인으로 넘어가요.'),
            SizedBox(height: 16),
            Text(
              '원본 문서는 바꾸지 않아요. 결과는 원본 폴더에 새 파일로 저장돼요.',
              style: TextStyle(color: _c.mint, fontWeight: FontWeight.w600),
            ),
            SizedBox(height: 16),
            Text('단축키', style: TextStyle(fontWeight: FontWeight.w700)),
            SizedBox(height: 6),
            Text('Ctrl+O  문서 추가\nCtrl+Enter  다음 단계 · 정리 시작\nF1  사용 방법'),
          ],
        ),
      ),
      actions: [
        FilledButton(
          onPressed: () => Navigator.pop(ctx),
          child: const Text('확인'),
        ),
      ],
    ),
  );
}


