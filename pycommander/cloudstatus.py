"""Non-hydrating, best-effort Windows OneDrive metadata and bounded async cache.

Only registered OneDrive roots are queried. FASTPROPERTIESONLY deliberately
omits slow provider values; missing metadata is unknown, never 'synced'.
"""
import ctypes
import os
from pathlib import Path
import queue
import threading
import time
import uuid
import json
import subprocess
import sys


CLOUD_STATUS_WORKER=r'''
import ctypes,json,runpy,sys
from pathlib import Path
ctypes.windll.kernel32.SetErrorMode(0x8003)
paths=json.loads(sys.stdin.readline())
module=runpy.run_path(sys.argv[1])
initialized=ctypes.windll.ole32.CoInitializeEx(None,2)>=0
try:
    values=[module['read_cloud_status'](path) for path in paths]
    print(json.dumps(values),flush=True)
finally:
    if initialized:ctypes.windll.ole32.CoUninitialize()
'''


def read_cloud_batch_isolated(paths,stop,worker=CLOUD_STATUS_WORKER):
    """Only the default native reader runs here; injected pure test readers do not.

    Bounded result is states only, never path keys. This worker has no Office
    launch, document reads, downloads or Tk objects. Stop kills only this child.
    """
    child=subprocess.Popen([sys.executable,'-c',worker,str(Path(__file__).resolve())],
        stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    deadline=time.monotonic()+12;payload=json.dumps(paths).encode('utf-8')
    try:
        while not stop.is_set():
            if time.monotonic()>=deadline:return dict.fromkeys(paths),{'reason':'timeout','phase':'shell-properties'}
            try:
                output,_=child.communicate(input=payload,timeout=.2);break
            except subprocess.TimeoutExpired:payload=None
        else:return dict.fromkeys(paths),{'reason':'cancelled','phase':'shell-properties'}
        if child.returncode:return dict.fromkeys(paths),{'reason':'helper-exited','phase':'shell-properties','exit_code':child.returncode}
        if len(output)>4096:raise ValueError('Invalid metadata result')
        values=json.loads(output)
        if not isinstance(values,list) or len(values)!=len(paths) or any(v is not None and v not in CLOUD_LABELS for v in values):
            raise ValueError('Invalid metadata result')
        return dict(zip(paths,values)),None
    finally:
        if child.poll() is None:child.kill();child.wait(timeout=2)


CLOUD_LABELS = {'online': 'Online only', 'available': 'Locally available',
                'pinned': 'Always available offline', 'syncing': 'Syncing / pending',
                'error': 'Sync error', 'paused': 'Sync paused', 'warning': 'Sync warning'}
CLOUD_DETAILS = {
    'online': 'Light violet triangle: online only; opening may require a download.',
    'available': 'Cyan-blue triangle: local copy is in sync; cleanup may remove the local copy.',
    'pinned': 'Cyan-blue triangle: local copy is in sync and marked to stay offline.',
    'syncing': 'Pending changes are not yet confirmed synchronized.',
    'error': 'Check OneDrive for the error and recovery actions.',
    'paused': 'Check OneDrive to resume synchronization.',
    'warning': 'Check OneDrive for more information.',
}


def cloud_state(attributes, transfer=None, placeholder=None):
    if attributes is None or attributes == 0xffffffff:
        return None
    if transfer is not None:
        if transfer & 0x10:
            return 'error'
        if transfer & 8:
            return 'paused'
        if transfer & (0x80 | 0x100 | 0x200):
            return 'warning'
        if transfer & (1 | 2 | 4 | 0x20 | 0x40):
            return 'syncing'
    if attributes & (0x1000 | 0x40000 | 0x400000):
        return 'online'
    # PINNED is intent; require a complete local primary stream as evidence.
    if placeholder is not None and placeholder & 8 and placeholder & 2:
        return 'pinned' if attributes & 0x80000 else 'available'
    return None


class _CloudGUID(ctypes.Structure):
    _fields_ = [('data', ctypes.c_ubyte * 16)]

    @classmethod
    def parse(cls, text):
        return cls((ctypes.c_ubyte * 16).from_buffer_copy(uuid.UUID(text).bytes_le))


class _CloudPropertyKey(ctypes.Structure):
    _fields_ = [('fmtid', _CloudGUID), ('pid', ctypes.c_uint32)]


class _CloudVariant(ctypes.Structure):
    # PROPVARIANT header followed by the largest pointer-sized union (16B x64).
    _fields_ = [('vt', ctypes.c_uint16), ('reserved', ctypes.c_uint16 * 3),
                ('value', ctypes.c_uint64 * 2)]


def read_cloud_status(path):
    """Called only by the metadata worker; never opens file contents."""
    if os.name != 'nt':
        return None
    kernel = ctypes.windll.kernel32
    kernel.GetFileAttributesW.argtypes = [ctypes.c_wchar_p]
    kernel.GetFileAttributesW.restype = ctypes.c_uint32
    attributes = kernel.GetFileAttributesW(str(path))
    if attributes == 0xffffffff:
        return None
    store = ctypes.c_void_p()
    shell = ctypes.windll.shell32
    shell.SHGetPropertyStoreFromParsingName.argtypes = [ctypes.c_wchar_p, ctypes.c_void_p,
        ctypes.c_uint32, ctypes.POINTER(_CloudGUID), ctypes.POINTER(ctypes.c_void_p)]
    shell.SHGetPropertyStoreFromParsingName.restype = ctypes.c_long
    iid = _CloudGUID.parse('886d8eeb-8cf2-4446-8d02-cdba1dbdcf99')
    hr = shell.SHGetPropertyStoreFromParsingName(str(path), None, 0x48, ctypes.byref(iid), ctypes.byref(store))
    values = [None, None]
    if hr >= 0 and store:
        vtable = ctypes.cast(store, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        get_value = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p,
            ctypes.POINTER(_CloudPropertyKey), ctypes.POINTER(_CloudVariant))(vtable[5])
        release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtable[2])
        clear = ctypes.windll.ole32.PropVariantClear
        clear.argtypes = [ctypes.POINTER(_CloudVariant)]
        try:
            for index, (guid, pid) in enumerate((
                ('fceff153-e839-4cf3-a9e7-ea22832094b8', 103),
                ('b2f9b9d6-fec4-4dd5-94d7-8957488c807b', 2))):
                key = _CloudPropertyKey(_CloudGUID.parse(guid), pid)
                value = _CloudVariant()
                try:
                    if get_value(store, ctypes.byref(key), ctypes.byref(value)) >= 0 and value.vt == 19:
                        values[index] = int(value.value[0] & 0xffffffff)
                finally:
                    clear(ctypes.byref(value))
        finally:
            release(store)
    return cloud_state(attributes, *values)


