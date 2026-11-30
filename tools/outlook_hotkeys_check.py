"""Draft UI/config lifecycle and native hook/chord tests using isolated windows.

No Outlook/mail is accessed. Native fixtures explicitly substitute scope for one
owned HWND and mark synthetic trigger input; the shipping service ignores it.
This is not real-Outlook Quick Step acceptance.
"""
import ctypes
import importlib
import os
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
pfc=importlib.import_module('pfc' if 'pfc' in sys.argv else 'pycommander.app')
keys=importlib.import_module('pfc' if 'pfc' in sys.argv else 'pycommander.outlookkeys')
ui=importlib.import_module('pfc' if 'pfc' in sys.argv else 'pycommander.outlooksettings')


def pump(app,seconds=.1):
    end=time.monotonic()+seconds
    while time.monotonic()<end:app.update();time.sleep(.005)


def until(app,predicate,timeout=4):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        app.update()
        if predicate():return
        time.sleep(.01)
    raise AssertionError('Timed out waiting for isolated fixture')


def native_checks(app):
    import tkinter as tk
    from tkinter import ttk
    from folder_native_test_support import capture_window
    target=tk.Toplevel(app);target.title('Controlled mail-shortcut fixture (not Outlook)')
    ttk.Label(target,text='Isolated keyboard fixture — no mail account').pack(padx=30,pady=30)
    other=tk.Toplevel(app);other.title('Unrelated window fixture')
    ttk.Label(other,text='Original keys must pass through here').pack(padx=30,pady=30)
    events=[]
    for window in (target,other):
        window.bind('<KeyPress>',lambda e,w=window:events.append((w,e.keysym,e.state,e.keycode)) or 'break')
    api=keys.WinOutlookAPI()
    api.user.GetAncestor.argtypes=[api.w.HWND,api.w.UINT];api.user.GetAncestor.restype=api.w.HWND
    api.user.SetForegroundWindow.argtypes=[api.w.HWND];api.user.SetForegroundWindow.restype=api.w.BOOL
    def handle(window):return int(api.user.GetAncestor(window.winfo_id(),2))
    def focus(window):
        window.lift();window.attributes('-topmost',True);window.focus_force();pump(app)
        api.user.SetForegroundWindow(handle(window));pump(app);window.attributes('-topmost',False)
        assert int(api.user.GetForegroundWindow())==handle(window),'Fixture did not obtain foreground'
    pump(app);target_hwnd=handle(target)
    # Real production identity lookup MUST reject this Python/Tk process.
    focus(target);assert api.foreground() is None
    class FixtureAPI(keys.WinOutlookAPI):
        def foreground(self):
            if int(self.user.GetForegroundWindow() or 0)==target_hwnd:
                return keys.OutlookForeground(target_hwnd,os.getpid(),'outlook.exe','rctrl_renwnd32',self.epoch)
            return None
    tag=0x50464354
    class FixtureService(keys.OutlookKeyService):
        def _callback(self,code,message,pointer):
            if code==0:
                original=ctypes.cast(pointer,ctypes.POINTER(self._api.HookData)).contents
                if original.dwExtraInfo==tag:
                    data=self._api.HookData.from_buffer_copy(original);data.flags&=~0x10
                    return super()._callback(code,message,ctypes.addressof(data))
            return super()._callback(code,message,pointer)
    def inject(vk,down,marked=True):
        entry=api.Input();entry.type=1;entry.ki.wVk=vk;entry.ki.dwFlags=0 if down else 2
        if vk==0xc0:
            entry.ki.wVk=0;entry.ki.wScan=0x29;entry.ki.dwFlags|=8
        entry.ki.dwExtraInfo=tag if marked else 0
        assert api.user.SendInput(1,ctypes.byref(entry),ctypes.sizeof(entry))==1
        pump(app,.05)
    service=FixtureService();second=FixtureService()
    settings=keys.default_outlook_settings();settings['enabled']=True
    try:
        with patch.object(keys,'WinOutlookAPI',FixtureAPI):
            service.start(settings);until(app,lambda:service.state!='starting');assert service.state=='on',service.state
            second.start(settings);until(app,lambda:second.state!='starting')
            assert second.state=='another-instance';second.stop()
        focus(target);events.clear()
        inject(0x70,True);assert not events,'Original trigger leaked on key-down'
        for _ in range(4):inject(0x70,True)
        inject(0x70,False);pump(app,.2)
        hits=[event for event in events if event[3]==ord('5') and event[2]&5==5]
        assert len(hits)==1,events
        assert not any(event[1]=='F1' for event in events)
        assert not api.modifiers_down(),'Synthetic modifiers were left down'
        for trigger,digit in ((0x71,'6'),(0x72,'3'),(0xc0,'9')):
            events.clear();inject(trigger,True);inject(trigger,False);pump(app,.1)
            assert len([event for event in events if event[3]==ord(digit) and event[2]&5==5])==1,events
            assert not api.modifiers_down()
        focus(other);events.clear();inject(0x71,True);inject(0x71,False)
        assert any(event[0] is other and event[1]=='F2' for event in events),events
        focus(target);events.clear();inject(0x73,True);inject(0x73,False)
        assert any(event[1]=='F4' for event in events),'Disabled mapping swallowed the original key'
        events.clear();inject(0x70,True,False);inject(0x70,False,False)
        assert any(event[1]=='F1' for event in events),'Production injected-input filter failed'
        events.clear();inject(0x70,True);focus(other);inject(0x70,False);pump(app)
        assert not any(event[2]&5==5 for event in events),'Focus change delivered a queued shortcut'
        focus(target);service.stop();assert service.state=='off'
        events.clear();inject(0x70,True);inject(0x70,False)
        assert any(event[1]=='F1' for event in events),'Stopping service did not restore original key'
        assert not api.modifiers_down()
        print('PASS native: real hook/SendInput with explicit owned-window scope and marked-input fixture; repeat, pass-through, disabled row, injected filter, focus cancellation, singleton and stop',flush=True)
    finally:
        service.stop();second.stop();target.destroy();other.destroy()


