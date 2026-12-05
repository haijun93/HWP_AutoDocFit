"""Shared settings defaults; storage keys and legacy adapter bindings are preserved."""
DEFAULTS = {
    # 기존 변환은 kordoc 유지. 선택형 라우팅의 후속 소비자가 명시적으로 읽는다.
    'docx_engine': 'kordoc',
    'shell_menu': False,
    'menu_display_mode': 'sidebar',
    'kclip_settings_mode': 'dialog',
    # 아웃라이너 화면 방식: 'flutter'(앱 안 탭, 기본) | 'native'(Rust+Win32 창 outliner_win.exe). OUTLINERWIN4
    'outliner_ui': 'flutter',
    # 설정 창 방식: 'flutter'(앱 안 서랍·전체 설정, 기본) | 'native'(Rust+Win32 창 settings_win.exe). SETTINGSWIN3
    'settings_ui': 'flutter',
    # 문서뷰 화면 방식: 'flutter'(앱 안 탭, 기본) | 'native'(Rust+Win32 창 docview_win.exe). DOCVIEWWIN2
    'docview_ui': 'flutter',
    # 사진뷰 화면 방식: 'flutter'(앱 안 탭, 기본) | 'native'(Rust+Win32 창 photoview_win.exe). PHOTOWIN2
    'photoview_ui': 'flutter',
    # 몽땅파일변환 화면 방식: 'flutter'(기본) | 'native'(Rust+Win32 convert_win.exe).
    'conversion_ui': 'flutter',
    # 파일명 변경 화면 방식: 기존 Flutter 기본 | Rust+Win32 미리보기 뼈대.
    'rename_ui': 'flutter',
    # 퀵몽땅검색 단축키 앱(ktm.exe, Ctrl+Alt+Space): 기본 켬(MG3 사용자 지시). 끄면 상주 프로그램을 끄고 자동 실행을 푼다.
    'mongttang_search': True,
    # BENCHEV3: 검색 성능 비교(몽땅검색 대 Everything). 기본 끔 — 끔이면 탐색·프로세스·메뉴가 하나도 없다.
    # 퀵몽땅검색(ktm settings.json)의 search_compare 와 같은 뜻의 항목이다(파일이 달라 따로 저장).
    'search_compare_everything': False,
    'file_rename_sendto': False,
    'rust_rename_preview': True,
    'rust_timemachine_scan': True,
    # 검색 위계 판정을 Rust DLL로(HRUST1). False면 Python 규칙으로 되돌린다.
    'rust_search_hierarchy': True,
    "prevent_word_split": True,
    # 장평 줄이기(가로 비율 축소)는 기본으로 끈다(2026-10-10 사용자 규칙). 끄면 자간 줄이기·늘리기만으로 조정한다.
    "ratio_shrink": False,
    # 확인한 글꼴·조건의 내어쓰기를 폭 표로 계산해 HWPX 에 직접 쓴다(INDENTW3). False면 모두 한/글 Shift+Tab.
    # INDENTW5: 문서 구성·크기 전체에서 무지연을 보장하지 못해 기본 끔. 명시적으로 저장한 값은 유지한다.
    "indent_table": False,
    "punctuation": True,
    "punctuation_threshold": "5",
    "keep_punctuation_set_together": True,
    "color_mark_on": False,
    "color": "blue",
    "autoclose": False,
    "stdformat": True,
    "verify": False,
    # 기록 탭의 보고서 파일 생성 옵션. 상세 진단 자체는 verify가 제어한다.
    "integrity_report_file": False,
    "final_review_file": False,
    # 작업로그·무결성검사 JSON·최종검수 JSON은 사용자가 켜기 전까지 꺼 둔다(판 2부터).
    "report_files_rev": 2,
    "two_pass_processing": False,
    "retry_body": "15",
    "retry_table": "5",
    "linespacing_min": "140",
    "linespacing_max": "200",
    "table_linespacing_min": "100",
    "table_spacing_min": "-25",
    # 문두 라벨 굵게에서 뺄 기호(False). 별표(*, **)는 2026-10-03부터 기본으로 뺀다.
    "label_symbols": {"□": False, "※": False, "*": False, "**": False},
    # 설정 파일 판: 2 = 별표(*, **) 라벨 굵게 기본값 끔을 반영한 설정(예전 파일은 불러올 때 한 번 끈다)
    "label_symbols_rev": 2,
    "paren_shrink": True,
    "paren_label_bold": True,
    "std_margin": True,
    "std_ratio": True,
    "std_linespacing": True,
    "std_title": True,
    "std_title_auto": True,
    "std_attachment_auto": True,
    "std_midtitle_auto": True,
    "std_midtitle_bold": True,
    "abbreviations": {},
    "abbreviation_defaults": True,
    # 준말 출처: "document"=준말 관리 HWPX 문서(C:\HWP_AUTODOCFIT\준말관리), "settings"=앱 설정(1.80.2까지)
    "abbreviation_source": "document",
    "std_title_bold": True,
    "std_dateinfo": True,
    "std_dateinfo_bold": True,
    "std_symbols": True,
    "std_hanging_indent": True,
    "std_supplement_indent": True,
    "std_symbol_box_bold": False,
    "std_symbol_o_bold": True,
    "std_symbol_dash_bold": False,
    "std_symbol_note_bold": False,
    # 같은 항목기호의 라벨이 굵게 되면 다른 문단의 머리말도 굵게 맞춤
    "std_marker_bold_consistency": True,
    "std_parspace": True,
    # 항목기호 문장 사이에 빈 줄로 띄운 간격 삭제(문단 위 여백으로 대신함)
    "std_remove_blank_lines": True,
    "std_parspace_chapter": "15",
    "std_parspace_midtitle": "15",
    "std_parspace_box": "15",
    "std_parspace_circle": "8",
    "std_parspace_dash": "4",
    "std_parspace_note": "0",
    # 설정 파일 판: 2 = 문단 위 여백 기본값 15/15/15/8/4/0pt(예전 기본값 20/15/15/10/3을 그대로 쓰던 파일은 새 값으로)
    "std_parspace_rev": 2,
    "std_supplement_rev": 2,
    "std_parspace_return_percent": "150",
    # 제목 서식 부제(제목 글의 첫 쉼표 앞 글) 글자 크기 pt
    "std_title_subtitle_pt": "15",
    # 새로 만드는 제목 서식 표의 담당자 칸(2×2 표 B2, 2행1열 표 A2) 글. 비우면 기준 표의 글을 그대로 둔다.
    "title_owner_text": "",
    "std_table_header": True,
    "active_format_profile": "",
    "symbol_fonts": {
        "□": {"font": "HY견고딕", "size": "17"},
        "ㅇ": {"font": "한컴돋움", "size": "15"},
        "-": {"font": "휴먼명조", "size": "14"},
        "※": {"font": "한컴돋움", "size": "13"},
        # *(대표 기호, **는 *로 합침)의 기본값은 ※와 동일하다.
        "*": {"font": "한컴돋움", "size": "13"},
        "•": {"font": "한컴돋움", "size": "13"},
    },
    # 표 머리글(첫 행)·본문(나머지 행) 글꼴·크기. 문장기호별 글꼴처럼 서식
    # 프로파일보다 우선하는 개인 설정이다.
    "table_fonts": {
        "header": {"font": "한컴돋움", "size": "13"},
        "body": {"font": "휴먼명조", "size": "12"},
    },
    "hwp_font_folder": "",
    "paste_add_folder": "",
    "always_on_top": True,
    "check_updates_on_start": True,
    "table_spacing": True,
    "log_file": False,
    # 개발자 모드: 도형 편집기의 개발자 기능을 허용한다.
    "developer_mode": False,
    # 개발자 오류추적은 명시적으로 켜기 전까지 감시 스레드를 만들지 않는다.
    "freeze_tracing": False,
    # '한 번에 적용' 카드의 '자간 조정 포함'. 끄면 기존 자간을 두고 서식만 입히는 서식 적용(format)으로 실행한다.
    "all_include_spacing": True,
    # 한 번에 적용의 '표 제외': 켜면 표 관련 세부 작업을 모두 빼고 표 칸 안 문장도 자간 작업에서 뺀다.
    "all_exclude_tables": False,
    # 한 번에 적용의 '페이지 맞춤 제외': 켜면 문단 아래 간격 페이지 맞춤·관련 문단 페이지 배치를 뺀다.
    "all_exclude_pagefit": False,
    "all_exclude_linespacing": False,
    # 서식 통일 카드의 '표 제외'·'자간 정리 제외'·'페이지 맞춤 제외'. 세부 작업과 연동되며, 서식 통일의 쪽 맞춤은
    # 세부 작업 기본값이 꺼짐이라 '페이지 맞춤 제외'만 기본 켜짐이다.
    "unify_exclude_tables": False,
    "unify_exclude_spacing": False,
    "unify_exclude_pagefit": True,
    # 서식 통일 카드의 '원본 쪽 구성 유지'(세부 작업 page_layout_keep과 연동, 기본 켬).
    "unify_keep_layout": True,
    # 서식 통일 카드의 '전체 서식 맞추기'(세부 작업 unify_full_format과 연동, 기본 끔 = 글꼴·크기만 맞춤).
    "unify_full_format": False,
    # 서식통일 뒤 '작업 결과 확인' 창(서식통일 5/5)을 띄울지. 기본 꺼짐(2026-10-04 사용자 요청).
    "unify_result_window": False,
    # '자간 정리' 카드 제외 옵션. 기본 동작은 기존 설정과 같이 페이지 맞춤·자간 초기화를 실행한다.
    "spacing_exclude_reset": False,
    "spacing_enabled": True,
    "spacing_exclude_pagefit": True,
    "spacing_cell_image_to_bg": False,
    "all_cell_image_to_bg": False,
    # 2.0.0 단계별 Tk 창 제거 대비 비상 되돌리기용 플래그 (기본 False = Tk 창 대신 Flutter 화면 사용)
    "ui_tk_fallback": False,
    # 위계 엔진(hierarchy 실행 파일) 사용 여부. 기본 꺼짐.
    "hierarchy_engine": False,
    # 화면 테마: "system"(윈도 설정 따름)·"light"·"dark". 몽땅클립보드 상주 프로그램에도 전달한다.
    "theme_mode": "system",
    # 독이 최대화 창 뒤에서 자동 숨김·가장자리 호버로 다시 나타남. 기본값은 기존 동작 유지.
    "dock_auto_hide": False,
    "search_engine": "kfind",
    # Rust 몽땅검색 backend 연결 전까지는 모든 모드가 SQLite 경로를 유지한다.
    "search_backend_mode": "sqlite",
}

