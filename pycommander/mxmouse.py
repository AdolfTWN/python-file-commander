"""Opt-in mouse buttons and serialized native MX thumb-wheel maintenance.

No hook, device write, registry change or helper process occurs on import.
The original owner utility is left intact; its session mutex prevents overlap.
"""
from __future__ import annotations

import ctypes
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time

from .outlookkeys import WinInputAPI
from .mxnative import MX_NATIVE_WORKER


MX_BUTTONS=('Middle','Back','Forward')
MX_TARGETS={'Ctrl+W':(0x11,0x57),'Escape':(0x1b,),'Right Arrow':(0x27,)}
MX_SHARED_MUTEX='Local\\MXMaster3SHotkeys.SingleInstance'


def default_mx_settings():
    return {'enabled':False,'native_inverted':False,'bindings':[
        {'button':button,'target':target,'enabled':True}
        for button,target in zip(MX_BUTTONS,MX_TARGETS)]}


def validate_mx_settings(value):
    if not isinstance(value,dict) or any(type(value.get(k)) is not bool for k in ('enabled','native_inverted')):
        raise ValueError('Invalid mouse settings')
    rows=value.get('bindings')
    if not isinstance(rows,list) or len(rows)!=3:raise ValueError('Three mouse buttons are required')
    clean=[];seen=set()
    for row in rows:
        if not isinstance(row,dict):raise ValueError('Invalid mouse mapping')
        button,target,enabled=row.get('button'),row.get('target'),row.get('enabled')
        if not isinstance(button,str) or button not in MX_BUTTONS or button in seen:
            raise ValueError('Each mouse button must be unique')
        if not isinstance(target,str) or target not in MX_TARGETS or type(enabled) is not bool:
            raise ValueError('Invalid mouse action')
        clean.append({'button':button,'target':target,'enabled':enabled});seen.add(button)
    return {'enabled':value['enabled'],'native_inverted':value['native_inverted'],'bindings':clean}


def read_mx_settings(config):
    if not config.has_section('mx_mouse'):return default_mx_settings()
    return validate_mx_settings({
        'enabled':config.getboolean('mx_mouse','enabled',fallback=False),
        'native_inverted':config.getboolean('mx_mouse','native_inverted',fallback=False),
        'bindings':json.loads(config.get('mx_mouse','bindings',fallback=json.dumps(default_mx_settings()['bindings'])))})


def write_mx_settings(config,value):
    clean=validate_mx_settings(value)
    if not config.has_section('mx_mouse'):config.add_section('mx_mouse')
    for key in ('enabled','native_inverted'):config.set('mx_mouse',key,str(clean[key]).lower())
    config.set('mx_mouse','bindings',json.dumps(clean['bindings'],ensure_ascii=True))


class MXButtonRouter:
    """Capture complete physical clicks; modified/injected clicks pass through."""
    def __init__(self,settings):
        clean=validate_mx_settings(settings)
        self.mapping={MX_BUTTONS.index(row['button']):row['target'] for row in clean['bindings']
                      if clean['enabled'] and row['enabled']}
        self.captured={};self.accepting=True

    def event(self,button,down,foreground,modifiers=False,injected=False):
        if injected:return False,None
        if button in self.captured:
            if down:return True,None
            target,original=self.captured.pop(button)
            action=(target,original) if (self.accepting and not modifiers and original and foreground==original) else None
            return True,action
        if not down or not self.accepting or modifiers or not foreground or button not in self.mapping:
            return False,None
        self.captured[button]=(self.mapping[button],foreground)
        return True,None


