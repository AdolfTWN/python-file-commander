from __future__ import annotations

import base64
import binascii
import colorsys
import ctypes
import os
import struct
import zlib
import threading
import queue
from .flowlayout import schedule_owned_after
from collections import OrderedDict
from functools import lru_cache
from pathlib import Path
from tkinter import PhotoImage

from .latency import latency_call


VCS_BADGE_SPECS = {
    "clean": ("#218838", "check", "#ffffff"),
    "modified": ("#e02f2f", "alert", "#ffffff"),
    "added": ("#1266b3", "plus", "#ffffff"),
    "untracked": ("#582a9b", "question", "#ffffff"),
    "deleted": ("#a80f20", "minus", "#ffffff"),
    "conflict": ("#f2b705", "cross", "#171717"),
}

FILE_ATTRIBUTE_NORMAL = 0x80
SHGFI_ICON = 0x100
SHGFI_SMALLICON = 0x1
SHGFI_USEFILEATTRIBUTES = 0x10
HGDI_ERROR = ctypes.c_void_p(-1).value


class _SHFILEINFO(ctypes.Structure):
    _fields_ = [("hIcon", ctypes.c_void_p), ("iIcon", ctypes.c_int),
                ("dwAttributes", ctypes.c_uint32), ("szDisplayName", ctypes.c_wchar * 260),
                ("szTypeName", ctypes.c_wchar * 80)]


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_long),
                ("biHeight", ctypes.c_long), ("biPlanes", ctypes.c_ushort),
                ("biBitCount", ctypes.c_ushort), ("biCompression", ctypes.c_uint32),
                ("biSizeImage", ctypes.c_uint32), ("biXPelsPerMeter", ctypes.c_long),
                ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", ctypes.c_uint32),
                ("biClrImportant", ctypes.c_uint32)]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", _BITMAPINFOHEADER), ("bmiColors", ctypes.c_uint32 * 3)]


def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", binascii.crc32(kind + data) & 0xFFFFFFFF)


def _png_from_bgra(raw: bytes, size: int) -> bytes:
    rgba = bytearray()
    has_alpha = any(raw[index + 3] for index in range(0, len(raw), 4))
    for row in range(size):
        rgba.append(0)
        for column in range(size):
            index = (row * size + column) * 4
            blue, green, red, alpha = raw[index:index + 4]
            if not has_alpha:
                alpha = 255 if red or green or blue else 0
            rgba.extend((red, green, blue, alpha))
    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", header) + _chunk(b"IDAT", zlib.compress(bytes(rgba), 9)) + _chunk(b"IEND", b"")


def _shell_icon_request(path: Path, is_dir: bool) -> tuple[str, int, int]:
    """Build a Shell icon request without parsing untrusted executable resources."""
    flags = SHGFI_ICON | SHGFI_SMALLICON
    if not is_dir and path.suffix.casefold() in {'.exe','.doc','.docx','.docm','.xls','.xlsx','.xlsm','.ppt','.pptx','.pptm','.pdf'}:
        # Registered type icons do not ask a cloud/document handler to inspect
        # an online-only Office/PDF file merely to draw its row.
        return path.suffix.casefold(), FILE_ATTRIBUTE_NORMAL, flags | SHGFI_USEFILEATTRIBUTES
    return str(path), 0, flags


def _inside_polygon(x: float, y: float, points) -> bool:
    inside = False
    previous = points[-1]
    for current in points:
        x1, y1 = previous; x2, y2 = current
        if (y1 > y) != (y2 > y):
            crossing = (x2 - x1) * (y - y1) / (y2 - y1) + x1
            if x < crossing:
                inside = not inside
        previous = current
    return inside


def _paint_polygon(pixels: bytearray, canvas_size: int, points, color) -> None:
    left = max(0, int(min(x for x, _y in points)))
    right = min(canvas_size - 1, int(max(x for x, _y in points)) + 1)
    top = max(0, int(min(y for _x, y in points)))
    bottom = min(canvas_size - 1, int(max(y for _x, y in points)) + 1)
    for row in range(top, bottom + 1):
        for column in range(left, right + 1):
            if _inside_polygon(column + 0.5, row + 0.5, points):
                index = (row * canvas_size + column) * 4
                pixels[index:index + 4] = bytes(color)


