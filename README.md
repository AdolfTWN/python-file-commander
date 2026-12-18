# Python File Commander

Current code: **v0.20.0** — The active panel has a ▶ marker. F5/F6 show
the destination panel. Click a filter or press Ctrl+Y, type, then use ↓ or
Enter to return to the list, or Esc to clear. Search-result tabs keep their scope.
In F4, Enter starts a search, ↓ moves to results, F3 previews and Ctrl+F
returns to the name filter. Use Alt+Enter to inspect one or two full paths.
Compare requires exactly two results. After changing filters, search again
before renaming or comparing. Hidden tabs load when selected; a failed
restore keeps its original path and cannot silently redirect a transfer.
In F9 review, select any row to inspect both full
paths. Selection is for inspection only: confirming applies the entire plan.

Since **v0.19.9**, F9 compares content by default and separates text
equivalence from byte equality. It skips file/folder conflicts, rechecks each
replacement, and never recursively deletes folders. Review the copy plan before
executing: Replace can overwrite existing files. Esc cancels a pending review.

Since **v0.19.8**, Windows document opening is isolated from the PFC GUI,
with durable phase/error/timeout records and recovery of unfinished sessions even
without a fatal stack dump. The diagnostic event/detail divider is draggable and
remembers its ratio instead of fixing the list to two rows. See
[document opening and recovery limits](docs/document-open-reliability.md).

Since **v0.19.7**, optional mouse controls in **Tools > MX Master 3S controls**:
middle → Ctrl+W, back → Esc, forward → Right Arrow (editable, applies to all mice).
Native thumb-wheel inversion is separate and limited to Bolt slot 5, with original
settings saved before writes and readback verification. Both features start off.
See [scope, recovery and hardware-validation limits](docs/mx-mouse.md).

Since **v0.19.6**, optional Windows Outlook hotkeys map bare F1/F2/F3
and the physical key below Esc to Quick Step shortcuts only in a foreground
desktop Outlook window. Configure them in **Tools > Outlook hotkeys** (off by
default). F4 is included but disabled by default. PFC must remain running;
minimizing is fine. See [scope, safety and verification](docs/outlook-hotkeys.md).

Since **v0.19.5**, control indicators use shared scanline coverage rather
than per-sample pixel geometry, with unchanged reference PNGs. Scale diagnostics
name the indicator size. Small native snap borders are preserved; reachable
work-area fitting is informational, while unreachable-window recovery remains a
warning. Folder failures keep detached worker stages/source frames and OS codes.
File-operation photo summaries retain bounded typed reasons, Shell return codes
and cancellation flags, without raw paths/messages or a permanent-delete fallback.

Since **v0.19.4**, F3 Preview recovers saved/live offscreen positions,
fits the current work area on activation and display/scale changes, and records
automatic photo-ready placement diagnostics. The log viewer is fitted too.
Windows folder scans reuse each fresh enumeration's attributes and ordinary-file
metadata; reparse points retain followed-target semantics. No persistent metadata
cache is added.

Since **v0.19.3**, folder metadata is scanned in two bounded background
workers while the interface continues processing input. Obsolete results are
discarded and repeated audits wait until after the previous scan finishes.
Preview syntax styling uses line-local positions and cancellable batches.

Since **v0.19.2**, Help > Error / Warning log automatically records an
unresponsive UI after 5 seconds and summarizes unusually slow folder opens,
refreshes, and icon loads. The photo summary shows the current or slowest known
step, durations and counts. The new records omit filenames and file contents
and are stored locally.
Tracked operations also report after 3 seconds overall, 1 second in one step,
or five calls taking at least 100 ms each. Reports distinguish delayed work
from a stalled UI; some native freezes can also stop the watchdog itself.

Since **v0.19.1**, F3 Markdown tables keep columns aligned when mixing
CJK, Latin text and emoji. Long cells use multiple lines; wide tables can scroll
horizontally without changing the source file. Find and Copy work in Rendered view.

The v0.19.0 reliability campaign covers Tk resource/deferred-callback ownership,
data-safe interrupted moves, cancelled background work and startup/settings
diagnostics. Selective search and column sizing avoid repeated metadata work.
Folder-heavy searches coalesce progress snapshots rather than queuing thousands
of status updates; exact result, unreadable-item and folder counts are retained.
Disabled and pressed buttons are visually distinct in both themes, and search
guidance uses the actual button name.
Verification results, measured benefits and unavailable hardware scenarios are
tracked in the [reliability campaign report](docs/reliability-marathon-20261105.md).
The Windows tooltip acceptance suite still has known hover failures; this is
not a zero-known-issues release. Physical mixed-DPI/multi-monitor and native-x64
hardware acceptance remain outside the available VM coverage.
Final dual-Python focused/short checks passed, but x64 long-run acceptance was
blocked by the VM result transport; recovered partial telemetry is not a pass.

Laptop layouts reserve bottom shortcuts, zoom and panel filters before the file
viewport, including enlarged reading scales. The main window now fits the current
work area on startup/display changes; narrow panels retain useful filename space,
with horizontal scrolling for detail fields that cannot fit. See
[scope and verification](docs/laptop-layout-20261105.md).

F4 Search now recovers offscreen saved positions, fits oversized windows to the
available monitor work area, and monitors display changes without resetting
active results or snapping normal user moves back. See
[scope and verification](docs/search-visibility-20261102.md).

Git overlay timeout recovery now makes one bounded background retry without
manual folder navigation/refresh. Unknown entries are not guessed clean;
diagnostics include attempt, per-command budget and query time.
See [scope and verification](docs/git-overlay-retry-20261102.md).

