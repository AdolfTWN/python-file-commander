# Document opening and diagnostics (0.19.8)

Double-click/Enter on a Windows document delegates the registered application's
open verb to an isolated helper, rather than running Shell/COM/provider code in
PFC's Tk process. A displayed row supplies directory/file classification, avoiding
another foreground metadata call. Non-archive suffixes no longer incur an archive
probe/stat. PFC does not read document contents or force OneDrive hydration first.
All document types use the same Windows broker. Archive browsing remains separate.
The portable delivery is still one `pfc.py`; the worker is embedded.
Default OneDrive overlay Shell-property queries are also isolated in a bounded
metadata helper. A provider hang/fault leaves availability unknown and records
`cloud.metadata.failed`, instead of terminating PFC through an in-process COM
reader. The existing fast-properties-only/non-hydrating policy is retained.
Office/PDF row icons use the registered extension icon without passing the
actual document path to Shell icon handlers; folder and other-file policies remain.

PFC stays usable while waiting. The progress window names initialization,
availability lookup or Shell dispatch, with elapsed time. After five seconds a
slow-open warning is persisted; after 120 seconds the owned helper is stopped.
Stop waiting is available sooner. Only one launch may be pending, and ambiguous
requests are never automatically replayed. Stopping the helper does NOT terminate
Word or another associated application, cancel an already accepted request or
guarantee cancellation of OneDrive activity. Retry only after checking the app.

Windows accepting the request is logged as `file.open.dispatched`, NOT proof that
Word downloaded/opened the document. Office/OneDrive may fail afterward without
reporting that failure to Shell. PFC cannot fix connectivity, account/policy or
provider failures. The reported five-second live OneDrive crash has not been
independently reproduced without the protected environment/account; controlled
delay/failure/native-helper-crash tests validate containment, not cloud recovery.

Automatic records include request ID, hashed file ID, extension, bounded phase,
elapsed time, helper exit code and OS error codes, never document contents or
filenames/full paths. Paths are passed through stdin (not shell command strings).
Helper results are private bounded files, not a stdout pipe inherited by Office.
There is no automatic upload, credential access, application termination or
OneDrive configuration change.

An independently locked session journal is synced at start/before dispatch, on
phase/completion and at a bounded 30-second heartbeat. It works even when another
component owns faulthandler. A later launch recovers `process.unclean_exit` with
the old version/session, last activity and last/pending action. Live instances
are excluded by lifetime locks; orderly close removes their marker. A header-only
native journal from older versions is also reported as an unclean exit, not a
confirmed native crash. If no old journal existed, earlier missing details cannot
be reconstructed retroactively.

An unclean-exit record cannot distinguish an OS kill, power loss or crash without
other evidence. Its time is last saved activity (or only old session start), NOT
the exact termination time. Native fatal dumps remain a separate evidence source.
Local storage failure can still prevent recording and is surfaced as unavailable;
no mechanism guarantees a stack dump after arbitrary hardware/OS termination.

The log viewer uses a visible vertical splitter. Drag between the event list and
the detail card; the ratio is saved after the native drag finishes, not before.
Refresh and full-details toggles keep the chosen split. Initial height accounts
for scaled rows rather than hard-coding two rows. Both regions have scrollbars.

References: [Python os.startfile](https://docs.python.org/3/library/os.html#os.startfile),
[ShellExecuteEx](https://learn.microsoft.com/en-us/windows/win32/api/shellapi/nf-shellapi-shellexecuteexw),
[SHELLEXECUTEINFO flags](https://learn.microsoft.com/en-us/windows/win32/api/shellapi/ns-shellapi-shellexecuteinfow).