class WinMouseAPI(WinInputAPI):
    def __init__(self):
        super().__init__();w=self.w
        class MouseHookData(ctypes.Structure):
            _fields_=[('pt',w.POINT),('mouseData',w.DWORD),('flags',w.DWORD),
                      ('time',w.DWORD),('dwExtraInfo',ctypes.c_size_t)]
        self.MouseHookData=MouseHookData
        self.user.FindWindowW.argtypes=[w.LPCWSTR,w.LPCWSTR];self.user.FindWindowW.restype=w.HWND

    def foreground_token(self):
        # No caption/process lookup on the input callback. Epoch detects away/back.
        return int(self.user.GetForegroundWindow() or 0),self.epoch

    def options_running(self):
        w=self.w
        class ProcessEntry(ctypes.Structure):
            _fields_=[('size',w.DWORD),('usage',w.DWORD),('pid',w.DWORD),('heap',ctypes.c_size_t),
                      ('module',w.DWORD),('threads',w.DWORD),('parent',w.DWORD),('priority',w.LONG),
                      ('flags',w.DWORD),('exe',w.WCHAR*260)]
        kernel=self.kernel
        for name,args,result in (
            ('CreateToolhelp32Snapshot',[w.DWORD,w.DWORD],w.HANDLE),
            ('Process32FirstW',[w.HANDLE,ctypes.POINTER(ProcessEntry)],w.BOOL),
            ('Process32NextW',[w.HANDLE,ctypes.POINTER(ProcessEntry)],w.BOOL)):
            fn=getattr(kernel,name);fn.argtypes=args;fn.restype=result
        snapshot=kernel.CreateToolhelp32Snapshot(2,0)
        if snapshot==ctypes.c_void_p(-1).value:raise ctypes.WinError(ctypes.get_last_error())
        try:
            entry=ProcessEntry();entry.size=ctypes.sizeof(entry)
            present=kernel.Process32FirstW(snapshot,ctypes.byref(entry))
            if not present:raise ctypes.WinError(ctypes.get_last_error())
            while present:
                if entry.exe.casefold() in ('logioptionsplus_agent.exe','logioptionsplus_app.exe'):return True
                present=kernel.Process32NextW(snapshot,ctypes.byref(entry))
            if ctypes.get_last_error()!=18:raise ctypes.WinError(ctypes.get_last_error())
            return False
        finally:kernel.CloseHandle(snapshot)


