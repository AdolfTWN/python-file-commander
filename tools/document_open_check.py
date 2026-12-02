"""Controlled delayed/failed document launch and photo-ready persistent recovery.

No real Word/OneDrive account, cloud download or user document is used. Windows
Shell is exercised only with a nonexistent owned fixture path. Native fault is
limited to a disposable broker child; the GUI/VM must remain alive.
"""
import ctypes
import importlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
name='pfc' if 'pfc' in sys.argv else 'pycommander.app'
appmod=importlib.import_module(name)
launch=importlib.import_module('pfc' if name=='pfc' else 'pycommander.filelaunch')
debug=importlib.import_module('pfc' if name=='pfc' else 'pycommander.debuglog')
cloud=importlib.import_module('pfc' if name=='pfc' else 'pycommander.cloudstatus')

if '--lost-session-child' in sys.argv:
    log=debug.DiagnosticLog('0.19.7',sys.argv[-1],automatic=True);log.install_hooks()
    assert log._session_journal.stream
    log._session_journal.activity(action={'action':'Open associated document','phase':'shell-dispatch','suffix':'.docx'},
                                  pending={'phase':'shell-dispatch','suffix':'.docx'})
    os._exit(23)


def pump(app,seconds=.1):
    end=time.monotonic()+seconds
    while time.monotonic()<end:app.update();time.sleep(.005)


def descendants(widget):
    for child in widget.winfo_children():yield child;yield from descendants(child)


def wait_job(app,timeout=10):
    end=time.monotonic()+timeout
    while app._external_opens.job and time.monotonic()<end:pump(app,.03)
    assert app._external_opens.job is None,'Owned fixture did not finish'


def snapshot(window,stem):
    if os.name=='nt':
        from folder_native_test_support import capture_window
        capture_window(window,Path(__file__).parent/('evidence-'+stem+'.bmp'))
    elif os.environ.get('PFC_OPEN_SCREENSHOTS'):
        from PIL import ImageGrab
        directory=Path(os.environ['PFC_OPEN_SCREENSHOTS']);directory.mkdir(parents=True,exist_ok=True)
        ImageGrab.grab((window.winfo_rootx(),window.winfo_rooty(),window.winfo_rootx()+window.winfo_width(),
                       window.winfo_rooty()+window.winfo_height())).save(directory/(stem+'.png'))


def fixture_worker(body):
    return 'import sys,json,time,os\nfrom pathlib import Path\nr=json.loads(sys.stdin.readline())\n'+body


