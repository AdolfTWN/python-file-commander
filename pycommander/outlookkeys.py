"""Opt-in, foreground-only Outlook Quick Step keys. No text/title recording.

The low-level hook lives on its own message thread. A bounded worker sends
complete chords only after release, after rechecking the exact foreground.
This module never imports Tk or starts a hook merely by being imported.
"""
from __future__ import annotations

import ctypes
import json
import ntpath
import os
import queue
import threading
import time
from dataclasses import dataclass


OUTLOOK_TRIGGER_KEYS = {**{f'F{i}': 0x6f+i for i in range(1,13)}, '`': 0xc0}
OUTLOOK_TARGET_KEYS = tuple(f'Ctrl+Shift+{i}' for i in range(1,10))
OUTLOOK_MODIFIERS = (0x10,0x11,0x12,0x5b,0x5c,0xa0,0xa1,0xa2,0xa3,0xa4,0xa5)


def outlook_trigger_vk(vk,scan,flags):
    # Match the physical key below Esc, independent of its layout character.
    if scan==0x29 and not flags&1:return 0xc0
    return 0 if vk==0xc0 else vk


def default_outlook_settings():
    return {'enabled':False, 'bindings':[
        {'key':key,'target':f'Ctrl+Shift+{digit}','enabled':enabled}
        for key,digit,enabled in (('F1',5,True),('F2',6,True),('F3',3,True),
                                  ('F4',4,False),('`',9,True))]}


def validate_outlook_settings(value):
    if not isinstance(value,dict) or type(value.get('enabled')) is not bool:
        raise ValueError('Invalid Outlook hotkey settings')
    rows=value.get('bindings')
    if not isinstance(rows,list) or not 1<=len(rows)<=12:
        raise ValueError('Use 1–12 Outlook hotkey mappings')
    seen=set();clean=[]
    for row in rows:
        if not isinstance(row,dict):raise ValueError('Invalid Outlook hotkey mapping')
        key,target,enabled=row.get('key'),row.get('target'),row.get('enabled')
        if not isinstance(key,str) or key not in OUTLOOK_TRIGGER_KEYS:
            raise ValueError('Choose F1–F12 or the key below Esc')
        if key in seen:raise ValueError('Each trigger key must be unique')
        if not isinstance(target,str) or target not in OUTLOOK_TARGET_KEYS or type(enabled) is not bool:
            raise ValueError('Choose a Ctrl+Shift+1–9 shortcut')
        seen.add(key);clean.append({'key':key,'target':target,'enabled':enabled})
    return {'enabled':value['enabled'],'bindings':clean}


def read_outlook_settings(config):
    if not config.has_section('outlook_hotkeys'):return default_outlook_settings()
    defaults=default_outlook_settings()
    return validate_outlook_settings({'enabled':config.getboolean('outlook_hotkeys','enabled',fallback=False),
        'bindings':json.loads(config.get('outlook_hotkeys','bindings',fallback=json.dumps(defaults['bindings'])))})


def write_outlook_settings(config,value):
    clean=validate_outlook_settings(value)
    if not config.has_section('outlook_hotkeys'):config.add_section('outlook_hotkeys')
    config.set('outlook_hotkeys','enabled',str(clean['enabled']).lower())
    config.set('outlook_hotkeys','bindings',json.dumps(clean['bindings'],ensure_ascii=True))


@dataclass(frozen=True)
class OutlookForeground:
    hwnd:int
    pid:int
    executable:str
    window_class:str
    epoch:int=0

    def allowed(self):
        return bool(self.hwnd and self.pid and (
            (self.executable.casefold()=='outlook.exe' and self.window_class.casefold()=='rctrl_renwnd32') or
            (self.executable.casefold()=='olk.exe' and self.window_class.casefold()=='outlook host')))


