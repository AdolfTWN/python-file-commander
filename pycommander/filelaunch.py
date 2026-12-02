"""Bounded document-open broker; native Shell/provider work cannot kill Tk.

Worker is embedded for the single-file distribution. Paths travel through stdin,
not a shell command, diagnostics or process command line. Success means Shell
accepted the request, not that Word downloaded/opened the document successfully.
"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import tempfile
import threading
import uuid


FILE_OPEN_WORKER=r'''
import ctypes,json,os,sys
from pathlib import Path
from ctypes import wintypes as w
request=json.loads(sys.stdin.readline())
result={'status':'in-progress','phase':'initialize-shell'}
def report():
    output=Path(request['result']);temporary=output.with_suffix('.tmp')
    with temporary.open('w',encoding='utf-8') as stream:
        json.dump(result,stream);stream.flush();os.fsync(stream.fileno())
    temporary.replace(output)
report()
try:
    if os.name!='nt':
        result.update(status='failed',error='UnsupportedPlatform')
    else:
        kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        kernel.SetErrorMode(0x8003)
        ole=ctypes.WinDLL('ole32',use_last_error=True)
        ole.CoInitializeEx.argtypes=[w.LPVOID,w.DWORD];ole.CoInitializeEx.restype=w.LONG
        hr=ole.CoInitializeEx(None,2)
        if hr<0:raise OSError(hr,'COM initialization failed')
        try:
            class ShellInfo(ctypes.Structure):
                _fields_=[('cbSize',w.DWORD),('fMask',w.ULONG),('hwnd',w.HWND),
                    ('lpVerb',w.LPCWSTR),('lpFile',w.LPCWSTR),('lpParameters',w.LPCWSTR),
                    ('lpDirectory',w.LPCWSTR),('nShow',ctypes.c_int),('hInstApp',w.HINSTANCE),
                    ('lpIDList',w.LPVOID),('lpClass',w.LPCWSTR),('hkeyClass',w.HKEY),
                    ('dwHotKey',w.DWORD),('hIconOrMonitor',w.HANDLE),('hProcess',w.HANDLE)]
            shell=ctypes.WinDLL('shell32',use_last_error=True)
            shell.ShellExecuteExW.argtypes=[ctypes.POINTER(ShellInfo)];shell.ShellExecuteExW.restype=w.BOOL
            kernel.GetFileAttributesW.argtypes=[w.LPCWSTR];kernel.GetFileAttributesW.restype=w.DWORD
            result['phase']='read-availability';report()
            attributes=kernel.GetFileAttributesW(request['path'])
            result['cloud']='online-only' if attributes!=0xffffffff and attributes&(0x1000|0x40000|0x400000) else 'unknown-or-local'
            info=ShellInfo();info.cbSize=ctypes.sizeof(info);info.fMask=0x100|0x400
            info.lpVerb='open';info.lpFile=request['path'];info.nShow=1
            result['phase']='shell-dispatch';report()
            if not shell.ShellExecuteExW(ctypes.byref(info)):
                raise ctypes.WinError(ctypes.get_last_error())
            result['status']='dispatched'
        finally:ole.CoUninitialize()
except Exception as exc:
    result.update(status='failed',error=type(exc).__name__,errno=getattr(exc,'errno',None),winerror=getattr(exc,'winerror',None))
report()
'''


class ExternalOpenJobs:
    def __init__(self,log,timeout=120,worker=FILE_OPEN_WORKER):
        self.log=log;self.timeout=timeout;self.worker=worker;self.job=None

    def _record(self,event,severity='INFO',**fields):
        self.log.event(event,severity=severity,automatic=True,include_context=False,**fields)
        # fsync just the small durable marker, not document metadata/content.
        journal=getattr(self.log,'_session_journal',None)
        if journal:
            journal.activity(action=dict(fields,action='Open associated document',event=event),
                             pending=fields if event in ('file.open.requested','file.open.slow','file.open.phase') else {})

    def start(self,path):
        if self.job:return False
        path=Path(path)
        info={'request_id':uuid.uuid4().hex[:12],
              'file_id':hashlib.sha256(os.fsencode(os.path.abspath(path))).hexdigest()[:16],
              'suffix':path.suffix.lower()[:16],'phase':'helper-startup'}
        self._record('file.open.requested',**info)
        try:
            storage=tempfile.TemporaryDirectory(prefix='pfc-open-',dir=self.log.path.parent,ignore_cleanup_errors=True)
            result_path=Path(storage.name)/'result.json'
            child=subprocess.Popen([sys.executable,'-c',self.worker],stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            child.stdin.write((json.dumps({'path':str(path),'result':str(result_path)})+'\n').encode('utf-8'));child.stdin.close()
        except (OSError,ValueError) as exc:
            if 'child' in locals():
                _finish_open_helper(child,storage)
            elif 'storage' in locals():storage.cleanup()
            self._record('file.open.failed',severity='ERROR',**info,
                         error=type(exc).__name__,errno=getattr(exc,'errno',None),winerror=getattr(exc,'winerror',None))
            return False
        self.job=dict(process=child,info=info,started=time.monotonic(),slow=False,storage=storage,result_path=result_path,phase_due=0)
        return True

    def poll(self):
        job=self.job
        if not job:return None
        child=job['process'];elapsed=time.monotonic()-job['started'];info=dict(job['info'],duration_ms=round(elapsed*1000))
        code=child.poll()
        if code is None:
            if time.monotonic()>=job['phase_due']:
                job['phase_due']=time.monotonic()+1
                try:
                    with job['result_path'].open('rb') as stream:value=json.loads(stream.read(4096))
                    if value.get('phase') in ('initialize-shell','read-availability','shell-dispatch') and value['phase']!=info['phase']:
                        job['info']['phase']=info['phase']=value['phase']
                        if value.get('cloud') in ('online-only','unknown-or-local'):
                            job['info']['cloud']=info['cloud']=value['cloud']
                        self._record('file.open.phase',**info)
                except (OSError,ValueError,AttributeError):pass
            if elapsed>=5 and not job['slow']:
                job['slow']=True;self._record('file.open.slow',severity='WARNING',**info)
            if elapsed<self.timeout:return None
            _finish_open_helper(child,job['storage']);result=dict(status='timeout',**info)
        else:
            try:
                with job['result_path'].open('rb') as stream:payload=stream.read(4097)
                value=json.loads(payload) if len(payload)<=4096 else None
                if not isinstance(value,dict) or value.get('status') not in ('dispatched','failed'):raise ValueError()
                result=dict(info,status=value['status'])
                if value.get('phase') in ('initialize-shell','read-availability','shell-dispatch'):result['phase']=value['phase']
                for key in ('error','errno','winerror','cloud'):
                    if key in value and isinstance(value[key],(str,int,type(None))):result[key]=value[key]
                if code:result.update(status='helper-exited',exit_code=code)
            except (ValueError,OSError):result=dict(info,status='helper-exited',exit_code=code)
        if code is not None:job['storage'].cleanup()
        self.job=None
        self._record('file.open.'+result['status'],severity='INFO' if result['status']=='dispatched' else 'ERROR',**result)
        return result

    def close(self):
        if self.job:
            child=self.job['process']
            _finish_open_helper(child,self.job['storage'])
            self._record('file.open.cancelled',severity='WARNING',**self.job['info'])
            self.job=None  # Never terminate Word or a process launched by Shell.


def _finish_open_helper(child,storage):
    if child.poll() is None:
        try:child.kill()
        except OSError:pass
    # Reaping a terminated helper must never hold the Tk thread. Arguments are
    # pure subprocess/filesystem objects, not a closure over a widget/root.
    def reap():
        child.wait();storage.cleanup()
    threading.Thread(target=reap,name='PFC-open-cleanup',daemon=True).start()
