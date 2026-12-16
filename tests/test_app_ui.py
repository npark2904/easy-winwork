"""GUI 시험: 별도 프로세스(tests/ui_scenarios.py)에서 화면(offscreen)을 만들어 돌린다."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).with_name("ui_scenarios.py")


def run(name: str, timeout=180):
    r = subprocess.run([sys.executable, str(SCRIPT), name], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=timeout, stdin=subprocess.DEVNULL)
    assert r.returncode == 0 and ("OK " + name) in r.stdout, (r.stdout[-3000:] + "\n" + r.stderr[-3000:])


def test_render_demo_all_card_kinds_no_qml_errors():
    run("render")


def test_hostile_text_is_shown_as_text_and_sends_no_request():
    run("hostile_text")


def test_activity_line_shows_what_is_being_waited_for():
    run("activity")


def test_stream_history_readonly_and_delete():
    run("stream_history")


def test_precise_button_one_shot_and_model_stats():
    run("precise")


def test_stop_cancels_open_cards():
    run("stop")


def test_stop_while_connecting_does_not_send():
    run("stop_while_connecting")


def test_settings_saved_during_work_apply_after_it():
    run("settings_during_work")


def test_approve_card_reject_choices_and_new_content_button():
    run("approve_choices")


def test_progress_steps_end_after_cards_and_code_box_scrolls():
    run("progress_cards")


def test_code_card_shows_changes_and_numbered_options_become_buttons():
    run("code_changes")


def test_window_info_and_program_guides():
    run("guide_info")


def test_attach_same_window_twice_one_chip_and_skeleton():
    run("attach_twice")


def test_attachments_flow():
    run("attach")


def test_scanned_pdf_attachment_sends_page_images():
    run("attach_pdf")


def test_export_file_card_and_save_dialog():
    run("export")


@pytest.mark.mockapp
def test_pick_flow_with_real_worker():
    run("pick", 240)


def test_focus_marker_shown_and_hidden_by_tool_events():
    run("focus")


@pytest.mark.mockapp
def test_focus_marker_real_window_is_click_through_and_not_self_occluding():
    run("focus_real", 240)


@pytest.mark.mockapp
def test_browser_chips_show_web_or_screen_mode():
    run("window_mode")


def test_real_input_warning_bar_does_not_take_clicks_or_focus():
    run("input_warning")


def test_live_overlay_highlight_click_does_not_leak():
    run("overlay", 240)


def test_rules_dialog_add_edit_delete_search():
    run("rules_ui")


def test_map_editor_saves_learned_name_with_real_worker():
    run("map_editor", 240)


def test_auth_status_notice_and_settings_dialog():
    run("auth")


def test_web_open_dialog_and_attach_notice():
    run("web_open")


def test_browser_guide_connect_my_browser_flow():
    run("browser_guide")


def test_esc_stops_only_while_ai_is_working():
    run("esc_stop")


def test_setup_wizard_first_run_skip_and_new_required_step():
    run("wizard", 240)


def test_setup_wizard_cli_install_progress_error_cancel():
    run("wizard_cli")


def test_switching_ai_provider_changes_models_and_texts():
    run("provider_switch")


def test_multi_window_chips_popup_mention_and_closed_window():
    run("multi_window")


def test_window_picker_same_list_and_theme():
    run("window_picker")


def test_window_ask_card_plain_question_vertical_list():
    run("window_ask")


def test_conversation_remembers_its_windows_and_same_conversation_click_is_noop():
    run("conv_windows")


def test_window_picker_show_hidden_windows_only_while_checked():
    run("hidden_windows")


def test_real_window_watch_lists_open_windows():
    run("window_watch_real")


def test_convenience_features():
    run("convenience", timeout=240)


def test_edit_backup_view_copy_and_restore_button_states():
    run("edit_backup")
