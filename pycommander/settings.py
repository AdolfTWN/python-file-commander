"""Categorized, draft-first preferences. No filesystem scanning or network preview."""
import os
import math
import struct
import zlib
from pathlib import Path
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk, filedialog, messagebox
from datetime import datetime
from functools import lru_cache

from .i18n import tr, LANGUAGES
from .tabs import TAB_STYLES, color_scheme
from .columnsettings import modified_text, font_snapshot
from .homeprefix import PREFIX_ICONS, prefix_icon
from .settingsshots import SETTINGS_SHOTS
from .settingspreview import SettingsSamplePreview, SettingsLayoutPreview
from .windowplacement import popup_work_area, position_popup_in_work_area
from .icons import _hex_rgba, _chunk
from .latency import latency_call
from .dialogs import release_owned_variables, release_owned_images, release_owned_fonts
from .flowlayout import schedule_owned_idle


SETTINGS_CATEGORIES = (
    ('appearance', 'Appearance'), ('layout', 'Layout & Tabs'),
    ('columns', 'File Columns'), ('navigation', 'Paths & Operations'),
    ('preview', 'Preview'), ('general', 'General'),
)


@lru_cache(maxsize=24)
def _choice_coverage(size, kind, selected):
    """Four-sample antialiasing by scanline spans, not per-sample geometry.

    Only detached bytes are cached. Geometry is shared across theme/disabled
    states; Tk images remain owned by their interpreter as before.
    """
    extent=size*4;unit=extent/20;mask=bytearray(extent*extent)
    def fill(y,lo,hi,value):
        left=max(0,math.ceil(lo*unit-.5));right=min(extent,math.floor(hi*unit-.5)+1)
        if right>left:mask[y*extent+left:y*extent+right]=bytes((value,))*(right-left)
    def circle(y,py,cx,cy,r,value):
        squared=r*r-(py-cy)**2
        if squared>=0:
            half=math.sqrt(squared);fill(y,cx-half,cx+half,value)
    def rounded(y,py,lo,hi,r,value):
        dy=py-max(lo+r,min(py,hi-r));squared=r*r-dy*dy
        if squared>=0:
            half=math.sqrt(squared);fill(y,lo+r-half,hi-r+half,value)
    def capsule(y,py,x1,y1,x2,y2,r):
        circle(y,py,x1,y1,r,3);circle(y,py,x2,y2,r,3)
        length=math.hypot(x2-x1,y2-y1);nx=-(y2-y1)*r/length;ny=(x2-x1)*r/length
        points=((x1+nx,y1+ny),(x2+nx,y2+ny),(x2-nx,y2-ny),(x1-nx,y1-ny))
        intersections=[]
        for (ax,ay),(bx,by) in zip(points,points[1:]+points[:1]):
            if ay!=by and min(ay,by)<=py<=max(ay,by):
                intersections.append(ax+(py-ay)*(bx-ax)/(by-ay))
        if intersections:fill(y,min(intersections),max(intersections),3)
    for y in range(extent):
        py=(y+.5)/unit
        if kind=='check':
            rounded(y,py,1,19,2.3,1);rounded(y,py,2.2,17.8,1.2,2)
            if selected:
                capsule(y,py,5,10,8.5,13.5,1.15);capsule(y,py,8.5,13.5,15,6.5,1.15)
        else:
            circle(y,py,10,10,9,1);circle(y,py,10,10,7.8,2)
            if selected:circle(y,py,10,10,4.5,3)
    coverage=bytearray()
    for row in range(size):
        for column in range(size):
            start=row*4*extent+column*4
            samples=(mask[start:start+4]+mask[start+extent:start+extent+4]+
                     mask[start+2*extent:start+2*extent+4]+mask[start+3*extent:start+3*extent+4])
            coverage.extend((samples.count(1),samples.count(2),samples.count(3)))
    return bytes(coverage)


def _choice_png(size, kind, selected, colors):
    edge,face,ink=map(_hex_rgba,colors);coverage=_choice_coverage(size,kind,selected)
    rgba=bytearray();palette={}
    for row in range(size):
        rgba.append(0)
        for position in range(row*size*3,(row+1)*size*3,3):
            counts=coverage[position:position+3]
            pixel=palette.get(counts)
            if pixel is None:
                a,b,c=counts;total=a+b+c
                pixel=bytes((*[round((a*edge[i]+b*face[i]+c*ink[i])/total) if total else 0
                                for i in range(3)],round(total*255/16)))
                palette[counts]=pixel
            rgba.extend(pixel)
    header=struct.pack('>IIBBBBB',size,size,8,6,0,0,0)
    return b'\x89PNG\r\n\x1a\n'+_chunk(b'IHDR',header)+_chunk(b'IDAT',zlib.compress(bytes(rgba),9))+_chunk(b'IEND',b'')


@lru_cache(maxsize=48)
def settings_check_icon_png(size, selected, disabled, dark):
    """A crisp tick (never the Clam theme's X), independent of installed fonts."""
    if disabled:
        edge,face,ink=('#657380','#394550','#a3afba') if dark else ('#aeb8c2','#e2e6ea','#657380')
    elif selected:
        edge,face,ink=('#8bc8ff','#8bc8ff','#153449') if dark else ('#176fbc','#176fbc','#ffffff')
    else:
        edge,face,ink=('#a9bbc9','#252d35','#ffffff') if dark else ('#5b6c7b','#ffffff','#153449')
    return _choice_png(size,'check',selected,(edge,face,ink))


def readable_check_style(owner, font, dark=False, prefix='Prefs'):
    """Shared scalable tick indicators, owned by the Tk root across dialogs."""
    return _readable_choice_style(owner, font, dark, prefix, 'Checkbutton')


@lru_cache(maxsize=48)
def settings_radio_icon_png(size, selected, disabled, dark):
    """Round radio indicator with a distinct dot, at the text's reading scale."""
    edge, face, ink = (('#657380', '#394550', '#a3afba') if dark else
                       ('#aeb8c2', '#e2e6ea', '#657380')) if disabled else (
                      ('#a9bbc9', '#252d35', '#8bc8ff') if dark else
                      ('#5b6c7b', '#ffffff', '#176fbc'))
    return _choice_png(size,'radio',selected,(edge,face,ink))


