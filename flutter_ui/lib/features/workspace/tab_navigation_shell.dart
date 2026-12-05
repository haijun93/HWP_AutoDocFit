import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../core/close_guards.dart';
import '../../core/theme/app_theme.dart';
import '../external_apps/external_app_launcher.dart';
import 'quick_action_bar.dart';

/// 탭 번호: PDF 편집은 파일변환 뒤에 둔다.
const kTabPaint = 5;
const kTabPhotoEdit = 5;
const kTabFileRename = 6;
const kTabTimemachine = 7;
const kTabDocGrid = 8;
const kTabPhotoAlbum = 9;
const kTabFileConversion = 10;
const kTabPdfEdit = 11;
const kTabOutliner = 14;
const kTabQmsBench = 15;
const kTabCount = 16;

/// 메뉴 하나만 담은 창(`--screen N`)의 화면 번호. 앱이 주소 조각 `#screen=N` 으로 넘긴다.
/// 없거나 틀리면 null(보통 앱). 7(몽땅검색)은 별도 프로그램이라 전용 창이 없다.
int? soloTabFrom(Uri uri) {
  final match = RegExp(r'^/?screen=(\d{1,2})$').firstMatch(uri.fragment);
  final tab = match == null ? null : int.parse(match.group(1)!);
  return tab == null || tab >= kTabCount || tab == 7 ? null : tab;
}

/// BENCHEV3: 탭이 아닌 전용 화면 번호(`docfit_app/screen_mode.py` EXTRA_SCREENS). 17 = 검색 성능 비교.
const kSearchCompareScreen = 17;

bool isSearchCompareScreen(Uri uri) => RegExp(r'^/?screen=17$').hasMatch(uri.fragment);

/// 왼쪽 메뉴 폭. 저장값이 없으면 창 폭이 기준 이상일 때 펼친다.
const kSidebarCollapsedWidth = 56.0;
const kSidebarExpandedWidth = 200.0;
const kSidebarAutoExpandWidth = 900.0;

/// 개발자 모드의 자료함·업무자료함. 다른 메뉴처럼 오른쪽 실행창 안에 연다(사용자 요청 2026-11-07:
/// 열어도 사이드메뉴가 사라지지 않게). 열려 있는 동안에만 화면을 만들어 끌어 놓기 감시가
/// 화면을 열 때 시작하고 다른 메뉴로 옮기면 멈춘다.
enum WorkspaceExtraPage { library, notebook }

/// 위쪽 가로 탭 묶음(SIDEBAR2). 같은 종류의 화면을 한 줄 글자 탭으로 오가게 한다.
/// 왼쪽 메뉴 항목과 탭 번호(kTab*)는 그대로이고, 묶음의 화면 중 둘 이상이 보일 때만 탭 줄이 나온다.
const kSubTabGroups = <(String, List<int>)>[
  ('그리기', [2, 3, 4]),
  ('찾기·보기', [8, 9]),
  ('변환', [kTabFileConversion, kTabPdfEdit]),
];

const kFileRenameMenuEnabled = true;
const kDefaultHiddenTabs = kFileRenameMenuEnabled ? <int>{} : <int>{kTabFileRename};

/// 탭 안 화면이 '닫기·뒤로'를 요청할 때 쓰는 통로.
/// 탭 화면은 앱의 첫 경로 위에 바로 있어 Navigator.pop을 하면 첫 화면이 빠져 앱이 멈춘다(2.0.0 사용자 보고).
class WorkspaceTabScope extends InheritedWidget {
  const WorkspaceTabScope({
    super.key,
    required this.goHome,
    required this.selectTab,
    required super.child,
  });

  final VoidCallback goHome;

/// 탭 번호(0 문서편집·1 표템플릿·2 표그림판·3 다이어그램·4 마인드맵·5 그림판·6 파일이름·7 몽땅검색·8 문서뷰·9 사진뷰·10 파일변환·11 PDF 편집)로 이동한다.
  final ValueChanged<int> selectTab;

  static WorkspaceTabScope? maybeOf(BuildContext context) =>
      context.dependOnInheritedWidgetOfExactType<WorkspaceTabScope>();

  @override
  bool updateShouldNotify(WorkspaceTabScope oldWidget) =>
      goHome != oldWidget.goHome || selectTab != oldWidget.selectTab;
}

/// 편집기 화면을 닫는다: 새 경로로 열렸으면 이전 화면으로, 탭 안이면 첫 탭(문서편집)으로.
void closeWorkspaceScreen(BuildContext context) {
  final navigator = Navigator.of(context);
  if (navigator.canPop()) {
    navigator.pop();
    return;
  }
  WorkspaceTabScope.maybeOf(context)?.goHome();
}