class OutlookKeyRouter:
    """Deterministic press/release state; retains only currently held triggers."""
    def __init__(self,settings):
        settings=validate_outlook_settings(settings)
        self.mapping={OUTLOOK_TRIGGER_KEYS[r['key']]:r['target'] for r in settings['bindings']
                      if settings['enabled'] and r['enabled']}
        self.pressed=set();self.captured={};self.accepting=True

    def cancel(self):
        self.accepting=False

    def event(self,vk,down,foreground=None,modifiers=False,injected=False):
        if injected:return False,None
        interrupted=bool(down and self.captured and vk not in self.captured)
        if interrupted:
            for key in self.captured:self.captured[key]=None
        if vk in self.captured:
            if down:return True,None  # Repeat never runs another Quick Step.
            pending=self.captured.pop(vk);self.pressed.discard(vk)
            action=pending if (self.accepting and pending and pending[0]==foreground and not modifiers
                               and foreground and foreground.allowed()) else None
            return True,action
        if vk not in OUTLOOK_TRIGGER_KEYS.values():return False,None
        was_down=vk in self.pressed
        if down:self.pressed.add(vk)
        else:self.pressed.discard(vk)
        if (not down or was_down or not self.accepting or modifiers or vk not in self.mapping
                or foreground is None or not foreground.allowed()):return False,None
        self.captured[vk]=None if interrupted else (foreground,self.mapping[vk])
        return True,None


class WinInputAPI:
    """Pointer-width-correct Windows API surface; no process injection or DLLs."""
    def __init__(self):
        from ctypes import wintypes as w
        self.w=w;self.user=ctypes.WinDLL('user32',use_last_error=True)
        self.kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        self.proc_type=ctypes.WINFUNCTYPE(ctypes.c_ssize_t,ctypes.c_int,w.WPARAM,w.LPARAM)
        self.focus_type=ctypes.WINFUNCTYPE(None,w.HANDLE,w.DWORD,w.HWND,w.LONG,w.LONG,w.DWORD,w.DWORD)
        self.epoch=0
        class HookData(ctypes.Structure):
            _fields_=[('vkCode',w.DWORD),('scanCode',w.DWORD),('flags',w.DWORD),
                      ('time',w.DWORD),('dwExtraInfo',ctypes.c_size_t)]
        class KeyboardInput(ctypes.Structure):
            _fields_=[('wVk',w.WORD),('wScan',w.WORD),('dwFlags',w.DWORD),
                      ('time',w.DWORD),('dwExtraInfo',ctypes.c_size_t)]
        class MouseInput(ctypes.Structure):
            _fields_=[('dx',w.LONG),('dy',w.LONG),('mouseData',w.DWORD),('dwFlags',w.DWORD),
                      ('time',w.DWORD),('dwExtraInfo',ctypes.c_size_t)]
        class InputUnion(ctypes.Union):
            _fields_=[('ki',KeyboardInput),('mi',MouseInput)]
        class Input(ctypes.Structure):
            _anonymous_=('u',)
            _fields_=[('type',w.DWORD),('u',InputUnion)]
        self.HookData,self.Input=HookData,Input
        signatures=(
            (self.user,'GetForegroundWindow',[],w.HWND),
            (self.user,'GetWindowThreadProcessId',[w.HWND,ctypes.POINTER(w.DWORD)],w.DWORD),
            (self.user,'GetClassNameW',[w.HWND,w.LPWSTR,ctypes.c_int],ctypes.c_int),
            (self.user,'GetAsyncKeyState',[ctypes.c_int],w.SHORT),
            (self.kernel,'OpenProcess',[w.DWORD,w.BOOL,w.DWORD],w.HANDLE),
            (self.kernel,'QueryFullProcessImageNameW',[w.HANDLE,w.DWORD,w.LPWSTR,ctypes.POINTER(w.DWORD)],w.BOOL),
            (self.kernel,'CloseHandle',[w.HANDLE],w.BOOL),
            (self.kernel,'CreateMutexW',[w.LPVOID,w.BOOL,w.LPCWSTR],w.HANDLE),
            (self.kernel,'WaitForSingleObject',[w.HANDLE,w.DWORD],w.DWORD),
            (self.kernel,'ReleaseMutex',[w.HANDLE],w.BOOL),
            (self.kernel,'GetCurrentThreadId',[],w.DWORD),
            (self.kernel,'GetModuleHandleW',[w.LPCWSTR],w.HMODULE),
            (self.user,'SetWindowsHookExW',[ctypes.c_int,self.proc_type,w.HINSTANCE,w.DWORD],w.HANDLE),
            (self.user,'UnhookWindowsHookEx',[w.HANDLE],w.BOOL),
            (self.user,'CallNextHookEx',[w.HANDLE,ctypes.c_int,w.WPARAM,w.LPARAM],ctypes.c_ssize_t),
            (self.user,'GetMessageW',[ctypes.POINTER(w.MSG),w.HWND,w.UINT,w.UINT],w.BOOL),
            (self.user,'TranslateMessage',[ctypes.POINTER(w.MSG)],w.BOOL),
            (self.user,'DispatchMessageW',[ctypes.POINTER(w.MSG)],ctypes.c_ssize_t),
            (self.user,'PeekMessageW',[ctypes.POINTER(w.MSG),w.HWND,w.UINT,w.UINT,w.UINT],w.BOOL),
            (self.user,'PostThreadMessageW',[w.DWORD,w.UINT,w.WPARAM,w.LPARAM],w.BOOL),
            (self.user,'SetWinEventHook',[w.DWORD,w.DWORD,w.HMODULE,self.focus_type,w.DWORD,w.DWORD,w.DWORD],w.HANDLE),
            (self.user,'UnhookWinEvent',[w.HANDLE],w.BOOL),
            (self.user,'SendInput',[w.UINT,ctypes.POINTER(Input),ctypes.c_int],w.UINT))
        for lib,name,args,result in signatures:
            function=getattr(lib,name);function.argtypes=args;function.restype=result

    def modifiers_down(self):
        return any(self.user.GetAsyncKeyState(key)&0x8000 for key in OUTLOOK_MODIFIERS)

    def send_keys(self,keys,marker):
        events=(self.Input*(2*len(keys)))()
        for event,(key,up) in zip(events,[(k,False) for k in keys]+[(k,True) for k in reversed(keys)]):
            event.type=1;event.ki.wVk=key;event.ki.dwFlags=2 if up else 0
            event.ki.dwExtraInfo=marker
        count=len(events)
        sent=self.user.SendInput(count,events,ctypes.sizeof(self.Input))
        if sent!=count:
            # Never replay ambiguous input. Release only keys we might have
            # inserted, in reverse order, if any part of the batch was sent.
            if sent:
                releases=(self.Input*len(keys))()
                for event,key in zip(releases,reversed(keys)):
                    event.type=1;event.ki.wVk=key;event.ki.dwFlags=2;event.ki.dwExtraInfo=marker
                self.user.SendInput(len(keys),releases,ctypes.sizeof(self.Input))
            raise OSError(ctypes.get_last_error(),'Shortcut input was not fully delivered')