class CloudStatusCache:
    """One daemon worker, at most 128 visible items/batch; no Tk calls off-thread."""
    def __init__(self, roots, reader=read_cloud_status):
        self.roots = tuple(Path(p) for p in roots)
        self.reader = reader
        self.values = {}
        self.results = queue.Queue(maxsize=1)
        self.busy = False
        self.due = 0
        self.cursor = 0
        self._last_candidates = ()
        self._stop=threading.Event();self.on_error=None

    def eligible(self, path):
        path = Path(path)
        return any(path == root or root in path.parents for root in self.roots)

    def get(self, path):
        return self.values.get(str(path))

    def poll(self, paths):
        changed = False
        try:
            updates = self.results.get_nowait()
            if isinstance(updates,tuple):
                updates,fault=updates
                if fault and fault.get('reason')!='cancelled':
                    self.due=time.monotonic()+30
                    if self.on_error:self.on_error(fault)
            self.busy = False
            changed = any(self.values.get(key) != value for key, value in updates.items())
            if len(self.values) > 512:
                self.values.clear()
                changed = True
            self.values.update(updates)
        except queue.Empty:
            pass
        now = time.monotonic()
        candidates = list(dict.fromkeys(str(p) for p in paths if self.eligible(p)))
        if tuple(candidates) != self._last_candidates:
            self._last_candidates = tuple(candidates)
            self.cursor = 0
            self.due = 0  # New viewport must not inherit the old folder's timer.
        if self._stop.is_set() or self.busy or now < self.due:
            return changed
        start = self.cursor % len(candidates) if candidates else 0
        selected = (candidates[start:] + candidates[:start])[:128]
        self.cursor = start+len(selected)
        self.due = now+2
        if not selected:
            return changed
        self.busy = True
        def work():
            initialized = False
            updates = {}
            try:
                if os.name=='nt' and self.reader is read_cloud_status:
                    try:result=read_cloud_batch_isolated(selected,self._stop)
                    except (OSError,ValueError):result=(dict.fromkeys(selected),dict(reason='worker-error',phase='shell-properties'))
                    self.results.put(result);return
                if os.name == 'nt':
                    initialized = ctypes.windll.ole32.CoInitializeEx(None, 2) >= 0
                for path in selected:
                    try:
                        updates[path] = self.reader(path)
                    except (OSError, ValueError, AttributeError):
                        updates[path] = None
            finally:
                if initialized:
                    ctypes.windll.ole32.CoUninitialize()
                if not (os.name=='nt' and self.reader is read_cloud_status):self.results.put(updates)
        threading.Thread(target=work, name='PFC-OneDrive-metadata', daemon=True).start()
        return changed

    def close(self):
        self._stop.set();self.on_error=None  # Worker lifetime must not retain a Tk callback/root.
