import ast
import unittest
from pathlib import Path


MAIN_FILE = Path(__file__).resolve().parents[1] / "main.py"


class TransmitInterfaceRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = MAIN_FILE.read_text(encoding="utf-8")
        cls.tree = ast.parse(cls.source)

    def test_transmission_status_uses_provider_neutral_startup_text(self):
        transmitter_source = (MAIN_FILE.parent / "transmitter.py").read_text(encoding="utf-8")
        self.assertIn('"Preparing connections..."', transmitter_source)
        self.assertNotIn("Preparing the TXITY transmission connection", transmitter_source)
        self.assertIn("send_control_message_bounded", transmitter_source)
        self.assertIn('state": "ptt_off_requested"', transmitter_source)

    def test_connection_status_uses_plain_connected_label(self):
        client_source = (MAIN_FILE.parent / "txity_client.py").read_text(encoding="utf-8")
        self.assertNotIn("receiving live TXITY status", client_source)
        self.assertIn('"text": "Connected"', client_source)

    def test_drm_mode_has_no_experimental_or_support_copy(self):
        transmitter_source = (MAIN_FILE.parent / "transmitter.py").read_text(encoding="utf-8")
        self.assertNotIn("DRM [EXPERIMENTAL]", self.source)
        self.assertNotIn("DRM [EXPERIMENTAL]", transmitter_source)
        self.assertIn("Desktop audio loopback is unavailable with DRM", self.source)
        self.assertIn('"DRM": "DRM digital radio mode."', self.source)

    def test_drain_events_reschedules_before_processing_queued_events(self):
        drain_events = next(
            node for node in ast.walk(self.tree)
            if isinstance(node, ast.FunctionDef) and node.name == "drain_events"
        )
        after_calls = [
            node for node in ast.walk(drain_events)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "after"
        ]
        loops = [
            node for node in ast.walk(drain_events)
            if isinstance(node, ast.While)
        ]
        self.assertTrue(after_calls)
        self.assertTrue(loops)
        self.assertLess(min(node.lineno for node in after_calls), min(node.lineno for node in loops))

    def test_signal_mode_picker_shares_the_transmit_mode_variable(self):
        self.assertIn("tx_mode_display_var = tx_mode_var", self.source)
        self.assertNotIn("tx_mode_display_var = tk.StringVar(", self.source)

    def test_txity_status_is_scoped_to_the_active_txity_output(self):
        apply_status = next(
            node for node in ast.walk(self.tree)
            if isinstance(node, ast.FunctionDef) and node.name == "apply_status"
        )
        source = ast.get_source_segment(self.source, apply_status)
        self.assertIn('active_request.get("txity_enabled", True)', source)
        self.assertIn('not live_reconfigure_state["stopping"]', source)

    def test_worker_errors_write_diagnostics_and_show_native_dialogs(self):
        self.assertIn('filename="application-errors.log"', self.source)
        self.assertIn('messagebox.showerror("MultiV error"', self.source)
        self.assertIn('elif kind == "tx_worker_error":', self.source)
        self.assertIn('elif kind == "tx_error":', self.source)

    def test_drain_events_declares_frequency_retry_context_nonlocal(self):
        drain_events = next(
            node
            for node in ast.walk(self.tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name == "drain_events"
        )
        nonlocal_names = {
            name
            for node in ast.walk(drain_events)
            if isinstance(node, ast.Nonlocal)
            for name in node.names
        }
        self.assertIn("frequency_retry_context", nonlocal_names)

    def test_drm_metadata_card_is_inside_advanced_settings(self):
        metadata_assignment = next(
            node
            for node in ast.walk(self.tree)
            if isinstance(node, ast.Assign)
            and any(
                isinstance(target, ast.Name) and target.id == "drm_metadata_card"
                for target in node.targets
            )
        )
        call = metadata_assignment.value
        self.assertIsInstance(call, ast.Call)
        self.assertIsInstance(call.func, ast.Name)
        self.assertEqual(call.func.id, "make_card")
        self.assertIsInstance(call.args[0], ast.Name)
        self.assertEqual(call.args[0].id, "advanced_container")
        self.assertNotIn("drm_metadata_slot", self.source)


    def test_drm_metadata_identity_fields_are_not_locked(self):
        self.assertNotIn("lock_drm_preset_controls(drm_metadata_fields)", self.source)
        self.assertIn("lock_drm_preset_controls(drm_audio_fields)", self.source)

    def test_auto_cycle_ui_callback_is_defined_before_registration(self):
        definition = self.source.index("def update_auto_cycle_controls()")
        registration = self.source.index("command=update_auto_cycle_controls")
        self.assertLess(definition, registration)
        self.assertLess(
            registration,
            self.source.index("auto_cycle_minutes_spinbox = ttk.Spinbox"),
        )

    def test_auto_cycle_restarts_all_outputs_through_the_normal_stop_start_path(self):
        self.assertIn("tx_auto_cycle_enabled_var", self.source)
        self.assertIn("tx_auto_cycle_minutes_var", self.source)
        self.assertIn("auto_cycle_delay_ms(", self.source)
        self.assertIn('live_reconfigure_state["auto_cycle_restart"] = True', self.source)
        self.assertIn("transmitter.stop()", self.source)
        self.assertIn("start_pending_live_reconfigure()", self.source)
        self.assertIn('if state == "transmitting":', self.source)
        self.assertIn('"auto_cycle_enabled": tx_auto_cycle_enabled_var.get()', self.source)
        self.assertIn('"auto_cycle_minutes": tx_auto_cycle_minutes_var.get()', self.source)

    def test_simtx_live_telemetry_is_rendered_in_the_output_card(self):
        self.assertIn('simtx_telemetry_status_var = tk.StringVar(root, "")', self.source)
        self.assertIn('variable=simtx_telemetry_status_var', self.source)
        self.assertIn('elif kind == "tx_simtx_telemetry":', self.source)
        self.assertIn('telemetry.get("forward_power_watts"', self.source)
        self.assertIn('telemetry.get("vswr"', self.source)
        self.assertIn('telemetry.get("buffer_seconds"', self.source)
        self.assertIn('telemetry.get("finals_temperature_c"', self.source)

    def test_simtx_telemetry_is_cleared_on_disconnect_and_account_errors(self):
        for event_name in (
            "simtx_signed_out",
            "simtx_cancelled",
            "simtx_error",
        ):
            self.assertIn(f'elif kind == "{event_name}":', self.source)
        self.assertIn('simtx_telemetry_status_var.set("")', self.source)
        self.assertIn('simtx_output_status_var.set("Not connected")', self.source)

    def test_topbar_has_no_txity_dropdown_button(self):
        # The station-directory context menu is allowed; only a dedicated
        # TXITY dropdown button in the top bar is prohibited.
        self.assertNotIn('ttk.Menubutton(topbar, text="TXITY', self.source)

    def test_scroll_coalesces_wheel_events_without_forcing_redraws(self):
        self.assertIn("SCROLL_UNIT_PIXELS = 1", self.source)
        self.assertIn("SCROLL_FRAME_INTERVAL_MS = 16", self.source)
        scroll_handler = next(
            node
            for node in ast.walk(self.tree)
            if isinstance(node, ast.FunctionDef)
            and node.name == "scroll_active_canvas"
        )
        handler_calls = {
            node.func.attr
            for node in ast.walk(scroll_handler)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        }
        self.assertIn("after", handler_calls)
        self.assertNotIn("yview_scroll", handler_calls)
        self.assertNotIn("update_idletasks", handler_calls)

        apply_scroll = next(
            node
            for node in ast.walk(self.tree)
            if isinstance(node, ast.FunctionDef)
            and node.name == "apply_pending_scroll"
        )
        apply_calls = {
            node.func.attr
            for node in ast.walk(apply_scroll)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        }
        self.assertIn("yview_scroll", apply_calls)

    def test_start_stop_button_stays_in_transmit_header(self):
        assignment = next(
            node
            for node in ast.walk(self.tree)
            if isinstance(node, ast.Assign)
            and any(
                isinstance(target, ast.Name) and target.id == "tx_transmit_button"
                for target in node.targets
            )
            and isinstance(node.value, ast.Call)
            and isinstance(node.value.func, ast.Name)
            and node.value.func.id == "make_button"
        )
        self.assertIsInstance(assignment.value.args[0], ast.Name)
        self.assertEqual(assignment.value.args[0].id, "hero")


    def test_transmit_status_is_next_to_start_stop_button(self):
        labels = [
            node
            for node in ast.walk(self.tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "make_label"
        ]
        status_labels = [
            node for node in labels
            if any(
                keyword.arg == "variable"
                and isinstance(keyword.value, ast.Name)
                and keyword.value.id == "tx_status_var"
                for keyword in node.keywords
            )
        ]
        self.assertTrue(status_labels)
        self.assertTrue(
            any(
                node.args
                and isinstance(node.args[0], ast.Name)
                and node.args[0].id == "hero"
                for node in status_labels
            )
        )
        self.assertNotIn("status_card = make_card(page", self.source)

    def test_live_reconfigure_is_debounced_and_restarts_active_transmission(self):
        self.assertIn("def schedule_live_reconfigure(", self.source)
        self.assertIn("root.after(\n                900,\n                apply_live_reconfigure,", self.source)
        self.assertIn("transmitter.stop()", self.source)
        self.assertIn("start_pending_live_reconfigure()", self.source)
        self.assertIn("def build_transmission_request()", self.source)

    def test_every_transmit_setting_is_watched_for_live_changes(self):
        self.assertIn(
            'setting_variable.trace_add("write", schedule_live_reconfigure)',
            self.source,
        )
        self.assertIn(
            'variable.trace_add("write", schedule_live_reconfigure)',
            self.source,
        )
        self.assertIn(
            'tx_audio_source_var',
            self.source,
        )
        self.assertIn(
            'tx_drm_service_label_var',
            self.source,
        )

    def test_drm_progress_indicator_is_attached_to_signal_card(self):
        assignment = next(
            node
            for node in ast.walk(self.tree)
            if isinstance(node, ast.Assign)
            and any(
                isinstance(target, ast.Name) and target.id == "drm_progressbar"
                for target in node.targets
            )
        )
        call = assignment.value
        self.assertIsInstance(call, ast.Call)
        self.assertIsInstance(call.func, ast.Attribute)
        self.assertEqual(call.func.attr, "Progressbar")
        self.assertIsInstance(call.func.value, ast.Name)
        self.assertEqual(call.func.value.id, "ttk")
        self.assertIsInstance(call.args[0], ast.Name)
        self.assertEqual(call.args[0].id, "signal_card")

    def test_icecast_destination_management_is_available_on_transmit_page(self):
        self.assertIn('icecast_card = make_card(page, padding=16)', self.source)
        self.assertIn('"Output destinations"', self.source)
        self.assertIn('txity_output_body = create_output_provider_row(', self.source)
        self.assertIn('icecast_output_body = create_output_provider_row(', self.source)
        self.assertIn('"<ButtonPress-1>"', self.source)
        self.assertIn('"<B1-Motion>"', self.source)
        self.assertIn('"<ButtonRelease-1>"', self.source)
        self.assertIn("drag_output_provider", self.source)
        self.assertNotIn("output_row_menus", self.source)
        self.assertIn('output_order', self.source)
        self.assertIn('"Remote Icecast servers"', self.source)
        self.assertIn('"Audio input"', self.source)
        self.assertIn('def edit_icecast_destination(', self.source)
        self.assertIn('def add_icecast_destination(', self.source)
        self.assertIn('def remove_selected_icecast_destination(', self.source)
        self.assertIn('tx_icecast_bitrate_var', self.source)
        self.assertIn('schedule_live_reconfigure()', self.source)

    def test_audio_input_is_reordered_before_output_card_as_a_sibling(self):
        reorder_calls = [
            node
            for node in ast.walk(self.tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "pack_configure"
        ]
        self.assertTrue(
            any(
                isinstance(node.func.value, ast.Name)
                and node.func.value.id == "audio_card"
                and any(
                    keyword.arg == "before"
                    and isinstance(keyword.value, ast.Name)
                    and keyword.value.id == "icecast_card"
                    for keyword in node.keywords
                )
                for node in reorder_calls
            )
        )
        self.assertFalse(
            any(
                isinstance(node.func.value, ast.Name)
                and node.func.value.id == "icecast_card"
                and any(
                    keyword.arg == "before"
                    and isinstance(keyword.value, ast.Name)
                    and keyword.value.id == "station_card"
                    for keyword in node.keywords
                )
                for node in reorder_calls
            )
        )

    def test_txity_configuration_is_inside_its_collapsible_row(self):
        self.assertIn("station_card = make_card(txity_output_body, padding=16)", self.source)
        self.assertIn("signal_card = make_card(txity_output_body, padding=16)", self.source)
        self.assertIn("advanced_container = ttk.Frame(txity_output_body)", self.source)
        self.assertIn("cw_card = make_card(txity_output_body, padding=16)", self.source)
        self.assertIn("connect_card = make_card(txity_output_body, padding=16)", self.source)
        self.assertIn("audio_card = make_card(page, padding=16)", self.source)

    def test_provider_toggles_are_independent_and_persisted(self):
        self.assertIn("txity_output_enabled_var", self.source)
        self.assertIn("icecast_output_enabled_var", self.source)
        self.assertIn('"txity_output_enabled": txity_output_enabled_var.get()', self.source)
        self.assertIn('"icecast_output_enabled": icecast_output_enabled_var.get()', self.source)
        self.assertIn('txity_enabled=request["txity_enabled"]', self.source)
        self.assertIn('txity_auth_warning = txity_enabled and not discord_authenticated', self.source)
        self.assertIn('if simtx_enabled or selected_icecast_destinations or built_in_server_enabled:', self.source)
        self.assertNotIn('if txity_output_enabled_var.get() and not discord_authenticated and not has_configured_icecast_output():', self.source)
        self.assertNotIn('page not in {"discord", "settings", "transmit"}', self.source)

    def test_first_run_provider_setup_is_optional_and_persisted(self):
        self.assertIn('setup_completed = saved_bool("setup_completed", bool(saved_tx_settings))', self.source)
        self.assertIn('def complete_setup(*, skip: bool = False) -> None:', self.source)
        self.assertIn('setup_txity_provider_var', self.source)
        self.assertIn('setup_simtx_provider_var', self.source)
        self.assertIn('setup_icecast_provider_var', self.source)
        self.assertIn('"You can change this anytime after setup!"', self.source)
        self.assertIn('lambda: complete_setup(skip=True)', self.source)
        self.assertIn('"setup_providers": list(setup_provider_preferences)', self.source)
        self.assertIn('current_page = "transmit" if setup_completed else "gate"', self.source)

    def test_signing_out_of_txity_keeps_other_outputs_active(self):
        disconnect = next(
            node for node in ast.walk(self.tree)
            if isinstance(node, ast.FunctionDef) and node.name == "disconnect_discord"
        )
        source = ast.get_source_segment(self.source, disconnect)
        self.assertLess(
            source.index('active_request = live_reconfigure_state.get("active_request")'),
            source.index('live_reconfigure_state["active_request"] = None'),
        )
        self.assertIn('and active_request.get("txity_enabled")', source)

    def test_first_start_does_not_open_txity_browser_without_saved_token(self):
        self.assertIn("auth_token_path().is_file()", self.source)
        self.assertIn("auth_token_path().is_file()", self.source)
        self.assertIn(
            'os.environ.get("MULTIV_DISABLE_BROWSER_RESTORE") != "1"',
            self.source,
        )
        self.assertIn("auth_manager.restore_session()", self.source)
        self.assertIn("TXITY sign-in is optional.", self.source)

    def test_transmit_config_requires_discord_only_for_selected_txity(self):
        self.assertIn(
            'require_auth=bool(',
            self.source,
        )
        self.assertIn(
            'txity_output_enabled_var.get() and discord_authenticated',
            self.source,
        )
        self.assertIn(
            'client.auth_token if txity_output_enabled_var.get() else ""',
            self.source,
        )

    def test_browser_transmit_controls_do_not_require_discord_authentication(self):
        poll = next(
            node for node in ast.walk(self.tree)
            if isinstance(node, ast.FunctionDef) and node.name == "poll_web_gui_commands"
        )
        source = ast.get_source_segment(self.source, poll)
        self.assertIn('if action == "start":', source)
        self.assertIn("toggle_transmission()", source)
        self.assertNotIn("discord_authenticated", source)
        self.assertNotIn("has_configured_icecast_output", source)

    def test_public_station_directory_does_not_require_txity_authentication(self):
        refresh = next(
            node for node in ast.walk(self.tree)
            if isinstance(node, ast.FunctionDef) and node.name == "refresh_station_list"
        )
        source = ast.get_source_segment(self.source, refresh)
        self.assertIn("client.refresh_stations()", source)
        self.assertNotIn("discord_authenticated", source)

    def test_builtin_icecast_supports_codec_selection(self):
        self.assertIn('tx_icecast_server_format_var', self.source)
        self.assertIn('"audio_format": selected_server_format', self.source)
        self.assertIn('"bitrate_kbps": built_in_server_bitrate', self.source)
        self.assertIn('("ogg_opus", "ogg_vorbis", "aac_plus", "ogg_flac", "mp3")', self.source)
        self.assertIn('"Bitrate (kbps)"', self.source)

    def test_embedded_icecast_server_settings_are_saved_and_passed_to_transmitter(self):
        for setting in (
            "tx_icecast_server_enabled_var",
            "tx_icecast_server_port_var",
            "tx_icecast_server_mount_var",
            "tx_icecast_server_password_var",
            "tx_icecast_server_max_listeners_var",
        ):
            self.assertIn(setting, self.source)
        self.assertIn('icecast_server_settings=request["icecast_server_settings"]', self.source)
        self.assertIn('icecast_server_settings', self.source)

    def test_icecast_destination_editor_has_per_output_format_and_bitrate(self):
        self.assertIn('available_icecast_formats()', self.source)
        self.assertIn('"Audio format"', self.source)
        self.assertIn('"Bitrate (kbps)"', self.source)
        self.assertIn('"format": format_labels.get(format_var.get(), "mp3")', self.source)
        self.assertIn('"bitrate": bitrate_var.get()', self.source)

    def test_icecast_connection_events_update_destination_status(self):
        self.assertIn('elif kind == "tx_icecast_state":', self.source)
        self.assertIn('tx_icecast_states[destination_name] = destination_state', self.source)
        self.assertIn('tx_icecast_status_var.set(destination_text)', self.source)

    def test_advanced_signal_controls_use_collapsed_container(self):
        assignments = {}
        for node in ast.walk(self.tree):
            if not isinstance(node, ast.Assign):
                continue
            for target in node.targets:
                if isinstance(target, ast.Name):
                    assignments[target.id] = node.value

        for card_name in ("fade_card", "audio_filter_card"):
            with self.subTest(card=card_name):
                call = assignments[card_name]
                self.assertIsInstance(call, ast.Call)
                self.assertEqual(call.func.id, "make_card")
                self.assertEqual(call.args[0].id, "advanced_container")

        self.assertIn('advanced_toggle.pack(anchor="w"', self.source)
        self.assertIn('advanced_container.pack(fill="x", before=cw_card', self.source)


    def test_station_directory_is_in_the_txity_menu(self):
        self.assertIn('def open_station_directory()', self.source)
        self.assertIn('txity_menu_items.add_command(', self.source)
        self.assertIn('label="Station directory"', self.source)
        self.assertNotIn('("Stations", "stations")', self.source)
        self.assertNotIn('elif current_page == "stations":', self.source)

    def test_scroll_canvas_updates_viewport_width_separately_from_content_region(self):
        start = self.source.index("def create_scrollable_page(")
        end = self.source.index("def show_stations(", start)
        helper = self.source[start:end]
        self.assertIn("if event is not None and event.widget is canvas:", helper)
        self.assertIn("canvas.itemconfigure(window_id, width=width)", helper)
        self.assertIn("bounds != last_scrollregion", helper)
        self.assertNotIn("canvas.itemconfigure(window_id, width=canvas.winfo_width())", helper)

    def test_canvas_scroll_is_applied_without_idle_queue(self):
        self.assertIn('canvas.yview_scroll(units, "units")', self.source)
        self.assertNotIn('root.after_idle(flush_pending_scroll)', self.source)
        self.assertIn('yscrollincrement=SCROLL_UNIT_PIXELS', self.source)

    def test_main_pages_are_prebuilt_and_geometry_is_computed_before_navigation(self):
        self.assertIn('for page_name in ("gate", "transmit", "discord", "settings", "station_detail")', self.source)
        for page_name in ("gate", "transmit", "discord", "settings", "station_detail"):
            self.assertIn(f'page_frames["{page_name}"].update_idletasks()', self.source)
        self.assertIn('show_transmit(page_frames["transmit"])', self.source)
        self.assertIn('frame.pack_forget()', self.source)
        self.assertIn('("Accounts", "discord")', self.source)

    def test_transmit_settings_use_application_data_folder(self):
        self.assertIn('return app_data_path("transmit-settings.json")', self.source)


    def test_icecast_state_events_refresh_list_through_registered_callback(self):
        drain_events = next(
            node for node in ast.walk(self.tree)
            if isinstance(node, ast.FunctionDef) and node.name == "drain_events"
        )
        drain_source = ast.get_source_segment(self.source, drain_events)
        self.assertIn("if icecast_ui_refresh_callback is not None:", drain_source)
        self.assertIn("icecast_ui_refresh_callback()", drain_source)
        self.assertNotIn("refresh_icecast_list()", drain_source)

        show_transmit = next(
            node for node in ast.walk(self.tree)
            if isinstance(node, ast.FunctionDef) and node.name == "show_transmit"
        )
        nonlocal_names = {
            name
            for node in ast.walk(show_transmit)
            if isinstance(node, ast.Nonlocal)
            for name in node.names
        }
        self.assertIn("icecast_ui_refresh_callback", nonlocal_names)
        self.assertTrue(
            any(
                isinstance(node, ast.Assign)
                and any(
                    isinstance(target, ast.Name)
                    and target.id == "icecast_ui_refresh_callback"
                    for target in node.targets
                )
                and isinstance(node.value, ast.Name)
                and node.value.id == "refresh_icecast_list"
                for node in ast.walk(show_transmit)
            )
        )


    def test_simtx_output_checkbox_is_disabled_without_an_account(self):
        self.assertIn('simtx_widgets["output_toggle"] = enabled_toggle', self.source)
        self.assertIn('output_toggle.configure(state="normal" if connected else "disabled")', self.source)
        self.assertIn('if not connected and simtx_output_enabled_var.get():', self.source)

    def test_txity_live_status_stays_visible_in_every_signal_mode(self):
        self.assertIn("source_values = base_sources", self.source)
        self.assertNotIn("base_sources[:-1]", self.source)
        self.assertIn(
            'config["mode"] == "CW" and selected_audio_source == "TXITY Live Status"',
            self.source,
        )
        self.assertIn(
            'if config.get("_txitpyMode") == "DRM" and audio_source == "txity_status":',
            self.source,
        )

    def test_txity_status_requests_are_paced_and_back_off_on_failures(self):
        transmitter_source = (MAIN_FILE.parent / "transmitter.py").read_text(encoding="utf-8")
        self.assertIn("TXITY_STATUS_TTS_REQUEST_INTERVAL_SECONDS = 1.5", transmitter_source)
        self.assertIn("enumerate(announcements)", transmitter_source)
        self.assertIn("self._stop_event.wait(", transmitter_source)
        self.assertIn('base_delay = 60.0 if status_code == 429 else 15.0', transmitter_source)
        self.assertIn("Retry-After", transmitter_source)

    def test_txity_live_status_uses_a_bounded_temp_audio_queue_and_cycle_barrier(self):
        transmitter_source = (MAIN_FILE.parent / "transmitter.py").read_text(encoding="utf-8")
        live_status_source = (MAIN_FILE.parent / "txity_live_status.py").read_text(encoding="utf-8")
        self.assertIn("TXITY_STATUS_CACHE_SIZE = 10", transmitter_source)
        self.assertIn("TXITY_STATUS_INITIAL_PREFETCH = 1", transmitter_source)
        self.assertIn("TXITY_STATUS_AUDIO_QUEUE_FRAMES = 1_024", transmitter_source)
        self.assertIn("TXITY_STATUS_PREROLL_FRAMES = 96", transmitter_source)
        self.assertIn('if selected_source == "txity_status" and not drm_mode', transmitter_source)
        self.assertIn('elif audio_source == "txity_status":', transmitter_source)
        self.assertIn("playlist_frame_wait_seconds(", transmitter_source)
        self.assertIn("batch_live_status_announcements(", transmitter_source)
        self.assertIn("status_cache.put(", transmitter_source)
        self.assertIn("status_cycle_end_marker", transmitter_source)
        self.assertIn("wait_for_cycle_playback()", transmitter_source)
        self.assertIn("TemporaryAudioQueue", live_status_source)
        self.assertIn("PROPAGATION_TEST_ANNOUNCEMENT", live_status_source)
        self.assertIn("build_propagation_test_wav", live_status_source)
        self.assertIn("current_propagation_slot()", transmitter_source)

    def test_txity_live_status_is_a_supported_audio_source(self):

        self.assertIn('"TXITY Live Status"', self.source)
        self.assertIn('"TXITY Live Status": "txity_status"', self.source)
        transmitter_source = (MAIN_FILE.parent / "transmitter.py").read_text(encoding="utf-8")
        self.assertIn('"txity_status"', transmitter_source)
        self.assertIn("def start_live_status_worker()", transmitter_source)
        self.assertIn("audio_data = synthesize_oddcast_audio(speech_text)", transmitter_source)



if __name__ == "__main__":
    unittest.main()