def _readable_choice_style(owner, font, dark, prefix, kind):
    root = owner._root()
    size = max(18, font.metrics('linespace'))
    style = ttk.Style(owner)
    cache = getattr(root, '_readable_check_images', {})
    root._readable_check_images = cache
    fonts = getattr(root, '_readable_choice_fonts', {})
    root._readable_choice_fonts = fonts
    fonts[prefix, kind] = font
    key = (prefix, size, dark) if kind == 'Checkbutton' else (prefix, kind, size, dark)
    render = settings_check_icon_png if kind == 'Checkbutton' else settings_radio_icon_png
    if key not in cache:
        cache[key] = latency_call(getattr(root,'_ui_latency',None),
            'Generate control indicators ('+str(size)+' px)',
            lambda:{state:tk.PhotoImage(master=root,data=render(size,*state,dark),format='png')
                    for state in ((False,False),(True,False),(False,True),(True,True))})
    images = cache[key]
    name = f'PFC.{prefix}.{kind}.{size}.{int(dark)}.indicator'
    gap = max(4, round(size*.3))
    if name not in style.element_names():
        style.element_create(name, 'image', images[False, False],
            ('disabled', 'selected', images[True, True]),
            ('disabled', '!selected', images[False, True]),
            ('selected', images[True, False]), width=size+gap, sticky='w')
    layouts = getattr(root, '_readable_choice_layouts', {})
    root._readable_choice_layouts = layouts
    layouts.setdefault(kind, style.layout('T'+kind))
    def replace(layout):
        return [(name if element.endswith('.indicator') else element,
                 {key: replace(value) if key == 'children' else value
                  for key, value in options.items()}) for element, options in layout]
    target = (prefix+'.' if prefix else '')+'T'+kind
    style.layout(target, replace(layouts[kind]))
    style.configure(target, font=font, padding=(max(2, size//10), max(3, size//8)), indicatorsize=size)
    return target


def refresh_control_styles(owner, dark=False):
    """Refresh both existing and newly opened dialogs when interface zoom changes."""
    root = owner._root(); base = tkfont.nametofont('TkDefaultFont', root=root)
    for role, font in getattr(root, '_workflow_fonts', {}).items():
        font.configure(**font_snapshot(base, weight='bold' if role == 'heading' else 'normal'))
    chrome = getattr(root, '_compare_chrome_font', None)
    if chrome is not None: chrome.configure(**font_snapshot(base))
    _readable_choice_style(root, base, dark, '', 'Checkbutton')
    _readable_choice_style(root, base, dark, '', 'Radiobutton')
    for (prefix, kind), font in list(root._readable_choice_fonts.items()):
        _readable_choice_style(root, font, dark, prefix, kind)
    line = base.metrics('linespace'); padding = max(2, round(line*.12))
    style = ttk.Style(root)
    style.configure('PFCWorkflow.Treeview', rowheight=line+8)
    for kind in ('TButton', 'TMenubutton', 'TSpinbox', 'TCombobox', 'TEntry'):
        style.configure(kind, font=base, padding=padding, arrowsize=max(10, round(line*.6)))
    style.configure('TScrollbar', arrowsize=max(12, round(line*.65)))
    root.option_add('*Menu.font', 'TkMenuFont')
    root.option_add('*TCombobox*Listbox.font', 'TkTextFont')


def preference_specs(app):
    """key, category, group, label, choices (None = check), apply method."""
    return [
        ('color_scheme', 'appearance', 'Color Scheme', 'Color Scheme',
         [('light', 'Light'), ('light_grey', 'Light Grey'), ('dark', 'Dark')], 'apply_color_scheme'),
        ('auto_font_size', 'appearance', 'Font Size', 'Auto Font Size', None, 'set_auto_font_size'),
        ('font_size', 'appearance', 'Font Size', 'Font Size',
         [(k, f'{round(v*100)}%') for k, v in app._font_scales.items()], 'apply_font_size'),
        ('panel_count', 'layout', 'Panel Counts', 'Panel Counts',
         [(1, '1 Panel')] + [(n, tr('{count} Panels', count=n)) for n in range(2,5)], 'apply_panel_count'),
        ('tab_style', 'layout', 'Tab Style', 'Tab Style', list(TAB_STYLES.items()), 'apply_tab_style'),
        ('show_hidden', 'columns', 'Name · current tab', 'Show Hidden', None, 'set_hidden_visibility'),
        ('show_system', 'columns', 'Name · current tab', 'Show System', None, 'set_system_visibility'),
        ('show_extensions', 'columns', 'Name · current tab', 'Show File Extension', None, 'set_extension_visibility'),
        ('mix_sorting', 'columns', 'Name · all tabs', 'File/Folder Mix Sorting', None, 'set_mix_sorting'),
        ('long_name_scrolling', 'columns', 'Name · all tabs', 'Long Filename Scrolling', None, 'set_long_name_scrolling'),
        ('onedrive_overlay', 'columns', 'Status icons', 'OneDrive Sync Overlay', None, 'apply_column_settings'),
        ('vcs_overlay', 'columns', 'Status icons', 'Git / SVN Overlay', None, 'set_vcs_overlay'),
        ('column_ext', 'columns', 'Ext', 'Show Ext column', None, 'apply_column_settings'),
        ('column_size', 'columns', 'Size', 'Show Size column', None, 'apply_column_settings'),
        ('size_emphasis', 'columns', 'Size', 'Emphasize GB / TB', None, 'apply_column_settings'),
        ('column_modified', 'columns', 'Date Modified', 'Show Date Modified column', None, 'apply_column_settings'),
        ('date_order', 'columns', 'Date Modified', 'Date format', [('ymd','YYYY/MM/DD'), ('mdy','MM/DD/YYYY')], 'apply_column_settings'),
        ('time_style', 'columns', 'Date Modified', 'Time format',
         [('24','24-hour (hh:mm)'), ('12','12-hour (1136a / 0515p)'), ('none','Date only')], 'apply_column_settings'),
        ('right_click_menu', 'navigation', 'Right Click Menu', 'Right Click Menu',
         [('explorer','File Explorer'), ('pfc','PFC')], 'save_config'),
        ('recycle_bin', 'navigation', 'File Operation Settings', 'Send Delete to Recycle Bin', None, 'save_config'),
        ('continue_errors', 'navigation', 'File Operation Settings', 'Continue After File Errors', None, 'save_config'),
        ('extension_effect', 'preview', 'F3 Preview', 'Syntax colors & Markdown (Extension Effect)', None, 'set_extension_effect'),
        ('ui_language', 'general', 'UI Language', 'UI Language', list(LANGUAGES), 'apply_ui_language'),
        ('auto_start', 'general', 'Windows startup', 'Auto Start when boot', None, 'toggle_auto_start'),
    ]


class SettingsDialog(tk.Toplevel):
    def __init__(self, app, category='appearance'):
        super().__init__(app)
        self.withdraw()
        self.app = app
        self.pane = app.active
        self.title(tr('PFC Settings'))
        self.transient(app)
        # Snapshot the actual interface font, including automatic scaling.
        # Draft changes do not move controls until Apply; never shrink reading text.
        base = tkfont.nametofont('TkDefaultFont')
        # Ttk's resource cache and readable-choice styles retain font names.
        # Reuse root-owned names instead of feeding them a new, subsequently
        # deleted font on every reopen (native GDI handles then keep growing).
        fonts=getattr(app,'_settings_fonts',None)
        if fonts is None:
            fonts=app._settings_fonts={role:tkfont.Font(app) for role in ('normal','heading','small')}
        self.font,self.heading_font,self.small_font=(fonts[role] for role in ('normal','heading','small'))
        self.font.configure(**font_snapshot(base))
        self.heading_font.configure(**font_snapshot(self.font,weight='bold'))
        self.small_font.configure(**font_snapshot(self.font))
        self.specs = preference_specs(app)
        self.vars, self.original = {}, {}
        for key, _cat, _group, _label, choices, _method in self.specs:
            value = self._read(key)
            self.original[key] = value
            cls = tk.BooleanVar if choices is None else tk.IntVar if isinstance(value,int) else tk.StringVar
            self.vars[key] = cls(self, value=value)
            self.vars[key].trace_add('write', self._changed)
        self.prefix_original = [dict(item) for item in app.custom_home_prefixes]
        self.prefix_draft = [dict(item) for item in self.prefix_original]
        self.category = category if category in dict(SETTINGS_CATEGORIES) else 'appearance'
        self.controls = {}
        self.images = []
        self.status_var = tk.StringVar(self)
        self._shot_sources = {}
        self._shot_job = None
        self._page_top_job = None
        self._preview_expanded = set()
        self._build()
        self._work_area = area = popup_work_area(app)
        sw, sh = area[2]-area[0], area[3]-area[1]
        ratio=max(1,self.font.metrics('linespace')/20)
        width, height = min(round(1180*ratio), sw-48), min(round(720*ratio), sh-80)
        self.geometry(f'{width}x{height}')
        self.minsize(min(720,width), min(560,height))
        self.protocol('WM_DELETE_WINDOW', self.cancel)
        self.bind('<Escape>', lambda _e: self.cancel())
        # Stop application-wide file shortcuts from acting behind the modal dialog.
        self.bind('<KeyPress>', self._key_event, add='+')
        self.bind('<Control-Return>', lambda _e: self.apply(close=True))
        self.bind('<Control-MouseWheel>', lambda _e: 'break')
        self.bind('<Control-Button-4>', lambda _e: 'break')
        self.bind('<Control-Button-5>', lambda _e: 'break')
        self.bind('<MouseWheel>', self._wheel)
        self.bind('<Button-4>', lambda _e: self._scroll(-3))
        self.bind('<Button-5>', lambda _e: self._scroll(3))
        self.bind('<FocusIn>', self._reveal_focus, add='+')
        self.deiconify()
        position_popup_in_work_area(self, app, self._work_area)
        self.grab_set()
        self.nav.focus_set()

    def _read(self, key):
        if key in ('show_hidden','show_system','show_extensions'):
            return getattr(self.pane, key)
        if key.startswith('column_'):
            return self.app.column_visible_vars[key[7:]].get()
        return getattr(self.app, key+'_var').get()

    def _build(self):
        p = self.app.palette
        self.configure(bg=p['window'])
        style = ttk.Style(self)
        for suffix in ('TButton','TCheckbutton','TLabel','TCombobox','TEntry'):
            style.configure('Prefs.'+suffix, font=self.font)
        self._checkbutton_style(style)
        style.configure('PrefsTitle.TLabel', font=self.heading_font)
        self.footer = ttk.Frame(self, padding=12)
        self.footer.pack(side='bottom', fill='x')
        ttk.Button(self.footer, text=tr('OK'), style='Prefs.TButton', width=9,
                   command=lambda:self.apply(close=True)).pack(side='right')
        ttk.Button(self.footer, text=tr('Cancel'), style='Prefs.TButton', width=9,
                   command=self.cancel).pack(side='right', padx=6)
        self.apply_button = ttk.Button(self.footer, text=tr('Apply'), style='Prefs.TButton', width=9, command=self.apply)
        self.apply_button.pack(side='right')
        self.status_label = ttk.Label(self.footer, textvariable=self.status_var, style='Prefs.TLabel')
        self.status_label.pack(side='left', fill='x', expand=True)
        body = ttk.Frame(self, padding=(12,12,12,0)); body.pack(fill='both', expand=True)
        self.nav = tk.Listbox(body, font=self.font, width=18, exportselection=False,
                              activestyle='none', relief='flat', borderwidth=0,
                              highlightthickness=1, background=p['surface_alt'], foreground=p['text'],
                              selectbackground=p['selection'], selectforeground='#ffffff',
                              selectmode='browse')
        self.nav.pack(side='left', fill='y', padx=(0,14))
        self.compact_nav = ttk.Combobox(body, state='readonly', font=self.font,
            style='Prefs.TCombobox', values=[tr(label) for _,label in SETTINGS_CATEGORIES], width=1)
        self.compact_nav.bind('<<ComboboxSelected>>', lambda _e:
            self.show_page(SETTINGS_CATEGORIES[self.compact_nav.current()][0]))
        self._compact_navigation = False
        body.bind('<Configure>', self._layout_navigation)
        for _key, label in SETTINGS_CATEGORIES: self.nav.insert('end', tr(label))
        self.nav.bind('<<ListboxSelect>>', self._select)
        right = self.content_area = ttk.Frame(body); right.pack(fill='both', expand=True)
        title_bar=ttk.Frame(right);title_bar.pack(fill='x',pady=(0,6))
        self.title_label = ttk.Label(title_bar, style='PrefsTitle.TLabel'); self.title_label.pack(side='left')
        self.preview_toggle=ttk.Button(title_bar,style='Prefs.TButton',width=0,command=self.toggle_preview)
        # At large reading scales let preview + controls scroll together. A fixed
        # preview must never consume the whole viewport and hide every setting.
        self._whole_page_scroll = True
        if not self._whole_page_scroll:
            self.comparison = ttk.Frame(right)
            self.comparison.pack(fill='x', pady=(0,8))
        content = ttk.Frame(right); content.pack(fill='both', expand=True)
        self.canvas = tk.Canvas(content, highlightthickness=0, bg=p['window'])
        self.scrollbar = ttk.Scrollbar(content, orient='vertical', command=self.canvas.yview)
        self.scrollbar.pack(side='right', fill='y'); self.canvas.pack(fill='both', expand=True)
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.sheet = ttk.Frame(self.canvas)
        self.page_id = self.canvas.create_window(0,0,window=self.sheet,anchor='nw')
        if self._whole_page_scroll:
            self.comparison = ttk.Frame(self.sheet)
            self.comparison.pack(fill='x', pady=(0,8))
        self.intro = ttk.Label(self.sheet, text=tr('Changes take effect only after Apply or OK.'), style='Prefs.TLabel', wraplength=500)
        self.intro.pack(fill='x', pady=(0,8))
        self.comparison.bind('<Configure>', lambda _e:self._schedule_shots())
        self.page = ttk.Frame(self.sheet, padding=(2,0,12,10))
        self.page.pack(fill='x')
        self.sheet.bind('<Configure>', lambda _e:self._scroll_region())
        self.canvas.bind('<Configure>', self._resize)
        index = [key for key,_label in SETTINGS_CATEGORIES].index(self.category)
        self.nav.selection_set(index); self.nav.activate(index)
        self.show_page(self.category)

    def _layout_navigation(self, event):
        if getattr(self,'_destroying',False):return
        if event.widget is not self.nav.master: return
        longest = max(self.font.measure(tr(label)) for _,label in SETTINGS_CATEGORIES)
        compact = longest > event.width*.26
        if compact != self._compact_navigation:
            self._compact_navigation = compact
            if compact:
                self.nav.pack_forget()
                self.compact_nav.pack(side='top', fill='x', pady=(0,8), before=self.content_area)
            else:
                self.compact_nav.pack_forget()
                self.nav.pack(side='left', fill='y', padx=(0,14), before=self.content_area)
        if not compact:
            self.nav.configure(width=max(8,min(24,round((longest+18)/max(1,self.font.measure('0'))))))

    def _checkbutton_style(self, style):
        # Ttk elements retain image names after the dialog closes. Own these four
        # images on the application, reuse them on Apply/reopen, and keep the
        # native checkbutton's focus, mouse and Space-key behavior intact.
        dark=self.app.color_scheme_var.get()=='dark'
        readable_check_style(self, self.font, dark, 'Prefs')

    def _resize(self, event):
        if getattr(self,'_destroying',False):return
        self.canvas.itemconfigure(self.page_id,width=event.width)
        self._scroll_region()
        self.intro.configure(wraplength=max(100,event.width-12))
        for label in getattr(self,'wrap_labels',[]):
            label.configure(wraplength=max(140,event.width-36))
        self._schedule_shots()
        self._layout_cards(event.width)

    def _scroll_region(self):
        if getattr(self,'_destroying',False):return
        bounds = self.canvas.bbox('all')
        if bounds:
            self.canvas.configure(scrollregion=(0, 0, max(bounds[2], self.canvas.winfo_width()),
                                                 max(bounds[3], self.canvas.winfo_height())))

    def apply_scale(self, _scale=None):
        self.font.configure(**font_snapshot(tkfont.nametofont('TkDefaultFont')))
        self.heading_font.configure(**font_snapshot(self.font, weight='bold'))
        self.small_font.configure(**font_snapshot(self.font))
        self._checkbutton_style(ttk.Style(self))
        for sample, _ in self.layout_examples:
            sample.font.configure(**font_snapshot(self.font, size=-max(12, round(abs(self.font.cget('size'))*.85))))
            sample.bold.configure(**font_snapshot(sample.font, weight='bold'))
            sample.line = max(22, sample.font.metrics('linespace')+4)
            sample.canvas.configure(height=7*sample.line); sample._key = None; sample._schedule()
        sample = self.page_preview
        if sample is not None:
            sample.font.configure(**font_snapshot(self.font))
            sample.bold.configure(**font_snapshot(self.font, weight='bold'))
            sample.line = max(23, sample.font.metrics('linespace')+5)
            sample.canvas.configure(height=8*sample.line); sample._key = None; sample._schedule()
        self._schedule_shots()

    def _layout_cards(self, width):
        if getattr(self,'_destroying',False):return
        cards = getattr(self, '_comparison_cards', [])
        # Readable titles and diagrams take precedence over a forced two-column
        # layout. Keep Before first, After second in compact/high-scale windows.
        threshold = max(660, self.heading_font.measure(tr('After Apply · 4 Panels'))*2+64)
        stacked = width < threshold
        for i, card in enumerate(cards):
            card.grid_configure(row=i if stacked else 0, column=0 if stacked else i,
                                columnspan=2 if stacked else 1,
                                padx=(0, 0 if stacked else 8), pady=(0, 8))
        for label, control in getattr(self, '_compact_controls', []):
            narrow = width < label.winfo_reqwidth()+self.font.measure('MMMMMMMMMMMM')+70
            label.pack_configure(side='top' if narrow else 'left', anchor='w')
            control.pack_configure(side='top', fill='x', expand=True)
        bar = getattr(self, '_comparison_bar', None)
        if bar:
            label, button = bar
            narrow = width < label.winfo_reqwidth()+button.winfo_reqwidth()+24
            label.pack_configure(side='top' if narrow else 'left', anchor='w')
            button.pack_configure(side='top' if narrow else 'right', anchor='e')

    def _select(self, _event=None):
        selection=self.nav.curselection()
        if selection:self.show_page(SETTINGS_CATEGORIES[selection[0]][0])

    def toggle_preview(self):
        if self.category not in ('general','navigation'):return
        if self.category in self._preview_expanded:self._preview_expanded.remove(self.category)
        else:self._preview_expanded.add(self.category)
        self._sync_comparison_visibility()
        self._changed()
        if self._page_top_job is not None:self.after_cancel(self._page_top_job)
        self._page_top_job=self.after_idle(self._show_page_top)

    def _sync_comparison_visibility(self):
        optional=self.category in ('general','navigation')
        expanded=not optional or self.category in self._preview_expanded
        if optional:
            self.preview_toggle.configure(text=tr('Hide preview' if expanded else 'Show preview'))
            self.preview_toggle.pack(side='right')
        else:self.preview_toggle.pack_forget()
        if not expanded:
            self.comparison.pack_forget()
            return
        if optional and self.page_preview is None:
            self.page_preview=SettingsSamplePreview(self.comparison,self.category,self.font)
            self.page_preview.pack(fill='x')
        self.comparison.pack(before=self.intro if self._whole_page_scroll else self.canvas.master,
                             fill='x',pady=(0,8))

    def _label(self, parent, text, heading=False):
        label=ttk.Label(parent,text=tr(text),style='PrefsTitle.TLabel' if heading else 'Prefs.TLabel',wraplength=480)
        label.pack(anchor='w',fill='x',pady=(8 if heading else 2,6))
        self.wrap_labels.append(label)
        return label

    def show_page(self, category):
        if getattr(self,'_destroying',False):return
        self.category=category
        index=[key for key,_label in SETTINGS_CATEGORIES].index(category)
        self.compact_nav.current(index)
        if self.nav.curselection()!=(index,):
            self.nav.selection_clear(0,'end');self.nav.selection_set(index);self.nav.activate(index)
        release_owned_variables(self,'prefix_rows')
        # Labels may survive in destroyed widget cycles. Drop their image
        # references on the UI thread; source images remain in the live cache.
        for label,_values in getattr(self,'preview_labels',[]):label.image=None
        for child in self.page.winfo_children():child.destroy()
        for child in self.comparison.winfo_children():child.destroy()
        self.controls={};self.images=[];self.wrap_labels=[];self.preview_labels=[];self.date_example=None
        self.layout_examples=[];self.sample_title=None;self.danger_note=None;self.page_preview=None
        self._comparison_cards=[];self._compact_controls=[];self._comparison_bar=None
        self.title_label.configure(text=tr(dict(SETTINGS_CATEGORIES)[category]))
        self.canvas.yview_moveto(0)
        notes={
            'appearance':'Preview only — Apply or OK saves changes.',
            'layout':'Compare complete layouts and tab styles before applying.',
            'columns':'Name visibility applies to the tab where Settings was opened. Other column preferences apply to all tabs. Hidden columns can be restored here.',
            'navigation':'Configure file menus, delete behavior and path shortcuts. Changes apply only after Apply or OK.',
            'preview':'Controls F3 Preview only. It does not change files, index drives or enable external plugins.',
            'general':'Choose the interface language and Windows sign-in behavior. Updates remain a manual action in Help.',
        }
        self.intro.configure(text=tr(notes[category]))
        if category in ('appearance','layout'):
            self._previews()
        elif category not in ('general','navigation'):
            self.page_preview=SettingsSamplePreview(self.comparison,category,self.font)
            self.page_preview.pack(fill='x')
        self._sync_comparison_visibility()
        group=None
        for key,cat,title,label,choices,_method in self.specs:
            if cat!=category:continue
            compact=choices is not None
            if title!=group and category not in ('appearance','layout'):
                if group is not None:ttk.Separator(self.page).pack(fill='x',pady=8)
                if not compact or label!=title:self._label(self.page,title,True)
                group=title
            if choices is None:
                container=self.page
                if key in ('auto_font_size','onedrive_overlay'):
                    container=ttk.Frame(self.page);container.pack(fill='x',pady=5)
                if key=='auto_font_size':
                    ttk.Button(container,text=tr('Details…'),style='Prefs.TButton',command=lambda:messagebox.showinfo(
                        tr('Auto Font Size'),tr('Fits up to 30 filenames in Panels 1–2 when enabled or after window width, monitor or manual layout changes. Keeps the scale while browsing folders, tabs and scrolling. Range: 100–300%; Panels 3–4 are ignored.'),parent=self)).pack(side='right',padx=(6,0))
                control=ttk.Checkbutton(container,text=tr(label),variable=self.vars[key],style='Prefs.TCheckbutton')
                control.pack(side='left' if container is not self.page else 'top',anchor='w',pady=0 if container is not self.page else 5)
            else:
                container=self.page
                if compact:
                    container=ttk.Frame(self.page);container.pack(fill='x',pady=(4,6))
                    control_label=ttk.Label(container,text=tr(label),style='PrefsTitle.TLabel')
                    control_label.pack(side='left',padx=(0,8))
                elif label!=title:self._label(self.page,label)
                control=ttk.Combobox(container,state='readonly',style='Prefs.TCombobox',font=self.font,
                                      values=[tr('{count} Panels',count=value) if key=='panel_count' and value>1
                                              else tr(str(label)) for value,label in choices])
                control.current([v for v,_ in choices].index(self.vars[key].get()))
                control.pack(fill='x',expand=compact,pady=(0,0 if compact else 6))
                if compact:self._compact_controls.append((control_label,control))
                self._prepare_combo(control)
                control.bind('<<ComboboxSelected>>',lambda _e,k=key,c=control,opts=choices:self.vars[k].set(opts[c.current()][0]))
            self.controls[key]=control
            if key=='auto_start' and os.name!='nt':
                control.state(['disabled']); self._label(self.page,'Windows only. No system change is made on this platform.')
            hints={
                'auto_font_size':'Auto fits Panels 1–2 (100–300%). Stable while browsing.',
                'onedrive_overlay':'Attached top-right triangle: cyan-blue = local copy in sync; red = sync error; orange = syncing/pending; light violet = online only; yellow = paused; pink = warning. No triangle = unknown. Git/SVN stays top-left; bottom corners are reserved.',
                'size_emphasis':'GB is bold; TB is bold red. This changes display only, not file sizes.',
                'right_click_menu':'File Explorer uses the Windows native file menu. Blank-area and column menus remain PFC shortcuts.',
                'continue_errors':'Continue with the remaining files after a failure; errors are still reported.',
                'extension_effect':'On: syntax colors and formatted Markdown. Off: plain source text. Outline, properties, links and tables are in F3 Preview.',
                'ui_language':'Changes the interface after Apply, not your file names.',
                'auto_start':'Auto Start writes a Windows sign-in entry only when applied. Follow your organization’s software policy. Updates remain a manual action in Help.',
            }
            if key=='onedrive_overlay':
                ttk.Button(container,text=tr('Details…'),style='Prefs.TButton',width=0,
                    command=lambda text=hints[key]:messagebox.showinfo(tr('OneDrive Sync Overlay'),tr(text),parent=self)).pack(side='right',padx=(6,0))
            elif key in hints:self._label(self.page,hints[key])
            if key=='recycle_bin':self.danger_note=self._label(self.page,'')
            if key=='time_style':self.date_example=self._label(self.page,'')
        if category=='navigation':self._prefix_rows()
        if category=='general':
            ttk.Separator(self.page).pack(fill='x',pady=8)
            ttk.Button(self.page,text=tr('Outlook hotkeys')+'…',style='Prefs.TButton',
                       command=lambda:self.app.show_outlook_hotkeys(parent=self)).pack(anchor='w',pady=4)
            ttk.Button(self.page,text=tr('MX Master 3S controls')+'…',style='Prefs.TButton',
                       command=lambda:self.app.show_mx_mouse(parent=self)).pack(anchor='w',pady=4)
        for label in self.wrap_labels:
            label.configure(wraplength=max(140,self.canvas.winfo_width()-36))
        self._changed()
        self._layout_cards(self.canvas.winfo_width())
        if self._page_top_job is not None:self.after_cancel(self._page_top_job)
        self._page_top_job=self.after_idle(self._show_page_top)

    def _show_page_top(self):
        if getattr(self,'_destroying',False):return
        # Rebuilding a differently sized page changes the scrollregion after
        # show_page returns. Reset after geometry settles, not against the old
        # page's region (which can strand the preview above the viewport).
        self._page_top_job=None
        self.update_idletasks()
        self.canvas.yview_moveto(0)

    def _previews(self):
        if self.category=='layout':
            return self._layout_previews()
        bar=ttk.Frame(self.comparison);bar.pack(fill='x')
        title=ttk.Label(bar,text=tr('Style comparison'),style='PrefsTitle.TLabel');title.pack(side='left')
        enlarge=ttk.Button(bar,text=tr('Compare at full size…'),style='Prefs.TButton',
                   command=lambda:self._enlarge(None));enlarge.pack(side='right')
        self._comparison_bar=(title,enlarge)
        caption=ttk.Label(self.comparison,text=tr('Sample style at 100%; text size shown below.' if self.category=='appearance'
                          else 'Sample tabs and file list; panel layout is shown below.'),
                          style='Prefs.TLabel',wraplength=480)
        caption.pack(fill='x',pady=(2,4));self.comparison_caption=caption
        cards=ttk.Frame(self.comparison);cards.pack(fill='x')
        cards.columnconfigure((0,1),weight=1,uniform='preview')
        for i,(title,values) in enumerate((('Current style',self.original),('After Apply',None))):
            card=ttk.Frame(cards);card.grid(row=0,column=i,sticky='nsew',padx=(0,8))
            self._comparison_cards.append(card)
            ttk.Label(card,text=tr(title),style='PrefsTitle.TLabel').pack(anchor='w',pady=(2,4))
            label=tk.Label(card,bd=1,relief='solid',anchor='center',bg=self.app.palette['surface'],cursor='hand2')
            label.pack(fill='x',pady=(0,8))
            label.bind('<Button-1>',lambda _e:self._enlarge(None))
            self.preview_labels.append((label,values))
        if self.category=='appearance':
            self.sample_title=ttk.Label(self.comparison,style='PrefsTitle.TLabel')
            self.sample_title.pack(anchor='w',pady=(0,3))
            self.sample_font=tkfont.Font(self)
            # Reserve the maximum sample height: choosing 100–300% cannot move
            # the controls under the pointer or push the comparison off-screen.
            self.sample_font.configure(size=-round(self._sample_pixels()*3))
            self.sample_box_height=self.sample_font.metrics('linespace')+4
            holder=ttk.Frame(self.comparison,height=self.sample_box_height)
            holder.pack(fill='x');holder.pack_propagate(False)
            self.font_example=tk.Label(holder,text='Notes.md · Aa 123',anchor='w',
                bg=self.app.palette['surface'],fg=self.app.palette['text'],font=self.sample_font)
            self.font_example.pack(fill='both',expand=True)

    def _layout_previews(self):
        bar=ttk.Frame(self.comparison);bar.pack(fill='x')
        title=ttk.Label(bar,text=tr('Panel layout comparison'),style='PrefsTitle.TLabel');title.pack(side='left')
        enlarge=ttk.Button(bar,text=tr('Enlarge comparison…'),style='Prefs.TButton',
                   command=lambda:self._enlarge(None));enlarge.pack(side='right')
        self._comparison_bar=(title,enlarge)
        self.comparison_caption=ttk.Label(self.comparison,
            text=tr('Whole-window illustration. The left stays unchanged until Apply; the right follows your choices.'),
            style='Prefs.TLabel',wraplength=480)
        self.comparison_caption.pack(fill='x',pady=(2,4))
        cards=ttk.Frame(self.comparison);cards.pack(fill='x')
        cards.columnconfigure((0,1),weight=1,uniform='layout-preview')
        for i,values in enumerate((self.original,None)):
            sample=SettingsLayoutPreview(cards,self.font,before=i==0)
            sample.grid(row=0,column=i,sticky='nsew',padx=(0,8))
            self._comparison_cards.append(sample)
            self.layout_examples.append((sample,values))

    def _enlarge(self,values):
        layout=self.category=='layout'
        popup=tk.Toplevel(self);popup.transient(self);popup.title(tr('Panel layout comparison' if layout else 'Style comparison'))
        sw,sh=self.winfo_screenwidth(),self.winfo_screenheight()
        wide=sw>=1180
        width,height=min(sw-48,1140 if wide else 620),min(sh-80,(410 if wide else 720) if layout else (330 if wide else 600))
        popup.geometry(f'{width}x{height}+{max(0,(sw-width)//2)}+{max(0,(sh-height)//2)}')
        footer=ttk.Frame(popup);footer.pack(side='bottom',fill='x',pady=8)
        canvas=tk.Canvas(popup,highlightthickness=0,bg=self.app.palette['window'])
        vertical=ttk.Scrollbar(popup,command=canvas.yview);vertical.pack(side='right',fill='y')
        horizontal=ttk.Scrollbar(popup,orient='horizontal',command=canvas.xview);horizontal.pack(side='bottom',fill='x')
        canvas.pack(fill='both',expand=True)
        canvas.configure(yscrollcommand=vertical.set,xscrollcommand=horizontal.set)
        body=ttk.Frame(canvas,padding=10);canvas.create_window(0,0,window=body,anchor='nw')
        for i,(title,state) in enumerate((('Current style',self.original),('After Apply',values or {k:v.get() for k,v in self.vars.items()}))):
            card=ttk.Frame(body);card.grid(row=0 if wide else i,column=i if wide else 0,padx=6,pady=4)
            if layout:
                sample=SettingsLayoutPreview(card,self.font,before=i==0,height=220)
                sample.canvas.configure(width=540)
                sample.pack();sample.update_sample(state)
                continue
            ttk.Label(card,text=tr(title),style='PrefsTitle.TLabel').pack(anchor='w',pady=(0,6))
            shot=tk.PhotoImage(master=popup,data=SETTINGS_SHOTS[state['color_scheme']+'/'+state['tab_style']],format='png')
            label=ttk.Label(card,image=shot);label.image=shot;label.pack()
        body.bind('<Configure>',lambda _e:canvas.configure(scrollregion=canvas.bbox('all')))
        popup.bind('<MouseWheel>',lambda e:(canvas.yview_scroll(-1 if e.delta>0 else 1,'units'),'break')[-1])
        popup.bind('<Button-4>',lambda _e:(canvas.yview_scroll(-3,'units'),'break')[-1])
        popup.bind('<Button-5>',lambda _e:(canvas.yview_scroll(3,'units'),'break')[-1])
        def close():
            popup.grab_release();popup.destroy();self.grab_set();self.nav.focus_set()
        button=ttk.Button(footer,text=tr('Close'),command=close,style='Prefs.TButton')
        button.pack()
        popup.protocol('WM_DELETE_WINDOW',close);popup.bind('<Escape>',lambda _e:close())
        popup.bind('<KeyPress>',self._key_event,add='+')
        popup.grab_set()
        popup.update_idletasks();button.focus_force()

    def _schedule_shots(self):
        if getattr(self,'_destroying',False):return
        if self._shot_job is None:self._shot_job=self.after_idle(self._update_shots)

    def _update_shots(self):
        if getattr(self,'_destroying',False):return
        if self._shot_job is not None:self.after_cancel(self._shot_job);self._shot_job=None
        width=max(120,(self.comparison.winfo_width()-26)//2)
        # Crop the relevant tab/path/list detail, then resize with smaller steps
        # than integer subsampling. Original full screenshots remain in Compare.
        factor=max(4,math.ceil(360*4/min(360,width)))
        if getattr(self,'comparison_caption',None) is not None and self.comparison_caption.winfo_exists():
            self.comparison_caption.configure(wraplength=max(100,self.comparison.winfo_width()-12))
        if self.sample_title is not None:
            self.sample_title.configure(wraplength=max(100,self.comparison.winfo_width()-12))
        for label,values in getattr(self,'preview_labels',[]):
            values=values or {key:var.get() for key,var in self.vars.items()}
            key=values['color_scheme']+'/'+values['tab_style']
            if getattr(label,'shot_key',None)!=(key,factor):
                if key not in self._shot_sources:
                    photo=tk.PhotoImage(master=self,data=SETTINGS_SHOTS[key],format='png')
                    detail=tk.PhotoImage(master=self)
                    detail.tk.call(str(detail),'copy',str(photo),'-from',0,0,360,150)
                    self._shot_sources[key]=detail
                photo=self._shot_sources[key]
                label.image=photo if factor==4 else photo.zoom(4).subsample(factor)
                label.configure(image=label.image);label.shot_key=(key,factor)

    def _layout_preview(self):
        for sample,values in self.layout_examples:
            values=values or {key:var.get() for key,var in self.vars.items()}
            sample.update_sample(values)

    def _sample_pixels(self):
        base=self.app._base_font_sizes['TkDefaultFont']
        return abs(base)*(1 if base<0 else self.app._base_tk_scaling)

    def _prepare_combo(self, control):
        popdown=self.tk.call('ttk::combobox::PopdownWindow',str(control))
        self.tk.call(str(popdown)+'.f.l','configure','-font',str(self.font))
        # A wheel gesture over a closed combo scrolls without changing a draft.
        control.bind('<MouseWheel>',self._wheel)
        control.bind('<Button-4>',lambda _e:self._scroll(-3))
        control.bind('<Button-5>',lambda _e:self._scroll(3))

    def _prefix_rows(self):
        self._label(self.page,'Custom folder prefixes',True)
        self._label(self.page,'Choose up to three prefixes. Empty paths disable a slot.')
        self.prefix_rows=[]
        for index,item in enumerate(self.prefix_draft):
            row=ttk.Frame(self.page);row.pack(fill='x',pady=5)
            keys=list(PREFIX_ICONS)
            icon=ttk.Combobox(row,values=[tr(PREFIX_ICONS[k]) for k in keys],state='readonly',font=self.font,style='Prefs.TCombobox',width=12)
            self._prepare_combo(icon)
            icon.current(keys.index(item['icon']));icon.pack(side='left')
            icon_size=max(16,self.font.metrics('linespace'))
            img=prefix_icon(self,item['icon'],icon_size);self.images.append(img)
            picture=ttk.Label(row,image=img);picture.pack(side='left',padx=4)
            path=tk.StringVar(self,value=item['path'])
            entry=ttk.Entry(self.page,textvariable=path,font=self.font);entry.pack(fill='x',pady=(0,5))
            def update(_e=None,i=index,c=icon,v=path,p=picture,size=icon_size):
                self.prefix_draft[i]={'icon':keys[c.current()],'path':v.get()}
                if getattr(p,'icon_key',None)!=keys[c.current()]:
                    p.image=prefix_icon(self,keys[c.current()],size);p.configure(image=p.image)
                    p.icon_key=keys[c.current()]
                self._changed()
            icon.bind('<<ComboboxSelected>>',update)
            path.trace_add('write',lambda *_args,fn=update:fn())
            def browse(v=path):
                selected=filedialog.askdirectory(parent=self)
                if selected:v.set(selected)
            ttk.Button(row,text=tr('Browse…'),command=browse,style='Prefs.TButton').pack(side='right')
            self.prefix_rows.append((icon,path,entry))

    def _changed(self,*_args):
        if not hasattr(self,'apply_button'):return
        dirty=any(var.get()!=self.original[key] for key,var in self.vars.items()) or self.prefix_draft!=self.prefix_original
        self.apply_button.state(['!disabled'] if dirty else ['disabled'])
        self.status_var.set(tr('Unsaved changes') if dirty else tr('No pending changes'))
        for key,_cat,_group,_label,choices,_method in self.specs:
            if choices is not None and key in self.controls:
                self.controls[key].current([value for value,_label in choices].index(self.vars[key].get()))
        if 'font_size' in self.controls:
            self.controls['font_size'].configure(state='disabled' if self.vars['auto_font_size'].get() else 'readonly')
        self._update_shots()
        if self.page_preview is not None:
            self.page_preview.update_sample({k:v.get() for k,v in self.vars.items()},self.prefix_draft)
        if self.category=='appearance' and hasattr(self,'font_example') and self.font_example.winfo_exists():
            scale=self.app._font_scales[self.vars['font_size'].get()]
            self.sample_font.configure(family=self.font.actual('family'),size=-round(self._sample_pixels()*scale))
            title='File text after Apply · {percent}%' if not self.vars['auto_font_size'].get() else 'Auto font · {percent}% reference; follows window width'
            self.sample_title.configure(text=tr(title,percent=round(scale*100)))
            p=color_scheme(self.vars['color_scheme'].get())
            self.font_example.configure(bg=p['surface'],fg=p['text'])
        if self.category=='layout':self._layout_preview()
        if self.category=='columns' and self.date_example is not None:
            stamp=datetime(2026,9,22,17,15).timestamp()
            shown=self.vars['column_modified'].get()
            self.date_example.configure(text=tr('Example')+': '+modified_text(stamp,self.vars['date_order'].get(),self.vars['time_style'].get()) if shown else tr('Date column hidden; format is remembered.'))
            for key in ('date_order','time_style'):self.controls[key].configure(state='readonly' if shown else 'disabled')
            self.controls['size_emphasis'].state(['!disabled'] if self.vars['column_size'].get() else ['disabled'])
        if self.danger_note is not None:
            self.danger_note.configure(text=tr('Delete moves items to Recycle Bin. Shift+Delete is always permanent.') if self.vars['recycle_bin'].get() else tr('Warning: Delete will permanently remove files after Apply.'))
            self.danger_note.configure(foreground=self.app.palette['text'] if self.vars['recycle_bin'].get() else
                                      '#ffb4a9' if self.app.color_scheme_var.get()=='dark' else '#b00020')

    def apply(self,close=False):
        prefixes=[]
        for item in self.prefix_draft:
            value=item['path'].strip().strip('"')
            if value:
                path=Path(os.path.normpath(os.path.expandvars(value))).expanduser()
                if not path.is_absolute():
                    messagebox.showerror(tr('Custom folder prefixes'),tr('Enter an absolute folder path.'),parent=self)
                    self.nav.selection_clear(0,'end');self.nav.selection_set(3);self.show_page('navigation')
                    return
                value=str(path)
            prefixes.append({'icon':item['icon'],'path':value})
        changed=[s for s in self.specs if self.vars[s[0]].get()!=self.original[s[0]]]
        # Visibility is explicitly scoped to the original tab, before layout switches.
        for key,_cat,_group,_label,_choices,_method in changed:
            value=self.vars[key].get()
            if key.startswith('column_'):self.app.column_visible_vars[key[7:]].set(value)
            else:getattr(self.app,key+'_var').set(value)
        methods=[]
        for key,_cat,_group,_label,_choices,method in changed:
            if key in ('show_hidden','show_system','show_extensions'):
                setattr(self.pane,key,self.vars[key].get())
                if 'pane_refresh' not in methods:methods.append('pane_refresh')
            elif method not in methods:methods.append(method)
        # Language replaces menus; apply it last and rebuild this dialog's labels.
        if 'apply_ui_language' in methods:methods.remove('apply_ui_language');methods.append('apply_ui_language')
        try:
            for method in methods:
                if method=='pane_refresh':self.pane.refresh();self.pane.on_change()
                elif method=='apply_ui_language':self.app._apply_ui_language_now()
                else:getattr(self.app,method)()
            if self.app.auto_font_size_var.get() and any(method in methods for method in
                    ('set_auto_font_size','apply_font_size','apply_panel_count')):
                # Establish the actual auto-selected scale before taking the new
                # baseline, instead of showing a stale disabled percentage.
                if self.app._auto_font_job is not None:
                    self.app.after_cancel(self.app._auto_font_job)
                    self.app._auto_font_job=None
                self.app._apply_automatic_font_size(allow_settings=True)
            if prefixes!=self.prefix_original:self.app.set_home_prefixes(prefixes)
            self.app.save_config()
        except Exception as exc:
            messagebox.showerror(tr('PFC Settings'),tr('Some settings may already be applied. Review the settings before retrying.')+'\n\n'+str(exc),parent=self)
            return
        for key in self.vars:self.original[key]=self._read(key);self.vars[key].set(self.original[key])
        self.prefix_original=[dict(item) for item in prefixes];self.prefix_draft=[dict(item) for item in prefixes]
        if close:self.cancel();return
        self.font.configure(**font_snapshot(tkfont.nametofont('TkDefaultFont')))
        self.heading_font.configure(**font_snapshot(self.font,weight='bold'))
        self.small_font.configure(**font_snapshot(self.font))
        for child in self.winfo_children():child.destroy()
        self.title(tr('PFC Settings'));self._build();self.nav.focus_set()

    def cancel(self):
        self.grab_release();self.destroy()
        self.app._schedule_auto_font_size()

    def destroy(self):
        if getattr(self,'_destroying',False):return
        self._destroying=True
        for name in ('_shot_job','_page_top_job'):
            job=getattr(self,name,None)
            if job is not None:
                try:self.after_cancel(job)
                except tk.TclError:pass
                setattr(self,name,None)
        super().destroy()
        release_owned_images(self,'_shot_sources','images')
        for label,_values in getattr(self,'preview_labels',[]):
            release_owned_images(label,'image')
        release_owned_fonts(self,'sample_font')
        self.font=self.heading_font=self.small_font=None  # Borrowed root-owned style fonts.
        # All are draft-owned, never the application's shared preferences.
        release_owned_variables(self,'vars','status_var','prefix_rows')

    def _key_event(self,event):
        if event.keysym in ('Tab','ISO_Left_Tab'):
            previous=event.keysym=='ISO_Left_Tab' or bool(event.state & 1)
            target=event.widget.tk_focusPrev() if previous else event.widget.tk_focusNext()
            if target is not None:target.focus_set()
        return 'break'

    def _scroll(self,units):
        if self.canvas.yview()!=(0.,1.):self.canvas.yview_scroll(units,'units')
        return 'break'

    def _wheel(self,event):
        if isinstance(event.widget,tk.Listbox):return 'break'
        return self._scroll(-1 if event.delta>0 else 1)

    def _reveal_focus(self,event):
        if getattr(self,'_destroying',False):return
        widget=event.widget
        if not str(widget).startswith(str(self.page)+'.'):return
        # Focus can be delivered synchronously while another page child is
        # being destroyed. Never enter a nested Tk idle loop from that event.
        schedule_owned_idle(self,'reveal-focus',self._reveal_current_focus)

    def _reveal_current_focus(self):
        if getattr(self,'_destroying',False):return
        widget=self.focus_get()
        if widget is None or not str(widget).startswith(str(self.page)+'.'):return
        y=widget.winfo_rooty()-self.sheet.winfo_rooty()
        top=self.canvas.canvasy(0);height=self.canvas.winfo_height()
        if y<top:self.canvas.yview_moveto(y/max(1,self.sheet.winfo_height()))
        elif y+widget.winfo_height()>top+height:
            self.canvas.yview_moveto((y+widget.winfo_height()-height)/max(1,self.sheet.winfo_height()))