# 목록 키(SETTINGSWIN4): 예전부터 설정 파일에 저장되던 키의 '표현'만 Win32 설정 창(docfit_config 골든)에 더한 것이다.
# 없을 때의 동작과 같은 빈 목록이 기본값이다. 일부러 DEFAULTS 에 넣지 않았다: 서식 엔진의 설정_불러오기·설정_저장이
# DEFAULTS 전체를 읽고 되쓰므로, 넣으면 작업 중 바뀐 숨길 메뉴·제외 폴더를 낡은 값으로 덮어쓸 수 있다.
#   hidden_tabs = 숨길 메뉴 번호(application_service.clean_hidden_tabs 규칙), library_excluded_folders = 문서뷰·사진뷰 제외 폴더.
LIST_DEFAULTS = {
    "hidden_tabs": [],
    "library_excluded_folders": [],
}

# docs/settings_defaults.json(골든)·docfit_config 가 아는 모든 최상위 키의 기본값.
ALL_DEFAULTS = {**DEFAULTS, **LIST_DEFAULTS}

SEARCH_ENGINES = ("kfind", "legacy")

SEARCH_BACKEND_MODES = ("sqlite", "rust", "shadow_compare")


def normalize_search_backend_mode(value):
    """알 수 없는 검색 backend 모드는 현재 동작인 SQLite로 되돌린다."""
    return value if isinstance(value, str) and value in SEARCH_BACKEND_MODES else "sqlite"


