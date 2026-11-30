"""Draft/scale/lifecycle plus controlled native input; no Logitech device writes.

Only a fixture subclass accepts specially marked synthetic mouse triggers.
The real HID subprocess is probed read-only, even if hardware is attached.
"""
import ctypes
import importlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
pfc=importlib.import_module('pfc' if 'pfc' in sys.argv else 'pycommander.app')
mouse=importlib.import_module('pfc' if 'pfc' in sys.argv else 'pycommander.mxmouse')
ui=importlib.import_module('pfc' if 'pfc' in sys.argv else 'pycommander.mxsettings')
keys=importlib.import_module('pfc' if 'pfc' in sys.argv else 'pycommander.outlookkeys')


def pump(app,seconds=.1):
    end=time.monotonic()+seconds
    while time.monotonic()<end:app.update();time.sleep(.005)


def until(app,predicate,timeout=5):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        app.update()
        if predicate():return
        time.sleep(.01)
    raise AssertionError('Timed out waiting for controlled mouse fixture')


def native_checks(app,raw):
    import tkinter as tk
    from tkinter import ttk
    api=mouse.WinMouseAPI();events=[]
    target=tk.Toplevel(app);target.title('Controlled mouse shortcut fixture')
    ttk.Label(target,text='Owned test window — no real document or mail').pack(padx=25,pady=25)
    other=tk.Toplevel(app);other.title('Other controlled window')
    ttk.Label(other,text='Focus cancellation fixture').pack(padx=25,pady=25)
    for window in (target,other):
        window.bind('<KeyPress>',lambda e:events.append((e.keycode,e.state,e.keysym)) or 'break')
    api.user.GetAncestor.argtypes=[api.w.HWND,api.w.UINT];api.user.GetAncestor.restype=api.w.HWND
    api.user.SetForegroundWindow.argtypes=[api.w.HWND];api.user.SetForegroundWindow.restype=api.w.BOOL
    api.user.GetCursorPos.argtypes=[ctypes.POINTER(api.w.POINT)];api.user.GetCursorPos.restype=api.w.BOOL
    api.user.SetCursorPos.argtypes=[ctypes.c_int,ctypes.c_int];api.user.SetCursorPos.restype=api.w.BOOL
    old_pointer=api.w.POINT();assert api.user.GetCursorPos(ctypes.byref(old_pointer))
    def focus(window):
        window.lift();window.attributes('-topmost',True);window.focus_force();pump(app)
        hwnd=api.user.GetAncestor(window.winfo_id(),2);api.user.SetForegroundWindow(hwnd);pump(app)
        window.attributes('-topmost',False);assert int(api.user.GetForegroundWindow())==hwnd
        assert api.user.SetCursorPos(window.winfo_rootx()+window.winfo_width()//2,
                                     window.winfo_rooty()+window.winfo_height()//2)
    tag=0x50464d54
    class FixtureService(mouse.MXMouseService):
        def _callback(self,code,message,pointer):
            if code==0:
                original=ctypes.cast(pointer,ctypes.POINTER(self._api.MouseHookData)).contents
                if original.dwExtraInfo==tag:
                    data=self._api.MouseHookData.from_buffer_copy(original);data.flags&=~1
                    return super()._callback(code,message,ctypes.addressof(data))
            return super()._callback(code,message,pointer)
    def click(button,down,marked=True):
        event=api.Input();event.type=0
        event.mi.dwFlags=(0x20 if down else 0x40) if button==0 else (0x80 if down else 0x100)
        event.mi.mouseData=button;event.mi.dwExtraInfo=tag if marked else 0
        assert api.user.SendInput(1,ctypes.byref(event),ctypes.sizeof(event))==1
        pump(app,.04)
    service=FixtureService();second=FixtureService();keyboard=keys.OutlookKeyService()
    settings=mouse.default_mx_settings();settings['enabled']=True
    try:
        service.start(settings,raw/'never-written.json');until(app,lambda:service.button_state!='starting')
        assert service.button_state=='on',service.button_state
        second.start(settings,raw/'never-written.json');until(app,lambda:second.button_state!='starting')
        assert second.button_state=='another-controller',second.button_state;second.stop()
        ctypes.set_last_error(0);handle=api.kernel.CreateMutexW(None,False,mouse.MX_SHARED_MUTEX)
        assert handle and ctypes.get_last_error()==183;api.kernel.CloseHandle(handle)
        key_settings=keys.default_outlook_settings();key_settings['enabled']=True
        keyboard.start(key_settings);until(app,lambda:keyboard.state!='starting');assert keyboard.state=='on'
        focus(target)
        for button,key,control in ((0,0x57,True),(1,0x1b,False),(2,0x27,False)):
            events.clear();click(button,True);assert not events
            for _ in range(3):click(button,True)
            click(button,False);pump(app,.1)
            assert len([e for e in events if e[0]==key and bool(e[1]&4)==control])==1,(button,events)
            assert not api.modifiers_down(),'Sender left modifiers down'
        assert keyboard.state=='on','Mouse synthetic input broke keyboard service'
        focus(target);events.clear();click(0,True);focus(other);click(0,False);pump(app)
        assert not any(e[0]==0x57 for e in events),'Pending shortcut followed focus'
        focus(target);events.clear();click(0,True,False);click(0,False,False)
        assert not any(e[0]==0x57 for e in events),'Shipping injected-input filter failed'
        service.stop();assert service.button_state=='off'
        events.clear();click(0,True);click(0,False)
        assert not any(e[0]==0x57 for e in events),'Stopped hook still sent shortcuts'
        assert not (raw/'never-written.json').exists()
        result=subprocess.run([sys.executable,'-c',mouse.MX_NATIVE_WORKER,'--probe','--backup',str(raw/'probe.json')],
            stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
            creationflags=subprocess.CREATE_NO_WINDOW,timeout=15)
        assert result.returncode in (0,75,76),(result.returncode,result.stderr[-500:])
        assert not (raw/'probe.json').exists()
        print('PASS native mouse: real hook/SendInput, release-once, foreground cancellation, injected filter, shared legacy singleton, concurrent Outlook hook, shutdown; read-only HID probe code='+str(result.returncode),flush=True)
    finally:
        service.stop();second.stop();keyboard.stop();target.destroy();other.destroy()
        api.user.SetCursorPos(old_pointer.x,old_pointer.y)


with tempfile.TemporaryDirectory(prefix='pfc-mx-ui-') as directory:
    raw=Path(directory)
    pfc.Commander._find_ini_path=staticmethod(lambda:raw/'pfc.ini')
    pfc.Commander._sync_auto_start=lambda *a,**k:True
    pfc.Commander._start_windows_tray=lambda *a:None
    app=pfc.Commander();app._mx_backup=raw/'original-wheel.json';errors=[]
    app.report_callback_exception=lambda *e:errors.append(str(e))
    try:
        app.auto_font_size_var.set(False);pump(app)
        assert app._mx_mouse.button_state==app._mx_mouse.wheel_state=='off'
        assert not app.config_data.has_section('mx_mouse')
        app.show_mx_mouse();dialog=app.mx_mouse_window;pump(app)
        assert len(dialog.rows)==3;assert not dialog.enabled.get() and not dialog.native.get()
        dialog.rows[0]['target'].set('Escape');dialog.close()
        assert not app.config_data.has_section('mx_mouse'),'Cancel persisted a draft'
        app.show_mx_mouse();dialog=app.mx_mouse_window;dialog.rows[0]['target'].set('Escape');dialog.apply();pump(app)
        saved=mouse.read_mx_settings(app.config_data);assert saved['bindings'][0]['target']=='Escape'
        with patch.object(pfc,'write_config_atomic',side_effect=OSError(13,'fixture')):
            try:app.set_mx_mouse(mouse.default_mx_settings())
            except OSError:pass
            else:raise AssertionError('Save failure was hidden')
        assert mouse.read_mx_settings(app.config_data)==saved
        with patch.object(ui.os,'name','nt'),patch.object(ui.messagebox,'askyesno',return_value=False) as ask:
            dialog.native.set(True);dialog.apply();assert ask.called
        assert mouse.read_mx_settings(app.config_data)==saved
        dialog.close();app.set_mx_mouse(mouse.default_mx_settings())
        # Explicit restore saves maintenance=off before asking the service to
        # touch hardware. Replace that service boundary; no real writes here.
        app.show_mx_mouse();dialog=app.mx_mouse_window;pump(app)
        with patch.object(app._mx_mouse,'start') as start,patch.object(ui.messagebox,'askyesno',return_value=True):
            dialog.restore()
            assert start.call_args.kwargs=={'restore':True}
            assert start.call_args.args[0]['native_inverted'] is False
            assert app.config_data.getboolean('mx_mouse','native_inverted') is False
        dialog.close()
        app.show_settings('general');settings=app.settings_window
        app.show_mx_mouse(parent=settings);dialog=app.mx_mouse_window;pump(app)
        dialog.close();assert app.grab_current() is settings;settings.cancel()
        language=pfc.get_language();scheme=app.color_scheme_var.get()
        for scale in (1.25,1.5,2.):
            app.font_size_var.set(next(k for k,v in app._font_scales.items() if v==scale));app.apply_font_size(save=False);pump(app)
            pfc.set_language('zh_TW' if scale==2 else 'en')
            app.color_scheme_var.set('dark' if scale==2 else 'light');app.apply_color_scheme(save=False)
            app.show_mx_mouse();dialog=app.mx_mouse_window
            if scale==2:dialog.geometry('560x520')
            pump(app,.3)
            assert dialog.canvas.winfo_height()>100,(scale,dialog.canvas.winfo_height())
            for button in (dialog.apply_button,dialog.ok_button,dialog.retry_button,dialog.details_button):
                assert button.winfo_viewable(),('Action hidden',scale,button.cget('text'))
                assert button.winfo_rootx()>=dialog.winfo_rootx()
                assert button.winfo_rootx()+button.winfo_width()<=dialog.winfo_rootx()+dialog.winfo_width()
                assert button.winfo_rooty()+button.winfo_height()<=dialog.winfo_rooty()+dialog.winfo_height()
            dialog.restore_button.focus_force();pump(app)
            assert dialog.canvas.yview()[1]>.95,'Keyboard traversal did not reveal restore'
            dialog.canvas.yview_moveto(0);pump(app)
            if scale in (1.5,2.):
                name='mx-mouse' if scale==1.5 else 'mx-mouse-narrow'
                if os.name=='nt':
                    from folder_native_test_support import capture_window
                    capture_window(dialog,Path(__file__).parent/('evidence-'+name+'.bmp'))
                elif os.environ.get('PFC_MX_SCREENSHOT_DIR'):
                    from PIL import ImageGrab
                    dest=Path(os.environ['PFC_MX_SCREENSHOT_DIR']);dest.mkdir(parents=True,exist_ok=True)
                    ImageGrab.grab(bbox=(dialog.winfo_rootx(),dialog.winfo_rooty(),
                        dialog.winfo_rootx()+dialog.winfo_width(),dialog.winfo_rooty()+dialog.winfo_height())).save(dest/(name+'.png'))
            dialog.close()
        pfc.set_language(language);app.color_scheme_var.set(scheme);app.apply_color_scheme(save=False)
        if os.name=='nt':native_checks(app,raw)
        assert not errors,errors
        assert not app._mx_backup.exists(),'GUI test unexpectedly wrote hardware backup'
        print('PASS mouse UI: defaults, draft/cancel, Apply, rollback, native confirmation, modal return, 125/150/200% visible footer and keyboard scroll reveal',flush=True)
    finally:app.close_app()