def pfc_icon_png(size: int = 32) -> bytes:
    """Render a red/black interlocking-arrow mark with a light taskbar outline."""
    if size < 8:
        raise ValueError("PFC icon size must be at least 8 pixels")
    supersample = 4
    canvas_size = size * supersample
    factor = canvas_size / 64
    shape = bytearray(canvas_size * canvas_size * 4)
    red, black = (238, 28, 45, 255), (25, 24, 27, 255)
    left_half = ((19, 3), (32, 16), (32, 30), (19, 18))
    right_half = ((45, 3), (32, 16), (32, 30), (45, 18))

    def rotate(points):
        return tuple((64 - y, x) for x, y in points)

    left, right = left_half, right_half
    for index in range(4):
        left_color, right_color = ((black, red) if index % 2 == 0 else
                                   (red, black))
        _paint_polygon(shape, canvas_size,
                       tuple((x * factor, y * factor) for x, y in left),
                       left_color)
        _paint_polygon(shape, canvas_size,
                       tuple((x * factor, y * factor) for x, y in right),
                       right_color)
        left, right = rotate(left), rotate(right)

    # The open center keeps the four inward arrows visually separate.
    center = ((32, 25), (39, 32), (32, 39), (25, 32))
    _paint_polygon(shape, canvas_size,
                   tuple((x * factor, y * factor) for x, y in center),
                   (0, 0, 0, 0))

    # A narrow white silhouette keeps the black vanes visible on dark Aero/taskbars.
    pixels = bytearray(canvas_size * canvas_size * 4)
    radius = max(2, round(1.35 * factor))
    for row in range(canvas_size):
        for column in range(canvas_size):
            index = (row * canvas_size + column) * 4
            if shape[index + 3]:
                continue
            found = False
            for offset_y in range(-radius, radius + 1):
                check_y = row + offset_y
                if not 0 <= check_y < canvas_size:
                    continue
                for offset_x in range(-radius, radius + 1):
                    if offset_x * offset_x + offset_y * offset_y > radius * radius:
                        continue
                    check_x = column + offset_x
                    if not 0 <= check_x < canvas_size:
                        continue
                    check = (check_y * canvas_size + check_x) * 4
                    if shape[check + 3]:
                        found = True; break
                if found:
                    break
            if found:
                pixels[index:index + 4] = bytes((255, 255, 255, 255))
    for index in range(0, len(shape), 4):
        if shape[index + 3]:
            pixels[index:index + 4] = shape[index:index + 4]

    rgba = bytearray()
    for row in range(size):
        rgba.append(0)
        for column in range(size):
            samples = []
            for sub_y in range(supersample):
                for sub_x in range(supersample):
                    index = (((row * supersample + sub_y) * canvas_size +
                              column * supersample + sub_x) * 4)
                    samples.append(pixels[index:index + 4])
            alpha_sum = sum(sample[3] for sample in samples)
            alpha = round(alpha_sum / len(samples))
            if alpha_sum:
                red = round(sum(sample[0] * sample[3] for sample in samples) / alpha_sum)
                green = round(sum(sample[1] * sample[3] for sample in samples) / alpha_sum)
                blue = round(sum(sample[2] * sample[3] for sample in samples) / alpha_sum)
            else:
                red = green = blue = 0
            rgba.extend((red, green, blue, alpha))
    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", header) +
            _chunk(b"IDAT", zlib.compress(bytes(rgba), 9)) + _chunk(b"IEND", b""))


def create_pfc_icon(size: int = 32) -> PhotoImage:
    encoded = base64.b64encode(pfc_icon_png(size)).decode("ascii")
    return PhotoImage(data=encoded, format="png")


def pfc_icon_ico(size: int = 32) -> bytes:
    """Wrap the PNG app badge in a Windows ICO container for Shell_NotifyIcon."""
    png = pfc_icon_png(size)
    width = 0 if size >= 256 else size
    entry = struct.pack("<BBBBHHII", width, width, 0, 0, 1, 32, len(png), 22)
    return struct.pack("<HHH", 0, 1, 1) + entry + png