def validate_search_backend_mode(value):
    if not isinstance(value, str) or value not in SEARCH_BACKEND_MODES:
        raise ValueError("검색 backend 모드는 sqlite·rust·shadow_compare 중 하나여야 합니다.")
    return value

MENU_DISPLAY_MODES = ("sidebar", "dock")


def normalize_menu_display_mode(value):
    return value if isinstance(value, str) and value in MENU_DISPLAY_MODES else "sidebar"


def validate_menu_display_mode(value):
    if not isinstance(value, str) or value not in MENU_DISPLAY_MODES:
        raise ValueError("메뉴 표시 방식은 sidebar 또는 dock이어야 합니다.")
    return value


def normalize_search_engine(value):
    return value if isinstance(value, str) and value in SEARCH_ENGINES else "kfind"


def validate_search_engine(value):
    if not isinstance(value, str) or value not in SEARCH_ENGINES:
        raise ValueError("검색 엔진은 kfind·legacy 중 하나여야 합니다.")
    return value


THEME_MODES = ("system", "light", "dark")


def normalize_theme_mode(value):
    """저장된 테마 값을 돌려준다. 알 수 없는 값이면 "system"."""
    return value if value in THEME_MODES else "system"


def validate_theme_mode(value):
    """요청한 테마 값을 확인한다. 허용 값이 아니면 ValueError."""
    if not isinstance(value, str) or value not in THEME_MODES:
        raise ValueError("화면 테마는 system·light·dark 중 하나여야 합니다.")
    return value