with tempfile.TemporaryDirectory(prefix='pfc-document-open-') as raw:
    directory=Path(raw);doc=directory/'PRIVATE_SYNTHETIC.docx';doc.write_bytes(b'synthetic, not a Word file')
    p= subprocess.run([sys.executable,str(Path(__file__).resolve()),*(['pfc'] if name=='pfc' else []),
                       '--lost-session-child',str(directory/'logs')],timeout=15)
    assert p.returncode==23
    original_log=appmod.DiagnosticLog
    with patch.object(appmod.Commander,'_find_ini_path',return_value=directory/'pfc.ini'), \
         patch.object(appmod.Commander,'_sync_auto_start'),patch.object(appmod.Commander,'_start_windows_tray'), \
         patch.object(appmod,'DiagnosticLog',lambda version,**kw:original_log(version,directory/'logs',**kw)):
        app=appmod.Commander()
    errors=[];app.report_callback_exception=lambda *exc:errors.append(str(exc))
    try:
        app.auto_font_size_var.set(False);app.active.navigate(directory);pump(app,.5)
        old=[r for r in debug.diagnostic_records(app.debug_log.snapshot(automatic=True)) if r['event']=='process.unclean_exit']
        assert len(old)==1 and old[0]['version']=='0.19.7'
        assert old[0]['pending_open']['suffix']=='.docx'
        # Same five-second error shape as the report, with no actual cloud I/O.
        app._external_opens.worker=fixture_worker('time.sleep(5.15)\nPath(r["result"]).write_text(json.dumps({"status":"failed","error":"OSError","winerror":1231,"phase":"shell-dispatch"}))')
        stamps=[];active=[True]
        def beat():
            stamps.append(time.monotonic())
            if active[0]:app.after(20,beat)
        beat();began=time.monotonic()
        with patch.object(appmod.messagebox,'showerror') as warning:
            app.open_associated_file(doc);submit=time.monotonic()-began
            app.show_debug_log();pump(app,.2)
            win=next(w for w in app.winfo_children() if isinstance(w,appmod.tk.Toplevel) and w.title()==appmod.tr('Error / Warning log'))
            win.destroy();wait_job(app);assert warning.called
        active[0]=False;pump(app,.05)
        gap=max(b-a for a,b in zip(stamps,stamps[1:]))
        assert submit<1 and gap<.75,(submit,gap)
        records=debug.diagnostic_records(app.debug_log.snapshot(automatic=True))
        assert any(r['event']=='file.open.slow' for r in records)
        assert any(r['event']=='file.open.failed' and r['winerror']==1231 for r in records)
        assert 'PRIVATE_SYNTHETIC' not in json.dumps(records)
        print(f'PASS controlled 5.15 s failure: submit={submit:.4f} s, max UI heartbeat gap={gap:.4f} s; log viewer usable during wait',flush=True)
        # Timed-out/cancelled broker exits, not the document application.
        app._external_opens.timeout=.12;app._external_opens.worker=fixture_worker('time.sleep(10)')
        with patch.object(appmod.messagebox,'showerror'):
            app.open_associated_file(doc);wait_job(app)
        assert 'file.open.timeout' in app.debug_log.snapshot(automatic=True)
        app.open_associated_file(doc);pump(app,.05)
        window=app._external_open_window
        button=next(w for w in descendants(window) if isinstance(w,appmod.ttk.Button))
        button.invoke();assert app._external_opens.job is None;pump(app)
        if os.name=='nt':
            app._external_opens.timeout=10
            # Real ShellExecuteExW COM/structure path, but no file/app is opened.
            app._external_opens.worker=launch.FILE_OPEN_WORKER
            with patch.object(appmod.messagebox,'showerror'):
                app.open_associated_file(directory/'does-not-exist.docx');wait_job(app)
            assert any(r['event']=='file.open.failed' and r.get('winerror') for r in debug.diagnostic_records(app.debug_log.snapshot(automatic=True)))
            # Unhandled native AV confined to our child, not Tk/PFC or the VM.
            fault=fixture_worker('''
k=ctypes.WinDLL('kernel32',use_last_error=True)
k.SetErrorMode(0x8003)
k.CreateThread.argtypes=[ctypes.c_void_p,ctypes.c_size_t,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_ulong,ctypes.c_void_p]
k.CreateThread.restype=ctypes.c_void_p
assert k.CreateThread(None,0,ctypes.c_void_p(0x10),None,0,None)
time.sleep(10)
''').replace('import sys,json,time,os','import sys,json,time,os,ctypes')
            app._external_opens.worker=fault
            with patch.object(appmod.messagebox,'showerror'):
                app.open_associated_file(doc);wait_job(app)
            rows=debug.diagnostic_records(app.debug_log.snapshot(automatic=True))
            assert any(r.get('exit_code',0)&0xffffffff==0xc0000005 for r in rows),rows
            states,failure=cloud.read_cloud_batch_isolated([str(doc)],__import__('threading').Event())
            assert failure is None,(states,failure)
            assert str(doc) in states
            cache=cloud.CloudStatusCache([directory]);metadata_errors=[]
            cache.on_error=lambda fields:(metadata_errors.append(fields),app.debug_log.event(
                'cloud.metadata.failed',severity='WARNING',automatic=True,include_context=False,**fields))
            actual_batch=cloud.read_cloud_batch_isolated
            with patch.object(cloud,'read_cloud_batch_isolated',side_effect=lambda paths,stop:actual_batch(paths,stop,worker=fault)):
                cache.poll([str(doc)]);deadline=time.monotonic()+10
                while cache.results.empty() and time.monotonic()<deadline:pump(app,.03)
                cache.poll([])
            assert metadata_errors and metadata_errors[0]['exit_code']&0xffffffff==0xc0000005,metadata_errors
            cache.close()
            print('PASS native: real failed ShellExecuteExW plus disposable helper AV; PFC GUI remained alive',flush=True)
        # Verify high-DPI event browsing and a real sash drag, not just geometry.
        for index in range(14):app.debug_log.event('fixture.event.'+str(index),automatic=True,include_context=False)
        for scale in (1.5,2.):
            app.font_size_var.set(next(k for k,v in app._font_scales.items() if v==scale));app.apply_font_size(save=False)
            app.show_debug_log();pump(app,.3)
            win=next(w for w in app.winfo_children() if isinstance(w,appmod.tk.Toplevel) and w.title()==appmod.tr('Error / Warning log'))
            win.geometry('1000x760');pump(app,.2)
            table=next(w for w in descendants(win) if isinstance(w,appmod.ttk.Treeview))
            split=win._diagnostic_split;y=split.sash_coord(0)[1];x=split.winfo_width()//2
            split.event_generate('<ButtonPress-1>',x=x,y=y+3)
            split.event_generate('<B1-Motion>',x=x,y=y+83);split.event_generate('<ButtonRelease-1>',x=x,y=y+83)
            pump(app,.2);after=split.sash_coord(0)[1]
            assert after>y+35,(scale,y,after)
            assert sum(bool(table.bbox(i)) for i in table.get_children())>=4
            # Refresh/toggle must not snap the divider back.
            controls=[w for w in descendants(win) if isinstance(w,appmod.ttk.Button)]
            for w in controls:
                if w.cget('text') in (appmod.tr('Refresh log'),appmod.tr('Full details')):w.invoke();pump(app)
            assert abs(split.sash_coord(0)[1]-after)<4
            for w in controls:
                if w.cget('text')==appmod.tr('Photo summary'):w.invoke()
            selected=next(i for i in table.get_children() if table.item(i,'values')[-1]=='file.open.failed')
            table.selection_set(selected);table.see(selected);table.event_generate('<<TreeviewSelect>>')
            # Balanced photo state after the independent real-drag assertion.
            split.sash_place(0,0,round(split.winfo_height()*.45))
            split.event_generate('<ButtonRelease-1>',x=x,y=split.sash_coord(0)[1]);pump(app,.15)
            selected_box=table.bbox(selected)
            assert selected_box and selected_box[1]+selected_box[3]<=table.winfo_height(),'Selected cause scrolled outside the resized list'
            snapshot(win,'open-diagnostics-150' if scale==1.5 else 'open-diagnostics-200')
            ratio=split.sash_coord(0)[1]/split.winfo_height();win.destroy()
            app.show_debug_log();pump(app,.25)
            again=next(w for w in app.winfo_children() if isinstance(w,appmod.tk.Toplevel) and w.title()==appmod.tr('Error / Warning log'))
            restored=again._diagnostic_split.sash_coord(0)[1]/again._diagnostic_split.winfo_height()
            assert abs(restored-ratio)<.12,(scale,ratio,restored,app.config_data.get('diagnostics','list_ratio',fallback='missing'))
            again.destroy()
        assert not errors,errors
        print('PASS recovery without fatal dump, old version/time, private cards, timeout/cancel, draggable persistent 150/200% event list with no refresh snap-back',flush=True)
    finally:app.close_app()
