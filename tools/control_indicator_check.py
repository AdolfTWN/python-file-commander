"""Same-task cold style A/B, exact legacy icon pixels, and live scale controls."""
import importlib
import itertools
import math
import os
from pathlib import Path
import statistics
import sys
import tempfile
import time
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk
from functools import lru_cache
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
pfc=importlib.import_module('pfc' if 'pfc' in sys.argv else 'pycommander.app')
prefs=sys.modules[pfc.refresh_control_styles.__module__]
icons=sys.modules[pfc.ShellIconProvider.__module__]


@lru_cache(maxsize=48)
def legacy(kind,size,selected,disabled,dark):
    # Frozen 0.19.4 renderer, test-only reference; no runtime dependency.
    factor=4;extent=size*factor;unit=extent/20;pixels=bytearray(extent*extent*4)
    if kind=='check':
        colors=(('#657380','#394550','#a3afba') if dark else ('#aeb8c2','#e2e6ea','#657380')) if disabled else (
            (('#8bc8ff','#8bc8ff','#153449') if dark else ('#176fbc','#176fbc','#ffffff')) if selected else
            (('#a9bbc9','#252d35','#ffffff') if dark else ('#5b6c7b','#ffffff','#153449')))
    else:
        colors=(('#657380','#394550','#a3afba') if dark else ('#aeb8c2','#e2e6ea','#657380')) if disabled else (
            ('#a9bbc9','#252d35','#8bc8ff') if dark else ('#5b6c7b','#ffffff','#176fbc'))
    edge,face,ink=map(icons._hex_rgba,colors)
    def rounded(x,y,lo,hi,r):
        cx=max(lo+r,min(x,hi-r));cy=max(lo+r,min(y,hi-r))
        return (x-cx)**2+(y-cy)**2<=r*r
    for y in range(extent):
        py=(y+.5)/unit
        for x in range(extent):
            px=(x+.5)/unit
            if kind=='check':
                if not rounded(px,py,1,19,2.3):continue
                color=face if rounded(px,py,2.2,17.8,1.2) else edge
                if selected and min(icons._distance_to_segment(px,py,5,10,8.5,13.5),
                    icons._distance_to_segment(px,py,8.5,13.5,15,6.5))<=1.15:color=ink
            else:
                distance=math.hypot(px-10,py-10)
                if distance>9:continue
                color=ink if selected and distance<=4.5 else face if distance<=7.8 else edge
            offset=(y*extent+x)*4;pixels[offset:offset+4]=bytes(color)
    return icons._rgba_png_downsample(pixels,size,factor)


for size in (18,36,60,96):
    for kind,render in (('check',prefs.settings_check_icon_png),('radio',prefs.settings_radio_icon_png)):
        for flags in itertools.product((False,True),repeat=3):
            assert render(size,*flags)==legacy(kind,size,*flags),(size,kind,flags)

for font_pixels in (60,96):
    timings={}
    for mode in ('legacy','candidate'):
        samples=[]
        for _ in range(3):
            root=tk.Tk();root.withdraw()
            font=tkfont.nametofont('TkDefaultFont',root=root);font.configure(size=-font_pixels)
            indicator_size=max(18,font.metrics('linespace'))
            for kind,render in (('check',prefs.settings_check_icon_png),('radio',prefs.settings_radio_icon_png)):
                for selected,disabled in itertools.product((False,True),repeat=2):
                    assert render(indicator_size,selected,disabled,False)==legacy(kind,indicator_size,selected,disabled,False)
            prefs.settings_check_icon_png.cache_clear();prefs.settings_radio_icon_png.cache_clear()
            prefs._choice_coverage.cache_clear();legacy.cache_clear()
            try:
                with patch.object(prefs,'settings_check_icon_png',
                    (lambda *args:legacy('check',*args)) if mode=='legacy' else prefs.settings_check_icon_png), \
                    patch.object(prefs,'settings_radio_icon_png',
                    (lambda *args:legacy('radio',*args)) if mode=='legacy' else prefs.settings_radio_icon_png):
                    start=time.perf_counter();prefs.refresh_control_styles(root);root.update_idletasks()
                    samples.append(time.perf_counter()-start)
            finally:root.destroy()
        timings[mode]=statistics.median(samples)
    assert timings['candidate']<timings['legacy']*.6,timings
    print('Cold full refresh_control_styles incl Tk images/layout; font pixels',font_pixels,
          'median of 3',timings,flush=True)


with tempfile.TemporaryDirectory(prefix='pfc-indicator-ui-') as raw:
    prefs.settings_check_icon_png.cache_clear();prefs.settings_radio_icon_png.cache_clear();prefs._choice_coverage.cache_clear()
    pfc.Commander._find_ini_path=staticmethod(lambda:Path(raw)/'pfc.ini')
    pfc.Commander._sync_auto_start=lambda *a,**k:True
    pfc.Commander._start_windows_tray=lambda *a:None
    app=pfc.Commander();errors=[];app.report_callback_exception=lambda *e:errors.append(str(e))
    try:
        app.auto_font_size_var.set(False)
        for scale in (1.5,2.,3.,1.25):
            key=next(k for k,v in app._font_scales.items() if v==scale)
            app.font_size_var.set(key);app.apply_font_size(save=False);app.update()
        app.show_settings('appearance');dialog=app.settings_window;app.update()
        if os.name=='nt':
            from folder_native_test_support import capture_window
            capture_window(dialog,Path(__file__).parent/'evidence-control-indicators.bmp')
        assert not errors,errors
        print('PASS: byte-identical light/dark enabled/disabled check/radio icons; real startup, scale 125-300% and Settings',flush=True)
    finally:app.close_app()
