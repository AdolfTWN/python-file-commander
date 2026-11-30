"""Isolated native HID++ worker, embedded in the single portable PFC file.

Adapted from the owner's windows-utilities MX Master 3S Hotkeys 1.1.6
(8a97074829f8ec6a3b7dbba392093c18770535872f35494ba86332536d8bcb3b).
No worker executes on import. Only Bolt 046D:C548, slot 5 and MX Master 3S.
"""

MX_NATIVE_WORKER = r'''
"""Configure a Logitech thumb wheel through HID++, without input injection.

Windows only; standard library only. Explicit apply or restore is required.
Use --native-inverted or --restore, with --backup ORIGINAL.json.
"""
from __future__ import annotations

import argparse
import ctypes as c
from ctypes import wintypes as w
import json
from pathlib import Path
import os
import hashlib
import sys
import time

PENDING_IO = []  # Keep asynchronous cancellation buffers alive until process exit.

u = c.WinDLL('user32', use_last_error=True)
k = c.WinDLL('kernel32', use_last_error=True)


class Device(c.Structure):
    _fields_ = [('handle', w.HANDLE), ('type', w.DWORD)]


class HidInfo(c.Structure):
    _fields_ = [('vendor', w.DWORD), ('product', w.DWORD), ('version', w.DWORD),
                ('page', w.USHORT), ('usage', w.USHORT)]


class InfoUnion(c.Union):
    _fields_ = [('hid', HidInfo), ('padding', c.c_byte * 24)]


class DeviceInfo(c.Structure):
    _fields_ = [('size', w.DWORD), ('type', w.DWORD), ('data', InfoUnion)]


class Overlapped(c.Structure):
    _fields_ = [('internal', c.c_size_t), ('internal_high', c.c_size_t),
                ('offset', w.DWORD), ('offset_high', w.DWORD), ('event', w.HANDLE)]


u.GetRawInputDeviceList.argtypes = [c.POINTER(Device), c.POINTER(w.UINT), w.UINT]
u.GetRawInputDeviceList.restype = w.UINT
u.GetRawInputDeviceInfoW.argtypes = [w.HANDLE, w.UINT, w.LPVOID, c.POINTER(w.UINT)]
u.GetRawInputDeviceInfoW.restype = w.UINT
k.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
k.CreateFileW.restype = w.HANDLE
k.CloseHandle.argtypes = [w.HANDLE]
k.CreateEventW.argtypes = [w.LPVOID, w.BOOL, w.BOOL, w.LPCWSTR]
k.CreateEventW.restype = w.HANDLE
for name in ('ReadFile', 'WriteFile'):
    getattr(k, name).argtypes = [w.HANDLE, w.LPVOID, w.DWORD, c.POINTER(w.DWORD), c.POINTER(Overlapped)]
    getattr(k, name).restype = w.BOOL
k.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
k.WaitForSingleObject.restype = w.DWORD
k.GetOverlappedResult.argtypes = [w.HANDLE, c.POINTER(Overlapped), c.POINTER(w.DWORD), w.BOOL]
k.GetOverlappedResult.restype = w.BOOL
k.CancelIoEx.argtypes = [w.HANDLE, c.POINTER(Overlapped)]


def interfaces():
    count = w.UINT()
    if u.GetRawInputDeviceList(None, c.byref(count), c.sizeof(Device)) == 0xffffffff:
        raise c.WinError(c.get_last_error())
    devices = (Device * count.value)()
    result = u.GetRawInputDeviceList(devices, c.byref(count), c.sizeof(Device))
    if result == 0xffffffff:
        raise c.WinError(c.get_last_error())
    for device in devices[:result]:
        if device.type != 2:
            continue
        info = DeviceInfo(); info.size = c.sizeof(info)
        size = w.UINT(c.sizeof(info))
        if u.GetRawInputDeviceInfoW(device.handle, 0x2000000b, c.byref(info), c.byref(size)) == 0xffffffff:
            continue
        hid = info.data.hid
        # Long HID++ reports: Logitech vendor page, usage 2 (20 bytes).
        if (hid.vendor, hid.page, hid.usage) != (0x046d, 0xff00, 2):
            continue
        length = w.UINT()
        u.GetRawInputDeviceInfoW(device.handle, 0x20000007, None, c.byref(length))
        name = c.create_unicode_buffer(length.value + 1)
        if u.GetRawInputDeviceInfoW(device.handle, 0x20000007, name, c.byref(length)) == 0xffffffff:
            continue
        yield {'path': name.value, 'product': hid.product}


class Hidpp:
    def __init__(self, path):
        self.pending = PENDING_IO
        self.handle = k.CreateFileW(path, 0xc0000000, 3, None, 3, 0x40000000, None)
        if self.handle == c.c_void_p(-1).value:
            raise c.WinError(c.get_last_error())

    def close(self):
        if self.handle:
            k.CloseHandle(self.handle)
            self.handle = None

    def io(self, data=None, timeout_ms=1000):
        buf = c.create_string_buffer(data, len(data)) if data is not None else c.create_string_buffer(20)
        done = w.DWORD()
        ov = Overlapped(); ov.event = k.CreateEventW(None, True, False, None)
        if not ov.event:
            raise c.WinError(c.get_last_error())
        release_event = True
        try:
            fn = k.WriteFile if data is not None else k.ReadFile
            ok = fn(self.handle, buf, len(buf), c.byref(done), c.byref(ov))
            if not ok:
                error = c.get_last_error()
                if error != 997:
                    raise c.WinError(error)
                if k.WaitForSingleObject(ov.event, timeout_ms) != 0:
                    k.CancelIoEx(self.handle, c.byref(ov))
                    if k.WaitForSingleObject(ov.event, 250) != 0:
                        # Cancellation is asynchronous. Keep its memory alive until
                        # process exit; never free a pending OVERLAPPED or buffer.
                        self.pending.append((ov, buf, done))
                        release_event = False
                    raise TimeoutError('HID++ request timed out')
                if not k.GetOverlappedResult(self.handle, c.byref(ov), c.byref(done), False):
                    raise c.WinError(c.get_last_error())
            if data is not None and done.value != len(data):
                raise OSError('Incomplete HID++ write')
            return bytes(buf[:done.value])
        finally:
            if release_event:
                k.CloseHandle(ov.event)

    def request(self, index, feature, function, params=b'', timeout=.8):
        header = bytes((0x11, index, feature, function | 0x0d))
        self.io((header + params).ljust(20, b'\0'))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            reply = self.io(timeout_ms=max(1, int((deadline-time.monotonic())*1000)))
            if reply[:4] == header:
                return reply[4:]
            if len(reply) >= 7 and reply[1] == index and reply[2] == 0x8f and reply[3:5] == header[2:4]:
                raise RuntimeError(f'HID++ error 0x{reply[5]:02x}')
        raise TimeoutError('Matching HID++ response not received')

    def feature(self, index, feature_id):
        return self.request(index, 0, 0, feature_id.to_bytes(2, 'big'))[0]

    def name(self, index):
        feature = self.feature(index, 0x0005)
        if not feature:
            return 'Unknown Logitech device'
        length = self.request(index, feature, 0)[0]
        result = b''
        while len(result) < length:
            result += self.request(index, feature, 0x10, bytes((len(result),)))
        return result[:length].decode('utf-8', errors='replace')



class BackupError(RuntimeError):
    pass


def checked_backup(saved, state):
    identity=('format','receiver_id','name','product','index','feature_id')
    if not isinstance(saved,dict) or any(saved.get(k)!=state[k] for k in identity):
        raise BackupError('Backup belongs to a different receiver or pairing slot')
    if type(saved.get('mode')) is not int or saved['mode'] not in (0,1) or type(saved.get('inverted')) is not bool:
        raise BackupError('Invalid original wheel settings')
    return saved


def main():
    parser=argparse.ArgumentParser()
    action=parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--native-inverted',action='store_true')
    action.add_argument('--restore',action='store_true')
    action.add_argument('--probe',action='store_true')
    parser.add_argument('--backup',type=Path,required=True)
    args=parser.parse_args()
    # Keep the established slot/device scope. Never probe or modify other slots.
    endpoints=[entry for entry in interfaces() if entry['product']==0xc548]
    if not endpoints:raise SystemExit(75)
    if len(endpoints)!=1:raise SystemExit(76)
    endpoint=endpoints[0];index=5
    device=Hidpp(endpoint['path'])
    try:
        feature=device.feature(index,0x2150)
        if not feature:raise SystemExit(76)
        name=device.name(index)
        if name.strip().casefold()!='mx master 3s':raise SystemExit(76)
        before=device.request(index,feature,0x10)
        if len(before)<2 or before[0] not in (0,1):raise SystemExit(76)
        if args.probe:return  # Read-only diagnostics, even with real hardware.
        state=dict(format=1,receiver_id=hashlib.sha256(endpoint['path'].casefold().encode()).hexdigest(),
                   name=name,product=endpoint['product'],index=index,feature_id='0x2150',
                   mode=before[0],inverted=bool(before[1]&1))
        try:
            if args.backup.exists():
                if args.backup.stat().st_size>16384:raise BackupError('Oversize backup')
                saved=checked_backup(json.loads(args.backup.read_text(encoding='utf-8')),state)
            elif args.restore:
                raise BackupError('Original settings are not available')
            else:
                # Exclusive create; sync before ANY settings write. Never overwrite
                # an original snapshot with an already-modified device state.
                with args.backup.open('x',encoding='utf-8') as output:
                    json.dump(state,output,indent=2);output.flush();os.fsync(output.fileno())
                saved=state
        except (OSError,ValueError,TypeError,KeyError) as error:
            raise BackupError('Cannot read/save original settings') from error
        target=(saved['mode'],int(saved['inverted'])) if args.restore else (0,1)
        if (before[0],before[1]&1)!=target:
            device.request(index,feature,0x20,bytes((*target,0)))
            after=device.request(index,feature,0x10)
            if len(after)<2 or (after[0],after[1]&1)!=target:raise SystemExit(78)
    finally:
        device.close()


try:
    main()
except BackupError:
    raise SystemExit(77)
except TimeoutError:
    raise SystemExit(75)
except OSError as error:
    raise SystemExit(75 if getattr(error,'winerror',None) in (2,6,21,31,121,995,1167) else 79)
except (RuntimeError,ValueError,IndexError,KeyError):
    raise SystemExit(79)
'''