/// Root workspace contract. Owners inject adapters in this fixed order.
/// Keep the shell mounted (and keys stable) for the lifetime of the workspace.
/// 외부 프로그램 메뉴를 눌렀을 때 호출(사이드메뉴 위치의 context, 누른 프로그램).
typedef ExternalAppOpener = void Function(BuildContext context, ExternalAppSpec app);

class TabNavigationShell extends StatefulWidget {
  const TabNavigationShell({
    super.key,
    required this.documentEditor,
    required this.tableTemplates,
    required this.tableSketch,
    required this.diagram,
    required this.mindMap,
    required this.fileConversion,
    this.pdfEdit = const SizedBox(),
    required this.paint,
    required this.fileRename,
    required this.timemachine,
    this.docGrid = const SizedBox(),
    this.photoAlbum = const SizedBox(),
    this.outliner = const SizedBox(),
    this.qmsBench = const SizedBox(),
    this.initialIndex = 0,
    this.onTabChanged,
    this.trailing,
    this.onSidebarExpandedChanged,
    this.savedSidebarExpanded,
    this.tabRequest,
    this.hiddenTabs = kDefaultHiddenTabs,
    this.developerMode = false,
    this.libraryScreen,
    this.notebookScreen,
    this.onOpenExternalApp,
    this.quickActions = const [],
    this.soloTab,
  }) : assert(initialIndex >= 0 && initialIndex < kTabCount);

  final Widget documentEditor;
  final Widget tableTemplates;
  final Widget tableSketch;
  final Widget diagram;
  final Widget mindMap;
  final Widget fileConversion;
  final Widget pdfEdit;

  /// 탭 5: 그림판(사진 배경 위에 펜·도형·글상자를 독립 개체로).
  final Widget paint;

  /// 탭 6: 파일이름(여러 파일 이름을 규칙으로 한꺼번에 바꾸기).
  final Widget fileRename;
  final Widget timemachine;
  final Widget docGrid;
  final Widget photoAlbum;
  final Widget outliner;
  final Widget qmsBench;
  final int initialIndex;

  /// 메뉴에 보이지 않고 화면도 만들지 않는 탭.
  final Set<int> hiddenTabs;
  final bool developerMode;
  final Widget? libraryScreen;
  /// 개발자 모드 전용 업무자료함 화면(자료함 버튼 옆).
  final Widget? notebookScreen;
  /// 개발자 모드 전용 외부 프로그램(사진첩2·아웃라이너·사진관리) 실행. 실행창을 바꾸지 않고 새 창을 띄운다.
  final ExternalAppOpener? onOpenExternalApp;

  /// 오른쪽 빠른 실행 막대 항목. 비어 있으면 막대를 만들지 않는다.
  final List<QuickAction> quickActions;
  final ValueChanged<int>? onTabChanged;

  /// 이 창이 담는 화면 하나. 있으면 왼쪽 메뉴·가로 탭·빠른 실행 막대를 만들지 않고 다른 화면으로 바꾸지 않는다.
  final int? soloTab;

  /// 왼쪽 메뉴 아래쪽의 앱 전체 메뉴(사용 방법·작업 로그·설정 등).
  final Widget? trailing;
  final ValueChanged<bool>? onSidebarExpandedChanged;

  /// 저장된 펼침 상태. null이면 창 폭으로 정한다.
  final ValueListenable<bool?>? savedSidebarExpanded;

  /// 바깥에서 특정 탭을 열어 달라는 요청(탐색기 보내기 등).
  final ValueListenable<int?>? tabRequest;

  @override
  State<TabNavigationShell> createState() => _TabNavigationShellState();
}

class _TabNavigationShellState extends State<TabNavigationShell> {
  late int _index = widget.hiddenTabs.contains(widget.initialIndex) ? 0 : widget.initialIndex;
  final ScrollController _tabScrollController = ScrollController();
  bool? _expanded;
  bool _sidebarTouched = false;
  bool _built = false;

  /// 오른쪽 실행창에 연 자료함·업무자료함(null이면 [_index] 탭).
  WorkspaceExtraPage? _extra;


  void _openExtra(WorkspaceExtraPage page) {
    if (_extra == page) return; // 자료함·업무자료함은 일반 모드에서도 연다(사용자 지시 2026-11-08).
    setState(() => _extra = page);
  }