Startup now chooses the first row after restoring saved sorting and filters,
including descending lists and the selected tab; ordinary refresh retains its
selection and scroll position. F3 adds read-only `.reg` syntax preview with
Rendered/Source, Wrap, Find and Hex. Keys, value names, strings, numeric/hex data,
comments and deletions are distinguished without importing registry data.
See [scope and verification](docs/startup-registry-20261030.md).

Includes the deep task/compact-UI improvements and automatic native-crash
diagnostics. An earlier candidate had an intermittent native Compare access
violation; its cause remains unconfirmed. Diagnostic capture is not a claim
that the crash is fixed. The owner requested publication with that known risk
after capture validation. ARM Windows application emulation is not native x64
Windows acceptance. See the investigation and limits below.

**Task-focused improvements:** copy/move I/O runs outside Tk; conflict choices
remain on the UI thread with Cancel initially focused. Cancel/closing requests
stop after the current selected item (including a selected folder's contents),
not halfway through a write. Progress identifies the destination, processed item
count and elapsed time without inventing a byte percentage. Failure reports list
failed items first, show full selected details with scrollbars, and retry only
failed sources. Handled operation failures log safe counts; voluntary cancellation
is not an error. Saved workflows have direct Find and keyboard-accessible Details.
Folder filter/sort reuses the current metadata snapshot; refresh/watch obtains
fresh data, retains the list on read failure and clears the warning after recovery.
Search-result tabs retain their explicit file set when filtered, sorted or refreshed.
See the [deep exploration, measurements and remaining limits](docs/deep-ux-exploration-20261028.md).

**F3 readers:** JSON/JSONL/YAML/TOML structure, CSV/TSV tables, SVG, Mermaid,
saved Notebook outputs, diff/patch review and static HTML. Rendered/Source and
Hex remain available per tab, with search/copy and explicit limits/errors.
Graphics use an installed Edge or Chrome/Chromium in a disposable offline profile;
no runtime download, cell execution, document scripts or external resources.
Mermaid blocks inside Markdown open as separate diagram tabs through Reading or
Ctrl-click. CSV headers can be treated as data; structured values retain raw
identifiers and offer Copy value/Copy path. These readers are read-only, not editors.

Rendering is bounded: structured input 2 MiB (Notebook 8 MiB), trees 3,000 nodes,
tables 20,000 cells, Notebook 60 cells and static graphics 4 million pixels.
Tables search headers and all matching cells, reveal long matches and copy raw
values; fields up to the input limit are accepted rather than the CSV library's
default 131,072-character cap. UTF-8/16/32 BOM text is supported. Notebook's 30-output-per-cell
and embedded-image limits, and graphics' 3,000-text-node search index, explicitly
mark partial results. Source/Hex remain available; image search is not OCR.
Partial views are labelled; invalid/unsupported content or a missing graphics
engine falls back to Source with an explanation. HTML is sanitized, static and
offline: scripts, forms, external/local resources and interactive navigation are
not supported. Notebook code is never executed. Bundled parser/diagram sources
and licenses are listed in [preview dependencies](docs/preview-dependencies.md).

**Icon corners:** Git/SVN keeps its existing symbols and sizes at top-left.
OneDrive uses an attached top-right triangle with a white diagonal bevel and
dark shadow: bright cyan-blue for a local copy in sync, red for errors, orange
for pending, light violet for online-only, yellow for
paused and pink for warnings. Bottom corners are reserved. Missing metadata
remains unknown, not proof of synchronization. Status stays within the icon,
without shifting names or using extra filename space.
Similar icon colors trigger a bounded lighter overlay face; the original icon
colors stay unchanged. This uses loaded pixels, not additional file queries.

**Compact F4 Search:** folder/name/content/size/date conditions stay visible,
Search/Stop align on the right, and result actions sit above the list. Results
support right-click, F2 Rename and F11 Copy Path; size filters accept kB/MB/GB.

**Visible work status:** F4 Search shows activity and explicit running, completed,
cancelled, limited, unreadable/partial and failed states immediately below its
controls. Empty results explain whether the search is still running or finished.
Elapsed time and scanned/unreadable counts replace speculative time estimates;
query controls stay fixed until the active search stops. Preview, text/workbook
and folder comparison show activity above their content. Activity animation stops
and disappears when work finishes. See the [UI/UX walkthrough](docs/ui-ux-walkthrough-20261014.md).

**Search result navigation:** Search still includes accessible hidden/system
items. Its Attributes column labels Hidden, System or both; ordinary items are
blank. Labels describe the item itself, not attributes inherited from a parent.
Double-click a result to locate it and close Search; Enter or Results → Go to File
locates it without closing Search. Missing/unavailable results keep Search open.
Locating a hidden file reveals that one target in the destination file list,
without changing hidden/system visibility or quick-filter settings; leaving its
folder or switching view modes clears this temporary exception. Folder results retain folder navigation.

**Reliability hardening:** Link/junction deletion and Shell operations preserve
the selected path. Attachments use collision-safe staging; interrupted ZIP
creation/extraction preserves prior files, and archive drafts refuse externally
changed originals. Settings saves use independent temporary files. Rename/search
inputs are validated, Office content reads are bounded, and version-control
overlays coalesce rapid navigation. See the [audit and remaining risks](docs/reliability-audit-20261008.md).

**Automatic Error/Warning log:** **Help → Error / Warning log** shows the current
version, session ID and file location. Events appear in time/version/level/event
columns; selecting one shows its structured metadata and stack frames. Duplicate
records from the two streams are shown once; missing historical versions stay
unknown. Newest events appear first; Refresh selects the first row and returns to the top. **Clear logs**
asks before clearing both streams and their rotated copies (irreversible);
logging continues with a new `logs.cleared` entry. Save exports raw JSONL for diagnosis.
On Windows, errors are saved automatically
to `%LOCALAPPDATA%\PFC\logs\pfc-errors.jsonl`; rotated history is `.1` and `.2`.
Each entry identifies the emitting PFC version, local system time with timezone,
UTC, severity and session, so older failures are distinguishable after upgrading.
It observes Tk callbacks, unhandled Python/thread exceptions, emitted Python/logging
warnings and instrumented Preview/operation failures. It is not an audit of every
handled condition or a guarantee of detecting every bug; forced termination and
failures before application initialization may leave no entry. Storage failures
must not interrupt normal file operations. Records omit raw messages and document
contents; source module/line, exception type and OS error codes identify failures.

**After a native crash:** restart PFC, open **Help → Error / Warning log**, select
`process.native_crash` and photograph the summary. No debug switch or file export
is required. It retains the crashing version, system time, runtime, Windows error
code when recognized, and captured Python stack context. The time is the fatal
journal's last system write; restart time is recorded separately. Native stack
capture uses a private, already-open journal and is imported automatically on the
next start. It does not guarantee capture after force-kill, power loss, failures
before initialization, storage failure or severe corruption. An external fatal
handler is respected, with a warning when PFC cannot install its own. See
[capture design, validation and limits](docs/native-crash-diagnostics-20261029.md).

**Automatic diagnostics:** No Debug/Verbose switch is needed. Recent operation
metadata stays in a bounded in-memory buffer (64 records, at most 1 KiB each).
Warnings/errors automatically save that context, timestamps, version and error
frame locations. Context is drained after saving to avoid repeated disk writes.
Choose **Help → Error / Warning log → Save diagnostics** to export the evidence.
The local error stream rotates across three 1 MiB files; old debug logs remain
readable/exportable and clearable. Document contents, filenames and full paths
are not recorded. Legacy INI debug settings are ignored and removed on save.
Structured search never switches to Source: a background worker scans up to
100,000 nodes / 8 MiB of structure text and 5,000 matches within the input limit.
It retains each visited matching path in the same search, including previously
expanded matches, without changing the Rendered state or unrelated branches.
**Find All Matched** (Ctrl+Enter in Find) reveals all matching paths in cancellable
UI batches; narrow windows use the shorter **Find All** label. A new query/case
setting resets its search-added nodes. Up to 9,000 extra UI nodes are retained;
bulk path unions are also capped at 9,000 rows. Limits are explicit, never silently
evicting earlier matches. Structured values wrap to their column width in
variable-height rows, preserving line breaks and complete loaded values rather
than search excerpts. Layout runs in cancellable batches and only viewport text
is painted. Search reveals the matching lines inside long cells; Copy stays
lossless. Manually resized key columns remain fixed during font/window changes.
Expand/Collapse All operates on loaded nodes only (it does not recursively load
omitted entries), using cancellable batches. Cancel rolls back unfinished bulk
expansion and retains the last committed view. Activity controls reserve their
space, and height-only viewport changes do not restart wrapping.
Cancellation, changed files and partial searches are explicit. Manual Source
remains available; lines over 32,768 characters use an explicitly labelled
16K-character source window, repositioned around each match, with Wrap disabled.
Search still covers the full loaded source; Copy without a selection copies it
unchanged. This avoids native Windows Tk measuring a megabyte-long physical line.

**Stable Auto Font Size:** Folder/tab navigation, scrolling, selection and file
refresh keep the chosen text size. Fitting runs when enabled and after settled
window-width/monitor changes or a manually adjusted panel divider/column width.
It samples up to 30 filenames in Panels 1–2 at 100–300%; subsequent long names
use the existing scrolling behavior instead of resizing the whole interface.

**Reading-scale controls:** PFC checkboxes, radio buttons, menu selection marks
and application dialogs follow the selected interface scale. Settings keeps its
preview first and uses a category dropdown when a full sidebar cannot fit.
Open workflow and comparison windows refresh their controls without reducing
your selected text size. Windows-owned file choosers and title bars use the
operating system's accessibility/display settings instead.

**Compare usability:** Excel shows all loaded cells by default, including Strict
workbooks; empty/filter results explain what was compared. In folder/ZIP/7z
comparisons, select one file independently on each side and choose **Compare
selected files** (or **Pair files** in a narrow window). Right-click a folder to
set only that side's Base Folder; right-click its path header to go up/reset.
Changed lines, changed characters, searches and selection have distinct colors
in light/dark themes. Navigate → Comparison color legend explains them.
Enlarged workbook text keeps a matching row height. Auto zoom no longer scales
native fixed-pixel insets twice, and transient icon/row-size changes no longer
abort folder-tree scan polling.

**Expanded F9 comparison:** Text/Markdown review supports 20 MiB per side with
background alignment, paged wide-line viewing, take-left/right drafts, undo/redo,
reviewed markers and conflict-checked saves. Excel `.xlsx`/`.xlsm` comparison is
read-only across sheets, stored values/formulas and optional row keys. ZIP/7z edits
stay in isolated drafts until an explicit reviewed, verified write-back with a
backup. No third-party comparison application is required. See [usage and limits](docs/workflow-upgrade.md#comparison-review--v01815).

**Windows validation readiness:** The leased test runner now prepares the
dedicated test desktop after QGA execution is ready, before staging GUI tests.
This supports testing after VM resume without a separate manual login. Other
console accounts remain untouched; the worker still checks the actual input
desktop. See [maintenance workflow](docs/maintenance-workflow.md).

**Content-fit Auto zoom and compact dialogs:** Auto chooses the largest supported
100–300% scale that fits up to 30 displayed-order names starting at the current
scroll position in Panels 1–2 (One Panel: its visible file list). Panels 3–4 do not
constrain it; empty lists retain the current size and overflow at 100% still uses
marquee. Resize/navigation/scroll changes are debounced. The larger percentage has
faint +/− controls above/below, revealed on pointer approach or keyboard focus.
Search groups related criteria by row, with expandable size/date filters and a
Results menu (Enter/F3/F9 remain available). Compare, rename, Markdown discovery
and space-analysis controls are grouped by task. See the popup audit in
[Settings design](docs/settings-design.md). The earlier guest-execution blocker
was repaired on VM1; acceptance remains specific to the Windows checks run.

**Interaction and reading fixes:** Scrolling filenames accept double-clicks.
Directory notifications have a periodic fallback (active local folder: 2 seconds
by default), including downloads, extraction and duplicate visible folder tabs.
Settings previews and options scroll together; narrow comparisons stack vertically.
F3 uses readable Wrap/Rendered checkmarks and a single search row. Narrow windows
use arrow buttons and `Aa` with full tooltips, without reducing the chosen font.
Package/portable checks cover these paths. Windows native acceptance remains
pending for these particular checks; VM1's former QGA execution failure is repaired.

**Readable settings and tab groups:** Settings inherits the main interface text
size on opening and after Apply. Large-text pages scroll, with preview first and
Apply/Cancel/OK outside the scroll area. Thin numbered lines identify P1–P4 tab
ownership in both multi-panel and shared one-panel layouts. Right-click a tab →
Tab Group to name/join/remove a group. Names persist in INI and saved workspaces;
grouping never silently reorders tabs. Moving a tab to another panel updates its
panel number while retaining its custom group. Overflowing tabs and their labels
scroll together using the scrollbar or mouse wheel.

**Maintenance tracing:** grouped tests record durations and compare equivalent
runs automatically; real token counters are imported only when available.
A lease-aware Windows runner blocks before UI input when the environment is not
ready. These tracing tools do not change PFC's user-facing behavior.
See [workflow, limits and commands](docs/maintenance-workflow.md).

**Hover help:** PFC tooltips no longer remain globally on top. Pending and visible
help is cancelled when focus or the hover target changes; Esc, pointer approach
and an eight-second timeout dismiss it. See [validation and limits](docs/tooltip-validation.md).

**Markdown workspace:** F3 → Rendered → Reading → Find Markdown files / Backlinks.
Ctrl+click `[[Spec]]`, `[[Spec#Heading|Label]]` or `[[docs/Spec]]` to confirm a
project folder and search. Default depth 3; optional 1/5/8. Each explicit scan
stops at 5,000 entries, 3 seconds or 50 results; incomplete results are labeled.
No persistent index, automatic scope expansion or first-match guessing. Windows
cloud/reparse restrictions remain in place. See [scope and usage](docs/markdown-workspace.md).

The preceding v0.18.7 release fixes blank code/YAML Preview, adds F3 multi-file tabs
and replaces the folder-tree split renderer. Use Check for Updates to upgrade
from 0.18.6; the original v0.18.6 tag is preserved for historical comparison.
See [Windows A/B evidence and remaining acceptance](docs/folder-scroll-validation.md).

**F8 Git / SVN:** select a file or folder to see local changes, cached upstream
ahead/behind, and open Tortoise Commit, Push (Git), History or Graph dialogs.
Commit defaults to the selection; whole-working-copy commit is a separate action.
The PFC context menu shares these actions; Explorer's native menu is unchanged.
The compact bottom bar fits F8 without changing font scale or displacing zoom.
Requires installed Tortoise clients on Windows; nothing is auto-installed or
submitted. See [scope, dependencies and safety](docs/vcs-actions.md).

Windows folder icons are cached per path, so Downloads, Documents, OneDrive and
ordinary folders keep their own Shell icons after navigation and font zoom.
The cache is bounded; displayed rows retain their images independently, including
Git/SVN and OneDrive badges.

**Compact workflow tools:** Ctrl+Shift+P searches commands and Settings. Tools
holds named Workspaces and Saved comparisons; F9 adds source-safe text editing,
inline differences, exclusion rules and HTML/text reports. Rendered Markdown's
Reading menu adds bookmarks and reading-position restore. There is no drive index
or automatic sync. See the [eight-feature guide and safety limits](docs/workflow-upgrade.md).

Preferences are now grouped in **View → PFC Settings** (also in Tools), with
Appearance, Layout & Tabs, File Columns, Paths & Operations, Preview and General.
Changes remain drafts until Apply/OK; Cancel discards only unapplied changes.
Appearance keeps larger current/draft style details visible above the scrolling
controls, with a paired full-size comparison. The font sample states its applied
percentage (or auto-size reference). Layout & Tabs compares complete workspaces:
one folder tree plus one file list with shared tabs, or 2–4 independent file lists
and tab groups. Before/After label the panel counts; enlarged comparisons show
the same configuration and tab style. These are safe synthetic illustrations.
Every category now keeps a preview above its scrolling options. File Columns
shows a draft file-list example; Paths & Operations illustrates menus, deletion,
errors and all three prefixes; Preview demonstrates Markdown/source; General
samples the selected language and sign-in behavior. Samples never access files,
run operations or change Windows startup before Apply.
Scope, dependencies and safety notes sit beside their options. Enabled settings
use checkmarks, with distinct off/disabled states. Contextual shortcuts remain available. See the
[settings design and validation](docs/settings-design.md).

Windows automatically recovers an offscreen PFC window after startup, monitor
removal or resume. Valid secondary-monitor positions and deliberately minimized
windows are preserved; an unreachable window is centered in the primary work area.

**View → Layout & Tabs → Panel Counts → 1 Panel** provides a full-width
shared tab strip above a roughly 1/3 folder tree and 2/3 file list. Original panel
groups are preserved for switching back, new tabs belong to P1, and F5/F6/F9 ask
for explicit targets. Folder expansion is lazy and bounded, with no drive-wide
index. The current folder and its ancestors open by default; expanded rows have
no collapse symbol, while unopened branches retain their expand control.
Fine dotted hierarchy lines and antialiased folder/drive icons follow zoom,
scrolling and the current color theme. Icons sit on the branch joints, with child
connectors descending from each parent. See [one-panel behavior and limits](docs/single-panel.md).
**Expand All**, beside Folders, starts off and expands only the current folder's
descendants in bounded background batches. Uncheck to stop; changing folders,
refreshing or leaving one-panel mode also stops expansion. Existing expanded
branches stay open. Links/reparse folders are not traversed automatically.
Double-click a folder's text, icon or connector area to expand/collapse it.
Manual collapse survives background saving and cancels Expand All.
When scrolling hides parent folders, their icons and names remain pinned above
the tree, aligned with the hierarchy lines. Click one to return to it; scrolling
back restores the normal rows. Every ancestor is shown directly, with denser
spacing and scaled context text/icons only when needed for very deep paths.
The active path's expanded levels load their immediate sibling folders in the
background at startup. Dotted lines connect actual branches and stop at the last
child; sorted merges retain selection and do not recursively scan other folders.

Right-click **blank file-panel space** for Panel Counts, Right Click Menu,
List/Folder/File view, File Columns (including restoring hidden columns), Font
Size and Color Scheme. File-row right-click still follows Explorer/PFC preference.
Right-click a **tab** for Tab Color, lock behavior and shared Tab Style; blank tab
bar space offers style and Workspaces. View-mode and zoom controls also accept right-click.
Shift+F10/Menu works on the focused tab bar and controls, or an empty file list.
These are shortcuts to existing main-menu settings, not separate preferences;
Tab Style, panel count, font and scheme remain application-wide. See
[context-menu details](docs/context-settings.md).

Tab Lock refinement: compact neutral badges replace heavy edge
strokes. A closed padlock means navigation opens a new tab; the large return
arrow with a small padlock means restore the locked path when leaving the tab.
Both use the same dark-grey tile in light themes and light-grey tile in dark
mode, scale with the font and sit close to the left edge. See
[the selected design](docs/tab-lock-design.md).

Right-click a file column header for its display options; click the heading to
change sorting. All column
settings, including restoration of hidden Ext/Size/Date Modified columns, are in
**View → File Columns**. Dates support YYYY/MM/DD or MM/DD/YYYY with 24-hour,
compact 12-hour (1136a / 0515p), or date-only display; preferences persist in INI.
Name controls Hidden/System, filename extensions, mixed sorting, scrolling and
OneDrive badges and a separate Git/SVN overlay switch. Windows HIDDEN attributes
are recognized as well as dot files.

OneDrive status is queried asynchronously from fast local Windows properties,
without reading file contents or intentionally hydrating placeholders. Square
top-left cloud badges remain distinct from round bottom-right Git badges. Missing
provider metadata stays unknown. See [column and overlay details](docs/file-columns.md).

Markdown preview includes read-only tasks, labeled callouts, a section menu and
folding, alongside pipe tables and literal frontmatter properties. Search reveals
folded matches; Select All/Copy includes their text. Ctrl+click follows **exact
local Markdown paths within the original document's folder**, with Back and no
automatic index, recursive search or missing-link fallback. Wiki links and the
Reading menu offer a separate explicitly confirmed bounded workspace scan.
Reading/parsing runs in one
cancellable worker with timeout, memory limits and explicit source fallback.
See the [reading guide and restrictions](docs/markdown-preview-guide.md) and
[sample document](docs/markdown-preview-example.md). Cloud/reparse-linked targets
are conservatively refused; manually opening a cloud document may download it.
The compact zoom control keeps its menu
on the percentage without a down arrow. See the [TODO implementation and design
review](docs/ui-ux-review-2026-09-19.md) for boundaries and proposed tab/header improvements.

Large deletions run outside the UI thread and report live item progress plus an estimated remaining time.

A dependency-free Python/Tk GUI inspired by Double Commander's familiar multi-panel workflow. It is intended for restricted office computers where Python is permitted but downloaded executables are not.

## Run

Requires Python 3.10+ with Tk support:

```powershell
python run.py
```

On Windows, `python pfc.py` automatically hands the GUI to the matching `pythonw.exe` and exits the console process, leaving one taskbar app. If `pythonw.exe` is unavailable, PFC safely falls back to hiding only a private console. Direct `pythonw pfc.py` remains supported.

On Ubuntu, install Python with Tk and optionally 7-Zip support, then launch the same file:

```bash
sudo apt install python3 python3-tk p7zip-full
python3 pfc.py
```

ZIP browsing uses Python's standard library. Editable 7z browsing uses an installed `7z`, `7zz`, or `7za` command.

For transfer to a restricted office computer, copy only
`pfc.py` plus `pfc.ini` and run:

```powershell
python pfc.py
```

The portable file is generated from the maintainable package source:

```powershell
python tools/build_single_file.py
```

Current core: two resizable panels by default, optionally three or four through View > Layout & Tabs > Panel Counts, color-customizable and lockable tabs, drive/path navigation, marked column sorting, native Windows Shell file-type icons, multi-select, inline rename or Multi-Rename (F2), popup viewer (F3), background file search (F4), copy (F5), move (F6), inline new-folder creation (F7), Folder Compare/Safe Sync (F9), safe Recycle Bin delete (Del), explicit permanent delete (Shift+Del), Quick Filter (Ctrl+Y), and refresh (Ctrl+R). Git/SVN status overlays propagate to a repository root shown in its parent folder, so clean or changed projects are visible before entering them; Git clean state also reflects locally known upstream ahead/behind divergence without performing a network fetch. Each panel has a path-side view button cycling through List, Folder Tree, and File Tree modes; tree branches expand in place without leaving the current root. Tab cycles through every visible panel. From P2-P4, F5/F6 and F9 target the adjacent panel on the left; P1 targets P2. The action bar always shows the exact destination. Right enters a folder, Left returns to its parent, and Ctrl+Up duplicates the current folder into a new tab. Page Up/Down keeps the selection bar, keyboard focus, and visible row synchronized. Drag a tab with the mouse to reorder it or move its complete session to another visible panel; every panel retains at least one tab and the resulting order is saved immediately. Right-click a tab to choose its persistent color and lock mode. A locked tab opens navigation in a new tab; "Lock (open folder is allowed)" resets to its locked path after switching away or restarting. Panel count and every panel's tab-specific order, colors, locks, and Quick Filters are saved in `pfc.ini`.

Right-click a local file or folder to open the native Windows File Explorer menu by default. **View > Paths & Operations > Right Click Menu** switches between File Explorer and PFC; Shift+F10 and the Menu key follow the same saved preference. There is no delayed hover menu. PFC's compact task menu keeps open/preview, clipboard, target-panel transfer, rename, and both delete modes directly visible. Compare, Folder Space Analyzer, compression, and extraction live under **Analyze & Archive**; Windows administrative, terminal, shortcut, and path actions live under **More Actions**. Archive workspaces and non-Windows platforms use the PFC menu because native Explorer is unavailable. F8 opens **Version Control**, also available as a PFC context submenu. Compare windows retain their own F8 next-difference shortcut.

Long names in file panels are clipped without rewriting their middle or shrinking the font. **View > File Columns → Name settings → Long Filename Scrolling** (on by default) scrolls only the focused selected row in the active file list. It holds the beginning for one second, moves left at 36 pixels/second at 100% font size (scaled with zoom), holds the ending for 1.5 seconds, and repeats. Icons, row height and other columns stay still. Editing, dragging, menus and leaving the list pause animation; offscreen or inactive rows do not animate. Turning scrolling off leaves names statically clipped with full-name hover help. Both new preferences are saved in the INI.

Copy, move, and clipboard paste detect name conflicts and offer Replace, Skip, Keep Both, Cancel, and Apply to All. Multi-item operations open a copyable result window listing exact failed paths with Retry Failed. The file context menu includes Run as Admin for supported Windows executables/scripts, ZIP compression, ZIP/7z extraction with asynchronously calculated folder/file counts, CMD/PowerShell shortcuts opened at the clicked location, and creation of native shortcuts placed on the clipboard as a cut operation. Search, copy/move and archive work expose activity and truthful terminal states outside the UI thread. Counted compression/extraction operations may show an estimated remaining time; unknown totals use activity instead. ZIP/7z extraction writes directly to its checked destination to avoid Windows long-path failures caused by a second temporary copy. **Files > File Operation Settings > Continue After File Errors** controls whether remaining items continue after a failure and defaults on. The header follows five predictable areas: **Files** for file operations, **Go** for navigation and paths, **View** for presentation, **Tools** for preview/compare/analyze/native integration, and **Help** for updates and release information.

Favorites and the 20 most recent folders are stored in `pfc.ini`. Ctrl+D adds/removes the current folder, Ctrl+B opens Favorites, and Ctrl+Shift+R opens Recent Folders. All entries are also available from the Go menu.

Internal drag-and-drop copies selected items by default; holding Shift changes the action to Move. Drop onto the other visible panel to use its current folder, or onto any visible folder row to use that folder. A floating action/count/destination card follows the pointer and folder targets are highlighted. Drops reuse PFC's conflict, partial-failure, and recovery handling. Native Windows Shell integration also accepts files and folders dragged in from File Explorer (Copy by default, Shift+drop to Move) and exports selected PFC items to File Explorer with standard Windows Copy/Move modifier behavior. Outlook and Teams virtual attachments can be dragged directly into a PFC panel or pasted with Ctrl+V.

ZIP and 7z files open like folders with Enter, double-click, or Right. Their contents use the normal PFC copy, paste, move, rename, new-folder, and delete workflows. PFC extracts to an isolated workspace and safely replaces the original archive after each successful change; deletion inside an archive is explicitly confirmed because it cannot use the Recycle Bin. Left at the archive root returns to the containing folder and restores the selection to the archive.

Large ZIP and 7z files are prepared in the background. A visible progress window can cancel opening while the main PFC window remains responsive.

Tools > Folder Space Analyzer opens an interactive proportional treemap for the active folder. Block area represents actual disk usage; click an item to locate it in PFC, double-click a folder to analyze it, and use Back, Parent Folder, Stop, or Analyze for navigation and control. The same analyzer is available from the file/folder context menu under Analyze & Archive.

Header and context menus use a dedicated accelerator column so actions remain left-aligned and hotkeys right-aligned at every font scale. The Help header menu (Alt+H) opens one concise, bulleted changes window per version series. Its separate `Yoda — Portable App Advocate` item identifies Yoda as the advocate who helped bring this portable app into being, asks users to report problems, and reminds them to use file operations carefully. Validated changes receive a patch release so Check Update can obtain them.

View > Layout & Tabs > Tab Style provides Right Skirt (default), Rounded, and Squarish. All three use the same height at every font scale. Right Skirt has a vertical left edge and steep curved bottom-right skirt; Rounded curves only the top corners and keeps a square bottom. The selection applies immediately to all main panels and Compare tabs and is saved in `pfc.ini`; legacy Compact settings migrate automatically to Right Skirt.

On Windows, PFC enables **View > General > Auto Start when boot** the first time it runs. It registers only a per-user startup entry, so no administrator permission is required. While PFC is running, its icon is also available in the notification area with Open PFC, Auto Start when boot, and Exit PFC actions. Turning Auto Start off from either location removes the startup entry immediately and the choice stays off until it is enabled again.

View > General > UI Language provides English (default), Traditional Chinese, Simplified Chinese, and Korean. Language names are shown in their native scripts, and file-management terms follow each platform language's familiar conventions. The selection is saved in `pfc.ini` and applies immediately—without restarting—to the main window and any open Preview, Search, Compare, or Multi-Rename window.

On Windows, PFC uses Segoe UI for the interface, Cascadia Mono or Consolas for fixed-width content, and the best available process DPI-awareness mode for smoother text on scaled and mixed-DPI displays. Ubuntu uses the first available native Ubuntu, Noto, or DejaVu family. Navigation, general file operations, in-app copy/cut/paste, file opening, and the FreeDesktop Trash are supported; Windows Shell icons, Outlook attachment formats, and Explorer drag integration remain Windows-specific.

Help > v0.x.x Changes opens a large, resizable release-notes window. Its heading, description text, and controls follow the selected UI font size and update with live language changes.

Help > Check Update downloads and validates the latest portable `pfc.py` from this repository's public `main` branch before replacing the local script.

File-list sizes use compact whole numbers rounded half up, with the existing 1024-based conversion: kB and MB use normal text, GB is bold, and TB is bold red. The Size column fits its heading and contents, leaving the remaining width to Name. Date Modified values are right-aligned. Sorting and file operations still use the original byte counts, not rounded display values.

F4 opens a reusable, cancellable background Search window with semicolon-separated wildcard/partial-name masks, file-content and Office XML search, case sensitivity, current/limited/all folder depth, file/folder type controls, minimum/maximum KB and modified-within-days filters. A live criteria summary and Clear Filters action make retained searches explicit. Results stream into sortable detail columns and support Enter/double-click Go to File, F3 Preview, multi-selection Copy Path, comparing two selected results, and sending the complete current result listing to a new panel tab. Search geometry and common criteria persist in `pfc.ini`; results are limited to 10,000 to protect responsiveness.

F3 opens a reusable, multi-tab popup viewer. Multi-select opens one tab per file;
later F3 opens additional tabs and reuses an already-open path. Each tab retains
its reading position, search, wrapping and Auto/Text/Hex or Markdown mode.
Ctrl+Tab / Ctrl+Shift+Tab switch tabs; Ctrl+W, middle-click or Close tab closes one;
Esc closes the window. Open documents lists full paths (including same-named
files) and reaches tabs beyond the visible strip. Up to 32 tabs can be open;
inactive new tabs do not read or parse files until selected. File <</>> navigation
opens adjacent files without replacing existing tabs. Syntax colors cover Python
and common code/config files, including YAML. Markdown supports highlighted source
(up to 512 Ki characters) and rendered reading, with a compact reading toolbar.
Only the active tab refreshes: Markdown metadata at most every five seconds while
focused and without a text selection; other formats every two seconds. F5 refreshes
manually. Preview geometry and the wrapping preference are saved in `pfc.ini`.

Additional shortcuts: Ctrl+W closes a tab, Ctrl+A selects all, Ctrl+Shift+C copies the first selected path or current folder, F11 copies every selected full path as newline-separated text, and Ctrl+H toggles hidden files. F12 focuses and selects the current path for direct paste-and-Enter navigation; a pasted file path opens its parent folder and places the selection bar on that file.

Every panel keeps an always-visible Quick Filter at its bottom. Ctrl+Y focuses the active panel's filter for immediate typing. The active panel instantly hides non-matching names; Enter returns to the file list and Esc or the × button clears the filter without hiding it. Filter text is stored with each tab in `pfc.ini`.

`View > File Columns → Name settings → File/Folder Mix Sorting` is enabled by default so files and folders share the selected column order. Disable it to keep folders grouped before files.

F2 opens Multi-Rename when two or more items are selected. `[N]`, `[C]`, and `[E]` masks, find/replace, case matching, counter start/digits, and extension preservation update a live Old/New/Status preview. Invalid names, duplicates, and existing targets block execution. Batch renames use temporary names so swaps are safe, roll back on failure, and Ctrl+Z restores the last successful batch in the current session.

Keyboard navigation is end-to-end: Tab switches panels, Ctrl+Tab and Ctrl+Shift+Tab cycle the active panel's tabs, Ctrl+L focuses the path, Esc returns to the file list, Alt+F/Alt+G/Alt+V/Alt+T/Alt+H open Files/Go/View/Tools/Help, and F1 (or clicking the Python File Commander header) opens the built-in keyboard guide.

The dark application header keeps the PFC window visually distinct. Its right side shows a compact two-second clipboard preview: up to three overlapping native file/folder icons, the first item's shortened name, and the remaining file/folder count. Outlook attachments use overlapping document icons; text shows only its UTF-8 byte size, while unsupported formats show `OBJ`. Busy clipboards keep the last useful summary instead of interrupting work.

View > File Columns → Name settings → Show File Extension is enabled by default. Turning it off hides only the final suffix in the Name column (for example, `archive.tar.gz` becomes `archive.tar`) while the Ext column remains unchanged. The setting is saved per panel. Buttons and menu items throughout the main, Preview and Compare windows show concise help after a five-second hover.

Ctrl+C, Ctrl+X, and Ctrl+V use the native Windows file clipboard, so files and folders can be copied or moved between PFC, its panels and tabs, and Windows File Explorer. Ctrl+V also accepts Outlook's virtual attachment clipboard (`FileGroupDescriptorW`/indexed `FileContents`) and materializes one or multiple attachments into the active folder before applying PFC's normal conflict policy. The header identifies the first attachment and any remaining attachment count instead of the generic `OBJ`.

F9 stages one selected file or folder as a visible Compare Target; selecting a
second item and pressing F9 compares the pair. Two selected items compare immediately;
no selection compares the current panel folders. Text comparison has read-only
aligned views, source line numbers and inline character differences. Edit Left/Right
opens original source with Undo, encoding/EOL preservation and conflict-checked save.
Large or wide text automatically opens Review (20 MiB per side); small text
offers **Review & Edit**. CSV/TSV retain a 2 MiB input bound. Excel opens a readonly
changed-cell grid with worksheet selection. Binary hex is a 256 KiB preview, not
a full-file equality claim. Review retains drafts until explicit reload/save.

Folder Compare accepts folders, ZIP and 7z in any pairing. Archive sides are
isolated editable drafts; **Review archive changes…** is required to save the
original archive, with verification and a backup. Its background scan supports cancellation, masks,
exclusions and optional streamed SHA-256. **Rules** groups Recursive, By content,
Text equivalent and Exclusions. Text equivalent ignores representation differences
such as BOM, EOL and trailing space, not actual words. **Folders** holds base-folder,
expand/collapse and swap actions. Diffs filters, search and F7/F8 difference navigation
remain nearby. Ctrl+Right, Ctrl+Left and Space assign Copy →, ← Copy or Skip.
`Dry Run & Sync` confirms individually scanned files before background copying;
exclusions and child Skip are enforced, and no automatic deletion occurs. Cancel
stops after the current file. Enter/double-click opens a reusable nested comparison;
Esc returns to Folder Overview. **Session** stores named comparisons and exports
relative-path HTML/text reports. See [workflow limits](docs/workflow-upgrade.md).

Visible local folders refresh immediately from native Windows filesystem change events. A low-frequency signature audit recovers from rare missed or overflowed events, while UNC network paths use a five-second polling fallback. Ctrl+R remains available as a manual fallback.

`View > File Columns > Name` independently shows or hides Hidden and Windows System files. Both are hidden by default.

`View > Appearance > Font Size > Auto Font Size` is enabled by default and selects Small, Medium, Large, or Huge from the current window height, screen-width share, and available width per visible panel. A half-screen window stays at the native 100% size even on a high-DPI 5K display. Choosing a size manually turns Auto Font Size off. Fonts, the in-client application header and menus, tab geometry, path controls, row heights, native Shell icons, and the icon gutter scale and reflow together. Both the switch and current choice are saved in `pfc.ini`. The Ext detail column occupies four wide Latin characters; Size and Date retain bounded detail widths, and Name receives all remaining panel space. The Windows-controlled native title-bar font follows the operating system DPI setting rather than an individual Tk application setting, so PFC keeps native window controls and provides its scalable title/menu header immediately below them.

All persistent state is kept in the single `pfc.ini` beside `pfc.py`. If it is absent, PFC creates it with safe defaults on first launch. It is updated after navigation, tab, sorting, display, active-panel, hotkey, and window changes so tabs and paths survive an unexpected shutdown. Hotkeys can be changed in its `[hotkeys]` section.

`Help > Check Update` checks the project's GitHub `main` copy for a newer portable `pfc.py`. PFC applies a timeout and size limit, validates its declared version and Python syntax, asks before updating, atomically replaces the local script, then closes the old process and launches the new copy.

> File operations use your current account permissions. Del uses the Windows Recycle Bin or Ubuntu FreeDesktop Trash by default; Shift+Del always shows an irreversible permanent-delete warning. Network locations are never silently treated as safely recyclable.

## Scope and roadmap

The original project is a mature Pascal application with a large plugin ecosystem. This is a clean-room Python implementation of the workflow, not a line-by-line port.

### v1.0 readiness, in ROI order

1. **Completed in v0.8.1 — Safe delete to Windows Recycle Bin**, with permanent delete kept as an explicit secondary action.
2. **Completed in v0.8.1 — Copy/move/paste conflict handling**: Replace, Skip, Keep Both, Cancel, and Apply to All.
3. **Completed in v0.9.0 — Quick in-panel filter** that narrows the current file list while typing, separate from the deeper F4 search.
4. **Completed in v0.8.1 — Favorites and recent folders**, fully keyboard accessible.
5. **Completed in v0.8.1 — Partial-failure reporting and recovery** with continued processing, exact failed paths, copyable diagnostics, and retry.
6. **In progress — Release reliability gate** covering long paths, UNC/network folders, denied permissions, non-ASCII names, links, disconnected drives, large folders, clipboard contention, and interrupted settings writes. Automated coverage now includes non-ASCII conflicts, same-folder safety, partial failures, atomic default INI creation, and portable privacy; environment-dependent Windows cases remain release smoke tests.
7. **Privacy-safe portable handoff**: a documented clean-start workflow and validation that `pfc.py` contains no repository URL, account name, or local user path. Do not share a personal `pfc.ini`, because it intentionally stores folder and tab history.

Items 1–5 are complete. Promote to **v1.0.0** only after item 6 passes and no high-severity data-loss or keyboard-navigation defect remains.

Low-ROI features deferred until the office workflow is complete:

- Total Commander binary plugin compatibility (WCX/WDX/WFX/WLX): ABI hosting and crash isolation are disproportionately complex.
- Embedded FTP/SFTP/WebDAV clients: security, credential storage, protocol edge cases, and network policy make this poor early scope.
- Virtual file systems and privileged/admin operations: restricted office accounts typically cannot use the benefit.
- Full internal editor, syntax highlighter library, and media/thumbnail codecs: existing associated apps cover the common workflow.
- A full multi-rename scripting DSL and content-plugin columns: v0.9 includes the high-ROI preview/mask/undo subset without plugin complexity.
- Pixel-perfect desktop-integration parity across Windows and Ubuntu: platform-specific Shell capabilities remain native to each operating system.
- Lua scripting and third-party plugin SDK: ecosystem work should follow a stable core API.

These are deferred, not declared impossible. "100%" functional parity would require defining plugin/protocol/platform compatibility and is a multi-year product effort rather than a mechanical language conversion.

## License note

This repository currently contains newly written code and does not copy Double Commander source. If GPL-2.0 Double Commander code is later translated or incorporated, the combined distribution must comply with GPL-2.0.
