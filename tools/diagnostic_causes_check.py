"""Synthetic missing-directory and mocked Shell failures, photo-ready without paths."""
import ctypes
import importlib
import os
from pathlib import Path
import sys
import tempfile
import time
import tkinter as tk
from tkinter import ttk
from types import SimpleNamespace
from unittest.mock import patch,Mock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
pfc=importlib.import_module('pfc' if 'pfc' in sys.argv else 'pycommander.app')
ops=sys.modules[pfc.recycle_items.__module__]


def settle(app,seconds=.15):
    end=time.monotonic()+seconds
    while time.monotonic()<end:app.update();time.sleep(.01)


def descendants(widget):
    for child in widget.winfo_children():
        yield child
        yield from descendants(child)


def capture(window,name):
    window.lift();settle(window._root())
    if os.name=='nt':
        from folder_native_test_support import capture_window
        capture_window(window,Path(__file__).parent/('evidence-diagnostic-'+name+'.bmp'))
    elif os.environ.get('PFC_DIAGNOSTIC_SCREENSHOT_DIR'):
        from PIL import ImageGrab
        x,y=window.winfo_rootx(),window.winfo_rooty()
        ImageGrab.grab((x,y,x+window.winfo_width(),y+window.winfo_height())).save(
            str(Path(os.environ['PFC_DIAGNOSTIC_SCREENSHOT_DIR'])/(name+'.png')))


with tempfile.TemporaryDirectory(prefix='pfc-safe-causes-') as raw:
    folder=Path(raw);item=folder/'PRIVATE_FIXTURE.txt';item.write_text('synthetic unchanged content')
    pfc.Commander._find_ini_path=staticmethod(lambda:folder/'pfc.ini')
    pfc.Commander._sync_auto_start=lambda *a,**k:True
    pfc.Commander._start_windows_tray=lambda *a:None
    # Both source/portable fixtures run concurrently in the full inventory.
    # Never select another fixture's same-named event from the real shared log.
    log_type=pfc.DiagnosticLog
    with patch.object(pfc,'DiagnosticLog',lambda version,**kw:log_type(version,directory=folder/'logs',**kw)):
        app=pfc.Commander()
    errors=[];app.report_callback_exception=lambda *e:errors.append(str(e))
    try:
        app.auto_font_size_var.set(False)
        job=app._directory_reader.submit('diagnostic-fixture',folder/'PRIVATE_MISSING',False,False)
        deadline=time.monotonic()+3
        while not job.done.is_set() and time.monotonic()<deadline:settle(app,.02)
        assert isinstance(job.error,FileNotFoundError)
        assert job.error.__traceback__ is None
        app.active._listing_failed(job.error)
        app.font_size_var.set(next(k for k,v in app._font_scales.items() if v==1.5));app.apply_font_size(save=False)

        def show(event,name,expected):
            app.show_debug_log();settle(app)
            window=next(w for w in app.winfo_children() if isinstance(w,tk.Toplevel)
                        and w.title()==pfc.tr('Error / Warning log'))
            table=next(w for w in descendants(window) if isinstance(w,ttk.Treeview))
            row=next(i for i in table.get_children() if table.set(i,'event')==event)
            table.selection_set(row);table.see(row);table.event_generate('<<TreeviewSelect>>');settle(app)
            text=next(w for w in descendants(window) if isinstance(w,tk.Text));card=text.get('1.0','end-1c')
            for value in expected:
                assert value in card,card
                index=text.search(value,'1.0',stopindex='end')
                assert index and text.bbox(index) is not None,('Cause requires scrolling at 150%',value,card)
            assert 'PRIVATE' not in card
            capture(window,name);window.destroy();settle(app)

        show('directory.read.failed','directory',('Enumerate folder entries','errno 2','Location:'))
        scenario={'code':32,'aborted':False,'drive':3}
        def shell(pointer):
            operation=ctypes.cast(pointer,ctypes.POINTER(ops._SHFILEOPSTRUCTW)).contents
            operation.fAnyOperationsAborted=int(scenario['aborted'])
            return scenario['code']
        def drive(_):return scenario['drive']
        api=SimpleNamespace(kernel32=SimpleNamespace(GetDriveTypeW=drive),
                            shell32=SimpleNamespace(SHFileOperationW=shell))
        for reason,code,aborted,drive_type in (('shell_error',32,False,3),('cancelled',0,True,3),
                                              ('network_recycle_unsupported',0,False,4)):
            scenario.update(code=code,aborted=aborted,drive=drive_type)
            with patch.object(ops,'os',SimpleNamespace(name='nt',path=os.path)), \
                 patch.object(ops.ctypes,'windll',api,create=True), \
                 patch.object(ops,'delete_items',Mock(side_effect=AssertionError('No permanent-delete fallback'))):
                result=ops.recycle_items([item])
            assert len(result.failures)==1 and not result.completed
            detail=result.failures[0].safe_diagnostic();assert detail['reason']==reason
            if reason!='network_recycle_unsupported':assert detail['shell_code']==code
            dialog=app._show_operation_result('Recycle',result);settle(app);dialog.destroy();settle(app)
            if reason=='shell_error':
                show('operation.partial.failed','recycle',('Windows Shell recycle failure','0x00000020','aborted=False'))
        assert item.read_text()=='synthetic unchanged content'
        records=pfc.diagnostic_records(app.debug_log.snapshot(automatic=True))
        rows=[r for r in records if r['event'] in ('directory.read.failed','operation.partial.failed')]
        assert all('PRIVATE' not in str(r) and 'context' not in r for r in rows if r['event']=='operation.partial.failed')
        assert all('PRIVATE' not in str(r.get('read',{}))+str(r.get('frames',[])) for r in rows)
        assert not errors,errors
        print('PASS: detached worker provenance, errno and photo card; mocked Shell code/abort/network policy, no raw paths or permanent-delete fallback',flush=True)
    finally:app.close_app()