with tempfile.TemporaryDirectory(prefix='pfc-outlook-keys-') as raw:
    raw=Path(raw)
    pfc.Commander._find_ini_path=staticmethod(lambda:raw/'pfc.ini')
    pfc.Commander._sync_auto_start=lambda *a,**k:True
    pfc.Commander._start_windows_tray=lambda *a:None
    app=pfc.Commander();errors=[];app.report_callback_exception=lambda *e:errors.append(str(e))
    try:
        app.auto_font_size_var.set(False);pump(app)
        assert app._outlook_keys.state=='off'
        assert not app.config_data.has_section('outlook_hotkeys')
        app.show_outlook_hotkeys();dialog=app.outlook_hotkey_window;pump(app)
        assert len(dialog.rows)==5 and dialog.rows[-1]['key'].get()=='`'
        assert not dialog.rows[3]['enabled'].get()
        dialog.rows[0]['target'].set('Ctrl+Shift+7');dialog.close()
        assert not app.config_data.has_section('outlook_hotkeys'),'Cancel changed persisted mappings'
        app.show_outlook_hotkeys();dialog=app.outlook_hotkey_window;pump(app)
        dialog.rows[0]['target'].set('Ctrl+Shift+7');dialog.apply()
        assert keys.read_outlook_settings(app.config_data)['bindings'][0]['target']=='Ctrl+Shift+7'
        saved=keys.read_outlook_settings(app.config_data)
        with patch.object(pfc,'write_config_atomic',side_effect=OSError('synthetic fixture')):
            try:app.set_outlook_hotkeys(keys.default_outlook_settings())
            except OSError:pass
            else:raise AssertionError('Persistence failure not reported')
        assert keys.read_outlook_settings(app.config_data)==saved
        dialog.rows[1]['key'].set('F1')
        with patch.object(ui.messagebox,'showerror') as alert:dialog.apply();assert alert.called
        assert keys.read_outlook_settings(app.config_data)==saved
        dialog.restore_defaults();dialog.apply();dialog.close()
        app.show_settings('general');settings=app.settings_window
        app.show_outlook_hotkeys(parent=settings);dialog=app.outlook_hotkey_window;pump(app)
        dialog.close();assert app.grab_current() is settings;settings.cancel()
        for scale in (1.25,1.5,2.):
            key=next(k for k,v in app._font_scales.items() if v==scale)
            app.font_size_var.set(key);app.apply_font_size(save=False);pump(app)
            app.show_outlook_hotkeys();dialog=app.outlook_hotkey_window;pump(app,.25)
            assert dialog.canvas.winfo_height()>75,('No visible mapping viewport',scale)
            assert dialog.apply_button.winfo_rooty()+dialog.apply_button.winfo_height()<=dialog.winfo_rooty()+dialog.winfo_height()
            assert dialog.ok_button.winfo_viewable()
            if scale==1.5:
                if os.name=='nt':
                    from folder_native_test_support import capture_window
                    capture_window(dialog,Path(__file__).parent/'evidence-outlook-hotkeys.bmp')
                elif os.environ.get('PFC_OUTLOOK_SCREENSHOT'):
                    from PIL import ImageGrab
                    ImageGrab.grab(bbox=(dialog.winfo_rootx(),dialog.winfo_rooty(),
                        dialog.winfo_rootx()+dialog.winfo_width(),dialog.winfo_rooty()+dialog.winfo_height())).save(os.environ['PFC_OUTLOOK_SCREENSHOT'])
            dialog.close()
        # Reproduce the owner's dense, large-font laptop usage in a narrow
        # window. Keep actions and a usable mapping viewport, not smaller text.
        original_language=pfc.get_language();original_scheme=app.color_scheme_var.get()
        pfc.set_language('zh_TW');app.color_scheme_var.set('dark');app.apply_color_scheme(save=False)
        app.show_outlook_hotkeys();dialog=app.outlook_hotkey_window;dialog.geometry('560x520');pump(app,.3)
        assert dialog.canvas.winfo_height()>=80,('Narrow 200% mapping viewport collapsed',dialog.canvas.winfo_height())
        assert dialog.ok_button.winfo_rooty()+dialog.ok_button.winfo_height()<=dialog.winfo_rooty()+dialog.winfo_height()
        if os.name=='nt':
            from folder_native_test_support import capture_window
            capture_window(dialog,Path(__file__).parent/'evidence-outlook-hotkeys-narrow.bmp')
        dialog.close();pfc.set_language(original_language)
        app.color_scheme_var.set(original_scheme);app.apply_color_scheme(save=False)
        if os.name=='nt':native_checks(app)
        assert not errors,errors
        assert keys.read_outlook_settings(app.config_data)==keys.default_outlook_settings()
        print('PASS: opt-in defaults, backtick/F4, draft/cancel, persisted Apply, save rollback, duplicate validation, modal return, 125/150/200% layout and lifecycle',flush=True)
    finally:app.close_app()
