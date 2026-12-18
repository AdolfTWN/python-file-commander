from __future__ import annotations

import os
import configparser
import ctypes
import json
import inspect
import logging
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from . import __version__
from .fileops import OperationFailure, OperationResult, compact_file_size, copy_items, delete_items, format_size, is_hidden, is_system, move_items, recycle_items, roots
from .clipboard import clear_file_clipboard, extract_virtual_files, get_file_clipboard, get_virtual_file_descriptors, set_file_clipboard
from .icons import ShellIconProvider, create_pfc_icon, pfc_icon_ico
from .vcs import cached_folder_statuses, folder_statuses, status_for
from .compare import CompareWindow, is_compare_container
from .preview import PreviewWindow
from .search import SearchWindow
from .multirename import MultiRenameWindow, validate_rename_plan, execute_rename_pairs
from .archivefs import ArchiveCancelled, ArchiveSession, archive_item_counts, create_zip_archive, extract_archive_to, is_browsable_archive
from .spaceanalyzer import SpaceAnalyzerWindow
from .shelldnd import DROPEFFECT_COPY, DROPEFFECT_MOVE, ShellFileDropTarget, point_belongs_to_process, start_shell_drag
from .shellmenu import show_shell_context_menu
from .tooltip import MenuToolTip, ToolTip, TreeItemToolTip, install_button_tooltips
from .tabs import COLOR_SCHEMES, ChamferNotebook, HeaderPopupController, TAB_STYLES, add_scaled_cascade, add_scaled_checkbutton, add_scaled_radiobutton, align_scaled_cascade_arrows, color_scheme, configure_ttk_theme
from .i18n import LANGUAGES, get_language, set_language, tr
from .startup import WindowsTrayIcon, set_windows_autostart
from .dirwatch import DirectoryWatchManager, directory_key, is_local_watch_path
from .pathbar import PathBar, path_ancestors
from .homeprefix import PREFIX_ICONS, PrefixPreferences, discover_home_prefixes, load_custom_prefixes, match_home_prefix, prefix_icon, prefix_icon_size, save_custom_prefixes
from .cloudstatus import CLOUD_LABELS, CLOUD_DETAILS, CloudStatusCache
from .marquee import NameMarquee
from .detailcells import SizeUnitCells
from .columnsettings import modified_text
from .flowlayout import FlowToolbar, wrapped_control_text, guard_dialog_keys, schedule_owned_idle
from .windowplacement import position_popup_in_work_area
from .directorydata import DirectoryItem, DirectoryReads, DirectoryReadCancelled, directory_items, listing_items, listing_signature, ordered_listing
from .workflowdata import WorkflowRecords
from .workflows import CommandPalette
from .workspaces import show_workspaces, restore_workspace
from .syncprogress import SyncProgress
from .transferprogress import TransferProgress
from .operationui import OperationResultWindow
from .singlepanel import RootFolderTree, SharedTabBar
from .windowplacement import WindowVisibilityGuard, popup_work_area, position_popup_in_work_area
from .settings import SettingsDialog, SETTINGS_CATEGORIES, preference_specs, refresh_control_styles
from .outlookkeys import OutlookKeyService, read_outlook_settings, write_outlook_settings
from .outlooksettings import OutlookHotkeyDialog
from .mxmouse import MXMouseService, read_mx_settings, write_mx_settings
from .mxsettings import MXMouseDialog
from .dialogs import install_scaled_messageboxes, release_owned_variables, release_owned_images
from .debuglog import DiagnosticLog, diagnostic_records, diagnostic_incidents, diagnostic_summary
from .filelaunch import ExternalOpenJobs
from .latency import UiLatencyMonitor, latency_action, latency_call, latency_user_wait, latency_responsive_wait
from .columnsettings import font_snapshot
from .actionbar import ActionBarLayout
from .vcsui import VcsActions


PANEL_SECTIONS = ("left", "right", "panel3", "panel4")
FONT_SCALES = {"small": 1.0, "medium": 1.25, "large": 1.5, "175": 1.75,
               "xl": 2.0, "225": 2.25, "xxl": 2.5, "275": 2.75, "300": 3.0}
UPDATE_URL = "https://raw.githubusercontent.com/AdolfTWN/python-file-commander/main/pfc.py"
UPDATE_SIZE_LIMIT = 8 * 1024 * 1024


def middle_ellipsize(text: str, max_width: int, measure) -> str:
    """Fit text while retaining release/version tokens used to distinguish files."""
    if max_width <= 0 or measure(text) <= max_width:
        return text
    marker = "..."
    if measure(marker) >= max_width:
        return marker
    suffix = Path(text).suffix
    stem_end = len(text) - len(suffix)
    identifier_matches = list(re.finditer(
        r"(?i)(?<![A-Za-z0-9])(?:v(?:ersion)?|ver|rev|r)?\d+(?:[._-]\d+)*(?![A-Za-z0-9])",
        text[:stem_end]))
    # Retain the last few revision-bearing tokens.  This makes, for example,
    # UVIP_123_package.zip and UVIP_456_package.zip visibly different even in
    # a narrow Name column.
    identifiers = [(match.start(), match.end(), match.group(0))
                   for match in identifier_matches[-3:]]
    if identifiers:
        prefix_length, tail_length = min(8, stem_end), min(10, stem_end)

        def candidate(prefix_count, tail_count):
            tail_start = max(prefix_count, stem_end - tail_count)
            # A cut through a revision must never turn 00 and 10 into the
            # same "...0". Keep the whole token on the side that touched it.
            for start, end, _ in identifiers:
                if start < prefix_count < end:
                    prefix_count = end
                if start < tail_start < end:
                    tail_start = start
            tail_start = max(prefix_count, tail_start)
            pieces = [text[:prefix_count]]
            pieces.extend(value for start, end, value in identifiers
                          if start >= prefix_count and end <= tail_start)
            tail = text[tail_start:]
            if tail and (not pieces or tail != pieces[-1]):
                pieces.append(tail)
            return marker.join(piece for piece in pieces if piece)

        while (prefix_length > 3 or tail_length > min(3, stem_end)):
            fitted = candidate(prefix_length, tail_length)
            if measure(fitted) <= max_width:
                # Use remaining room for more human-readable context around the
                # protected identifiers.
                while prefix_length + tail_length < stem_end:
                    grown = candidate(prefix_length + 1, tail_length)
                    if measure(grown) <= max_width:
                        prefix_length += 1
                        continue
                    grown = candidate(prefix_length, tail_length + 1)
                    if measure(grown) <= max_width:
                        tail_length += 1
                        continue
                    break
                return candidate(prefix_length, tail_length)
            if tail_length > 3:
                tail_length -= 1
            elif prefix_length > 3:
                prefix_length -= 1
            else:
                break
        # When even the shortest context would obscure a revision, keep
        # the complete identifier rather than displaying identical suffixes.
        token = identifiers[-1][2]
        minimal = "…" + token + ("…" if identifiers[-1][1] < stem_end else "") + suffix
        if measure(minimal) <= max_width:
            return minimal
    right = min(8, max(1, len(text) - 1))
    while right > 1 and measure(marker + text[-right:]) > max_width:
        right -= 1
    left = 1 if measure(text[:1] + marker + text[-right:]) <= max_width else 0
    while left + right < len(text):
        prefer_left = left / max(1, left + right) < .55
        options = ((left + 1, right), (left, right + 1)) if prefer_left else (
            (left, right + 1), (left + 1, right))
        accepted = False
        for next_left, next_right in options:
            if next_left + next_right >= len(text):
                continue
            candidate = text[:next_left] + marker + text[-next_right:]
            if measure(candidate) <= max_width:
                left, right, accepted = next_left, next_right, True
                break
        if not accepted:
            break
    return text[:left] + marker + text[-right:]

# The single-file builder replaces this fallback with a fixed date literal.
BUILD_DATE = datetime.now().strftime("%Y/%m/%d")
VERSION_HISTORY = (
    ("v0.20.0", "2026/12/18", (
        "Improved: Load hidden tabs on demand and block rename and compare on outdated search results.",
        "Redesigned: Higher contrast, compact panel controls and clearer copy and move directions.",
        "Fixed: Quick Filter targets the focused panel and keeps search results in their tab.",
        "Improved: F4 keyboard navigation, changed filter alerts and full paths in F9 review.",
        "Improved: Restore tabs directly, reuse placeholder artwork and zoom without rebuilding file rows.",
    )),
    ("v0.19.9", "2026/12/15", (
        "Fixed: F9 never replaces folders; conflicts are rechecked before file replacement.",
        "Improved: Content comparison, cancellable result display, preview search and folder responsiveness.",
        "Improved: High-zoom structure keys, transfer labels and diagnostic summaries.",
    )),
    ("v0.19.8", "2026/12/02", (
        "Fixed: Document opening runs in an isolated, cancellable Shell helper with durable phase, failure and timeout diagnostics.",
        "Added: Recovery of unfinished sessions without fatal dumps, and a draggable, remembered event/detail divider in diagnostics.",
    )),
    ("v0.19.7", "2026/11/30", (
        "Added: Opt-in mouse button shortcuts and native MX Master 3S thumb-wheel inversion with saved originals and readback verification.",
    )),
    ("v0.19.6", "2026/11/30", (
        "Added: Optional foreground-only Outlook Quick Step key mappings, with editable shortcuts and release-once triggers.",
        "Added: Outlook hotkey settings, safe pass-through outside Outlook, pause-on-error diagnostics and automatic cleanup.",
    )),
    ("v0.19.5", "2026/11/17", (
        "Improved: Control indicators share scanline coverage to reduce first-use rendering cost without changing their pixels.",
        "Fixed: Snapped-window borders are preserved; normal work-area fitting is recorded as Info rather than a lost-window warning.",
        "Added: Folder read diagnostics retain safe worker stages and source frames without transferring traceback objects.",
        "Added: File operation photo summaries include bounded failure categories and OS/Shell codes without paths.",
    )),
    ("v0.19.4", "2026/11/12", (
        "Fixed: F3 Preview recovers offscreen positions and fits the current monitor after activation, display changes and scaling.",
        "Improved: Windows folder listings reuse enumeration metadata instead of reopening ordinary files for attributes and size.",
        "Added: Automatic window-placement diagnostics include a photo-ready geometry summary without document names.",
    )),
    ("v0.19.3", "2026/11/11", (
        "Fixed: Folder metadata scans use background workers, discard obsolete results, and schedule the next audit after completion.",
        "Fixed: Preview syntax styling uses line-local positions and cancellable batches to keep the interface responsive.",
        "Improved: Preview styling and divider layout delays have named automatic diagnostics.",
    )),
    ("v0.19.2", "2026/11/10", (
        "Added: The automatic Error / Warning log records prolonged UI stalls while they are happening and summarizes slow folder operations without collecting filenames or file contents.",
        "Fixed in v0.19.1: F3 Markdown table columns stay aligned with mixed-language text and enlarged fonts.",
    )),
    ("v0.19.0", "2026/11/06", (
        "Fixed: Closed dialogs, previews and comparison tabs release owned Tk resources and cancel deferred UI work.",
        "Fixed: Failed replacement moves preserve recovery copies; stale space scans no longer replace newer results.",
        "Improved: Settings reuses style fonts; column sizing and selective search avoid repeated metadata work without changing results.",
        "Improved: Folder-heavy searches coalesce progress updates while preserving exact counts and live completion status.",
        "Improved: Automatic diagnostics cover finalizer, Tcl callback and early settings failures with version, time and safe context.",
        "Improved: Extreme-scale laptop layouts keep bottom shortcuts and zoom reachable when compact actions need to wrap.",
        "Improved: Disabled and pressed buttons have distinct states in both themes; search hints name the visible action.",
        "Fixed: Reentrant tooltip display no longer leaves expiry callbacks for destroyed controls.",
    )),
    ("v0.18.49", "2026/11/05", (
        "Fixed: Laptop layouts reserve bottom shortcuts, zoom and panel filters before allocating the file viewport at enlarged reading scales.",
        "Fixed: Startup and display changes fit the main window to the available monitor work area; narrow panels retain useful filename space with horizontal scrolling for details.",
    )),
    ("v0.18.48", "2026/11/02", (
        "Fixed: F4 Search recovers saved or disconnected-monitor positions and fits the current work area on activation and display changes.",
        "Improved: Search window recovery retains results and selection without disturbing normal dragging, minimization or valid maximization.",
    )),
    ("v0.18.47", "2026/11/02", (
        "Fixed: Git overlay queries retry once in the background after a timeout, restoring known states without changing folders or refreshing manually.",
        "Improved: Git timeout diagnostics include attempt, command budget and query duration; unknown files are never labeled clean.",
    )),
    ("v0.18.46", "2026/10/30", (
        "Fixed: Startup selects the first row after restoring saved sorting and filters, instead of scrolling to an old selection near the bottom.",
        "Added: Read-only Registry (.reg) syntax preview highlights keys, values, types, comments and deletions without importing registry data.",
    )),
    ("v0.18.45", "2026/10/29", (
        "Improved: Native crash diagnostics recover automatically on restart with the crashing version, system time, runtime and a photo-friendly summary.",
        "Known issue: An intermittent native Compare crash remains unexplained; diagnostic capture is not a root-cause fix.",
        "Improved: Copy and move keep the interface responsive, resolve conflicts on the UI thread and allow stopping after the current item.",
        "Improved: Scaled prompts and recovery dialogs preserve safe keyboard choices, nested focus, scrollable details and reachable actions.",
        "Improved: Saved workflows support filtering and accessible full details; operation results list failures first with targeted retry.",
        "Fixed: Folder lists reuse metadata for filtering and sorting, retain state on read failure and preserve explicit search-result tab scope.",
        "Fixed: Preview readers reject special streams before opening and verify opened files without blocking on a replaced pipe.",
        "Fixed: Switching Markdown tabs during background checks retains folds and reading state.",
        "Fixed: Closed workflow and rename dialogs release owned variable traces instead of retaining destroyed windows.",
    )),
    ("v0.18.44", "2026/10/28", (
        "Improved: Preview, text comparison and batch rename group controls by measured width; wide windows reclaim rows without shrinking fonts.",
        "Improved: Search keeps progress and elapsed details near the query and fits result actions to their labels.",
        "Improved: Settings use inline selectors and optional examples for General and Paths & Operations.",
    )),
    ("v0.18.43", "2026/10/25", (
        "Improved: CSV/TSV preview supports complete multiline cells with Wrap, stable manual widths and retained selection when changing header mode.",
        "Fixed: Visual preview redraws no longer undo manual panning after search; oversized value dialogs stay responsive and preserve full-value Copy.",
        "Improved: Shared render reliability checks cover all six structured extensions, table reflow cancellation, source fallback and scaled controls.",
    )),
    ("v0.18.42", "2026/10/23", (
        "Fixed: F3 Preview accepts Tcl pixel-object geometry without a TypeError during JSON/Markdown loading.",
        "Improved: Diagnostics group propagation of one exception into a photo-friendly incident card with root location, version, system time and runtime; original audit records remain available.",
    )),
    ("v0.18.41", "2026/10/23", (
        "Fixed: Structured preview no longer loops through layout and progress changes after Expand All or Cancel; height-only changes preserve the viewport.",
        "Improved: Expand/collapse loaded nodes runs in cancellable batches; cancel restores the previous expansion state and rejects stale layout callbacks.",
    )),
    ("v0.18.40", "2026/10/23", (
        "Improved: Structured preview wraps complete values into variable-height rows; long-cell layout stays responsive and search reveals matching lines.",
        "Fixed: Structured preview keeps manually resized key columns stable during font scaling and window resizing.",
    )),
    ("v0.18.39", "2026/10/23", (
        "Fixed: Structured preview keeps previously found branches expanded while navigating matches in the same search.",
        "Added: Find All Matched (Ctrl+Enter) expands matching paths in cancellable batches, with explicit display limits and compact scalable controls.",
    )),
    ("v0.18.38", "2026/10/22", (
        "Fixed: Table preview searches include headers and every matching cell, reveal long values and preserve lossless Copy. UTF-32 BOM text is decoded correctly.",
        "Improved: Render search clears stale highlights, retains image matches across zoom and labels partial Notebook/graphics results. Unchanged image redraws reuse buffers.",
    )),
    ("v0.18.37", "2026/10/22", (
        "Fixed: Structured preview search stays in the rendered tree, scans in the background and reveals matched ancestor paths instead of switching to Source.",
        "Improved: Long scalar matches show bounded excerpts; search supports cancellation and stale-result protection. Very long Source lines avoid word-wrap layout.",
    )),
    ("v0.18.36", "2026/10/22", (
        "Improved: Errors and warnings automatically save bounded recent diagnostics; no Debug or Verbose switch is needed.",
        "Fixed: Limited JSON/YAML/TOML structure previews search loaded Source instead of silently missing later nodes; expand/collapse are direct scalable icon buttons.",
    )),
    ("v0.18.35", "2026/10/21", (
        "Fixed: Git overlay failures retain valid cached states and report safe automatic warnings; per-user Git installations and failed Shell icon lookups are handled.",
        "Improved: Git/SVN badges retain their size beside OneDrive; Error / Warning log lists newest events first and Refresh returns to the top.",
    )),
    ("v0.18.34", "2026/10/20", (
        "Added: F3 renders structured JSON/JSONL/YAML/TOML, CSV/TSV tables, SVG, Mermaid, saved notebooks, patches and safe static HTML with a shared Source switch.",
        "Improved: Read-only previews include search/copy, explicit loading and fallback notices, bounded inputs, cancellation and isolated offline graphics; document code is never executed.",
    )),
    ("v0.18.33", "2026/10/20", (
        "Improved: OneDrive uses attached top-right triangles with white diagonal bevels and dark shadows; cyan-blue marks local sync and light violet marks online-only.",
        "Improved: Similar icon colors use a lighter overlay face without recoloring the icon or querying extra file metadata.",
    )),
    ("v0.18.32", "2026/10/16", (
        "Improved: Git/SVN overlays keep their symbols and sizes at top-left; OneDrive uses color-only top-right triangles, leaving bottom corners reserved.",
    )),
    ("v0.18.31", "2026/10/16", (
        "Improved: OneDrive status badges use solid high-contrast colors, thicker symbols and light/dark borders; syncing arrows are distinct from online-only clouds.",
        "Improved: Larger cloud badges stay legible over file icons and selected rows, while unknown metadata is never labeled synchronized.",
    )),
    ("v0.18.30", "2026/10/15", (
        "Improved: Search groups folder, filename, content and size/date conditions in a compact control area with right-aligned Search and Stop.",
        "Added: Search exposes result actions above the list, a right-click menu, F2 Rename and F11 Copy Path; size filters support kB, MB and GB.",
        "Improved: Search result actions wrap at large text sizes without shrinking fonts; running and terminal states remain visible above results.",
    )),
    ("v0.18.29", "2026/10/15", (
        "Improved: Search keeps progress and explicit running, complete, empty, cancelled, partial and failed states beside its controls.",
        "Improved: Preview and comparison activity stays above content; unknown search durations no longer show speculative estimates.",
        "Improved: Settings uses concise explanations with accessible Auto Font details; unchanged rename items use neutral styling.",
        "Fixed: Markdown Preview remains read-only while the initial document loads.",
    )),
    ("v0.18.28", "2026/10/14", (
        "Improved: Diagnostic events are listed by system time, version, level and event, with selectable structured details and duplicate removal.",
        "Added: Confirmed log clearing removes error/debug records and rotated copies while automatic logging remains active.",
        "Fixed: Windows Preview no longer attempts an unsupported X11 tab shortcut alias.",
    )),
    ("v0.18.27", "2026/10/13", (
        "Fixed: Temporary search-result visibility resets when switching file-list view modes, preventing repeated folder refreshes.",
    )),
    ("v0.18.26", "2026/10/13", (
        "Added: Search results label Hidden and System attributes without excluding those items.",
        "Improved: Double-click locates a search result and closes Search; Go to File keeps Search open. Hidden targets can be selected without changing visibility settings.",
    )),
    ("v0.18.25", "2026/10/09", (
        "Added: Automatic bounded Error/Warning logs capture callback, Python/thread failures and emitted warnings independently of Debug mode.",
        "Improved: Every diagnostic includes local time with timezone, UTC, PFC version and session ID; Help log viewer identifies the current version and file location.",
    )),
    ("v0.18.24", "2026/10/09", (
        "Improved: Git/SVN overlays use bounded last-known snapshots on the first paint when entering covered subfolders; fresh status loads in the background.",
        "Improved: Recent ancestor scans are reused without crossing nested repository boundaries, and per-file overlay aggregation avoids repeated filesystem resolution.",
    )),
    ("v0.18.23", "2026/10/08", (
        "Fixed: Concurrent Windows settings saves retry temporary sharing conflicts without discarding the previous configuration.",
        "Fixed: Tab focus uses the native border without a redundant redraw callback when returning from dialogs.",
    )),
    ("v0.18.22", "2026/10/08", (
        "Improved: ZIP creation reuses operation-local file metadata while preserving archive layout and progress reporting.",
        "Improved: Repeated folder-change notifications are merged before reaching the interface, without losing later changes.",
        "Improved: Portable builds use one checked module manifest with syntax-aware import handling and source markers.",
    )),
    ("v0.18.21", "2026/10/08", (
        "Fixed: Link and junction operations preserve the selected item, including deletion on Python 3.11.",
        "Fixed: Attachment collisions, interrupted archives and stale archive drafts no longer overwrite existing data silently.",
        "Fixed: Concurrent settings saves and invalid rename or search inputs are handled safely.",
        "Improved: Version control queries are bounded, discard stale results and never mark a failed query as clean.",
    )),
    ("v0.18.20", "2026/10/07", (
        "Fixed: Unsupported platform-specific Preview tab shortcuts no longer prevent files from opening on Windows.",
    )),
    ("v0.18.19", "2026/10/07", (
        "Added: Help Debug mode records private, bounded Preview diagnostics without document contents or filenames.",
        "Improved: Preview setup failures show an error instead of leaving an empty window; diagnostic logs can be viewed and saved.",
    )),
    ("v0.18.18", "2026/10/06", (
        "Fixed: Auto Font Size stays stable while changing folders, tabs, selections and scrolling.",
        "Improved: Auto fitting runs after settled window-width, monitor or explicit layout changes, without measuring filenames during browsing.",
    )),
    ("v0.18.17", "2026/10/06", (
        "Fixed: Checkboxes, radio buttons and menu selection marks follow the interface reading scale.",
        "Fixed: Comparison, workflow and confirmation dialogs retain the selected text size, including open windows.",
        "Improved: Settings navigation, top previews and action rows remain readable at enlarged scales and narrow widths.",
        "Improved: Batch rename reserves its footer and uses compact action labels without shrinking text.",
        "Fixed: Folder comparison path headers no longer cause repeated layout redraws after swapping sides.",
    )),
    ("v0.18.16", "2026/10/04", (
        "Fixed: Excel comparison shows loaded cells, explicit empty states and Strict workbook support.",
        "Added: Independent left/right file pairing and per-side Base Folder context actions for folders and archives.",
        "Improved: Readable comparison highlights separate changed lines, changed characters, search and selection.",
        "Fixed: 7z directory attributes and archive draft side ownership.",
        "Fixed: Folder tree polling survives font changes while row geometry settles.",
    )),
    ("v0.18.15", "2026/10/02", (
        "Added: Background text/Markdown review up to 20 MiB per side, wide-line navigation, draft editing and reviewed differences.",
        "Added: Read-only Excel sheet, stored-value, formula and row-key comparison.",
        "Added: ZIP/7z comparison drafts with explicit reviewed write-back, verification and backups.",
    )),
    ("v0.18.14", "2026/10/02", (
        "Maintenance: Prepare the dedicated Windows test desktop after guest execution readiness, including resumed VM sessions.",
    )),
    ("v0.18.13", "2026/10/02", (
        "Added: Auto Font Size fits sampled Panel 1–2 filenames at 100–300%, with compact hover-revealed zoom controls.",
        "Improved: Grouped popup search, comparison, rename and folder controls preserve more content space.",
    )),
    ("v0.18.12", "2026/10/01", (
        "Fixed: Double-click opens scrolling filenames across the text-overlay boundary.",
        "Fixed: Visible folders retain polling protection against lost change notifications and refresh errors.",
        "Improved: Scaled Settings scroll as one page with responsive comparisons; Preview has readable checkmarks, a Render toggle and one-row search controls.",
    )),
    ("v0.18.11", "2026/09/25", (
        "Improved: Settings follows the interface reading size, with scrollable large-text previews and always-accessible action buttons.",
        "Added: Numbered panel-origin lines, named tab groups and synchronized tab-strip scrolling; groups persist across sessions and workspaces.",
    )),
    ("v0.18.10", "2026/09/25", (
        "Maintenance: Added measured test workflows, comparable timing and token reports, Windows readiness gates and release verification.",
    )),
    ("v0.18.9", "2026/09/25", (
        "Fixed: PFC tooltips cancel on focus loss, stale hover and owner closure; Escape, pointer approach and an eight-second limit dismiss visible help.",
    )),
    ("v0.18.8", "2026/09/25", (
        "Added: Opt-in Markdown project search and wiki links with explicit scope, depth and resource limits; duplicate targets require a choice.",
        "Added: On-demand Markdown backlinks distinguish exact paths from ambiguous filename references without a persistent index.",
    )),
    ("v0.18.7", "2026/09/25", (
        "Fixed: Folder-tree rows use native images instead of separate overlays; navigation reveals the complete selected row after sticky layout changes.",
        "Fixed: Code and YAML previews no longer fail on a translated syntax-label parameter collision.",
        "Added: F3 multi-file tabs retain each document's reading position, search and view mode; inactive tabs load only when selected.",
    )),
    ("v0.18.6", "2026/09/23", (
        "Attempted: Folder-tree scroll repaint synchronization; user retesting still found tearing. Superseded by native-row rendering in v0.18.7.",
    )),
    ("v0.18.5", "2026/09/23", (
        "Added: F8 Git/SVN status, scoped Tortoise commit/push dialogs, history and revision graphs, shared with PFC context menus.",
        "Improved: A measured-width action bar fits F8 without shrinking fonts or displacing zoom; compact labels preserve transfer destinations.",
    )),
    ("v0.18.4", "2026/09/23", (
        "Improved: Layout settings compare complete 1–4 panel workspaces, with a visible folder tree and shared or independent tabs.",
        "Improved: Before and After show explicit panel counts; enlarged comparisons follow the same draft layout and tab style.",
    )),
    ("v0.18.3", "2026/09/23", (
        "Added: Every Settings page has a fixed-top preview that reflects draft choices before Apply.",
        "Added: Safe examples for file columns, operation policies, path prefixes, Markdown, language and Windows startup.",
    )),
    ("v0.18.2", "2026/09/23", (
        "Fixed: Folder icons keep their own identity when navigating or changing font scale, instead of sharing the Downloads icon.",
        "Improved: Bounded icon caching preserves displayed images and independent Git/SVN and OneDrive badges.",
    )),
    ("v0.18.1", "2026/09/23", (
        "Improved: Settings keeps larger Before/After previews visible and compares both styles at full size.",
        "Improved: Font samples show the applied scale; settings explain scope, dependencies and delete safety beside each option.",
        "Improved: Enabled settings use clear checkmarks instead of crosses, with distinct off and disabled states.",
    )),
    ("v0.18.0", "2026/09/23", (
        "Fixed: Empty and files-only folders no longer show a false expand icon before being opened.",
        "Improved: Visible folder expansion hints are checked in the background without recursive scanning or blocking navigation.",
    )),
    ("v0.17.29", "2026/09/23", (
        "Fixed: Folder trees load siblings along the active path on startup, without extra clicks or recursive scanning.",
        "Fixed: Dotted hierarchy lines connect actual branches; background loading preserves sorted folders and selection.",
    )),
    ("v0.17.28", "2026/09/22", (
        "Added: Named workspaces, comparison sessions, command search and Markdown reading bookmarks.",
        "Improved: Compact comparison rules, safe exclusion-aware copy plans, inert reports and inline differences.",
        "Fixed: Text editing preserves encoding and line endings, detects external changes and protects unsaved drafts.",
        "Improved: Clearer typography, stable-width active tabs and responsive comparison columns.",
    )),
    ("v0.17.27", "2026/09/22", (
        "Added: Categorized PFC Settings with draft Apply/Cancel and actual style comparison screenshots.",
    )),
    ("v0.17.26", "2026/09/22", (
        "Fixed: Folder-tree ancestor guides draw immediately on startup without loading sibling folders.",
        "Improved: All floating ancestors are shown directly, without an Earlier Ancestors menu.",
    )),
    ("v0.17.25", "2026/09/22", (
        "Added: Floating folder-tree ancestors keep parent icons and names visible while scrolling, aligned with hierarchy lines.",
    )),
    ("v0.17.24", "2026/09/22", (
        "Fixed: Folder-tree double-click reliably expands or collapses without background synchronization resetting the tree.",
        "Improved: Folder icons sit on tree junctions so parent-child relationships are clear and indentation uses less space.",
    )),
    ("v0.17.23", "2026/09/22", (
        "Improved: Fine dotted folder-tree connectors, compact plus controls and antialiased folder and drive icons.",
        "Added: Expand All for the current folder, off by default, with cancellable bounded background expansion.",
    )),
    ("v0.17.22", "2026/09/21", (
        "Fixed: Offscreen windows return to the visible desktop after startup, monitor removal or resume.",
        "Improved: One-panel folder trees expand the active folder by default and hide collapse indicators.",
    )),
    ("v0.17.21", "2026/09/21", (
        "Added: One-panel workspace with shared tabs, a lazy folder tree and explicit copy/move/compare destinations.",
        "Improved: Solid folder-tree hierarchy lines stay aligned across scrolling, zoom and color themes.",
        "Improved: Compact, high-resolution tab-lock badges distinguish locked and return-to-folder modes.",
    )),
    ("v0.17.20", "2026/09/20", (
        "Added: Right-click panel background for panel counts, context-menu mode, view modes, columns, font size and colors.",
        "Added: Tab context menus include shared Tab Style and grouped Tab Color; empty tab bars expose style settings.",
        "Improved: View-mode and zoom controls support context menus; keyboard access and settings stay consistent with the main menu.",
    )),
    ("v0.17.19", "2026/09/19", (
        "Added: Read-only Markdown tasks, labeled callouts, section navigation and folding with complete search/copy.",
        "Added: Exact local Markdown links and Back within a fixed folder boundary, without indexing or wider searches.",
        "Improved: Markdown reads and parsing use a cancellable, memory-limited worker with timeout and explicit source fallback.",
        "Fixed: Folded Unicode search crashes, link offset drift and clicks ignored during background refresh.",
    )),
    ("v0.17.18", "2026/09/19", (
        "Fixed: Nested column menus reopen reliably and support one-level-at-a-time keyboard navigation.",
        "Improved: Simpler column menus, a saved Git/SVN overlay switch and clearer OneDrive availability explanations.",
        "Added: Read-only Markdown tables and properties with complete cell text, search and source view; corrected heading sizes.",
        "Improved: Compact zoom keeps the percentage menu and plus/minus controls without a down arrow.",
    )),
    ("v0.17.17", "2026/09/19", (
        "Added: Per-column header menus and View > File Columns organize visibility, sorting and date/time formats with saved preferences.",
        "Fixed: GB/TB text keeps the normal font size and reuses rendered cells to avoid redraw flicker; Windows hidden attributes are recognized.",
        "Improved: Pixel-sized fonts preserve selected zoom across lock/resume and changes in Tk scaling.",
        "Added: Background OneDrive status badges from fast local metadata, distinct from Git overlays; unknown states are not labeled synced.",
    )),
    ("v0.17.16", "2026/09/17", (
        "Fixed: Breadcrumb fonts and positions resynchronize after unlock, restore and focus changes, preventing overlapping path text at 150% zoom.",
        "Improved: Folder names in the path bar are underlined; the current folder remains bold and F12 still edits the full path.",
    )),
    ("v0.17.15", "2026/09/16", (
        "Improved: Compact file sizes use whole-number rounding with kB/MB, bold GB and bold red TB units; modified dates align right and Name receives the saved space.",
        "Added: Long Filename Scrolling reads the focused name without middle ellipses; View controls scrolling and Explorer/PFC right-click preferences.",
        "Changed: Removed the two-second dwell popup; leaving predefined folder prefixes restores the ROOT icon and full path, with vivid prefix icons inside matching folders.",
        "Fixed: Refresh preserves the focused file; corrupt ZIP files no longer raise an archive-menu counting thread exception.",
    )),
    ("v0.17.14", "2026/09/16", (
        "Improved: Folder-prefix icons use antialiased rendering for sharper edges at every font size.",
        "Fixed: Parent and Home buttons match in size; toolbar, menu and preference icons scale consistently with the font.",
    )),
    ("v0.17.13", "2026/09/16", (
        "Added: Home detects common folder prefixes, changes its icon, and shortens breadcrumbs while F12 retains the full path.",
        "Added: Right-click Home to configure three custom folder prefixes and icons saved in INI preferences.",
        "Fixed: Folder paths containing percent signs no longer break saved navigation settings.",
    )),
    ("v0.17.12", "2026/09/15", (
        "Added: Ctrl+mouse wheel adjusts global font size in 25% steps; compact zoom controls keep Auto inside the percentage menu.",
        "Changed: Clickable breadcrumbs prioritize the current folder, with full-path editing and direct per-tab view selection.",
        "Changed: Lighter tab backgrounds improve contrast.",
        "Fixed: Path editing preserves invalid input and stays synchronized when navigating; archive breadcrumbs retain the original location.",
    )),
    ("v0.17.11", "2026/09/14", (
        "Fixed: Leaving an archive returns to its original folder even when temporary files are locked; failed cleanup is retried without losing navigation state.",
    )),
    ("v0.17.10", "2026/09/14", (
        "Fixed: File paths in the path bar locate and select the file without executing it, including filtered and archive views.",
        "Changed: Entering a folder selects the first row and scrolls to the top; refreshing the current folder preserves position.",
    )),
    ("v0.17.9", "2026/09/14", (
        "Changed: Opening Search clears previous name/mask, content, filters and results.",
        "Fixed: Archive folders opened in new or locked tabs return to the original archive folder instead of the temporary workspace.",
    )),
    ("v0.17.8", "2026/09/10", (
        "Fixed: Folder refresh during a file drag preserves the selected rows, including in Git working folders.",
        "Fixed: Pending folder changes refresh after dropping or cancelling a drag.",
    )),
    ("v0.17.7", "2026/09/02", (
        "Fixed: Large folder deletion and Recycle Bin operations no longer block the PFC interface or mouse interaction.",
        "Added: Delete operations now show live activity, item progress, and estimated time remaining.",
    )),
    ("v0.17.6", "2026/08/30", (
        "Changed: PFC returned to one public GitHub repository for development, downloads, and updates.",
    )),
    ("v0.17.5", "2026/08/30", (
        "Changed: PFC updates now come from the public pfc-releases channel while development remains private.",
        "Added: Update downloads verify the release version and SHA-256 checksum before installation.",
    )),
    ("v0.17.4", "2026/08/28", (
        "Adjusted: Right-click now opens the native Windows Explorer menu directly and releases F8 for future use.",
        "Adjusted: The PFC actions menu opens after a selected item remains under the pointer for two seconds.",
    )),
    ("v0.17.3", "2026/08/28", (
        "Fixed: Visible local folders now refresh immediately from Windows filesystem change events.",
        "Adjusted: Replaced two-second foreground scanning with event-driven refresh and a low-frequency safety check.",
    )),
    ("v0.17.2", "2026/08/28", (
        "Fixed: Half-screen windows no longer select oversized automatic fonts, and Ext uses only four Latin-character widths so Name receives the remaining space.",
    )),
    ("v0.17.1", "2026/08/28", (
        "Added: PFC starts automatically after Windows sign-in by default using a per-user setting that requires no administrator permission.",
        "Added: The Windows notification-area icon can open PFC, enable or disable automatic startup, or exit the app.",
        "Fixed: Directly contained Git repositories keep their own status boundary even when viewed from inside another work tree.",
    )),
    ("v0.17.0", "2026/08/25", (
        "Redesigned: Header menus now separate Files, Go, View, Tools, and Help with a shallow task-focused hierarchy.",
        "Redesigned: The file context menu keeps frequent actions visible and groups analysis, archive, and advanced actions one level deep.",
        "Fixed: Menu availability now follows selection, platform, and archive-workspace context, including Explorer Menu.",
    )),
    ("v0.16.9", "2026/08/24", (
        "Fixed: Dropped Windows executables use safe Shell type icons and guarded GDI resources so icon loading cannot close PFC.",
        "Fixed: Ctrl+Up and other new-tab paths inherit the current UI scale so file icons match existing tabs.",
    )),
    ("v0.16.8", "2026/08/21", (
        "Fixed: Portable Windows drag-and-drop keeps its COM interface types isolated so files can be dragged from PFC into Explorer and Teams.",
        "Fixed: Copy and move operations support Windows extended-length paths, including deeply nested non-ASCII file names.",
    )),
    ("v0.16.7", "2026/08/17", (
        "Added: Text file comparisons support direct selection, editing, and side-specific Save buttons or Ctrl+S.",
        "Fixed: Saving aligned text comparison content excludes blank rows used only as difference placeholders.",
    )),
    ("v0.16.6", "2026/08/17", (
        "Added: F8 opens the native Windows Explorer context menu for the selected local file or folder.",
        "Fixed: Leaving a removed ZIP/7z workspace now falls back through parent folders to the first accessible location.",
        "Fixed: Archive extraction layout warnings inspect only root-level items, and Ext now has a fixed six-character width.",
    )),
    ("v0.16.5", "2026/08/09", (
        "Adjusted: Git/SVN status badges use solid status-color faces, crisp dark outlines, and clearly separated small symbols without white rings.",
        "Added: Repository root folders show clean or changed Git/SVN overlays from their parent folder, without entering the project.",
        "Adjusted: Repository clean status also considers locally known upstream ahead or behind state without delaying navigation with a network fetch.",
    )),
    ("v0.16.4", "2026/08/09", (
        "Added: Folder Compare can treat text files as equivalent while ignoring invisible representation differences such as BOMs, line endings, trailing spaces, Unicode composition, and control characters.",
        "Adjusted: Shortened file names preserve release and revision identifiers so similarly named versions remain distinguishable.",
        "Added: Archive extraction menus show contained folder and file counts without delaying the context menu.",
        "Adjusted: Git/SVN overlays use larger badges, stronger dual outlines, and better-spaced status symbols.",
    )),
    ("v0.16.3", "2026/08/08", (
        "Fixed: Git/SVN status checks run without console windows and unchanged results no longer repaint or flicker the file list.",
        "Adjusted: Git/SVN overlays use anti-aliased status symbols with dark and light outline layers for contrast on every icon and color scheme.",
    )),
    ("v0.16.2", "2026/08/08", (
        "Adjusted: Font Size now provides 100%, 125%, 150%, 200%, and 250% steps with automatic sizing across all five levels.",
    )),
    ("v0.16.1", "2026/08/08", (
        "Adjusted: Long file names and Compare Target paths use a middle ellipsis, with the full name shown after a three-second hover.",
        "Fixed: ZIP/7z extraction and archive comparison support Windows extended-length destination paths.",
        "Fixed: Folder comparison consistently handles folders and archives while excluding Git/SVN metadata trees.",
        "Fixed: Git/SVN overlays load without blocking folder navigation, and repository metadata folders open without status scans.",
    )),
    ("v0.16.0", "2026/08/07", (
        "Added: F9 can stage one selected file or folder as a visible Compare Target, then compare it with the next selected item.",
        "Adjusted: File icons occupy 90% of the selection-row height and show cached Git/SVN status overlays.",
        "Added: Search, compression, extraction, update download, and archive opening show smooth determinate progress with estimated time remaining.",
        "Fixed: ZIP/7z extraction writes safely to the destination without a long temporary-copy path, preventing repeated decompression failures.",
    )),
    ("v0.15.3", "2026/08/07", (
        "Added: Versions > Check Update securely validates a newer GitHub pfc.py, replaces the portable copy atomically, and restarts PFC after approval.",
        "Fixed: Search and background-operation progress windows now stop reliably on success, cancellation, unexpected errors, or missing worker results.",
        "Adjusted: Archive-folder loading immediately raises a cancellable progress window and explicitly stops it when ZIP/7z preparation finishes.",
        "Added: File/Folder Mix Sorting is enabled by default, with a View switch to restore folders-first grouping.",
    )),
    ("v0.15.2", "2026/08/06", (
        "Adjusted: Folder and File Tree views now use the current path as one root with connector lines, indentation, and expandable nested nodes.",
        "Adjusted: Replaced the app badge with a red-and-black interlocking-arrow mark and a light outline for dark-taskbar contrast.",
    )),
    ("v0.15.1", "2026/08/06", (
        "Added: Each panel can switch between List, Folder Tree, and File Tree views with lazy folder expansion.",
        "Added: Create native shortcuts beside selected items and send them to the clipboard as a move operation.",
        "Adjusted: Search, compression, and extraction show progress while archive work runs without blocking the main window.",
        "Adjusted: Reworked the application icon as a high-contrast yellow, blue, white, and red badge for dark taskbars.",
    )),
    ("v0.15.0", "2026/08/05", (
        "Added: Inline F2 rename and F7 folder creation, with stable Page Up/Down selection.",
        "Fixed: Header menus stay on the same monitor and Teams virtual attachments extract in the background without freezing PFC.",
        "Added: Search results can compare two selections or send the complete listing to a new panel tab.",
        "Added: ZIP compression, ZIP/7z extraction, and CMD or PowerShell folder shortcuts in the file context menu.",
        "Adjusted: The Diffs control is centered above the Compare divider, F12 is named Change Path, and the red app arrows have a yellow contrast edge.",
    )),
    ("v0.14.2", "2026/07/31", (
        "Adjusted: File extensions are displayed in uppercase, the Attr column is removed, and detail columns auto-fit while Name uses the remaining width.",
        "Adjusted: The application icon now uses bold red transfer arrows.",
    )),
    ("v0.14.1", "2026/07/31", (
        "Adjusted: Folder Space Analyzer now confirms Go to on left-click and offers explicit Recycle Bin or permanent delete actions on right-click.",
        "Fixed: F9 rejects file-versus-folder selections before opening Compare, preventing an empty comparison window.",
    )),
    ("v0.14.0", "2026/07/31", (
        "Added: Interactive Folder Space Analyzer with proportional size blocks, folder drill-down, cancellation, history, and one-click location in PFC.",
        "Added: Run supported files as administrator from the file context menu on Windows.",
        "Adjusted: Open ZIP and 7z archives in the background with visible, cancellable progress so large archives do not freeze PFC.",
        "Adjusted: Moved Auto Font Size into the View > Font Size menu.",
    )),
    ("v0.13.0", "2026/07/30", (
        "Added: Automatic font sizing adapts to window dimensions and visible panel count, with a saved View switch.",
        "Added: Browse ZIP and 7z archives as folders and copy, paste, move, rename, create, or delete their contents with safe archive rewrites.",
        "Added: Ubuntu support for navigation, file operations, in-app clipboard transfers, native Trash, fonts, and file opening.",
    )),
    ("v0.12.9", "2026/07/26", (
        "Added: Extension-aware F3 Preview with Python and popular code syntax colors plus Markdown source and rendered modes.",
        "Adjusted: F4 Search continuously auto-sizes result columns as matches arrive and preserves readable detail columns.",
    )),
    ("v0.12.8", "2026/07/23", (
        "Added: Open paired folder or archive files as reusable nested compare tabs with logical source paths.",
        "Adjusted: Unified standalone and nested file comparison around the same panes, difference map, navigation, search, and status layout.",
        "Adjusted: Routed F7, F8, Ctrl+F, and Esc to the active nested comparison for uninterrupted keyboard use.",
    )),
    ("v0.12.7", "2026/07/23", (
        "Adjusted: Auto-sized detail columns so the Name column consistently receives the remaining panel width.",
        "Adjusted: Made F5/F6 target the adjacent left panel from P2-P4, with explicit destination-first button labels.",
        "Adjusted: Replaced tab colours with familiar names and made both tab-lock edge markers more visible.",
    )),
    ("v0.12.6", "2026/07/23", (
        "Added: Compare folders, ZIP, and 7z sources with Set Base Folder, Diffs presets, expand/collapse, and side swapping.",
        "Adjusted: Unified file and folder comparison around synchronized left/right panes, a central swap control, difference navigation, search, and bottom status.",
        "Adjusted: Added semantic red difference/newer and purple orphan indicators, scalable controls, and delayed keyboard hints.",
    )),
    ("v0.12.5", "2026/07/22", (
        "Adjusted: Replaced tab-lock stripes with space-free solid edge markers that automatically contrast with each tab colour.",
    )),
    ("v0.12.4", "2026/07/22", (
        "Fixed: Clicking a file in an inactive panel now activates that panel before commands run.",
        "Adjusted: Added persistent active-panel accents and explicit F5/F6 destination panel labels.",
        "Added: Search filter summaries, one-click filter clearing, and a non-blocking settings-save warning.",
        "Adjusted: Refined Compare, folder-return selection, color schemes, and selection behavior for daily navigation.",
    )),
    ("v0.12.3", "2026/07/21", (
        "Fixed: Kept Ctrl+Up cloned-tab text visually consistent with existing tabs.",
    )),
    ("v0.12.2", "2026/07/18", (
        "Added: Drag Office 365 virtual attachments from Outlook and Teams into PFC panels.",
        "Fixed: Prevented Search result rows from overlapping at larger UI font sizes.",
    )),
    ("v0.12.1", "2026/07/17", (
        "Adjusted: Made every panel's Quick Filter permanently visible, with Ctrl+Y focus and no View-menu toggle.",
    )),
    ("v0.12.0", "2026/07/17", (
        "Added: Drag tabs between visible panels while preserving tab state and insertion order.",
        "Adjusted: Added scalable hierarchical menus with consistent indicators and outside-click dismissal.",
        "Adjusted: Made the clipboard summary responsive with the full first name and remaining-item count.",
        "Fixed: Improved pasted-file navigation, file-row spacing, multi-selection rename, and no-op drag handling.",
    )),
    ("v0.11.1", "2026/07/16", (
        "Adjusted: UI language changes apply immediately without restarting.",
        "Adjusted: Improved font rendering with native Windows typefaces and DPI awareness.",
        "Adjusted: Replaced compact version pop-ups with a scalable release-notes window.",
    )),
    ("v0.11.0", "2026/07/16", (
        "Added: Configurable two-to-four-panel layout with persistent panel state and next-panel operations.",
        "Added: Visual clipboard summary with overlapping native icons and concise remaining-item counts.",
        "Added: English, Traditional Chinese, Simplified Chinese, and Korean user interfaces.",
    )),
    ("v0.10.0", "2026/07/16", (
        "Added: Mouse drag reordering for tabs with persistent panel order.",
        "Added: Native file drag-and-drop between PFC and Windows File Explorer.",
        "Added: File and folder context menu with frequent operations and keyboard access.",
    )),
    ("v0.9.0", "2026/07/14", (
        "Added: Folder Compare with background scanning, filters, content checks, and copy-only Safe Sync dry runs.",
        "Added: Per-tab Quick Filter for the active file list.",
        "Added: Multi-Rename with live preview, validation, rollback, and in-session undo.",
    )),
    ("v0.8.8", "2026/07/14", (
        "Adjusted: Combined the v0.8.x change history into one window.",
    )),
    ("v0.8.6", "2026/07/14", (
        "Added: Right Skirt, Rounded, and Squarish tab styles with saved preference.",
        "Adjusted: Made Right Skirt the default and kept all tab styles at equal height.",
    )),
    ("v0.8.3", "2026/07/14", (
        "Added: Internal drag-and-drop with Copy and Shift+Move destination feedback.",
        "Added: Outlook attachment paste with attachment-aware clipboard summary.",
        "Adjusted: Aligned menu actions and keyboard shortcuts into separate columns.",
    )),
    ("v0.8.1", "2026/07/14", (
        "Added: Recycle Bin delete and explicit Shift+Del permanent delete.",
        "Added: Copy, move, and paste conflict choices with partial-failure recovery.",
        "Added: Keyboard-accessible Favorites and Recent Folders.",
    )),
    ("v0.8.0", "2026/07/13", (
        "Added: Dual file panels with tabs, navigation, sorting, and portable INI settings.",
        "Added: Preview, Search, Compare, and end-to-end keyboard operation.",
    )),
)


def ensure_config_defaults(config: configparser.ConfigParser) -> None:
    defaults = {
        "view": {"font_size": "small", "auto_font_size": "true",
                 "tab_style": "right_skirt", "panel_count": "2",
                 "ui_language": "en", "color_scheme": "light", "extension_effect": "true",
                 "mix_sorting": "true", "right_click_menu": "explorer",
                 "long_name_scrolling": "true", "column_ext": "true",
                 "column_size": "true", "column_modified": "true",
                 "date_order": "ymd", "time_style": "24", "size_emphasis": "true",
                 "onedrive_overlay": "true", "vcs_overlay": "true"},
        "refresh": {"auto_refresh": "true", "active_interval_ms": "2000",
                    "background_interval_ms": "10000", "network_interval_ms": "5000"},
        "operations": {"send_delete_to_recycle_bin": "true", "continue_after_error": "true"},
        "navigation": {"favorites": "[]", "recent_folders": "[]"},
        "startup": {"auto_start": "true"},
    }
    for section, values in defaults.items():
        if not config.has_section(section):
            config.add_section(section)
        for key, value in values.items():
            if not config.has_option(section, key):
                config.set(section, key, value)


def write_config_atomic(config: configparser.ConfigParser, path: Path) -> None:
    descriptor, name = tempfile.mkstemp(prefix=".pfc-config-", suffix=".tmp", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            config.write(stream)
            stream.flush()
            os.fsync(stream.fileno())
        # Windows can briefly deny replacement while another atomic writer
        # finishes closing/publishing its file. Never delete the destination to
        # force success, and never retry unrelated or persistent I/O failures.
        delays = (0.01, 0.02, 0.04, 0.08)
        for attempt in range(len(delays) + 1):
            try:
                temporary.replace(path)
                break
            except PermissionError as exc:
                if getattr(exc, "winerror", None) not in (5, 32, 33) or attempt == len(delays):
                    raise
                time.sleep(delays[attempt])
    finally:
        try: temporary.unlink(missing_ok=True)
        except OSError: pass


def config_json(value, **kwargs) -> str:
    """Escape literal percent signs only at the ConfigParser storage boundary."""
    return json.dumps(value, **kwargs).replace("%", "%%")


def hide_private_console() -> bool:
    """Hide a console created only for PFC, without hiding a user's shell."""
    if os.name != "nt":
        return False
    kernel32, user32 = ctypes.windll.kernel32, ctypes.windll.user32
    kernel32.GetConsoleWindow.restype = ctypes.c_void_p
    process_ids = (ctypes.c_uint32 * 64)()
    count = kernel32.GetConsoleProcessList(process_ids, len(process_ids))
    # An existing CMD/PowerShell console includes at least the shell and Python.
    if count != 1:
        return False
    window = kernel32.GetConsoleWindow()
    if not window:
        return False
    user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
    user32.ShowWindow(window, 0)  # SW_HIDE
    return True


def admin_launch_spec(path: Path, python_executable: str | None = None) -> tuple[str, str | None]:
    """Return the Windows elevated executable and parameters for a supported file."""
    path = path.resolve()
    suffix = path.suffix.casefold()
    quoted = f'"{path}"'
    if suffix in {".py", ".pyw"}:
        return python_executable or sys.executable, quoted
    if suffix == ".msi":
        return "msiexec.exe", f"/i {quoted}"
    if suffix in {".bat", ".cmd"}:
        return "cmd.exe", f'/c ""{path}""'
    if suffix == ".ps1":
        return "powershell.exe", f"-NoProfile -ExecutionPolicy Bypass -File {quoted}"
    return str(path), None


def enable_windows_dpi_awareness() -> bool:
    """Request the sharpest supported Windows DPI mode before Tk is created."""
    if os.name != "nt":
        return False
    try:
        bits = ctypes.sizeof(ctypes.c_void_p) * 8
        context = ctypes.c_void_p(-4 & ((1 << bits) - 1))  # PER_MONITOR_AWARE_V2
        if ctypes.windll.user32.SetProcessDpiAwarenessContext(context):
            return True
    except (AttributeError, OSError, ValueError):
        pass
    try:
        if ctypes.windll.shcore.SetProcessDpiAwareness(2) in (0, -2147024891):
            return True
    except (AttributeError, OSError):
        pass
    try:
        return bool(ctypes.windll.user32.SetProcessDPIAware())
    except (AttributeError, OSError):
        return False


def preferred_font_families(available) -> tuple[str, str]:
    names = {str(name).casefold(): str(name) for name in available}
    interface = next((names[name.casefold()] for name in
                      ("Segoe UI", "Ubuntu", "Noto Sans", "DejaVu Sans")
                      if name.casefold() in names), "TkDefaultFont")
    fixed = next((names[name.casefold()] for name in
                  ("Cascadia Mono", "Consolas", "Ubuntu Mono", "DejaVu Sans Mono")
                  if name.casefold() in names), "TkFixedFont")
    return interface, fixed


def configure_native_fonts(root) -> None:
    """Use ClearType-friendly native families while retaining current font sizes."""
    interface, fixed = preferred_font_families(tkfont.families(root))
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont",
                 "TkCaptionFont", "TkSmallCaptionFont", "TkTooltipFont"):
        try:
            tkfont.nametofont(name, root=root).configure(family=interface)
        except tk.TclError:
            pass
    try:
        tkfont.nametofont("TkFixedFont", root=root).configure(family=fixed)
    except tk.TclError:
        pass


def navigation_destination(path: Path) -> tuple[Path, Path | None]:
    """Return the folder to open and an existing file to select, if supplied."""
    target = path.expanduser().resolve()
    return (target.parent, target) if target.is_file() else (target, None)


def nearest_accessible_folder(path: Path) -> Path:
    """Walk upward from *path* until a readable folder is found."""
    candidate = Path(path).expanduser()
    try:
        candidate = candidate.resolve()
    except OSError:
        candidate = Path(os.path.abspath(candidate))
    while True:
        try:
            if candidate.is_dir():
                with os.scandir(candidate):
                    return candidate
        except OSError:
            pass
        parent = candidate.parent
        if parent == candidate:
            break
        candidate = parent
    for fallback in (Path.home(), *roots()):
        try:
            if fallback.is_dir():
                with os.scandir(fallback):
                    return fallback.resolve()
        except OSError:
            pass
    return Path.home()


def shortcut_path_for(source: Path, folder: Path) -> Path:
    suffix = ".lnk" if os.name == "nt" else ".shortcut"
    base = f"{source.stem if source.is_file() else source.name} - Shortcut"
    candidate = folder / f"{base}{suffix}"
    number = 2
    while candidate.exists():
        candidate = folder / f"{base} ({number}){suffix}"
        number += 1
    return candidate


def create_shortcut_file(source: Path, shortcut: Path) -> Path:
    """Create a native Windows shortcut or a portable symlink."""
    source, shortcut = source.resolve(), shortcut.resolve()
    if os.name == "nt":
        script = ("$w=New-Object -ComObject WScript.Shell;"
                  "$s=$w.CreateShortcut($env:PFC_SHORTCUT_PATH);"
                  "$s.TargetPath=$env:PFC_SHORTCUT_SOURCE;"
                  "$s.WorkingDirectory=(Split-Path -LiteralPath $env:PFC_SHORTCUT_SOURCE -Parent);"
                  "$s.Save()")
        environment = os.environ.copy()
        environment["PFC_SHORTCUT_SOURCE"] = str(source)
        environment["PFC_SHORTCUT_PATH"] = str(shortcut)
        subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            check=True, capture_output=True, env=environment,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    else:
        shortcut.symlink_to(source, target_is_directory=source.is_dir())
    return shortcut


def folder_history_selection(previous: Path, target: Path,
                             remembered: dict[Path, Path]) -> Path | None:
    """Choose the row to restore after entering or leaving a folder."""
    if previous != target and previous.parent == target:
        return previous
    return remembered.get(target)


def transfer_target_index(source_index: int, panel_count: int) -> int:
    """Return the intuitive adjacent destination for F5/F6 operations."""
    if panel_count < 2:
        return 0
    source_index = max(0, min(source_index, panel_count - 1))
    return 1 if source_index == 0 else source_index - 1


def version_key(value: str) -> tuple[int, ...]:
    """Return a comparable numeric key for a dotted PFC version."""
    parts = value.strip().lstrip("vV").split(".")
    if not parts or any(not part.isdigit() for part in parts):
        raise ValueError(f"Invalid PFC version: {value}")
    return tuple(int(part) for part in parts)


def downloaded_pfc_version(payload: bytes) -> str:
    """Validate a downloaded portable script and return its declared version."""
    if not payload or len(payload) > UPDATE_SIZE_LIMIT:
        raise ValueError("Downloaded pfc.py has an invalid size.")
    source = payload.decode("utf-8")
    match = re.search(r'^__version__\s*=\s*["\'](\d+\.\d+\.\d+)["\']',
                      source, re.MULTILINE)
    if match is None or "Python File Commander" not in source:
        raise ValueError("Downloaded file is not a valid PFC portable script.")
    compile(source, "pfc.py", "exec")
    return match.group(1)


def _download_update_file(url: str, size_limit: int, progress=None,
                          label: str = "pfc.py") -> bytes:
    request = urllib.request.Request(url, headers={
        "User-Agent": "Python-File-Commander-Updater",
    })
    with urllib.request.urlopen(request, timeout=20) as response:
        declared = response.headers.get("Content-Length")
        if declared and int(declared) > size_limit:
            raise ValueError(f"Downloaded {label or 'update data'} is too large.")
        total = int(declared) if declared else 0
        chunks, received = [], 0
        while True:
            chunk = response.read(64 * 1024)
            if not chunk:
                break
            chunks.append(chunk); received += len(chunk)
            if received > size_limit:
                raise ValueError(f"Downloaded {label or 'update data'} is too large.")
            if progress:
                progress(received, total or max(received + 1, size_limit), label)
        payload = b"".join(chunks)
        if progress:
            progress(total or received, total or received, label)
    return payload


def fetch_pfc_update(url: str = UPDATE_URL, progress=None) -> tuple[str, bytes]:
    payload = _download_update_file(url, UPDATE_SIZE_LIMIT, progress)
    return downloaded_pfc_version(payload), payload


def replace_portable_script(target: Path, payload: bytes) -> None:
    """Atomically replace pfc.py only after full validation succeeds."""
    downloaded_pfc_version(payload)
    temporary = target.with_name(f".{target.name}.update")
    try:
        with temporary.open("wb") as stream:
            stream.write(payload); stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def is_noop_drag_drop(items: list[Path], destination: Path) -> bool:
    """Treat a drag back to its source folder (or onto itself) as cancellation."""
    if not items:
        return False
    try:
        resolved_destination = destination.resolve()
        resolved_items = [item.resolve() for item in items]
    except OSError:
        return False
    if all(item.parent == resolved_destination for item in resolved_items):
        return True
    return len(resolved_items) == 1 and resolved_items[0] == resolved_destination


def scaled_tree_row_height(font_linespace: int, scale: float) -> int:
    """Keep text descenders clear while icons occupy about 90% of each row."""
    vertical_space = max(8, round(8 * scale))
    return max(24, font_linespace + vertical_space)


def automatic_font_size(fits, scales=None) -> str:
    """Largest supported content-fitting scale; 100% remains the hard floor."""
    for key, scale in reversed(tuple((scales or FONT_SCALES).items())):
        if fits(scale):
            return key
    return "small"


def extension_column_width(measure) -> int:
    """Keep Ext to four wide Latin characters and return the rest to Name."""
    return max(32, measure("MMMM"))


def ellipsize_middle(text: str, max_width: int, measure) -> str:
    """Fit text in a pixel width while preserving both its start and useful suffix."""
    if max_width <= 0:
        return ""
    if measure(text) <= max_width:
        return text
    ellipsis = "…"
    if measure(ellipsis) > max_width:
        return ""
    low, high = 0, len(text)
    while low < high:
        keep = (low + high + 1) // 2
        left = (keep + 1) * 3 // 5
        candidate = text[:left].rstrip() + ellipsis + text[-(keep - left):].lstrip()
        if measure(candidate) <= max_width:
            low = keep
        else:
            high = keep - 1
    left = (low + 1) * 3 // 5
    right = low - left
    return text[:left].rstrip() + ellipsis + (text[-right:].lstrip() if right else "")


def clipboard_header_widths(window_width: int, left_width: int, icon_width: int) -> tuple[int, int]:
    """Return bounded frame/text widths that can never extend past the header."""
    frame_width = max(0, window_width - left_width - 24)
    return frame_width, max(0, frame_width - icon_width - 4)


def split_clipboard_summary(label: str) -> tuple[str, str]:
    """Split a localized Clipboard prefix from its detail text."""
    for separator in (": ", "："):
        if separator in label:
            prefix, detail = label.split(separator, 1)
            return prefix + separator.rstrip(), detail
    return label, ""


def relaunch_with_pythonw() -> bool:
    """Hand a Windows GUI launch from python.exe to pythonw.exe once."""
    if os.name != "nt" or os.environ.get("PFC_PYTHONW") == "1":
        return False
    executable = Path(sys.executable)
    if executable.name.casefold() == "pythonw.exe":
        return False
    pythonw = executable.with_name("pythonw.exe")
    if not pythonw.is_file():
        return False
    environment = os.environ.copy()
    environment["PFC_PYTHONW"] = "1"
    subprocess.Popen([str(pythonw), *sys.argv], cwd=os.getcwd(), env=environment,
                     close_fds=True, creationflags=0x00000008)  # DETACHED_PROCESS
    return True


class FilePane(ttk.Frame):
    columns = ("ext", "size", "modified")
    all_sort_columns = ("name", "ext", "size", "modified")
    base_widths = {"name": 300, "ext": 55, "size": 85, "modified": 135}
    default_mix_sorting = True

    def __init__(self, master: tk.Misc, on_activate, on_change=lambda: None,
                 on_drag=lambda _action, _pane, _event: None,
                 on_context=lambda _pane, _path, _x, _y: None,
                 on_native_context=lambda _pane, _path, _x, _y: None,
                 on_open_file=lambda _pane, _path: False,
                 on_exit_archive=lambda _pane: False) -> None:
        super().__init__(master)
        self.on_activate = on_activate
        self.on_change = on_change
        self.on_drag = on_drag
        self.on_context = on_context
        self.on_native_context = on_native_context
        self.on_open_file = on_open_file
        self.on_exit_archive = on_exit_archive
        self.archive_session: ArchiveSession | None = None
        self.path = Path.home()
        self.history: list[Path] = []
        self.folder_selections: dict[Path, Path] = {}
        self.sort_column = "name"
        self.reverse = False
        self.mix_sorting = self.default_mix_sorting
        self.show_hidden = False
        self.show_system = False
        self.show_extensions = True
        self._date_values = {}
        self.mode = "files"
        self.view_mode = "list"
        self.display_title = self.path.name or str(self.path)
        self.lock_mode = "unlocked"
        self.tab_group = ""
        self.locked_path: Path | None = None
        self.on_locked_navigation = lambda _path: None
        self._signature = None
        self._listing_rows = ()
        self._listing_snapshot_key = None
        self._restore_pending = False
        self._prepared_listing = None
        self._result_listing_paths = ()
        self._listing_failure_key=None
        self._directory_request = None
        self._directory_wait = None
        self._directory_waiters = {}
        self._directory_disposed = False
        self._listing_revision = 0
        self._search_reveal_path = None
        self.quick_filter_var = tk.StringVar()
        self._drag_press_item = None
        self._drag_press_xy = None
        self._dragging = False
        self._refresh_after_drag = False
        self._column_resize_job = None
        self._inline_editor = None
        self._inline_item = None
        self._inline_placeholder = False
        self.heading_labels = {"name": tr("Name"), "ext": tr("Ext"), "size": tr("Size"),
                               "modified": tr("Date Modified")}
        self._ui_latency = getattr(self.winfo_toplevel(), '_ui_latency', None)
        self.icons = ShellIconProvider(latency=self._ui_latency, owner=self)
        # Treeview stores Tcl image names, not Python references. Pin displayed
        # images independently of the bounded provider cache (and zoom changes).
        self._row_icons = {}
        self._vcs_statuses: dict[str, str] = {}
        self._vcs_path: Path | None = None
        self._vcs_requested_at = 0.0
        self._vcs_generation = 0
        self._vcs_loading = False
        self._vcs_inflight = None
        self._vcs_results = queue.Queue()
        self._vcs_poll_job=None
        self._vcs_retry_at = None
        self._vcs_retry_used = False
        self.bind('<Destroy>',self._dispose_file_pane,add='+')

        # Keep the command target visible even when the panel has no selected row.
        self.active_indicator = tk.Frame(self, height=3, background="#9aa7b3",
                                         highlightthickness=0)
        self.active_indicator.pack(fill="x", side="top")

        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(0, 3))
        self.drive = ttk.Combobox(bar, state="readonly", width=8, values=[str(p) for p in roots()])
        self.drive.pack(side="left")
        self.drive.bind("<<ComboboxSelected>>",
                        lambda _e: self.navigate_external(Path(self.drive.get())))
        self.up_button = ttk.Button(bar, text="↑", width=2, command=self.up)
        self.up_button.pack(side="left", padx=2)
        self._home_match = None
        self._home_images = {}
        self._automatic_home_prefixes = getattr(self.winfo_toplevel(), "home_prefixes", None)
        if self._automatic_home_prefixes is None:
            self._automatic_home_prefixes = discover_home_prefixes()
        self.home_button = ttk.Button(bar, width=2, command=self.go_home_prefix)
        self.home_button.pack(side="left")
        self.home_button.bind("<Button-3>", self.show_home_prefixes)
        self.home_button.bind("<Shift-F10>", self.show_home_prefixes)
        self.home_button._pfc_tooltip = ToolTip(self.home_button, self._home_tooltip, delay=700)
        self.path_var = tk.StringVar()
        self.view_mode_button = ttk.Button(bar, width=0, command=self.show_view_modes)
        self.view_mode_button.pack(side="right", padx=(4, 0))
        self.view_mode_button.bind('<Button-3>',lambda e:self.show_view_modes())
        self.view_mode_button.bind('<Shift-F10>',lambda e:self.show_view_modes())
        self.view_mode_button.bind('<KeyPress-Menu>',lambda e:self.show_view_modes())
        self.path_bar = PathBar(bar, self.path_var, self._breadcrumb_parts,
                                self._navigate_crumb, self._submit_path, self.focus_file_list)
        self.path_bar.pack(side="left", fill="x", expand=True, padx=(4, 0))
        self.path_entry = self.path_bar.entry
        self.path_entry.bind("<FocusIn>", lambda _e: self.on_activate(self), add="+")
        bar.bind("<Configure>", lambda _e: self._update_view_mode_button())
        ToolTip(self.view_mode_button, lambda: tr({"list": "List", "folder": "Folder tree",
                "file": "File tree"}[self.view_mode]), delay=700)
        self._update_view_mode_button()

        frame = ttk.Frame(self)
        frame.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(frame, columns=self.columns, show="tree headings", selectmode="extended", style="Inactive.Treeview")
        self.tree.heading("#0", text=tr("Name") + " ▲", command=lambda: self.change_sort("name"))
        self.tree.column("#0", width=self.base_widths["name"], minwidth=120, stretch=True)
        for col in self.columns:
            marker = ""
            self.tree.heading(col, text=self.heading_labels[col] + marker, command=lambda c=col: self.change_sort(c))
            self.tree.column(col, width=self.base_widths[col], stretch=False, anchor="e" if col in ("size", "modified") else "w")
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        horizontal = ttk.Scrollbar(frame, orient="horizontal", command=self.tree.xview)
        def scrolled(bar, *args):
            changed = tuple(bar.get()) != tuple(float(value) for value in args)
            bar.set(*args)
            if changed and hasattr(self, "name_marquee"):
                self.name_marquee.request()
                self.size_units.request()
        self.tree.configure(yscrollcommand=lambda *args: scrolled(scroll, *args),
                            xscrollcommand=lambda *args: scrolled(horizontal, *args))
        self.tree.bind("<Configure>", lambda _event: self._schedule_column_autosize())
        horizontal.pack(side="bottom", fill="x")
        self.tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.tree.bind("<Double-1>", self.open_selected)
        self.tree.bind("<Return>", self.open_selected)
        self.tree.bind("<FocusIn>", lambda _e: self.on_activate(self))
        self.tree.bind("<ButtonPress-1>", self._drag_press, add="+")
        self.tree.bind("<B1-Motion>", self._drag_motion, add="+")
        self.tree.bind("<ButtonRelease-1>", self._drag_release, add="+")
        self.tree.bind('<ButtonPress-1>', self._auto_font_column_press, add='+')
        self.tree.bind('<ButtonRelease-1>', self._auto_font_column_release, add='+')
        self.tree.bind("<ButtonRelease-3>", self._context_click)
        self.tree.bind("<Shift-F10>", self._context_keyboard)
        self.tree.bind("<KeyPress-Menu>", self._context_keyboard)
        self.tree.bind("<Prior>", lambda _event: self.page_selection(-1))
        self.tree.bind("<Next>", lambda _event: self.page_selection(1))
        self.tree.bind("<<TreeviewOpen>>", self._tree_open)
        self._name_tooltip = TreeItemToolTip(self.tree, self._tooltip_name, delay=3000)
        self.name_marquee = NameMarquee(self)
        self.size_units = SizeUnitCells(self, middle_ellipsize)
        self.tree.tag_configure("PFC_DROP_TARGET", background="#8ec8f0", foreground="#102b3c")
        self.footer = ttk.Frame(self)
        self.footer.pack(side="bottom", fill="x", pady=(3, 1), before=frame)
        self.summary_bar = ttk.Frame(self.footer)
        self.panel_badge = tk.Label(self.summary_bar, padx=3, pady=1, borderwidth=0, width=4)
        self.panel_badge.pack(side="left", padx=(1, 5))
        self.panel_badge.bind("<Button-1>", lambda _: self.focus_file_list())
        self.status = ttk.Label(self.summary_bar, anchor="w")
        self.status.pack(side="left", fill="x", expand=True)
        ToolTip(self.status, lambda: self.status.cget("text"), delay=500)
        self.quick_filter_bar = ttk.Frame(self.footer)
        self.filter_label = ttk.Label(self.quick_filter_bar, text=tr("Filter:"))
        self.filter_label.pack(side="left")
        self.filter_label.bind("<Button-1>", lambda _: self.toggle_quick_filter())
        self.quick_filter_entry = ttk.Entry(self.quick_filter_bar, width=5, textvariable=self.quick_filter_var)
        self.clear_filter_button = ttk.Button(self.quick_filter_bar, text="×", width=2,
                                              command=self.clear_quick_filter, state="disabled")
        self.clear_filter_button.pack(side="right")
        self.quick_filter_entry.pack(side="left", fill="x", expand=True, padx=(4, 3))
        ToolTip(self.quick_filter_entry, lambda: tr("Ctrl+Y: filter   ↓: file list   Esc: clear"), delay=650)
        self.quick_filter_entry.bind("<FocusIn>", lambda _: self.on_activate(self), add="+")
        self.quick_filter_entry.bind("<Escape>", lambda _event: self.clear_quick_filter())
        for sequence in ("<Return>", "<Down>"):
            self.quick_filter_entry.bind(sequence, self._leave_filter)
        self._filter_anchor = None
        self.quick_filter_var.trace_add("write", self._quick_filter_changed)
        self.summary_bar.pack(fill="x")
        self.quick_filter_bar.pack(fill="x")
        self._footer_inline = False
        self.footer.bind("<Configure>", self._layout_footer)
        self.status.bind("<Configure>", self._layout_footer)
        install_button_tooltips(self)
        self._vcs_poll_job=self.after(150, self._poll_vcs_results)
        try:
            self.shell_drop_target = ShellFileDropTarget(
                self.tree, self._shell_files_dropped, self._shell_virtual_files_dropped)
        except OSError:
            self.shell_drop_target = None

    def apply_language(self) -> None:
        self.heading_labels = {"name": tr("Name"), "ext": tr("Ext"), "size": tr("Size"),
                               "modified": tr("Date Modified")}
        for column in self.all_sort_columns:
            marker = (" ▼" if self.reverse else " ▲") if column == self.sort_column else ""
            self.tree.heading("#0" if column == "name" else column,
                              text=self.heading_labels[column] + marker)
        self.filter_label.configure(text=tr("Filter:"))
        self._update_view_mode_button()
        self.path_bar.redraw()
        self.refresh()

    def _layout_footer(self, _event=None):
        # Reserve a useful input width; never squeeze a warning behind the filter.
        minimum = tkfont.nametofont("TkDefaultFont").measure("000")
        if self.footer.winfo_width() < (self.filter_label.winfo_reqwidth()
                + self.clear_filter_button.winfo_reqwidth() + minimum * 2 + 12):
            self.filter_label.pack_forget()
        elif not self.filter_label.winfo_manager():
            self.filter_label.pack(side="left", before=self.quick_filter_entry)
        inline = self.footer.winfo_width() >= (
            self.summary_bar.winfo_reqwidth() + self.quick_filter_bar.winfo_reqwidth() + minimum + 10)
        if inline != self._footer_inline:
            self._footer_inline = inline
            self.summary_bar.pack_configure(side="left" if inline else "top", padx=(0, 8 if inline else 0))
            self.quick_filter_bar.pack_configure(side="left" if inline else "top", expand=inline)

    def _update_view_mode_button(self) -> None:
        labels = {"list": "List", "folder": "Folder tree", "file": "File tree"}
        icons = {"list": "≡", "folder": "▸", "file": "☷"}
        compact = self.winfo_width() < tkfont.nametofont("TkDefaultFont").measure("M" * 55)
        em = tkfont.nametofont("TkDefaultFont").measure("M")
        self.drive.configure(width=3 if compact else 8)
        if self.winfo_width() < em * 30:
            self.drive.pack_forget()
        elif not self.drive.winfo_manager():
            self.drive.pack(side="left", before=self.up_button)
        # The icon represents hidden path text and must stay visible.
        if not self.home_button.winfo_manager():
            self.home_button.pack(side="left", after=self.up_button)
        tiny = self.winfo_width() < em * 11
        if tiny:
            self.path_bar.edit_button.grid_remove()
        else:
            self.path_bar.edit_button.grid()
        self.view_mode_button.configure(text=(icons[self.view_mode] if compact else tr(labels[self.view_mode]))
                                        + ("" if tiny else " ▾"))

    def show_view_modes(self) -> str:
        self.on_activate(self)
        if getattr(self, "_view_mode_menu", None) is not None:
            self._view_mode_menu.destroy()
        menu = tk.Menu(self, tearoff=False, font="TkMenuFont")
        self._view_mode_menu = menu
        palette = getattr(self.winfo_toplevel(), "palette", {})
        if palette:
            menu.configure(background=palette["menu"], foreground=palette["menu_text"],
                           activebackground=palette["menu_active"], activeforeground=palette["menu_active_text"])
        self._view_mode_selection = selected = tk.StringVar(value=self.view_mode)
        for mode, label in (("list", "List"), ("folder", "Folder tree"), ("file", "File tree")):
            add_scaled_radiobutton(menu, tr(label), mode, selected,
                                   command=lambda m=mode: self.set_view_mode(m))
        try:
            menu.tk_popup(self.view_mode_button.winfo_rootx(),
                          self.view_mode_button.winfo_rooty() + self.view_mode_button.winfo_height())
        finally:
            menu.grab_release()
        return 'break'

    def set_view_mode(self, mode: str) -> None:
        if mode not in ("list", "folder", "file") or mode == self.view_mode:
            return
        selected = self.selected_paths()
        self.view_mode = mode
        self._search_reveal_path = None
        self._update_view_mode_button()
        self.refresh()
        retained = []
        def collect(parent=""):
            for iid in self.tree.get_children(parent):
                tags = self.tree.item(iid, "tags")
                if tags and Path(tags[0]) in selected:
                    retained.append(iid)
                collect(iid)
        collect()
        if retained:
            self.tree.selection_set(retained)
            self.tree.focus(retained[0])
            self.tree.see(retained[0])
        self.focus_file_list()
        self.on_change()

    def cycle_view_mode(self) -> None:
        order = ("list", "folder", "file")
        self.set_view_mode(order[(order.index(self.view_mode) + 1) % len(order)])

    def _breadcrumb_parts(self):
        session = self.archive_session
        in_archive = session is not None and session.contains(self.path)
        if in_archive:
            parts = path_ancestors(session.archive_path.parent)
            parts.append((session.archive_path.name, session.root))
            relative = session.relative_path(self.path)
            target = session.root
            for name in relative.parts:
                target = target / name
                parts.append((name, target))
        else:
            parts = path_ancestors(self.path)
        owner = self.winfo_toplevel()
        prefix_location = session.archive_path.parent if in_archive else self.path
        self._home_match = match_home_prefix(prefix_location, self._automatic_home_prefixes,
                                             getattr(owner, "custom_home_prefixes", []))
        icon = self._home_match[1] if self._home_match else "root"
        size = prefix_icon_size(self)
        key = (icon, size)
        if key not in self._home_images:
            self._home_images[key] = prefix_icon(self, icon, size)
        self.home_button.configure(image=self._home_images[key])
        ink = getattr(owner, "palette", {}).get("text", "#34465a")
        parent_key = ("parent", size, ink)
        if parent_key not in self._home_images:
            self._home_images[parent_key] = prefix_icon(self, "parent", size, ink)
        self.up_button.configure(image=self._home_images[parent_key])
        if self._home_match:
            prefix = self._home_match[0]
            for index, (_label, target) in enumerate(parts):
                if target == prefix:
                    return parts[index+1:] or [(tr(PREFIX_ICONS[icon]), prefix)]
        return parts

    def _home_tooltip(self):
        prefix, icon = self._home_match or (self._home_root(), "root")
        label = tr(PREFIX_ICONS[icon]) if icon != "root" else tr("Root folder")
        return f"{label}\n{prefix}\n{tr('Right-click to configure folder prefixes.')}"

    def _home_root(self):
        # ZIPs retain the root of their real location, never the temp drive.
        session = self.archive_session
        location = session.archive_path if session is not None and session.contains(self.path) else self.path
        return Path(location.anchor)

    def go_home_prefix(self):
        self.on_activate(self)
        self.navigate_external(self._home_match[0] if self._home_match else self._home_root())
        self.focus_file_list()

    def show_home_prefixes(self, event=None):
        self.on_activate(self)
        owner = self.winfo_toplevel()
        if getattr(self, "_home_menu", None) is not None:
            self._home_menu.destroy()
        menu = self._home_menu = tk.Menu(self, tearoff=False, font="TkMenuFont")
        palette = getattr(owner, "palette", {})
        if palette:
            menu.configure(background=palette["menu"], foreground=palette["menu_text"],
                           activebackground=palette["menu_active"], activeforeground=palette["menu_active_text"])
        self._home_menu_images = {key: prefix_icon(self, key) for key in PREFIX_ICONS}
        for path, icon in self._automatic_home_prefixes:
            menu.add_command(label=f"{tr(PREFIX_ICONS[icon])} — {path}", image=self._home_menu_images[icon],
                             compound="left", command=lambda p=path: self._navigate_crumb(p))
        menu.add_separator()
        for index, item in enumerate(getattr(owner, "custom_home_prefixes", [])):
            path, icon = item["path"], item["icon"]
            menu.add_command(label=f"{index+1}. {tr(PREFIX_ICONS[icon])} — {path or tr('Not set')}",
                             image=self._home_menu_images[icon], compound="left",
                             command=(lambda p=path: self._navigate_crumb(Path(p))) if path else owner.edit_home_prefixes)
        if hasattr(owner, "edit_home_prefixes"):
            menu.add_separator()
            menu.add_command(label=tr("Custom folder prefixes") + "…", command=owner.edit_home_prefixes)
        try:
            menu.tk_popup(self.home_button.winfo_rootx(), self.home_button.winfo_rooty()+self.home_button.winfo_height())
        finally:
            menu.grab_release()
        return "break"

    def _navigate_crumb(self, target):
        self.on_activate(self)
        if self.archive_session is not None and self.archive_session.contains(target):
            self.navigate(target)
        else:
            self.navigate_external(target)
        self.focus_file_list()

    def _tree_values(self, path: Path, is_dir: bool, stat) -> tuple[str, str, str]:
        return ("" if is_dir else path.suffix[1:].upper(),
                "<DIR>" if is_dir else compact_file_size(stat.st_size),
                 self.format_modified(stat.st_mtime, path))

    def format_modified(self, timestamp, path):
        owner = self.winfo_toplevel()
        text = modified_text(timestamp, owner.date_order_var.get(), owner.time_style_var.get())
        self._date_values[str(path)] = timestamp
        return text

    def apply_column_settings(self):
        owner = self.winfo_toplevel()
        if self.mode != 'files' or self.view_mode == 'list':
            self.tree.configure(displaycolumns=tuple(c for c in self.columns if owner.column_visible_vars[c].get()))
        def update(parent=''):
            for iid in self.tree.get_children(parent):
                tags = self.tree.item(iid, 'tags')
                path = tags[0] if tags else ''
                if path in self._date_values:
                    self.tree.set(iid, 'modified', self.format_modified(self._date_values[path], path))
                update(iid)
        update()
        self._schedule_column_autosize()

    def _icon(self, path: Path, is_dir: bool):
        owner = self.winfo_toplevel()
        cloud = owner.cloud_status.get(path) if owner.onedrive_overlay_var.get() else None
        vcs = status_for(self._vcs_statuses, path) if owner.vcs_overlay_var.get() else None
        image = self.icons.get(path, is_dir, vcs, cloud)
        self._row_icons[str(path)] = image
        return image

    def _full_item_name(self, iid: str) -> str:
        tags = self.tree.item(iid, "tags")
        if not tags or tags[0] == "PFC_INLINE_PLACEHOLDER":
            return ""
        path = Path(tags[0])
        is_dir=self.tree.set(iid,'size')=='<DIR>'
        visible = path.name if is_dir or self.show_extensions else path.stem
        if self.view_mode == "list" or self.mode!='files':
            return f"[{visible}]" if is_dir else visible
        current = str(self.tree.item(iid, "text"))
        prefix = "└─ " if current.startswith("└─ ") else "├─ " if current.startswith("├─ ") else ""
        return prefix + visible

    def _tooltip_name(self, iid: str) -> str:
        tags = self.tree.item(iid, 'tags')
        owner = self.winfo_toplevel()
        cloud = owner.cloud_status.get(tags[0]) if tags and owner.onedrive_overlay_var.get() else None
        if cloud:
            return (self._full_item_name(iid) + '\nOneDrive: ' + tr(CLOUD_LABELS[cloud])
                    + '\n' + tr(CLOUD_DETAILS[cloud]))
        if self.name_marquee.item == iid:
            return ""
        full = self._full_item_name(iid)
        return full if full and self.name_marquee.clipped(iid) else ""

    def _request_vcs_statuses(self, *, retry=False) -> None:
        if not self.winfo_toplevel().vcs_overlay_var.get():
            return
        if self.archive_session is not None:
            self._vcs_path = None; self._vcs_statuses = {}
            return
        now, path = time.monotonic(), self.path
        if self._vcs_path != path:
            self._vcs_statuses = cached_folder_statuses(path) or {}
            self._vcs_retry_at = None
            self._vcs_retry_used = False
        if self._vcs_inflight is not None:
            return
        if not retry and self._vcs_path == path and now - self._vcs_requested_at < 10.0:
            return
        self._vcs_retry_at = None  # A newer query supersedes a delayed retry.
        self._vcs_path = path; self._vcs_requested_at = now
        self._vcs_generation += 1
        self._vcs_loading = True
        generation = self._vcs_generation
        self._vcs_inflight = generation
        results=self._vcs_results
        def load():
            issue=None
            started=time.monotonic()
            timeout=8 if retry else 4
            try:
                statuses = folder_statuses(path, timeout=timeout) if retry else folder_statuses(path)
            except Exception as exc:
                try:statuses = dict(cached_folder_statuses(path) or {})
                except OSError:statuses = {}
                statuses.update(getattr(exc,'statuses',{}))
                issue=dict(backend=getattr(exc,'backend','vcs'),reason=getattr(exc,'reason','query-failed'),
                           error=type(exc).__name__,returncode=getattr(exc,'returncode',None),
                           attempt=2 if retry else 1,command_timeout_seconds=timeout,
                           query_seconds=round(time.monotonic()-started,3))
            # Do not retain a FilePane/Tk root until a slow Git process exits.
            results.put((generation, path, statuses, issue))
        try:
            threading.Thread(target=load, name="PFC-VCS", daemon=True).start()
        except RuntimeError:
            self._vcs_inflight = None
            self._vcs_loading = False
            self._vcs_path = None

    def _poll_vcs_results(self) -> None:
        self._vcs_poll_job=None
        try:
            while True:
                generation, path, statuses, issue = self._vcs_results.get_nowait()
                if generation == self._vcs_inflight:
                    self._vcs_inflight = None
                    self._vcs_loading = False
                if (generation == self._vcs_generation and path == self.path and
                        self.archive_session is None and self.winfo_toplevel().vcs_overlay_var.get()):
                    if issue != getattr(self,'_vcs_last_issue',None):
                        self._vcs_last_issue=issue
                        log=getattr(self.winfo_toplevel(),'debug_log',None)
                        if issue and log:log.event('vcs.overlay.unavailable',severity='WARNING',**issue)
                    previous = self._vcs_statuses
                    if statuses != previous:
                        self._vcs_statuses = statuses
                        self._apply_vcs_icons(previous)
                    if (issue and issue.get('reason') in {'status-timeout','tracked-files-timeout'}
                            and not getattr(self,'_vcs_retry_used',False)):
                        # A cold Git/index read must not leave an idle pane
                        # permanently blank. One delayed worker retry only.
                        self._vcs_retry_used = True
                        self._vcs_retry_at = (path,time.monotonic()+1.0)
                else:
                    self._request_vcs_statuses()
        except queue.Empty:
            pass
        pending=getattr(self,'_vcs_retry_at',None)
        if pending is not None and self._vcs_inflight is None and time.monotonic()>=pending[1]:
            self._vcs_retry_at=None
            if pending[0]==self.path and self.archive_session is None and self.winfo_toplevel().vcs_overlay_var.get():
                self._request_vcs_statuses(retry=True)
        try:
            self._vcs_poll_job=self.after(150, self._poll_vcs_results)
        except tk.TclError:
            pass

    def _dispose_file_pane(self,event):
        if event.widget is not self:return
        self._directory_disposed = True
        if self._directory_request is not None:
            self._directory_request.cancel()
        for job, variable in tuple(self._directory_waiters.items()):
            job.cancel()
            variable.set(True)
        for name in ('_vcs_poll_job','_column_resize_job'):
            job=getattr(self,name,None)
            if job is not None:
                try:self.after_cancel(job)
                except tk.TclError:pass
                setattr(self,name,None)
        release_owned_variables(self,'quick_filter_var','path_var','_view_mode_selection')
        release_owned_images(self,'_row_icons','_home_images','_home_menu_images')
        icons=getattr(self,'icons',None)
        if icons is not None:release_owned_images(icons,'cache','blank')

    @latency_action('Apply Git/SVN icons')
    def _apply_vcs_icons(self, previous: dict[str, str] | None = None) -> None:
        previous = previous or {}
        def apply(parent=""):
            for iid in self.tree.get_children(parent):
                tags = self.tree.item(iid, "tags")
                if tags and tags[0] != "PFC_INLINE_PLACEHOLDER":
                    path = Path(tags[0])
                    if status_for(previous, path) != status_for(self._vcs_statuses, path):
                        try:
                            is_dir = latency_call(self._ui_latency, 'Read file metadata', path.is_dir, item=path)
                            self.tree.item(iid, image=self._icon(path, is_dir))
                        except OSError: pass
                apply(iid)
        apply()

    def _tree_label(self, path: Path, is_dir: bool, is_last: bool = False) -> str:
        visible = path.name if is_dir or self.show_extensions else path.stem
        return ("└─ " if is_last else "├─ ") + visible

    @latency_action('Expand folder tree')
    def _populate_tree_children(self, parent_iid: str, folder: Path) -> int:
        try:
            entries = self._read_directory(folder)
        except (OSError, DirectoryReadCancelled):
            return 0
        needle = self.quick_filter_var.get().strip().casefold()
        if needle:
            entries = [row for row in entries if needle in row.path.name.casefold()]
        if self.view_mode == "folder":
            entries = [row for row in entries if row.is_dir]
        entries=ordered_listing(entries,self.sort_column,self.reverse,self.mix_sorting)
        added = 0
        for index, row in enumerate(entries):
            path=row.path
            if row.metadata is None:continue
            try:
                stat, is_dir = row.metadata, row.is_dir
                iid = self.tree.insert(parent_iid, "end",
                                       text=self._tree_label(path, is_dir,
                                                            index == len(entries) - 1),
                                       image=self._icon(path, is_dir),
                                       values=self._tree_values(path, is_dir, stat),
                                       tags=(str(path),))
                if is_dir:
                    self.tree.insert(iid, "end", text="", tags=())
                added += 1
            except OSError:
                continue
        return added

    def _tree_open(self, _event=None) -> None:
        if self.view_mode == "list":
            return
        iid = self.tree.focus()
        if not iid:
            return
        tags = self.tree.item(iid, "tags")
        children = self.tree.get_children(iid)
        if not tags or not children:
            return
        if all(not self.tree.item(child, "tags") for child in children):
            self.tree.delete(*children)
            self._populate_tree_children(iid, Path(tags[0]))
            self._schedule_column_autosize()

    def _expanded_tree_paths(self) -> set[str]:
        expanded = set()
        def collect(parent=""):
            for iid in self.tree.get_children(parent):
                tags = self.tree.item(iid, "tags")
                if tags and self.tree.item(iid, "open"):
                    expanded.add(tags[0]); collect(iid)
        collect()
        return expanded

    def _restore_tree_expansion(self, parent_iid: str, expanded: set[str]) -> None:
        for iid in self.tree.get_children(parent_iid):
            tags = self.tree.item(iid, "tags")
            if not tags or tags[0] not in expanded:
                continue
            children = self.tree.get_children(iid)
            if children and all(not self.tree.item(child, "tags") for child in children):
                self.tree.delete(*children)
                self._populate_tree_children(iid, Path(tags[0]))
            self.tree.item(iid, open=True)
            self._restore_tree_expansion(iid, expanded)

    def _shell_files_dropped(self, paths, x_root: int, y_root: int, move: bool) -> None:
        self.on_drag("external_drop", self, {
            "paths": list(paths), "x_root": x_root, "y_root": y_root, "move": move,
        })

    def _shell_virtual_files_dropped(self, paths, failures, x_root: int, y_root: int) -> None:
        self.on_drag("virtual_drop", self, {
            "paths": list(paths), "failures": list(failures),
            "x_root": x_root, "y_root": y_root,
        })

    def _drag_press(self, event):
        if self.name_marquee.pointer_press(event):
            return 'break'
        self.name_marquee.stop()
        region = self.tree.identify_region(event.x, event.y)
        iid = self.tree.identify_row(event.y)
        if not iid and region not in {"heading", "separator"}:
            selected = self.tree.selection()
            if selected:
                self.tree.selection_remove(*selected)
            self.tree.focus(""); self.tree.focus_set(); self.on_activate(self)
            self._drag_press_item = None; self._drag_press_xy = None
            return "break"
        if region not in {"tree", "cell"}:
            self._drag_press_item = None; self._drag_press_xy = None; return None
        # FocusIn is not guaranteed to fire when Tk preserves focus during a
        # multi-selection click.  Activate explicitly before any hotkey can run.
        self.on_activate(self)
        self._drag_press_item = iid
        self._drag_press_xy = (event.x_root, event.y_root)
        self._dragging = False
        if self._drag_press_item in self.tree.selection():
            self.tree.focus(self._drag_press_item); self.tree.focus_set()
            return "break"  # Preserve an existing multi-selection while beginning a drag.
        return None

    def _drag_motion(self, event):
        self.name_marquee.stop()
        if not self._drag_press_item or self._drag_press_xy is None:
            return None
        if not self._dragging:
            if abs(event.x_root - self._drag_press_xy[0]) < 6 and abs(event.y_root - self._drag_press_xy[1]) < 6:
                return None
            if self._drag_press_item not in self.tree.selection():
                self.tree.selection_set(self._drag_press_item)
            self._dragging = True
            self.on_drag("start", self, event)
        else:
            self.on_drag("motion", self, event)
        return "break"

    def _drag_release(self, event):
        was_dragging = self._dragging
        self._drag_press_item = None; self._drag_press_xy = None; self._dragging = False
        try:
            if was_dragging:
                self.on_drag("drop", self, event)
        finally:
            if self._refresh_after_drag:
                self._refresh_after_drag = False
                self.after_idle(self.refresh)
            self.name_marquee.request()
        return "break" if was_dragging else None

    def _dispatch_context(self, path, x_root, y_root):
        self.name_marquee.suspended = True
        self.name_marquee.stop()
        preference = getattr(self.winfo_toplevel(), "right_click_menu_var", None)
        handler = self.on_context if preference is not None and preference.get() == "pfc" else self.on_native_context
        try:
            handler(self, path, x_root, y_root)
        finally:
            self.name_marquee.suspended = False
            self.name_marquee.request()

    def _context_click(self, event):
        self.name_marquee.stop()
        if self.tree.identify_region(event.x, event.y) == 'heading':
            self.on_activate(self)
            number = int(self.tree.identify_column(event.x)[1:])
            visible = self.tree.cget('displaycolumns')
            column = 'name' if number == 0 else visible[number-1]
            self.winfo_toplevel().show_column_menu(column, event)
            return 'break'
        iid = self.tree.identify_row(event.y)
        if not iid:
            if self.tree.identify_region(event.x,event.y)=='separator':return 'break'
            self.tree.focus_set();self.on_activate(self)
            self.winfo_toplevel().show_panel_context_menu(self,event.x_root,event.y_root)
            return 'break'
        if iid not in self.tree.selection():
            self.tree.selection_set(iid)
        self.tree.focus(iid); self.tree.focus_set(); self.on_activate(self)
        tags = self.tree.item(iid, "tags")
        if tags:
            self._dispatch_context(Path(tags[0]), event.x_root, event.y_root)
        return "break"

    def _context_keyboard(self, _event=None):
        iid = self.tree.focus() or (self.tree.selection()[0] if self.tree.selection() else "")
        if not iid:
            self.tree.focus_set();self.on_activate(self)
            self.winfo_toplevel().show_panel_context_menu(self,self.tree.winfo_rootx()+20,
                                                        self.tree.winfo_rooty()+35)
            return "break"
        if iid not in self.tree.selection():
            self.tree.selection_set(iid)
        self.tree.focus(iid); self.tree.focus_set(); self.on_activate(self)
        tags, box = self.tree.item(iid, "tags"), self.tree.bbox(iid)
        if tags:
            x = self.tree.winfo_rootx() + (box[0] + 20 if box else 20)
            y = self.tree.winfo_rooty() + (box[1] + box[3] if box else 20)
            self._dispatch_context(Path(tags[0]), x, y)
        return "break"

    def page_selection(self, direction: int) -> str:
        """Move a full visible page while keeping focus and selection together."""
        children = list(self.tree.get_children())
        if not children:
            return "break"
        current = self.tree.focus() or (self.tree.selection()[0] if self.tree.selection() else children[0])
        try:
            index = children.index(current)
        except ValueError:
            index = 0
        row_height = max(1, int(ttk.Style(self).lookup(self.tree.cget("style"), "rowheight") or 24))
        page = max(1, self.tree.winfo_height() // row_height - 1)
        target = children[max(0, min(len(children) - 1, index + direction * page))]
        self.tree.selection_set(target)
        self.tree.focus(target)
        self.tree.see(target)
        self.tree.focus_set()
        self.on_activate(self)
        return "break"

    def begin_inline_name(self, initial_name: str, commit,
                          path: Path | None = None, placeholder: bool = False) -> bool:
        self.cancel_inline_name()
        iid = ""
        if path is not None:
            normalized = os.path.normcase(str(path))
            for candidate in self.tree.get_children():
                tags = self.tree.item(candidate, "tags")
                if tags and os.path.normcase(tags[0]) == normalized:
                    iid = candidate
                    break
        if not iid and placeholder:
            iid = self.tree.insert("", "end", text=f"[{initial_name}]",
                                   image=self.icons.blank, values=("", "<DIR>", ""),
                                   tags=("PFC_INLINE_PLACEHOLDER",))
        if not iid:
            return False
        self.tree.see(iid); self.tree.update_idletasks()
        bounds = self.tree.bbox(iid, "#0")
        if not bounds:
            if placeholder: self.tree.delete(iid)
            return False
        x, y, width, height = bounds
        icon_gap = self.icons.size + self.icons.text_gap + 2
        editor = ttk.Entry(self.tree)
        editor.insert(0, initial_name)
        editor.place(x=x + icon_gap, y=y, width=max(80, width - icon_gap), height=height)
        self._inline_editor, self._inline_item = editor, iid
        self._inline_placeholder = placeholder
        editor.bind("<Return>", lambda _event: self._finish_inline_name(True, commit))
        editor.bind("<Escape>", lambda _event: self._finish_inline_name(False, commit))
        editor.bind("<FocusOut>", lambda _event: self.after_idle(
            lambda: self._finish_inline_name(True, commit)))
        editor.focus_force()
        if path is not None and path.is_file() and path.suffix:
            editor.selection_range(0, len(path.stem))
            editor.icursor(len(path.stem))
        else:
            editor.selection_range(0, "end")
        return True

    def _finish_inline_name(self, accepted: bool, commit) -> str:
        editor, iid = self._inline_editor, self._inline_item
        if editor is None:
            return "break"
        name = editor.get().strip()
        placeholder = self._inline_placeholder
        self._inline_editor = self._inline_item = None
        self._inline_placeholder = False
        try: editor.destroy()
        except tk.TclError: pass
        if not accepted:
            if placeholder and iid and self.tree.exists(iid): self.tree.delete(iid)
            self.focus_file_list()
            return "break"
        result = commit(name)
        if placeholder and iid and self.tree.exists(iid): self.tree.delete(iid)
        if isinstance(result, Path):
            self.refresh(); self.select_path(result)
        self.focus_file_list()
        return "break"

    def cancel_inline_name(self) -> None:
        if self._inline_editor is not None:
            self._finish_inline_name(False, lambda _name: None)

    def restore_listing(self):
        if self._restore_pending and not self._directory_disposed:
            self.navigate(self.path, bypass_lock=True)

    @latency_action('Open folder')
    def navigate(self, path: Path, bypass_lock: bool = False) -> bool:
        restoring = self._restore_pending and path == self.path
        self._restore_pending = False
        if self._directory_request is not None:
            self._directory_request.cancel()
        try:
            monitor = getattr(self, '_ui_latency', None)
            path, prepared, _ = self._directory_snapshot(path, self._search_reveal_path, resolve=True)
            if not bypass_lock and self.lock_mode == "locked" and path != self.path:
                self.on_locked_navigation(path)
                return False
            # Validate the listing before committing history, path or widgets.
            # Reuse this exact snapshot in refresh rather than scanning twice.
            previous = self.path
            focused = self.tree.focus()
            if not focused and self.tree.selection():
                focused = self.tree.selection()[0]
            if focused:
                tags = self.tree.item(focused, "tags")
                if tags:
                    selected = Path(tags[0])
                    if selected.parent == previous:
                        self.folder_selections[previous] = selected
            if path != self.path:
                self.history.append(self.path)
                self._reset_view_on_refresh = True
            self.path = path
            if getattr(self, '_search_reveal_path', None) is not None and self._search_reveal_path.parent != path:
                self._search_reveal_path = None
            self.mode = "files"
            self._prepared_listing=(self._listing_key(),prepared)
            if self.archive_session is not None and self.archive_session.contains(path):
                relative = self.archive_session.relative_path(path)
                self.display_title = (relative.name if relative.parts
                                      else self.archive_session.archive_path.name)
            else:
                self.display_title = path.name or str(path)
            latency_call(monitor, 'Update breadcrumb', self.path_bar.set_location, self.display_path())
            self.drive.set(path.anchor or os.sep)
            self.refresh()
            self.on_change()
            return True
        except DirectoryReadCancelled:
            return False
        except OSError as exc:
            self.path_var.set(str(self.path))
            if restoring:
                # Never substitute another transfer destination for an offline tab.
                self.path_bar.set_location(self.display_path())
                self._listing_failed(exc)
                self.status.configure(text=tr("Cannot open folder"))
                return False
            log=getattr(self.winfo_toplevel(),'debug_log',None)
            if log is not None:log.exception('navigation.failed',exc)
            latency_user_wait(monitor, messagebox.showerror, tr("Cannot open folder"), str(exc))
            return False

    def up(self) -> None:
        if self.archive_session is not None and self.path == self.archive_session.root:
            if self.on_exit_archive(self):
                return
        self.navigate(self.path.parent)

    def navigate_external(self, path: Path) -> bool:
        if self.lock_mode == "locked" and path != self.path:
            self.on_locked_navigation(path)
            return False
        if self.archive_session is not None:
            self.on_exit_archive(self)
            if self.archive_session is not None:
                return False
        return self.navigate(path)

    def display_path(self) -> str:
        if self.archive_session is not None and self.archive_session.contains(self.path):
            return self.archive_session.display_path(self.path)
        return str(self.path)

    def logical_path(self, path: Path) -> str:
        if self.archive_session is not None and self.archive_session.contains(path):
            return self.archive_session.display_path(path)
        return str(path.resolve())

    def persistent_path(self) -> Path:
        if self.archive_session is not None:
            return self.archive_session.archive_path.parent
        return self.path

    def navigate_from_entry(self, _event=None) -> str:
        self._submit_path()
        return "break"

    def _submit_path(self) -> bool:
        raw = self.path_var.get().strip().strip('"')
        if not raw:
            return False
        if self.archive_session is not None:
            archive_text = str(self.archive_session.archive_path)
            normalized = os.path.normcase(raw)
            if normalized == os.path.normcase(archive_text) or normalized.startswith(os.path.normcase(archive_text + os.sep)):
                relative = raw[len(archive_text):].lstrip("\\/")
                target = (self.archive_session.root / relative).resolve()
                if not self.archive_session.contains(target):
                    messagebox.showerror(tr("Cannot open folder"), raw)
                    return False
                return self.locate_from_path(target)
        target = Path(raw).expanduser()
        if not target.exists():
            messagebox.showerror(tr("Cannot open folder"), str(target))
            return False
        if self.lock_mode == "locked" and navigation_destination(target)[0] != self.path:
            self.on_locked_navigation(target)
            self.path_var.set(self.display_path())
            return True
        if self.archive_session is not None:
            self.on_exit_archive(self)
            if self.archive_session is not None:
                return False
        return self.locate_from_path(target)

    def locate_from_path(self, typed: Path) -> bool:
        """A path-bar file is a location request, never an open/run request."""
        folder, selected_file = navigation_destination(typed)
        if self.lock_mode == "locked" and folder != self.path:
            self.on_locked_navigation(typed)
            self.path_var.set(self.display_path())
            return True
        if selected_file is not None:
            # An explicit location takes precedence over a filter hiding it.
            self.quick_filter_var.set("")
            self.view_mode = "list"
            self._update_view_mode_button()
        if self.navigate(folder):
            if selected_file is not None:
                self.select_path(selected_file)
            self.focus_file_list()
            return True
        return False

    def change_sort(self, column: str) -> None:
        self.reverse = not self.reverse if self.sort_column == column else False
        self.sort_column = column
        for col in self.all_sort_columns:
            marker = (" ▲" if not self.reverse else " ▼") if col == self.sort_column else ""
            target = "#0" if col == "name" else col
            self.tree.heading(target, text=self.heading_labels[col] + marker)
        self.refresh(_reuse_listing=True)
        self.on_change()

    def _listing_key(self):
        return (self.mode,self.path,self.show_hidden,self.show_system,self._search_reveal_path,
                self._result_listing_paths if self.mode=='search_results' else ())

    def _read_directory(self, folder, reveal=None):
        return self._directory_snapshot(folder, reveal)[1]

    def _directory_snapshot(self, folder, reveal=None, *, resolve=False):
        reader = getattr(self.winfo_toplevel(), '_directory_reader', None)
        if reader is None:
            folder = folder.expanduser().resolve() if resolve else folder
            rows = directory_items(folder, self.show_hidden, self.show_system, reveal)
            return folder, rows, listing_signature(rows)
        job = reader.submit(('pane', id(self)), folder, self.show_hidden, self.show_system,
                            reveal, resolve=resolve, monitor=self._ui_latency)
        self._directory_request = job
        variable = tk.BooleanVar(self, value=False)
        self._directory_wait = variable
        self._directory_waiters[job] = variable
        token = [None]
        previous = self.status.cget('text')
        self.status.configure(text=tr('Reading folder…'))
        def poll():
            token[0] = None
            if job.done.is_set() or self._directory_disposed:
                variable.set(True)
            else:
                token[0] = self.after(20, poll)
        poll()
        try:
            if not variable.get():
                latency_responsive_wait(self._ui_latency, self.wait_variable, variable)
            if self._directory_disposed or job.cancelled.is_set():
                raise DirectoryReadCancelled()
            if (self.show_hidden, self.show_system) != job.arguments[1:3]:
                raise DirectoryReadCancelled()
            if job.error is not None:
                raise job.error
            return job.result
        finally:
            job.cancel()
            self._directory_waiters.pop(job, None)
            if token[0] is not None:
                try:self.after_cancel(token[0])
                except tk.TclError:pass
            if self._directory_request is job:
                self._directory_request = self._directory_wait = None
                if not self._directory_disposed:
                    self.status.configure(text=previous)
            # Break the self-referential poll closure on the Tk thread.
            # Otherwise a future metadata worker's GC can finalize this Var.
            variable = None
            poll = None

    def _listing_failed(self,exc):
        self.status.configure(text=tr('Cannot read folder; previous list retained'))
        key=(self.path,type(exc).__name__,getattr(exc,'errno',None),getattr(exc,'winerror',None))
        if key!=self._listing_failure_key:
            log=getattr(self.winfo_toplevel(),'debug_log',None)
            if log is not None:log.exception('directory.read.failed',exc,severity='WARNING')
        self._listing_failure_key=key

    @latency_action('Refresh file list')
    def refresh(self, *, _reuse_listing=False) -> None:
        if self._restore_pending or self._directory_request is not None:
            return
        if self._inline_editor is not None:
            return
        # Preserve Treeview IDs from mouse-down through drop. A filesystem
        # notification (including a Git working-tree change) can arrive before
        # the first motion, while _dragging is still False.
        if self._drag_press_item is not None:
            self._refresh_after_drag = True
            return
        self._refresh_after_drag = False
        monitor = getattr(self, '_ui_latency', None)
        key=self._listing_key()
        fresh=True
        try:
            if self._prepared_listing is not None and self._prepared_listing[0]==key:
                rows=self._prepared_listing[1]
            elif (_reuse_listing and self._listing_snapshot_key==key
                  and (self.view_mode=='list' or self.mode=='search_results')):
                rows=self._listing_rows;fresh=False
            elif self.mode=='search_results':rows=listing_items(self._result_listing_paths,latency=monitor)
            else:rows=self._read_directory(self.path,self._search_reveal_path)
        except OSError as exc:
            self._listing_failed(exc)
            latency_user_wait(monitor, messagebox.showerror, tr('Cannot read folder'),str(exc),
                              parent=self.winfo_toplevel())
            return
        except DirectoryReadCancelled:
            return
        finally:self._prepared_listing=None
        self._listing_rows=rows;self._listing_snapshot_key=key
        if fresh:self._listing_revision += 1
        if monitor is not None: monitor.rows(len(rows))
        if fresh:self._listing_failure_key=None
        self.name_marquee.stop()
        self.size_units.hide()
        reset_view = getattr(self, "_reset_view_on_refresh", False)
        self._reset_view_on_refresh = False
        if self.mode == "files" and self.view_mode != "list":
            self.tree.configure(show="tree", displaycolumns=())
        else:
            owner = self.winfo_toplevel()
            self.tree.configure(show="tree headings", displaycolumns=tuple(
                c for c in self.columns if owner.column_visible_vars[c].get()))
        selected = {self.tree.item(i, "tags")[0] for i in self.tree.selection() if self.tree.item(i, "tags")}
        focused_tags = self.tree.item(self.tree.focus(), "tags") if self.tree.focus() else ()
        focused_path = focused_tags[0] if focused_tags and not reset_view else None
        expanded = self._expanded_tree_paths() if self.view_mode != "list" else set()
        scroll_position = self.tree.yview()[0] if self.tree.get_children() else 0.0
        if reset_view:
            selected, expanded, scroll_position = set(), set(), 0.0
        if reset_view or (self._filter_anchor and self._filter_anchor[0] != key):
            self._filter_anchor = None
        if _reuse_listing and self._filter_anchor and not selected and not self.tree.get_children():
            focused_path = self._filter_anchor[1]
            selected = {focused_path}
        latency_call(monitor, 'Clear previous file rows', self.tree.delete, *self.tree.get_children())
        self._row_icons.clear()
        self._date_values.clear()
        try:
            latency_call(monitor, 'Prepare Git/SVN status', self._request_vcs_statuses)
            if self.mode == "files" and self.view_mode != "list":
                self._signature = listing_signature(rows)
                root_stat = latency_call(monitor, 'Read file metadata', self.path.stat, item=self.path, is_dir=True)
                root_label = self.path.name or str(self.path)
                root_iid = self.tree.insert("", "end", text=root_label,
                                            image=self._icon(self.path, True),
                                            values=self._tree_values(self.path, True, root_stat),
                                            tags=(str(self.path),), open=True)
                count = self._populate_tree_children(root_iid, self.path)
                if self._directory_disposed:
                    return
                self._restore_tree_expansion(root_iid, expanded)
                mode_label = tr("Folder Tree") if self.view_mode == "folder" else tr("File Tree")
                self.status.configure(text=tr("{mode} — {count} items", mode=mode_label,
                                              count=count))
                selected_iids = []
                def restore_selection(parent=""):
                    for iid in self.tree.get_children(parent):
                        tags = self.tree.item(iid, "tags")
                        if tags and tags[0] in selected:
                            selected_iids.append(iid)
                        restore_selection(iid)
                restore_selection()
                target_iids = selected_iids or [root_iid]
                self.tree.selection_set(target_iids); self.tree.focus(target_iids[0])
                for target in target_iids:
                    if self.tree.item(target, "tags")[0] == focused_path:
                        self.tree.focus(target)
                        break
                self.tree.yview_moveto(scroll_position)
                self._schedule_column_autosize()
                return
            reveal = getattr(self, '_search_reveal_path', None)
            entries = rows
            self._signature = listing_signature(rows)
            needle = self.quick_filter_var.get().strip().casefold()
            if needle:
                entries = [row for row in entries if row.path == reveal or needle in row.path.name.casefold()]
            entries=latency_call(monitor, 'Sort file rows', ordered_listing, entries,
                                 self.sort_column,self.reverse,self.mix_sorting)
            total = latency_call(monitor, 'Build file rows', self._build_file_rows, entries, selected, focused_path)
            shown = len(self.tree.get_children())
            summary = tr("{count} items   {size}", count=shown, size=format_size(total))
            if needle:
                summary = f"{shown} / {len(rows)}   {format_size(total)}" if shown else tr("No matches")
            self.status.configure(text=summary)
            unavailable=sum(row.metadata is None for row in entries)
            if unavailable:self.status.configure(text=self.status.cget('text')+tr(' · {count} unavailable',count=unavailable))
            if self._listing_failure_key is not None:
                self.status.configure(text=self.status.cget('text')+' · '+tr('Cannot read folder; previous list retained'))
            current = self.tree.selection()
            children = self.tree.get_children()
            if not current and children:
                self.tree.selection_set(children[0])
                self.tree.focus(children[0])
                self.tree.see(children[0])
                self.tree.yview_moveto(0)
            elif children:
                if not self.tree.focus() and current:
                    self.tree.focus(current[0])
                self.tree.yview_moveto(scroll_position)
            self._schedule_column_autosize()
        except OSError as exc:
            latency_user_wait(monitor, messagebox.showerror, tr("Cannot read folder"), str(exc))

    def _build_file_rows(self, entries, selected, focused_path):
        total = 0
        for row in entries:
            p = row.path
            if row.metadata is None:
                continue
            try:
                stat, is_dir = row.metadata, row.is_dir
                total += 0 if is_dir else stat.st_size
                visible_name = p.name if is_dir or self.show_extensions else p.stem
                name = f"[{visible_name}]" if is_dir else visible_name
                values = ("" if is_dir else p.suffix[1:].upper(),
                          "<DIR>" if is_dir else compact_file_size(stat.st_size),
                          self.format_modified(stat.st_mtime, p))
                iid = self.tree.insert("", "end", text=name, image=self._icon(p, is_dir), values=values, tags=(str(p),))
                if str(p) in selected:
                    self.tree.selection_add(iid)
                    if str(p) == focused_path:
                        self.tree.focus(iid)
            except OSError:
                continue
        return total

    def _schedule_column_autosize(self) -> None:
        if self._column_resize_job is not None:
            try:
                self.after_cancel(self._column_resize_job)
            except tk.TclError:
                pass
        self._column_resize_job = self.after_idle(self._autosize_columns)

    @latency_action('Measure file columns')
    def _autosize_columns(self) -> None:
        """Fit detail fields to visible data and give all remaining width to Name."""
        self._column_resize_job = None
        if not self.tree.winfo_exists():
            return
        font = tkfont.nametofont("TkDefaultFont")
        padding = max(18, font.measure("MM"))
        self.size_units.sync_font()
        ext_width = extension_column_width(font.measure)
        children = self.tree.get_children()
        rows = None
        fixed_total = 0
        available = max(1, self.tree.winfo_width() - 4)
        name_minimum = max(120, min(round(available * .45), font.measure('M' * 18)))
        if available < font.measure("M" * 10):
            # One useful filename beats a single character plus extension.
            # Detail columns remain reachable via horizontal scrolling.
            name_minimum = max(name_minimum, available)
        # A Treeview requests its column sum from the parent Panedwindow.
        # Rounding the 45% minimum on each Configure can move the sash back
        # and forth by one pixel forever. Keep the prior minimum within 1px.
        previous_minimum = self.tree.column("#0", "minwidth")
        if abs(previous_minimum - name_minimum) <= 1:
            name_minimum = previous_minimum
        for value_index, column in enumerate(self.columns):
            if column not in self.tree.cget('displaycolumns'):
                continue
            if column == "ext":
                self.tree.column(column, width=ext_width, minwidth=ext_width, stretch=False)
                fixed_total += ext_width
                continue
            cell_padding = max(8, font.measure(" ") * 2) if column == "size" else padding
            measure = self.size_units.measure if column == "size" else font.measure
            if column == "modified":
                marker = (" ▼" if self.reverse else " ▲") if self.sort_column == column else ""
                room = available - name_minimum - fixed_total
                heading = self.heading_labels[column] + marker
                narrow = font.measure(heading) + padding > room
                if narrow:
                    heading = tr("Date") + marker
                self.tree.heading(column, text=heading, anchor="w" if narrow else "center")
            heading_width = font.measure(str(self.tree.heading(column, "text"))) + cell_padding
            measured = heading_width
            if rows is None:
                # One immutable Tk snapshot per sizing pass, shared by details.
                # No persistent cache: edits, font/theme changes and refreshes
                # must always see the current rows and current measurement font.
                rows = [self.tree.item(iid, "values") for iid in children]
            widths = {}
            for values in rows:
                if value_index < len(values):
                    text = str(values[value_index])
                    if text not in widths:
                        widths[text] = measure(text) + cell_padding
                    measured = max(measured, widths[text])
            minimum, maximum = (heading_width, measured)
            maximum = max(maximum, heading_width)
            width = max(minimum, min(measured, maximum))
            self.tree.column(column, width=width, minwidth=minimum, stretch=False)
            fixed_total += width
        # Detail fields keep their readable sizes, but must not crush Name to
        # one icon and a character. Overflow belongs in the horizontal scrollbar.
        self.tree.column("#0", width=max(name_minimum, available - fixed_total), minwidth=name_minimum,
                         stretch=True)
        # Names are already set at insertion/refresh; scrolling uses a clipped
        # canvas, not destructive label shortening. Do not rewrite every row on
        # each geometry change (or erase relative-path search labels).
        self.name_marquee.request()
        self.size_units.request()
        owner = self.winfo_toplevel()
        if hasattr(owner, '_schedule_auto_font_size') and owner._last_auto_window_size is None:
            owner._schedule_auto_font_size()

    def _auto_font_column_press(self, event):
        self._auto_column_widths = (tuple(self.tree.column(c, 'width') for c in
            ('#0', *self.columns)) if self.tree.identify_region(event.x, event.y) == 'separator' else None)

    def _auto_font_column_release(self, _event):
        before = getattr(self, '_auto_column_widths', None)
        self._auto_column_widths = None
        if before is not None and before != tuple(self.tree.column(c, 'width') for c in ('#0', *self.columns)):
            owner = self.winfo_toplevel()
            owner._last_auto_window_size = None
            owner._schedule_auto_font_size()

    @staticmethod
    def signature_for(entries) -> tuple:
        signature = []
        for path in entries:
            try:
                stat = path.stat()
                signature.append((path.name, stat.st_size, stat.st_mtime_ns, stat.st_mode))
            except OSError:
                signature.append((path.name, None, None, None))
        return tuple(sorted(signature))

    @latency_action('Check folder for changes')
    def refresh_if_changed(self) -> bool:
        if self.mode != "files" or self._inline_editor is not None or self._directory_request is not None:
            return False
        monitor = getattr(self, '_ui_latency', None)
        latency_call(monitor, 'Prepare Git/SVN status', self._request_vcs_statuses)
        try:
            rows=self._read_directory(self.path,self._search_reveal_path)
            signature = latency_call(monitor, 'Compare file-list snapshot', listing_signature, rows)
        except OSError as exc:
            self._listing_failed(exc)
            return False
        except DirectoryReadCancelled:
            return False
        if signature == self._signature and self._listing_failure_key is None:
            return False
        self._prepared_listing=(self._listing_key(),rows)
        self.refresh()
        return True

    def selected_paths(self) -> list[Path]:
        result = []
        for iid in self.tree.selection():
            tags = self.tree.item(iid, "tags")
            if tags:
                result.append(Path(tags[0]))
        return result

    def select_path(self, path: Path) -> bool:
        for iid in self.tree.get_children():
            tags = self.tree.item(iid, "tags")
            if tags and Path(tags[0]) == path:
                self.tree.selection_set(iid); self.tree.focus(iid); self.tree.see(iid)
                return True
        return False

    def focus_file_list(self) -> None:
        children = self.tree.get_children()
        selected = self.tree.selection()
        target = selected[0] if selected else (children[0] if children else None)
        if target is not None:
            if not selected:
                self.tree.selection_set(target)
            self.tree.focus(target)
            self.tree.see(target)
            if target == children[0]:
                # see() before first layout can otherwise leave row zero
                # just above the viewport when the widget acquires height.
                self.tree.yview_moveto(0)
        self.tree.focus_set()

    def _quick_filter_changed(self, *_args) -> None:
        self.clear_filter_button.configure(state="normal" if self.quick_filter_var.get() else "disabled")
        if self._listing_snapshot_key is None and self.mode == "files":
            return  # Saved filter is set before the first navigation.
        if self.mode in ("files","search_results"):
            current = self.tree.focus()
            if current and current in self.tree.selection() and self.tree.item(current, "tags"):
                self._filter_anchor = self._listing_snapshot_key, self.tree.item(current, "tags")[0]
            self.refresh(_reuse_listing=True)
            if not self.quick_filter_var.get():
                self._filter_anchor = None
            self.on_change()

    def set_quick_filter(self, value: str) -> None:
        self.quick_filter_var.set(value)

    def toggle_quick_filter(self) -> str:
        if self.mode not in ("files", "search_results"):
            self.mode = "files"; self.path_bar.set_location(self.display_path()); self.refresh()
        self.quick_filter_entry.focus_set()
        self.quick_filter_entry.selection_range(0, "end")
        return "break"

    def clear_quick_filter(self) -> str:
        if self.quick_filter_var.get():
            self.quick_filter_var.set("")
        return self._leave_filter()

    def _leave_filter(self, _event=None) -> str:
        self.focus_file_list()
        return "break"

    def open_selected(self, _event=None) -> None:
        items = self.selected_paths()
        if not items:
            return
        item = items[0]
        # Use this already-enumerated row, not synchronous provider metadata on
        # double-click (online-only files can block even an extra stat call).
        iid=self.tree.selection()[0]
        if self.tree.set(iid,'size')=='<DIR>':
            if self.view_mode == "list":
                self.navigate(item)
            else:
                iid = self.tree.focus() or self.tree.selection()[0]
                opening = not bool(self.tree.item(iid, "open"))
                self.tree.item(iid, open=opening)
                if opening:
                    self._tree_open()
        elif self.on_open_file(self, item):
            return
        else:
            opener=getattr(self._root(),'open_associated_file',None)
            if opener and os.name=='nt':opener(item);return
            try:
                os.startfile(item) if os.name == "nt" else subprocess.Popen(["xdg-open", str(item)])
            except OSError as exc:
                messagebox.showerror(tr("Cannot open file"), str(exc))

    def show_preview(self, item: Path) -> None:
        self.mode = "preview"
        self.display_title = item.name
        self.tree.delete(*self.tree.get_children())
        self._row_icons.clear()
        self.path_bar.set_location(f"[Preview] {item}")
        try:
            stat = item.stat()
            details = [
                f"Name: {item.name}",
                f"Path: {item}",
                f"Size: {format_size(stat.st_size)}",
                f"Modified: {datetime.fromtimestamp(stat.st_mtime):%Y-%m-%d %H:%M:%S}",
                "",
            ]
            if item.is_dir():
                details.append("Folder preview: press Right to enter it.")
            elif item.suffix.lower() in {".txt", ".md", ".csv", ".json", ".xml", ".log", ".py", ".ini", ".yaml", ".yml"}:
                with item.open("r", encoding="utf-8", errors="replace") as stream:
                    details.extend(line.rstrip("\r\n") for _, line in zip(range(300), stream))
            else:
                details.append("Binary file: metadata preview only.")
            for line in details:
                self.tree.insert("", "end", text=line, values=("", "", ""))
            self.status.configure(text=f"Previewing {item.name}")
            self.on_change()
        except OSError as exc:
            messagebox.showerror(tr("Preview failed"), str(exc))

    def search(self, query: str) -> None:
        self.mode = "search"
        self.display_title = f"Search: {query}"
        self.tree.delete(*self.tree.get_children())
        self._row_icons.clear()
        self._date_values.clear()
        self.path_bar.set_location(f"[Search] {query} in {self.path}")
        query = query.casefold()
        count = 0
        try:
            for item in self.path.rglob("*"):
                if query not in item.name.casefold():
                    continue
                try:
                    stat = item.stat()
                    is_dir = item.is_dir()
                    relative = item.relative_to(self.path)
                    display = str(relative if is_dir or self.show_extensions else relative.with_name(item.stem))
                    self.tree.insert("", "end", text=display, image=self._icon(item, is_dir), values=(
                        "" if is_dir else item.suffix[1:].upper(),
                        "<DIR>" if is_dir else compact_file_size(stat.st_size),
                        self.format_modified(stat.st_mtime, item)),
                        tags=(str(item),))
                    count += 1
                    if count >= 2000:
                        break
                except OSError:
                    continue
            self.status.configure(text=f"{count} match(es)" + (" (limited to 2000)" if count == 2000 else ""))
            self.on_change()
        except OSError as exc:
            messagebox.showerror(tr("Search failed"), str(exc))

    def show_file_listing(self, paths, title: str) -> None:
        """Show arbitrary search results as an actionable temporary panel tab."""
        self.mode = "search_results"
        self._result_listing_paths=tuple(dict.fromkeys(Path(path) for path in paths))
        self.display_title = title
        self.path_bar.set_location(f"[{title}]")
        self._reset_view_on_refresh=True
        self.refresh();self.on_change();self.focus_file_list()

    def toggle_hidden(self) -> None:
        self.show_hidden = not self.show_hidden
        self.refresh()
        self.on_change()

    def toggle_system(self) -> None:
        self.show_system = not self.show_system
        self.refresh()
        self.on_change()

    def set_active_appearance(self, active: bool, palette=None) -> None:
        self.tree.configure(style="Active.Treeview" if active else "Inactive.Treeview")
        colors = palette or {}
        owner = self.winfo_toplevel()
        if hasattr(owner, "panel_tabs") and owner.panel_tabs:
            number = owner._tabs_for(self).panel_number
            self.panel_badge.configure(text=("▶ " if active else "") + f"P{number}",
                                       background=colors.get("selection" if active else "inactive_selection", "#075fba"),
                                       foreground="#ffffff" if active else colors.get("text", "#ffffff"))
        self.active_indicator.configure(
            background=colors.get("selection", "#0078d4") if active
            else colors.get("border", "#9aa7b3"))
        self.name_marquee.request()
        self.size_units.request()

    def redraw_row_icons(self, parent="") -> None:
        for iid in self.tree.get_children(parent):
            tags = self.tree.item(iid, "tags")
            if tags and tags[0] != "PFC_INLINE_PLACEHOLDER":
                self.tree.item(iid, image=self._icon(Path(tags[0]), self.tree.set(iid, "size") == "<DIR>"))
            self.redraw_row_icons(iid)

    def apply_scale(self, scale: float) -> None:
        self.active_indicator.configure(height=max(2, round(3 * scale)))
        linespace = tkfont.nametofont("TkDefaultFont").metrics("linespace")
        icon_size = max(16, round(scaled_tree_row_height(linespace, scale) * .9))
        if self.icons.size != icon_size:
            self.icons = ShellIconProvider(icon_size, latency=self._ui_latency, owner=self)
            latency_call(self._ui_latency, 'Resize file icons', self.redraw_row_icons)
        self._schedule_column_autosize()


class PaneTabs(ChamferNotebook):
    def __init__(self, master: tk.Misc, on_activate, on_change=lambda: None, initial_paths=None,
                 color_for=lambda _path: "default", on_tab_color=lambda _path, _color: None,
                 on_drag=lambda _action, _pane, _event: None,
                 on_context=lambda _pane, _path, _x, _y: None,
                 on_native_context=lambda _pane, _path, _x, _y: None,
                 on_open_file=lambda _pane, _path: False,
                 on_exit_archive=lambda _pane: False,
                 on_close_archive=lambda _pane: None,
                 on_selection=lambda: None,
                 on_tab_drag=lambda _action, _tabs, _pane, _event: False,
                 tab_style="right_skirt", on_open_folder=None, initial_scale=1.0) -> None:
        self.on_open_folder = on_open_folder
        self.color_for = color_for
        self.on_tab_color = on_tab_color
        self.on_drag = on_drag
        self.on_context = on_context
        self.on_native_context = on_native_context
        self.on_open_file = on_open_file
        self.on_exit_archive = on_exit_archive
        self.on_close_archive = on_close_archive
        self.on_selection = on_selection
        self.scale = initial_scale
        super().__init__(master, on_color_changed=self._color_changed,
                         on_lock_changed=self._lock_changed,
                         on_tabs_reordered=self._tabs_reordered,
                         on_tab_drag=on_tab_drag, tab_style=tab_style)
        self.on_activate = on_activate
        self.on_change = on_change
        self.bind("<<NotebookTabChanged>>", lambda _e: self._tab_changed())
        for path in initial_paths or [Path.home()]:
            self.add_tab(path, notify=False, restoring=True)

    def add_tab(self, path: Path, notify: bool = True, position: int | None = None,
                *, restoring: bool = False) -> FilePane:
        if position is None:
            position = self.index(self.select()) + 1 if self.tabs() else 0
        pane = FilePane(self, self.on_activate, on_drag=self.on_drag,
                        on_context=self.on_context, on_open_file=self.on_open_file,
                        on_native_context=self.on_native_context,
                        on_exit_archive=self.on_exit_archive)
        pane.tree.bind("<<TreeviewSelect>>", lambda _event: self.on_selection(), add="+")
        pane.on_change = lambda source=pane: self._pane_changed(source)
        pane.on_locked_navigation = lambda target, source=pane: (
            self.on_open_folder(source, target) if self.on_open_folder else self.add_tab(target))
        pane.apply_scale(self.scale)
        if restoring:
            # Load once, after saved sort, visibility and filter are known.
            pane.path = path
            pane.display_title = path.name or str(path)
        elif not pane.navigate(path) and path != pane.path:
            pane.navigate(pane.path)
        self.add(pane, text=pane.display_title, color="default", position=position)
        self.select(pane)
        pane.tree.focus_set()
        if notify:
            self.on_change()
        return pane

    def apply_scale(self, scale: float) -> None:
        self.scale = scale
        for pane in self.panes():
            pane.apply_scale(scale)

    def _pane_changed(self, pane: FilePane) -> None:
        if not self.tabs():
            self.on_change()
            return
        try:
            self.tab(pane, text=pane.display_title)
        except (tk.TclError, AttributeError):
            pass
        self.on_change()

    def _tab_changed(self) -> None:
        try:
            pane = self.current()
            self.on_activate(pane)
            if pane._directory_disposed or pane is not self.current():
                return
            self.after_idle(pane.focus_file_list)
        except tk.TclError:
            return
        self.on_change()

    def select(self, tab=None):
        if tab is None:
            return super().select()
        previous = self._selected
        result = super().select(tab)
        if previous is not None and previous is not self._selected:
            if not previous._restore_pending and previous.lock_mode == "reset" and previous.locked_path is not None:
                previous.navigate(previous.locked_path, bypass_lock=True)
        return result

    def current(self) -> FilePane:
        return self.nametowidget(self.select())

    def close_current(self) -> None:
        if len(self.tabs()) > 1:
            pane = self.current()
            self.forget(pane)
            self.on_close_archive(pane)
            pane.destroy()
            self.on_change()

    def panes(self) -> list[FilePane]:
        return [self.nametowidget(tab) for tab in self.tabs()]

    def _color_changed(self, pane, color) -> None:
        self.on_change()

    def _lock_changed(self, pane, mode) -> None:
        pane.lock_mode = mode
        pane.locked_path = None if mode == "unlocked" else pane.path
        self.on_change()

    def _tabs_reordered(self) -> None:
        self.on_change()


class ConflictDialog(tk.Toplevel):
    def destroy(self):
        super().destroy();release_owned_variables(self,'apply_all')

    def __init__(self, parent, source: Path, target: Path) -> None:
        super().__init__(parent)
        self.withdraw()
        self.previous_grab=parent.grab_current();self.previous_focus=parent.focus_get()
        self.result = ("cancel", False)
        self.apply_all = tk.BooleanVar(self,value=False)
        self.title(tr("File conflict")); self.transient(parent.winfo_toplevel())
        area=popup_work_area(parent);line=tkfont.nametofont('TkDefaultFont').metrics('linespace')
        ratio=max(1,line/20)
        width=min(round(740*ratio),area[2]-area[0]-48)
        height=min(round(330*ratio),area[3]-area[1]-64)
        body = ttk.Frame(self, padding=12); body.pack(fill="both", expand=True)
        heading=ttk.Label(body, text=tr("An item with the same name already exists."),
                  font=tkfont.nametofont("TkHeadingFont"),wraplength=width-40)
        heading.pack(fill='x',pady=(0,6))
        paths=ttk.Frame(body);paths.pack(fill='both',expand=True)
        self.path_text=tk.Text(paths,font='TkDefaultFont',wrap='word',height=4,highlightthickness=0,borderwidth=0,takefocus=True)
        palette=getattr(parent._root(),'palette',{})
        self.path_text.configure(background=palette.get('content','#ffffff'),foreground=palette.get('text','#101010'))
        scroll=ttk.Scrollbar(paths,command=self.path_text.yview);scroll.pack(side='right',fill='y')
        self.path_text.configure(yscrollcommand=scroll.set)
        self.path_text.pack(side='left',fill='both',expand=True)
        self.path_text.insert('1.0',f"{tr('Source')}: {source}\n\n{tr('Destination')}: {target}")
        self.path_text.configure(state='disabled')
        self.all_label=tr('Apply this choice to all remaining conflicts')
        self.all_check=ttk.Checkbutton(body,text=self.all_label,variable=self.apply_all)
        self.all_check.pack(side='bottom',anchor='w',pady=(12,8),before=heading)
        font=tkfont.nametofont('TkDefaultFont')
        body.bind('<Configure>',lambda e:self.all_check.configure(text=wrapped_control_text(
            self.all_label,font.measure,e.width-60)),add='+')
        buttons = FlowToolbar(body); buttons.pack(side='bottom',fill='x',before=self.all_check)
        self.buttons={}
        for text, action in (("Replace existing", "replace"), ("Skip", "skip"),
                             ("Keep both", "keep_both"), ("Cancel", "cancel")):
            button = ttk.Button(buttons, text=tr(text),width=0,command=lambda value=action: self.choose(value))
            buttons.add(button);self.buttons[action]=button
        self.bind("<Escape>", lambda _event: self.choose("cancel"))
        guard_dialog_keys(self)
        self.bind('<Return>',self._accept)
        self.protocol("WM_DELETE_WINDOW", lambda: self.choose("cancel"))
        self.geometry(f'{width}x{height}');self.minsize(min(500,width),min(240,height))
        self.bind('<Configure>',lambda e:heading.configure(wraplength=max(160,e.width-40)) if e.widget is self else None)
        self.deiconify();position_popup_in_work_area(self,parent,area)
        self.grab_set();self.lift();self.buttons['cancel'].focus_force()

    def _accept(self,_event=None):
        focused=self.focus_get()
        if focused in self.buttons.values():focused.invoke()
        return 'break'

    def choose(self, action: str) -> None:
        self.result = (action, self.apply_all.get() if action != "cancel" else False)
        self.destroy()
        try:
            if self.previous_grab is not None and self.previous_grab.winfo_exists():self.previous_grab.grab_set()
            if self.previous_focus is not None and self.previous_focus.winfo_exists():self.previous_focus.focus_set()
        except tk.TclError:pass

    @classmethod
    def ask(cls, parent, source: Path, target: Path) -> tuple[str, bool]:
        dialog = cls(parent, source, target)
        parent.wait_window(dialog)
        return dialog.result


class Commander(tk.Tk):
    def __init__(self) -> None:
        enable_windows_dpi_awareness()
        super().__init__()
        configure_native_fonts(self)
        install_scaled_messageboxes(self)
        self._app_icon_images = [create_pfc_icon(size) for size in (16, 32, 48, 64)]
        self.iconphoto(True, *self._app_icon_images)
        self._ready = False
        self._config_warning_shown = False
        # Observe early configuration failures too. A malformed INI must not
        # terminate startup before the automatic exception hook exists.
        self.debug_log = DiagnosticLog(__version__, automatic=True,
                                      runtime={'tk':'Tk '+str(self.tk.call('package','provide','Tk'))})
        self.debug_log.install_hooks()
        self._external_opens=ExternalOpenJobs(self.debug_log);self._external_open_poll=None
        self._external_open_window=None
        self._ui_latency = UiLatencyMonitor(self.debug_log) if self.debug_log.error_handler else None
        self._directory_reader = DirectoryReads()
        self._directory_audits = {}
        self._ui_latency_job = self.after(500, self._ui_latency_tick) if self._ui_latency is not None else None
        # Tcl may report an already-deleted idle command without entering a
        # Python callback. Route that separate error channel to automatic logs.
        background_error=self._register(self._report_tcl_background_error)
        self.tk.call('proc','bgerror','message',background_error+' $message')
        self.bind('<Destroy>',self._close_diagnostics,add='+')
        diagnostic_log = self.debug_log
        self.bind('<Destroy>', lambda event: diagnostic_log.close()
                  if event.widget is self else None, add='+')
        self.ini_path = self._find_ini_path()
        self.config_data = configparser.ConfigParser()
        self.config_data.read(self.ini_path, encoding="utf-8")
        ensure_config_defaults(self.config_data)
        self._outlook_keys=OutlookKeyService()
        self._outlook_poll_job=None
        self._outlook_reported_state=None
        self.outlook_hotkey_window=None
        self._mx_mouse=MXMouseService();self.mx_mouse_window=None
        self._mx_backup=self.debug_log.path.parent.parent/'mx-mouse'/'original-wheel.json'
        self._mx_poll_job=None;self._mx_reported_state=None
        # Legacy debug settings no longer control automatic diagnostics.
        self.config_data.remove_section('debug')
        self.home_prefixes = discover_home_prefixes()
        self.cloud_status = CloudStatusCache([p for p, kind in self.home_prefixes if kind == 'cloud']
                                            if os.name == 'nt' else [])
        self.cloud_status.on_error=lambda fields:self.debug_log.event('cloud.metadata.failed',severity='WARNING',
            automatic=True,include_context=False,**fields)
        self.custom_home_prefixes = load_custom_prefixes(self.config_data)
        saved_language = self.config_data.get("view", "ui_language", fallback="en")
        set_language(saved_language)
        try:
            self._tab_colors = json.loads(self.config_data.get("tab_colors", "colors", fallback="{}"))
        except (json.JSONDecodeError, TypeError):
            self._tab_colors = {}
        self.title("Python File Commander")
        self.geometry(self.config_data.get("window", "geometry", fallback="1200x720"))
        self.minsize(800, 480)
        self.active: FilePane | None = None
        self.compare_window = None
        self.compare_target: Path | None = None
        self.preview_window = None
        self.search_window = None
        self.multi_rename_window = None
        self.space_analyzer_window = None
        self.version_window = None
        self.version_window_series = None
        self._rename_undo = []
        self._drag_state = None
        self._drag_ghost = None
        self._drag_highlight = None
        self._tab_drag_target = None
        self._archive_sessions: list[ArchiveSession] = []
        self._archive_open_jobs = {}
        self._archive_open_messages: queue.Queue = queue.Queue()
        self._archive_open_poll_job = None
        saved_panel_count = self.config_data.getint("view", "panel_count", fallback=2)
        self.panel_count_var = tk.IntVar(value=max(1, min(4, saved_panel_count)))
        self._multi_panel_count = max(2, min(4, self.config_data.getint('view', 'multi_panel_count', fallback=max(2, saved_panel_count))))
        self._single_layout = False
        self._single_busy = False
        try:
            self._tree_ratio = max(.15, min(.65, self.config_data.getfloat('view', 'folder_tree_ratio', fallback=1/3)))
        except ValueError:
            self._tree_ratio = 1/3
        self.ui_language_var = tk.StringVar(value=saved_language if saved_language in dict(LANGUAGES) else "en")
        self._clipboard_visual_key = None
        self._clipboard_visual_state = None
        self._clipboard_resize_job = None
        self._clipboard_icon_images = []
        self._clipboard_icon_size = 18
        self.clipboard_icons = ShellIconProvider(self._clipboard_icon_size)
        saved_font_size = self.config_data.get("view", "font_size", fallback="small")
        if saved_font_size == "huge":
            saved_font_size = "xxl"
        if saved_font_size not in FONT_SCALES:
            saved_font_size = "small"
        self.font_size_var = tk.StringVar(value=saved_font_size)
        self.auto_font_size_var = tk.BooleanVar(
            value=self.config_data.getboolean("view", "auto_font_size", fallback=True))
        context_mode = self.config_data.get("view", "right_click_menu", fallback="explorer")
        self.right_click_menu_var = tk.StringVar(value=context_mode if context_mode in ("explorer", "pfc") else "explorer")
        try:
            scrolling = self.config_data.getboolean("view", "long_name_scrolling", fallback=True)
        except ValueError:
            scrolling = True
        self.long_name_scrolling_var = tk.BooleanVar(value=scrolling)
        self.column_visible_vars = {c: tk.BooleanVar(value=self.config_data.getboolean(
            'view', 'column_' + c, fallback=True)) for c in FilePane.columns}
        date_order = self.config_data.get('view', 'date_order', fallback='ymd')
        time_style = self.config_data.get('view', 'time_style', fallback='24')
        self.date_order_var = tk.StringVar(value=date_order if date_order in ('ymd','mdy') else 'ymd')
        self.time_style_var = tk.StringVar(value=time_style if time_style in ('12','24','none') else '24')
        self.size_emphasis_var = tk.BooleanVar(value=self.config_data.getboolean('view','size_emphasis',fallback=True))
        self.onedrive_overlay_var = tk.BooleanVar(value=self.config_data.getboolean('view','onedrive_overlay',fallback=True))
        self.vcs_overlay_var = tk.BooleanVar(value=self.config_data.getboolean('view','vcs_overlay',fallback=True))
        self._auto_font_job = None
        self._auto_font_verify_job = None
        self._last_auto_window_size = None
        saved_scheme = self.config_data.get("view", "color_scheme", fallback="light")
        if saved_scheme not in COLOR_SCHEMES:
            saved_scheme = "light"
        self.color_scheme_var = tk.StringVar(value=saved_scheme)
        self.extension_effect_var = tk.BooleanVar(
            value=self.config_data.getboolean("view", "extension_effect", fallback=True))
        self.mix_sorting_var = tk.BooleanVar(
            value=self.config_data.getboolean("view", "mix_sorting", fallback=True))
        FilePane.default_mix_sorting = self.mix_sorting_var.get()
        self.palette = color_scheme(saved_scheme)
        saved_tab_style = self.config_data.get("view", "tab_style", fallback="right_skirt")
        if saved_tab_style == "compact":
            saved_tab_style = "right_skirt"
        elif saved_tab_style not in TAB_STYLES:
            saved_tab_style = "right_skirt"
        self.tab_style_var = tk.StringVar(value=saved_tab_style)
        self.recycle_bin_var = tk.BooleanVar(
            value=self.config_data.getboolean("operations", "send_delete_to_recycle_bin", fallback=True))
        self.continue_errors_var = tk.BooleanVar(
            value=self.config_data.getboolean("operations", "continue_after_error", fallback=True))
        self.auto_start_var = tk.BooleanVar(
            value=self.config_data.getboolean("startup", "auto_start", fallback=True))
        self._tray_actions: queue.Queue = queue.Queue()
        self._tray_icon: WindowsTrayIcon | None = None
        self._tray_poll_job = None
        self.favorites = self._load_navigation_paths("favorites")
        self.recent_folders = self._load_navigation_paths("recent_folders")
        self._font_scales = dict(FONT_SCALES)
        self._base_tk_scaling = float(self.tk.call("tk", "scaling"))
        self._base_font_sizes = {}
        for name in ("TkDefaultFont", "TkTextFont", "TkFixedFont", "TkMenuFont", "TkHeadingFont",
                     "TkCaptionFont", "TkSmallCaptionFont"):
            try:
                self._base_font_sizes[name] = tkfont.nametofont(name).cget("size")
            except tk.TclError:
                pass
        configure_ttk_theme(self, self.palette)
        style = ttk.Style(self)
        style.configure(".", font=tkfont.nametofont("TkDefaultFont"))
        style.configure("Treeview", font=tkfont.nametofont("TkDefaultFont"))
        style.configure("Treeview.Heading", font=tkfont.nametofont("TkHeadingFont"))
        style.configure("Active.Treeview", indent=6)
        style.configure("Inactive.Treeview", indent=6)
        style.configure("PFC.TNotebook", background=self.palette["tab_bar"], borderwidth=1)
        style.configure("PFC.TNotebook.Tab", background=self.palette["tab_default"],
                        foreground=self.palette["tab_text"],
                        padding=(10, 5), borderwidth=1)
        style.map("PFC.TNotebook.Tab",
                  background=[("selected", self.palette["selection"]),
                              ("active", self.palette["button_active"])],
                  foreground=[("selected", "#ffffff"), ("active", self.palette["text"])],
                  expand=[("selected", (1, 1, 1, 0))])
        flat_item_layout = [("Treeitem.padding", {"sticky": "nswe", "children": [
            ("Treeitem.image", {"side": "left", "sticky": ""}),
            ("Treeitem.text", {"side": "left", "sticky": ""}),
        ]})]
        style.layout("Active.Treeview.Item", flat_item_layout)
        style.layout("Inactive.Treeview.Item", flat_item_layout)
        self.apply_font_size(save=False)
        self._build_menu()
        split = ttk.Panedwindow(self, orient="horizontal")
        split.pack(fill="both", expand=True, padx=5, pady=5)
        self.split = split
        self.panel_tabs = []
        for section in PANEL_SECTIONS:
            tabs = PaneTabs(
                split, self.set_active, self.save_config, self._saved_paths(section),
                self.get_tab_color, self.set_tab_color, self._handle_internal_drag,
                self._show_file_context_menu,
                self._show_native_context_menu,
                on_open_file=self._open_special_file,
                on_exit_archive=self._exit_archive,
                on_close_archive=self._discard_archive,
                on_selection=self.update_rename_action,
                on_tab_drag=self._handle_tab_drag,
                tab_style=self.tab_style_var.get(),
                on_open_folder=self._open_folder_in_new_tab,
                initial_scale=self._font_scales.get(self.font_size_var.get(), 1.0))
            self.panel_tabs.append(tabs)
            tabs.panel_number = len(self.panel_tabs)
            tabs.redraw()
        self.left_tabs, self.right_tabs = self.panel_tabs[:2]
        for tabs in self.visible_panel_tabs():
            split.add(tabs, weight=1)
        for section, tabs in zip(PANEL_SECTIONS, self.panel_tabs):
            self._restore_tab(tabs, section)
            self._restore_panel_options(tabs, section)
            tabs.set_theme(self.palette)
        self.left = self.left_tabs.current()
        self.right = self.right_tabs.current()
        active_section = self.config_data.get("state", "active_panel", fallback="left")
        active_index = PANEL_SECTIONS.index(active_section) if active_section in PANEL_SECTIONS else 0
        if active_index >= (self._multi_panel_count if self.panel_count_var.get() == 1 else self.panel_count_var.get()):
            active_index = 0
        self.active = self.panel_tabs[active_index].current()
        for pane in self.visible_panes():
            pane.restore_listing()
        self.single_tabs = SharedTabBar(self, self)
        self.folder_tree = RootFolderTree(split, self._tree_navigate, self._tree_context)
        split.bind('<ButtonRelease-1>', self._remember_tree_ratio, add='+')
        split.bind('<ButtonPress-1>', self._auto_font_sash_press, add='+')
        split.bind('<ButtonRelease-1>', self._auto_font_sash_release, add='+')
        split.bind('<Configure>', lambda _e:schedule_owned_idle(self, 'tree-sash', self._place_tree_sash), add='+')
        try:
            order = json.loads(self.config_data.get('state', 'single_tab_order', fallback='[]'))
            self.single_tabs._tabs = [self.panel_tabs[group].panes()[index] for group,index in order
                                     if 0 <= group < self._multi_panel_count and 0 <= index < len(self.panel_tabs[group].panes())]
        except (ValueError, TypeError, IndexError):
            self.single_tabs._tabs = []
        self.apply_font_size(save=False)
        self.apply_tab_style(save=False)
        actions = ttk.Frame(self); self.actions_frame = actions
        actions.pack(side="bottom", fill="x", padx=5, pady=(0, 5), before=split)
        self._build_zoom_controls(actions)
        action_commands = ttk.Frame(actions)
        action_commands.pack(side="left", fill="x", expand=True)
        self.action_buttons = []
        self.action_button_by_hotkey = {}
        for hotkey, label, command in (("F2", "Rename", self.rename), ("F3", "Preview", self.preview),
                                       ("F4", "Search", self.search), ("F5", "Copy", self.copy),
                                       ("F6", "Move", self.move), ("F7", "New Folder", self.mkdir),
                                       ("F8", "VCS", self.show_vcs_actions),
                                       ("F9", "Compare", self.compare_selected),
                                       ("F11", "Copy Path", self.copy_paths),
                                       ("F12", "Change Path", self.change_dir)):
            text = f"{hotkey} {tr(label)}".rstrip()
            button = ttk.Button(action_commands, text=text, command=command, width=1)
            if command is None:
                button.state(["disabled"])
            button.pack(side="left", fill="x", expand=True, padx=1)
            self.action_buttons.append((button, hotkey, label))
            self.action_button_by_hotkey[hotkey] = button
        self.action_bar = ActionBarLayout(self, action_commands)
        self.vcs_actions = VcsActions(self)
        self.update_rename_action()
        self.update_transfer_actions()
        install_button_tooltips(self)
        self._zoom_tag = f"PFCZoom{id(self)}"
        for event_name in ("<Control-MouseWheel>", "<Control-Button-4>", "<Control-Button-5>"):
            self.bind_class(self._zoom_tag, event_name, self._zoom_wheel)
        self._install_zoom_bindtag()
        self.bind_all("<Map>", self._install_zoom_bindtag, add="+")
        defaults = {
            "rename": "<F2>", "preview": "<F3>", "search": "<F4>", "copy": "<F5>",
            "move": "<F6>", "new_folder": "<F7>", "delete": "<Delete>", "refresh": "<Control-r>",
            "enter_folder": "<Right>", "parent_folder": "<Left>", "new_tab": "<Control-Up>",
            "close_tab": "<Control-w>", "select_all": "<Control-a>",
            "copy_path": "<Control-Shift-C>", "toggle_hidden": "<Control-h>",
            "clipboard_copy": "<Control-c>", "clipboard_cut": "<Control-x>",
            "clipboard_paste": "<Control-v>",
            "next_tab": "<Control-Tab>", "previous_tab": "<Control-Shift-Tab>",
            "switch_panel": "<Tab>", "focus_path": "<Control-l>",
            "focus_files": "<Escape>", "help": "<F1>",
            "select_previous": "<Up>", "select_next": "<Down>",
            "files_menu": "<Alt-f>", "go_menu": "<Alt-g>", "view_menu": "<Alt-v>",
            "tools_menu": "<Alt-t>", "versions_menu": "<Alt-h>",
            "copy_paths": "<F11>", "change_dir": "<F12>",
            "compare": "<F9>",
            "version_control": "<F8>",
            "permanent_delete": "<Shift-Delete>", "toggle_favorite": "<Control-d>",
            "favorites_menu": "<Control-b>", "recent_menu": "<Control-Shift-R>",
            "quick_filter": "<Control-y>",
            "command_search": "<Control-Shift-P>",
        }
        commands = {
            "rename": self.rename, "preview": self.preview, "search": self.search, "copy": self.copy,
            "move": self.move, "new_folder": self.mkdir, "delete": self.delete_hotkey, "refresh": self.refresh,
            "enter_folder": self.enter_folder, "parent_folder": self.parent_folder, "new_tab": self.new_tab,
            "close_tab": self.close_tab, "select_all": self.select_all,
            "copy_path": self.copy_path, "toggle_hidden": self.toggle_hidden,
            "clipboard_copy": self.clipboard_copy, "clipboard_cut": self.clipboard_cut,
            "clipboard_paste": self.clipboard_paste,
            "next_tab": lambda: self.switch_tab(1),
            "previous_tab": lambda: self.switch_tab(-1),
            "switch_panel": self.switch_panel, "focus_path": self.focus_path,
            "focus_files": self.focus_files, "help": self.show_help,
            "select_previous": lambda: self.move_selection(-1),
            "select_next": lambda: self.move_selection(1),
            "files_menu": lambda: self.show_header_menu("files"),
            "go_menu": lambda: self.show_header_menu("go"),
            "view_menu": lambda: self.show_header_menu("view"),
            "tools_menu": lambda: self.show_header_menu("tools"),
            "versions_menu": lambda: self.show_header_menu("versions"),
            "copy_paths": self.copy_paths, "change_dir": self.change_dir,
            "compare": self.compare_selected,
            "version_control": self.show_vcs_actions,
            "permanent_delete": lambda: self.delete_hotkey(permanent=True),
            "toggle_favorite": self.toggle_favorite,
            "favorites_menu": lambda: self._show_folder_menu(self.favorites_menu, self._rebuild_favorites_menu),
            "recent_menu": lambda: self._show_folder_menu(self.recent_menu, self._rebuild_recent_menu),
            "quick_filter": lambda: self.panes()[0].toggle_quick_filter(),
            "command_search": self.show_command_palette,
        }
        if not self.config_data.has_section("hotkeys"):
            self.config_data.add_section("hotkeys")
        self.config_data.remove_option("hotkeys", "multi_rename")
        self.config_data.remove_option("hotkeys", "explorer_menu")
        configured_hotkeys = {}
        for name, default in defaults.items():
            key = self.config_data.get("hotkeys", name, fallback=default)
            self.config_data.set("hotkeys", name, key)
            configured_hotkeys[name] = key
            if name not in {"select_previous", "select_next", "permanent_delete"}:
                self.bind_all(key, lambda _e, fn=commands[name]: self._dispatch_global_hotkey(fn))
        self._install_priority_hotkeys(configured_hotkeys, commands)
        self.protocol("WM_DELETE_WINDOW", self.close_app)
        self.apply_color_scheme(save=False)
        self._ready = True
        self.apply_panel_count(save=False)
        self._save_job = None
        self._auto_refresh_job = None
        self._directory_watches = DirectoryWatchManager()
        self._pending_directory_changes: set[str] = set()
        self._network_refresh_due = {}
        self._clipboard_job = None
        self.bind("<Configure>", self._schedule_save)
        self.bind("<Configure>", self._schedule_clipboard_layout, add="+")
        self.bind("<Configure>", self._schedule_auto_font_size, add="+")
        self.set_active(self.active)
        self.save_config()
        self._sync_auto_start(show_error=False)
        self._start_windows_tray()
        self._configure_outlook_hotkeys()
        self._configure_mx_mouse()
        self._schedule_auto_refresh(250)
        self._schedule_clipboard_summary(250)
        self._schedule_auto_font_size(delay=300)

        self._window_visibility = WindowVisibilityGuard(self, fit_to_monitor=True, role='Main window')
        self.after_idle(self._window_visibility.recover)

    def _settings_are_open(self):
        dialog=getattr(self,'settings_window',None)
        return dialog is not None and dialog.winfo_exists()

    def _configure_outlook_hotkeys(self):
        if self._outlook_poll_job is not None:
            self.after_cancel(self._outlook_poll_job);self._outlook_poll_job=None
        try:self._outlook_keys.start(read_outlook_settings(self.config_data))
        except (ValueError,TypeError):
            self._outlook_keys.stop();self._outlook_keys.state='invalid'
        self._poll_outlook_hotkeys()

    def _poll_outlook_hotkeys(self):
        self._outlook_poll_job=None
        state=self._outlook_keys.state
        if state!=self._outlook_reported_state:
            self._outlook_reported_state=state
            if state in ('invalid','hook-error','send-error','overload','another-instance'):
                self.debug_log.event('outlook.hotkeys.unavailable',severity='WARNING',automatic=True,
                    include_context=False,reason=state,winerror=self._outlook_keys.error_code)
        if state not in ('off','windows-only','no-mappings','invalid'):
            self._outlook_poll_job=self.after(500,self._poll_outlook_hotkeys)

    def set_outlook_hotkeys(self,value):
        previous=dict(self.config_data.items('outlook_hotkeys')) if self.config_data.has_section('outlook_hotkeys') else None
        write_outlook_settings(self.config_data,value)
        try:write_config_atomic(self.config_data,self.ini_path)
        except OSError as exc:
            self.config_data.remove_section('outlook_hotkeys')
            if previous is not None:self.config_data['outlook_hotkeys']=previous
            self.debug_log.event('outlook.hotkeys.settings.failed',severity='WARNING',automatic=True,
                include_context=False,errno=exc.errno,winerror=getattr(exc,'winerror',None))
            raise
        self._configure_outlook_hotkeys()

    def show_outlook_hotkeys(self,parent=None):
        self.header_popup.close_all()
        window=self.outlook_hotkey_window
        if window is not None and window.winfo_exists():window.lift();window.focus_set()
        else:self.outlook_hotkey_window=OutlookHotkeyDialog(self,parent)
        return 'break'

    def _configure_mx_mouse(self,*,restore=False):
        if self._mx_poll_job is not None:self.after_cancel(self._mx_poll_job);self._mx_poll_job=None
        try:self._mx_mouse.start(read_mx_settings(self.config_data),self._mx_backup,restore=restore)
        except (ValueError,TypeError):
            self._mx_mouse.stop();self._mx_mouse.button_state=self._mx_mouse.wheel_state='invalid'
        self._poll_mx_mouse()

    def _poll_mx_mouse(self):
        self._mx_poll_job=None;service=self._mx_mouse
        states=(service.button_state,service.wheel_state)
        if states!=self._mx_reported_state:
            self._mx_reported_state=states
            abnormal=set(states)-{'off','on','native-on','restored','starting','windows-only','stopping','no-mappings'}
            if abnormal:
                self.debug_log.event('mouse.controls.unavailable',severity='WARNING',automatic=True,
                    include_context=False,buttons=states[0],wheel=states[1],winerror=service.error_code)
        if states not in (('off','off'),('no-mappings','off'),('windows-only','windows-only'),('invalid','invalid')):
            self._mx_poll_job=self.after(500,self._poll_mx_mouse)

    def set_mx_mouse(self,value,*,restore=False):
        previous=dict(self.config_data.items('mx_mouse')) if self.config_data.has_section('mx_mouse') else None
        write_mx_settings(self.config_data,value)
        try:write_config_atomic(self.config_data,self.ini_path)
        except OSError as exc:
            self.config_data.remove_section('mx_mouse')
            if previous is not None:self.config_data['mx_mouse']=previous
            self.debug_log.event('mouse.controls.settings.failed',severity='WARNING',automatic=True,
                include_context=False,errno=exc.errno,winerror=getattr(exc,'winerror',None))
            raise
        self._configure_mx_mouse(restore=restore)

    def show_mx_mouse(self,parent=None):
        self.header_popup.close_all();window=self.mx_mouse_window
        if window is not None and window.winfo_exists():window.lift();window.focus_set()
        else:self.mx_mouse_window=MXMouseDialog(self,parent)
        return 'break'

    def show_vcs_actions(self):
        return self.vcs_actions.show()

    def _dispatch_global_hotkey(self, command):
        # Native combobox popdowns have their own toplevel: guarding only the
        # Settings toplevel binding does not protect the background file list.
        try:
            modal = self.grab_current()
        except (KeyError, tk.TclError):
            modal = True
        return 'break' if self._settings_are_open() or modal else command()

    def show_command_palette(self):
        if self._settings_are_open(): return 'break'
        commands = []
        for label, category, key, aliases, callback in (
            ('Preview', 'Files', 'F3', 'preview 預覽 预览', self.preview),
            ('Search', 'Files', 'F4', 'find 搜尋 搜索 搜寻', self.search),
            ('Compare', 'Files', 'F9', 'diff compare 比較 比较', self.compare_selected),
            ('Saved comparisons', 'Workflows', '', 'session compare 比較 工作階段 比较 会话', self.show_saved_comparisons),
            ('Workspaces', 'Workflows', '', 'workspace project tabs 工作區 工作区 專案 项目', lambda: show_workspaces(self)),
            ('Restore previous workspace', 'Workflows', '', 'undo workspace 復原 還原 恢复', self.restore_previous_workspace),
            ('New Tab', 'Go', 'Ctrl+Up', 'tab 分頁 标签', self.new_tab),
            ('Parent Folder', 'Go', 'Left', 'parent folder 上層 上层 目錄 目录', self.parent_folder),
            ('Quick Filter', 'Files', 'Ctrl+Y', 'filter 篩選 筛选', lambda: self.panes()[0].toggle_quick_filter()),
            ('Refresh', 'Files', 'Ctrl+R', 'reload 刷新 重新整理', self.refresh),
            ('Rename', 'Files', 'F2', 'rename multi 批次 改名 重命名', self.rename),
            ('Folder Space Analyzer', 'Tools', '', 'disk space 磁碟 磁盘 容量', self.show_space_analyzer),
            ('Outlook hotkeys', 'Tools', '', 'Outlook Quick Steps 快速步驟 快速步骤 快捷键 快捷鍵', self.show_outlook_hotkeys),
            ('MX Master 3S controls', 'Tools', '', 'MX mouse 滑鼠 鼠标 thumb wheel 滾輪 滚轮', self.show_mx_mouse),
            ('Copy Paths', 'Files', 'F11', 'copy path 路徑 路径', self.copy_paths),
            ('Check Update', 'Help', '', 'update 更新 升級 升级', self.check_update),
            ('Help', 'Help', 'F1', 'help 幫助 帮助', self.show_help),
        ):
            commands.append((tr(label), tr(category), key, label+' '+aliases, callback))
        from_specs = preference_specs(self)
        for key, category, group, label, choices, method in from_specs:
            commands.append((tr(label), tr(dict(SETTINGS_CATEGORIES)[category]), '',
                             label+' '+key+' '+tr(group), lambda c=category: self.show_settings(c)))
        CommandPalette(self, commands)
        return 'break'

    def show_saved_comparisons(self):
        if self.compare_window is None or not self.compare_window.winfo_exists():
            self.compare_window = CompareWindow(self, self.config_data, self.save_config, self.execute_sync_plans)
            self.compare_window.notebook.set_style(self.tab_style_var.get())
        self.compare_window.apply_scale(self._font_scales.get(self.font_size_var.get(), 1.0))
        self.compare_window.saved_comparisons()

    def show_workspace_picker(self):
        return show_workspaces(self)

    def restore_previous_workspace(self):
        records = WorkflowRecords(self.config_data, 'workspace_undo').read()
        if records:
            try: restore_workspace(self, records[0]['data'])
            except (OSError, ValueError) as exc: messagebox.showerror(tr('Workspaces'), str(exc), parent=self)
        else:
            messagebox.showinfo(tr('Workspaces'), tr('No previous workspace is saved yet.'), parent=self)

    def _install_priority_hotkeys(self, hotkeys, commands) -> None:
        """Run tab navigation before Tk widget/class bindings can consume Tab."""
        tag = f"PFCKeyboard{id(self)}"
        for name in ("switch_panel", "next_tab", "previous_tab", "enter_folder", "parent_folder"):
            self.bind_class(tag, hotkeys[name], lambda _event, fn=commands[name]: fn())
        self.bind_class(tag, hotkeys["select_previous"],
                        lambda event: None if event.state & 0x5 else self.move_selection(-1))
        self.bind_class(tag, hotkeys["select_next"],
                        lambda event: None if event.state & 0x5 else self.move_selection(1))
        self.bind_class(tag, hotkeys["permanent_delete"],
                        lambda _event: (commands["permanent_delete"](), "break")[1])

        def prepend(widget):
            tags = widget.bindtags()
            if tag not in tags:
                widget.bindtags((tag, *tags))
            for child in widget.winfo_children():
                prepend(child)

        prepend(self)

    @staticmethod
    def _find_ini_path() -> Path:
        executable = Path(sys.argv[0]).resolve()
        if executable.name.casefold() == "pfc.py":
            return executable.with_name("pfc.ini")
        return Path(__file__).resolve().parents[1] / "pfc.ini"

    def _load_navigation_paths(self, key: str) -> list[Path]:
        try:
            values = json.loads(self.config_data.get("navigation", key, fallback="[]"))
            return [Path(value) for value in values if isinstance(value, str)]
        except (json.JSONDecodeError, TypeError):
            return []

    @staticmethod
    def _deduplicate_paths(paths: list[Path], limit: int | None = None) -> list[Path]:
        result, seen = [], set()
        for path in paths:
            key = os.path.normcase(str(path))
            if key not in seen:
                seen.add(key); result.append(path)
            if limit is not None and len(result) >= limit:
                break
        return result

    def _record_recent(self, path: Path) -> None:
        self.recent_folders = self._deduplicate_paths([path, *self.recent_folders], 20)

    def _saved_paths(self, side: str) -> list[Path]:
        try:
            paths = json.loads(self.config_data.get(side, "tabs", fallback="[]"))
        except (json.JSONDecodeError, TypeError):
            paths = []
        # Do not stat hidden network/cloud paths on the Tk thread. Keep the
        # original tab indices so filters and locks stay with the correct tab.
        if not isinstance(paths, list):
            return [Path.home()]
        return [Path(value) if isinstance(value, str) and value and '\x00' not in value
                else Path.home() for value in paths] or [Path.home()]

    def _restore_tab(self, tabs: PaneTabs, side: str) -> None:
        index = self.config_data.getint(side, "selected", fallback=0)
        if tabs.tabs():
            tabs.select(tabs.tabs()[min(max(index, 0), len(tabs.tabs()) - 1)])

    def _restore_panel_options(self, tabs: PaneTabs, side: str) -> None:
        column = self.config_data.get(side, "sort_column", fallback="name")
        descending = self.config_data.getboolean(side, "sort_descending", fallback=False)
        show_hidden = self.config_data.getboolean(side, "show_hidden", fallback=False)
        show_system = self.config_data.getboolean(side, "show_system", fallback=False)
        show_extensions = self.config_data.getboolean(side, "show_extensions", fallback=True)
        try:
            colors = json.loads(self.config_data.get(side, "tab_colors", fallback="[]"))
            locks = json.loads(self.config_data.get(side, "tab_locks", fallback="[]"))
            locked_paths = json.loads(self.config_data.get(side, "locked_paths", fallback="[]"))
            filters = json.loads(self.config_data.get(side, "tab_filters", fallback="[]"))
            groups = json.loads(self.config_data.get(side, "tab_groups", fallback="[]"))
        except (json.JSONDecodeError, TypeError):
            colors, locks, locked_paths, filters, groups = [], [], [], [], []
        if not isinstance(groups, list): groups = []
        for index, pane in enumerate(tabs.panes()):
            value = groups[index] if index < len(groups) else ''
            pane.tab_group = value.strip()[:40] if isinstance(value,str) and not any(ord(c)<32 for c in value) else ''
            pane.sort_column = column if column in pane.all_sort_columns else "name"
            pane.reverse = descending
            pane.mix_sorting = self.mix_sorting_var.get()
            pane.show_hidden = show_hidden
            pane.show_system = show_system
            pane.show_extensions = show_extensions
            saved_filter = filters[index] if index < len(filters) else ""
            color = colors[index] if index < len(colors) else self.get_tab_color(pane.path)
            tabs.set_color(pane, color, notify=False)
            mode = locks[index] if index < len(locks) else "unlocked"
            pane.lock_mode = mode if mode in {"unlocked", "locked", "reset"} else "unlocked"
            locked = Path(locked_paths[index]) if index < len(locked_paths) else pane.path
            pane.locked_path = locked if pane.lock_mode != "unlocked" and locked.is_absolute() else None
            tabs.set_lock(pane, pane.lock_mode, notify=False)
            for col in pane.all_sort_columns:
                marker = (" ▼" if descending else " ▲") if col == pane.sort_column else ""
                pane.tree.heading("#0" if col == "name" else col, text=pane.heading_labels[col] + marker)
            if saved_filter:
                pane.set_quick_filter(saved_filter)
            pane._reset_view_on_refresh = True
            pane._restore_pending = True

    def _schedule_save(self, _event=None) -> None:
        if not self._ready:
            return
        if _event is not None and _event.widget is not self:
            return  # Descendant redraws/marquees do not change saved geometry.
        if self._save_job is not None:
            self.after_cancel(self._save_job)
        self._save_job = self.after(250, self.save_config)

    def edit_home_prefixes(self):
        existing = getattr(self, "_prefix_preferences", None)
        if existing is not None and existing.winfo_exists():
            existing.lift()
            return
        self._prefix_preferences = PrefixPreferences(self, self.custom_home_prefixes, self.set_home_prefixes)

    def set_home_prefixes(self, items):
        self.custom_home_prefixes = items
        save_custom_prefixes(self.config_data, items)
        for pane in self.all_panes():
            pane.path_bar.redraw()
        self.save_config()

    def save_config(self, record_recent: bool = True) -> None:
        if not self._ready:
            return
        self._sync_single_workspace()
        ensure_config_defaults(self.config_data)
        if record_recent and self.active is not None:
            self._record_recent(self.active.persistent_path())
        for side, tabs in zip(PANEL_SECTIONS, self.panel_tabs):
            if not self.config_data.has_section(side):
                self.config_data.add_section(side)
            panes = tabs.panes()
            saved_paths = [
                p.persistent_path() if p.archive_session is not None
                else p.locked_path if p.lock_mode == "reset" and p.locked_path
                else p.persistent_path() for p in panes]
            self.config_data.set(side, "tabs", config_json([str(path) for path in saved_paths]))
            self.config_data.set(side, "tab_colors", json.dumps([
                tabs._colors.get(p, "default") for p in panes]))
            self.config_data.set(side, "tab_locks", json.dumps([p.lock_mode for p in panes]))
            self.config_data.set(side, "tab_groups", config_json([p.tab_group for p in panes], ensure_ascii=False))
            self.config_data.set(side, "locked_paths", config_json([
                str(p.persistent_path() if p.archive_session is not None
                    else p.locked_path or p.persistent_path()) for p in panes]))
            self.config_data.set(side, "tab_filters", config_json([
                p.quick_filter_var.get() for p in panes], ensure_ascii=False))
            self.config_data.set(side, "selected", str(tabs.index(tabs.select())))
            current = tabs.current()
            self.config_data.set(side, "sort_column", current.sort_column)
            self.config_data.set(side, "sort_descending", str(current.reverse).lower())
            self.config_data.set(side, "show_hidden", str(current.show_hidden).lower())
            self.config_data.set(side, "show_system", str(current.show_system).lower())
            self.config_data.set(side, "show_extensions", str(current.show_extensions).lower())
        if not self.config_data.has_section("window"):
            self.config_data.add_section("window")
        if not self.config_data.has_section("state"):
            self.config_data.add_section("state")
        if not self.config_data.has_section("view"):
            self.config_data.add_section("view")
        if not self.config_data.has_section("refresh"):
            self.config_data.add_section("refresh")
        if not self.config_data.has_section("tab_colors"):
            self.config_data.add_section("tab_colors")
        if not self.config_data.has_section("startup"):
            self.config_data.add_section("startup")
        self.config_data.set("window", "geometry", self.geometry())
        active_tabs = self._tabs_for(self.active) if self.active is not None else self.panel_tabs[0]
        self.config_data.set("state", "active_panel", PANEL_SECTIONS[self.panel_tabs.index(active_tabs)])
        self.config_data.set("view", "font_size", self.font_size_var.get())
        self.config_data.set("view", "auto_font_size", str(self.auto_font_size_var.get()).lower())
        self.config_data.set("view", "right_click_menu", self.right_click_menu_var.get())
        self.config_data.set("view", "long_name_scrolling", str(self.long_name_scrolling_var.get()).lower())
        for c, variable in self.column_visible_vars.items():
            self.config_data.set('view', 'column_' + c, str(variable.get()).lower())
        for key, variable in (('date_order', self.date_order_var), ('time_style', self.time_style_var),
                              ('size_emphasis', self.size_emphasis_var), ('onedrive_overlay', self.onedrive_overlay_var),
                              ('vcs_overlay', self.vcs_overlay_var)):
            self.config_data.set('view', key, str(variable.get()))
        self.config_data.set("view", "tab_style", self.tab_style_var.get())
        self.config_data.set("view", "panel_count", str(self.panel_count_var.get()))
        self.config_data.set('view', 'multi_panel_count', str(self._multi_panel_count))
        self.config_data.set('view', 'folder_tree_ratio', str(self._tree_ratio))
        self.config_data.set('state', 'single_tab_order', json.dumps([
            (self.panel_tabs.index(self._tabs_for(p)), self._tabs_for(p).index(p))
            for p in self.single_tabs._tabs if p in self.all_panes()]))
        self.config_data.set("view", "ui_language", self.ui_language_var.get())
        self.config_data.set("view", "color_scheme", self.color_scheme_var.get())
        self.config_data.set("view", "extension_effect", str(self.extension_effect_var.get()).lower())
        self.config_data.set("view", "mix_sorting", str(self.mix_sorting_var.get()).lower())
        self.config_data.set("tab_colors", "colors", config_json(self._tab_colors, ensure_ascii=False))
        self.config_data.set("operations", "send_delete_to_recycle_bin", str(self.recycle_bin_var.get()).lower())
        self.config_data.set("operations", "continue_after_error", str(self.continue_errors_var.get()).lower())
        self.config_data.set("startup", "auto_start", str(self.auto_start_var.get()).lower())
        self.config_data.set("navigation", "favorites", config_json([str(path) for path in self.favorites], ensure_ascii=False))
        self.config_data.set("navigation", "recent_folders", config_json([str(path) for path in self.recent_folders], ensure_ascii=False))
        try:
            write_config_atomic(self.config_data, self.ini_path)
        except OSError as exc:
            self._show_config_save_warning(exc)

    def _show_config_save_warning(self, error: OSError) -> None:
        """Show one non-blocking warning when portable settings cannot be saved."""
        if self._config_warning_shown or not self.winfo_exists():
            return
        self._config_warning_shown = True
        self.debug_log.exception('settings.save.failed',error,severity='WARNING')
        warning = ttk.Label(self, text=tr("Settings could not be saved: {error}", error=error),
                            anchor="w", padding=(8, 4), style="Warning.TLabel")
        warning.pack(fill="x", before=self.split)
        self.after(10000, lambda: warning.destroy() if warning.winfo_exists() else None)

    def _close_diagnostics(self,event):
        if event.widget is self:
            opener=getattr(self,'_external_opens',None)
            if opener:opener.close()
            cloud=getattr(self,'cloud_status',None)
            if cloud and hasattr(cloud,'close'):cloud.close()
            service=getattr(self,'_outlook_keys',None)
            if service:service.stop()
            service=getattr(self,'_mx_mouse',None)
            if service:service.stop()
            self._directory_reader.close()
            if self._ui_latency_job is not None:
                self.after_cancel(self._ui_latency_job)
                self._ui_latency_job = None
            if self._ui_latency is not None:
                self._ui_latency.close()
            try:self.debug_log.close()
            except OSError:pass  # Diagnostic storage must never prevent exit.

    def _ui_latency_tick(self):
        journal=getattr(self.debug_log,'_session_journal',None)
        if journal:journal.heartbeat()
        self._ui_latency.heartbeat()
        self._ui_latency_job = self.after(500, self._ui_latency_tick)

    def close_app(self) -> None:
        running=[w for w in getattr(self,'_progress_operations',set()) if w.winfo_exists()]
        if running:
            running[0].lift();return
        transfer=getattr(self,'_transfer_dialog',None)
        if transfer is not None and transfer.winfo_exists():
            transfer.cancel();return
        pending_sync = getattr(self, '_sync_dialog', None)
        if pending_sync is not None and pending_sync.winfo_exists():
            pending_sync.cancel()
            return
        if self.compare_window is not None and self.compare_window.winfo_exists():
            self.compare_window.close()
            if self.compare_window.winfo_exists(): return
        if self.preview_window is not None and self.preview_window.winfo_exists():
            self.preview_window.close()
        self._clear_tab_drag_target()
        if self._drag_state is not None:
            self._handle_internal_drag("cancel", self._drag_state["source"], None)
        if self._auto_refresh_job is not None:
            self.after_cancel(self._auto_refresh_job)
        self._directory_watches.close()
        if self._clipboard_job is not None:
            self.after_cancel(self._clipboard_job)
        if self._clipboard_resize_job is not None:
            self.after_cancel(self._clipboard_resize_job)
        if self._auto_font_job is not None:
            self.after_cancel(self._auto_font_job)
        if self._auto_font_verify_job is not None:
            self.after_cancel(self._auto_font_verify_job)
        if self._archive_open_poll_job is not None:
            self.after_cancel(self._archive_open_poll_job)
        if self._tray_poll_job is not None:
            self.after_cancel(self._tray_poll_job)
            self._tray_poll_job = None
        if self._tray_icon is not None:
            self._tray_icon.stop()
        for job in self._archive_open_jobs.values():
            job["cancel"].set()
            try:
                job["bar"].stop()
                job["progress"].destroy()
            except tk.TclError:
                pass
        if self.space_analyzer_window is not None and self.space_analyzer_window.winfo_exists():
            self.space_analyzer_window.close()
        self.save_config()
        for session in list(self._archive_sessions):
            self._close_archive_session(session, retries=0)
        self._archive_sessions.clear()
        self._ready=False
        # This Tk root owns its interpreter. Cancel its remaining Tcl callbacks
        # before deleting their Python command registrations during destruction.
        for job in self.tk.call('after','info'):
            # Owning widgets delete their registered commands on destruction.
            # root.after_cancel would delete a child's command twice.
            try:self.tk.call('after','cancel',job)
            except tk.TclError:pass
        self.destroy()

    def _sync_auto_start(self, show_error: bool = True) -> bool:
        if os.name != "nt":
            return False
        try:
            set_windows_autostart(self.auto_start_var.get())
        except OSError as exc:
            if show_error:
                messagebox.showerror(tr("Auto Start failed"), str(exc), parent=self)
            return False
        if self._tray_icon is not None:
            self._tray_icon.update(auto_start_enabled=self.auto_start_var.get())
        return True

    def toggle_auto_start(self) -> None:
        desired = self.auto_start_var.get()
        if not self._sync_auto_start():
            self.auto_start_var.set(not desired)
            return
        self.save_config()

    def _start_windows_tray(self) -> None:
        if os.name != "nt":
            return
        self._tray_icon = WindowsTrayIcon(
            self._tray_actions, pfc_icon_ico(32), open_label=tr("Open PFC"),
            auto_start_label=tr("Auto Start when boot"), exit_label=tr("Exit PFC"),
            auto_start_enabled=self.auto_start_var.get())
        self._tray_icon.start()
        self._tray_poll_job = self.after(100, self._poll_tray_actions)

    def _poll_tray_actions(self) -> None:
        self._tray_poll_job = None
        try:
            while True:
                action = self._tray_actions.get_nowait()
                if action == "show":
                    self.deiconify()
                    self.state("normal")
                    self.lift()
                    self.focus_force()
                elif action == "toggle_autostart":
                    self.auto_start_var.set(not self.auto_start_var.get())
                    self.toggle_auto_start()
                elif action == "exit":
                    self.close_app()
                    return
        except queue.Empty:
            pass
        if self.winfo_exists():
            self._tray_poll_job = self.after(100, self._poll_tray_actions)

    def _schedule_auto_refresh(self, delay=100) -> None:
        if not self.winfo_exists():
            return
        self._auto_refresh_job = self.after(max(50, delay), self._auto_refresh_tick)

    def _auto_refresh_tick(self) -> None:
        self._auto_refresh_job = None
        try:
            self._auto_refresh_visible()
        finally:
            # A transient shell/cloud error must not permanently stop updates.
            self._schedule_auto_refresh(100)

    def _auto_refresh_visible(self) -> None:
        enabled = self.config_data.getboolean("refresh", "auto_refresh", fallback=True)
        panes = self.visible_panes()
        watch_paths = [pane.path for pane in panes
                       if enabled and pane.mode == "files" and pane.archive_session is None
                       and is_local_watch_path(pane.path)]
        self._directory_watches.sync(watch_paths)
        if hasattr(self, '_directory_reader'):
            if enabled:
                self._pending_directory_changes.update(self._directory_watches.drain())
                self._audit_visible_panes(panes)
            else:
                for job in self._directory_audits.values():
                    job.cancel()
                self._directory_audits.clear()
                self._pending_directory_changes.clear()
            if self.cloud_status.roots:
                rows = self._visible_cloud_rows(panes)
                if self.onedrive_overlay_var.get():
                    self.cloud_status.poll(path for pane, iid, path in rows)
                self._update_cloud_icons(rows)
            return
        if enabled:
            self._pending_directory_changes.update(self._directory_watches.drain())
            for key in tuple(self._pending_directory_changes):
                matching = [pane for pane in panes if directory_key(pane.path) == key]
                if any(pane._inline_editor is not None for pane in matching):
                    continue
                for pane in matching:
                    pane.refresh_if_changed()
                self._pending_directory_changes.discard(key)

            now = time.monotonic()
            # Notifications accelerate updates but are never the only source of
            # truth (overflow, downloads and watcher startup can lose events).
            # Audit the active local folder at the configured two-second cadence.
            groups = {}
            for pane in panes:
                key = directory_key(pane.path)
                if pane.mode != 'files' or pane.archive_session is not None:
                    continue
                groups.setdefault(key, []).append(pane)
            self._network_refresh_due = {key: due for key, due in self._network_refresh_due.items() if key in groups}
            for key, matching in groups.items():
                interval = self.config_data.getint(
                    "refresh", "network_interval_ms" if str(matching[0].path).startswith("\\\\")
                    else "active_interval_ms" if self.active in matching
                    else "background_interval_ms", fallback=2000) / 1000
                if now >= self._network_refresh_due.get(key, 0):
                    for pane in matching:
                        pane.refresh_if_changed()
                    self._network_refresh_due[key] = time.monotonic() + max(1.0, interval)
        else:
            self._pending_directory_changes.clear()
        # Optional overlay failures must not prevent file-list updates above.
        if self.cloud_status.roots:
            rows = self._visible_cloud_rows(panes)
            if self.onedrive_overlay_var.get():
                self.cloud_status.poll(path for pane, iid, path in rows)
            self._update_cloud_icons(rows)

    def _audit_visible_panes(self, panes):
        notified_dirs = set(self._pending_directory_changes)
        groups = {}
        for pane in panes:
            if pane.mode == 'files' and pane.archive_session is None and not pane._directory_disposed:
                key = (directory_key(pane.path), pane.show_hidden, pane.show_system, pane._search_reveal_path)
                groups.setdefault(key, []).append(pane)
        for key in tuple(self._directory_audits):
            if key not in groups:
                self._directory_audits.pop(key).cancel()
        self._network_refresh_due = {k:v for k,v in self._network_refresh_due.items() if k in groups}
        for key, matching in groups.items():
            if any(p._inline_editor is not None or p._drag_press_item is not None or
                   p._directory_request is not None for p in matching):
                continue
            interval = max(1., self.config_data.getint('refresh',
                'network_interval_ms' if str(matching[0].path).startswith('\\\\') else
                'active_interval_ms' if self.active in matching else 'background_interval_ms',
                fallback=2000)/1000)
            job = self._directory_audits.get(key)
            if job is not None:
                if not job.done.is_set():
                    continue
                self._directory_audits.pop(key)
                # Never schedule from the START of a slow scan.
                self._network_refresh_due[key] = time.monotonic()+interval
                if not job.cancelled.is_set():
                    for pane in matching:
                        if job.views.get(id(pane)) != pane._listing_revision:
                            continue  # A newer manual refresh wins.
                        if job.error is not None:
                            pane._listing_failed(job.error)
                        elif job.result is not None:
                            _, rows, signature = job.result
                            if signature != pane._signature or pane._listing_failure_key is not None:
                                pane._prepared_listing = (pane._listing_key(), rows)
                                pane.refresh()
                self._pending_directory_changes.discard(key[0])
                continue
            notified = key[0] in notified_dirs
            if not notified and time.monotonic() < self._network_refresh_due.get(key, 0):
                continue
            pane = matching[0]
            self._directory_audits[key] = self._directory_reader.submit(
                ('audit', key), pane.path, key[1], key[2], key[3], monitor=self._ui_latency)
            self._directory_audits[key].views = {id(p):p._listing_revision for p in matching}
            self._pending_directory_changes.discard(key[0])

    def _visible_cloud_rows(self, panes):
        rows = []
        for pane in panes:
            if pane.archive_session is not None or pane._drag_press_item is not None:
                continue
            seen = set()
            for y in range(1, pane.tree.winfo_height(), 8):
                iid = pane.tree.identify_row(y)
                if not iid or iid in seen:
                    continue
                seen.add(iid)
                tags = pane.tree.item(iid, 'tags')
                if tags and tags[0] != 'PFC_INLINE_PLACEHOLDER':
                    rows.append((pane, iid, Path(tags[0])))
        return rows

    @latency_action('Apply OneDrive icons')
    def _update_cloud_icons(self, rows):
        for pane, iid, path in rows:
            if pane._drag_press_item is None:
                icon = pane._icon(path, pane.tree.set(iid, 'size') == '<DIR>')
                if pane.tree.item(iid, 'image') != (str(icon),):
                    pane.tree.item(iid, image=icon)

    def _build_menu(self) -> None:
        previous_popup = getattr(self, "header_popup", None)
        if previous_popup is not None:
            previous_popup.close_all()
        previous_header = getattr(self, "header", None)
        if previous_header is not None and previous_header.winfo_exists():
            previous_header.destroy()
        menu_font = self._role_fonts['menu']
        header_bg = self.palette["header"]
        header_fg = self.palette["header_text"]
        active_bg = self.palette["header_active"]
        header = tk.Frame(self, background=header_bg, padx=5, pady=4)
        if hasattr(self, "split"):
            header.pack(fill="x", before=self.split)
        else:
            header.pack(fill="x")
        self.header = header
        # Pack the right-side summary first so Tk preserves it when horizontal
        # space is tight (especially in three/four-panel layouts).
        self.clipboard_summary_frame = tk.Frame(header, background=header_bg)
        self.clipboard_summary_frame.pack(side="right", padx=(12, 4))
        self.clipboard_summary_frame.pack_propagate(False)
        self.clipboard_icon_canvas = tk.Canvas(self.clipboard_summary_frame, width=52, height=24,
                                               highlightthickness=0, background=header_bg)
        self.clipboard_icon_canvas.pack(fill="both", expand=True)
        self.clipboard_summary = tk.Label(self.clipboard_summary_frame, text=tr("Clipboard: checking…"),
                                          anchor="e", width=1,
                                          font=self._role_fonts['auxiliary'],
                                          background=header_bg, foreground=self.palette["header_muted"])
        self.compare_target_label = tk.Label(
            header, text="", anchor="center", font=menu_font, padx=12, pady=2,
            background="#b8ef18", foreground="#c41421")
        self.compare_target_label.place(relx=.5, rely=.5, anchor="center")
        self.compare_target_tooltip = ToolTip(
            self.compare_target_label,
            lambda: (tr("Compare Target - {path}", path=str(self.compare_target))
                     if self.compare_target is not None else ""), delay=3000)
        header.bind("<Configure>", lambda _event: self._update_compare_target_label(), add="+")
        self._update_compare_target_label()
        title = tk.Label(header, text="PFC",
                         font=self._role_fonts['auxiliary'],
                         background=header_bg, foreground=header_fg, cursor="hand2")
        title.pack(side="left", padx=(2, 8))
        title.bind("<Button-1>", lambda _event: self.show_help())
        version_label = tk.Label(header, text=f"v{__version__}", font=self._role_fonts['auxiliary'],
                                 background=header_bg, foreground=self.palette["header_muted"])
        version_label.pack(side="left", padx=(0, 10))
        button_style = dict(font=menu_font, relief="flat", borderwidth=0, padx=9, pady=3,
                            highlightbackground=header_bg, highlightcolor=header_fg,
                            cursor="hand2",
                            background=self.palette["header_button"], foreground=header_fg,
                            activebackground=active_bg, activeforeground="#ffffff")
        files_button = tk.Button(header, text=tr("Files"),
                                 command=lambda: self.show_header_menu("files"), **button_style)
        files_button.pack(side="left")
        files = tk.Menu(files_button, tearoff=False, font=menu_font,
                        postcommand=self._update_header_menu_states)
        files.add_command(label=tr("Open / Enter Folder"), accelerator="Enter",
                          command=self.enter_folder)
        files.add_command(label=tr("New Folder"), accelerator="F7", command=self.mkdir)
        files.add_separator()
        clipboard_menu = tk.Menu(files, tearoff=False, font=menu_font)
        clipboard_menu.add_command(label=tr("Copy to Clipboard"), accelerator="Ctrl+C",
                                   command=self.clipboard_copy)
        clipboard_menu.add_command(label=tr("Cut to Clipboard"), accelerator="Ctrl+X",
                                   command=self.clipboard_cut)
        clipboard_menu.add_command(label=tr("Paste"), accelerator="Ctrl+V",
                                   command=self.clipboard_paste)
        add_scaled_cascade(files, tr("Clipboard"), clipboard_menu)
        files.add_command(label=tr("Copy to Target Panel"), accelerator="F5", command=self.copy)
        files.add_command(label=tr("Move to Target Panel"), accelerator="F6", command=self.move)
        files.add_separator()
        files.add_command(label=tr("Rename"), accelerator="F2", command=self.rename)
        files.add_command(label=tr("Multi-Rename"), command=self.multi_rename)
        files.add_separator()
        files.add_command(label=tr("Delete"), accelerator="Del", command=self.delete)
        files.add_command(label=tr("Permanent Delete"), accelerator="Shift+Del", command=lambda: self.delete(permanent=True))
        operation_settings = tk.Menu(files, tearoff=False, font=menu_font)
        add_scaled_checkbutton(operation_settings, tr("Send Delete to Recycle Bin"),
                               self.recycle_bin_var, self.save_config)
        add_scaled_checkbutton(operation_settings, tr("Continue After File Errors"),
                               self.continue_errors_var, self.save_config)
        add_scaled_cascade(files, tr("File Operation Settings"), operation_settings)
        # Preserve the native model for contextual shortcuts, route preferences
        # through the consolidated dialog in the main menu.
        files.delete(files.index('end'))
        files.add_command(label=tr("File Operation Settings"), command=lambda:self.show_settings('navigation'))
        files.add_separator()
        files.add_command(label=tr("Exit"), command=self.close_app)
        align_scaled_cascade_arrows(files)

        go_button = tk.Button(header, text=tr("Go"),
                              command=lambda: self.show_header_menu("go"), **button_style)
        go_button.pack(side="left")
        go = tk.Menu(go_button, tearoff=False, font=menu_font)
        self.favorites_menu = tk.Menu(go, tearoff=False, font=menu_font,
                                      postcommand=self._rebuild_favorites_menu)
        self.recent_menu = tk.Menu(go, tearoff=False, font=menu_font,
                                   postcommand=self._rebuild_recent_menu)
        add_scaled_cascade(go, tr("Favorites"), self.favorites_menu)
        add_scaled_cascade(go, tr("Recent Folders"), self.recent_menu)
        go.add_separator()
        go.add_command(label=tr("Search"), accelerator="F4", command=self.search)
        go.add_command(label=tr("Copy Path"), accelerator="F11", command=self.copy_paths)
        go.add_command(label=tr("Change Path"), accelerator="F12", command=self.change_dir)
        align_scaled_cascade_arrows(go)
        view_button = tk.Button(header, text=tr("View"),
                                command=lambda: self.show_header_menu("view"), **button_style)
        view_button.pack(side="left")
        view = tk.Menu(view_button, tearoff=False, font=menu_font)
        visibility = tk.Menu(view, tearoff=False, font=menu_font)
        if not hasattr(self,'show_hidden_var'):
            self.show_hidden_var = tk.BooleanVar(value=False)
            self.show_system_var = tk.BooleanVar(value=False)
            self.show_extensions_var = tk.BooleanVar(value=True)
        add_scaled_checkbutton(visibility, tr("Show Hidden"), self.show_hidden_var,
                               self.set_hidden_visibility)
        add_scaled_checkbutton(visibility, tr("Show System"), self.show_system_var,
                               self.set_system_visibility)
        add_scaled_checkbutton(visibility, tr("Show File Extension"), self.show_extensions_var,
                               self.set_extension_visibility)
        self.column_menus = {'name': visibility}
        self.columns_menu = tk.Menu(view, tearoff=False, font=menu_font)
        add_scaled_cascade(view, tr('File Columns'), self.columns_menu)
        add_scaled_checkbutton(visibility, tr("File/Folder Mix Sorting"), self.mix_sorting_var,
                               self.set_mix_sorting)
        add_scaled_checkbutton(visibility, tr("Long Filename Scrolling"), self.long_name_scrolling_var,
                               self.set_long_name_scrolling)
        add_scaled_checkbutton(visibility, tr('OneDrive Sync Overlay'), self.onedrive_overlay_var,
                               self.apply_column_settings)
        add_scaled_checkbutton(visibility, tr('Git / SVN Overlay'), self.vcs_overlay_var,
                               self.set_vcs_overlay)
        for column, label in (('name','Name'), ('ext','Ext'), ('size','Size'), ('modified','Date Modified')):
            menu = visibility if column == 'name' else tk.Menu(self.columns_menu, tearoff=False, font=menu_font)
            self.column_menus[column] = menu
            if column != 'name':
                add_scaled_checkbutton(menu, tr('Show this column'), self.column_visible_vars[column], self.apply_column_settings)
            if column == 'size':
                add_scaled_checkbutton(menu, tr('Emphasize GB / TB'), self.size_emphasis_var, self.apply_column_settings)
            if column == 'modified':
                menu.add_separator()
                for label2, value in (('YYYY/MM/DD','ymd'), ('MM/DD/YYYY','mdy')):
                    add_scaled_radiobutton(menu, label2, value, self.date_order_var, self.apply_column_settings)
                menu.add_separator()
                for label2, value in (('24-hour (hh:mm)','24'), ('12-hour (1136a / 0515p)','12'), ('Date only','none')):
                    add_scaled_radiobutton(menu, tr(label2), value, self.time_style_var, self.apply_column_settings)
            add_scaled_cascade(self.columns_menu, tr(label), menu)
        font_size = tk.Menu(view, tearoff=False, font=menu_font)
        for value, scale in FONT_SCALES.items():
            add_scaled_radiobutton(font_size, f"{round(scale * 100)}%", value, self.font_size_var,
                                   self.select_manual_font_size)
        font_size.add_separator()
        add_scaled_checkbutton(font_size, tr("Auto Font Size"), self.auto_font_size_var,
                               self.set_auto_font_size)
        add_scaled_cascade(view, tr("Font Size"), font_size)
        self.right_click_menu = tk.Menu(view, tearoff=False, font=menu_font)
        for label, value in (("File Explorer", "explorer"), ("PFC", "pfc")):
            add_scaled_radiobutton(self.right_click_menu, tr(label), value,
                                   self.right_click_menu_var, self.save_config)
        add_scaled_cascade(view, tr("Right Click Menu"), self.right_click_menu)
        color_scheme_menu = tk.Menu(view, tearoff=False, font=menu_font)
        for label, value in (("Light", "light"), ("Light Grey", "light_grey"), ("Dark", "dark")):
            add_scaled_radiobutton(color_scheme_menu, tr(label), value, self.color_scheme_var,
                                   self.apply_color_scheme)
        add_scaled_cascade(view, tr("Color Scheme"), color_scheme_menu)
        add_scaled_checkbutton(view, tr("Extension Effect"), self.extension_effect_var,
                               self.set_extension_effect)
        tab_style = tk.Menu(view, tearoff=False, font=menu_font)
        for value, label in TAB_STYLES.items():
            add_scaled_radiobutton(tab_style, tr(label), value, self.tab_style_var,
                                   self.apply_tab_style)
        add_scaled_cascade(view, tr("Tab Style"), tab_style)
        panel_counts = tk.Menu(view, tearoff=False, font=menu_font)
        for count in range(1, 5):
            add_scaled_radiobutton(panel_counts, tr('1 Panel') if count == 1 else tr("{count} Panels", count=count), count,
                                   self.panel_count_var, self.apply_panel_count)
        add_scaled_cascade(view, tr("Panel Counts"), panel_counts)
        language_menu = tk.Menu(view, tearoff=False, font=menu_font)
        for code, native_label in LANGUAGES:
            add_scaled_radiobutton(language_menu, native_label, code, self.ui_language_var,
                                   self.apply_ui_language)
        add_scaled_cascade(view, tr("UI Language"), language_menu)
        view.delete(0, 'end')
        view._pfc_scaled_indicators = []
        view.configure(postcommand='')
        view.add_command(label=tr('PFC Settings')+'…', command=self.show_settings)
        view.add_separator()
        for category, label in SETTINGS_CATEGORIES:
            view.add_command(label=tr(label)+'…', command=lambda key=category:self.show_settings(key))
        align_scaled_cascade_arrows(view)

        tools_button = tk.Button(header, text=tr("Tools"),
                                 command=lambda: self.show_header_menu("tools"), **button_style)
        tools_button.pack(side="left")
        tools = tk.Menu(tools_button, tearoff=False, font=menu_font,
                        postcommand=self._update_header_menu_states)
        tools.add_command(label=tr("Preview"), accelerator="F3", command=self.preview)
        tools.add_command(label=tr("Compare"), accelerator="F9", command=self.compare_selected)
        tools.add_command(label=tr("Folder Space Analyzer"), command=self.show_space_analyzer)
        tools.add_command(label=tr('Outlook hotkeys')+'…',command=self.show_outlook_hotkeys)
        tools.add_command(label=tr('MX Master 3S controls')+'…',command=self.show_mx_mouse)
        tools.add_separator()
        tools.add_command(label=tr('PFC Settings')+'…', command=self.show_settings)
        tools.add_command(label=tr('Command search')+'…', accelerator='Ctrl+Shift+P', command=self.show_command_palette)
        tools.add_command(label=tr('Saved comparisons')+'…', command=self.show_saved_comparisons)
        tools.add_command(label=tr('Workspaces')+'…', command=lambda: show_workspaces(self))
        tools.add_command(label=tr('Restore previous workspace'), command=self.restore_previous_workspace)

        versions_button = tk.Button(header, text=tr("Help"),
                                    command=lambda: self.show_header_menu("versions"), **button_style)
        versions_button.pack(side="left")
        versions = tk.Menu(versions_button, tearoff=False, font=menu_font)
        versions.add_command(label=tr("Current version: v{version}", version=__version__), state="disabled")
        versions.add_command(label=tr("Check Update"), command=self.check_update)
        versions.add_separator()
        versions.add_command(label=tr('Error / Warning log')+'…', command=self.show_debug_log)
        versions.add_separator()
        version_series = []
        for version, build_date, notes in VERSION_HISTORY:
            series = version.rsplit(".", 1)[0] + ".x"
            if series not in version_series:
                version_series.append(series)
                versions.add_command(label=tr("{series} Changes", series=series),
                                     command=lambda value=series: self.show_version_series(value))
        versions.add_separator()
        versions.add_command(label=tr("Yoda — Portable App Advocate"),
                             command=self.show_yoda_note)
        self.files_menu_button = files_button
        self.go_menu_button = go_button
        self.view_menu_button = view_button
        self.tools_menu_button = tools_button
        self.versions_menu_button = versions_button
        self.header_left_widgets = (title, version_label, files_button, go_button, view_button,
                                    tools_button, versions_button)
        self.command_button = tk.Button(self.clipboard_summary_frame, text=tr("Command search")+"   Ctrl+Shift+P",
                                        command=self.show_command_palette,
                                        **{**button_style, "font": self._role_fonts["auxiliary"], "pady": 0})
        self._clipboard_visual_key = None
        self.files_menu = files
        self.clipboard_menu = clipboard_menu
        self.operation_settings_menu = operation_settings
        self.go_menu = go
        self.view_menu = view
        self.tools_menu = tools
        self.visibility_menu = visibility
        self.font_size_menu = font_size
        self.color_scheme_menu = color_scheme_menu
        self.tab_style_menu = tab_style
        self.panel_counts_menu = panel_counts
        self.language_menu = language_menu
        self.versions_menu = versions
        self.version_series = tuple(version_series)
        self._header_state_entries = {
            "files": {"single": (0, 7), "selected": (4, 5, 7, 10, 11), "multiple": (8,)},
            "clipboard": {"selected": (0, 1)},
        }
        menu_help = {
            "Copy to Clipboard": "Copy selected items for PFC or File Explorer.",
            "Cut to Clipboard": "Cut selected items for PFC or File Explorer.",
            "Paste": "Paste clipboard items into the active folder.",
            "Copy to Target Panel": "Copy selected items to the destination shown on F5.",
            "Move to Target Panel": "Move selected items to the destination shown on F6.",
            "Rename": "Rename the selected item.", "Preview": "Open PFC Preview.",
            "Multi-Rename": "Preview and rename multiple selected items; Ctrl+Z undoes the last batch.",
            "New Folder": "Create a folder in the active panel.",
            "Delete": "Delete using the selected Recycle Bin policy.",
            "Permanent Delete": "Permanently delete after a warning.",
            "Send Delete to Recycle Bin": "When enabled, Del sends items to the Windows Recycle Bin.",
            "Continue After File Errors": "Continue remaining items, then show exact failures and retry options.",
            "Favorites": "Open or maintain favorite folders.", "Recent Folders": "Open recently visited folders.",
            "Search": "Search below the current folder.", "Compare": "Compare selected items.",
            "Folder Space Analyzer": "Visualize folder usage by size and locate items in PFC.",
            "Auto Start when boot": "Start PFC automatically after signing in to Windows.",
            "Copy Path": "Copy all selected full paths.",
            "Change Path": "Focus the path bar for direct paste.", "Exit": "Save settings and close PFC.",
            "Show Hidden": "Show or hide dot files and Windows hidden files.", "Show System": "Show or hide Windows system files.",
            "Show File Extension": "Show or hide the final extension in Name, independently of the Ext column.",
            "File Columns": "Configure each file column; restore hidden columns here.",
            "File/Folder Mix Sorting": "Sort files and folders together; disable to keep folders first.",
            "Color Scheme": "Choose the overall application contrast and colors.",
            "Extension Effect": "Apply syntax colors and Markdown rendering in F3 Preview.",
            "Font Size": "Scale PFC fonts, controls, tabs and icons.",
            "Auto Font Size": "Automatically choose a readable font size for the current window and panel widths.",
            "Tab Style": "Choose the shape used by main and Compare tabs.",
            "Panel Counts": "Show two, three, or four file panels; F5/F6 target the adjacent panel.",
            "Clipboard": "Copy, cut, or paste files with PFC and File Explorer.",
            "File Operation Settings": "Configure deletion and multi-item error handling.",
        }
        menu_help = {tr(label): tr(help_text) for label, help_text in menu_help.items()}
        version_help = {
            tr("Check Update"): tr("Check GitHub for a newer portable pfc.py."),
            **{tr("{series} Changes", series=series): f"Show every {series} release in one window."
               for series in version_series},
            tr("Yoda — Portable App Advocate"):
                "About the advocate who helped bring this portable app into being.",
        }
        self.header_popup = HeaderPopupController(self, {**menu_help, **version_help})
        self._files_menu_tooltip = MenuToolTip(files, menu_help)
        self._clipboard_menu_tooltip = MenuToolTip(clipboard_menu, menu_help)
        self._go_menu_tooltip = MenuToolTip(go, menu_help)
        self._view_menu_tooltip = MenuToolTip(view, menu_help)
        self._tools_menu_tooltip = MenuToolTip(tools, menu_help)
        self._versions_menu_tooltip = MenuToolTip(versions, version_help)
        self._visibility_menu_tooltip = MenuToolTip(visibility, menu_help)
        self._font_menu_tooltip = MenuToolTip(font_size, menu_help)
        self._color_scheme_menu_tooltip = MenuToolTip(color_scheme_menu, menu_help)
        self._tab_style_menu_tooltip = MenuToolTip(tab_style, {
            tr("Right Skirt"): "Full-height tab with a vertical left edge and steep bottom-right skirt.",
            tr("Rounded"): "Rounded top corners with straight sides and a square bottom.",
            tr("Squarish"): "Straight rectangular edges with no slant or skirt.",
        })
        self._panel_count_tooltip = MenuToolTip(panel_counts, menu_help)
        self.config(menu="")

    def show_settings(self, category='appearance'):
        self.header_popup.close_all()
        dialog=getattr(self,'settings_window',None)
        if dialog is not None and dialog.winfo_exists():
            dialog.lift();dialog.focus_set()
        else:
            self.settings_window=SettingsDialog(self,category)
        return 'break'

    def _update_header_menu_states(self) -> None:
        """Keep menu affordances honest for the active selection."""
        items = self.active.selected_paths() if getattr(self, "active", None) is not None else []
        single = len(items) == 1
        selected = bool(items)
        single_file = single and items[0].is_file()
        can_compare = len(items) in {1, 2} or self.compare_target is not None

        for index in self._header_state_entries["files"]["selected"]:
            self.files_menu.entryconfigure(index, state="normal" if selected else "disabled")
        for index in self._header_state_entries["files"]["single"]:
            self.files_menu.entryconfigure(index, state="normal" if single else "disabled")
        for index in self._header_state_entries["files"]["multiple"]:
            self.files_menu.entryconfigure(index, state="normal" if len(items) > 1 else "disabled")
        for index in self._header_state_entries["clipboard"]["selected"]:
            self.clipboard_menu.entryconfigure(index, state="normal" if selected else "disabled")
        self.tools_menu.entryconfigure(0, state="normal" if single_file else "disabled")
        self.tools_menu.entryconfigure(1, state="normal" if can_compare else "disabled")

    def _schedule_clipboard_summary(self, delay=2000) -> None:
        self._clipboard_job = self.after(delay, self._update_clipboard_summary)

    def _schedule_clipboard_layout(self, event=None) -> None:
        if event is not None and event.widget is not self:
            return
        if self._clipboard_resize_job is not None:
            self.after_cancel(self._clipboard_resize_job)
        self._clipboard_resize_job = self.after(80, self._refresh_clipboard_layout)

    def _refresh_clipboard_layout(self) -> None:
        self._clipboard_resize_job = None
        if self._clipboard_visual_state is not None:
            self._clipboard_visual_key = None
            self._set_clipboard_visual(*self._clipboard_visual_state)

    def _update_clipboard_summary(self) -> None:
        self._clipboard_job = None
        try:
            paths, cut = get_file_clipboard()
            if paths:
                noun = self._clipboard_more_noun(paths[1:])
                suffix = (" " + tr("and {count} {kind}...", count=len(paths) - 1, kind=tr(noun))
                          if len(paths) > 1 else "")
                prefix = tr("Clipboard (Cut)") if cut else tr("Clipboard")
                first_name = paths[0].name
                self._set_clipboard_visual(f"{prefix}: {first_name}", paths, "paths", trailing=suffix)
            else:
                virtual_files = get_virtual_file_descriptors()
                if virtual_files:
                    first = getattr(virtual_files[0], "name", "Attachment")
                    suffix = (" " + tr("and {count} {kind}...", count=len(virtual_files) - 1,
                                       kind=tr("attachments"))
                              if len(virtual_files) > 1 else "")
                    self._set_clipboard_visual(f"{tr('Clipboard')}: {first}", (), "attachments",
                                               len(virtual_files), suffix)
                else:
                    try:
                        value = self.clipboard_get()
                        size = len(value.encode("utf-8"))
                        text = (tr("Clipboard: String {size} Bytes", size=f"{size:,}")
                                if value else tr("Clipboard: Empty"))
                        self._set_clipboard_visual(text, (), "text" if value else "empty")
                    except tk.TclError:
                        self._set_clipboard_visual(tr("Clipboard: OBJ"), (), "object")
        except (OSError, MemoryError):
            pass  # Keep the last useful summary while another app owns the clipboard.
        if self.winfo_exists():
            self._schedule_clipboard_summary()

    @staticmethod
    def _clipboard_more_noun(paths: list[Path]) -> str:
        if not paths:
            return "items"
        folders = sum(path.is_dir() for path in paths)
        if folders == len(paths):
            return "folder" if len(paths) == 1 else "folders"
        if folders == 0:
            return "file" if len(paths) == 1 else "files"
        return "item" if len(paths) == 1 else "items"

    @staticmethod
    def _short_clipboard_name(name: str, limit: int = 34) -> str:
        return name if len(name) <= limit else name[:limit - 1] + "…"

    def _set_clipboard_visual(self, label: str, paths=(), kind: str = "object", count: int = 1,
                              trailing: str = "") -> None:
        self._clipboard_visual_state = (label, paths, kind, count, trailing)
        normalized_paths = tuple(str(path) for path in paths[:1])
        window_width = max(1, self.winfo_width())
        icon_width = self._clipboard_icon_size + 10
        left_width = sum(widget.winfo_reqwidth() for widget in self.header_left_widgets) + 38
        frame_width, text_width = clipboard_header_widths(window_width, left_width, icon_width)
        key = (label, normalized_paths, kind, count, trailing, self._clipboard_icon_size,
               frame_width, text_width)
        if key == self._clipboard_visual_key:
            return
        self._clipboard_visual_key = key
        canvas = self.clipboard_icon_canvas
        canvas.delete("all")
        self._clipboard_icon_images = []
        font = tkfont.Font(font=self.clipboard_summary.cget("font"))
        height = max(24, self._clipboard_icon_size + 6, font.metrics("linespace") + 8)
        self.clipboard_summary_frame.configure(width=frame_width, height=height)
        canvas.configure(width=frame_width, height=height)
        center_y = height // 2
        prefix, detail = split_clipboard_summary(label)
        prefix_x = 2
        canvas.create_text(prefix_x, center_y, text=prefix, anchor="w",
                           fill="#c9e5f5", font=font)
        icon_x = prefix_x + font.measure(prefix) + 7
        if paths:
            path = paths[0]
            image = self.clipboard_icons.get(path, path.is_dir())
            canvas.create_image(icon_x, center_y, anchor="w", image=image)
            self._clipboard_icon_images.append(image)
            rendered_icon_width = image.width()
        else:
            symbol = self._clipboard_icon_size
            rendered_icon_width = symbol
            top, right, bottom = center_y - symbol // 2, icon_x + symbol, center_y + symbol // 2
            fill = "#ffffff" if kind == "text" else ("" if kind == "empty" else "#e9f2f8")
            canvas.create_rectangle(icon_x, top, right, bottom, fill=fill, outline="#9fb3c8")
            if kind == "text":
                canvas.create_text(icon_x + symbol // 2, center_y, text="T", fill="#243b53",
                                   font=tkfont.nametofont("TkSmallCaptionFont"))
            elif kind != "empty":
                inset = max(3, symbol // 4)
                canvas.create_line(icon_x + inset, center_y - inset // 2,
                                   right - inset, center_y - inset // 2,
                                   right - inset, center_y + inset // 2,
                                   icon_x + inset, center_y + inset // 2, fill="#486581")
        detail_x = icon_x + rendered_icon_width + 6
        display_text = f"{prefix} {detail}{trailing}".rstrip()
        self.clipboard_summary.configure(text=display_text)
        if detail:
            canvas.create_text(detail_x, center_y, text=detail,
                               anchor="w", fill="#c9e5f5", font=font)
        if trailing:
            canvas.create_text(detail_x + font.measure(detail), center_y, text=trailing,
                               anchor="w", fill="#c9e5f5", font=font)
        bounds = canvas.bbox("all")
        self.command_button.place_forget()
        if bounds is not None:
            shift = frame_width - bounds[2] - 2
            if shift > 0:
                canvas.move("all", shift, 0)
            if shift >= self.command_button.winfo_reqwidth()+24 and self.compare_target is None:
                self.command_button.place(x=8, rely=.5, anchor="w")

    def set_active(self, pane: FilePane) -> None:
        previous = getattr(self, 'active', None)
        if (self._single_layout and not self._single_busy and previous is not None and previous is not pane
                and not previous._restore_pending and previous.lock_mode == 'reset' and previous.locked_path is not None
                and self._tabs_for(previous) is not self._tabs_for(pane)):
            self._single_busy = True
            try: previous.navigate(previous.locked_path, bypass_lock=True)
            finally: self._single_busy = False
        self.active = pane
        if self._ready:
            pane.restore_listing()
            if self.active is not pane:
                return
        self.show_hidden_var.set(pane.show_hidden)
        self.show_system_var.set(pane.show_system)
        self.show_extensions_var.set(pane.show_extensions)
        if hasattr(self, "panel_tabs"):
            for candidate in self.all_panes():
                candidate.set_active_appearance(candidate is pane, self.palette)
        self.update_rename_action()
        self.update_transfer_actions()
        self.save_config()

    def update_rename_action(self) -> None:
        """Show the operation F2 will perform for the current selection."""
        buttons = getattr(self, "action_button_by_hotkey", {})
        button = buttons.get("F2")
        pane = getattr(self, "active", None)
        if button is None or pane is None:
            return
        label = "Multi-Rename" if len(pane.selected_paths()) > 1 else "Rename"
        if hasattr(self, 'action_bar'):
            self.action_bar.set_label('F2', f'F2 {tr(label)}', f'F2 {tr(label)}')
        else:
            button.configure(text=f"F2 {tr(label)}")
        if hasattr(self, 'vcs_actions'):
            self.vcs_actions.request()

    def update_transfer_actions(self) -> None:
        """Expose the exact F5/F6 destination in every panel layout."""
        buttons = getattr(self, "action_button_by_hotkey", {})
        visible = self.visible_panel_tabs() if hasattr(self, "panel_tabs") else []
        if not buttons or not visible:
            return
        if self.panel_count_var.get() == 1:
            self.action_bar.set_label('F5', f"F5 {tr('Copy to…')}", f"F5 {tr('Copy')}")
            self.action_bar.set_label('F6', f"F6 {tr('Move to…')}", f"F6 {tr('Move')}")
            return
        source_tabs = self._tabs_for(self.active) if self.active is not None else visible[0]
        if source_tabs not in visible:
            source_tabs = visible[0]
        source_index = visible.index(source_tabs)
        target_number = transfer_target_index(source_index, len(visible)) + 1
        for key, verb in (('F5','Copy'),('F6','Move')):
            if target_number <= source_index:
                label = f"{key} {tr(verb)} P{target_number}←P{source_index+1}"
                compact = f"{key} P{target_number}←{tr(verb)}"
            else:
                label = f"{key} {tr(verb)} P{source_index+1}→P{target_number}"
                compact = f"{key} {tr(verb)}→P{target_number}"
            self.action_bar.set_label(key, label, compact)

    def get_tab_color(self, path: Path) -> str:
        return self._tab_colors.get(str(path), "default")

    def set_tab_group(self, pane, name):
        name = name.strip()
        if len(name)>40 or any(ord(c)<32 for c in name):
            messagebox.showerror(tr('Tab Group'), tr('Use 1–40 characters without line breaks.'), parent=self)
            return
        pane.tab_group = name
        self._tabs_for(pane).redraw()
        self.save_config()

    def edit_tab_group(self, pane):
        name = simpledialog.askstring(tr('Tab Group'), tr('Group name (blank removes the group):'),
                                      initialvalue=pane.tab_group, parent=self)
        if name is not None:self.set_tab_group(pane,name)

    def set_tab_color(self, path: Path, color: str) -> None:
        key = str(path)
        if color == "default":
            self._tab_colors.pop(key, None)
        else:
            self._tab_colors[key] = color
        self.save_config()

    def visible_panel_tabs(self) -> list[PaneTabs]:
        if not hasattr(self, "panel_tabs"):
            return []
        if self.panel_count_var.get() == 1:
            if not hasattr(self, 'left_tabs'): return self.panel_tabs[:1]
            active = getattr(self, 'active', None)
            return [self._tabs_for(active)] if active is not None else self.panel_tabs[:1]
        return self.panel_tabs[:max(2, min(4, self.panel_count_var.get()))]

    @latency_action('Arrange panel divider')
    def _place_tree_sash(self):
        if getattr(self, '_placing_tree_sash', False): return
        self._placing_tree_sash = True
        try:
            # Complete notebook/font geometry negotiation before restoring the
            # divider, otherwise a late size request can collapse the tree.
            if self._single_layout and len(self.split.panes()) == 2:
                self.split.sashpos(0, round(self.split.winfo_width()*self._tree_ratio))
            elif not self._single_layout:
                count = len(self.split.panes())
                width = self.split.winfo_width()
                if count < 2 or width <= 1:
                    return
                # Tk retains absolute requests from the previous panel count.
                # Start balanced and preserve deliberate user splits on resize.
                ratios = getattr(self, "_panel_splits", {}).get(count)
                minimum = min(180, width // count)
                for i in range(1, count):
                    requested = width * (ratios[i-1] if ratios else i / count)
                    lower = self.split.sashpos(i-2) if i > 1 else 0
                    target = min(width - minimum*(count-i), max(lower + minimum, round(requested)))
                    if abs(self.split.sashpos(i-1) - target) > 1:
                        self.split.sashpos(i-1, target)
        finally:
            self._placing_tree_sash = False

    def _remember_tree_ratio(self, _event=None):
        if self._single_layout and len(self.split.panes()) == 2:
            self._tree_ratio = max(.15, min(.65, self.split.sashpos(0)/max(1,self.split.winfo_width())))
            self.save_config(record_recent=False)

    def _auto_font_sash_press(self, _event=None):
        self._auto_sash_positions = tuple(self.split.sashpos(i) for i in range(len(self.split.panes())-1))

    def _auto_font_sash_release(self, _event=None):
        positions = tuple(self.split.sashpos(i) for i in range(len(self.split.panes())-1))
        if getattr(self, '_auto_sash_positions', positions) != positions:
            if not self._single_layout:
                if not hasattr(self, "_panel_splits"):
                    self._panel_splits = {}
                width = max(1, self.split.winfo_width())
                self._panel_splits[len(positions)+1] = tuple(x / width for x in positions)
            self._last_auto_window_size = None
            self._schedule_auto_font_size()

    def _sync_single_workspace(self):
        if not self._single_layout or self._single_busy: return
        panes = [p for tabs in self.panel_tabs[:self._multi_panel_count] for p in tabs.panes()]
        self.single_tabs.sync(panes, self.active)
        owner = self._tabs_for(self.active)
        expected = (str(self.folder_tree), str(owner))
        if tuple(self.split.panes()) != expected:
            for item in self.split.panes():
                if str(item) not in expected: self.split.forget(item)
            if str(self.folder_tree) not in self.split.panes():
                if self.split.panes(): self.split.insert(0, self.folder_tree, weight=1)
                else: self.split.add(self.folder_tree, weight=1)
            if str(owner) not in self.split.panes(): self.split.add(owner, weight=2)
            # A newly mapped notebook negotiates its requested width after idle;
            # place the sash after that negotiation, not before it collapses the tree.
            self.after(50, self._place_tree_sash)
        self.folder_tree.sync(self.active.persistent_path())

    def _select_single_tab(self, pane):
        previous = self.active
        self._single_busy = True
        try:
            if (previous is not pane and previous.lock_mode == 'reset' and previous.locked_path is not None
                    and self._tabs_for(previous) is not self._tabs_for(pane)):
                previous.navigate(previous.locked_path, bypass_lock=True)
            self._tabs_for(pane).select(pane)
            self.active = pane
        finally:
            self._single_busy = False
        self.set_active(pane)
        pane.focus_file_list()

    def _tree_navigate(self, path):
        self.active.navigate_external(path)
        self._sync_single_workspace()

    def _tree_context(self, event):
        self.header_popup.close_all()
        menu = self._build_panel_context_menu(self.active)
        tree = self.folder_tree.tree
        if getattr(event, 'num', None) == 3:
            # Branch-line canvases are children of the tree; use tree coordinates,
            # not the prior keyboard focus, when a folder icon is right-clicked.
            iid = tree.identify_row(event.y_root - tree.winfo_rooty())
        else:
            selected = tree.selection()
            iid = tree.focus() if tree.focus() in selected else (selected[0] if selected else '')
        path = self.folder_tree.paths.get(iid)
        if path is not None and self.right_click_menu_var.get() != 'explorer':
            add_scaled_cascade(menu, tr('Version Control'), self.vcs_actions.build_menu(menu, tree_path=path))
        menu.entryconfigure(tr('Refresh'), command=self.refresh)
        self.header_popup.show_at(max(event.x_root, self.folder_tree.winfo_rootx()+15),
                                 max(event.y_root, self.folder_tree.winfo_rooty()+25), menu)
        return 'break'

    def apply_panel_count(self, save: bool = True) -> None:
        count = max(1, min(4, int(self.panel_count_var.get())))
        self.panel_count_var.set(count)
        if not hasattr(self, "split"):
            return
        if count == 1:
            if not self._single_layout: self._set_compare_target(None)
            self._single_layout = True
            for tabs in self.panel_tabs:
                tabs.bar.pack_forget();tabs.redraw()
            self.single_tabs.pack(fill='x', padx=5, before=self.split)
            self._sync_single_workspace()
            self.update_idletasks(); self._place_tree_sash()
        else:
            self._single_layout = False
            self._multi_panel_count = count
            if hasattr(self, 'single_tabs'): self.single_tabs.pack_forget()
            for item in self.split.panes(): self.split.forget(item)
            for index, tabs in enumerate(self.panel_tabs):
                tabs.bar.pack(fill='x', side='top', before=tabs.current())
                tabs.redraw()
                if index < count: self.split.add(tabs, weight=1)
        if self.active is None or self._tabs_for(self.active) not in self.visible_panel_tabs():
            self.set_active(self.panel_tabs[0].current())
        else:
            self.set_active(self.active)
        for pane in self.visible_panes():
            pane.restore_listing()
        self.update_idletasks()
        if count > 1:
            self._place_tree_sash()
        self._schedule_auto_font_size(delay=0)
        if save:
            self.save_config()

    def apply_ui_language(self) -> None:
        # Run after the menu command returns so rebuilding the header does not
        # destroy the menu while Tk is still dispatching its callback.
        self.after_idle(self._apply_ui_language_now)

    def _apply_ui_language_now(self) -> None:
        language = self.ui_language_var.get()
        old_language = get_language()
        if language == old_language:
            return
        focused = self.focus_get()
        set_language(language)
        self._build_menu()
        self._rebuild_zoom_menu()
        if self._tray_icon is not None:
            self._tray_icon.update(open_label=tr("Open PFC"),
                                   auto_start_label=tr("Auto Start when boot"),
                                   exit_label=tr("Exit PFC"))
        for button, hotkey, label in self.action_buttons:
            button.configure(text=f"{hotkey} {tr(label)}".rstrip())
        self.action_bar.localize()
        self.vcs_actions.context = None
        self.vcs_actions.request()
        self.update_rename_action()
        self.update_transfer_actions()
        for pane in self.all_panes():
            pane.apply_language()
        self.folder_tree.caption.configure(text=tr('Folders'))
        self.folder_tree.expand_all_button.configure(text=tr('Expand All'))
        self.folder_tree.tree.item(self.folder_tree.pc, text=tr('This PC'))
        for window in (self.preview_window, self.search_window,
                       self.compare_window, self.multi_rename_window,
                       self.space_analyzer_window):
            if window is not None and window.winfo_exists() and hasattr(window, "apply_language"):
                window.apply_language(old_language)
        if self.version_window is not None and self.version_window.winfo_exists():
            self._render_version_window()
        if self._clipboard_job is not None:
            self.after_cancel(self._clipboard_job)
            self._clipboard_job = None
        self._clipboard_visual_key = None
        self._update_clipboard_summary()
        self.save_config()

        def restore_focus():
            try:
                target = focused if focused is not None and focused.winfo_exists() else self.active.tree
                target.focus_set()
            except tk.TclError:
                self.active.tree.focus_set()
        self.after_idle(restore_focus)

    def visible_panes(self) -> list[FilePane]:
        return [tabs.current() for tabs in self.visible_panel_tabs()]

    def all_panes(self) -> list[FilePane]:
        return [pane for tabs in self.panel_tabs for pane in tabs.panes()]

    def panes(self) -> tuple[FilePane, FilePane]:
        tabs_list = self.visible_panel_tabs()
        source = self.active or tabs_list[0].current()
        source_tabs = self._tabs_for(source)
        if source_tabs not in tabs_list:
            source_tabs = tabs_list[0]; source = source_tabs.current()
        index = tabs_list.index(source_tabs)
        target_index = transfer_target_index(index, len(tabs_list))
        return source, tabs_list[target_index].current()

    def _tabs_for(self, pane: FilePane) -> PaneTabs:
        for tabs in self.panel_tabs:
            if pane in tabs.panes():
                return tabs
        return self.left_tabs

    def _tab_drop_target_at(self, source_tabs: PaneTabs, x_root: int, y_root: int):
        for target_tabs in self.visible_panel_tabs():
            if target_tabs is source_tabs:
                continue
            position = target_tabs.insertion_index_at(x_root, y_root)
            if position is not None:
                return target_tabs, position
        return None

    def _clear_tab_drag_target(self) -> None:
        if self._tab_drag_target is None:
            return
        target_tabs, _position = self._tab_drag_target
        try:
            target_tabs.set_drop_position(None)
            target_tabs.bar.configure(cursor="")
        except tk.TclError:
            pass
        self._tab_drag_target = None

    def _show_tab_drag_target(self, target) -> None:
        if self._tab_drag_target == target:
            return
        self._clear_tab_drag_target()
        if target is not None:
            target_tabs, position = target
            target_tabs.set_drop_position(position)
            target_tabs.bar.configure(cursor="hand2")
            self._tab_drag_target = target

    @staticmethod
    def _copy_tab_view(source: FilePane, target: FilePane) -> None:
        selected = source.selected_paths()
        target.tab_group = source.tab_group
        target.history = list(source.history)
        target.folder_selections = dict(source.folder_selections)
        target.sort_column = source.sort_column
        target.reverse = source.reverse
        target.mix_sorting = source.mix_sorting
        target.show_hidden = source.show_hidden
        target.show_system = source.show_system
        target.show_extensions = source.show_extensions
        target.set_quick_filter(source.quick_filter_var.get())
        for column in target.all_sort_columns:
            marker = (" ▼" if target.reverse else " ▲") if column == target.sort_column else ""
            target.tree.heading("#0" if column == "name" else column,
                                text=target.heading_labels[column] + marker)
        target.refresh()
        selected_keys = {str(path) for path in selected}
        rows = [iid for iid in target.tree.get_children()
                if target.tree.item(iid, "tags") and target.tree.item(iid, "tags")[0] in selected_keys]
        if rows:
            target.tree.selection_set(rows)
            target.tree.focus(rows[0])
            target.tree.see(rows[0])

    def _move_tab_to_panel(self, source_tabs: PaneTabs, pane: FilePane,
                           target_tabs: PaneTabs, position: int) -> bool:
        if source_tabs is target_tabs or len(source_tabs.tabs()) <= 1:
            return False
        color = source_tabs._colors.get(pane, "default")
        lock_mode, locked_path = pane.lock_mode, pane.locked_path
        archive_path = None
        archive_relative = None
        locked_relative = None
        if pane.archive_session is not None:
            archive_path = pane.archive_session.archive_path
            archive_relative = pane.archive_session.relative_path(pane.path)
            if (locked_path is not None and
                    pane.archive_session.contains(locked_path)):
                locked_relative = pane.archive_session.relative_path(locked_path)
        target = target_tabs.add_tab(
            archive_path.parent if archive_path is not None else pane.path,
            notify=False, position=position)
        if archive_path is not None:
            def restore_archive(opened: ArchiveSession) -> None:
                if archive_relative.parts:
                    target.navigate(opened.root / archive_relative, bypass_lock=True)
                if locked_relative is not None:
                    target.locked_path = opened.root / locked_relative
                target_tabs.set_lock(target, lock_mode, notify=False)
                self.save_config()
            self._open_special_file(target, archive_path, on_ready=restore_archive)
        self._copy_tab_view(pane, target)
        target.lock_mode = lock_mode
        if archive_path is not None and locked_relative is not None:
            target.locked_path = None
        else:
            target.locked_path = locked_path
        target_tabs.set_color(target, color, notify=False)
        target_tabs.set_lock(target, lock_mode, notify=False)
        source_tabs.forget(pane)
        self._discard_archive(pane)
        pane.destroy()
        target_tabs.select(target)
        self.set_active(target)
        target.focus_file_list()
        self.save_config()
        return True

    def _handle_tab_drag(self, action: str, source_tabs: PaneTabs,
                         pane: FilePane, event) -> bool:
        if action == "cancel":
            self._clear_tab_drag_target()
            return False
        target = self._tab_drop_target_at(source_tabs, event.x_root, event.y_root)
        if action == "motion":
            if len(source_tabs.tabs()) <= 1:
                target = None
            self._show_tab_drag_target(target)
            return target is not None and len(source_tabs.tabs()) > 1
        if action != "drop":
            return False
        self._clear_tab_drag_target()
        if target is None:
            return False
        target_tabs, position = target
        return self._move_tab_to_panel(source_tabs, pane, target_tabs, position)

    def _drop_target_at(self, x_root: int, y_root: int):
        for pane in self.visible_panes():
            tree = pane.tree
            if not tree.winfo_viewable():
                continue
            left, top = tree.winfo_rootx(), tree.winfo_rooty()
            if not (left <= x_root < left + tree.winfo_width() and
                    top <= y_root < top + tree.winfo_height()):
                continue
            iid = tree.identify_row(y_root - top)
            destination, folder_iid = pane.path, None
            if iid:
                tags = tree.item(iid, "tags")
                if tags:
                    candidate = Path(tags[0])
                    try:
                        if candidate.is_dir():
                            destination, folder_iid = candidate, iid
                    except OSError:
                        pass
            return pane, destination, folder_iid
        return None

    def _clear_drag_highlight(self) -> None:
        if self._drag_highlight is None:
            return
        pane, iid = self._drag_highlight
        try:
            tags = tuple(tag for tag in pane.tree.item(iid, "tags") if tag != "PFC_DROP_TARGET")
            pane.tree.item(iid, tags=tags)
        except tk.TclError:
            pass
        self._drag_highlight = None

    def _set_drag_highlight(self, pane: FilePane | None, iid: str | None) -> None:
        if self._drag_highlight == (pane, iid):
            return
        self._clear_drag_highlight()
        if pane is not None and iid:
            try:
                tags = tuple(pane.tree.item(iid, "tags"))
                pane.tree.item(iid, tags=(*tags, "PFC_DROP_TARGET"))
                self._drag_highlight = (pane, iid)
            except tk.TclError:
                pass

    def _create_drag_ghost(self) -> None:
        ghost = tk.Toplevel(self); ghost.overrideredirect(True)
        try: ghost.attributes("-topmost", True); ghost.attributes("-alpha", 0.92)
        except tk.TclError: pass
        label = tk.Label(ghost, justify="left", anchor="w", relief="solid", borderwidth=1,
                         padx=9, pady=6, wraplength=560,
                         font=tkfont.nametofont("TkDefaultFont"))
        label.pack()
        self._drag_ghost, self._drag_ghost_label = ghost, label

    def _update_internal_drag(self, event) -> None:
        if self._drag_state is None:
            return
        mode = "move" if event.state & 0x0001 else "copy"
        target = self._drop_target_at(event.x_root, event.y_root)
        self._drag_state["mode"], self._drag_state["target"] = mode, target
        self._set_drag_highlight(target[0], target[2]) if target else self._set_drag_highlight(None, None)
        count = len(self._drag_state["items"])
        item_text = (self._drag_state["items"][0].name if count == 1
                     else tr("{count} selected items", count=count))
        noop = bool(target and is_noop_drag_drop(self._drag_state["items"], target[1]))
        action = tr("Cancel") if noop else (tr("Move") if mode == "move" else tr("Copy"))
        destination = str(target[1]) if target else tr("Not a PFC drop target")
        color = "#e6e6e6" if noop else ("#ffd27a" if mode == "move" else
                                         ("#a9dcff" if target else "#e6e6e6"))
        self._drag_ghost_label.configure(text=f"{action}: {item_text}\n→ {destination}",
                                         background=color, foreground="#10202c")
        self._drag_ghost.geometry(f"+{event.x_root + 16}+{event.y_root + 18}")

    def _finish_internal_drag(self) -> None:
        self._clear_drag_highlight()
        if self._drag_state is not None:
            try: self._drag_state["source"].tree.configure(cursor="")
            except tk.TclError: pass
        if self._drag_ghost is not None:
            try: self._drag_ghost.destroy()
            except tk.TclError: pass
        self._drag_ghost = None

    def _handle_internal_drag(self, action: str, pane: FilePane, event) -> None:
        if action == "virtual_drop":
            paths = [Path(path) for path in event["paths"] if Path(path).exists()]
            target = self._drop_target_at(event["x_root"], event["y_root"])
            target_pane, destination = (target[0], target[1]) if target else (pane, pane.path)
            if paths:
                self._execute_transfer("Copy Office attachment", copy_items, paths,
                                       destination, confirm=False, allow_retry=False)
            failures = event.get("failures", [])
            if failures:
                result = OperationResult(failures=[
                    OperationFailure(Path(name), destination, message)
                    for name, message in failures])
                self._show_operation_result("Office attachment drop", result)
            self.set_active(target_pane); target_pane.focus_file_list()
            return
        if action == "external_drop":
            paths = [Path(path) for path in event["paths"] if Path(path).exists()]
            if not paths:
                return
            target = self._drop_target_at(event["x_root"], event["y_root"])
            target_pane, destination = (target[0], target[1]) if target else (pane, pane.path)
            if is_noop_drag_drop(paths, destination):
                return
            move = bool(event["move"])
            self._execute_transfer("Explorer Drag Move" if move else "Explorer Drag Copy",
                                   move_items if move else copy_items,
                                   paths, destination, confirm=False)
            self.set_active(target_pane); target_pane.focus_file_list()
            return
        if action == "start":
            items = pane.selected_paths()
            if not items:
                return
            self._drag_state = {"source": pane, "items": items, "mode": "copy", "target": None}
            pane.tree.configure(cursor="fleur"); self._create_drag_ghost(); self._update_internal_drag(event)
            return
        if action == "motion":
            if (self._drag_state is not None and
                    not point_belongs_to_process(event.x_root, event.y_root)):
                state = self._drag_state
                self._finish_internal_drag(); self._drag_state = None
                try:
                    effect = start_shell_drag(pane.tree.winfo_id(), state["items"])
                    if effect in {DROPEFFECT_COPY, DROPEFFECT_MOVE}:
                        self.after(250, self.refresh)
                except OSError as exc:
                    messagebox.showerror(tr("Explorer drag failed"), str(exc), parent=self)
                finally:
                    # The native Shell loop consumes mouse-up (or Escape), so
                    # Tk may never deliver ButtonRelease to the source pane.
                    pane._drag_release(event)
                return
            self._update_internal_drag(event); return
        if action == "cancel":
            self._finish_internal_drag(); self._drag_state = None
            pane._drag_release(event)
            return
        if action != "drop" or self._drag_state is None:
            return
        self._update_internal_drag(event)
        state = self._drag_state
        target = state["target"]
        self._finish_internal_drag(); self._drag_state = None
        if target is None:
            return
        target_pane, destination, _iid = target
        if is_noop_drag_drop(state["items"], destination):
            return
        move = state["mode"] == "move"
        self._execute_transfer("Drag Move" if move else "Drag Copy",
                               move_items if move else copy_items,
                               state["items"], destination, confirm=False)
        self.set_active(target_pane); target_pane.focus_file_list()

    def _build_panel_context_menu(self,pane: FilePane) -> tk.Menu:
        """Background settings, never operations on an old file selection."""
        self.set_active(pane)
        old=getattr(self,'panel_context_menu',None)
        if old is not None:old.destroy()
        menu=tk.Menu(self,tearoff=False,font='TkMenuFont')
        self.panel_context_menu=menu
        modes=tk.Menu(menu,tearoff=False,font='TkMenuFont')
        menu._mode_var=selected=tk.StringVar(self,value=pane.view_mode)
        for value,label in (('list','List'),('folder','Folder tree'),('file','File tree')):
            add_scaled_radiobutton(modes,tr(label),value,selected,
                                   command=lambda value=value:pane.set_view_mode(value))
        add_scaled_cascade(menu,tr('Panel View'),modes)
        add_scaled_cascade(menu,tr('File Columns'),self.columns_menu)
        menu.add_command(label=tr('Refresh'),accelerator='Ctrl+R',command=pane.refresh)
        menu.add_separator()
        for label,submenu in (('Panel Counts',self.panel_counts_menu),
                              ('Right Click Menu',self.right_click_menu),
                              ('Font Size',self.font_size_menu),('Color Scheme',self.color_scheme_menu)):
            add_scaled_cascade(menu,tr(label),submenu)
        menu.add_command(label=tr('Workspaces')+'…', command=self.show_workspace_picker)
        return menu

    def show_panel_context_menu(self,pane,x,y):
        self.header_popup.close_all()
        menu=self._build_panel_context_menu(pane)
        self.header_popup.show_at(x,y,menu)
        return 'break'

    def _build_file_context_menu(self, pane: FilePane, clicked: Path) -> tk.Menu:
        self.set_active(pane)
        items = pane.selected_paths()
        single = len(items) == 1
        clicked_folder = clicked.is_dir()
        source, target = self.panes()
        source_items = source.selected_paths()
        target_items = target.selected_paths()
        can_compare = len(items) in {1, 2} or self.compare_target is not None
        old_menu = getattr(self, "file_context_menu", None)
        if old_menu is not None:
            try: old_menu.destroy()
            except tk.TclError: pass
        menu = tk.Menu(self, tearoff=False, font=tkfont.nametofont("TkMenuFont"))
        self.file_context_menu = menu
        menu.bind("<Unmap>", pane.name_marquee.request, add="+")
        normal_if = lambda condition: "normal" if condition else "disabled"
        menu.add_command(label=tr("Open / Enter Folder"), accelerator="Enter",
                         state=normal_if(single), command=pane.open_selected)
        menu.add_command(label=tr("Open Folder in New Tab"), state=normal_if(single and clicked_folder),
                         command=lambda: self._open_folder_in_new_tab(pane, clicked))
        menu.add_command(label=tr("Preview"), accelerator="F3",
                         state=normal_if(single and clicked.is_file()), command=self.preview)
        add_scaled_cascade(menu, tr('Version Control'), self.vcs_actions.build_menu(menu, pane, clicked))
        menu.add_separator()
        menu.add_command(label=tr("Copy to Clipboard"), accelerator="Ctrl+C", command=self.clipboard_copy)
        menu.add_command(label=tr("Cut to Clipboard"), accelerator="Ctrl+X", command=self.clipboard_cut)
        paste_destination = clicked if clicked_folder else pane.path
        paste_label = tr("Paste into This Folder") if clicked_folder else tr("Paste into Current Folder")
        menu.add_command(label=paste_label, accelerator="Ctrl+V",
                         command=lambda target=paste_destination: self._clipboard_paste_to(target))
        menu.add_separator()
        menu.add_command(label=tr('Copy to…' if self.panel_count_var.get() == 1 else 'Copy to Target Panel'), accelerator="F5", command=self.copy)
        menu.add_command(label=tr('Move to…' if self.panel_count_var.get() == 1 else 'Move to Target Panel'), accelerator="F6", command=self.move)
        menu.add_separator()
        menu.add_command(label=tr("Rename"), accelerator="F2",
                         state=normal_if(single), command=self.rename)
        menu.add_command(label=tr("Multi-Rename"),
                         state=normal_if(len(items) > 1), command=self.multi_rename)

        analyze = tk.Menu(menu, tearoff=False, font=tkfont.nametofont("TkMenuFont"))
        analyze.add_command(label=tr("Compare"), accelerator="F9",
                            state=normal_if(can_compare), command=self.compare_selected)
        analyze.add_command(label=tr("Folder Space Analyzer"),
                            command=lambda path=(clicked if clicked_folder else clicked.parent):
                                self.show_space_analyzer(path))
        analyze.add_separator()
        analyze.add_command(label=tr("Compress to ZIP"),
                            state=normal_if(bool(items)), command=self.compress_selected)
        archive_selected = single and is_browsable_archive(clicked)
        extract_label = (tr("Extract Here (counting…)") if archive_selected else tr("Extract Here"))
        analyze.add_command(label=extract_label, state=normal_if(archive_selected),
                            command=lambda path=clicked: self.extract_archive(path, clicked.parent))
        extract_here_index = analyze.index("end")
        analyze.add_command(label=tr("Extract to Folder"), state=normal_if(archive_selected),
                            command=lambda path=clicked:
                                self.extract_archive(path, clicked.parent / clicked.stem))
        if archive_selected:
            self._load_archive_menu_count(analyze, extract_here_index, clicked)
        menu.add_cascade(label=tr("Analyze & Archive"), menu=analyze)

        more = tk.Menu(menu, tearoff=False, font=tkfont.nametofont("TkMenuFont"))
        more.add_command(label=tr("Run as Admin"),
                         state=normal_if(single and self._can_run_as_admin(clicked)),
                         command=lambda path=clicked: self.run_as_admin(path))
        more.add_command(label=tr("Create Shortcut & Send to Clipboard"),
                         state=normal_if(bool(items)), command=self.create_shortcuts_to_clipboard)
        more.add_separator()
        more.add_command(label=tr("CMD"), state=normal_if(os.name == "nt"),
                         command=lambda path=(clicked if clicked_folder else clicked.parent):
                             self.open_terminal(path, "cmd"))
        more.add_command(label=tr("PowerShell"), state=normal_if(os.name == "nt"),
                         command=lambda path=(clicked if clicked_folder else clicked.parent):
                             self.open_terminal(path, "powershell"))
        more.add_separator()
        more.add_command(label=tr("Copy Path"), accelerator="F11", command=self.copy_paths)
        menu.add_cascade(label=tr("More Actions"), menu=more)
        menu.add_separator()
        menu.add_command(label=tr("Delete"), accelerator="Del", command=self.delete_hotkey)
        menu.add_command(label=tr("Permanent Delete"), accelerator="Shift+Del",
                         command=lambda: self.delete_hotkey(permanent=True))
        descriptions = {
            "Open / Enter Folder": "Open the selected file or enter the selected folder.",
            "Open Folder in New Tab": "Open this folder in a new tab beside the current tab.",
            "Run as Admin": "Launch the selected supported file with administrator privileges.",
            "Preview": "Open the selected file in PFC Preview.",
            "Compare": "Compare the active and next panel, or two selected items.",
            "Folder Space Analyzer": "Visualize folder usage by size and locate items in PFC.",
            "Analyze & Archive": "Compare, inspect folder size, compress, or extract selected items.",
            "More Actions": "Open administrative, terminal, shortcut, and path actions.",
            "Create Shortcut & Send to Clipboard":
                "Create shortcuts beside the selected items and cut them to the clipboard.",
            "CMD": "Open Command Prompt in this folder.",
            "PowerShell": "Open PowerShell in this folder.",
            "Copy to Clipboard": "Copy selected items for PFC or File Explorer.",
            "Cut to Clipboard": "Cut selected items for PFC or File Explorer.",
            "Paste into This Folder": "Paste clipboard items directly into the clicked folder.",
            "Paste into Current Folder": "Paste clipboard items into the current panel folder.",
            "Copy to Target Panel": "Copy selected items to the destination shown on F5.",
            "Move to Target Panel": "Move selected items to the destination shown on F6.",
            "Rename": "Rename the selected item.",
            "Multi-Rename": "Preview and rename all selected items.",
            "Copy Path": "Copy all selected full paths as text.",
            "Delete": "Delete using the configured Recycle Bin policy.",
            "Permanent Delete": "Permanently delete after a warning.",
        }
        descriptions = {tr(label): tr(help_text) for label, help_text in descriptions.items()}
        self._file_context_tooltip = MenuToolTip(menu, descriptions)
        self._file_analyze_tooltip = MenuToolTip(analyze, descriptions)
        self._file_more_tooltip = MenuToolTip(more, descriptions)
        return menu

    def _load_archive_menu_count(self, menu: tk.Menu, index: int, archive_path: Path) -> None:
        """Populate archive counts without delaying the context menu opening."""
        results = queue.Queue()

        def worker():
            try:
                results.put(archive_item_counts(archive_path))
            except (OSError, ValueError, zipfile.BadZipFile):
                results.put(None)

        def poll():
            try:
                result = results.get_nowait()
            except queue.Empty:
                if menu.winfo_exists():
                    self.after(50, poll)
                return
            try:
                if result is None:
                    menu.entryconfigure(index, label=tr("Extract Here"))
                    return
                folders, files = result
                menu.entryconfigure(
                    index,
                    label=tr("Extract Here (root: {folders} folders, {files} files)",
                             folders=folders, files=files))
                if folders > 1 or files > 1:
                    emphasis = tkfont.Font(font=tkfont.nametofont("TkMenuFont"))
                    emphasis.configure(weight="bold")
                    menu._pfc_extract_count_font = emphasis
                    menu.entryconfigure(index, foreground="#c41414", font=emphasis)
            except tk.TclError:
                pass

        threading.Thread(target=worker, name="PFC-Archive-Count", daemon=True).start()
        self.after(50, poll)

    def _run_progress_operation(self, title: str, work, done) -> None:
        window = tk.Toplevel(self)
        if not hasattr(self,'_progress_operations'):self._progress_operations=set()
        self._progress_operations.add(window)
        window.title(tr(title)); window.transient(self)
        window.resizable(True, True); window.protocol("WM_DELETE_WINDOW", lambda: None)
        frame = ttk.Frame(window, padding=16); frame.pack(fill="both", expand=True)
        heading=ttk.Label(frame,text=tr(title),anchor='w');heading.pack(fill='x',pady=(0,8))
        eta_label=ttk.Label(frame,text=tr('Preparing…'),anchor='w')
        eta_label.pack(side='bottom',fill='x',pady=(6,0))
        progress = ttk.Progressbar(frame, mode="indeterminate", maximum=100, value=0, length=360)
        progress.pack(fill="x")
        details=ttk.Frame(frame);details.pack(fill='both',expand=True,pady=(6,0))
        detail_scroll=ttk.Scrollbar(details);detail_scroll.pack(side='right',fill='y')
        detail_text=tk.Text(details,font='TkDefaultFont',height=2,wrap='word',borderwidth=0,
            highlightthickness=0,background=self.palette['window'],foreground=self.palette['text'],
            yscrollcommand=detail_scroll.set,state='disabled')
        detail_text.pack(fill='both',expand=True);detail_scroll.configure(command=detail_text.yview)
        def wrap_progress(event):
            if event.widget is window:
                for label in (heading,eta_label):label.configure(wraplength=max(100,event.width-36))
        window.bind('<Configure>',wrap_progress)
        work_area=popup_work_area(self);line=tkfont.nametofont('TkDefaultFont').metrics('linespace')
        width=min(round(640*max(1,line/20)),work_area[2]-work_area[0]-48)
        height=min(max(220,line*8+70),work_area[3]-work_area[1]-64)
        window.geometry(f'{width}x{height}');window.minsize(min(width,360),min(height,200))
        window.update_idletasks()
        position_popup_in_work_area(window,self,work_area);window.lift();window.focus_force()
        results = queue.Queue(); started = time.monotonic(); progress.start(12)
        progress_lock=threading.Lock();latest_progress=None

        def report(completed: int, total: int, detail: str = "") -> None:
            nonlocal latest_progress
            # Intermediate progress is replaceable; terminal results are not.
            # A fast recursive operation must not enqueue thousands of redraws
            # or make Tk drain an unbounded queue before handling input.
            with progress_lock:latest_progress=(max(0,completed),max(0,total),detail)

        def runner():
            try:
                accepts_progress = bool(inspect.signature(work).parameters)
                results.put(("result", True, work(report) if accepts_progress else work()))
            except BaseException as exc:
                self.debug_log.exception('operation.worker.failed', exc)
                results.put(("result", False, exc))

        worker = threading.Thread(target=runner, daemon=True, name=f"PFC-{title}")
        worker.start()

        finished = False; target_percent = 0.0
        def finish_window():
            nonlocal finished
            if finished:
                return
            finished = True
            self._progress_operations.discard(window)
            try: progress.stop()
            except tk.TclError: pass
            try:
                if window.winfo_exists(): window.destroy()
            except tk.TclError:
                pass

        def poll():
            nonlocal target_percent, latest_progress
            result = None
            with progress_lock:
                update=latest_progress;latest_progress=None
            if update is not None:
                completed,total,detail=update
                if total>0:
                    if str(progress.cget('mode'))=='indeterminate':
                        progress.stop();progress.configure(mode='determinate',value=0)
                    target_percent=max(target_percent,min(99.0,completed*100/total))
                    progress.configure(value=target_percent)
                if detail:
                    detail_text.configure(state='normal');detail_text.delete('1.0','end')
                    detail_text.insert('1.0',detail);detail_text.configure(state='disabled')
            try:result=results.get_nowait()
            except queue.Empty:pass
            if target_percent>0:
                elapsed = max(.001, time.monotonic() - started)
                if target_percent >= 1:
                    remaining = max(0, round(elapsed * (100 - target_percent) / target_percent))
                    eta_label.configure(text=tr("Estimated time remaining: {minutes:02d} minutes {seconds:02d} seconds",
                                                minutes=remaining // 60, seconds=remaining % 60))
            if result is None:
                if not worker.is_alive() and results.empty():
                    finish_window()
                    messagebox.showerror(tr(title), tr("The operation ended without a result."),
                                         parent=self)
                elif self.winfo_exists():
                    self.after(50, poll)
                return
            _kind, success, payload = result
            progress.configure(value=100); eta_label.configure(
                text=tr("Estimated time remaining: 00 minutes 00 seconds"))
            finish_window()
            if success:
                try:
                    done(payload)
                except Exception as exc:
                    messagebox.showerror(tr(title), str(exc), parent=self)
            else:
                error_title = {"Compressing…": "Compression failed",
                               "Extracting…": "Extraction failed",
                               "Checking for updates…": "Update check failed"}.get(title, title)
                messagebox.showerror(tr(error_title), str(payload), parent=self)

        self.after(50, poll)

    def create_shortcuts_to_clipboard(self) -> None:
        source, _target = self.panes()
        items = source.selected_paths()
        if not items:
            return
        created = []
        try:
            for item in items:
                created.append(create_shortcut_file(item, shortcut_path_for(item, source.path)))
            set_file_clipboard(created, cut=True)
            source.refresh()
            shortcut_paths = {str(shortcut) for shortcut in created}
            shortcut_iids = [iid for iid in source.tree.get_children()
                             if source.tree.item(iid, "tags") and
                             source.tree.item(iid, "tags")[0] in shortcut_paths]
            if shortcut_iids:
                source.tree.selection_set(shortcut_iids)
                source.tree.focus(shortcut_iids[0])
                source.tree.see(shortcut_iids[0])
            self._clipboard_visual_key = None
            self._update_clipboard_summary()
        except (OSError, subprocess.SubprocessError, MemoryError) as exc:
            for shortcut in created:
                try: shortcut.unlink()
                except OSError: pass
            messagebox.showerror(tr("Create shortcut failed"), str(exc), parent=self)

    def compress_selected(self) -> None:
        source, _target = self.panes()
        items = source.selected_paths()
        if not items:
            return
        stem = items[0].stem if len(items) == 1 else tr("Archive")
        target = source.path / f"{stem}.zip"
        number = 2
        while target.exists():
            target = source.path / f"{stem} ({number}).zip"; number += 1
        def finished(_result):
            source.refresh(); source.select_path(target); source.focus_file_list()
            self._commit_archive_changes([target])
        self._run_progress_operation("Compressing…",
                                     lambda progress: create_zip_archive(items, target, progress), finished)

    def extract_archive(self, archive_path: Path, destination: Path) -> None:
        def finished(_result):
            self.refresh()
            source = self.panes()[0]
            if destination.parent == source.path:
                source.select_path(destination)
            self._commit_archive_changes([destination])
        self._run_progress_operation("Extracting…",
                                     lambda progress: extract_archive_to(archive_path, destination, progress),
                                     finished)

    def open_terminal(self, folder: Path, kind: str) -> None:
        folder = Path(folder)
        try:
            flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
            if kind == "powershell":
                command = ["powershell.exe", "-NoExit", "-NoProfile", "-Command",
                           "Set-Location -LiteralPath $args[0]", str(folder)]
            else:
                command = ["cmd.exe", "/K", f'cd /d "{folder}"']
            subprocess.Popen(command, cwd=folder, creationflags=flags)
        except OSError as exc:
            messagebox.showerror(tr("Open terminal failed"), str(exc), parent=self)

    def _show_file_context_menu(self, pane: FilePane, clicked: Path,
                                x_root: int, y_root: int) -> None:
        menu = self._build_file_context_menu(pane, clicked)
        try:
            menu.tk_popup(int(x_root), int(y_root))
        finally:
            menu.grab_release()

    def _show_native_context_menu(self, pane: FilePane, clicked: Path,
                                  x_root: int, y_root: int) -> None:
        """Route right-click to Explorer; virtual archive items use PFC's menu."""
        if os.name != "nt" or pane.archive_session is not None:
            self._show_file_context_menu(pane, clicked, x_root, y_root)
            return
        items = pane.selected_paths()
        if not items:
            return
        try:
            show_shell_context_menu(self.winfo_id(), items, x_root, y_root)
        except OSError as exc:
            messagebox.showerror(tr("Explorer Menu"), str(exc), parent=self)
        finally:
            pane.focus_file_list()

    def show_explorer_menu(self) -> str:
        """Compatibility entry point; F8 now opens version control, not Explorer."""
        pane = self.panes()[0]
        if pane.archive_session is not None:
            messagebox.showinfo(
                tr("Explorer Menu"),
                tr("Explorer Menu is available for local files and folders, not archive workspaces."),
                parent=self)
            return "break"
        items = pane.selected_paths()
        if not items:
            messagebox.showinfo(tr("Explorer Menu"), tr("Select one or more files or folders first."),
                                parent=self)
            return "break"
        focused = pane.tree.focus()
        bounds = pane.tree.bbox(focused) if focused else ()
        if bounds:
            x, y, width, height = bounds
            x_root = pane.tree.winfo_rootx() + max(12, x + min(width // 2, 80))
            y_root = pane.tree.winfo_rooty() + y + height
        else:
            x_root, y_root = pane.tree.winfo_rootx() + 24, pane.tree.winfo_rooty() + 24
        self._show_native_context_menu(pane, items[0], x_root, y_root)
        return "break"

    def _open_folder_in_new_tab(self, pane: FilePane, path: Path) -> None:
        path, selected_file = navigation_destination(path)
        target_tabs = self.left_tabs if self.panel_count_var.get() == 1 else self._tabs_for(pane)
        if path.is_dir():
            session = pane.archive_session
            if session is None or not session.contains(path):
                self.active = target_tabs.add_tab(path)
                if selected_file is not None:
                    self.active.select_path(selected_file)
                    self.active.focus_file_list()
                return
            # A bare temp path loses the archive's logical parent. Each tab
            # needs its own session so closing one cannot invalidate another.
            relative = session.relative_path(path)
            selected_relative = session.relative_path(selected_file) if selected_file is not None else None
            target = target_tabs.add_tab(session.archive_path.parent)
            self.active = target

            def restore_relative(opened: ArchiveSession) -> None:
                if relative.parts and target.winfo_exists():
                    target.navigate(opened.root / relative, bypass_lock=True)
                if selected_relative is not None and target.winfo_exists():
                    target.select_path(opened.root / selected_relative)

            self._open_special_file(target, session.archive_path, on_ready=restore_relative)

    @staticmethod
    def _can_run_as_admin(path: Path) -> bool:
        return (os.name == "nt" and path.is_file() and
                path.suffix.casefold() in {
                    ".exe", ".com", ".msi", ".bat", ".cmd", ".ps1", ".py", ".pyw"
                })

    def run_as_admin(self, path: Path | None = None) -> None:
        if path is None:
            items = self.panes()[0].selected_paths()
            path = items[0] if len(items) == 1 else None
        if path is None or not self._can_run_as_admin(path):
            messagebox.showinfo(
                tr("Run as Admin"),
                tr("Select one supported executable or script on Windows."),
                parent=self)
            return
        executable, parameters = admin_launch_spec(path)
        result = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", executable, parameters, str(path.parent), 1)
        if result <= 32:
            messagebox.showerror(
                tr("Run as Admin"),
                tr("Windows could not start this item as administrator. Error {code}.",
                   code=result),
                parent=self)

    def show_space_analyzer(self, path: Path | None = None) -> None:
        source = self.panes()[0]
        target = Path(path or source.path)
        if not target.is_dir():
            target = target.parent
        if (self.space_analyzer_window is None or
                not self.space_analyzer_window.winfo_exists()):
            self.space_analyzer_window = SpaceAnalyzerWindow(
                self, target, self._locate_from_analyzer,
                self._remove_from_analyzer, self.palette)
            self.space_analyzer_window.apply_scale(
                self._font_scales.get(self.font_size_var.get(), 1.0))
        else:
            self.space_analyzer_window.show(target)

    def _locate_from_analyzer(self, path: Path) -> None:
        source = next(
            (pane for pane in self.all_panes()
             if pane.archive_session is not None and pane.archive_session.contains(path)),
            self.panes()[0])
        folder = path.parent if path.parent != path else path
        self.set_active(source)
        navigate = source.navigate if (source.archive_session is not None and
                                       source.archive_session.contains(folder)) else source.navigate_external
        if navigate(folder):
            source.select_path(path)
            source.focus_file_list()
            self.lift()

    def _remove_from_analyzer(self, path: Path, permanent: bool) -> bool:
        if not path.exists():
            return False
        analyzer = self.space_analyzer_window
        def rescan(success: bool) -> None:
            if (success and analyzer is not None and analyzer.winfo_exists()):
                analyzer.scan(Path(analyzer.path_var.get()), remember=False)
        self._execute_delete([path], permanent, after=rescan)
        return False

    def switch_tab(self, direction: int) -> str:
        source = self.active or self.left_tabs.current()
        tabs = self.single_tabs if self._single_layout else self._tabs_for(source)
        tab_ids = tabs.tabs()
        if tab_ids:
            index = (tabs.index(tabs.select()) + direction) % len(tab_ids)
            tabs.select(tab_ids[index])
            tabs.current().focus_file_list()
        return "break"

    def switch_panel(self) -> str:
        if self._single_layout:
            if self.focus_get() is self.folder_tree.tree: self.active.focus_file_list()
            else: self.folder_tree.tree.focus_set()
            return 'break'
        source, target = self.panes()
        self.set_active(target)
        target.focus_file_list()
        return "break"

    def focus_path(self) -> str:
        source = self.panes()[0]
        source.path_bar.begin_edit()
        return "break"

    def focus_files(self) -> str:
        if self._drag_state is not None:
            self._handle_internal_drag("cancel", self._drag_state["source"], None)
        source = self.panes()[0]
        source.focus_file_list()
        return "break"

    def move_selection(self, direction: int) -> str | None:
        source = self.panes()[0]
        if self.focus_get() is not source.tree:
            return None
        children = source.tree.get_children()
        if not children:
            return "break"
        selected = source.tree.selection()
        current = selected[0] if selected and selected[0] in children else source.tree.focus()
        try:
            index = children.index(current)
        except ValueError:
            index = 0
        target = children[max(0, min(index + direction, len(children) - 1))]
        source.tree.selection_set(target)
        source.tree.focus(target)
        source.tree.see(target)
        return "break"

    def show_help(self) -> str:
        existing = getattr(self, "help_window", None)
        if existing is not None and existing.winfo_exists():
            existing.lift()
            existing.focus_force()
            return "break"
        dialog = tk.Toplevel(self)
        self.help_window = dialog
        dialog.title(f"Python File Commander — {tr('Keyboard Guide')}")
        dialog.transient(self)
        dialog.resizable(False, False)
        body = ttk.Frame(dialog, padding=18)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text=tr("Keyboard shortcuts not shown on the bottom action bar"),
                  font=tkfont.nametofont("TkHeadingFont")).pack(anchor="w", pady=(0, 12))
        # The historical guide body ends with the old three-menu shortcut row.
        # Replace that row here so every locale stays aligned with the current header.
        guide = tr("Keyboard guide body").rsplit("\n", 1)[0] + "\n" + tr(
            "Alt+F / Alt+G / Alt+V / Alt+T / Alt+H  Open Files / Go / View / Tools / Help menu")
        ttk.Label(body, text=guide, justify="left").pack(anchor="w")
        button = ttk.Button(body, text=tr("OK"), command=dialog.destroy)
        button.pack(anchor="e", pady=(16, 0))
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        dialog.bind("<Return>", lambda _event: dialog.destroy())
        dialog.protocol("WM_DELETE_WINDOW", dialog.destroy)
        dialog.grab_set()
        button.focus_set()
        return "break"

    def show_header_menu(self, which: str) -> str:
        button, menu = {"files": (self.files_menu_button, self.files_menu),
                        "go": (self.go_menu_button, self.go_menu),
                        "view": (self.view_menu_button, self.view_menu),
                        "tools": (self.tools_menu_button, self.tools_menu),
                        "versions": (self.versions_menu_button, self.versions_menu)}[which]
        self.header_popup.show(button, menu)
        return "break"

    def version_series_notes(self, series: str) -> tuple[str, str]:
        items = [(version, date, notes) for version, date, notes in VERSION_HISTORY
                 if version.rsplit(".", 1)[0] + ".x" == series]
        title = f"Python File Commander — {tr('{series} Changes', series=series)}"
        body = "\n\n".join(f"{version} — {tr('Build')} {date}\n" +
                            "\n".join(f"• {tr(note)}" for note in notes)
                            for version, date, notes in items)
        return title, body or tr("No release notes available.")

    def show_version_series(self, series: str) -> None:
        self.version_window_series = series
        if self.version_window is None or not self.version_window.winfo_exists():
            dialog = tk.Toplevel(self)
            self.version_window = dialog
            dialog.transient(self)
            dialog.minsize(720, 500)
            width = max(720, min(1050, dialog.winfo_screenwidth() - 100))
            height = max(500, min(760, dialog.winfo_screenheight() - 140))
            dialog.geometry(f"{width}x{height}")
            dialog.protocol("WM_DELETE_WINDOW", dialog.destroy)
            dialog.bind("<Escape>", lambda _event: dialog.destroy())
            dialog.bind("<Control-w>", lambda _event: dialog.destroy())

            frame = ttk.Frame(dialog, padding=16)
            frame.pack(fill="both", expand=True)
            self.version_heading = ttk.Label(frame, font=tkfont.nametofont("TkHeadingFont"))
            self.version_heading.pack(anchor="w", pady=(0, 10))
            content = ttk.Frame(frame)
            content.pack(fill="both", expand=True)
            self.version_text = tk.Text(content, wrap="word", relief="solid", borderwidth=1,
                                        padx=14, pady=12, font=tkfont.nametofont("TkDefaultFont"),
                                        cursor="arrow", takefocus=True)
            scrollbar = ttk.Scrollbar(content, orient="vertical", command=self.version_text.yview)
            self.version_text.configure(yscrollcommand=scrollbar.set)
            self.version_text.pack(side="left", fill="both", expand=True)
            scrollbar.pack(side="right", fill="y")
            self.version_close_button = ttk.Button(frame, command=dialog.destroy)
            self.version_close_button.pack(anchor="e", pady=(12, 0))
        self._render_version_window()
        self.version_window.deiconify()
        self.version_window.lift()
        self.version_window.focus_force()
        self.version_text.focus_set()

    def _render_version_window(self) -> None:
        if (self.version_window is None or not self.version_window.winfo_exists() or
                self.version_window_series is None):
            return
        title, body = self.version_series_notes(self.version_window_series)
        self.version_window.title(title)
        self.version_heading.configure(text=tr("Version Change History"))
        self.version_close_button.configure(text=tr("Close"))
        position = self.version_text.yview()[0]
        self.version_text.configure(state="normal")
        self.version_text.delete("1.0", "end")
        self.version_text.insert("1.0", body)
        self.version_text.configure(state="disabled")
        self.version_text.yview_moveto(position)

    def _portable_script_path(self) -> Path:
        launched = Path(sys.argv[0]).resolve()
        if launched.name.casefold() == "pfc.py":
            return launched
        bundled = Path(__file__).resolve()
        if bundled.name.casefold() == "pfc.py":
            return bundled
        return bundled.parents[1] / "pfc.py"

    def _restart_updated_script(self, target: Path) -> None:
        executable = Path(sys.executable)
        environment = os.environ.copy()
        if os.name == "nt" and "pythonw" not in executable.name.casefold():
            gui_name = re.sub("^python", "pythonw", executable.name,
                              count=1, flags=re.IGNORECASE)
            gui_executable = executable.with_name(gui_name)
            if gui_executable.is_file():
                executable = gui_executable
                environment["PFC_PYTHONW"] = "1"
        subprocess.Popen([str(executable), str(target)], cwd=str(target.parent),
                         env=environment, close_fds=True)
        self.after(50, self.close_app)

    def check_update(self) -> None:
        def checked(result) -> None:
            remote_version, payload = result
            if version_key(remote_version) <= version_key(__version__):
                messagebox.showinfo(tr("Check Update"),
                                    tr("PFC is up to date (v{version}).", version=__version__),
                                    parent=self)
                return
            prompt = tr("Found newer ver {version}, proceed to Update?",
                        version=remote_version)
            if not messagebox.askyesno(tr("Check Update"), prompt, parent=self):
                return
            target = self._portable_script_path()
            try:
                replace_portable_script(target, payload)
                self._restart_updated_script(target)
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                messagebox.showerror(tr("Update failed"), str(exc), parent=self)

        self._run_progress_operation("Checking for updates…",
                                     lambda progress: fetch_pfc_update(progress=progress), checked)

    def show_yoda_note(self) -> None:
        body = (
            "Yoda is the advocate who helped bring this portable app into being.\n\n"
            "Please report any issues you encounter so they can be reviewed and improved.\n\n"
            "Use file operations carefully, especially Move, Replace, Safe Sync, and "
            "Permanent Delete."
        )
        messagebox.showinfo("Python File Commander — Yoda", body, parent=self)

    def _show_folder_menu(self, menu: tk.Menu, rebuild) -> str:
        rebuild()
        menu.tk_popup(self.go_menu_button.winfo_rootx(),
                      self.go_menu_button.winfo_rooty() + self.go_menu_button.winfo_height())
        return "break"

    def _rebuild_favorites_menu(self) -> None:
        menu = self.favorites_menu; menu.delete(0, "end")
        current = self.active.path
        normalized = os.path.normcase(str(current))
        existing = any(os.path.normcase(str(path)) == normalized for path in self.favorites)
        menu.add_command(label=tr("Remove Current Folder") if existing else tr("Add Current Folder"),
                         accelerator="Ctrl+D", command=self.toggle_favorite)
        if self.favorites:
            menu.add_separator()
            for path in self.favorites:
                menu.add_command(label=str(path), command=lambda target=path: self.navigate_to_folder(target))

    def _rebuild_recent_menu(self) -> None:
        menu = self.recent_menu; menu.delete(0, "end")
        if self.recent_folders:
            for path in self.recent_folders:
                menu.add_command(label=str(path), command=lambda target=path: self.navigate_to_folder(target))
            menu.add_separator()
            menu.add_command(label=tr("Clear Recent Folders"), command=self.clear_recent_folders)
        else:
            menu.add_command(label=tr("No recent folders"), state="disabled")

    def toggle_favorite(self) -> str:
        current = self.active.path
        normalized = os.path.normcase(str(current))
        remaining = [path for path in self.favorites if os.path.normcase(str(path)) != normalized]
        self.favorites = remaining if len(remaining) != len(self.favorites) else [current, *self.favorites]
        self.favorites = self._deduplicate_paths(self.favorites)
        self.save_config()
        return "break"

    def clear_recent_folders(self) -> None:
        self.recent_folders = []
        self.save_config(record_recent=False)

    def navigate_to_folder(self, path: Path) -> None:
        source = self.active
        if source.navigate(path):
            self._record_recent(source.path); source.focus_file_list(); self.save_config()

    def refresh(self) -> None:
        if self._single_layout: self.folder_tree.refresh()
        for pane in self.visible_panes():
            pane.refresh()

    def _open_special_file(self, pane: FilePane, item: Path, on_ready=None) -> bool:
        if not is_browsable_archive(item):
            return False
        if pane.archive_session is not None:
            messagebox.showinfo(
                tr("Archive"),
                tr("Leave the current archive before opening an archive stored inside it."),
                parent=self)
            return True
        if pane in self._archive_open_jobs:
            return True
        cancel_event = threading.Event()
        token = object()
        progress = tk.Toplevel(self)
        progress.title(tr("Opening Archive"))
        progress.resizable(False, False)
        progress.transient(self)
        body = ttk.Frame(progress, padding=16)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text=tr("Opening {name}…", name=item.name),
                  anchor="w").pack(fill="x")
        bar = ttk.Progressbar(body, mode="determinate", maximum=100, value=0, length=360)
        bar.pack(fill="x", pady=(12, 10))
        status = ttk.Label(body, text=tr("Estimated time remaining: calculating…"))
        status.pack(fill="x")

        def cancel_open():
            cancel_event.set()
            status.configure(text=tr("Cancelling…"))
            cancel_button.state(["disabled"])

        cancel_button = ttk.Button(body, text=tr("Cancel"), command=cancel_open)
        cancel_button.pack(anchor="e", pady=(10, 0))
        progress.protocol("WM_DELETE_WINDOW", cancel_open)
        progress.bind("<Escape>", lambda _event: cancel_open())
        progress.update_idletasks()
        x = self.winfo_rootx() + max(0, (self.winfo_width() - progress.winfo_width()) // 2)
        y = self.winfo_rooty() + max(0, (self.winfo_height() - progress.winfo_height()) // 3)
        progress.geometry(f"+{x}+{y}")
        progress.deiconify(); progress.lift(); progress.focus_force(); progress.update()
        self._archive_open_jobs[pane] = {
            "token": token, "cancel": cancel_event, "progress": progress, "bar": bar,
            "path": item, "on_ready": on_ready, "started": time.monotonic(), "status": status,
            "target_percent": 0.0, "displayed_percent": 0.0,
        }

        def worker():
            try:
                def report(completed, total, detail=""):
                    self._archive_open_messages.put(
                        (pane, token, "progress", (completed, total, detail)))
                value = ArchiveSession(item, cancel_event, report)
                result = ("done", value)
            except Exception as exc:
                result = ("error", exc)
            self._archive_open_messages.put((pane, token, *result))

        threading.Thread(target=worker, daemon=True).start()
        if self._archive_open_poll_job is None:
            self._archive_open_poll_job = self.after(80, self._poll_archive_open)
        return True

    def open_associated_file(self,path):
        if self._external_opens.job:
            window=self._external_open_window
            if window and window.winfo_exists():window.lift()
            return
        if not self._external_opens.start(path):
            messagebox.showerror(tr('Cannot open file'),tr('Open request failed. See Error / Warning log for details.'),parent=self)
            return
        window=tk.Toplevel(self);self._external_open_window=window
        owned_job=self._external_opens.job
        window.title(tr('Opening document'));window.transient(self)
        frame=ttk.Frame(window,padding=12);frame.pack(fill='both',expand=True)
        status=ttk.Label(frame,text=tr('Waiting for Windows / OneDrive…'),wraplength=460);status.pack(fill='x')
        ttk.Label(frame,text=tr('PFC remains usable. Online-only files may need a download.'),wraplength=460).pack(fill='x',pady=8)
        bar=ttk.Progressbar(frame,mode='indeterminate');bar.pack(fill='x');bar.start(60)
        def cancel():
            if self._external_opens.job is owned_job:self._external_opens.close()
            if self._external_open_poll is not None:
                self.after_cancel(self._external_open_poll);self._external_open_poll=None
            if window.winfo_exists():bar.stop();window.destroy()
        ttk.Button(frame,text=tr('Stop waiting'),command=cancel).pack(anchor='e',pady=(10,0))
        window.protocol('WM_DELETE_WINDOW',cancel)
        position_popup_in_work_area(window,self,popup_work_area(self))
        window._visibility=WindowVisibilityGuard(window,fit_to_monitor=True,role='Open document')
        def poll_open():
            self._external_open_poll=None
            if self._external_opens.job is not owned_job:return
            result=self._external_opens.poll()
            if result:
                if window.winfo_exists():bar.stop();window.destroy()
                if result['status']!='dispatched':
                    messagebox.showerror(tr('Cannot open file'),tr('Open request failed. See Error / Warning log for details.'),parent=self)
                return
            if self._external_opens.job:
                elapsed=time.monotonic()-self._external_opens.job['started']
                phase=self._external_opens.job['info']['phase']
                label={'read-availability':'Reading file availability…','shell-dispatch':'Waiting for Windows / OneDrive…',
                       'initialize-shell':'Preparing Windows Shell…'}.get(phase,'Preparing Windows Shell…')
                if window.winfo_exists():status.configure(text=tr(label)+f' {elapsed:.0f} s')
                self._external_open_poll=self.after(100,poll_open)
        self._external_open_poll=self.after(100,poll_open)

    def _poll_archive_open(self) -> None:
        self._archive_open_poll_job = None
        while True:
            try:
                pane, token, kind, value = self._archive_open_messages.get_nowait()
            except queue.Empty:
                break
            job = self._archive_open_jobs.get(pane)
            if job is None or job["token"] is not token:
                if kind == "done":
                    value.close()
                continue
            if kind == "progress":
                completed, total, _detail = value
                if total > 0:
                    job["target_percent"] = max(job["target_percent"],
                                                min(99.0, completed * 100 / total))
                continue
            self._archive_open_jobs.pop(pane, None)
            try:
                job["bar"].configure(value=100)
                job["progress"].destroy()
            except tk.TclError:
                pass
            if kind == "error":
                if not isinstance(value, ArchiveCancelled):
                    messagebox.showerror(tr("Cannot open archive"), str(value), parent=self)
                continue
            session = value
            if job["cancel"].is_set() or not pane.winfo_exists():
                session.close()
                continue
            pane.archive_session = session
            self._archive_sessions.append(session)
            pane.navigate(session.root, bypass_lock=True)
            callback = job.get("on_ready")
            if callback is not None:
                callback(session)
            pane.focus_file_list()
        if self._archive_open_jobs and self.winfo_exists():
            for job in self._archive_open_jobs.values():
                target = job["target_percent"]
                shown = job["displayed_percent"]
                if shown < target:
                    shown = min(target, shown + min(5, max(1, target - shown)))
                    job["displayed_percent"] = shown
                    job["bar"].configure(value=shown)
                if shown >= 1:
                    elapsed = max(.001, time.monotonic() - job["started"])
                    remaining = max(0, round(elapsed * (100 - shown) / shown))
                    job["status"].configure(text=tr(
                        "Estimated time remaining: {minutes:02d} minutes {seconds:02d} seconds",
                        minutes=remaining // 60, seconds=remaining % 60))
            self._archive_open_poll_job = self.after(80, self._poll_archive_open)

    def _close_archive_session(self, session: ArchiveSession, retries: int = 3) -> None:
        try:
            session.close()
        except OSError as exc:
            # Windows previewers/scanners can temporarily hold extracted files.
            # Keep ownership until cleanup succeeds; never interrupt navigation.
            if retries:
                self.after(1000, lambda: self._close_archive_session(session, retries - 1))
            else:
                logging.warning("Archive temporary cleanup deferred until exit: %s", exc)
            return
        if session in self._archive_sessions:
            self._archive_sessions.remove(session)

    def _discard_archive(self, pane: FilePane) -> None:
        job = self._archive_open_jobs.get(pane)
        if job is not None:
            job["cancel"].set()
        session = pane.archive_session
        if session is None:
            return
        pane.archive_session = None
        self._close_archive_session(session)

    def _exit_archive(self, pane: FilePane) -> bool:
        session = pane.archive_session
        if session is None:
            return False
        archive_path = session.archive_path
        destination = nearest_accessible_folder(archive_path.parent)
        pane.archive_session = None
        try:
            navigated = pane.navigate(destination, bypass_lock=True)
        except Exception:
            pane.archive_session = session
            raise
        if not navigated:
            pane.archive_session = session
            return True  # Consume Up: never fall through into the temp parent.
        pane.select_path(archive_path)
        pane.focus_file_list()
        self._close_archive_session(session)
        return True

    def _archive_sessions_for_paths(self, paths) -> list[ArchiveSession]:
        sessions = []
        for session in self._archive_sessions:
            if any(session.contains(Path(path)) for path in paths):
                sessions.append(session)
        return sessions

    def _commit_archive_changes(self, paths) -> bool:
        sessions = self._archive_sessions_for_paths(paths)
        for session in sessions:
            try:
                session.commit()
            except OSError as exc:
                messagebox.showerror(
                    tr("Archive update failed"),
                    f"{session.archive_path}\n\n{exc}", parent=self)
                return False
        for pane in self.all_panes():
            if pane.archive_session in sessions:
                pane.refresh()
        return True

    def open(self) -> None:
        self.panes()[0].open_selected()

    def enter_folder(self) -> str | None:
        source = self.panes()[0]
        if self.focus_get() is not source.tree:
            return None
        self.open()
        return "break"

    def parent_folder(self) -> str | None:
        source = self.panes()[0]
        if self.focus_get() is not source.tree:
            return None
        source.up()
        source.focus_file_list()
        return "break"

    def preview(self) -> None:
        source, _ = self.panes()
        items = source.selected_paths()
        if not items:
            return
        ordered = []
        for iid in source.tree.get_children():
            tags = source.tree.item(iid, "tags")
            if tags:
                ordered.append(Path(tags[0]))
        self.preview_paths(ordered or items, items[0], items)

    def preview_paths(self, paths, selected, selected_paths=None) -> None:
        self.debug_log.file('preview.request', selected, extension_effect=self.extension_effect_var.get(),
                            scale=self.font_size_var.get(), tk=self.tk.call('info','patchlevel'))
        try:
            if self.preview_window is None or not self.preview_window.winfo_exists():
                self.preview_window = PreviewWindow(self, self.config_data, self.save_config, paths, selected,
                                                    self.extension_effect_var.get())
            else: self.preview_window.show(paths, selected)
            if selected_paths:
                self.preview_window.open_paths(paths, selected_paths, selected)
            self.debug_log.event('preview.window.ready', tabs=len(self.preview_window.pages))
        except Exception as exc:
            self.debug_log.exception('preview.request.failed', exc)
            messagebox.showerror(tr('PFC Preview'), tr('Cannot preview file')+'\n'+
                tr('Diagnostics were recorded automatically. Save them from Help > Error / Warning log.'), parent=self)

    def _report_tcl_background_error(self,message):
        log=getattr(self,'debug_log',None)
        if log:log.exception('tk.background.failed',tk.TclError(message))
        # Never copy arbitrary Tcl text/document values to the console either.
        super().report_callback_exception(tk.TclError,tk.TclError('Tcl background error; automatic diagnostics recorded.'),None)

    def report_callback_exception(self, kind, exc, tb):
        log = getattr(self, 'debug_log', None)
        if log: log.exception('tk.callback.failed', exc.with_traceback(tb))
        super().report_callback_exception(kind, exc, tb)

    def show_debug_log(self):
        win = tk.Toplevel(self); win.title(tr('Error / Warning log')); win.geometry('1000x720')
        win._window_visibility=WindowVisibilityGuard(win,fit_to_monitor=True,role='Error / Warning log')
        schedule_owned_idle(win,'log-recover',win._window_visibility.recover)
        bar = ttk.Frame(win, padding=6); bar.pack(fill='x')
        identity = ttk.Label(win, text='PFC '+__version__+' · '+
                             tr('Automatic Error / Warning log' if self.debug_log.error_handler
                                else 'Cannot write diagnostic log.'),
                             wraplength=950)
        identity.pack(fill='x',padx=6,pady=6)
        footer = ttk.Label(win,text=tr('Recent diagnostics only; no document contents or filenames.'),wraplength=800)
        footer.pack(side='bottom',fill='x',padx=6,pady=6)
        def resize_log(event):
            if event.widget is win:
                width=max(100,win.winfo_width()-12)
                footer.configure(wraplength=width); identity.configure(wraplength=width)
        win.bind('<Configure>',resize_log,add='+')
        body = tk.PanedWindow(win,orient='vertical',sashwidth=9,sashrelief='raised',showhandle=True,
                              handlesize=9,bd=0,bg=self.palette['window'])
        body.pack(fill='both',expand=True)
        win._diagnostic_split=body
        listing = ttk.Frame(body)
        columns = ('time','version','severity','event')
        table = ttk.Treeview(listing,columns=columns,show='headings',selectmode='browse',height=7)
        for column, label, width in zip(columns, ('System time','Version','Level','Event'), (245,85,100,380)):
            table.heading(column,text=tr(label)+(' ▼' if column=='time' else '')); table.column(column,width=width,minwidth=60)
        def size_columns(event=None):
            font=tkfont.nametofont('TkDefaultFont')
            for column,sample in (('time','2026-10-14 23:59:59'),('version','0.18.288'),('severity','WARNING')):
                index=columns.index(column)
                samples=[sample]+[table.item(iid,'values')[index] for iid in table.get_children()]
                width=max(font.measure(str(value)) for value in samples)+24
                table.column(column,width=width,minwidth=width,stretch=False)
        table.bind('<Configure>',size_columns,add='+')
        def reveal_selection():
            selected=table.selection()
            if selected:table.see(selected[0])
        table.bind('<Configure>',lambda _e:schedule_owned_idle(win,'log-selected-row',reveal_selection),add='+')
        size_columns()
        listing.grid_propagate(False)
        listing.rowconfigure(0,weight=1); listing.columnconfigure(0,weight=1)
        table.grid(row=0,column=0,sticky='nsew')
        scroll = ttk.Scrollbar(listing,command=table.yview); scroll.grid(row=0,column=1,sticky='ns')
        horizontal = ttk.Scrollbar(listing,orient='horizontal',command=table.xview)
        horizontal.grid(row=1,column=0,sticky='ew')
        table.configure(yscrollcommand=scroll.set,xscrollcommand=horizontal.set)
        detail = ttk.Frame(body)
        body.add(listing,minsize=70,stretch='always');body.add(detail,minsize=100,stretch='always')
        def initialize_split():
            if not body.winfo_ismapped():return
            try:ratio=float(self.config_data.get('diagnostics','list_ratio',fallback='.4'))
            except ValueError:ratio=.4
            ratio=max(.1,min(.9,ratio))
            if body.winfo_height()>170:
                wanted=round(body.winfo_height()*ratio)
                if not self.config_data.has_option('diagnostics','list_ratio'):
                    rowheight=int(ttk.Style(self).lookup('Treeview','rowheight') or 24)
                    height = body.winfo_height()
                    wanted=max(wanted,rowheight*5+horizontal.winfo_reqheight())
                    lines = int((text.count('1.0','end','displaylines') or (1,))[0])
                    required = min(12,lines+1)*tkfont.nametofont('TkTextFont').metrics('linespace')+20
                    wanted=min(wanted,max(rowheight*4+horizontal.winfo_reqheight(),height-required))
                body.sash_place(0,0,min(body.winfo_height()-100,wanted))
        schedule_owned_idle(win,'log-split',initialize_split)
        body.bind('<Map>',lambda _e:schedule_owned_idle(win,'log-split',initialize_split),add='+')
        body.bind('<Configure>',lambda _e:schedule_owned_idle(win,'log-split',initialize_split),add='+')
        def remember_split(_event=None):
            if not self.config_data.has_section('diagnostics'):self.config_data.add_section('diagnostics')
            if body.winfo_height()>0:
                self.config_data.set('diagnostics','list_ratio',str(max(.1,min(.9,body.sash_coord(0)[1]/body.winfo_height()))))
                self.save_config()
        body.bind('<ButtonRelease-1>',lambda _e:schedule_owned_idle(win,'log-split-save',remember_split),add='+')
        text = tk.Text(detail,wrap='word',font='TkTextFont',height=13,state='disabled')
        text.pack(side='left',fill='both',expand=True)
        detail_scroll = ttk.Scrollbar(detail,command=text.yview); detail_scroll.pack(side='right',fill='y')
        text.configure(yscrollcommand=detail_scroll.set)
        rows = []
        raw_view=False
        def show_details(event=None):
            selection=table.selection()
            if selection:
                table.see(selection[0])
                row=rows[int(selection[0])]
                content=json.dumps(row,ensure_ascii=False,indent=2) if raw_view else diagnostic_summary(row)
            else:
                content=tr('No diagnostic log yet.')
            text.configure(state='normal'); text.delete('1.0','end'); text.insert('1.0',content); text.configure(state='disabled')
            text.yview_moveto(0)
            if not raw_view and not self.config_data.has_option('diagnostics','list_ratio'):
                schedule_owned_idle(win,'log-split',initialize_split)
        table.bind('<<TreeviewSelect>>',show_details)
        def refresh():
            nonlocal rows
            try:
                rows=list(reversed(diagnostic_incidents(self.debug_log.snapshot(automatic=True),self.debug_log.snapshot())))
            except OSError:
                messagebox.showerror(tr('Error / Warning log'),tr('Cannot read diagnostic log.'),parent=win)
                return
            table.delete(*table.get_children())
            for i,row in enumerate(rows):
                time=str(row.get('time','—'))[:19].replace('T',' ')
                table.insert('', 'end',iid=str(i),values=(time,*(row.get(k, '—') for k in columns[1:])))
            size_columns()
            if rows:
                table.selection_set('0'); table.focus('0')
            table.yview_moveto(0)
            show_details()
        def clear():
            if not messagebox.askyesno(tr('Clear logs'),tr('Clear error and debug logs, including rotated copies? This cannot be undone.'),parent=win):
                return
            if not self.debug_log.clear():
                messagebox.showerror(tr('Clear logs'),tr('Cannot clear diagnostic logs.'),parent=win)
            refresh()
        def save():
            destination=filedialog.asksaveasfilename(parent=win,defaultextension='.jsonl',initialfile='pfc-diagnostics.jsonl')
            if destination:
                try:
                    protected={p.with_name(p.name+s).resolve() for p in (self.debug_log.path,self.debug_log.error_path) for s in ('','.1','.2')}
                    if Path(destination).resolve() not in protected:
                        Path(destination).write_bytes((self.debug_log.snapshot(automatic=True)+'\n'+
                                                       self.debug_log.snapshot()).encode('utf-8'))
                except OSError: messagebox.showerror(tr('Error / Warning log'),tr('Cannot save diagnostic log.'),parent=win)
        def toggle_details():
            nonlocal raw_view
            raw_view=not raw_view
            details_button.configure(text=tr('Photo summary' if raw_view else 'Full details'))
            show_details()
        details_button=ttk.Button(bar,text=tr('Full details'),command=toggle_details)
        details_button.pack(side='left')
        ttk.Button(bar,text=tr('Refresh log'),command=refresh).pack(side='right')
        ttk.Button(bar,text=tr('Save diagnostics'),command=save).pack(side='right',padx=6)
        ttk.Button(bar,text=tr('Clear logs'),command=clear).pack(side='right')
        win.bind('<Escape>',lambda e:win.destroy());refresh()

    def search(self) -> None:
        source, _ = self.panes()
        if self.search_window is None or not self.search_window.winfo_exists():
            self.search_window = SearchWindow(self, self.config_data, self.save_config, source.path,
                                              lambda path, pane=source: self.go_to_search_result(path, pane),
                                              self.preview_paths, self.compare_paths,
                                              lambda paths, pane=source:
                                                  self.send_search_listing_to_tab(paths, pane))
            self.search_window.apply_scale(self._font_scales.get(self.font_size_var.get(), 1.0))
        else:
            self.search_window.path_var.set(str(source.path))
            self.search_window.on_go = lambda path, pane=source: self.go_to_search_result(path, pane)
            self.search_window.on_compare = self.compare_paths
            self.search_window.on_send_listing = lambda paths, pane=source: \
                self.send_search_listing_to_tab(paths, pane)
            self.search_window.activate()

    def send_search_listing_to_tab(self, paths, source: FilePane) -> None:
        tabs = self.left_tabs if self._single_layout else self._tabs_for(source)
        pane = tabs.add_tab(source.path)
        pane.show_file_listing(paths, tr("Search Results"))
        self.set_active(pane)
        self.active = pane
        self.save_config()

    def go_to_search_result(self, path: Path, source: FilePane) -> bool:
        # Resolve only the containing folder, retaining a file link's name.
        path = path.parent.resolve() / path.name
        if not path.exists():
            messagebox.showerror(tr('Search'),tr('Search result no longer exists.'),parent=self.search_window)
            return False
        self.set_active(source)
        folder = path.resolve() if path.is_dir() else path.parent
        source._search_reveal_path = path if path.is_file() else None
        # Locked navigation opens another tab. Select in that destination.
        if not source.navigate(folder):
            if self.active is source or self.active.path != folder: return False
            source = self.active
            source._search_reveal_path = path if path.is_file() else None
        if path.is_file():
            if source.view_mode != 'list' or not source.select_path(path):
                source.view_mode = 'list'
                source._update_view_mode_button()
                source.refresh()
            if not source.select_path(path): return False
        source.update_idletasks()
        if path.is_file(): source.select_path(path)
        source.focus_file_list(); self.lift(); self.focus_force()
        if path.is_file(): self.after_idle(lambda: (source.select_path(path), source.focus_file_list()))
        return True

    def new_tab(self) -> None:
        source, _ = self.panes()
        self._open_folder_in_new_tab(source, source.path)

    def close_tab(self) -> None:
        source, _ = self.panes()
        tabs = self._tabs_for(source)
        tabs.close_current()
        self.active = tabs.current()

    def select_all(self) -> None:
        source, _ = self.panes()
        source.tree.selection_set(source.tree.get_children())

    def copy_path(self) -> None:
        source, _ = self.panes()
        items = source.selected_paths()
        value = source.logical_path(items[0]) if items else source.display_path()
        self.clipboard_clear(); self.clipboard_append(value)

    def copy_paths(self) -> str:
        items = self.panes()[0].selected_paths()
        if not items:
            messagebox.showinfo(tr("Copy Path"), tr("Select one or more files or folders."), parent=self)
            return "break"
        self.clipboard_clear()
        source = self.panes()[0]
        self.clipboard_append("\n".join(source.logical_path(item) for item in items))
        self.update_idletasks()
        noun = "path" if len(items) == 1 else "paths"
        messagebox.showinfo(tr("Copy Path"), tr("{count} {kind} copied to clipboard.",
                                                count=len(items), kind=tr(noun)), parent=self)
        return "break"

    def change_dir(self) -> str:
        return self.focus_path()

    def clipboard_copy(self) -> None:
        self._set_file_clipboard(cut=False)

    def clipboard_cut(self) -> None:
        self._set_file_clipboard(cut=True)

    def _set_file_clipboard(self, cut: bool) -> None:
        if self._clipboard_is_text_control():
            return
        items = self.panes()[0].selected_paths()
        if not items:
            return
        try:
            set_file_clipboard(items, cut=cut)
        except (OSError, MemoryError) as exc:
            messagebox.showerror(tr("Clipboard failed"), str(exc), parent=self)

    def clipboard_paste(self) -> None:
        if self._clipboard_is_text_control():
            return
        self._clipboard_paste_to(self.panes()[0].path)

    def _clipboard_paste_to(self, destination: Path) -> None:
        if not destination.is_dir():
            return
        try:
            items, cut = get_file_clipboard()
            items = [item for item in items if item.exists()]
            if not items:
                if not get_virtual_file_descriptors():
                    return
                with tempfile.TemporaryDirectory(prefix="pfc-outlook-") as raw:
                    virtual_items, failures = extract_virtual_files(Path(raw))
                    if virtual_items:
                        self._execute_transfer("Copy Outlook attachment", copy_items, virtual_items,
                                               destination, confirm=False, allow_retry=False)
                    if failures:
                        result = OperationResult(failures=[
                            OperationFailure(Path(name), destination, message) for name, message in failures])
                        self._show_operation_result("Outlook attachment paste", result)
                return
            operation = move_items if cut else copy_items
            result = self._execute_transfer("Move" if cut else "Copy", operation, items,
                                            destination, confirm=False)
            if cut and result is not None and result.successful:
                clear_file_clipboard()
        except (OSError, MemoryError, shutil.Error) as exc:
            messagebox.showerror(tr("Paste failed"), str(exc), parent=self)

    def _clipboard_is_text_control(self) -> bool:
        focused = self.focus_get()
        return isinstance(focused, (tk.Entry, tk.Text, ttk.Entry, ttk.Combobox))

    def toggle_hidden(self) -> None:
        source = self.panes()[0]
        source.toggle_hidden()
        self.show_hidden_var.set(source.show_hidden)

    def set_hidden_visibility(self) -> None:
        source = self.panes()[0]
        source.show_hidden = self.show_hidden_var.get()
        source.refresh(); source.on_change()

    def sort_column(self, column, reverse):
        pane = self.panes()[0]
        pane.sort_column, pane.reverse = column, not reverse
        pane.change_sort(column)

    def show_column_menu(self, column, event):
        menu = self.column_menus[column]
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def apply_column_settings(self):
        for pane in self.all_panes():
            pane.apply_column_settings()
        self._update_cloud_icons(self._visible_cloud_rows(self.visible_panes()))
        self._last_auto_window_size = None
        self._schedule_auto_font_size()
        self.save_config()

    def set_vcs_overlay(self):
        for pane in self.all_panes():
            # Invalidate in-flight results and refresh icons, not rows/selection.
            pane._vcs_generation += 1
            pane._vcs_loading = False
            pane._vcs_requested_at = 0
            if self.vcs_overlay_var.get():
                pane._request_vcs_statuses()
            pane.redraw_row_icons()
        self.save_config()

    def set_system_visibility(self) -> None:
        source = self.panes()[0]
        source.show_system = self.show_system_var.get()
        source.refresh(); source.on_change()

    def set_extension_visibility(self) -> None:
        source = self.panes()[0]
        source.show_extensions = self.show_extensions_var.get()
        source.refresh(); source.on_change()

    def set_extension_effect(self) -> None:
        if self.preview_window is not None and self.preview_window.winfo_exists():
            self.preview_window.set_extension_effect(self.extension_effect_var.get())
        self.save_config()

    def set_mix_sorting(self) -> None:
        enabled = self.mix_sorting_var.get()
        FilePane.default_mix_sorting = enabled
        for pane in self.all_panes():
            pane.mix_sorting = enabled
            pane.refresh()
        self.save_config()

    def _panes_ready(self):
        if any(p._restore_pending or p._directory_request is not None or
               (p.mode == 'files' and (p._listing_snapshot_key is None or p._listing_failure_key is not None))
               for p in set(self.panes())):
            messagebox.showwarning(tr('Cannot open folder'), tr('Wait for loading or refresh the unavailable folder.'), parent=self)
            return False
        return True

    def compare_selected(self) -> None:
        if not self._panes_ready():
            return
        if self._single_layout:
            items = self.active.selected_paths()
            if len(items) == 2:
                self._set_compare_target(None); self.compare_paths(*items); return
            if len(items) > 2:
                messagebox.showinfo(tr('Compare'), tr('Select at most two items.'), parent=self); return
            chosen = items[0] if items else self.active.path
            if chosen.is_dir():
                value = filedialog.askdirectory(parent=self, title=tr('Choose comparison folder'), initialdir=str(chosen))
            else:
                value = filedialog.askopenfilename(parent=self, title=tr('Choose comparison file'), initialdir=str(chosen.parent))
            if value:
                self._set_compare_target(None); self.compare_paths(chosen, Path(value))
            return
        source, target = self.panes()
        source_items = source.selected_paths()
        target_items = target.selected_paths()
        if not source_items and not target_items:
            left, right = source.path, target.path
            self._set_compare_target(None)
        elif len(source_items) == 1:
            chosen = source_items[0]
            if self.compare_target is None or self.compare_target == chosen:
                self._set_compare_target(chosen)
                return
            left, right = self.compare_target, chosen
            self._set_compare_target(None)
        elif not source_items and len(target_items) == 1:
            chosen = target_items[0]
            if self.compare_target is None or self.compare_target == chosen:
                self._set_compare_target(chosen)
                return
            left, right = self.compare_target, chosen
            self._set_compare_target(None)
        else:
            if len(source_items) != 2:
                messagebox.showinfo(tr("Compare"), tr("Select one item in the active and next panel, or two items in the active panel."), parent=self)
                return
            left, right = source_items
            self._set_compare_target(None)
        self.compare_paths(left, right)

    def _set_compare_target(self, path: Path | None) -> None:
        self.compare_target = Path(path) if path is not None else None
        self._clipboard_visual_key = None
        self._update_compare_target_label()

    def _update_compare_target_label(self) -> None:
        label = getattr(self, "compare_target_label", None)
        if label is None:
            return
        if self.compare_target is None:
            label.place_forget()
        else:
            full = tr("Compare Target - {path}", path=str(self.compare_target))
            if hasattr(self, "command_button") and self.command_button.winfo_exists():
                self.command_button.place_forget()
            font = tkfont.Font(font=label.cget("font"))
            header_width = max(400, int(getattr(self, "header", self).winfo_width()))
            maximum = max(180, min(760, int(header_width * .44)))
            label.configure(text=middle_ellipsize(full, maximum, font.measure))
            label.place(relx=.5, rely=.5, anchor="center")
            label.lift()

    def compare_paths(self, left: Path, right: Path) -> None:
        left, right = Path(left), Path(right)
        if is_compare_container(left) != is_compare_container(right):
            messagebox.showinfo(tr("Compare"), tr("Select two files or two folders."), parent=self)
            return
        try:
            if self.compare_window is None or not self.compare_window.winfo_exists():
                self.compare_window = CompareWindow(self, self.config_data, self.save_config,
                                                    self.execute_sync_plans)
                self.compare_window.notebook.set_style(self.tab_style_var.get())
            self.compare_window.add(left, right)
            self.compare_window.apply_scale(self._font_scales.get(self.font_size_var.get(), 1.0))
        except OSError as exc:
            messagebox.showerror(tr("Compare failed"), str(exc), parent=self)

    def execute_sync_plans(self, plans: list[tuple[Path, Path]]) -> OperationResult:
        if not plans: return OperationResult()
        self._sync_dialog = dialog = SyncProgress(self, plans, self._conflict_resolver(), self.continue_errors_var.get())
        # Tk continues dispatching redraw/input/conflict callbacks while worker
        # file I/O runs; callers rescan only after the actual copy completes.
        self.wait_window(dialog)
        result = dialog.result; self._sync_dialog = None
        self.refresh(); self._show_operation_result("Safe Sync", result)
        return result

    def select_manual_font_size(self) -> None:
        self.auto_font_size_var.set(False)
        if self._auto_font_verify_job is not None:
            self.after_cancel(self._auto_font_verify_job)
            self._auto_font_verify_job = None
        self._auto_font_busy = False
        self.apply_font_size()

    def set_long_name_scrolling(self) -> None:
        for pane in self.all_panes():
            pane.name_marquee.request()
        self.save_config()

    def _build_zoom_controls(self, parent) -> None:
        self.zoom_frame = ttk.Frame(parent)
        self.zoom_frame.pack(side="right", padx=(2, 0))
        # Keep zoom reachable without reserving three rows below the lists.
        self._zoom_font = tkfont.Font(family=tkfont.nametofont("TkDefaultFont").actual("family"),
                                     size=-max(16, round(self._base_tk_scaling * 11)))
        self._zoom_hint_font = tkfont.Font(family=self._zoom_font.actual('family'), size=-16)
        style = ttk.Style(self)
        style.configure('Zoom.TMenubutton', font=self._zoom_font, padding=0)
        style.configure('Zoom.TButton', font=self._zoom_hint_font, padding=0, relief='flat')
        style.map('Zoom.TButton', relief=[('active', 'raised'), ('focus', 'raised')])
        # Keep native Menubutton mouse/keyboard behavior, omit only its arrow.
        style.layout('Zoom.TMenubutton', [('Menubutton.border', {'sticky': 'nswe', 'children': [
            ('Menubutton.focus', {'sticky': 'nswe', 'children': [
                ('Menubutton.padding', {'sticky': 'nswe', 'children': [
                    ('Menubutton.label', {'sticky': 'nswe'})]})]})]})])
        self.zoom_percent_var = tk.StringVar()
        self.zoom_minus = ttk.Button(self.zoom_frame, text="−", width=1, style="Zoom.TButton",
                                     command=lambda: self.adjust_zoom(-1))
        self.zoom_minus.grid(row=0, column=0, sticky='nsew', ipadx=3)
        self.zoom_combo = ttk.Menubutton(self.zoom_frame, width=5,
                                      textvariable=self.zoom_percent_var, style="Zoom.TMenubutton")
        self.zoom_combo.grid(row=0, column=1, sticky='nsew', ipady=2)
        self.zoom_menu = tk.Menu(self.zoom_combo, tearoff=False, font="TkMenuFont")
        self.zoom_combo.configure(menu=self.zoom_menu)
        self._rebuild_zoom_menu()
        self.zoom_plus = ttk.Button(self.zoom_frame, text="+", width=1, style="Zoom.TButton",
                                    command=lambda: self.adjust_zoom(1))
        self.zoom_plus.grid(row=0, column=2, sticky='nsew', ipadx=3)
        for widget in (self.zoom_frame,self.zoom_minus,self.zoom_combo,self.zoom_plus):
            widget.bind('<Enter>', lambda e: self._zoom_reveal(True), add='+')
            widget.bind('<Motion>', lambda e: self._zoom_reveal(True), add='+')
            widget.bind('<Leave>', lambda e: self.after_idle(self._zoom_leave), add='+')
            widget.bind('<FocusIn>', lambda e: self._zoom_reveal(True), add='+')
            widget.bind('<FocusOut>', lambda e: self.after_idle(self._zoom_leave), add='+')
            widget.bind('<Button-3>',lambda e:self._show_zoom_context(e))
            widget.bind('<Shift-F10>',lambda e:self._show_zoom_context(e))
            widget.bind('<KeyPress-Menu>',lambda e:self._show_zoom_context(e))
        ToolTip(self.zoom_combo, lambda: tr("Auto Font Size") + (" ✓" if self.auto_font_size_var.get() else " —"), delay=700)
        ToolTip(self.zoom_plus, lambda: tr('Increase font size (manual)'))
        ToolTip(self.zoom_minus, lambda: tr('Decrease font size (manual)'))
        self._zoom_reveal(False)
        self._sync_zoom_controls()

    def _zoom_reveal(self, active):
        palette = getattr(self, 'palette', {})
        fg, bg = palette.get('text', '#202020'), palette.get('window', '#eeeeee')
        state = (active, fg, bg)
        if getattr(self, '_zoom_hover_state', None) == state: return
        self._zoom_hover_state = state
        ttk.Style(self).configure('Zoom.TMenubutton', foreground=fg, background=bg)
        ttk.Style(self).configure('Zoom.TButton', foreground=fg,
                                  relief='raised' if active else 'flat')

    def _zoom_leave(self):
        if not self.zoom_frame.winfo_exists(): return
        target = self.winfo_containing(*self.winfo_pointerxy())
        focus = self.focus_get()
        prefix = str(self.zoom_frame)
        self._zoom_reveal(any(w is not None and str(w).startswith(prefix) for w in (target, focus)))

    def _show_zoom_context(self,event):
        self.header_popup.show_at(event.widget.winfo_rootx(),event.widget.winfo_rooty(),self.font_size_menu)
        return 'break'

    def _rebuild_zoom_menu(self) -> None:
        self.zoom_menu.delete(0, "end")
        add_scaled_checkbutton(self.zoom_menu, tr("Auto Font Size"), self.auto_font_size_var,
                               command=self.set_auto_font_size)
        self.zoom_menu.add_separator()
        for key, scale in FONT_SCALES.items():
            add_scaled_radiobutton(self.zoom_menu, f"{round(scale * 100)}%", key,
                                   self.font_size_var, command=self.select_manual_font_size)

    def _sync_zoom_controls(self) -> None:
        if not hasattr(self, "zoom_percent_var"):
            return
        scale = self._font_scales.get(self.font_size_var.get(), 1.0)
        self.zoom_percent_var.set(f"{round(scale * 100)}%")
        self.zoom_minus.state(["disabled"] if scale <= 1.0 else ["!disabled"])
        self.zoom_plus.state(["disabled"] if scale >= 3.0 else ["!disabled"])

    def adjust_zoom(self, steps: int) -> None:
        keys = list(self._font_scales)
        index = keys.index(self.font_size_var.get()) if self.font_size_var.get() in keys else 0
        self.font_size_var.set(keys[max(0, min(len(keys) - 1, index + steps))])
        self.select_manual_font_size()

    def _install_zoom_bindtag(self, event=None, widget=None) -> None:
        widget = widget if widget is not None else (event.widget if event is not None else self)
        if not isinstance(widget, tk.Misc):
            return
        tags = widget.bindtags()
        if self._zoom_tag not in tags:
            widget.bindtags((self._zoom_tag, *tags))
        for child in widget.winfo_children():
            self._install_zoom_bindtag(widget=child)

    def _zoom_wheel(self, event) -> str:
        try: modal = self.grab_current()
        except (KeyError, tk.TclError): modal = True
        if self._settings_are_open() or modal:
            return 'break'
        number = getattr(event, "num", None)
        delta = getattr(event, "delta", 0)
        if number in (4, 5):
            self.adjust_zoom(1 if number == 4 else -1)
        elif delta:
            self.adjust_zoom((1 if delta > 0 else -1) * max(1, int(abs(delta) / 120)))
        return "break"  # Do not scroll the underlying file list as well.

    def set_auto_font_size(self) -> None:
        if self.auto_font_size_var.get():
            self._last_auto_window_size = None
            self._schedule_auto_font_size(delay=0)
        self.save_config()

    def _schedule_auto_font_size(self, _event=None, delay: int = 400) -> None:
        if not getattr(self, "_ready", False) or not self.auto_font_size_var.get():
            return
        if getattr(self, '_auto_font_busy', False):
            return
        if _event is not None and _event.widget is not self:
            return  # Popup geometry must not resize the main interface.
        if self._auto_font_key() == self._last_auto_window_size:
            return  # No filename sampling during browsing, scrolling or refresh.
        if self._auto_font_job is not None:
            try:
                self.after_cancel(self._auto_font_job)
            except tk.TclError:
                pass
        self._auto_font_job = self.after(delay, self._apply_automatic_font_size)

    def _apply_automatic_font_size(self, allow_settings=False) -> None:
        self._auto_font_job = None
        if not self.auto_font_size_var.get() or not self.winfo_exists():
            return
        if not allow_settings and (self._settings_are_open() or self.grab_current()):
            return  # Keep modal/draft controls stable while they are in use.
        signature = self._auto_font_key()
        if signature == self._last_auto_window_size:
            return
        samples = self._auto_font_samples()
        if not samples:
            return
        self._last_auto_window_size = signature
        current = self._font_scales.get(self.font_size_var.get(), 1.0)
        default = tkfont.nametofont('TkDefaultFont')
        font = tkfont.Font(self, **font_snapshot(default))
        base = self._base_font_sizes['TkDefaultFont']
        def fits(scale):
            font.configure(size=-max(1, round(abs(base)*scale*(1 if base < 0 else self._base_tk_scaling))))
            icon = max(16, round(scaled_tree_row_height(font.metrics('linespace'), scale)*.9))
            for pane, rows in samples:
                tree = pane.tree
                fixed = sum(int(tree.column(c, 'width')) for c in tree.cget('displaycolumns'))
                # Detail fields and native indent scale too; reserve a small
                # rounding margin, then verify against actual post-layout bounds.
                available = tree.winfo_width()-4-fixed*scale/current
                if available < 120:
                    return False
                for iid, text, inset in rows:
                    # Native Treeview indentation/padding is measured in pixels,
                    # not scaled with the font. Scaling it again made the chosen
                    # maximum depend on the previously active zoom.
                    gap = max(0, inset-pane.icons.size)+icon
                    if font.measure(text)+gap+8 > available:
                        return False
            return True
        selected = automatic_font_size(fits)
        if selected != self.font_size_var.get():
            self._auto_font_busy = True
            self.font_size_var.set(selected)
            try:
                self.apply_font_size(save=False)
            finally:
                self._auto_font_verify_job = self.after(220, lambda: self._verify_auto_font(samples, 0))

    def _auto_font_samples(self):
        """No disk I/O: up to 30 displayed-order rows from the viewport top."""
        samples = []
        panes = self.visible_panes()[:2] if self.panel_count_var.get() != 1 else [self.active]
        for pane in panes:
            if pane is None or not pane.tree.winfo_ismapped(): continue
            tree = pane.tree
            iid = next((tree.identify_row(y) for y in range(1, tree.winfo_height())
                        if tree.identify_row(y)), '')
            rows = []
            while iid and len(rows) < 30:
                text = str(tree.item(iid, 'text'))
                bounds, box = pane.name_marquee.text_bounds(iid), tree.bbox(iid, '#0')
                depth, parent = 0, tree.parent(iid)
                while parent:
                    depth += 1; parent = tree.parent(parent)
                inset = bounds[0]-box[0] if bounds and box else pane.icons.size+20*(depth+1)
                if text and text != '[..]': rows.append((iid, text, inset))
                children = tree.get_children(iid) if tree.item(iid, 'open') else ()
                if children: iid = children[0]
                else:
                    while iid and not tree.next(iid): iid = tree.parent(iid)
                    iid = tree.next(iid) if iid else ''
            if rows: samples.append((pane, rows))
        return samples

    def _auto_font_key(self, samples=None):
        """External layout only; never depend on paths, rows or auto-sized columns."""
        backend = getattr(getattr(self, '_window_visibility', None), 'backend', None)
        dpi = backend.user.GetDpiForWindow(backend.handle()) if backend is not None else 0
        return (self.winfo_width(), self.winfo_screenwidth(), self.winfo_screenheight(),
                popup_work_area(self), dpi, self.panel_count_var.get())

    def _verify_auto_font(self, samples, attempts):
        """Bounded downward correction only; never chase our own Configure events."""
        self._auto_font_verify_job = None
        if not self.winfo_exists(): return
        retry = False
        try:
            if not self.auto_font_size_var.get(): return
            # Verify the original snapshot only. Navigation during this short
            # settle window must not introduce another folder's filename sample.
            clipped = any(p.name_marquee.clipped(i) for p, rows in samples
                          for i, text, _ in rows if p.tree.winfo_exists() and p.tree.exists(i)
                          and str(p.tree.item(i, 'text')) == text)
            keys = list(self._font_scales)
            index = keys.index(self.font_size_var.get())
            if clipped and index > 0 and attempts < len(keys):
                self.font_size_var.set(keys[index-1]); self.apply_font_size(save=False)
                self._auto_font_verify_job = self.after(220, lambda: self._verify_auto_font(samples, attempts+1))
                retry = True
                return
            self.save_config()
        finally:
            if not retry:
                self._auto_font_busy = False
                self._schedule_auto_font_size()

    @latency_action('Apply interface scale')
    def apply_font_size(self, save: bool = True) -> None:
        scale = self._font_scales.get(self.font_size_var.get(), 1.0)
        if self.font_size_var.get() not in self._font_scales:
            self.font_size_var.set("small")
        self._sync_zoom_controls()
        self.tk.call("tk", "scaling", self._base_tk_scaling * scale)
        for name, base in self._base_font_sizes.items():
            # Pin text to the selected zoom in pixels. OS/Tk point scaling may
            # change after lock/resume; menu indicators still use tk scaling.
            size = max(1, round(abs(base) * scale * (1 if base < 0 else self._base_tk_scaling)))
            tkfont.nametofont(name).configure(size=-size)
        default_font = tkfont.nametofont("TkDefaultFont")
        if not hasattr(self, '_role_fonts'): self._role_fonts = {}
        for role, ratio, weight in (('menu', .9, 'normal'), ('auxiliary', .8, 'normal'),
                                     ('heading', .9, 'bold')):
            if role not in self._role_fonts:
                self._role_fonts[role] = tkfont.Font(self)
            self._role_fonts[role].configure(family=default_font.actual('family'),
                size=-max(10, round(abs(int(default_font.cget('size'))) * ratio)), weight=weight)
        row_height = scaled_tree_row_height(default_font.metrics("linespace"), scale)
        style = ttk.Style(self)
        for name in ('Active.Treeview.Heading', 'Inactive.Treeview.Heading'):
            style.configure(name, font=self._role_fonts['heading'])
        style.configure("Treeview", rowheight=row_height)
        style.configure("Active.Treeview", rowheight=row_height)
        style.configure("Inactive.Treeview", rowheight=row_height)
        control_padding = max(1, round(3 * scale))
        style.configure("TEntry", font=tkfont.nametofont("TkTextFont"), padding=control_padding)
        style.configure("TCombobox", font=tkfont.nametofont("TkTextFont"), padding=control_padding)
        style.configure("TButton", font=tkfont.nametofont("TkDefaultFont"), padding=control_padding)
        refresh_control_styles(self, self.color_scheme_var.get() == 'dark')
        menu_linespace = tkfont.nametofont("TkMenuFont").metrics("linespace")
        clipboard_icon_size = max(16, round(menu_linespace * 0.9))
        if clipboard_icon_size != self._clipboard_icon_size:
            self._clipboard_icon_size = clipboard_icon_size
            self.clipboard_icons = ShellIconProvider(clipboard_icon_size)
            self._clipboard_visual_key = None
        if hasattr(self, "panel_tabs"):
            for tabs in self.panel_tabs:
                tabs.apply_scale(scale)
                tabs.redraw()
            for pane in self.all_panes():
                pane.path_bar.redraw()
                pane._update_view_mode_button()
        if hasattr(self, 'single_tabs'): self.single_tabs.redraw()
        if hasattr(self, 'action_bar'): self.action_bar.schedule()
        if self.compare_window is not None and self.compare_window.winfo_exists():
            self.compare_window.apply_scale(scale)
        settings = getattr(self, 'settings_window', None)
        if settings is not None and settings.winfo_exists(): settings.apply_scale(scale)
        preferences = getattr(self, "_prefix_preferences", None)
        if preferences is not None and preferences.winfo_exists():
            preferences.apply_scale()
        if self.search_window is not None and self.search_window.winfo_exists():
            self.search_window.apply_scale(scale)
        if self.preview_window is not None and self.preview_window.winfo_exists():
            self.preview_window.apply_scale(scale)
        if self.space_analyzer_window is not None and self.space_analyzer_window.winfo_exists():
            self.space_analyzer_window.apply_scale(scale)
        self.update_idletasks()
        if hasattr(self, "clipboard_summary_frame"):
            self._clipboard_visual_key = None
            self._refresh_clipboard_layout()
        if save:
            self.save_config()

    def _ensure_font_scale(self):
        """Restore configured pixel sizes after OS/Tk display-metric changes."""
        if not hasattr(self, '_base_font_sizes'):
            return
        scale = self._font_scales.get(self.font_size_var.get(), 1.0)
        for name, base in self._base_font_sizes.items():
            size = -max(1, round(abs(base) * scale * (1 if base < 0 else self._base_tk_scaling)))
            font = tkfont.nametofont(name)
            if font.cget('size') != size:
                font.configure(size=size)

    def apply_color_scheme(self, save: bool = True) -> None:
        scheme = self.color_scheme_var.get()
        if scheme not in COLOR_SCHEMES:
            scheme = "light"
            self.color_scheme_var.set(scheme)
        self.palette = color_scheme(scheme)
        palette = self.palette
        self.configure(background=palette["window"])
        configure_ttk_theme(self, palette)
        refresh_control_styles(self, scheme == 'dark')
        if hasattr(self, "zoom_menu"):
            self._zoom_reveal(False)
            self.zoom_menu.configure(background=palette["menu"], foreground=palette["menu_text"],
                                     activebackground=palette["menu_active"], activeforeground=palette["menu_active_text"])
        style = ttk.Style(self)
        style.configure("PFC.TNotebook", background=palette["tab_bar"])
        style.configure("PFC.TNotebook.Tab", background=palette["tab_default"],
                        foreground=palette["tab_text"])
        style.map("PFC.TNotebook.Tab",
                  background=[("selected", palette["selection"]),
                              ("active", palette["button_active"])],
                  foreground=[("selected", "#ffffff"), ("active", palette["text"])])
        if hasattr(self, "header_popup"):
            self.header_popup.close_all()
        if hasattr(self, "header"):
            self.header.configure(background=palette["header"])
            self.clipboard_summary_frame.configure(background=palette["header"])
            self.clipboard_icon_canvas.configure(background=palette["header"])
            self.clipboard_summary.configure(background=palette["header"],
                                             foreground=palette["header_muted"])
            title, version, *buttons = self.header_left_widgets
            title.configure(background=palette["header"], foreground=palette["header_text"])
            version.configure(background=palette["header"], foreground=palette["header_muted"])
            for button in (*buttons, self.command_button):
                button.configure(background=palette["header_button"],
                                 highlightbackground=palette["header"],
                                 foreground=palette["header_text"],
                                 activebackground=palette["header_active"],
                                 activeforeground="#ffffff")
            for menu in (self.files_menu, self.view_menu, self.visibility_menu,
                         self.columns_menu, *self.column_menus.values(),
                         self.right_click_menu,
                         self.font_size_menu, self.color_scheme_menu, self.tab_style_menu,
                         self.panel_counts_menu, self.language_menu, self.favorites_menu,
                         self.recent_menu, self.versions_menu):
                menu.configure(background=palette["menu"], foreground=palette["menu_text"],
                               activebackground=palette["menu_active"],
                               activeforeground=palette["menu_active_text"])
        if hasattr(self, "panel_tabs"):
            for tabs in self.panel_tabs:
                tabs.set_theme(palette)
            for pane in self.all_panes():
                pane.set_active_appearance(pane is self.active, palette)
                pane.path_bar.redraw()
        if hasattr(self, 'single_tabs'): self.single_tabs.set_theme(palette)
        for window_name in ("preview_window", "search_window", "compare_window",
                            "multi_rename_window", "space_analyzer_window"):
            window = getattr(self, window_name, None)
            if window is not None and window.winfo_exists():
                handler = getattr(window, "apply_color_scheme", None)
                if callable(handler):
                    handler(palette)
        if self.version_window is not None and self.version_window.winfo_exists():
            self.version_window.configure(background=palette["window"])
            self.version_text.configure(background=palette["content"], foreground=palette["text"],
                                        insertbackground=palette["text"],
                                        highlightbackground=palette["border"])
        self._clipboard_visual_key = None
        if hasattr(self, "clipboard_summary_frame"):
            self._refresh_clipboard_layout()
        if save:
            self.save_config()

    def apply_tab_style(self, save: bool = True) -> None:
        style = self.tab_style_var.get()
        if style == "compact":
            style = "right_skirt"; self.tab_style_var.set(style)
        if style not in TAB_STYLES:
            style = "right_skirt"; self.tab_style_var.set(style)
        if hasattr(self, "panel_tabs"):
            for tabs in self.panel_tabs:
                tabs.set_style(style)
        if hasattr(self, 'single_tabs'): self.single_tabs.set_style(style)
        if self.compare_window is not None and self.compare_window.winfo_exists():
            self.compare_window.notebook.set_style(style)
        if save:
            self.save_config()

    def _conflict_resolver(self):
        shared_action = None
        def resolve(source: Path, target: Path) -> str:
            nonlocal shared_action
            if shared_action is not None:
                return shared_action
            action, apply_all = ConflictDialog.ask(self, source, target)
            if apply_all:
                shared_action = action
            return action
        return resolve

    def _show_operation_result(self, verb: str, result: OperationResult, retry=None) -> None:
        if not result.failures and not result.skipped:
            return
        if result.failures:
            # Known operations and counts only: never emit raw paths/messages
            # from handled filesystem failures to the automatic audit stream.
            operation=verb if verb in ('Copy','Move','Paste','Recycle','Permanent delete','Delete from Archive','Safe Sync') else 'File operation'
            self.debug_log.event('operation.partial.failed',severity='ERROR',include_context=False,operation=operation,
                completed=len(result.completed),skipped=len(result.skipped),failed=len(result.failures),
                failures=[failure.safe_diagnostic() for failure in result.failures[:4]],
                reason=f'{operation}: {len(result.completed)} completed, {len(result.skipped)} skipped, {len(result.failures)} failed.')
        return OperationResultWindow(self,verb,result,retry)

    def _execute_transfer(self, verb: str, operation, items: list[Path], destination: Path,
                          confirm: bool = True, allow_retry: bool = True) -> OperationResult | None:
        if not items:
            return None
        display_verb = tr(verb)
        if confirm and not messagebox.askyesno(display_verb,
                                                tr("{verb} {count} selected item(s) to:\n{destination}?",
                                                   verb=display_verb, count=len(items), destination=destination),
                                                parent=self):
            return None
        existing=getattr(self,'_transfer_dialog',None)
        if existing is not None and existing.winfo_exists():
            existing.lift();return None
        dialog=TransferProgress(self,verb,operation,items,destination,
                                self._conflict_resolver(),self.continue_errors_var.get())
        self._transfer_dialog=dialog
        try:
            self.wait_window(dialog)
            result=dialog.result
        finally:self._transfer_dialog=None
        changed_paths = [destination]
        if operation is move_items:
            changed_paths.extend(items)
        if result.completed:
            self._commit_archive_changes(changed_paths)
        self.refresh()
        retry = (lambda failed: self._execute_transfer(verb, operation, failed, destination,
                                                        confirm=False, allow_retry=allow_retry)) if allow_retry else None
        self._show_operation_result(verb, result, retry=retry)
        return result

    def _run(self, verb: str, operation) -> None:
        if not self._panes_ready(): return
        source, target = self.panes()
        self._execute_transfer(verb, operation, source.selected_paths(), target.path)

    def copy(self) -> None:
        if self._single_layout:
            self._single_transfer('Copy', copy_items); return
        if not self._panes_ready(): return
        source, target = self.panes()
        self._execute_transfer("Copy", copy_items, source.selected_paths(), target.path,
                               confirm=False)

    def move(self) -> None:
        if self._single_layout:
            self._single_transfer('Move', move_items); return
        self._run("Move", move_items)

    def _single_transfer(self, verb, operation):
        items = self.active.selected_paths()
        if not items: return
        value = filedialog.askdirectory(parent=self, title=tr('Choose destination folder'), initialdir=str(self.active.persistent_path()))
        if value: self._execute_transfer(verb, operation, items, Path(value), confirm=False)

    def _execute_delete(self, items: list[Path], permanent: bool,
                        verb: str | None = None, archive: bool = False,
                        after=None) -> None:
        operation = delete_items if permanent else recycle_items
        operation_verb = verb or ("Permanent delete" if permanent else "Recycle")
        title = "Deleting…" if permanent else "Moving to Recycle Bin…"
        continue_on_error = self.continue_errors_var.get()

        def work(report):
            return operation(items, continue_on_error, report)

        def finished(result: OperationResult) -> None:
            if archive and result.completed:
                self._commit_archive_changes(items)
            self.refresh()
            retry = None if archive else (
                lambda failed: self._retry_delete(failed, permanent))
            self._show_operation_result(operation_verb, result, retry=retry)
            if after is not None:
                after(bool(result.completed))

        self._run_progress_operation(title, work, finished)

    def delete(self, permanent: bool = False) -> None:
        source, _ = self.panes()
        items = source.selected_paths()
        if not items:
            return
        archive_sessions = self._archive_sessions_for_paths(items)
        if archive_sessions:
            prompt = tr("Delete {count} selected item(s) from this archive?\n\nThis cannot be undone.",
                        count=len(items))
            if not messagebox.askyesno(tr("Delete from Archive"), prompt,
                                       icon="warning", parent=self):
                return
            self._execute_delete(items, True, verb="Delete from Archive", archive=True)
            return
        permanent = permanent or not self.recycle_bin_var.get()
        if permanent:
            prompt = tr("This cannot be undone.\n\nPermanently delete {count} selected item(s)?",
                        count=len(items))
            if not messagebox.askyesno(tr("Permanent delete warning"), prompt, icon="warning", parent=self):
                return
        else:
            if not messagebox.askyesno(tr("Recycle Bin"), tr("Move {count} selected item(s) to the Recycle Bin?", count=len(items)),
                                       parent=self):
                return
        self._execute_delete(items, permanent)

    def delete_hotkey(self, permanent: bool = False) -> None:
        if self._single_layout and self.focus_get() is self.folder_tree.tree: return
        if not self._clipboard_is_text_control():
            self.delete(permanent=permanent)

    def _retry_delete(self, items: list[Path], permanent: bool) -> None:
        self._execute_delete(items, permanent)

    def mkdir(self) -> None:
        source, _ = self.panes()
        def create(name: str):
            if not name:
                return None
            try:
                plan = validate_rename_plan([source.path / ".pfc-new-folder"], [name])
                if plan[0][2] and plan[0][2] != "Unchanged":
                    raise OSError(plan[0][2])
                created = source.path / name
                created.mkdir()
                if (source.quick_filter_var.get().strip() and
                        source.quick_filter_var.get().strip().casefold() not in name.casefold()):
                    source.quick_filter_var.set("")
                self._commit_archive_changes([created])
                source.on_change()
                return created
            except OSError as exc:
                messagebox.showerror(tr("Create failed"), str(exc), parent=self)
                return None
        source.begin_inline_name(tr("New Folder"), create, placeholder=True)

    def rename(self) -> None:
        source, _ = self.panes()
        items = source.selected_paths()
        if len(items) > 1:
            self.multi_rename(); return
        if len(items) != 1:
            messagebox.showinfo(tr("Rename"), tr("Select exactly one item.")); return
        original = items[0]
        def commit(name: str):
            if not name or name == original.name:
                return original
            try:
                _, renamed, error = validate_rename_plan([original], [name])[0]
                if error:
                    raise OSError(error)
                execute_rename_pairs([(original, renamed)])
                self._commit_archive_changes([renamed])
                source.on_change()
                return renamed
            except OSError as exc:
                messagebox.showerror(tr("Rename failed"), str(exc), parent=self)
                return None
        source.begin_inline_name(original.name, commit, path=original)

    def multi_rename(self) -> None:
        items = self.panes()[0].selected_paths()
        if len(items) < 2:
            messagebox.showinfo(tr("Multi-Rename"), tr("Select two or more items first."), parent=self)
            return
        if self.multi_rename_window is not None and self.multi_rename_window.winfo_exists():
            self.multi_rename_window.destroy()
        self.multi_rename_window = MultiRenameWindow(self, items, self._rename_undo, self.refresh)


def main() -> None:
    if relaunch_with_pythonw():
        return
    hide_private_console()
    Commander().mainloop()