VARIABLE_BINDINGS = {'prevent_word_split': 'prevent_word_split_var',
 'spacing_enabled': 'spacing_enabled_var',
 'spacing_exclude_pagefit': 'spacing_exclude_pagefit_var',
 'spacing_cell_image_to_bg': 'spacing_cell_image_to_bg_var',
 'all_cell_image_to_bg': 'all_cell_image_to_bg_var',
 'ratio_shrink': 'ratio_shrink_var',
 'punctuation': 'punctuation_var',
 'punctuation_threshold': 'punctuation_threshold_var',
 'keep_punctuation_set_together': 'keep_punctuation_set_var',
 'color_mark_on': 'color_mark_on_var',
 'color': 'color_var',
 'autoclose': 'autoclose_var',
 'unify_result_window': 'unify_result_window_var',
 'stdformat': 'stdformat_var',
 'verify': 'verify_var',
 'integrity_report_file': 'integrity_report_file_var',
 'final_review_file': 'final_review_file_var',
 'two_pass_processing': 'two_pass_var',
 'table_spacing': 'table_spacing_var',
 'log_file': 'log_file_var',
 'check_updates_on_start': 'check_updates_on_start_var',
 'developer_mode': 'developer_mode_var',
 'retry_body': 'retry_body_var',
 'retry_table': 'retry_table_var',
 'linespacing_min': 'linespacing_min_var',
 'linespacing_max': 'linespacing_max_var',
    'table_linespacing_min': 'table_linespacing_min_var',
    'table_spacing_min': 'table_spacing_min_var',
 'hwp_font_folder': 'font_folder_var',
 'paste_add_folder': 'paste_add_folder_var',
 'paren_shrink': 'paren_shrink_var',
 'paren_label_bold': 'paren_label_bold_var',
 'always_on_top': 'always_on_top_var',
 'all_include_spacing': 'include_spacing_var',
 'all_exclude_tables': 'exclude_tables_var',
 'title_owner_text': 'title_owner_var',
 'all_exclude_pagefit': 'all_exclude_pagefit_var',
 'all_exclude_linespacing': 'all_exclude_linespacing_var',
 'spacing_exclude_reset': 'spacing_exclude_reset_var',
 'unify_exclude_tables': 'unify_exclude_tables_var',
 'unify_exclude_spacing': 'unify_exclude_spacing_var',
 'unify_exclude_pagefit': 'unify_exclude_pagefit_var',
 'unify_keep_layout': 'unify_keep_layout_var',
 'unify_full_format': 'unify_full_format_var',
 'ui_tk_fallback': 'ui_tk_fallback_var'}
