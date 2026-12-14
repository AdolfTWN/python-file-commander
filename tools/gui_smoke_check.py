"""Non-destructive smoke check for the generated portable GUI."""

import tempfile
import gc
from pathlib import Path
import sys
import configparser
import json
import time
import zipfile
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pfc


def assert_shell_drop_targets(app) -> None:
    """Check the platform-specific native Explorer drag-and-drop integration."""
    if sys.platform == "win32":
        assert all(pane.shell_drop_target is not None and
                   pane.shell_drop_target._ole_registered for pane in app.all_panes())
    else:
        assert all(pane.shell_drop_target is not None and
                   not pane.shell_drop_target.active and
                   not pane.shell_drop_target._ole_registered for pane in app.all_panes())


def main_fixture() -> None:
    original = pfc.Commander._find_ini_path
    with tempfile.TemporaryDirectory() as raw:
        ini_path = Path(raw) / "pfc.ini"
        pfc.Commander._find_ini_path = staticmethod(lambda: ini_path)
        app = None
        try:
            app = pfc.Commander(); app.withdraw(); app.update_idletasks(); app.update()
            app.auto_font_size_var.set(False)  # Auto fitting has its own content/geometry matrix.
            assert [image.width() for image in app._app_icon_images] == [16, 32, 48, 64]
            assert [image.height() for image in app._app_icon_images] == [16, 32, 48, 64]
            assert all(tabs.current().quick_filter_bar.winfo_manager() == "pack"
                       for tabs in app.panel_tabs)
            assert_shell_drop_targets(app)
            assert str(app.left_tabs.bar.cget("takefocus")) in {"1", "true"}
            assert int(app.left_tabs.bar.cget("highlightthickness")) >= 2
            assert app.header_left_widgets[0].cget("text") == "PFC"
            assert app.header_left_widgets[1].cget("text") == f"v{pfc.__version__}"
            assert all("Build" not in widget.cget("text") for widget in app.header_left_widgets)
            for menu_button in (app.files_menu_button, app.go_menu_button, app.view_menu_button,
                                app.tools_menu_button, app.versions_menu_button):
                assert menu_button.cget("relief") == "flat"
                assert isinstance(menu_button, pfc.tk.Button)
            assert [widget.cget("text") for widget in app.header_left_widgets[2:]] == [
                "Files", "Go", "View", "Tools", "Help"]
            assert [app.files_menu.entrycget(index, "label")
                    for index in range(app.files_menu.index("end") + 1)
                    if app.files_menu.type(index) != "separator"] == [
                "Open / Enter Folder", "New Folder", "Clipboard", "Copy to Target Panel",
                "Move to Target Panel", "Rename", "Multi-Rename", "Delete",
                "Permanent Delete", "File Operation Settings", "Exit"]
            assert [app.go_menu.entrycget(index, "label")
                    for index in range(app.go_menu.index("end") + 1)
                    if app.go_menu.type(index) != "separator"] == [
                "Favorites", "Recent Folders", "Search", "Copy Path", "Change Path"]
            assert [app.tools_menu.entrycget(index, "label")
                    for index in range(app.tools_menu.index("end") + 1)
                    if app.tools_menu.type(index) != "separator"] == [
                "Preview", "Compare", "Folder Space Analyzer", "Outlook hotkeys…", "MX Master 3S controls…", "PFC Settings…", "Command search…",
                "Saved comparisons…", "Workspaces…", "Restore previous workspace"]
            assert "F8" in app.action_button_by_hotkey
            assert not app.config_data.has_option("hotkeys", "explorer_menu")
            assert app.bind_all("<F8>")
            assert app.config_data.get('hotkeys', 'version_control') == '<F8>'
            assert app.left_tabs.current().tree.bind("<ButtonRelease-3>")
            assert not app.left_tabs.current().tree.bind("<Button-3>")
            hierarchy_indexes = [index for index in range(app.view_menu.index("end") + 1)
                                 if app.view_menu.type(index) == "cascade"]
            assert len(hierarchy_indexes) == 0
            assert [app.view_menu.entrycget(i,'label') for i in range(app.view_menu.index('end')+1)
                    if app.view_menu.type(i)!='separator']==['PFC Settings…']+[pfc.tr(label)+'…' for _,label in pfc.SETTINGS_CATEGORIES]
            assert app.right_click_menu_var.get() == "explorer"
            assert app.long_name_scrolling_var.get()
            assert app.color_scheme_var.get() == "light"
            assert app.mix_sorting_var.get()
            assert any(app.versions_menu.entrycget(index, "label") == "Check Update"
                       for index in range(app.versions_menu.index("end") + 1)
                       if app.versions_menu.type(index) == "command")
            assert app.color_scheme_menu.index("end") == 2
            app.color_scheme_var.set("dark"); app.apply_color_scheme(save=False)
            app.update_idletasks()
            assert app.left_tabs.bar.cget("background") == pfc.COLOR_SCHEMES["dark"]["tab_bar"]
            assert app.header.cget("background") == pfc.COLOR_SCHEMES["dark"]["header"]
            assert pfc.ttk.Style(app).lookup("Active.Treeview", "fieldbackground") == pfc.COLOR_SCHEMES["dark"]["surface"]
            app.color_scheme_var.set("light_grey"); app.apply_color_scheme(save=False)
            assert app.left_tabs.bar.cget("background") == pfc.COLOR_SCHEMES["light_grey"]["tab_bar"]
            app.color_scheme_var.set("light"); app.apply_color_scheme(save=False)
            click_root = Path(raw) / "inactive-panel-click"; click_root.mkdir()
            (click_root / "activate-me.txt").write_text("target", encoding="utf-8")
            click_pane = app.left_tabs.current(); original_click_path = click_pane.path
            click_pane.navigate(click_root); app.update()
            app.set_active(app.right_tabs.current())
            row = click_pane.tree.get_children()[0]
            box = click_pane.tree.bbox(row)
            click_pane._drag_press(SimpleNamespace(
                time=1000, state=0,
                x=box[0] + 4, y=box[1] + 4,
                x_root=click_pane.tree.winfo_rootx() + box[0] + 4,
                y_root=click_pane.tree.winfo_rooty() + box[1] + 4))
            click_pane._drag_release(SimpleNamespace())
            assert app.active is click_pane, "A clicked inactive-panel row must activate its panel"
            assert click_pane.active_indicator.cget("background") == app.palette["selection"]
            assert app.right_tabs.current().active_indicator.cget("background") == app.palette["border"]
            assert "P2" in app.action_button_by_hotkey["F5"].cget("text")
            app.compare_selected(); app.update()
            assert app.compare_target == click_root / "activate-me.txt"
            assert app.compare_target_label.place_info()
            assert "Compare Target" in app.compare_target_label.cget("text")
            app._set_compare_target(None)

            def menu_state(menu, label):
                index = next(index for index in range(menu.index("end") + 1)
                             if menu.type(index) == "command" and
                             menu.entrycget(index, "label") == label)
                return menu.entrycget(index, "state")

            click_pane.tree.selection_remove(click_pane.tree.selection())
            app._update_header_menu_states()
            assert menu_state(app.files_menu, "Open / Enter Folder") == "disabled"
            assert menu_state(app.files_menu, "Rename") == "disabled"
            assert menu_state(app.files_menu, "Multi-Rename") == "disabled"
            assert menu_state(app.clipboard_menu, "Copy to Clipboard") == "disabled"
            assert menu_state(app.tools_menu, "Preview") == "disabled"
            click_pane.select_path(click_root / "activate-me.txt")
            app._update_header_menu_states()
            assert menu_state(app.files_menu, "Open / Enter Folder") == "normal"
            assert menu_state(app.files_menu, "Rename") == "normal"
            assert menu_state(app.files_menu, "Multi-Rename") == "disabled"
            assert menu_state(app.tools_menu, "Preview") == "normal"
            second_file = click_root / "also-active.txt"
            second_file.write_text("second", encoding="utf-8")
            click_pane.refresh()
            click_pane.tree.selection_set(click_pane.tree.get_children())
            app._update_header_menu_states()
            assert menu_state(app.files_menu, "Rename") == "disabled"
            assert menu_state(app.files_menu, "Multi-Rename") == "normal"
            click_pane.select_path(click_root / "activate-me.txt")
            click_pane.navigate(original_click_path)
            archive_path = Path(raw) / "menu-counts.zip"
            with zipfile.ZipFile(archive_path, "w") as archive:
                archive.writestr("one/a.txt", "a")
                archive.writestr("two/b.txt", "b")
            click_pane.navigate(Path(raw)); click_pane.select_path(archive_path)
            context_menu = app._build_file_context_menu(click_pane, archive_path)
            analyze_index = next(index for index in range(context_menu.index("end") + 1)
                                 if context_menu.type(index) == "cascade" and
                                 context_menu.entrycget(index, "label") == "Analyze & Archive")
            analyze_menu = context_menu.nametowidget(
                context_menu.entrycget(analyze_index, "menu"))
            extract_index = next(index for index in range(analyze_menu.index("end") + 1)
                                 if analyze_menu.type(index) == "command" and
                                 analyze_menu.entrycget(index, "label").startswith("Extract Here"))
            deadline = time.monotonic() + 3
            extract_label = ""
            while time.monotonic() < deadline:
                app.update()
                extract_label = analyze_menu.entrycget(extract_index, "label")
                if "folders" in extract_label:
                    break
                time.sleep(.03)
            assert extract_label == "Extract Here (root: 2 folders, 0 files)", extract_label
            assert str(analyze_menu.entrycget(extract_index, "foreground")) == "#c41414", (
                analyze_menu.entrycget(extract_index, "foreground"), extract_label)
            assert pfc.tkfont.Font(root=app, font=analyze_menu.entrycget(
                extract_index, "font")).actual("weight") == "bold"
            context_menu.destroy(); click_pane.navigate(original_click_path)
            compare_left, compare_right = (Path(raw) / "text-equivalent-left",
                                           Path(raw) / "text-equivalent-right")
            compare_left.mkdir(); compare_right.mkdir()
            (compare_left / "same.md").write_bytes(b"same  \r\n")
            (compare_right / "same.md").write_bytes(b"same\n")
            compare_view = pfc.FolderCompare(app, compare_left, compare_right,
                                             open_detail=lambda *_args: None)
            compare_view.pack(fill="both", expand=True)
            deadline = time.monotonic() + 3
            while compare_view._scanning and time.monotonic() < deadline:
                app.update(); time.sleep(.03)
            assert compare_view.text_equivalent_var.get()
            assert compare_view.rules_menu.entrycget(2, 'label') == 'Text equivalent'
            assert [(status, path) for status, path, *_rest in compare_view.rows] == [
                ("Text equivalent", "same.md")]
            compare_view.destroy()
            assert all(app.view_menu.entrycget(index, "label") != "Quick Filter"
                       for index in range(app.view_menu.index("end") + 1) if app.view_menu.type(index)!='separator')
            assert all(not app.view_menu.entrycget(index, "accelerator")
                       for index in hierarchy_indexes)
            pfc._refresh_scaled_indicators(app.font_size_menu)
            selected_font_entries = [index for index in range(app.font_size_menu.index("end") + 1)
                                     if app.font_size_menu.type(index) == "radiobutton" and
                                     app.font_size_menu.entrycget(index, "accelerator") == "✓"]
            assert len(selected_font_entries) == 1
            assert int(app.font_size_menu.entrycget(selected_font_entries[0], "indicatoron")) == 0
            app.font_size_var.set("xxl"); app.apply_font_size(save=False)
            xxl_pane = app.left_tabs.current()
            xxl_rowheight = int(pfc.ttk.Style(app).lookup("Active.Treeview", "rowheight"))
            assert abs(xxl_pane.icons.size - round(xxl_rowheight * .9)) <= 1
            app.search(); app.update_idletasks(); app.update()
            assert app.search_window.progress_eta.cget("text") == ""
            app.search_window.mask_var.set("*.log")
            app.search_window.content_var.set("error")
            app.update_idletasks()
            assert "*.log" in app.search_window.criteria_label.cget("text")
            assert "error" in app.search_window.criteria_label.cget("text")
            app.search_window.clear_filters()
            assert app.search_window.mask_var.get() == "*"
            assert app.search_window.content_var.get() == ""
            assert app.search_window.files_var.get() and app.search_window.folders_var.get()
            search_style = app.search_window.tree.cget("style")
            search_rowheight = int(app.search_window.tree.tk.call(
                "ttk::style", "lookup", search_style, "-rowheight"))
            search_linespace = pfc.tkfont.nametofont("TkDefaultFont").metrics("linespace")
            assert search_rowheight >= search_linespace + max(8, round(6 * 2.5)), (
                search_rowheight, search_linespace)
            app.search_window.close(); app.search_window = None
            app.font_size_var.set("small"); app.apply_font_size(save=False)
            tab_font = pfc.tkfont.nametofont("TkDefaultFont").actual()
            source_tabs = app.left_tabs
            history_root = Path(raw) / "folder-history"
            for relative in (Path("0"), Path("1/a"), Path("1/b"), Path("1/c"),
                             Path("2/e"), Path("2/f"), Path("2/g")):
                (history_root / relative).mkdir(parents=True, exist_ok=True)
            history_pane = source_tabs.current()
            original_history_path = history_pane.path
            assert history_pane.navigate(history_root)
            assert history_pane.select_path(history_root / "1")
            history_pane.open_selected()
            assert history_pane.select_path(history_root / "1" / "a")
            history_pane.open_selected()
            history_pane.up()
            assert history_pane.path == history_root / "1"
            assert history_pane.selected_paths() == [history_root / "1" / "a"]
            history_pane.up()
            assert history_pane.path == history_root
            assert history_pane.selected_paths() == [history_root / "0"]
            history_pane.navigate(original_history_path)
            source_tabs.add_tab(source_tabs.current().path)
            app.update_idletasks(); source_tabs.redraw()
            drawn_tab_fonts = []
            for item in source_tabs.bar.find_all():
                if source_tabs.bar.type(item) != "text":
                    continue
                font_name = source_tabs.bar.itemcget(item, "font")
                drawn_tab_fonts.append(pfc.tkfont.Font(root=app, font=font_name).actual())
            assert len(drawn_tab_fonts) >= 2
            assert all(all(actual[key] == tab_font[key] for key in ('family','size','slant','underline','overstrike'))
                       for actual in drawn_tab_fonts), drawn_tab_fonts
            assert sum(actual['weight']=='bold' for actual in drawn_tab_fonts)==1
            labels = [app.files_menu.entrycget(index, "label")
                      for index in range(app.files_menu.index("end") + 1)
                      if app.files_menu.type(index) not in {"separator", "tearoff"}]
            required = {"Clipboard", "Delete", "Permanent Delete",
                        "File Operation Settings", "Multi-Rename"}
            assert required.issubset(labels), required.difference(labels)
            accelerators = {app.clipboard_menu.entrycget(index, "label"):
                            app.clipboard_menu.entrycget(index, "accelerator")
                            for index in range(app.clipboard_menu.index("end") + 1)
                            if app.clipboard_menu.type(index) == "command"}
            assert accelerators["Copy to Clipboard"] == "Ctrl+C"
            permanent_index = next(index for index in range(app.files_menu.index("end") + 1)
                                   if app.files_menu.type(index) == "command" and
                                   app.files_menu.entrycget(index, "label") == "Permanent Delete")
            assert app.files_menu.entrycget(permanent_index, "accelerator") == "Shift+Del"
            assert {app.operation_settings_menu.entrycget(index, "label")
                    for index in range(app.operation_settings_menu.index("end") + 1)} == {
                "Send Delete to Recycle Bin", "Continue After File Errors"}
            version_labels = [app.versions_menu.entrycget(index, "label")
                              for index in range(app.versions_menu.index("end") + 1)
                              if app.versions_menu.type(index) in {"command", "cascade"}]
            expected_series = tuple(dict.fromkeys(version.rsplit('.',1)[0]+'.x'
                                    for version,_date,_notes in pfc.VERSION_HISTORY))
            assert expected_series[0]=='v'+pfc.__version__.rsplit('.',1)[0]+'.x'
            assert {f'v0.{minor}.x' for minor in range(8,19)}.issubset(expected_series)
            assert version_labels == ([f"Current version: v{pfc.__version__}", "Check Update", "Error / Warning log…"] +
                                      [f"{series} Changes" for series in expected_series] +
                                      ["Yoda — Portable App Advocate"])
            assert app.version_series == expected_series
            v12_title, v12_body = app.version_series_notes("v0.12.x")
            assert v12_title == "Python File Commander — v0.12.x Changes"
            assert "v0.12.4 — Build 2026/07/22" in v12_body
            assert "• Fixed: Clicking a file in an inactive panel" in v12_body
            assert "v0.12.3 — Build 2026/07/21" in v12_body
            assert "• Fixed: Kept Ctrl+Up cloned-tab text visually consistent" in v12_body
            assert "v0.12.2 — Build 2026/07/18" in v12_body
            assert "• Added: Drag Office 365 virtual attachments" in v12_body
            assert "• Fixed: Prevented Search result rows from overlapping" in v12_body
            assert "v0.12.1 — Build 2026/07/17" in v12_body
            assert "• Adjusted: Made every panel's Quick Filter permanently visible" in v12_body
            v11_title, v11_body = app.version_series_notes("v0.11.x")
            assert v11_title == "Python File Commander — v0.11.x Changes"
            assert "v0.11.1 — Build 2026/07/16" in v11_body
            assert "v0.11.0 — Build 2026/07/16" in v11_body
            assert "• Adjusted: UI language changes apply immediately" in v11_body
            assert "• Adjusted: Improved font rendering" in v11_body
            assert "• Adjusted: Replaced compact version pop-ups" in v11_body
            assert "• Added: Configurable two-to-four-panel layout" in v11_body
            assert "• Added: Visual clipboard summary" in v11_body
            assert "• Added: English, Traditional Chinese" in v11_body
            v10_title, v10_body = app.version_series_notes("v0.10.x")
            assert v10_title == "Python File Commander — v0.10.x Changes"
            assert "v0.10.0 — Build 2026/07/16" in v10_body
            assert "• Added: Mouse drag reordering" in v10_body
            assert "• Added: Native file drag-and-drop" in v10_body
            assert "• Added: File and folder context menu" in v10_body
            v09_title, v09_body = app.version_series_notes("v0.9.x")
            assert v09_title == "Python File Commander — v0.9.x Changes"
            assert "v0.9.0 — Build 2026/07/14" in v09_body
            assert "• Added: Folder Compare" in v09_body and "Yoda" not in v09_body
            notes_title, notes_body = app.version_series_notes("v0.8.x")
            assert notes_title == "Python File Commander — v0.8.x Changes"
            expected_minors = (8, 6, 3, 1, 0)
            for minor in expected_minors:
                assert f"v0.8.{minor} — Build " in notes_body
            for merged_minor in (7, 5, 4, 2):
                assert f"v0.8.{merged_minor} — Build " not in notes_body
            changes_index = next(index for index in range(app.versions_menu.index("end") + 1)
                                 if app.versions_menu.type(index) == "command" and
                                 app.versions_menu.entrycget(index, "label") == "v0.8.x Changes")
            app.versions_menu.invoke(changes_index); app.update_idletasks(); app.update()
            assert app.version_window is not None and app.version_window.winfo_exists()
            assert app.version_window.title() == notes_title
            assert app.version_text.get("1.0", "end-1c") == notes_body
            assert app.version_text.cget("font") == str(pfc.tkfont.nametofont("TkDefaultFont"))
            assert tuple(app.version_window.minsize()) == (720, 500)
            app.version_window.destroy()
            assert "Windows File Explorer" not in v09_body
            assert all(line.startswith("• Added:") or line.startswith("• Adjusted:")
                       for line in v11_body.splitlines() + v10_body.splitlines() + v09_body.splitlines() + notes_body.splitlines()
                       if line.startswith("•"))
            captured = []
            original_showinfo = pfc.messagebox.showinfo
            pfc.messagebox.showinfo = lambda title, body, **_kwargs: captured.append((title, body))
            try:
                yoda_index = next(
                    index for index in range(app.versions_menu.index("end") + 1)
                    if app.versions_menu.type(index) == "command" and
                    app.versions_menu.entrycget(index, "label") == "Yoda — Portable App Advocate")
                app.versions_menu.invoke(yoda_index)
            finally:
                pfc.messagebox.showinfo = original_showinfo
            assert captured and "advocate who helped bring this portable app into being" in captured[0][1]
            assert "report any issues" in captured[0][1] and "Use file operations carefully" in captured[0][1]
            assert app.recycle_bin_var.get() and app.continue_errors_var.get()
            assert ini_path.exists(), "pfc.ini was not generated on first launch"
            app.toggle_favorite()
            assert app.favorites, "Favorite folder was not stored"
            saved = configparser.ConfigParser(); saved.read(ini_path, encoding="utf-8")
            assert saved.getboolean("operations", "send_delete_to_recycle_bin")
            assert saved.get("hotkeys", "permanent_delete") == "<Shift-Delete>"
            assert saved.get("hotkeys", "versions_menu") == "<Alt-h>"
            assert saved.get("hotkeys", "quick_filter") == "<Control-y>"
            assert not saved.has_option("hotkeys", "multi_rename")
            assert saved.get("navigation", "favorites") != "[]"
            app._show_config_save_warning(OSError("read-only media"))
            app.update_idletasks()
            warning_labels = [widget for widget in app.winfo_children()
                              if isinstance(widget, pfc.ttk.Label) and
                              "read-only media" in widget.cget("text")]
            assert len(warning_labels) == 1 and app._config_warning_shown
            assert app.panel_count_var.get() == 2 and len(app.split.panes()) == 2
            panel_labels = [app.panel_counts_menu.entrycget(index, "label")
                            for index in range(app.panel_counts_menu.index("end") + 1)]
            assert panel_labels == ["1 Panel", "2 Panels", "3 Panels", "4 Panels"]
            language_labels = [app.language_menu.entrycget(index, "label")
                               for index in range(app.language_menu.index("end") + 1)]
            assert language_labels == ["English", "繁體中文", "简体中文", "한국어"]
            assert app.ui_language_var.get() == "en"
            app.panel_count_var.set(4); app.apply_panel_count(save=False); app.update()
            assert len(app.split.panes()) == 4 and len(app.visible_panes()) == 4
            assert_shell_drop_targets(app)
            app.set_active(app.panel_tabs[2].current())
            assert app.panes()[1] is app.panel_tabs[1].current()
            assert "P2" in app.action_button_by_hotkey["F5"].cget("text")
            app.set_active(app.panel_tabs[3].current())
            assert app.panes()[1] is app.panel_tabs[2].current()
            assert "P3" in app.action_button_by_hotkey["F6"].cget("text")
            app.save_config(); saved.read(ini_path, encoding="utf-8")
            assert saved.getint("view", "panel_count") == 4
            assert saved.get("view", "ui_language") == "en"
            assert saved.has_section("panel3") and saved.has_section("panel4")
            app.panel_count_var.set(2); app.apply_panel_count(save=False); app.set_active(app.left_tabs.current())
            assert len(app.split.panes()) == 2
            clipboard_file_a = Path(raw) / "first-report.txt"
            clipboard_file_b = Path(raw) / "second-report.pdf"
            clipboard_folder = Path(raw) / "clipboard-folder"
            clipboard_file_a.write_text("a", encoding="utf-8")
            clipboard_file_b.write_text("b", encoding="utf-8")
            clipboard_folder.mkdir()
            app._set_clipboard_visual("Clipboard: first-report.txt",
                                      [clipboard_file_a, clipboard_file_b, clipboard_folder], "paths",
                                      trailing=" and 2 items...")
            assert app.clipboard_summary.cget("text") == "Clipboard: first-report.txt and 2 items..."
            assert len(app._clipboard_icon_images) == 1
            assert sum(app.clipboard_icon_canvas.type(item) == "image"
                       for item in app.clipboard_icon_canvas.find_all()) == 1
            assert_shell_drop_targets(app)
            assert app.tab_style_var.get() == "right_skirt"
            skirt_height = int(float(app.left_tabs.bar.cget("height")))
            style_heights = set()
            for style in ("rounded", "squarish", "right_skirt"):
                app.tab_style_var.set(style); app.apply_tab_style(); app.update_idletasks()
                assert app.left_tabs._tab_style == style and app.right_tabs._tab_style == style
                style_heights.add(int(float(app.left_tabs.bar.cget("height"))))
            assert len(style_heights) == 1, "All tab styles must use the same height"
            app.tab_style_var.set("rounded"); app.apply_tab_style(); app.update_idletasks()
            rounded_polygons = [item for item in app.left_tabs.bar.find_all()
                                if app.left_tabs.bar.type(item) == "polygon"]
            assert rounded_polygons
            assert all(app.left_tabs.bar.itemcget(item, "smooth") in {"0", "false"}
                       for item in rounded_polygons), "Rounded bottoms must remain square"
            assert all(len(app.left_tabs.bar.coords(item)) > 8 for item in rounded_polygons)
            app.tab_style_var.set("right_skirt"); app.apply_tab_style(); app.update_idletasks()
            assert int(float(app.left_tabs.bar.cget("height"))) == skirt_height
            last_tab_right = app.left_tabs._hitboxes[-1][1]
            polygon_right = max(max(app.left_tabs.bar.coords(item)[::2])
                                for item in app.left_tabs.bar.find_all()
                                if app.left_tabs.bar.type(item) == "polygon")
            assert polygon_right > last_tab_right, "Right Skirt extension is missing"
            app.tab_style_var.set("compact"); app.apply_tab_style(save=False)
            assert app.tab_style_var.get() == "right_skirt"
            assert app.left_tabs._tab_style == "right_skirt"
            reorder_a = Path(raw) / "reorder-a"; reorder_a.mkdir()
            reorder_b = Path(raw) / "reorder-b"; reorder_b.mkdir()
            app.left_tabs.add_tab(reorder_a)
            app.left_tabs.add_tab(reorder_b)
            app.update_idletasks(); app.left_tabs.redraw()
            original_order = app.left_tabs.panes()
            dragged = original_order[-1]
            last_left, last_right, _ = app.left_tabs._hitboxes[-1]
            first_left, _first_right, _ = app.left_tabs._hitboxes[0]
            app.left_tabs._tab_press(SimpleNamespace(x=(last_left + last_right) // 2))
            app.left_tabs._tab_motion(SimpleNamespace(x=first_left))
            app.left_tabs._tab_release(SimpleNamespace(x=first_left))
            assert app.left_tabs.panes()[0] is dragged
            app.save_config(); saved.read(ini_path, encoding="utf-8")
            assert json.loads(saved.get("left", "tabs"))[0] == str(reorder_b)
            explorer_target = Path(raw) / "explorer-target"; explorer_target.mkdir()
            explorer_copy = Path(raw) / "explorer-copy.txt"
            explorer_copy.write_text("copy", encoding="utf-8")
            explorer_move = Path(raw) / "explorer-move.txt"
            explorer_move.write_text("move", encoding="utf-8")
            target_pane = app.right_tabs.current(); target_pane.navigate(explorer_target)
            app.update_idletasks()
            drop_x = target_pane.tree.winfo_rootx() + 8
            drop_y = target_pane.tree.winfo_rooty() + target_pane.tree.winfo_height() - 8
            app._handle_internal_drag("external_drop", target_pane, {
                "paths": [explorer_copy], "x_root": drop_x, "y_root": drop_y, "move": False,
            })
            assert explorer_copy.exists() and (explorer_target / explorer_copy.name).exists()
            app._handle_internal_drag("external_drop", target_pane, {
                "paths": [explorer_move], "x_root": drop_x, "y_root": drop_y, "move": True,
            })
            assert not explorer_move.exists() and (explorer_target / explorer_move.name).exists()
            quick_root = Path(raw) / "quick-filter"; quick_root.mkdir()
            (quick_root / "alpha-report.txt").write_text("a", encoding="utf-8")
            (quick_root / "beta-report.txt").write_text("b", encoding="utf-8")
            source_pane = app.left_tabs.current(); source_pane.navigate(quick_root)
            source_pane.set_quick_filter("alpha"); app.update()
            assert len(source_pane.tree.get_children()) == 1
            assert source_pane.selected_paths()[0].name == "alpha-report.txt"
            app.save_config(); saved.read(ini_path, encoding="utf-8")
            assert "alpha" in saved.get("left", "tab_filters")
            source_pane.clear_quick_filter(); app.update()
            assert len(source_pane.tree.get_children()) == 2
            assert source_pane.quick_filter_bar.winfo_manager() == "pack"
            mixed_root = Path(raw) / "mixed-sort"; mixed_root.mkdir()
            (mixed_root / "z-folder").mkdir()
            (mixed_root / "a-file.txt").write_text("a", encoding="utf-8")
            source_pane.navigate(mixed_root); app.update()
            assert Path(source_pane.tree.item(source_pane.tree.get_children()[0], "tags")[0]).is_file()
            app.mix_sorting_var.set(False); app.set_mix_sorting(); app.update()
            assert Path(source_pane.tree.item(source_pane.tree.get_children()[0], "tags")[0]).is_dir()
            app.mix_sorting_var.set(True); app.set_mix_sorting(); app.update()
            tree_root = Path(raw) / "tree-modes"; tree_root.mkdir()
            branch = tree_root / "branch"; branch.mkdir(); (branch / "leaf").mkdir()
            (tree_root / "root-file.txt").write_text("tree", encoding="utf-8")
            source_pane.navigate(tree_root); app.update()
            assert source_pane.view_mode == "list" and source_pane.view_mode_button.cget("text").endswith(" ▾")
            source_pane.cycle_view_mode(); app.update()
            assert source_pane.view_mode == "folder" and source_pane.view_mode_button.cget("text").endswith(" ▾")
            assert "headings" not in str(source_pane.tree.cget("show"))
            assert not source_pane.tree.cget("displaycolumns")
            assert len(source_pane.tree.get_children()) == 1
            tree_root_row = source_pane.tree.get_children()[0]
            assert source_pane._full_item_name(tree_root_row) == tree_root.name
            assert source_pane.tree.item(tree_root_row, "open")
            assert source_pane.tree.item(tree_root_row, "tags")[0] == str(tree_root)
            folder_rows = source_pane.tree.get_children(tree_root_row)
            assert len(folder_rows) == 1
            folder_row = folder_rows[0]
            assert source_pane.tree.item(folder_row, "text").startswith("└─ ")
            source_pane.tree.focus(folder_row); source_pane.tree.item(folder_row, open=True)
            source_pane._tree_open(); assert source_pane.tree.get_children(folder_row)
            source_pane.cycle_view_mode(); app.update()
            assert source_pane.view_mode == "file" and source_pane.view_mode_button.cget("text").endswith(" ▾")
            tree_root_row = source_pane.tree.get_children()[0]
            assert len(source_pane.tree.get_children(tree_root_row)) == 2
            source_pane.cycle_view_mode(); source_pane.navigate(quick_root); app.update()
            assert source_pane.view_mode == "list"
            assert "headings" in str(source_pane.tree.cget("show"))
            archive_path = Path(raw) / "visible-progress.zip"
            with pfc.zipfile.ZipFile(archive_path, "w") as archive:
                archive.writestr("folder/item.txt", "archive")
            assert app._open_special_file(source_pane, archive_path)
            archive_job = app._archive_open_jobs[source_pane]
            assert archive_job["progress"].winfo_exists()
            assert archive_job["bar"].winfo_manager() == "pack"
            deadline = time.time() + 3
            while source_pane in app._archive_open_jobs and time.time() < deadline:
                app.update(); time.sleep(0.01)
            assert source_pane.archive_session is not None
            app._exit_archive(source_pane); source_pane.navigate(quick_root); app.update()
            app.set_active(source_pane); app.search(); app.update()
            search_window = app.search_window
            assert search_window is not None and search_window.status.winfo_viewable()
            assert search_window.search_state=='ready' and not search_window.progress.winfo_viewable()
            search_window.start(); deadline = time.time() + 3
            while search_window.search_state in ('running','cancelling') and time.time() < deadline:
                app.update(); time.sleep(0.01)
            for _ in range(10): app.update(); time.sleep(0.01)
            assert float(search_window.progress.cget("value")) == 100
            assert search_window.search_state=='complete' and not search_window.progress.winfo_viewable()
            search_window.destroy(); app.search_window = None
            progress_results = []
            app._run_progress_operation("Compressing…", lambda: "done",
                                        progress_results.append)
            progress_windows = [widget for widget in app.winfo_children()
                                if isinstance(widget, pfc.tk.Toplevel) and
                                widget.title() == "Compressing…"]
            assert len(progress_windows) == 1
            deadline = time.time() + 2
            while not progress_results and time.time() < deadline:
                app.update(); time.sleep(0.01)
            assert progress_results == ["done"]
            progress_errors = []
            original_showerror = pfc.messagebox.showerror
            pfc.messagebox.showerror = lambda title, body, **_kwargs: progress_errors.append((title, body))
            try:
                app._run_progress_operation("Extracting…",
                                            lambda: (_ for _ in ()).throw(OSError("expected")),
                                            lambda _value: None)
                deadline = time.time() + 2
                while not progress_errors and time.time() < deadline:
                    app.update(); time.sleep(0.01)
            finally:
                pfc.messagebox.showerror = original_showerror
            assert progress_errors and progress_errors[0][0] == "Extraction failed"
            assert not [widget for widget in app.winfo_children()
                        if isinstance(widget, pfc.tk.Toplevel) and
                        widget.title() == "Extracting…"]
            source_pane.tree.selection_set(source_pane.tree.get_children())
            app.set_active(source_pane); app.update()
            assert app.action_button_by_hotkey["F2"].cget("text") == "F2 Multi-Rename"
            app.multi_rename(); app.update()
            rename_window = app.multi_rename_window
            assert rename_window is not None and rename_window.winfo_exists()
            assert len(rename_window.tree.get_children()) == 2
            rename_window.mask_var.set("[N]_renamed"); app.update()
            assert "disabled" not in rename_window.apply_button.state()
            rename_window.destroy(); app.multi_rename_window = None
            source_pane.tree.selection_set(source_pane.tree.get_children()[0]); app.update()
            assert app.action_button_by_hotkey["F2"].cget("text") == "F2 Rename"
            selected_rows = source_pane.tree.get_children()
            source_pane.tree.selection_set(selected_rows)
            first_box = source_pane.tree.bbox(selected_rows[0])
            native_context_calls = []
            original_native_context = source_pane.on_native_context
            source_pane.on_native_context = lambda *args: native_context_calls.append(args)
            try:
                source_pane._context_click(SimpleNamespace(
                    x=first_box[0]+5, y=first_box[1] + max(1, first_box[3] // 2), x_root=50, y_root=50))
            finally:
                source_pane.on_native_context = original_native_context
            assert len(source_pane.tree.selection()) == 2, "Right-click must preserve multi-selection"
            assert native_context_calls and source_pane.tree.bind("<Shift-F10>")

            pfc_context_calls = []
            original_context = source_pane.on_context
            source_pane.on_context = lambda *args: pfc_context_calls.append(args)
            try:
                app.right_click_menu_var.set("pfc")
                source_pane._context_click(SimpleNamespace(
                    x=first_box[0]+5, y=first_box[1] + 5, x_root=50, y_root=50))
            finally:
                source_pane.on_context = original_context
                app.right_click_menu_var.set("explorer")
            assert pfc_context_calls, "PFC right-click preference must route to the PFC menu"
            assert not hasattr(source_pane, "_context_dwell_job")
            context_menu = app._build_file_context_menu(source_pane, source_pane.selected_paths()[0])
            context_labels = [context_menu.entrycget(index, "label")
                              for index in range(context_menu.index("end") + 1)
                              if context_menu.type(index) == "command"]
            required_context = {"Open / Enter Folder", "Preview",
                                "Copy to Clipboard", "Cut to Clipboard",
                                "Paste into Current Folder", "Copy to Target Panel",
                                "Move to Target Panel", "Rename", "Multi-Rename",
                                "Delete", "Permanent Delete"}
            assert required_context.issubset(context_labels)
            context_cascades = [context_menu.entrycget(index, "label")
                                for index in range(context_menu.index("end") + 1)
                                if context_menu.type(index) == "cascade"]
            assert context_cascades == ["Version Control", "Analyze & Archive", "More Actions"]
            assert len(context_labels) == 12, context_labels
            submenu_labels = {
                context_menu.entrycget(index, "label"): {
                    submenu.entrycget(child, "label")
                    for child in range(submenu.index("end") + 1)
                    if submenu.type(child) == "command"
                }
                for index in range(context_menu.index("end") + 1)
                if context_menu.type(index) == "cascade"
                for submenu in [context_menu.nametowidget(context_menu.entrycget(index, "menu"))]
            }
            assert {"Compare", "Folder Space Analyzer", "Compress to ZIP", "Extract Here",
                    "Extract to Folder"}.issubset(submenu_labels["Analyze & Archive"])
            assert {"Run as Admin", "CMD", "PowerShell", "Create Shortcut & Send to Clipboard",
                    "Copy Path"}.issubset(submenu_labels["More Actions"])
            assert "Explorer Menu" not in submenu_labels["More Actions"]
            rename_index = context_labels.index("Rename")
            rename_menu_index = next(index for index in range(context_menu.index("end") + 1)
                                     if context_menu.type(index) == "command" and
                                     context_menu.entrycget(index, "label") == context_labels[rename_index])
            multi_index = next(index for index in range(context_menu.index("end") + 1)
                               if context_menu.type(index) == "command" and
                               context_menu.entrycget(index, "label") == "Multi-Rename")
            assert context_menu.entrycget(rename_menu_index, "state") == "disabled"
            assert context_menu.entrycget(multi_index, "state") == "normal"
            context_folder = quick_root / "context-folder"; context_folder.mkdir()
            source_pane.refresh(); source_pane.select_path(context_folder)
            app._build_file_context_menu(source_pane, context_folder)
            folder_labels = [app.file_context_menu.entrycget(index, "label")
                             for index in range(app.file_context_menu.index("end") + 1)
                             if app.file_context_menu.type(index) == "command"]
            assert "Open Folder in New Tab" in folder_labels
            assert "Paste into This Folder" in folder_labels

            app.set_active(source_pane)
            source_pane.set_quick_filter("does-not-match-new-folder")
            app.mkdir(); app.update()
            assert source_pane._inline_editor is not None
            source_pane._inline_editor.delete(0, "end")
            source_pane._inline_editor.insert(0, "created-folder")
            source_pane.cancel_inline_name(); app.update()
            created_folder = quick_root / "created-folder"
            created_folder.mkdir(); source_pane.set_quick_filter("")
            source_pane.refresh(); source_pane.select_path(created_folder)
            assert source_pane.quick_filter_var.get() == ""
            assert source_pane.selected_paths() == [created_folder]
            original_askyesno = pfc.messagebox.askyesno
            pfc.messagebox.askyesno = lambda *_args, **_kwargs: (_ for _ in ()).throw(
                AssertionError("Copy must not request confirmation"))
            try:
                app.copy(); app.update()
            finally:
                pfc.messagebox.askyesno = original_askyesno
            assert (explorer_target / "created-folder").is_dir()
            source_pane.tree.selection_set(source_pane.tree.get_children())
            app.update_idletasks()
            blank_y = source_pane.tree.winfo_height() - 2
            assert not source_pane.tree.identify_row(blank_y)
            source_pane._drag_press(SimpleNamespace(
                time=2000, state=0,
                x=80, y=blank_y, x_root=source_pane.tree.winfo_rootx() + 80,
                y_root=source_pane.tree.winfo_rooty() + blank_y))
            assert not source_pane.tree.selection()
            source_pane.select_path(quick_root / "alpha-report.txt")
            app.rename(); app.update_idletasks()
            assert source_pane._inline_editor is not None
            source_pane._inline_editor.event_generate("<Escape>"); app.update()
            source_pane.tree.focus(source_pane.tree.get_children()[0])
            source_pane.tree.selection_set(source_pane.tree.get_children()[0])
            source_pane.page_selection(1)
            assert source_pane.tree.focus() in source_pane.tree.selection()

            compare_left, compare_right = Path(raw) / "compare-left", Path(raw) / "compare-right"
            compare_left.mkdir(); compare_right.mkdir()
            (compare_left / "copy-me.txt").write_text("sync", encoding="utf-8")
            (compare_left / "same.txt").write_text("same", encoding="utf-8")
            pfc.shutil.copy2(compare_left / "same.txt", compare_right / "same.txt")
            planned = []
            compare_window = pfc.CompareWindow(app, app.config_data, app.save_config,
                                                lambda plans: planned.extend(plans))
            compare_window.withdraw(); compare_window.add(compare_left, compare_right)
            folder_frame = compare_window.nametowidget(compare_window.notebook.select())
            deadline = time.time() + 3
            while folder_frame._scanning and time.time() < deadline:
                app.update(); time.sleep(0.01)
            assert not folder_frame._scanning
            assert compare_window.focus_get() is folder_frame.tree
            assert folder_frame.left_tree.cget("columns") == ("action", "detail")
            assert folder_frame.right_tree.cget("columns") == ("detail", "action")
            assert folder_frame.tree.cget("style") == "PFCCompare.Treeview"
            if hasattr(folder_frame, "center_header"):
                assert folder_frame.diff_button.master is not folder_frame.center_header
            compare_window.apply_scale(2.0); app.update_idletasks()
            compare_style = pfc.ttk.Style(folder_frame)
            assert int(compare_style.lookup("PFCCompare.Treeview", "rowheight")) >= pfc.tkfont.nametofont('TkDefaultFont').metrics('linespace') + 12
            assert len(folder_frame.tree.get_children()) == 2
            folder_frame.view_mode_var.set("differences"); folder_frame.populate()
            assert len(folder_frame.tree.get_children()) == 1
            compare_window._navigate("next")
            assert folder_frame.item_keys[folder_frame.tree.selection()[0]] == "copy-me.txt"
            assert "1" in folder_frame.diff_status.cget("text")
            assert "difference" in folder_frame.diff_status.cget("text").casefold()
            folder_frame.view_mode_var.set("all"); folder_frame.populate()
            row = next(iid for iid in folder_frame.tree.get_children()
                       if folder_frame.item_keys[iid] == "copy-me.txt")
            folder_frame.tree.selection_set(row); folder_frame.set_action("right")
            original_plan_ask = pfc.SyncPlanDialog.__dict__["ask"]
            pfc.SyncPlanDialog.ask = classmethod(lambda _cls, _parent, _plans: True)
            try:
                folder_frame.dry_run()
                deadline = time.monotonic()+5
                while not planned and time.monotonic()<deadline:
                    app.update();time.sleep(.01)
            finally:
                pfc.SyncPlanDialog.ask = original_plan_ask
            assert planned == [(compare_left / "copy-me.txt", compare_right / "copy-me.txt")]
            text_left, text_right = Path(raw) / "compare-a.txt", Path(raw) / "compare-b.txt"
            text_left.write_text("same\nold\n" + "\n".join(f"left {i}" for i in range(80)), encoding="utf-8")
            text_right.write_text("same\nnew\n" + "\n".join(f"right {i}" for i in range(80)), encoding="utf-8")
            compare_window.add(text_left, text_right)
            text_frame = compare_window.nametowidget(compare_window.notebook.select())
            assert text_frame.view.left_title == str(text_left)
            assert text_frame.view.left.get("1.0", "end-1c").count("\n") == 82
            assert text_frame.view.left_numbers.get("1.0", "3.0").splitlines() == ["    1", "    2"]
            assert not text_frame.view.left.get("1.0", "1.end").lstrip().startswith("1  ")
            app.update_idletasks()
            assert text_frame.view.difference_map.winfo_manager() == "grid"
            assert text_frame.view.difference_map.find_all()
            text_frame.view.set_marker_position("left", notify=True); app.update_idletasks()
            assert int(text_frame.view.difference_map.grid_info()["column"]) == 0
            assert int(text_frame.view.left_frame.grid_info()["column"]) == 1
            assert app.config_data.get("compare", "marker_position") == "left"
            text_frame.view.set_marker_position("right", notify=True); app.update_idletasks()
            assert int(text_frame.view.difference_map.grid_info()["column"]) == 2
            assert int(text_frame.view.right_frame.grid_info()["column"]) == 1
            text_frame.view.set_marker_position("middle", notify=True); app.update_idletasks()
            assert int(text_frame.view.difference_map.grid_info()["column"]) == 1
            text_frame.view._scroll("moveto", 0.75); app.update_idletasks()
            assert abs(text_frame.view.left.yview()[0] - text_frame.view.right.yview()[0]) < 0.001
            assert abs(text_frame.view.left.yview()[0] - text_frame.view.left_numbers.yview()[0]) < 0.001
            text_frame.view.view_mode_var.set("differences"); text_frame.view.populate()
            assert "same" not in text_frame.view.left.get("1.0", "end-1c")
            compare_window._navigate("next")
            assert text_frame.view.diff_index == 0
            compare_window.close()
            app.deiconify(); app.update_idletasks(); app.update()
            source, target = app.left_tabs.current(), app.right_tabs.current()
            event = SimpleNamespace(x_root=target.tree.winfo_rootx() + 12,
                                    y_root=target.tree.winfo_rooty() + target.tree.winfo_height() - 8,
                                    state=0)
            assert source.selected_paths(), "Source pane has no selected item for drag smoke check"
            original_point_owner = pfc.point_belongs_to_process
            pfc.point_belongs_to_process = lambda _x, _y: True
            try:
                app._handle_internal_drag("start", source, event)
                assert app._drag_state is not None and app._drag_state["target"] is not None
                event.state = 1; app._handle_internal_drag("motion", source, event)
                assert app._drag_state["mode"] == "move"
                app._handle_internal_drag("cancel", source, event)
            finally:
                pfc.point_belongs_to_process = original_point_owner
            assert app._drag_state is None and app._drag_ghost is None
            selected_before = app.active.selected_paths()
            path_before = app.active.path
            app.ui_language_var.set("zh_TW"); app.apply_ui_language(); app.update()
            assert app.files_menu_button.cget("text") == "檔案"
            assert app.go_menu_button.cget("text") == "前往"
            assert app.tools_menu_button.cget("text") == "工具"
            assert app.versions_menu_button.cget("text") == "說明"
            assert app.active.tree.heading("#0", "text").startswith("名稱")
            assert app.active.path == path_before and app.active.selected_paths() == selected_before
            app.ui_language_var.set("en"); app.apply_ui_language(); app.update()
            assert app.files_menu_button.cget("text") == "Files"
            app.font_size_var.set("xxl"); app.apply_font_size(save=False)
            xxl_source = app.active
            xxl_tabs = app._tabs_for(xxl_source)
            expected_icon_size = xxl_source.icons.size
            app.new_tab(); app.update_idletasks()
            xxl_clone = xxl_tabs.current()
            assert xxl_clone is app.active
            assert xxl_clone.icons.size == expected_icon_size, (
                xxl_clone.icons.size, expected_icon_size)
            app.withdraw()
            print("GUI smoke check passed", flush=True)
        finally:
            if app is not None:
                app.close_app()
            pfc.Commander._find_ini_path = original


def main() -> None:
    main_fixture()
    # Do not carry hundreds of references to a dead root into a later
    # interpreter while background workers can initiate cyclic collection.
    gc.collect()
    localized = {
        "en": ("Files", "Go", "View", "Tools", "Help", "Name", "v0.11.x Changes", "• Added: Configurable"),
        "zh_TW": ("檔案", "前往", "檢視", "工具", "說明", "名稱", "v0.11.x 變更內容", "• 新增：可設定"),
        "zh_CN": ("文件", "转到", "查看", "工具", "帮助", "名称", "v0.11.x 更新内容", "• 新增：可配置"),
        "ko": ("파일", "이동", "보기", "도구", "도움말", "이름", "v0.11.x 변경 내용", "• 추가: 패널 상태"),
    }
    original = pfc.Commander._find_ini_path
    with tempfile.TemporaryDirectory() as raw:
        for code, expected in localized.items():
            ini_path = Path(raw) / f"pfc-{code}.ini"
            ini_path.write_text(f"[view]\nui_language = {code}\n", encoding="utf-8")
            pfc.Commander._find_ini_path = staticmethod(lambda path=ini_path: path)
            app = pfc.Commander(); app.withdraw(); app.update_idletasks()
            try:
                assert app.files_menu_button.cget("text") == expected[0]
                assert app.go_menu_button.cget("text") == expected[1]
                assert app.view_menu_button.cget("text") == expected[2]
                assert app.tools_menu_button.cget("text") == expected[3]
                assert app.versions_menu_button.cget("text") == expected[4]
                assert app.left_tabs.current().tree.heading("#0", "text").startswith(expected[5])
                assert app.language_menu.entrycget(0, "label") == "English"
                assert app.language_menu.entrycget(1, "label") == "繁體中文"
                title, body = app.version_series_notes("v0.11.x")
                assert expected[6] in title
                assert expected[7] in body
                missing_notes = app.version_series_notes("v9.9.x")[1]
                assert (missing_notes == "No release notes available.") == (code == "en")
            finally:
                app.close_app()
                app=None
                gc.collect()
    pfc.Commander._find_ini_path = original
    print("Localized GUI smoke check passed", flush=True)


if __name__ == "__main__":
    main()