def _rgba_png_downsample(pixels: bytearray, output_size: int, supersample: int) -> bytes:
    canvas_size = output_size * supersample
    rgba = bytearray()
    for row in range(output_size):
        rgba.append(0)
        for column in range(output_size):
            samples = []
            for sub_y in range(supersample):
                for sub_x in range(supersample):
                    index = (((row * supersample + sub_y) * canvas_size +
                              column * supersample + sub_x) * 4)
                    samples.append(pixels[index:index + 4])
            alpha_sum = sum(sample[3] for sample in samples)
            alpha = round(alpha_sum / len(samples))
            if alpha_sum:
                colors = [round(sum(sample[channel] * sample[3] for sample in samples) / alpha_sum)
                          for channel in range(3)]
            else:
                colors = [0, 0, 0]
            rgba.extend((*colors, alpha))
    header = struct.pack(">IIBBBBB", output_size, output_size, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", header) +
            _chunk(b"IDAT", zlib.compress(bytes(rgba), 9)) + _chunk(b"IEND", b""))


def _hex_rgba(value: str) -> tuple[int, int, int, int]:
    value = value.lstrip("#")
    return tuple(int(value[index:index + 2], 16) for index in (0, 2, 4)) + (255,)


def _distance_to_segment(px, py, x1, y1, x2, y2) -> float:
    dx, dy = x2 - x1, y2 - y1
    if dx == dy == 0:
        return ((px - x1) ** 2 + (py - y1) ** 2) ** .5
    position = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) /
                                (dx * dx + dy * dy)))
    nearest_x, nearest_y = x1 + position * dx, y1 + position * dy
    return ((px - nearest_x) ** 2 + (py - nearest_y) ** 2) ** .5


@lru_cache(maxsize=128)
def vcs_badge_png(size: int, status: str) -> bytes:
    """Render one anti-aliased Git/SVN badge with a solid status-color face."""
    if size < 8 or status not in VCS_BADGE_SPECS:
        raise ValueError("Unsupported VCS badge")
    fill, glyph, ink = VCS_BADGE_SPECS[status]
    supersample, canvas_size = 6, size * 6
    pixels = bytearray(canvas_size * canvas_size * 4)
    center = (canvas_size - 1) / 2
    outer = canvas_size / 2 - .5
    dark_edge = _hex_rgba("#17212b")
    fill_rgba, ink_rgba = _hex_rgba(fill), _hex_rgba(ink)
    dark_width = max(5, round(canvas_size * .105))
    for y in range(canvas_size):
        for x in range(canvas_size):
            distance = ((x - center) ** 2 + (y - center) ** 2) ** .5
            color = (dark_edge if distance <= outer else None)
            if distance <= outer - dark_width:
                color = fill_rgba
            if color:
                index = (y * canvas_size + x) * 4
                pixels[index:index + 4] = bytes(color)

    def point(x, y):
        return x * (canvas_size - 1), y * (canvas_size - 1)

    segments, dots = [], []
    if glyph == "check":
        segments = [((*point(.24, .52), *point(.42, .68))),
                    ((*point(.42, .68), *point(.76, .31)))]
    elif glyph == "alert":
        segments = [((*point(.50, .23), *point(.50, .51)))]
        dots = [point(.50, .72)]
    elif glyph == "plus":
        segments = [((*point(.50, .28), *point(.50, .72))),
                    ((*point(.28, .50), *point(.72, .50)))]
    elif glyph == "minus":
        segments = [((*point(.28, .50), *point(.72, .50)))]
    elif glyph == "cross":
        segments = [((*point(.29, .29), *point(.71, .71))),
                    ((*point(.71, .29), *point(.29, .71)))]
    elif glyph == "question":
        segments = [((*point(.32, .34), *point(.40, .28))),
                    ((*point(.40, .28), *point(.59, .28))),
                    ((*point(.59, .28), *point(.67, .36))),
                    ((*point(.67, .36), *point(.63, .44))),
                    ((*point(.63, .44), *point(.51, .51))),
                    ((*point(.51, .51), *point(.50, .56)))]
        dots = [point(.50, .72)]
    line_radius = max(3, round(canvas_size * .055))
    dot_radius = max(3, round(canvas_size * .055))
    for y in range(canvas_size):
        for x in range(canvas_size):
            sample_x, sample_y = x + .5, y + .5
            painted = any(_distance_to_segment(sample_x, sample_y, *segment) <= line_radius
                          for segment in segments)
            painted = painted or any(((sample_x - dot_x) ** 2 + (sample_y - dot_y) ** 2) ** .5
                                     <= dot_radius for dot_x, dot_y in dots)
            if painted:
                index = (y * canvas_size + x) * 4
                pixels[index:index + 4] = bytes(ink_rgba)
    return _rgba_png_downsample(pixels, size, supersample)


