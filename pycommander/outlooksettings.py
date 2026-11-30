"""Compact, draft-first Outlook key mappings; no recording or test-mail action."""
import os
import tkinter as tk
from tkinter import ttk,messagebox

from .i18n import tr
from .outlookkeys import (OUTLOOK_TRIGGER_KEYS,OUTLOOK_TARGET_KEYS,default_outlook_settings,
                          read_outlook_settings,validate_outlook_settings)
from .windowplacement import popup_work_area,position_popup_in_work_area,WindowVisibilityGuard
from .flowlayout import guard_dialog_keys
from .dialogs import release_owned_variables


OUTLOOK_STATUS_TEXT={
    'off':'Off', 'starting':'Starting…', 'on':'On · Outlook foreground only',
    'windows-only':'Windows only', 'no-mappings':'No enabled mappings',
    'another-instance':'Already active in another PFC instance', 'stopping':'Stopping…',
    'hook-error':'Unavailable · keyboard hook failed', 'send-error':'Paused · shortcut input failed',
    'overload':'Paused · input queue full', 'invalid':'Off · invalid saved mappings',
}


class OutlookHotkeyDialog(tk.Toplevel):
    def __init__(self,app,parent=None):
        super().__init__(parent or app);self.withdraw();self.app=app;self.owner=parent or app
        self.title(tr('Outlook hotkeys'));self.transient(self.owner)
        self.rows=[];self._poll_job=None;self._closing=False
        try:settings=read_outlook_settings(app.config_data)
        except (ValueError,TypeError):settings=default_outlook_settings()
        self.original=settings;self.enabled=tk.BooleanVar(self,value=settings['enabled'])
        self.status=tk.StringVar(self);self.draft_status=tk.StringVar(self)
        self.enabled.trace_add('write',self._changed)
        frame=ttk.Frame(self,padding=10);frame.pack(fill='both',expand=True)
        self.enable_control=ttk.Checkbutton(frame,text=tr('Enable Outlook hotkeys'),variable=self.enabled)
        self.enable_control.pack(anchor='w')
        self.state_label=ttk.Label(frame,textvariable=self.status,wraplength=640);self.state_label.pack(anchor='w',pady=(4,8))
        self.notes=[self.state_label]
        for text in ('Desktop Outlook only · keep PFC running',):
            label=ttk.Label(frame,text=tr(text),wraplength=640);label.pack(fill='x',pady=(0,5));self.notes.append(label)
        # Reserve actions before allocating the scrollable mapping viewport.
        bottom=ttk.Frame(frame);bottom.pack(side='bottom',fill='x')
        table=ttk.Frame(frame);table.pack(fill='both',expand=True,pady=6)
        table.rowconfigure(0,weight=1);table.columnconfigure(0,weight=1)
        self.canvas=tk.Canvas(table,highlightthickness=0,height=220,bg=app.palette['window'])
        self.canvas.grid(row=0,column=0,sticky='nsew')
        vertical=ttk.Scrollbar(table,orient='vertical',command=self.canvas.yview);vertical.grid(row=0,column=1,sticky='ns')
        horizontal=ttk.Scrollbar(table,orient='horizontal',command=self.canvas.xview);horizontal.grid(row=1,column=0,sticky='ew')
        self.canvas.configure(yscrollcommand=vertical.set,xscrollcommand=horizontal.set)
        self.table=ttk.Frame(self.canvas,padding=3);self._table_id=self.canvas.create_window(0,0,window=self.table,anchor='nw')
        self.table.bind('<Configure>',lambda _e:self.canvas.configure(scrollregion=self.canvas.bbox('all')))
        self.canvas.bind('<Configure>',self._fit_table)
        toolbar=ttk.Frame(bottom);toolbar.pack(fill='x')
        self.add_button=ttk.Button(toolbar,text=tr('Add mapping'),command=self.add_row);self.add_button.pack(side='left')
        ttk.Button(toolbar,text=tr('Restore defaults'),command=self.restore_defaults).pack(side='left',padx=6)
        ttk.Button(toolbar,text=tr('Details…'),command=self.details).pack(side='right')
        label=ttk.Label(bottom,text=tr('Set Outlook shortcuts first. Avoid duplicate remappers.'),wraplength=640)
        label.pack(fill='x',pady=(8,4));self.notes.append(label)
        footer=ttk.Frame(bottom);footer.pack(fill='x',pady=(6,0))
        self.draft_label=ttk.Label(footer,textvariable=self.draft_status);self.draft_label.pack(side='left')
        actions=ttk.Frame(footer);actions.pack(side='right')
        ttk.Button(actions,text=tr('Cancel'),command=self.close).pack(side='right')
        self.ok_button=ttk.Button(actions,text=tr('OK'),command=lambda:self.apply(True));self.ok_button.pack(side='right',padx=6)
        self.apply_button=ttk.Button(actions,text=tr('Apply'),command=self.apply);self.apply_button.pack(side='right')
        def fit_footer(event):
            self.draft_label.pack_forget();actions.pack_forget()
            self.draft_label.pack(side='top' if self.draft_label.winfo_reqwidth()+actions.winfo_reqwidth()+12>event.width else 'left',anchor='w')
            actions.pack(side='right')
        footer.bind('<Configure>',fit_footer)
        for row in settings['bindings']:self.add_row(row)
        self.protocol('WM_DELETE_WINDOW',self.close);self.bind('<Escape>',lambda _e:self.close())
        self.bind('<Control-Return>',lambda _e:self.apply(True));guard_dialog_keys(self)
        area=popup_work_area(self.owner);width=min(820,area[2]-area[0]-40);height=min(610,area[3]-area[1]-64)
        self.geometry(f'{max(360,width)}x{max(280,height)}');self.minsize(min(480,width),min(350,height))
        self.bind('<Configure>',self._wrap,add='+')
        self.deiconify();position_popup_in_work_area(self,self.owner,area)
        self._visibility=WindowVisibilityGuard(self,fit_to_monitor=True,role='Outlook hotkeys')
        self.grab_set();self.enable_control.focus_set();self._changed();self._poll()
        if os.name!='nt':self.enable_control.state(['disabled'])

    def details(self):
        messagebox.showinfo(tr('Outlook hotkeys'),tr(
            'Release a key to run its Quick Step once. Modified keys keep their normal behavior.')+'\n\n'+tr(
            'Configure Ctrl+Shift+1–9 Quick Steps in Outlook first. Disable other remappers for these keys. Minimizing PFC is OK.')+'\n\n'+tr(
            '` is the physical key below Esc (the same key as ~ on US keyboards).')+'\n\n'+tr(
            'Same privilege level required. Browser Outlook is not supported. No mail, window titles or typed text are recorded.')+'\n\n'+tr(
            'Closing PFC stops the mappings. Outlook decides what each Quick Step does; mappings do not create or change Quick Steps.'),parent=self)

    def _wrap(self,event):
        if event.widget is self:
            for label in self.notes:label.configure(wraplength=max(200,self.winfo_width()-28))

    def _fit_table(self,_event=None):
        self.table.update_idletasks()
        self.canvas.itemconfigure(self._table_id,width=max(self.canvas.winfo_width(),self.table.winfo_reqwidth()))

    def add_row(self,row=None):
        if len(self.rows)>=12:return
        if row is None:
            used={item['key'].get() for item in self.rows}
            key=next((k for k in OUTLOOK_TRIGGER_KEYS if k not in used),None)
            if key is None:return
            row={'key':key,'target':'Ctrl+Shift+1','enabled':False}
        item={'key':tk.StringVar(self,value=row['key']), 'target':tk.StringVar(self,value=row['target']),
              'enabled':tk.BooleanVar(self,value=row['enabled'])}
        self.rows.append(item)
        for var in item.values():var.trace_add('write',self._changed)
        self._rebuild_rows();self._changed()

    def _rebuild_rows(self):
        for child in self.table.winfo_children():child.destroy()
        for column,text in enumerate(('On','Trigger','Outlook shortcut','')):
            ttk.Label(self.table,text=tr(text)).grid(row=0,column=column,sticky='w',padx=5,pady=3)
        for number,item in enumerate(self.rows,1):
            ttk.Checkbutton(self.table,variable=item['enabled']).grid(row=number,column=0,padx=5,pady=5)
            ttk.Combobox(self.table,textvariable=item['key'],values=tuple(OUTLOOK_TRIGGER_KEYS),state='readonly',width=7).grid(row=number,column=1,sticky='ew',padx=5)
            ttk.Combobox(self.table,textvariable=item['target'],values=OUTLOOK_TARGET_KEYS,state='readonly',width=19).grid(row=number,column=2,sticky='ew',padx=5)
            ttk.Button(self.table,text=tr('Remove'),command=lambda i=item:self.remove_row(i)).grid(row=number,column=3,padx=5)
        self.table.columnconfigure(2,weight=1)
        self._fit_table()

    def remove_row(self,item):
        if len(self.rows)<=1:return
        self.rows.remove(item)
        # Keep removed variables owned by this dialog until UI-thread destruction.
        self._retired=getattr(self,'_retired',[])+list(item.values())
        self._rebuild_rows();self._changed()

    def restore_defaults(self):
        self._retired=getattr(self,'_retired',[])+[v for item in self.rows for v in item.values()]
        self.rows=[];self.enabled.set(False)
        for row in default_outlook_settings()['bindings']:self.add_row(row)

    def value(self):
        return {'enabled':bool(self.enabled.get()),'bindings':[{k:v.get() for k,v in row.items()} for row in self.rows]}

    def _changed(self,*_args):
        if not hasattr(self,'apply_button'):return
        dirty=self.value()!=self.original
        self.apply_button.state(['!disabled'] if dirty else ['disabled'])
        self.draft_status.set(tr('Unsaved changes') if dirty else tr('No pending changes'))
        self.add_button.state(['disabled'] if len(self.rows)>=12 else ['!disabled'])

    def _poll(self):
        if self._closing:return
        service=self.app._outlook_keys
        self.status.set(tr('Status')+': '+tr(OUTLOOK_STATUS_TEXT.get(service.state,'Unavailable'))+
                        (f' · {service.error_code}' if service.error_code else ''))
        self._poll_job=self.after(400,self._poll)

    def apply(self,close=False):
        try:value=validate_outlook_settings(self.value())
        except ValueError as exc:
            messagebox.showerror(tr('Outlook hotkeys'),tr(str(exc)),parent=self);return
        if os.name!='nt' and value['enabled']:
            messagebox.showerror(tr('Outlook hotkeys'),tr('Windows only'),parent=self);return
        try:self.app.set_outlook_hotkeys(value)
        except OSError:
            messagebox.showerror(tr('Outlook hotkeys'),tr('Settings could not be saved.'),parent=self);return
        self.original=value;self._changed()
        if close:self.close()

    def close(self):
        self.destroy()
        try:
            if self.owner is not self.app and self.owner.winfo_exists():self.owner.grab_set();self.owner.focus_set()
        except tk.TclError:pass

    def destroy(self):
        if self._closing:return
        self._closing=True
        if self._poll_job is not None:self.after_cancel(self._poll_job);self._poll_job=None
        guard=getattr(self,'_visibility',None)
        if guard:guard.close()
        super().destroy()
        release_owned_variables(self,'rows','enabled','status','draft_status','_retired')