class WinOutlookAPI(WinInputAPI):
    def foreground(self):
        epoch=self.epoch
        hwnd=self.user.GetForegroundWindow()
        if not hwnd:return None
        pid=self.w.DWORD();self.user.GetWindowThreadProcessId(hwnd,ctypes.byref(pid))
        name=ctypes.create_unicode_buffer(256)
        if not self.user.GetClassNameW(hwnd,name,len(name)):return None
        # Never inspect captions, mail, clipboard, or command lines.
        if name.value.casefold() not in ('rctrl_renwnd32','outlook host'):return None
        handle=self.kernel.OpenProcess(0x1000,False,pid.value)
        if not handle:return None
        try:
            path=ctypes.create_unicode_buffer(32768);length=self.w.DWORD(len(path))
            if not self.kernel.QueryFullProcessImageNameW(handle,0,path,ctypes.byref(length)):return None
            result=OutlookForeground(int(hwnd),pid.value,ntpath.basename(path.value),name.value,epoch)
            return result if self.user.GetForegroundWindow()==hwnd and self.epoch==epoch else None
        finally:self.kernel.CloseHandle(handle)

    def chord(self,target):
        self.send_keys((0x11,0x10,ord(target[-1])),0x5046434f)


class OutlookKeyService:
    """Owned by one PFC root, with no Tk objects crossing thread boundaries."""
    def __init__(self):
        self.state='off';self.error_code=0;self._stop=threading.Event()
        self._thread=None;self._worker=None;self._thread_id=0;self._api=None
        self._queue=queue.Queue(maxsize=8);self._router=None
        self._gate=threading.RLock()

    def start(self,settings):
        settings=validate_outlook_settings(settings)
        self.stop()
        if any(t and t.is_alive() for t in (self._thread,self._worker)):
            self.state='stopping';return
        if not settings['enabled']:self.state='off';return
        if os.name!='nt':self.state='windows-only';return
        if not any(row['enabled'] for row in settings['bindings']):self.state='no-mappings';return
        self._router=OutlookKeyRouter(settings);self._queue=queue.Queue(maxsize=8)
        self._stop=threading.Event();self.error_code=0;self.state='starting'
        self._thread=None
        try:
            self._thread=threading.Thread(target=self._run,name='PFC-Outlook-hook',daemon=True)
            self._thread.start()
        except (RuntimeError,OSError) as exc:
            self._stop.set();self.state='hook-error'
            self.error_code=int(getattr(exc,'winerror',None) or getattr(exc,'errno',0) or 0)

    def stop(self):
        with self._gate:
            self._stop.set()
            if self._router:self._router.accepting=False
        if self._api and self._thread_id:self._api.user.PostThreadMessageW(self._thread_id,0x12,0,0)
        for thread in (self._thread,self._worker):
            if thread and thread.ident is not None and thread is not threading.current_thread():thread.join(timeout=.75)
        self.state='stopping' if any(t and t.is_alive() for t in (self._thread,self._worker)) else 'off'

    def _callback(self,code,message,pointer):
        api=self._api
        try:
            if code==0 and message in (0x100,0x101,0x104,0x105) and self.state=='on':
                data=ctypes.cast(pointer,ctypes.POINTER(api.HookData)).contents
                # Ignore all synthetic input, including our own chord.
                if not data.flags&0x10:
                    vk=outlook_trigger_vk(data.vkCode,data.scanCode,data.flags)
                    relevant=vk in self._router.mapping or vk in self._router.captured
                    foreground=api.foreground() if relevant else None
                    swallow,action=self._router.event(vk,message in (0x100,0x104),foreground,
                                                     api.modifiers_down() if relevant else False)
                    if action:
                        try:self._queue.put_nowait((time.monotonic(),action))
                        except queue.Full:self.state='overload';self._router.cancel()
                    if swallow:return 1
        except Exception:
            self.state='hook-error';self._router.cancel()
        return api.user.CallNextHookEx(None,code,message,pointer)

    def _send(self):
        while not self._stop.is_set():
            try:created,(foreground,target)=self._queue.get(timeout=.05)
            except queue.Empty:continue
            # Key-up callback precedes the asynchronous state update.
            if self._stop.wait(.005):break
            try:
                with self._gate:
                    if (not self._stop.is_set() and self.state=='on' and time.monotonic()-created<.25
                            and not self._api.modifiers_down() and self._api.foreground()==foreground):
                        self._api.chord(target)
            except Exception as exc:
                self.error_code=int(getattr(exc,'winerror',None) or getattr(exc,'errno',0) or 0)
                self.state='send-error';self._router.cancel()

    def _run(self):
        hook=focus_hook=mutex=None;owned=False
        try:
            api=self._api=WinOutlookAPI();msg=api.w.MSG()
            api.user.PeekMessageW(ctypes.byref(msg),None,0,0,0)
            self._thread_id=api.kernel.GetCurrentThreadId()
            mutex=api.kernel.CreateMutexW(None,False,'Local\\PFC.OutlookHotkeys.v1')
            if not mutex:raise ctypes.WinError(ctypes.get_last_error())
            owned=api.kernel.WaitForSingleObject(mutex,0) in (0,0x80)
            if not owned:self.state='another-instance';return
            def changed_focus(*_args):api.epoch+=1
            self._focus_proc=api.focus_type(changed_focus)
            focus_hook=api.user.SetWinEventHook(3,3,None,self._focus_proc,0,0,0)
            if not focus_hook:raise ctypes.WinError(ctypes.get_last_error())
            self._hook_proc=api.proc_type(self._callback)
            hook=api.user.SetWindowsHookExW(13,self._hook_proc,api.kernel.GetModuleHandleW(None),0)
            if not hook:raise ctypes.WinError(ctypes.get_last_error())
            if self._stop.is_set():return
            self.state='on'
            self._worker=threading.Thread(target=self._send,name='PFC-Outlook-send',daemon=True);self._worker.start()
            while not self._stop.is_set():
                result=api.user.GetMessageW(ctypes.byref(msg),None,0,0)
                if result==0:break
                if result==-1:raise ctypes.WinError(ctypes.get_last_error())
                api.user.TranslateMessage(ctypes.byref(msg));api.user.DispatchMessageW(ctypes.byref(msg))
        except Exception as exc:
            self.error_code=int(getattr(exc,'winerror',None) or getattr(exc,'errno',0) or 0);self.state='hook-error'
        finally:
            self._stop.set()
            if self._router:self._router.cancel()
            if hook:self._api.user.UnhookWindowsHookEx(hook)
            if focus_hook:self._api.user.UnhookWinEvent(focus_hook)
            if owned:self._api.kernel.ReleaseMutex(mutex)
            if mutex:self._api.kernel.CloseHandle(mutex)
            self._thread_id=0
            if self.state=='on':self.state='off'