class MXMouseService:
    """One session controller, independent button/wheel status and no Tk in workers."""
    def __init__(self):
        self.button_state='off';self.wheel_state='off';self.error_code=0
        self._stop=threading.Event();self._thread=None;self._sender=None;self._native=None
        self._api=None;self._thread_id=0;self._router=None;self._gate=threading.RLock()
        self._queue=queue.Queue(maxsize=8);self._wake=threading.Event()

    def start(self,settings,backup,*,restore=False):
        clean=validate_mx_settings(settings);self.stop()
        if any(t and t.is_alive() for t in (self._thread,self._sender,self._native)):
            self.button_state=self.wheel_state='stopping';return
        self.button_state=self.wheel_state='off';self.error_code=0
        buttons=clean['enabled'] and any(r['enabled'] for r in clean['bindings'])
        if clean['enabled'] and not buttons:self.button_state='no-mappings'
        if not (buttons or clean['native_inverted'] or restore):return
        if os.name!='nt':self.button_state=self.wheel_state='windows-only';return
        self._stop=threading.Event();self._wake=threading.Event();self._queue=queue.Queue(maxsize=8)
        self._router=MXButtonRouter(clean);self._backup=Path(backup);self._settings=clean;self._restore=restore
        self.button_state='starting' if buttons else 'off'
        self.wheel_state='starting' if clean['native_inverted'] or restore else 'off'
        try:
            self._thread=threading.Thread(target=self._run,name='PFC-MX-hook',daemon=True);self._thread.start()
        except (RuntimeError,OSError):self.button_state=self.wheel_state='hook-error';self._stop.set()

    def stop(self):
        with self._gate:
            self._stop.set();self._wake.set()
            if self._router:self._router.accepting=False
        if self._api and self._thread_id:self._api.user.PostThreadMessageW(self._thread_id,0x12,0,0)
        # One bounded total wait, not one full delay per worker.
        deadline=time.monotonic()+.8
        for thread in (self._thread,self._sender,self._native):
            if thread and thread.ident is not None and thread is not threading.current_thread():
                thread.join(timeout=max(0,deadline-time.monotonic()))
        if any(t and t.is_alive() for t in (self._thread,self._sender,self._native)):
            self.button_state=self.wheel_state='stopping'
        else:self.button_state=self.wheel_state='off'

    def retry(self):self._wake.set()

    def _callback(self,code,message,pointer):
        api=self._api
        try:
            if code==0 and message in (0x207,0x208,0x20b,0x20c):
                data=ctypes.cast(pointer,ctypes.POINTER(api.MouseHookData)).contents
                if not data.flags&1:
                    button=0 if message in (0x207,0x208) else (data.mouseData>>16)&0xffff
                    token=api.foreground_token();token=token if token[0] else None
                    swallow,action=self._router.event(button,message in (0x207,0x20b),token,api.modifiers_down())
                    if action:
                        try:self._queue.put_nowait((time.monotonic(),action))
                        except queue.Full:self.button_state='overload';self._router.accepting=False
                    if swallow:return 1
        except Exception:
            self.button_state='hook-error';self._router.accepting=False
        # Wheel, movement, injected events, left/right buttons pass untouched.
        return api.user.CallNextHookEx(None,code,message,pointer)

    def _send(self):
        while not self._stop.is_set():
            try:created,(target,foreground)=self._queue.get(timeout=.05)
            except queue.Empty:continue
            try:
                with self._gate:
                    if (not self._stop.is_set() and self.button_state=='on' and time.monotonic()-created<.25
                            and not self._api.modifiers_down() and self._api.foreground_token()==foreground):
                        self._api.send_keys(MX_TARGETS[target],0x5046434d)
            except Exception as exc:
                self.error_code=int(getattr(exc,'winerror',None) or getattr(exc,'errno',0) or 0)
                self.button_state='send-error';self._router.accepting=False

    def _native_attempt(self):
        if self._api.options_running():return 'options-conflict'
        self._backup.parent.mkdir(parents=True,exist_ok=True)
        mode='--restore' if self._restore else '--native-inverted'
        child=subprocess.Popen([sys.executable,'-c',MX_NATIVE_WORKER,mode,'--backup',str(self._backup)],
            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        deadline=time.monotonic()+12
        try:
            while child.poll() is None:
                if self._stop.wait(.05):return 'off'
                if time.monotonic()>=deadline:return 'timeout'
            return {0:'restored' if self._restore else 'native-on',75:'waiting',
                    76:'unsupported',77:'backup-error',78:'readback-error'}.get(child.returncode,'device-error')
        finally:
            if child.poll() is None:
                child.kill()
                try:child.wait(timeout=.5)
                except subprocess.TimeoutExpired:pass

    def _maintain_native(self):
        delay=0;failures=0
        while not self._stop.is_set():
            self._wake.wait(delay);self._wake.clear()
            if self._stop.is_set():break
            try:self.wheel_state=self._native_attempt()
            except (OSError,ValueError):self.wheel_state='device-error'
            if self.wheel_state in ('waiting','timeout'):
                delay=(2,5,10,30,60)[min(failures,4)];failures+=1
            elif self.wheel_state=='native-on':delay=60;failures=0
            else:delay=None  # Explicit Retry for conflicts/unsupported/restore.

    def _run(self):
        hook=focus_hook=mutex=None
        try:
            api=self._api=WinMouseAPI();msg=api.w.MSG()
            api.user.PeekMessageW(ctypes.byref(msg),None,0,0,0)
            self._thread_id=api.kernel.GetCurrentThreadId()
            ctypes.set_last_error(0);mutex=api.kernel.CreateMutexW(None,False,MX_SHARED_MUTEX)
            if not mutex:raise ctypes.WinError(ctypes.get_last_error())
            # Existence, rather than ownership, also excludes the legacy utility.
            if ctypes.get_last_error()==183:
                self.button_state=self.wheel_state='another-controller';return
            if api.options_running():self.button_state=self.wheel_state='options-conflict';return
            if self._stop.is_set():return
            if self.button_state=='starting':
                self._focus_proc=api.focus_type(lambda *_args:setattr(api,'epoch',api.epoch+1))
                focus_hook=api.user.SetWinEventHook(3,3,None,self._focus_proc,0,0,0)
                if not focus_hook:raise ctypes.WinError(ctypes.get_last_error())
                self._hook_proc=api.proc_type(self._callback)
                hook=api.user.SetWindowsHookExW(14,self._hook_proc,api.kernel.GetModuleHandleW(None),0)
                if not hook:raise ctypes.WinError(ctypes.get_last_error())
                self.button_state='on'
                self._sender=threading.Thread(target=self._send,name='PFC-MX-send',daemon=True);self._sender.start()
            if self.wheel_state=='starting':
                self._native=threading.Thread(target=self._maintain_native,name='PFC-MX-native',daemon=True);self._native.start()
            while not self._stop.is_set():
                result=api.user.GetMessageW(ctypes.byref(msg),None,0,0)
                if not result:break
                if result==-1:raise ctypes.WinError(ctypes.get_last_error())
                api.user.TranslateMessage(ctypes.byref(msg));api.user.DispatchMessageW(ctypes.byref(msg))
        except Exception as exc:
            self.error_code=int(getattr(exc,'winerror',None) or getattr(exc,'errno',0) or 0)
            self.button_state=self.wheel_state='hook-error'
        finally:
            self._stop.set();self._wake.set()
            if self._router:self._router.accepting=False
            if hook:self._api.user.UnhookWindowsHookEx(hook)
            if focus_hook:self._api.user.UnhookWinEvent(focus_hook)
            # Retain the session exclusion until a device worker is fully gone.
            if self._native and self._native.ident is not None:self._native.join()
            if self._sender and self._sender.ident is not None:self._sender.join()
            if mutex:self._api.kernel.CloseHandle(mutex)
            self._thread_id=0
            if self.button_state in ('on','starting','stopping'):self.button_state='off'
            if self.wheel_state in ('starting','stopping'):self.wheel_state='off'
