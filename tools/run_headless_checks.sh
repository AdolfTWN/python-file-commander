#!/usr/bin/env sh
# Run the complete non-interactive validation suite on a Linux CI or server host.
set -eu

project_root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$project_root"

command -v xvfb-run >/dev/null 2>&1 || {
    echo "xvfb-run is required; install the xvfb package first." >&2
    exit 1
}

# Default entry point records timings and compares equivalent previous runs.
# The declarations below remain the authoritative test inventory read by the
# runner; exec prevents them from being run a second time by this shell.
exec python3 tools/pfc_workflow.py auto-test --profile full --jobs 2 "$@"

python3 -m unittest discover -s tests -v
xvfb-run -a python3 tools/document_open_check.py
xvfb-run -a python3 tools/document_open_check.py pfc
xvfb-run -a python3 tools/mx_mouse_check.py
xvfb-run -a python3 tools/mx_mouse_check.py pfc
xvfb-run -a python3 tools/outlook_hotkeys_check.py
xvfb-run -a python3 tools/outlook_hotkeys_check.py pfc
xvfb-run -a python3 tools/control_indicator_check.py
xvfb-run -a python3 tools/control_indicator_check.py pfc
xvfb-run -a python3 tools/diagnostic_causes_check.py
xvfb-run -a python3 tools/diagnostic_causes_check.py pfc
xvfb-run -a python3 tools/preview_visibility_check.py
xvfb-run -a python3 tools/preview_visibility_check.py pfc
xvfb-run -a python3 tools/folder_enumeration_check.py
xvfb-run -a python3 tools/folder_enumeration_check.py pfc
xvfb-run -a python3 tools/filesystem_boundary_check.py
xvfb-run -a python3 tools/filesystem_boundary_check.py pfc
xvfb-run -a python3 tools/gdi_lifetime_check.py
xvfb-run -a python3 tools/flow_lifetime_check.py
xvfb-run -a python3 tools/flow_lifetime_check.py pfc
xvfb-run -a python3 tools/settings_reentry_check.py
xvfb-run -a python3 tools/settings_reentry_check.py pfc
xvfb-run -a python3 tools/settings_diagnostics_check.py
xvfb-run -a python3 tools/settings_diagnostics_check.py pfc
xvfb-run -a python3 tools/folder_latency_check.py
xvfb-run -a python3 tools/folder_latency_check.py pfc
xvfb-run -a python3 tools/responsive_work_check.py
xvfb-run -a python3 tools/responsive_work_check.py pfc
xvfb-run -a python3 tools/search_worker_lifetime_check.py
xvfb-run -a python3 tools/search_worker_lifetime_check.py pfc
xvfb-run -a python3 tools/search_progress_check.py
xvfb-run -a python3 tools/search_progress_check.py pfc
xvfb-run -a python3 tools/space_worker_check.py
xvfb-run -a python3 tools/space_worker_check.py pfc
xvfb-run -a python3 tools/space_lifetime_check.py
xvfb-run -a python3 tools/space_lifetime_check.py pfc
xvfb-run -a python3 tools/tk_ownership_check.py
xvfb-run -a python3 tools/tk_ownership_check.py pfc
xvfb-run -a python3 tools/startup_registry_check.py
xvfb-run -a python3 tools/startup_registry_check.py pfc
xvfb-run -a python3 tools/native_crash_check.py
xvfb-run -a python3 tools/native_crash_check.py pfc
xvfb-run -a python3 tools/architecture_check.py
xvfb-run -a python3 tools/architecture_check.py pfc
xvfb-run -a python3 tools/reliability_check.py
xvfb-run -a python3 tools/reliability_check.py pfc
xvfb-run -a python3 tools/control_scaling_check.py
xvfb-run -a python3 tools/control_scaling_check.py pfc
xvfb-run -a python3 tools/review_compare_check.py
xvfb-run -a python3 tools/review_compare_check.py pfc
xvfb-run -a python3 tools/compact_chrome_check.py
xvfb-run -a python3 tools/compact_chrome_check.py pfc
xvfb-run -a python3 tools/compact_tasks_check.py
xvfb-run -a python3 tools/compact_tasks_check.py pfc
xvfb-run -a python3 tools/deep_tasks_check.py
xvfb-run -a python3 tools/deep_tasks_check.py pfc
xvfb-run -a python3 tools/surface_walkthrough_check.py
xvfb-run -a python3 tools/surface_walkthrough_check.py pfc
xvfb-run -a python3 tools/settings_readability_groups_check.py
xvfb-run -a python3 tools/settings_readability_groups_check.py pfc
xvfb-run -a python3 tools/interaction_layout_check.py
xvfb-run -a python3 tools/interaction_layout_check.py pfc
xvfb-run -a python3 tools/tooltip_check.py
xvfb-run -a python3 tools/tooltip_check.py pfc
xvfb-run -a python3 tools/markdown_workspace_check.py
xvfb-run -a python3 tools/markdown_workspace_check.py pfc
xvfb-run -a python3 tools/render_formats_check.py
xvfb-run -a python3 tools/render_formats_check.py pfc
xvfb-run -a python3 tools/structure_search_check.py
xvfb-run -a python3 tools/structure_search_check.py pfc
xvfb-run -a python3 tools/structure_matches_check.py
xvfb-run -a python3 tools/structure_matches_check.py pfc
xvfb-run -a python3 tools/structure_wrap_check.py
xvfb-run -a python3 tools/structure_wrap_check.py pfc
xvfb-run -a python3 tools/structure_expand_check.py
xvfb-run -a python3 tools/structure_expand_check.py pfc
xvfb-run -a python3 tools/render_reliability_check.py
xvfb-run -a python3 tools/render_reliability_check.py pfc
xvfb-run -a python3 tools/vcs_actions_check.py
xvfb-run -a python3 tools/vcs_actions_check.py pfc
xvfb-run -a python3 tools/folder_icon_check.py
xvfb-run -a python3 tools/folder_icon_check.py pfc
xvfb-run -a python3 tools/workflow_features_check.py
xvfb-run -a python3 tools/workflow_features_check.py pfc
xvfb-run -a python3 tools/settings_check.py
xvfb-run -a python3 tools/settings_check.py pfc
xvfb-run -a python3 tools/settings_previews_check.py
xvfb-run -a python3 tools/settings_previews_check.py pfc
xvfb-run -a python3 tools/settings_layout_check.py
xvfb-run -a python3 tools/settings_layout_check.py pfc
xvfb-run -a python3 tools/search_visibility_check.py
xvfb-run -a python3 tools/search_visibility_check.py pfc
xvfb-run -a python3 tools/window_visibility_check.py
xvfb-run -a python3 tools/window_visibility_check.py pfc
xvfb-run -a python3 tools/gui_smoke_check.py
xvfb-run -a python3 tools/header_popup_check.py
xvfb-run -a python3 tools/nested_menu_check.py
xvfb-run -a python3 tools/nested_menu_check.py pfc
xvfb-run -a python3 tools/column_menu_check.py
xvfb-run -a python3 tools/column_menu_check.py pfc
xvfb-run -a python3 tools/context_settings_check.py
xvfb-run -a python3 tools/context_settings_check.py pfc
xvfb-run -a python3 tools/single_panel_check.py
xvfb-run -a python3 tools/single_panel_check.py pfc
xvfb-run -a python3 tools/folder_lines_check.py
xvfb-run -a python3 tools/folder_lines_check.py pfc
xvfb-run -a python3 tools/folder_expand_check.py
xvfb-run -a python3 tools/folder_expand_check.py pfc
xvfb-run -a python3 tools/folder_double_click_check.py
xvfb-run -a python3 tools/folder_double_click_check.py pfc
xvfb-run -a python3 tools/folder_sticky_check.py
xvfb-run -a python3 tools/folder_sticky_check.py pfc
xvfb-run -a python3 tools/folder_scroll_check.py
xvfb-run -a python3 tools/folder_scroll_check.py pfc
xvfb-run -a python3 tools/folder_navigation_check.py
xvfb-run -a python3 tools/folder_navigation_check.py pfc
xvfb-run -a python3 tools/folder_startup_check.py
xvfb-run -a python3 tools/folder_startup_check.py pfc
xvfb-run -a python3 tools/folder_hierarchy_check.py
xvfb-run -a python3 tools/folder_hierarchy_check.py pfc
xvfb-run -a python3 tools/folder_leaf_check.py
xvfb-run -a python3 tools/folder_leaf_check.py pfc
xvfb-run -a python3 tools/markdown_preview_check.py
xvfb-run -a python3 tools/preview_tabs_check.py
xvfb-run -a python3 tools/preview_tabs_check.py pfc
xvfb-run -a python3 tools/markdown_preview_check.py pfc
xvfb-run -a python3 tools/markdown_reading_check.py
xvfb-run -a python3 tools/markdown_reading_check.py pfc
xvfb-run -a python3 tools/cloud_overlay_check.py
xvfb-run -a python3 tools/cloud_overlay_check.py pfc
xvfb-run -a python3 tools/tab_panel_drag_check.py
xvfb-run -a python3 tools/tab_lock_check.py
xvfb-run -a python3 tools/tab_lock_check.py pfc
xvfb-run -a python3 tools/drag_refresh_check.py
xvfb-run -a python3 tools/drag_refresh_check.py pfc
xvfb-run -a python3 tools/search_archive_check.py
xvfb-run -a python3 tools/search_archive_check.py pfc
xvfb-run -a python3 tools/search_results_check.py
xvfb-run -a python3 tools/search_results_check.py pfc
xvfb-run -a python3 tools/ux_walkthrough_check.py
xvfb-run -a python3 tools/ux_walkthrough_check.py pfc
xvfb-run -a python3 tools/path_navigation_check.py
xvfb-run -a python3 tools/path_navigation_check.py pfc
xvfb-run -a python3 tools/archive_exit_check.py
xvfb-run -a python3 tools/archive_exit_check.py pfc
xvfb-run -a python3 tools/zoom_check.py
xvfb-run -a python3 tools/zoom_check.py pfc
xvfb-run -a python3 tools/laptop_layout_check.py
xvfb-run -a python3 tools/laptop_layout_check.py pfc
xvfb-run -a python3 tools/screen_transition_check.py
xvfb-run -a python3 tools/screen_transition_check.py pfc
xvfb-run -a python3 tools/column_layout_check.py
xvfb-run -a python3 tools/column_layout_check.py pfc
xvfb-run -a python3 tools/move_recovery_check.py
xvfb-run -a python3 tools/move_recovery_check.py pfc
xvfb-run -a python3 tools/operation_soak_check.py
xvfb-run -a python3 tools/operation_soak_check.py pfc
xvfb-run -a python3 tools/interaction_soak_check.py
xvfb-run -a python3 tools/interaction_soak_check.py pfc
xvfb-run -a python3 tools/soak_diagnostics_check.py
xvfb-run -a python3 tools/soak_diagnostics_check.py pfc
xvfb-run -a python3 tools/dialog_lifecycle_check.py
xvfb-run -a python3 tools/dialog_lifecycle_check.py pfc
xvfb-run -a python3 tools/early_close_check.py
xvfb-run -a python3 tools/early_close_check.py pfc
xvfb-run -a python3 tools/tcl_diagnostics_check.py
xvfb-run -a python3 tools/tcl_diagnostics_check.py pfc
xvfb-run -a python3 tools/pathbar_check.py
xvfb-run -a python3 tools/pathbar_check.py pfc
xvfb-run -a python3 tools/pathbar_resume_check.py
xvfb-run -a python3 tools/pathbar_resume_check.py pfc
xvfb-run -a python3 tools/homeprefix_check.py
xvfb-run -a python3 tools/homeprefix_check.py pfc
xvfb-run -a python3 tools/home_icon_check.py
xvfb-run -a python3 tools/home_icon_check.py pfc
xvfb-run -a python3 tools/marquee_check.py
xvfb-run -a python3 tools/marquee_check.py pfc
xvfb-run -a python3 tools/size_column_check.py
xvfb-run -a python3 tools/size_column_check.py pfc
xvfb-run -a python3 tools/vcs_gui_check.py "$project_root"

echo "All headless checks passed."