CLOUD_BADGE_COLORS = {
    'online': ('#b9a7ff', '#151b23'),
    'available': ('#00d9ff', '#151b23'),
    'pinned': ('#00d9ff', '#151b23'),
    'syncing': ('#ff8c00', '#151b23'),
    'error': ('#ff3030', '#151b23'),
    'paused': ('#ffe000', '#151b23'),
    'warning': ('#ff55cc', '#151b23'),
}


def cloud_badge_needs_lightening(status: str, samples: list[tuple[int, int, int]]) -> bool:
    """Use opaque, already-loaded icon pixels; never inspect files or row colors."""
    if not samples or status not in CLOUD_BADGE_COLORS:
        return False
    face = CLOUD_BADGE_COLORS[status][0]
    hue, light, _ = colorsys.rgb_to_hls(*(int(face[i:i+2],16)/255 for i in (1,3,5)))
    if light >= .74:
        return False  # Already pale: don't wash the state color into white.
    matches = 0
    for rgb in samples:
        other_hue, other_light, saturation = colorsys.rgb_to_hls(*(c/255 for c in rgb))
        distance = abs(hue-other_hue)
        matches += min(distance,1-distance)<.07 and abs(light-other_light)<.23 and saturation>.25
    return matches > len(samples)/2


@lru_cache(maxsize=128)
def cloud_badge_png(size: int, status: str, lighter: bool = False) -> bytes:
    """Attached NE pennant with a bright diagonal bevel and lower shadow."""
    if status not in CLOUD_BADGE_COLORS or size < 8:
        raise ValueError('Unsupported cloud badge')
    factor = 6
    side = size * factor
    pixels = bytearray(side * side * 4)
    face = CLOUD_BADGE_COLORS[status][0]
    if lighter:
        hue, light, saturation = colorsys.rgb_to_hls(*(int(face[i:i+2],16)/255 for i in (1,3,5)))
        rgb = colorsys.hls_to_rgb(hue,max(light,min(.74,light+.16)),saturation)
        face = '#'+''.join(f'{round(c*255):02x}' for c in rgb)
    # Offset diagonal edges form a real white separator plus a dark lower lip.
    # All layers stay inside the badge, never in the filename/text-gap region.
    for points,color in (
        (((0,.02),(1,.02),(1,1)), '#151b23'),
        (((.03,0),(.96,0),(.96,.86)), '#ffffff'),
        (((.26,.06),(.91,.06),(.91,.66)), face),
    ):
        _paint_polygon(pixels,side,[(x*side,y*side) for x,y in points],_hex_rgba(color))
    return _rgba_png_downsample(pixels, size, factor)