  @override
  void didUpdateWidget(covariant TabNavigationShell oldWidget) {
    super.didUpdateWidget(oldWidget);
    // 메뉴를 꺼도 이미 열려 있는 작업 화면과 그 편집 상태는 유지한다.
  }

  @override
  void dispose() {
    widget.savedSidebarExpanded?.removeListener(_applySaved);
    widget.tabRequest?.removeListener(_applyTabRequest);
    _tabScrollController.dispose();
    super.dispose();
  }

  static const _labels = [
    '문서편집',
    '표템플릿',
    '표그림판',
    '다이어그램',
    '마인드맵',
    '붙임사진 편집',
    '파일명 일괄변경',
    '몽땅검색',
    '문서뷰',
    '사진뷰',
    '파일변환',
    'PDF 편집',
    '설정',
    '사용 방법',
    '아웃라이너',
    '검색 벤치마크',
  ];
  static const _icons = [
    Icons.description_outlined,
    Icons.table_chart_outlined,
    Icons.draw_outlined,
    Icons.account_tree_outlined,
    Icons.hub_outlined,
    Icons.brush_outlined,
    Icons.drive_file_rename_outline,
    Icons.history_toggle_off,
    Icons.grid_view_outlined,
    Icons.photo_library_outlined,
    Icons.transform,
    Icons.picture_as_pdf_outlined,
    Icons.settings_outlined,
    Icons.help_outline,
    Icons.account_tree_outlined,
    Icons.speed_outlined,
  ];

  void _select(int index) {
    if (widget.soloTab != null || widget.hiddenTabs.contains(index)) return;
    if (index == _index && _extra == null) {
      widget.onTabChanged?.call(index);
      return;
    }
    setState(() {
      _index = index;
      _extra = null;
    });
    widget.onTabChanged?.call(index);
  }

  void _goHome() => _select(0);

  @override
  void initState() {
    super.initState();
    _applySaved();
    widget.savedSidebarExpanded?.addListener(_applySaved);
    widget.tabRequest?.addListener(_applyTabRequest);
    _enterSolo();
  }

