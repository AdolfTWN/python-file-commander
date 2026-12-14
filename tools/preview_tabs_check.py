"""Real Tk: syntax files must render, F3 tabs retain independent reading state."""
import importlib
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
pfc = importlib.import_module(sys.argv[1] if len(sys.argv)>1 else 'pycommander.app')

def settle(app):
    deadline = time.monotonic()+10
    while time.monotonic()<deadline:
        app.update(); time.sleep(.01)
        win = app.preview_window
        page=win.active_page
        if not (win._md_jobs.pending or win._md_queued or win._md_insert or win._span_job
                or page._format_jobs.pending or page._format_queued or page._format_request or page.render_view._insert_job or getattr(page.render_view.tree,'_layout_job',None)):
            app.update(); return
    raise AssertionError('Preview did not finish')

def plain_widget(win):
    page=win.active_page
    return page.render_view.text if page._format_active else page.text

with tempfile.TemporaryDirectory() as raw:
    root = Path(raw)
    (root/'pfc.ini').write_text('[debug]\nenabled = true\n',encoding='utf-8')
    pfc.Commander._find_ini_path = staticmethod(lambda:root/'pfc.ini')
    pfc.Commander._sync_auto_start = lambda self, **kw:True
    pfc.Commander._start_windows_tray = lambda self:None
    app = pfc.Commander(); errors=[]
    app.debug_log.close()
    app.debug_log = pfc.DiagnosticLog(pfc.__version__, root/'diagnostics', automatic=True)
    app.debug_log.install_hooks()
    import json, logging
    logging.getLogger('pfc.validation').warning('PRIVATE CONTENT')
    records=[json.loads(line) for line in app.debug_log.snapshot(automatic=True).splitlines()]
    assert records[-1]['version']==pfc.__version__ and records[-1]['severity']=='WARNING'
    assert 'PRIVATE CONTENT' not in app.debug_log.snapshot(automatic=True)
    app.show_debug_log(); app.update()
    log_windows=[w for w in app.winfo_children() if isinstance(w,pfc.tk.Toplevel)]
    assert log_windows and log_windows[-1].title() == pfc.tr('Error / Warning log')
    log_windows[-1].destroy()
    app.bind('<Destroy>',lambda event:app.debug_log.close() if event.widget is app else None,add='+')
    app.report_callback_exception = lambda *exc:errors.append(str(exc))
    try:
        assert not hasattr(app,'debug_mode_var') and not hasattr(app,'set_debug_mode')
        assert not app.config_data.has_section('debug')
        paths=[]
        for suffix in ('.yaml','.yml','.py','.json','.xml','.ps1','.txt'):
            path=root/('sample'+suffix)
            path.write_text('name: sample\nversion: 1.0.0\n'+'status: draft\n'*200, encoding='utf-8')
            paths.append(path)
        utf16=root/'wide.yaml'; utf16.write_text('name: 中文測試\n',encoding='utf-16');paths.append(utf16)
        md=root/'Notes.md';md.write_text('# Notes\n\n'+'Paragraph\n\n'*100,encoding='utf-8');paths.append(md)
        second=root/'other'/'Notes.md';second.parent.mkdir();second.write_text('# Other\n',encoding='utf-8');paths.append(second)
        # Inject the same failure shape as the report: window exists, page
        # construction aborts. Verify diagnostic frames and no orphan window.
        module = pfc if pfc.__name__=='pfc' else importlib.import_module('pycommander.preview')
        before=set(app.winfo_children())
        with patch.object(module.PreviewPage,'__init__',side_effect=RuntimeError('PRIVATE CONTENT')):
            with patch.object(pfc.messagebox,'showerror') as notice:
                app.preview_paths([md],md)
                assert notice.called
        assert app.preview_window is None
        assert not set(app.winfo_children())-before, 'Failed construction left an empty window'
        diagnostic=app.debug_log.snapshot(automatic=True)
        assert 'preview.page.construct.failed' in diagnostic
        assert 'preview.request.failed' in diagnostic
        assert 'PRIVATE CONTENT' not in diagnostic and str(md) not in diagnostic
        # Reproduce Windows Tk rejecting an X11-only keysym before MD loading.
        original_bind = module.PreviewWindow.bind
        def platform_bind(widget, sequence=None, *args, **kwargs):
            if sequence == '<Control-ISO_Left_Tab>':
                raise pfc.tk.TclError('bad event type or keysym "ISO_Left_Tab"')
            return original_bind(widget, sequence, *args, **kwargs)
        with patch.object(module.PreviewWindow, 'bind', platform_bind):
            with patch.object(pfc.messagebox, 'showerror') as notice:
                app.preview_paths([md, second], md)
                app.preview_window.open_paths([md, second], [md, second], md)
                settle(app)
                assert not notice.called
        recovered = app.preview_window
        assert len(recovered.pages) == 2
        for path in (md, second):
            recovered.show([md, second], path); settle(app)
            assert recovered.text.get('1.0', 'end-1c').strip()
        assert recovered.bind('<Control-Shift-Tab>')
        assert ('preview.binding.unsupported' in app.debug_log.snapshot(automatic=True)) == (app.tk.call('tk','windowingsystem')=='x11')
        recovered.close(); app.preview_window = None
        # Real Tcl pixel objects are not int-convertible. Simulate the return
        # type seen on Windows Tk even when this runtime returns Python ints.
        pixel_frame=pfc.ttk.Frame(app,width='3p',height='3p')
        pixel=pixel_frame.cget('width')
        try:int(pixel)
        except TypeError:pass
        else:raise AssertionError('Expected a real Tcl pixel object for compatibility test')
        original_cget=pfc.ttk.Frame.cget
        def pixel_cget(widget,key):
            if key in ('width','height'):return pixel
            return original_cget(widget,key)
        valid_json=root/'valid.json';valid_json.write_text('{"name":"AW27","nested":{"value":"matched"}}',encoding='utf-8')
        with patch.object(pfc.ttk.Frame,'cget',pixel_cget):
            with patch.object(pfc.messagebox,'showerror') as notice:
                app.preview_paths([valid_json,md],valid_json);settle(app)
                assert not notice.called
                page=app.preview_window.active_page
                assert page._format_active and page.render_view.tree.get_children()
                size=page._activity_size
                page._sync_preview_activity();assert page._activity_size==size
                app.preview_window.show([valid_json,md],md);settle(app)
                assert app.preview_window.text.get('1.0','end-1c').strip()
        pixel_frame.destroy();app.preview_window.close();app.preview_window=None
        app.show_debug_log();app.update()
        viewer=next(w for w in app.winfo_children() if isinstance(w,pfc.tk.Toplevel))
        app.font_size_var.set('xl');app.apply_font_size(save=False);app.update()
        export=root/'shared-debug.jsonl'
        bar=next(w for w in viewer.winfo_children() if isinstance(w,pfc.ttk.Frame))
        save=next(w for w in bar.winfo_children() if isinstance(w,pfc.ttk.Button) and w.cget('text')==pfc.tr('Save diagnostics'))
        with patch.object(pfc.filedialog,'asksaveasfilename',return_value=str(export)):save.invoke()
        # Export preserves bounded tails from both streams without translating
        # their Windows CRLF a second time.
        assert export.read_bytes() == (app.debug_log.snapshot(automatic=True)+'\n'+app.debug_log.snapshot()).encode('utf-8')
        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)
        table=next(w for w in descendants(viewer) if isinstance(w,pfc.ttk.Treeview))
        assert table.get_children(), 'Structured diagnostic events missing'
        assert table['columns'] == ('time','version','severity','event')
        app.debug_log.event('newest.error.test',severity='ERROR')
        refresh=next(w for w in bar.winfo_children() if isinstance(w,pfc.ttk.Button) and w.cget('text')==pfc.tr('Refresh log'))
        table.yview_moveto(1);refresh.invoke();app.update()
        assert table.item(table.get_children()[0],'values')[-1]=='newest.error.test'
        assert table.selection()==('0',) and table.yview()[0]==0.0
        assert '▼' in table.heading('time','text')
        displayed_time=table.item(table.get_children()[-1],'values')[0]
        assert table.column('time','width') >= pfc.tkfont.nametofont('TkDefaultFont').measure(displayed_time)+12
        def failed_geometry():
            raise TypeError("int() argument must be a string, a bytes-like object or a real number, not '_tkinter.Tcl_Obj'")
        app.debug_log.event('preview.geometry.test')
        try:failed_geometry()
        except TypeError as exc:
            for event in ('preview.page.load.failed','preview.window.construct.failed','preview.request.failed'):
                app.debug_log.exception(event,exc)
        previous_count=len(table.get_children());refresh.invoke();app.update()
        assert len(table.get_children())==previous_count+1, 'Propagation shown as separate errors'
        card=next(w for w in descendants(viewer) if isinstance(w,pfc.tk.Text))
        content=card.get('1.0','end-1c')
        assert 'failed_geometry' in content and 'Tcl pixel object' in content
        assert all(event in content for event in ('preview.page.load.failed','preview.window.construct.failed','preview.request.failed'))
        assert '"frames"' not in content, 'Default photo view still dumps raw JSON'
        end_line=card.index('end-1c').split('.')[0]
        assert card.dlineinfo(end_line+'.0') is not None, 'Incident card needs scrolling at 200%'
        details=next(w for w in bar.winfo_children() if isinstance(w,pfc.ttk.Button) and w.cget('text')==pfc.tr('Full details'))
        audit=app.debug_log.snapshot(automatic=True)
        details.invoke();app.update()
        assert '"frames"' in card.get('1.0','end-1c')
        assert '"context"' in card.get('1.0','end-1c')
        details.invoke();app.update()
        assert card.get('1.0','end-1c')==content
        assert audit==app.debug_log.snapshot(automatic=True), 'View toggle changed logging'
        clear=next(w for w in bar.winfo_children() if isinstance(w,pfc.ttk.Button) and w.cget('text')==pfc.tr('Clear logs'))
        before=app.debug_log.snapshot(automatic=True)
        with patch.object(pfc.messagebox,'askyesno',return_value=False):clear.invoke()
        assert app.debug_log.snapshot(automatic=True)==before, 'Cancelled clear deleted logs'
        for widget in bar.winfo_children():
            assert widget.winfo_x()+widget.winfo_width() <= viewer.winfo_width(), 'Log actions clipped at 200%'
        x,y=viewer.winfo_rootx(),viewer.winfo_rooty()
        evidence=Path(__file__).parent/'evidence-preview_tabs_check.py.bmp' if sys.platform=='win32' else Path('/tmp/pfc-diagnostics-200.png')
        if sys.platform=='win32':
            from folder_native_test_support import capture_window
            capture_window(viewer,evidence)
        else:
            from PIL import ImageGrab
            ImageGrab.grab((x,y,x+viewer.winfo_width(),y+viewer.winfo_height())).save(evidence)
        footer=next(w for w in viewer.winfo_children() if isinstance(w,pfc.ttk.Label))
        assert footer.winfo_ismapped() and footer.winfo_y()+footer.winfo_height()<=viewer.winfo_height()
        with patch.object(pfc.messagebox,'askyesno',return_value=True):clear.invoke()
        assert len(table.get_children())==1
        assert 'logs.cleared' in app.debug_log.snapshot(automatic=True)
        app.debug_log.event('after.clear',severity='WARNING')
        assert 'after.clear' in app.debug_log.snapshot(automatic=True)
        viewer.destroy();app.font_size_var.set('small');app.apply_font_size(save=False)
        app.active.navigate(root);app.update()
        # Actual multiselect -> F3, not merely a direct PreviewWindow call.
        app.active.tree.selection_set(*(iid for iid in app.active.tree.get_children()
                                       if app.active.tree.item(iid,'tags') and
                                       Path(app.active.tree.item(iid,'tags')[0]) in paths[:3]))
        app.preview();settle(app)
        win=app.preview_window
        assert len(win.pages)==3
        assert 'preview.tab.added' in '\n'.join(app.debug_log._recent)
        app.search();search=app.search_window
        rows=[search.tree.insert('', 'end', values=(path.name,), tags=(str(path),)) for path in (md,second)]
        search.tree.selection_set(*rows);search.preview_selected();settle(app)
        assert len(win.pages)==5, 'Search-result multi-select must open tabs too'
        search.close()
        win.close();app.preview_window=None
        app.preview_paths(paths,paths[0]);win=app.preview_window
        win.open_paths(paths,paths,paths[0]);settle(app)
        assert len(win.pages)==len(paths)
        assert all(not page._loaded and page._md_jobs.process is None
                   for page in win.pages.values() if page.path in (md,second)), 'Markdown tabs load lazily'
        for path in paths:
            win.show(paths,path);settle(app)
            if win.active_page._format_active:
                win.markdown_var.set(next(k for k,v in win.markdown_values.items() if v=='source'));win.load();settle(app)
            assert plain_widget(win).get('1.0','end-1c').strip(),path
            if path.suffix=='.md':
                assert 'preview.markdown.insert.complete' in '\n'.join(app.debug_log._recent)
            if path.suffix!='.md':
                assert 'name:' in plain_widget(win).get('1.0','end-1c')
                win.mode_var.set(pfc.tr('Text'));win.load();settle(app)
                assert 'name:' in plain_widget(win).get('1.0','end-1c')
        win.show(paths,paths[0]);settle(app)
        page=win.active_page;page.wrap_var.set(True);page.set_wrap()
        page.search_var.set('draft');page.find_all();plain_widget(win).yview_moveto(.6);app.update()
        assert plain_widget(win).cget('wrap')=='word'
        position=plain_widget(win).yview()
        win.show(paths,md);settle(app)
        win.show(paths,paths[0]);settle(app)
        assert win.active_page is page and page.wrap_var.get() and page.search_var.get()=='draft'
        assert abs(plain_widget(win).yview()[0]-position[0])<.01
        assert len(win.pages)==len(paths), 'Repeated F3 must reuse an existing document'
        win.show(paths,md);settle(app)
        mdpage=win.active_page;mdpage.md_outline.current(0);mdpage.markdown_fold()
        folded=set(mdpage._md_folded)
        win.show(paths,paths[0]);settle(app)
        win.show(paths,md);settle(app)
        assert win.active_page is mdpage and mdpage._md_folded==folded
        # An in-flight background stat probe did not replace this document.
        # Switching away must not turn it into a full reload and lose folds.
        for pending in (False,True):
            before_model=mdpage._md_model
            mdpage._queue_markdown(probe=True)
            if pending:mdpage._poll_markdown()
            win.show(paths,paths[0]);settle(app)
            with patch.object(mdpage,'load',side_effect=AssertionError('A stat probe must not reload an unchanged tab')):
                win.show(paths,md);settle(app)
            assert mdpage._md_model is before_model and mdpage._md_folded==folded
            assert not mdpage._md_auto_suspended
        assert sum(p._md_jobs.process is not None for p in win.pages.values())<=1
        win.show(paths,paths[0]);settle(app)
        win.cycle(1);app.update();assert win.active_page is not page
        win.close_tab();app.update();assert len(win.pages)==len(paths)-1
        win.apply_color_scheme(pfc.COLOR_SCHEMES['dark']);win.apply_scale(1.75);settle(app)
        missing=root/'missing.txt';win.show([missing],missing);settle(app)
        assert pfc.tr('Cannot preview file') in win.text.get('1.0','end-1c')
        cut=root/'boundary.txt'
        prefix='中文 xyz xyz xyz '.encode()
        cut.write_bytes(prefix+'界 beyond'.encode())
        with patch.object(module,'TEXT_LIMIT',len(prefix)+1):
            win.show([cut],cut);settle(app)
            tab=win.active_page
            assert tab.text.get('1.0','end-1c')==prefix.decode()
            tab.search_var.set('xyz');tab.find_previous()
            assert tab.match_index==2 and pfc.tr('Loaded portion only') in tab.status.cget('text')
            tab.search_var.set('beyond');tab.find_next()
            assert pfc.tr('Not found in loaded portion; the rest of the file was not searched') in tab.status.cget('text')
        tab.load();tab.find_next()
        assert tab.match_index==0 and pfc.tr('Loaded portion only') not in tab.status.cget('text')
        win.show([md],md);settle(app)
        tab=win.active_page
        tab._queue_markdown(second,navigation=True);settle(app)
        assert tab.path==second
        win.show([md],md);settle(app)
        assert tab.path==md and not tab._md_history
        tab._queue_markdown();win._escape()
        assert win.winfo_exists() and not tab._md_queued
        win.show([root],root)
        deadline=time.monotonic()+5
        while win.active_page._folder_task and time.monotonic()<deadline:
            app.update();time.sleep(.01)
        assert cut.name in win.active_page.text.get('1.0','end')
        assert not errors,errors
        win.close()
        print('PASS: actual multi-select F3; syntax/UTF-16 text; lazy/deduplicated tabs; independent scroll/find/wrap; close/cycle; errors')
    finally:
        # destroy() bypasses Commander._quit's shutdown path. Release the log
        # handle even after an assertion so Windows can remove this fixture.
        app.debug_log.set_enabled(False)
        app.destroy()