def cloud_badge_geometry(size: int) -> tuple[int, int]:
    """Badge size and attached x origin; leave the left VCS half unobscured."""
    diameter=min(size//2,max(8,round(size*.42)))
    return diameter,size-diameter


@lru_cache(maxsize=48)
def folder_nav_icon_png(kind: str, size: int) -> bytes:
    """Small, antialiased navigation glyphs; no Shell calls or disk access."""
    scale, extent = size*4/24, size*4
    pixels = bytearray(extent*extent*4)
    def polygon(points, color):
        _paint_polygon(pixels, extent, [(x*scale, y*scale) for x,y in points], _hex_rgba(color))
    def box(x1,y1,x2,y2,color):
        polygon(((x1,y1),(x2,y1),(x2,y2),(x1,y2)),color)
    if kind == 'pc':
        box(2,3,22,17,'#6d8294'); box(3,4,21,16,'#c5dbe9')
        box(4,5,20,14,'#6fa3c4'); box(5,6,19,8,'#a3cce4')
        box(10,17,14,20,'#8497a3'); box(6,20,18,21,'#657b8a')
    elif kind == 'drive':
        polygon(((4,7),(20,7),(22,15),(22,20),(2,20),(2,15)), '#768894')
        polygon(((5,8),(19,8),(21,15),(3,15)), '#dce5eb')
        box(3,16,21,19,'#b6c4ce'); box(5,17,13,18,'#7d919f')
        box(18,17,20,18,'#178267')
    elif kind == 'file':
        polygon(((5,2),(15,2),(21,8),(21,22),(5,22)), '#718391')
        polygon(((6,3),(14,3),(20,9),(20,21),(6,21)), '#f7fafc')
        polygon(((14,3),(14,9),(20,9)), '#bacbd6')
        for y in (12,15,18):box(8,y,18,y+1,'#9aabb6')
    else:
        polygon(((2,5),(9,5),(11,7),(21,7),(22,9),(22,20),(2,20)), '#bc8c26')
        polygon(((3,6),(9,6),(11,8),(21,8),(21,19),(3,19)), '#f2cd69')
        polygon(((2,10),(22,10),(21,20),(3,20)), '#d8a43c')
        polygon(((3,11),(21,11),(20,19),(4,19)), '#f6d577')
        box(4,11,20,12,'#ffe9a2')
    return _rgba_png_downsample(pixels, size, 4)


_shell_tasks = queue.Queue(maxsize=512)
_shell_started = False


def _shell_worker():
    # Only paths and bytes cross threads, never providers, widgets or Tcl images.
    while True:
        output, token, path, is_dir, size = _shell_tasks.get()
        try:
            # SHGetFileInfo needs COM on its own thread. Do not leave an STA
            # waiting indefinitely on a Python queue without pumping messages.
            ole = ctypes.windll.ole32 if hasattr(ctypes, "windll") else None
            initialized = ole is not None and ole.CoInitializeEx(None, 2) >= 0
            try:
                data = ShellIconProvider._load_png(path, is_dir, size)
            finally:
                if initialized:
                    ole.CoUninitialize()
        except Exception:
            data = None
        output.put((token, data))
        _shell_tasks.task_done()
        del output


class ShellIconProvider:
    """Bounded native icon cache. Widgets must retain images while displaying them."""

    def __init__(self, size: int = 16, text_gap: int | None = None,
                 *, cache_limit: int = 512, latency=None, owner=None) -> None:
        self.size = size
        self.text_gap = max(4, round(size * 0.3)) if text_gap is None else text_gap
        self.cache_limit = max(1, cache_limit)
        self._ui_latency = latency
        import weakref
        self._icon_owner = weakref.ref(owner) if owner is not None else None
        # A zoom can replace the provider before its first callback fires.
        # Coalesce only this provider's queue, not every size on the same pane.
        self._poll_key = object()
        self._incoming = queue.SimpleQueue()
        self._pending = {}
        self.cache: OrderedDict[tuple, PhotoImage] = OrderedDict()
        self.blank = PhotoImage(width=size + self.text_gap, height=size)

    def get(self, path: Path, is_dir: bool, overlay: str | None = None, cloud: str | None = None) -> PhotoImage:
        if os.name != "nt":
            return self.blank
        suffix = path.suffix.casefold()
        # Shell folders may carry a Known Folder or desktop.ini icon. Sharing
        # one '<folder>' entry makes the first folder (often Downloads) poison
        # every later directory, including after a zoom recreates this cache.
        # Normalize lexically only: never resolve cloud files, links or shares.
        if is_dir or suffix in {".lnk", ".ico"}:
            base_key = ('folder' if is_dir else 'path', os.path.abspath(path))
        else:
            base_key = ('type', suffix)
        key = (base_key, overlay or '', cloud or '')
        if key not in self.cache:
            asynchronous = self._icon_owner is not None
            icon = None if asynchronous else latency_call(self._ui_latency, 'Load Windows Shell icon', self._load,
                                path, is_dir, item=path, is_dir=is_dir)
            if icon is None:
                # A transient Shell lookup failure must not hide known status
                # badges or poison the cache with an invisible image.
                # Share only immutable pixels. The Shell worker updates each
                # path's Tk image independently when its own icon arrives.
                png = latency_call(self._ui_latency, 'Prepare placeholder icon',
                                   folder_nav_icon_png, 'folder' if is_dir else 'file',
                                   self.size, item=path, is_dir=is_dir)
                icon=PhotoImage(data=base64.b64encode(png).decode('ascii'),format='png')
            if icon is not None and overlay:
                icon = self._with_overlay(icon, overlay)
            icon = self._with_text_gap(icon) if icon is not None else self.blank
            if cloud and icon is not self.blank:
                self._cloud_overlay(icon,cloud)
            self.cache[key] = icon
            if asynchronous and len(self._pending)<_shell_tasks.maxsize:
                self._request_icon(path, is_dir, key, icon)
        self.cache.move_to_end(key)
        while len(self.cache) > self.cache_limit:
            self.cache.popitem(last=False)
        return self.cache[key]

    def _request_icon(self, path, is_dir, key, placeholder):
        global _shell_started
        if not _shell_started:
            for _ in range(2):
                threading.Thread(target=_shell_worker,daemon=True,name="PFC-Shell-Icon").start()
            _shell_started=True
        token = object()
        try:_shell_tasks.put_nowait((self._incoming,token,path,is_dir,self.size))
        except queue.Full:return
        if not self._pending:
            schedule_owned_after(self._icon_owner(), self._poll_key, 30, self._finish_icons)
        self._pending[token]=(key,placeholder)

    def _finish_icons(self):
        for _ in range(20):
            try:token,data=self._incoming.get_nowait()
            except queue.Empty:break
            key,placeholder=self._pending.pop(token)
            if not data:continue
            icon=PhotoImage(data=data,format="png")
            if key[1]:icon=self._with_overlay(icon,key[1])
            icon = self._with_text_gap(icon)
            if key[2]:self._cloud_overlay(icon,key[2])
            # Pin the result to this image, never to a potentially reused row.
            placeholder.tk.call(str(placeholder),'copy',str(icon),'-compositingrule','set')
        if self._pending:
            schedule_owned_after(self._icon_owner(), self._poll_key, 30, self._finish_icons)

    def _cloud_overlay(self,icon,cloud):
        diameter,x = cloud_badge_geometry(self.size)
        samples = []
        for px,py in ((x+diameter//2,diameter//2),(self.size-2,max(1,diameter//3)),
                      (x+diameter//3,max(1,diameter//3))):
            if not icon.transparency_get(px,py):
                samples.append(icon.get(px,py))
        lighter = cloud_badge_needs_lightening(cloud,samples)
        badge = PhotoImage(data=base64.b64encode(cloud_badge_png(diameter, cloud,lighter)).decode('ascii'), format='png')
        icon.tk.call(str(icon), 'copy', str(badge), '-to', x, 0, '-compositingrule', 'overlay')

    def _with_overlay(self, icon: PhotoImage, overlay: str, compact=False) -> PhotoImage:
        result = PhotoImage(width=self.size, height=self.size)
        result.tk.call(str(result), "copy", str(icon), "-to", 0, 0)
        if overlay in VCS_BADGE_SPECS:
            # Keep Git/SVN's established size when OneDrive is also present.
            diameter = min(self.size, max(12, round(self.size * .70)))
            encoded = base64.b64encode(vcs_badge_png(diameter, overlay)).decode("ascii")
            badge = PhotoImage(data=encoded, format="png")
            result.tk.call(str(result), "copy", str(badge),
                           "-to", 0, 0,
                           "-compositingrule", "overlay")
        return result

    def _with_text_gap(self, icon: PhotoImage) -> PhotoImage:
        padded = PhotoImage(width=self.size + self.text_gap, height=self.size)
        padded.tk.call(str(padded), "copy", str(icon), "-to", 0, 0)
        return padded

    def _load(self, path: Path, is_dir: bool) -> PhotoImage | None:
        data = self._load_png(path,is_dir,self.size)
        return PhotoImage(data=data,format="png") if data else None

    @staticmethod
    def _load_png(path, is_dir, size):
        shell32, user32, gdi32 = ctypes.windll.shell32, ctypes.windll.user32, ctypes.windll.gdi32
        shell32.SHGetFileInfoW.restype = ctypes.c_size_t
        shell32.SHGetFileInfoW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.POINTER(_SHFILEINFO), ctypes.c_uint, ctypes.c_uint]
        user32.GetDC.restype = ctypes.c_void_p
        user32.GetDC.argtypes = [ctypes.c_void_p]
        user32.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        user32.DestroyIcon.argtypes = [ctypes.c_void_p]
        user32.DrawIconEx.restype = ctypes.c_int
        user32.DrawIconEx.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_void_p,
                                      ctypes.c_int, ctypes.c_int, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint]
        gdi32.CreateCompatibleDC.restype = ctypes.c_void_p
        gdi32.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
        gdi32.CreateDIBSection.restype = ctypes.c_void_p
        gdi32.CreateDIBSection.argtypes = [ctypes.c_void_p, ctypes.POINTER(_BITMAPINFO), ctypes.c_uint,
                                           ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p, ctypes.c_uint]
        gdi32.SelectObject.restype = ctypes.c_void_p
        gdi32.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
        gdi32.DeleteDC.argtypes = [ctypes.c_void_p]
        info = _SHFILEINFO()
        # The small Shell handle reliably contains alpha on all supported Windows
        # versions. DrawIconEx scales it to the selected UI profile; some large
        # handles render fully transparent when converted through a 32-bit DIB.
        lookup, attributes, flags = _shell_icon_request(path, is_dir)
        if not shell32.SHGetFileInfoW(
                lookup, attributes, ctypes.byref(info), ctypes.sizeof(info), flags):
            return None
        if not info.hIcon:
            return None
        screen = memory = bitmap = old = None
        raw = None
        try:
            screen = user32.GetDC(None)
            if not screen:
                return None
            memory = gdi32.CreateCompatibleDC(screen)
            if not memory:
                return None
            bitmap_info = _BITMAPINFO()
            bitmap_info.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
            bitmap_info.bmiHeader.biWidth = size
            bitmap_info.bmiHeader.biHeight = -size
            bitmap_info.bmiHeader.biPlanes = 1
            bitmap_info.bmiHeader.biBitCount = 32
            bitmap_info.bmiHeader.biCompression = 0
            bits = ctypes.c_void_p()
            bitmap = gdi32.CreateDIBSection(
                memory, ctypes.byref(bitmap_info), 0, ctypes.byref(bits), None, 0)
            if not bitmap or not bits.value:
                return None
            old = gdi32.SelectObject(memory, bitmap)
            if not old or old == HGDI_ERROR:
                old = None
                return None
            ctypes.memset(bits.value, 0, size * size * 4)
            if not user32.DrawIconEx(
                    memory, 0, 0, info.hIcon, size, size, 0, None, 0x3):
                return None
            raw = ctypes.string_at(bits.value, size * size * 4)
        finally:
            if old and memory:
                gdi32.SelectObject(memory, old)
            if bitmap:
                gdi32.DeleteObject(bitmap)
            if memory:
                gdi32.DeleteDC(memory)
            if screen:
                user32.ReleaseDC(None, screen)
            user32.DestroyIcon(info.hIcon)
        if raw is None:
            return None
        try:
            encoded = base64.b64encode(_png_from_bgra(raw, size)).decode("ascii")
            return encoded
        except Exception:
            return None