  /// 전용 창: 시작할 때 그 화면으로 정한다(숨긴 메뉴여도 사용자가 이 창을 열었으므로 연다).
  void _enterSolo() {
    final solo = widget.soloTab;
    if (solo == null) return;
    if (solo == 12 || solo == 13) {
      _extra = solo == 12 ? WorkspaceExtraPage.library : WorkspaceExtraPage.notebook;
      return;
    }
    _index = solo;
    // 놓기 대상·작업 방식 같은 화면 진입 처리는 보통 앱에서 탭을 고를 때와 같게 한다.
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) widget.onTabChanged?.call(solo);
    });
  }

  /// 저장값은 첫 상태 응답 때 늦게 온다. 사용자가 이미 눌렀으면 덮지 않는다.
  void _applySaved() {
    if (_sidebarTouched) return;
    final saved = widget.savedSidebarExpanded?.value;
    if (saved == null || saved == _expanded) return;
    if (mounted && _built) {
      setState(() => _expanded = saved);
    } else {
      _expanded = saved;
    }
  }

  void _applyTabRequest() {
    final index = widget.tabRequest?.value;
    if (!mounted || widget.soloTab != null) return;
    if (index == null) {
      if (_extra != null) setState(() => _extra = null);
    } else if (index == 12 || index == 13) {
      final page = index == 12 ? WorkspaceExtraPage.library : WorkspaceExtraPage.notebook;
      if (_extra != page) setState(() => _extra = page);
    } else {
      _select(index);
    }
  }

  /// 햄버거 단추 순환(사용자 지시 2026-11-07): 일반 모드는 펼치기 ↔ 닫기만 되풀이하고,
  /// 3번째 누름(사이드메뉴만 표시)은 폐기(사용자 지시 2026-11-08): 개발자 모드도 펼치기 ↔ 닫기만.
  /// 다음 단계는 지금 화면 상태로 정하므로 처음 상태와 관계없이 순서가 맞다.
  Future<void> _toggleSidebar() async {
    _sidebarTouched = true;
    final open = _expanded ?? MediaQuery.sizeOf(context).width >= kSidebarAutoExpandWidth;
    if (open) {
      // (2) 닫기
      setState(() { _expanded = false; });
      widget.onSidebarExpandedChanged?.call(false);
    } else {
      // (1) 처음부터 닫혀 있던 메뉴는 먼저 펼친다.
      setState(() { _expanded = true; });
      widget.onSidebarExpandedChanged?.call(true);
    }
  }

  /// 지금 탭이 속한 가로 탭 묶음의 보이는 화면 번호(없으면 빈 목록).
  List<int> _subTabIds() {
    for (final (_, ids) in kSubTabGroups) {
      if (!ids.contains(_index)) continue;
      return [for (final i in ids) if (!widget.hiddenTabs.contains(i)) i];
    }
    return const [];
  }

  Widget _buildSubTabs(BuildContext context) {
    final ids = _subTabIds();
    final color = Theme.of(context).colorScheme.primary;
    return Material(
      color: context.colors.surface,
      child: Container(
        key: const ValueKey('workspaceSubTabs'),
        height: 40,
        decoration: BoxDecoration(border: Border(bottom: BorderSide(color: context.colors.line))),
        child: ListView(
          scrollDirection: Axis.horizontal,
          padding: const EdgeInsets.symmetric(horizontal: 8),
          children: [
            for (final i in ids)
              Semantics(
                selected: i == _index,
                button: true,
                label: _labels[i],
                excludeSemantics: true,
                child: InkWell(
                  key: ValueKey('workspaceSubTab-$i'),
                  onTap: () => _select(i),
                  child: Container(
                    padding: const EdgeInsets.symmetric(horizontal: 14),
                    alignment: Alignment.center,
                    decoration: BoxDecoration(
                      border: Border(bottom: BorderSide(width: 3, color: i == _index ? color : Colors.transparent)),
                    ),
                    // 왼쪽 메뉴와 같은 이름이라 Text 대신 RichText로 그린다(이름 찾기 중복 방지, 읽기 이름은 Semantics가 맡는다).
                    child: RichText(
                      textScaler: MediaQuery.textScalerOf(context),
                      text: TextSpan(
                        text: _labels[i],
                        // RichText 는 DefaultTextStyle 을 상속하지 않아 앱 글꼴(NotoSansKR)이 빠지면 한글이 네모로 깨진다.
                        // 테마의 본문 스타일을 바탕으로 쓰고, 글꼴이 비면 NotoSansKR 을 직접 지정한다.
                        style: (Theme.of(context).textTheme.bodyMedium ?? const TextStyle()).copyWith(
                          fontFamily: Theme.of(context).textTheme.bodyMedium?.fontFamily ?? 'NotoSansKR',
                          fontFamilyFallback: const ['NotoSansKR', 'NotoSansSymbols2', 'STIXTwoMath'],
                          fontSize: 13,
                          fontWeight: i == _index ? FontWeight.w700 : FontWeight.w500,
                          color: i == _index ? color : context.colors.textSecondary,
                        ),
                      ),
                    ),
                  ),
                ),
              ),
          ],
        ),
      ),
    );
  }

  /// 오른쪽 빠른 실행 막대. 창이 좁거나 사용자가 숨기면 접고, 숨긴 경우에만 다시 보이기 손잡이를 둔다.
  Widget _buildQuickBar(BuildContext context) => ValueListenableBuilder<bool>(
        valueListenable: quickBarVisibleNotifier,
        builder: (context, visible, _) {
          if (MediaQuery.sizeOf(context).width < kQuickBarMinWindowWidth) return const SizedBox.shrink();
          if (!visible) {
            return const SizedBox(width: 20, child: QuickBarRevealHandle());
          }
          return QuickActionBar(actions: widget.quickActions);
        },
      );

  @override
  Widget build(BuildContext context) {
    final pages = [
      widget.documentEditor,
      widget.tableTemplates,
      widget.tableSketch,
      widget.diagram,
      widget.mindMap,
      widget.paint,
      widget.fileRename,
      widget.timemachine,
      widget.docGrid,
      widget.photoAlbum,
      widget.fileConversion,
      widget.pdfEdit,
      const SizedBox(),
      const SizedBox(),
      widget.outliner,
      widget.qmsBench,
    ];
    _built = true;
    final expanded = _expanded ?? MediaQuery.sizeOf(context).width >= kSidebarAutoExpandWidth;
    final extraChild = switch (_extra) {
      WorkspaceExtraPage.library => widget.libraryScreen,
      WorkspaceExtraPage.notebook => widget.notebookScreen,
      null => null,
    };
    final solo = widget.soloTab;
    if (solo != null) {
      // 문서편집(0)은 파일 변환·서버 대화창·닫기 보호를 맡고 있어 늘 만들어 둔다. 나머지는 만들지 않는다.
      return Scaffold(
        body: WorkspaceTabScope(
          goHome: () {},
          selectTab: (_) {},
          child: Focus(
            autofocus: true,
            child: Stack(
              fit: StackFit.expand,
              children: [
                Offstage(
                  offstage: extraChild != null,
                  child: IndexedStack(
                    index: _index,
                    children: [
                      for (var i = 0; i < pages.length; i++)
                        TickerMode(
                          key: ValueKey('workspace-tab-$i'),
                          enabled: i == _index && extraChild == null,
                          child: i == 0 || i == solo ? pages[i] : const SizedBox(),
                        ),
                    ],
                  ),
                ),
                ?extraChild,
              ],
            ),
          ),
        ),
      );
    }
    final Widget? extraPage = extraChild == null
        ? null
        : HostClosablePage(
            key: ValueKey('workspace-extra-${_extra!.name}'),
            title: _extra == WorkspaceExtraPage.library ? '가상 폴더' : '업무자료함',
            onBack: _goHome,
            child: extraChild,
          );
    return Scaffold(
      body: WorkspaceTabScope(
        goHome: _goHome,
        selectTab: _select,
        child: Shortcuts(
          shortcuts: {
            for (var i = 0; i < kTabCount; i++)
              if (i < 9)
                LogicalKeySet(
                  LogicalKeyboardKey.control,
                  LogicalKeyboardKey(LogicalKeyboardKey.digit1.keyId + i),
                ): _SelectWorkspaceTabIntent(i)
              else if (i == kTabFileConversion)
                LogicalKeySet(
                  LogicalKeyboardKey.control,
                  LogicalKeyboardKey.digit0,
                ): _SelectWorkspaceTabIntent(i)
              else if (i == kTabPdfEdit)
                LogicalKeySet(LogicalKeyboardKey.control, LogicalKeyboardKey.shift, LogicalKeyboardKey.digit0): _SelectWorkspaceTabIntent(i),
          },
          child: Actions(
            actions: {
              _SelectWorkspaceTabIntent:
                  CallbackAction<_SelectWorkspaceTabIntent>(
                    onInvoke: (intent) {
                      _select(intent.index);
                      return null;
                    },
                  ),
            },
            // 아무것도 초점을 잡지 않았을 때도 단축키가 듣게 한다.
            child: Focus(
              autofocus: true,
              child: Row(
                children: [
                  WorkspaceTabBar(
                    labels: _labels,
                    icons: _icons,
                    selectedIndex: _index,
                    onSelected: _select,
                    hiddenTabs: widget.hiddenTabs,
                    scrollController: _tabScrollController,
                    trailing: widget.trailing,
                    libraryScreen: widget.libraryScreen,
                    notebookScreen: widget.notebookScreen,
                    onOpenExternalApp: widget.onOpenExternalApp,
                    expanded: expanded,
                    onToggleExpanded: _toggleSidebar,
                    showToggle: true,
                    developerMode: widget.developerMode,
                    onPreview: null,
                    onPreviewCancel: null,
                    selectedExtra: _extra,
                    onOpenExtra: _openExtra,
                  ),
                  Expanded(
                    child: Column(
                      children: [
                        if (_subTabIds().length > 1 && extraPage == null) _buildSubTabs(context),
                        Expanded(
                    child: Stack(
                      fit: StackFit.expand,
                      children: [
                        // 자료함·업무자료함을 열어도 탭 화면(편집 중인 내용)은 그대로 둔다.
                        Offstage(
                          offstage: extraPage != null,
                          child: TickerMode(
                            enabled: extraPage == null,
                            child: IndexedStack(
                              index: _index,
                              children: [
                                for (var i = 0; i < pages.length; i++)
                                  TickerMode(
                                    key: ValueKey('workspace-tab-$i'),
                                    enabled: i == _index,
                                  // 숨김은 사이드메뉴 노출만 제어한다. 열린 탭 위젯을
                                  // 제거하면 사용자의 진행 중인 작업이 닫히므로 계속 보존한다.
                                  child: pages[i],
                                  ),
                              ],
                            ),
                          ),
                        ),
                        ?extraPage,
                      ],
                    ),
                        ),
                      ],
                    ),
                  ),
                  if (widget.quickActions.isNotEmpty) _buildQuickBar(context),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class _SelectWorkspaceTabIntent extends Intent {
  const _SelectWorkspaceTabIntent(this.index);
  final int index;
}

/// 왼쪽 세로 메뉴. 항목 키는 기존 workspaceTab-N 계약을 유지한다.
class WorkspaceTabBar extends StatelessWidget {
  const WorkspaceTabBar({
    super.key,
    required this.labels,
    required this.icons,
    required this.selectedIndex,
    required this.onSelected,
    required this.scrollController,
    this.hiddenTabs = const {},
    this.trailing,
    this.expanded = true,
    this.onToggleExpanded,
    this.developerMode = false,
    this.libraryScreen,
    this.notebookScreen,
    this.onOpenExternalApp,
    this.onPreview,
    this.onPreviewCancel,
    this.showToggle = true,
    this.selectedExtra,
    this.onOpenExtra,
    this.onPreviewExtra,
  });

  final Set<int> hiddenTabs;
  final List<String> labels;
  final List<IconData> icons;
  final int selectedIndex;
  final ValueChanged<int> onSelected;
  final ScrollController scrollController;
  final Widget? trailing;
  final bool expanded;
  final VoidCallback? onToggleExpanded;
  final bool developerMode;
  final Widget? libraryScreen;
  /// 개발자 모드 전용 업무자료함 화면(자료함 버튼 옆).
  final Widget? notebookScreen;
  /// 개발자 모드 전용 외부 프로그램 실행(별도 프로그램). 선택 표시는 하지 않는다.
  final ExternalAppOpener? onOpenExternalApp;
  final ValueChanged<int>? onPreview;
  final VoidCallback? onPreviewCancel;
  final bool showToggle;

  /// 오른쪽 실행창에 열린 자료함·업무자료함. 있으면 그 항목만 선택 표시한다.
  final WorkspaceExtraPage? selectedExtra;

  /// 자료함·업무자료함을 실행창 안에 연다. 없으면(메뉴만 따로 쓸 때) 예전처럼 새 화면으로 띄운다.
  final ValueChanged<WorkspaceExtraPage>? onOpenExtra;
  final ValueChanged<WorkspaceExtraPage>? onPreviewExtra;

  void _openExtra(BuildContext context, WorkspaceExtraPage page, String title, Widget child) {
    final open = onOpenExtra;
    if (open != null) {
      open(page);
      return;
    }
    Navigator.of(context).push(MaterialPageRoute<void>(
      builder: (_) => HostClosablePage(title: title, child: child),
    ));
  }

  /// 사이드메뉴 묶음(탭 번호 체계는 그대로, 보이는 순서·구분선만 묶음별로 나눈다).
  /// 참고 화면(2026-11-19)처럼 접힘은 묶음 사이 얇은 구분선, 펼침은 작은 묶음 제목을 쓴다.
  static const kSidebarGroups = <(String, List<int>)>[
    ('문서 작업', [0, 1, 5]),
    ('그리기', [2, 3, 4]),
    ('찾기·자료', [7, 8, 9]),
    ('변환·도구', [6, kTabFileConversion, kTabPdfEdit, kTabOutliner, kTabQmsBench]),
  ];

  bool _tabVisible(int i) =>
      i != 12 && i != 13 && i < labels.length && !hiddenTabs.contains(i) && (i != kTabQmsBench || developerMode);

  Widget _groupHeader(BuildContext context, String title, bool first) {
    if (!expanded) {
      return first ? const SizedBox(height: 2) : const Padding(padding: EdgeInsets.symmetric(vertical: 6, horizontal: 8), child: Divider(height: 1));
    }
    return Padding(
      padding: EdgeInsets.fromLTRB(12, first ? 4 : 12, 12, 4),
      child: Text(
        title,
        key: ValueKey('workspaceGroup-$title'),
        style: TextStyle(fontSize: 11, fontWeight: FontWeight.w700, color: context.colors.textSecondary),
      ),
    );
  }

  List<Widget> _buildItems(BuildContext context, Color color) {
    Widget tab(int i) => _TabPill(
          key: Key('workspaceTab-$i'),
          label: labels[i],
          icon: icons[i],
          selected: selectedExtra == null && i == selectedIndex,
          color: color,
          expanded: expanded,
          onPreview: onPreview == null ? null : () => onPreview!(i),
          onPreviewCancel: onPreviewCancel,
          onTap: () => onSelected(i),
        );
    Widget extra(Key key, String label, IconData icon, WorkspaceExtraPage page, Widget screen) => _TabPill(
          key: key,
          label: label,
          icon: icon,
          selected: selectedExtra == page,
          color: color,
          expanded: expanded,
          onPreview: onPreviewExtra == null ? null : () => onPreviewExtra!(page),
          onPreviewCancel: onPreviewCancel,
          onTap: () => _openExtra(context, page, label, screen),
        );
    final out = <Widget>[];
    var first = true;
    for (final (title, ids) in kSidebarGroups) {
      final items = <Widget>[
        for (final i in ids)
          if (_tabVisible(i)) tab(i),
        // 가상 폴더·업무자료함은 '찾기·자료' 묶음 끝에 둔다.
        if (title == '찾기·자료') ...[
          if (libraryScreen != null)
            extra(const ValueKey('library-open'), '가상 폴더', Icons.dashboard_customize_outlined, WorkspaceExtraPage.library, libraryScreen!),
          if (notebookScreen != null)
            extra(const ValueKey('notebook-open'), '업무자료함', Icons.menu_book_outlined, WorkspaceExtraPage.notebook, notebookScreen!),
        ],
      ];
      if (items.isEmpty) continue;
      out.add(_groupHeader(context, title, first));
      out.addAll(items);
      first = false;
    }
    // 외부 프로그램(사진첩2·아웃라이너·사진관리)은 별도 프로그램이라 실행창을 바꾸지 않고,
    // 마우스 올림 호출도 하지 않는다. 같은 _TabPill을 써서 접힘·사이드메뉴 모드 정렬을 맞춘다.
    if (developerMode && onOpenExternalApp != null) {
      out.add(_groupHeader(context, '외부 프로그램', first));
      for (final app in kExternalApps) {
        out.add(_TabPill(
          key: app.menuKey,
          label: app.label,
          icon: app.icon,
          selected: false,
          color: color,
          expanded: expanded,
          onTap: () => onOpenExternalApp!(context, app),
        ));
      }
    }
    return out;
  }

  @override
  Widget build(BuildContext context) {
    final color = Theme.of(context).colorScheme.primary;
    return Material(
      color: context.colors.surface,
      child: Container(
        width: expanded ? kSidebarExpandedWidth : kSidebarCollapsedWidth,
        decoration: BoxDecoration(
                border: Border(right: BorderSide(color: context.colors.line)),
              ),
        child: LayoutBuilder(
          builder: (context, constraints) => Column(
          children: [
            if (showToggle) SizedBox(
              height: 48,
              // 햄버거 아이콘을 메뉴 아이콘과 같은 세로줄에 맞춘다(사용자 요청 2026-11-07):
              // 접힘·사이드메뉴 모드는 가운데, 펼침은 메뉴 아이콘 중심(목록 여백 6 + 항목 여백 12 + 아이콘 반폭 10 = 28)에 맞춤.
              child: Align(
                alignment: expanded ? Alignment.centerLeft : Alignment.center,
                child: Padding(
                  padding: EdgeInsets.only(left: expanded ? 4 : 0),
                  child: IconButton(
                  key: const ValueKey('workspaceSidebarToggle'),
                  tooltip: expanded ? '메뉴 접기' : '메뉴 펼치기',
                  onPressed: onToggleExpanded,
                  icon: const Icon(Icons.menu),
                  ),
                ),
              ),
            ),
            Expanded(
              child: ListView(
                controller: scrollController,
                padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 4),
                children: _buildItems(context, color),
              ),
            ),
    if (trailing != null) ...[
              const Divider(height: 1),
              // 창이 낮아도 넘치지 않게 앱 메뉴는 남은 높이의 절반까지만 쓰고 그 안에서 스크롤한다.
              ConstrainedBox(
                constraints: BoxConstraints(
                  maxHeight: ((constraints.maxHeight - 49) / 2).clamp(0.0, double.infinity),
                ),
                child: SingleChildScrollView(
                  padding: const EdgeInsets.symmetric(vertical: 8),
                  child: Center(child: trailing!),
                ),
      ),
    ],
          ],
          ),
        ),
      ),
    );
  }
}

class _TabPill extends StatelessWidget {
  const _TabPill({
    super.key,
    required this.label,
    required this.icon,
    required this.selected,
    required this.color,
    required this.onTap,
    this.expanded = true,
    this.onPreview,
    this.onPreviewCancel,
  });

  final bool expanded;
  final String label;
  final IconData icon;
  final bool selected;
  final Color color;
  final VoidCallback onTap;
  final VoidCallback? onPreview;
  final VoidCallback? onPreviewCancel;

  @override
  Widget build(BuildContext context) {
    final fg = selected ? color : context.colors.textSecondary;
    final item = Semantics(
      selected: selected,
      button: true,
      label: label,
      child: Focus(
      onFocusChange: (focused) {
        if (focused) {
          onPreview?.call();
        } else {
          onPreviewCancel?.call();
        }
      },
      child: MouseRegion(
      onEnter: (_) => onPreview?.call(),
      onExit: (_) => onPreviewCancel?.call(),
      child: Material(
        color: selected ? color.withValues(alpha: expanded ? .10 : .16) : Colors.transparent,
        borderRadius: BorderRadius.circular(expanded ? 8 : 12),
        child: InkWell(
          borderRadius: BorderRadius.circular(expanded ? 8 : 12),
          onTap: onTap,
          child: Stack(
            children: [
              Padding(
                padding: EdgeInsets.symmetric(
                  horizontal: expanded ? 12 : 0,
                  vertical: 10,
                ),
                child: Row(
                  mainAxisAlignment: expanded
                      ? MainAxisAlignment.start
                      : MainAxisAlignment.center,
                  children: [
                    Icon(icon, size: 20, color: fg),
                    if (expanded) ...[
                      const SizedBox(width: 12),
                      Expanded(
                        child: Text(
                          label,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(
                            fontSize: 13,
                            color: fg,
                            fontWeight: selected
                                ? FontWeight.w700
                                : FontWeight.w500,
                          ),
                        ),
                      ),
                    ],
                  ],
                ),
              ),
              if (selected && expanded)
                Positioned(
                  left: 0,
                  top: 8,
                  bottom: 8,
                  width: 3,
                  child: ColoredBox(color: color),
                ),
            ],
          ),
        ),
      ))),
    );
    // 접혀 있을 때는 이름을 툴팁으로 보여 준다.
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 1),
      child: expanded ? item : Tooltip(message: label, child: item),
    );
  }
}

/// 자료함·업무자료함처럼 위에 띄운 화면. 저장할 편집이 없으므로 앱을 닫을 때
/// 스스로 닫혀 종료를 막지 않는다(사용자 보고 2026-11-07: X를 눌러도 안 닫힘).
class HostClosablePage extends StatefulWidget {
  const HostClosablePage({
    super.key,
    required this.title,
    required this.child,
    this.backLabel = '처음 화면으로',
    this.onBack,
  });
  final String title;
  final Widget child;

  /// 왼쪽 위 돌아가기 단추 글(다른 화면에서 열었으면 그 화면 이름).
  final String backLabel;

  /// 실행창 안에 넣어 쓸 때 돌아가기(단추·Esc) 동작. 있으면 새 경로가 아니므로
  /// 종료 대기열(CloseGuards)에 등록하지 않는다(앱을 닫으면 셸과 함께 닫힌다).
  final VoidCallback? onBack;

  @override
  State<HostClosablePage> createState() => _HostClosablePageState();
}

class _HostClosablePageState extends State<HostClosablePage> {
  CloseLease? _lease;

  void _back() {
    final onBack = widget.onBack;
    if (onBack != null) {
      onBack();
    } else {
      Navigator.of(context).maybePop();
    }
  }

  Future<bool> _prepareHostClose() async {
    if (!mounted) return true;
    final navigator = Navigator.of(context);
    final route = ModalRoute.of(context);
    if (route != null) navigator.removeRoute(route);
    return true;
  }

  @override
  void initState() {
    super.initState();
    if (widget.onBack == null) {
      _lease = CloseGuards.register(_prepareHostClose);
    } else {
      // 실행창 안에서는 셸이 이미 초점을 잡고 있어 autofocus가 듣지 않는다. Esc가 듣도록 직접 가져온다.
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted && !_focus.hasFocus) _focus.requestFocus();
      });
    }
  }

  final FocusNode _focus = FocusNode(debugLabel: 'HostClosablePage');

  @override
  void dispose() {
    _focus.dispose();
    _lease?.release();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => CallbackShortcuts(
        bindings: {
          const SingleActivator(LogicalKeyboardKey.escape): _back,
        },
        child: Focus(
          focusNode: _focus,
          autofocus: true,
          child: Column(
            children: [
              Material(
                color: Theme.of(context).colorScheme.surface,
                child: SizedBox(
                  height: 44,
                  child: Row(
                    children: [
                      const SizedBox(width: 4),
                      TextButton.icon(
                        key: const ValueKey('host-page-back'),
                        onPressed: _back,
                        icon: const Icon(Icons.arrow_back),
                        label: Text(widget.backLabel),
                      ),
                      const SizedBox(width: 8),
                      Text(widget.title, style: Theme.of(context).textTheme.titleMedium),
                    ],
                  ),
                ),
              ),
              const Divider(height: 1),
              Expanded(child: widget.child),
            ],
          ),
        ),
      );
}
