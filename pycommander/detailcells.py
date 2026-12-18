"""Font-scaled rich size units over native Treeview cells; no polling or I/O."""
import tkinter as tk
import tkinter.font as tkfont
from datetime import date as calendar_date
from tkinter import ttk

from .marquee import forward_tree_event
from .columnsettings import font_snapshot
from .dialogs import release_owned_fonts


def compact_date_label(value, room, measure, year):
    """Preserve date order; never present a clipped year as a timestamp."""
    parts = value.split('/')
    options = [value]
    if len(parts) == 3:
        options.append('/'.join(part[2:] if len(part) == 4 else part for part in parts))
        if year in parts:
            options.append('/'.join(part for part in parts if part != year))
    options.append('…')
    return next((text for text in options if measure(text) <= room), '')


class SizeUnitCells:
    def __init__(self, pane, shorten=None):
        self.shorten = shorten
        self.pane, self.tree = pane, pane.tree
        self.pending = None
        self.closed = False
        self.cells = []
        self.font = tkfont.nametofont("TkDefaultFont")
        self.bold = tkfont.Font(self.tree, **font_snapshot(self.font))
        self.bold.configure(weight="bold")
        for event in ("<<TreeviewSelect>>", "<FocusIn>", "<FocusOut>",
                      "<Configure>", "<Map>", "<ButtonRelease-1>",
                      "<<TreeviewOpen>>", "<<TreeviewClose>>"):
            self.tree.bind(event, self.request, add="+")
        self.tree.bind("<Unmap>", self.hide, add="+")
        self.tree.bind("<Destroy>", self.destroy, add="+")

    def hide(self, _event=None):
        if self.pending is not None:
            self.tree.after_cancel(self.pending)
            self.pending = None
        for cell in self.cells:
            try:
                cell.place_forget()
            except tk.TclError:
                pass  # Child canvases may already be destroyed with their tree.

    def request(self, _event=None):
        if self.closed or self.pending is not None:
            return
        self.pending = self.tree.after_idle(self.draw)

    def sync_font(self):
        self.bold.configure(**font_snapshot(self.font))
        self.bold.configure(weight="bold")

    def measure(self, text):
        number, _, unit = str(text).rpartition(" ")
        if unit in ("GB", "TB"):
            return self.font.measure(number + " ") + self.bold.measure(unit)
        return self.font.measure(str(text))

    def _cell(self, index):
        if index == len(self.cells):
            cell = tk.Canvas(self.tree, highlightthickness=0, borderwidth=0,
                             takefocus=0, cursor="arrow")
            cell.create_text(0, 0, anchor="e", tags="unit")
            cell.create_text(0, 0, anchor="e", tags="number")
            for sequence in ("<ButtonPress-1>", "<ButtonRelease-1>",
                             "<ButtonPress-2>", "<ButtonRelease-2>",
                             "<ButtonPress-3>", "<ButtonRelease-3>",
                             "<Motion>", "<MouseWheel>", "<ButtonPress-4>",
                             "<ButtonPress-5>"):
                cell.bind(sequence, lambda e, s=sequence: forward_tree_event(self.tree, e, s))
            self.cells.append(cell)
        return self.cells[index]

    def draw(self):
        self.pending = None
        if self.closed:
            return
        emphasis = ('size' in self.tree.cget('displaycolumns')
                    and self.pane.winfo_toplevel().size_emphasis_var.get())
        compact = (self.shorten and self.pane.mode == 'files' and self.pane.view_mode == 'list'
                   and self.tree.column('#0','width') < self.font.measure('M'*16))
        if not self.tree.winfo_ismapped() or not (emphasis or compact):
            self.hide()
            return
        font = self.font
        self.sync_font()
        style = ttk.Style(self.tree)
        name = self.tree.cget("style") or "Treeview"
        selected = set(self.tree.selection())
        focused = self.tree.focus_get() is self.tree
        height, width = self.tree.winfo_height(), self.tree.winfo_width()
        # Walk screen rows, not all directory entries (including expanded trees).
        y, used, seen = 1, 0, set()
        year = str(calendar_date.today().year)
        while y < height:
            iid = self.tree.identify_row(y)
            if not iid or iid in seen:
                y += 1
                continue
            seen.add(iid)
            # Fit only visible labels. Keep original tree text for copying,
            # searching, keyboard navigation and the selected-name marquee.
            if compact and iid != self.pane.name_marquee.item:
                label = self.tree.item(iid,'text')
                bounds = self.pane.name_marquee.text_bounds(iid, partial=True)
                if bounds and self.font.measure(label)>bounds[2]:
                    x,top,w,h=bounds
                    ext = self.tree.set(iid,'ext') if 'ext' in self.tree.cget('displaycolumns') else ''
                    if ext and label.casefold().endswith('.'+ext.casefold()):
                        label = label[:-(len(ext)+1)]
                    states = (("selected",) if iid in selected else ()) + (("focus",) if focused else ())
                    cell=self._cell(used);used+=1
                    cell.configure(background=style.lookup(name,'background',states) or 'white')
                    cell.itemconfigure('unit',text='')
                    cell.coords('number',1,h/2)
                    cell.itemconfigure('number',anchor='w',text=self.shorten(label,w-4,self.font.measure),
                                       font=self.font,fill=style.lookup(name,'foreground',states) or 'black')
                    # Cover the native label right up to the extension boundary.
                    cell.place(x=x,y=top,width=w+2,height=h)
                    cell.tk.call('raise',cell._w)
            box = self.tree.bbox(iid, "size" if emphasis else "#0")
            if not box:
                y += 1
                continue
            x, top, cell_width, row_height = box
            y = top + row_height
            if compact and 'modified' in self.tree.cget('displaycolumns'):
                date_box = self.tree.bbox(iid,'modified')
                if date_box and 0 <= date_box[0] < width < date_box[0]+date_box[2]:
                    # Show a whole date when time overflows. Horizontal
                    # scrolling still reveals the unmodified timestamp.
                    date = self.tree.set(iid,'modified').partition(' ')[0]
                    w = width-date_box[0]-14
                    if date and w+12>0:
                        date=compact_date_label(date,w,self.font.measure,year)
                        states = (("selected",) if iid in selected else ()) + (("focus",) if focused else ())
                        cell=self._cell(used);used+=1
                        cell.configure(background=style.lookup(name,'background',states) or 'white')
                        cell.itemconfigure('unit',text='')
                        cell.coords('number',7,(row_height-2)/2)
                        cell.itemconfigure('number',anchor='w',text=date,font=self.font,
                                           fill=style.lookup(name,'foreground',states) or 'black')
                        cell.place(x=date_box[0]+1,y=top+1,width=w+12,height=row_height-2)
                        cell.tk.call('raise',cell._w)
            if not emphasis:continue
            text = self.tree.set(iid, "size")
            number, _, unit = text.rpartition(" ")
            if unit not in ("GB", "TB") or x < 0 or x+cell_width > width or top < 0:
                continue
            states = (("selected",) if iid in selected else ()) + (("focus",) if focused else ())
            bg = style.lookup(name, "background", states) or "white"
            fg = style.lookup(name, "foreground", states) or "black"
            # A lighter red remains distinct against both dark and selection backgrounds.
            rgb = self.tree.winfo_rgb(bg)
            luminance = sum(c*w for c, w in zip(rgb, (.2126, .7152, .0722))) / 65535
            red = "#ff8585" if luminance < .5 else "#b00020"
            cell = self._cell(used); used += 1
            cell.configure(background=bg)
            right = cell_width-4
            cell.coords('unit', right, (row_height-2)/2)
            cell.itemconfigure('unit', text=unit, font=self.bold, fill=red if unit == "TB" else fg)
            cell.coords('number', right-self.bold.measure(unit), (row_height-2)/2)
            cell.itemconfigure('number', anchor='e', text=number+" ", font=font, fill=fg)
            cell.place(x=x+1, y=top+1, width=max(1, cell_width-2), height=max(1, row_height-2))
            cell.tk.call("raise", cell._w)
        for cell in self.cells[used:]:
            cell.place_forget()

    def destroy(self, event):
        if event.widget is self.tree:
            self.closed = True
            self.hide()
            release_owned_fonts(self,'bold')
