"""Compact mouse controls, independent hardware state, explicit persistent writes."""
import os
import tkinter as tk
from tkinter import ttk,messagebox

from .i18n import tr
from .mxmouse import MX_BUTTONS,MX_TARGETS,default_mx_settings,read_mx_settings,validate_mx_settings
from .windowplacement import popup_work_area,position_popup_in_work_area,WindowVisibilityGuard
from .flowlayout import guard_dialog_keys
from .dialogs import release_owned_variables


MX_STATUS_TEXT={
    'off':'Off','starting':'Starting…','on':'On · all mice','native-on':'Native inversion verified',
    'restored':'Original wheel settings restored','windows-only':'Windows only','stopping':'Stopping…',
    'waiting':'Waiting for Bolt receiver · slot 5','timeout':'Receiver timed out · retrying',
    'another-controller':'Exit the standalone mouse utility or other PFC instance',
    'options-conflict':'Exit Options+ and its agent, then Retry',
    'unsupported':'Unsupported or ambiguous receiver/device · no change',
    'backup-error':'Original settings unavailable or mismatched · no change',
    'readback-error':'Wheel readback failed · inspect and restore',
    'device-error':'Device operation failed · inspect and Retry',
    'hook-error':'Unavailable · mouse hook failed','send-error':'Paused · shortcut input failed',
    'overload':'Paused · input queue full','invalid':'Off · invalid saved mappings',
    'no-mappings':'No enabled mappings',
}


