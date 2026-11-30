# Outlook hotkeys

PFC 0.19.6 adds opt-in, Windows-only key mappings for desktop Outlook. Open
**Tools > Outlook hotkeys**, review the rows, select **Enable Outlook hotkeys**
and choose **Apply** or **OK**. The same editor is linked from Settings > General
and command search. Cancel discards un-applied edits. PFC must remain running;
minimizing it does not stop the mappings. Closing PFC stops them.

| Trigger, without modifiers | Outlook shortcut | Row default |
|---|---|---|
| F1 | Ctrl+Shift+5 | On |
| F2 | Ctrl+Shift+6 | On |
| F3 | Ctrl+Shift+3 | On |
| F4 | Ctrl+Shift+4 | Off |
| Physical key below Esc (` / ~ on a US keyboard) | Ctrl+Shift+9 | On |

The master switch defaults to **Off**, including after upgrading. Add, remove,
disable or edit rows; triggers are F1–F12 or the physical key below Esc, with
Ctrl+Shift+1–9 destinations. Duplicate triggers are rejected. Mappings are saved
in the portable INI's `outlook_hotkeys` section, separately from PFC's own keys.
F3 remains PFC Preview and F4 remains PFC Search when PFC is active.

## Scope and behavior

- Matching uses both foreground executable basename and top-level window class:
  `OUTLOOK.EXE` + `rctrl_renwnd32` for classic Outlook; `olk.exe` + `Outlook Host`
  for the desktop new Outlook host. Other classes, unknown processes, browser
  Outlook, modal dialogs and inaccessible process identities pass through.
  Window captions are not used. These names are a compatibility allowlist,
  not a publisher-signature or application-integrity guarantee.
- Configure the corresponding Quick Step shortcuts in Outlook first. PFC only
  translates a chord: it does not create Quick Steps, choose folders, access
  mail, or confirm whether Outlook executed the configured operation. Outlook
  determines the action, which may move messages or mark them read.
- A bare key fires once on release; holding it does not repeatedly run the step.
  Ctrl/Shift/Alt/Win combinations retain their normal behavior. In particular,
  Shift plus the key below Esc still types `~` on a US keyboard.
- A changed foreground, another pressed key, stale queued work, disabling or
  closing PFC cancels pending shortcuts. The destination is rechecked directly
  before sending; no application is brought to the foreground. Windows input
  has no atomic “send only to this HWND” contract, so focus changes racing the
  final check cannot be guaranteed impossible.
- Disable other remappers for the same keys before enabling PFC. One PFC instance
  per Windows session may own this feature; another reports that it is already
  active. Do not run Outlook elevated relative to PFC; PFC does not request
  elevation or weaken Windows input isolation.

## Reliability and privacy

A dedicated low-level-hook message thread handles only bounded key decisions.
A separate bounded worker sends one complete chord, ignores synthetic trigger
events, and rechecks foreground, modifiers, age and shutdown. Hook or input
errors pause the feature and appear in its editor and automatic Error / Warning
log. The photo card records a bounded reason and OS code, not keys or mail data.
No clipboard, mail, typed text, window title, process command line or input history
is read or recorded. Only currently held trigger state is retained in memory.

Settings are persisted before applying them; a write failure restores the old
configuration and leaves the running service unchanged. Shutdown unhooks the
keyboard, unregisters the foreground callback and releases the singleton mutex.
An injected-input failure is not retried as a potentially duplicate mail action.
The original trigger is not replayed as a fallback.

Microsoft documents that a timed-out low-level hook can be silently removed, and
that SendInput is subject to integrity-level isolation; “On” means installation
succeeded, not proof that Outlook accepted a Quick Step. Disable/re-enable the
feature after a suspected external hook removal.
References: [low-level keyboard hook](https://learn.microsoft.com/en-us/windows/win32/winmsg/lowlevelkeyboardproc),
[SendInput](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-sendinput).

## Acceptance boundaries

`test_outlookkeys.py` covers defaults, persisted configuration, matching,
press/release/repeat, focus changes, modifiers, synthetic input and cancellation.
`outlook_hotkeys_check.py` exercises the real PFC editor, draft/cancel/apply,
write failure, duplicate detection, nested modal return, 125/150/200% layout,
a narrow 560×520 Traditional Chinese/dark 200% window, and
root cleanup in source and portable forms.

On Windows that check installs real hooks and uses real SendInput against
isolated, owned test windows. Its explicitly test-only scope and marked-trigger
adapter stand in for Outlook/physical input; neither adapter exists in the
shipping runtime configuration. It verifies generated chords and pass-through,
not an Outlook installation, real mail movement, an arbitrary keyboard layout,
physical keyboard input or actual classic/new Outlook Quick Step compatibility.
Those integration cases remain to be verified on the user's Outlook setup.
Windows acceptance uses both mandated ARM64 and x64-emulated Python runtimes;
it does not establish native x64 hardware acceptance.
