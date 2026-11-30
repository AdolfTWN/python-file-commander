# Mouse controls

Tools > MX Master 3S controls (also General settings and command search) contains
two independent, opt-in Windows functions. Keep PFC running; minimizing is fine.
There is no separate installation, updater, tray icon or auto-start registration.
The portable deployment remains one `pfc.py` plus its normal settings/data.

## Buttons

Defaults: middle click → Ctrl+W, back → Escape, forward → Right Arrow. Each row can
be disabled or assigned one of those actions. The master switch is off initially.
The Windows low-level hook cannot identify the physical mouse: **these mappings
apply to every mouse and every foreground app**, including PFC. Ctrl+W may close a
tab/window in the receiving application. Shortcuts run once on release, not on
repeated down events. Modified clicks, injected clicks, other buttons, movement,
vertical/horizontal wheel events pass through unchanged.

The bounded sender checks the same foreground window/epoch, key modifiers and
250 ms age before sending. Focus changes cancel pending actions. Input errors or
queue overload pause mappings instead of replaying an ambiguous command. Windows
integrity levels still apply; do not elevate PFC just to bypass a restriction.
Outlook Quick Step keys remain separately scoped; mouse-generated input is ignored
by that keyboard hook. This is not a general macro recorder or key logger.

## Native thumb wheel

Support deliberately matches the established utility's narrow scope: one Logitech
Bolt receiver (`046D:C548`), **pairing slot 5**, a verified `MX Master 3S` and HID++
THUMB_WHEEL feature `0x2150`. Bluetooth, other slots and multiple receivers are not
configured. Do not re-pair hardware to make a test pass. PFC leaves normal wheel
events alone rather than suppressing and reinjecting scroll input.

Enabling maintenance explicitly confirms a persistent device change. Before the
first settings write PFC exclusively creates and syncs
`%LOCALAPPDATA%\PFC\mx-mouse\original-wheel.json`, containing mode/inversion and a
hashed receiver identity, not the raw HID path. Readback must match after a write.
Existing originals are never overwritten; corrupt/mismatched originals block
writes. This captures the state **before PFC**, not factory defaults or settings
before the standalone utility. Same-model re-pairing in the same slot is not
uniquely identified; restore only with the original pairing unchanged.

Disconnects/timeouts retry in the background with bounded backoff. After success,
one read/verification cycle per minute detects resets/resume; setters run only
if state differs. Unavailability does not disable the independent button hook.
The subprocess has a 12-second deadline; stopping kills only that owned helper.
No receiver access, worker process or hook starts when both options are off.

**Unchecking maintenance or closing PFC does not undo the device setting.** Use
Restore original wheel settings to stop maintenance and restore the saved state.
Keep the backup until recovery is no longer needed. Restore retains it and shows
its own outcome. Lost/corrupt backup means PFC cannot promise automatic recovery.

## Conflicts and diagnostics

Exit the standalone MX utility and Options+ **including its agent** first. PFC
uses the standalone utility's session mutex to avoid duplicate controllers and
checks for Options+ processes before starting/device attempts. It never terminates
them, changes their registry entries, deletes them or imports their installer.
Starting a competing controller later is unsupported; stop it and choose Retry.
Retry uses saved settings, not unapplied editor changes. Cancel discards drafts;
device writes occur only after Apply/OK or explicit Restore.

Button and wheel statuses are separate. Help > Error / Warning log keeps bounded,
photo-friendly state/error-code summaries, without paths, captions, mail contents
or per-input logging. Retry reopens the saved controller; unsupported hardware or
backup/readback failures do not cause an endless settings-write loop.

## Origin and validation scope

Adapted from the owner's [Windows utilities](https://github.com/AdolfTWN/windows-utilities)
MX Master 3S Hotkeys 1.1.6, manifest SHA-256
`8a97074829f8ec6a3b7dbba392093c18770535872f35494ba86332536d8bcb3b`.
The older local 1.1.2 was not used. Standalone install/autostart/update logic is not
included. Protocol/backend fixture tests are not real Logitech hardware acceptance;
Windows VM tests exercise controlled windows/input and receiver absence. Physical
receiver reconnect/resume and native wheel feel require an actual supported mouse.

References: [Microsoft LowLevelMouseProc](https://learn.microsoft.com/en-us/windows/win32/winmsg/lowlevelmouseproc),
[SendInput and UIPI](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-sendinput),
[Solaar receiver inventory](https://github.com/pwr-Solaar/Solaar/blob/master/docs/devices.md),
[THUMB_WHEEL feature](https://pwr-solaar.github.io/Solaar/features/).