class MXMouseDialog(tk.Toplevel):
    def __init__(self,app,parent=None):
        super().__init__(parent or app);self.withdraw();self.app=app;self.owner=parent or app
        self.title(tr('MX Master 3S controls'));self.transient(self.owner);self._closing=False;self._poll_job=None
        try:settings=read_mx_settings(app.config_data)
        except (ValueError,TypeError):settings=default_mx_settings()
        self.original=settings;self.rows=[];self.notes=[]
        self.enabled=tk.BooleanVar(self,value=settings['enabled']);self.native=tk.BooleanVar(self,value=settings['native_inverted'])
        self.button_status=tk.StringVar(self);self.wheel_status=tk.StringVar(self);self.draft_status=tk.StringVar(self)
        frame=ttk.Frame(self,padding=10);frame.pack(fill='both',expand=True)
        footer=ttk.Frame(frame);footer.pack(side='bottom',fill='x',pady=(8,0))
        self.draft_label=ttk.Label(footer,textvariable=self.draft_status);self.draft_label.pack(anchor='w')
        actions=ttk.Frame(footer);actions.pack(fill='x',pady=(5,0))
        commands=ttk.Frame(actions);utilities=ttk.Frame(actions)
        ttk.Button(commands,text=tr('Cancel'),width=0,command=self.close).pack(side='right')
        self.ok_button=ttk.Button(commands,text=tr('OK'),width=0,command=lambda:self.apply(True));self.ok_button.pack(side='right',padx=5)
        self.apply_button=ttk.Button(commands,text=tr('Apply'),width=0,command=self.apply);self.apply_button.pack(side='right')
        self.retry_button=ttk.Button(utilities,text=tr('Retry'),width=0,command=app._configure_mx_mouse);self.retry_button.pack(side='left')
        self.details_button=ttk.Button(utilities,text=tr('Details…'),width=0,command=self.details);self.details_button.pack(side='left',padx=5)
        def fit_actions(event):
            commands.grid_forget();utilities.grid_forget()
            compact=commands.winfo_reqwidth()+utilities.winfo_reqwidth()+10<=event.width
            utilities.grid(row=0,column=0,sticky='w')
            commands.grid(row=0 if compact else 1,column=1 if compact else 0,sticky='e',pady=(0 if compact else 5,0))
            actions.columnconfigure(0,weight=1);actions.columnconfigure(1,weight=0)
        actions.bind('<Configure>',fit_actions)
        viewport=ttk.Frame(frame);viewport.pack(fill='both',expand=True);viewport.columnconfigure(0,weight=1);viewport.rowconfigure(0,weight=1)
        self.canvas=tk.Canvas(viewport,highlightthickness=0,bg=app.palette['window']);self.canvas.grid(row=0,column=0,sticky='nsew')
        scroll=ttk.Scrollbar(viewport,orient='vertical',command=self.canvas.yview);scroll.grid(row=0,column=1,sticky='ns')
        self.canvas.configure(yscrollcommand=scroll.set)
        self.body=ttk.Frame(self.canvas,padding=(0,0,8,0));self._body_id=self.canvas.create_window(0,0,window=self.body,anchor='nw')
        self.body.bind('<Configure>',lambda _e:self.canvas.configure(scrollregion=self.canvas.bbox('all')))
        self.canvas.bind('<Configure>',self._fit)
        self.enable_control=ttk.Checkbutton(self.body,text=tr('Enable button shortcuts'),variable=self.enabled)
        self.enable_control.pack(anchor='w');self._note(self.button_status,variable=True)
        self._note('All mice · all apps · keep PFC running')
        table=ttk.Frame(self.body);table.pack(fill='x',pady=(6,10));table.columnconfigure(2,weight=1)
        for index,button in enumerate(MX_BUTTONS):
            row=next(r for r in settings['bindings'] if r['button']==button)
            on=tk.BooleanVar(self,value=row['enabled']);target=tk.StringVar(self,value=row['target'])
            self.rows.append({'button':button,'enabled':on,'target':target})
            ttk.Checkbutton(table,variable=on).grid(row=index,column=0,pady=5,sticky='w')
            ttk.Label(table,text=tr({'Middle':'Middle click','Back':'Back button','Forward':'Forward button'}[button])).grid(row=index,column=1,padx=(4,10),sticky='w')
            ttk.Combobox(table,textvariable=target,values=tuple(MX_TARGETS),state='readonly',width=12).grid(row=index,column=2,sticky='ew')
        ttk.Separator(self.body).pack(fill='x',pady=6)
        self.native_control=ttk.Checkbutton(self.body,text=tr('Maintain wheel inversion'),variable=self.native)
        self.native_control.pack(anchor='w');self._note(self.wheel_status,variable=True)
        self._note('MX Master 3S · Bolt slot 5 only · no Bluetooth')
        self._note('Wheel settings stay on the mouse after PFC exits.')
        self.restore_button=ttk.Button(self.body,text=tr('Restore original wheel settings…'),command=self.restore)
        self.restore_button.pack(anchor='w',pady=(6,0))
        for widget in (self.canvas,self.body,*self.notes):
            widget.bind('<MouseWheel>',lambda e:self.canvas.yview_scroll(-1 if e.delta>0 else 1,'units'))
            widget.bind('<Button-4>',lambda _e:self.canvas.yview_scroll(-1,'units'))
            widget.bind('<Button-5>',lambda _e:self.canvas.yview_scroll(1,'units'))
        self.bind('<FocusIn>',self._reveal_focus,add='+')
        for var in (self.enabled,self.native,*[v for r in self.rows for k,v in r.items() if k!='button']):
            var.trace_add('write',self._changed)
        self.protocol('WM_DELETE_WINDOW',self.close);self.bind('<Escape>',lambda _e:self.close());guard_dialog_keys(self)
        area=popup_work_area(self.owner);width=min(720,area[2]-area[0]-40);height=min(630,area[3]-area[1]-64)
        self.geometry(f'{max(360,width)}x{max(280,height)}');self.minsize(min(440,width),min(340,height))
        self.deiconify();position_popup_in_work_area(self,self.owner,area)
        self._visibility=WindowVisibilityGuard(self,fit_to_monitor=True,role='MX mouse controls')
        self.grab_set();self.enable_control.focus_set();self._changed();self._poll()
        if os.name!='nt':
            for control in (self.enable_control,self.native_control,self.retry_button,self.restore_button):control.state(['disabled'])

    def _note(self,text,variable=False):
        label=ttk.Label(self.body,wraplength=620,**({'textvariable':text} if variable else {'text':tr(text)}))
        label.pack(fill='x',pady=(4,0));self.notes.append(label)

    def _fit(self,event):
        self.canvas.itemconfigure(self._body_id,width=event.width)
        for label in self.notes:label.configure(wraplength=max(140,event.width-12))

    def _reveal_focus(self,event):
        widget=event.widget
        if not str(widget).startswith(str(self.body)+'.'):return
        top=widget.winfo_rooty()-self.canvas.winfo_rooty()
        if top<0 or top+widget.winfo_height()>self.canvas.winfo_height():
            y=widget.winfo_rooty()-self.body.winfo_rooty()
            self.canvas.yview_moveto(max(0,(y-10)/max(1,self.body.winfo_height())))

    def value(self):
        return {'enabled':self.enabled.get(),'native_inverted':self.native.get(),'bindings':[
            {'button':r['button'],'target':r['target'].get(),'enabled':r['enabled'].get()} for r in self.rows]}

    def _changed(self,*_args):
        dirty=self.value()!=self.original
        self.apply_button.state(['!disabled'] if dirty else ['disabled'])
        self.draft_status.set(tr('Unsaved changes') if dirty else tr('No pending changes'))

    def _poll(self):
        if self._closing:return
        service=self.app._mx_mouse
        self.button_status.set(tr('Buttons')+': '+tr(MX_STATUS_TEXT.get(service.button_state,'Unavailable')))
        wheel_text='Not maintained · device setting unchanged' if service.wheel_state=='off' else MX_STATUS_TEXT.get(service.wheel_state,'Unavailable')
        self.wheel_status.set(tr('Thumb wheel')+': '+tr(wheel_text))
        if os.name=='nt':self.restore_button.state(['!disabled'] if self.app._mx_backup.is_file() else ['disabled'])
        self._poll_job=self.after(400,self._poll)

    def details(self):
        messagebox.showinfo(tr('MX Master 3S controls'),tr(
            'Buttons apply to every mouse, not just MX Master. Release once to run; modified clicks keep their original behavior. Same privilege level required.')+'\n\n'+tr(
            'Exit the standalone mouse utility and Options+ (including its agent) before enabling PFC controls. No programs are stopped automatically.')+'\n\n'+tr(
            'Native wheel support is limited to one Bolt receiver, slot 5, and a verified MX Master 3S. Bluetooth and other slots are not changed. Vertical scrolling is untouched.')+'\n\n'+tr(
            'Unchecking maintenance stops future wheel writes; it does not undo device settings. Restore uses the snapshot saved before the first PFC change, not factory defaults or an older utility backup.'),parent=self)

    def apply(self,close=False):
        value=validate_mx_settings(self.value())
        if value==self.original:
            if close:self.close()
            return
        if os.name!='nt' and (value['enabled'] or value['native_inverted']):return
        if value['native_inverted'] and not self.original['native_inverted']:
            if not messagebox.askyesno(tr('Native thumb wheel'),tr(
                'Apply native inversion to Bolt slot 5? The setting stays on the mouse after PFC exits. PFC saves the current wheel settings first; Restore reverts to that snapshot.'),parent=self):return
        try:self.app.set_mx_mouse(value)
        except OSError:
            messagebox.showerror(tr('MX Master 3S controls'),tr('Settings could not be saved.'),parent=self);return
        self.original=value;self._changed()
        if close:self.close()

    def restore(self):
        if self.value()!=self.original:
            messagebox.showinfo(tr('MX Master 3S controls'),tr('Apply or cancel pending changes before restoring.'),parent=self);return
        if not messagebox.askyesno(tr('Native thumb wheel'),tr('Stop maintenance and restore the saved original wheel settings on this receiver?'),parent=self):return
        value=self.value();value['native_inverted']=False
        try:self.app.set_mx_mouse(value,restore=True)
        except OSError:
            messagebox.showerror(tr('MX Master 3S controls'),tr('Settings could not be saved.'),parent=self);return
        self.native.set(False);self.original=value;self._changed()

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
        super().destroy();release_owned_variables(self,'rows','enabled','native','button_status','wheel_status','draft_status')
