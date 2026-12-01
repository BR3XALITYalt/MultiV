import ast
import os
import sys
import tempfile
import tomllib
import unittest
from unittest import mock
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from drm_support import (
    DECDRM_COMMIT,
    DECDRM_VERSION,
    DRM_PLAYLIST_EXTENSIONS,
    DRM_LANGUAGES,
    DRM_PROGRAMME_TYPES,
    DRM_AUDIO_CODECS,
    DRM_INTERLEAVING_OPTIONS,
    DRM_MSC_MODES,
    DRM_QUALITY_PROFILES,
    drm_quality_profile_settings,
    VISUAL_STUDIO_BUILD_TOOLS_LABEL,
    VISUAL_STUDIO_BUILD_TOOLS_URL,
    VISUAL_STUDIO_WORKLOAD,
    _visual_studio_build_tools_command,
    _visual_studio_cmake_generator_for_version,
    _clear_stale_opus_cmake_builds,
    _rustup_linux_target,
    LocalDRMPlaylistServer,
    ICY_METADATA_INTERVAL,
    _patch_decdrm_output_validation,
    _run_command,
    write_drm_station_config,
)


class DRMConfigurationTests(unittest.TestCase):
    def test_rustup_linux_target_supports_common_desktop_architectures(self):
        with mock.patch("drm_support.platform.machine", return_value="x86_64"):
            self.assertEqual(_rustup_linux_target(), "x86_64-unknown-linux-gnu")
        with mock.patch("drm_support.platform.machine", return_value="aarch64"):
            self.assertEqual(_rustup_linux_target(), "aarch64-unknown-linux-gnu")
        with mock.patch("drm_support.platform.machine", return_value="i686"):
            self.assertEqual(_rustup_linux_target(), "i686-unknown-linux-gnu")

    def test_rustup_linux_target_rejects_unknown_architecture(self):
        with mock.patch("drm_support.platform.machine", return_value="mips64"):
            with self.assertRaisesRegex(RuntimeError, "not configured"):
                _rustup_linux_target()

    def test_build_command_streams_output_to_progress_callback(self):
        updates = []
        output = _run_command(
            [
                sys.executable,
                "-c",
                "print('Compiling station encoder'); print('Finished release build')",
            ],
            on_log=updates.append,
        )

        self.assertEqual(
            updates,
            ["Compiling station encoder", "Finished release build"],
        )
        self.assertIn("Finished release build", output)

    def test_run_command_passes_the_requested_build_environment(self):
        environment = os.environ.copy()
        environment["TXITPY_TEST_CMAKE_GENERATOR"] = "Visual Studio 17 2022"
        output = _run_command(
            [
                sys.executable,
                "-c",
                "import os; print(os.environ['TXITPY_TEST_CMAKE_GENERATOR'])",
            ],
            env=environment,
        )
        self.assertEqual(output, "Visual Studio 17 2022")

    def test_cmake_generator_matches_the_installed_visual_studio_version(self):
        self.assertEqual(
            _visual_studio_cmake_generator_for_version("17.11.5.0"),
            "Visual Studio 17 2022",
        )
        self.assertEqual(
            _visual_studio_cmake_generator_for_version("18.0.0.0"),
            "Visual Studio 18 2026",
        )
        self.assertEqual(
            _visual_studio_cmake_generator_for_version("16.11.47.0"),
            "Visual Studio 16 2019",
        )
        self.assertIsNone(_visual_studio_cmake_generator_for_version("19.0.0.0"))
        self.assertIsNone(_visual_studio_cmake_generator_for_version("unknown"))

    def test_stale_opus_cmake_cache_is_removed_when_generator_changes(self):
        with tempfile.TemporaryDirectory() as folder:
            build_root = Path(folder) / "target" / "release" / "build"
            build_directory = (
                build_root
                / "decdrm-opus-sys-example"
                / "out"
                / "build"
            )
            build_directory.mkdir(parents=True)
            cache = build_directory / "CMakeCache.txt"
            cache.write_text(
                "CMAKE_GENERATOR:INTERNAL=Visual Studio 18 2026\n",
                encoding="utf-8",
            )
            retained_file = build_directory.parent / "important.txt"
            retained_file.write_text("keep", encoding="utf-8")

            removed = _clear_stale_opus_cmake_builds(
                build_root,
                "Visual Studio 17 2022",
            )

            self.assertEqual(removed, 1)
            self.assertFalse(build_directory.exists())
            self.assertEqual(retained_file.read_text(encoding="utf-8"), "keep")

    def test_matching_opus_cmake_cache_is_preserved(self):
        with tempfile.TemporaryDirectory() as folder:
            build_root = Path(folder) / "target" / "release" / "build"
            build_directory = (
                build_root
                / "decdrm-opus-sys-example"
                / "out"
                / "build"
            )
            build_directory.mkdir(parents=True)
            cache = build_directory / "CMakeCache.txt"
            cache.write_text(
                "CMAKE_GENERATOR:INTERNAL=Visual Studio 17 2022\n",
                encoding="utf-8",
            )

            removed = _clear_stale_opus_cmake_builds(
                build_root,
                "Visual Studio 17 2022",
            )

            self.assertEqual(removed, 0)
            self.assertTrue(cache.is_file())

    def test_windows_build_tools_installer_uses_cpp_desktop_workload(self):
        self.assertEqual(
            VISUAL_STUDIO_BUILD_TOOLS_URL,
            "https://aka.ms/vs/stable/vs_buildtools.exe",
        )
        self.assertEqual(
            VISUAL_STUDIO_WORKLOAD,
            "Microsoft.VisualStudio.Workload.VCTools",
        )
        self.assertIn("Desktop development with C++", VISUAL_STUDIO_BUILD_TOOLS_LABEL)

    def test_build_tools_installer_only_modifies_buildtools_installations(self):
        installer = Path("vs_BuildTools.exe")
        buildtools = Path("C:/Program Files/Microsoft Visual Studio/18/BuildTools")
        community = Path("C:/Program Files/Microsoft Visual Studio/18/Community")

        buildtools_command = _visual_studio_build_tools_command(installer, buildtools)
        community_command = _visual_studio_build_tools_command(installer, community)

        self.assertIn("modify", buildtools_command)
        self.assertIn(str(buildtools), buildtools_command)
        self.assertNotIn("modify", community_command)
        self.assertIn(VISUAL_STUDIO_WORKLOAD, community_command)
        self.assertIn("--includeRecommended", community_command)

    def test_drm_setup_callback_starts_the_worker_without_recursing(self):
        main_path = Path(__file__).resolve().parents[1] / "main.py"
        syntax_tree = ast.parse(main_path.read_text(encoding="utf-8"))
        setup_function = next(
            node for node in ast.walk(syntax_tree)
            if isinstance(node, ast.FunctionDef) and node.name == "start_drm_setup"
        )
        called_names = {
            node.func.id
            for node in ast.walk(setup_function)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        }

        self.assertNotIn("start_drm_setup", called_names)
        self.assertIn("prepare_drm_encoder", called_names)
        self.assertIn("setup_worker", {
            node.name for node in ast.walk(setup_function)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        })

    def test_decdrm_source_is_pinned(self):
        self.assertEqual(DECDRM_VERSION, "0.7.1")
        self.assertRegex(DECDRM_COMMIT, r"^[0-9a-f]{40}$")

    def test_drm_playlist_formats_are_explicit(self):
        self.assertEqual(DRM_PLAYLIST_EXTENSIONS, {".ogg", ".mp3", ".flac"})

    def test_writes_fixed_station_profile_and_dynamic_playlist_input(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write_drm_station_config(
                Path(folder) / "station.toml",
                station_name="Example DRM station",
                playlist_url="http://127.0.0.1:12345/playlist.m3u",
            )
            config = tomllib.loads(path.read_text(encoding="utf-8"))

        self.assertEqual(config["channel"]["mode"], "A")
        self.assertEqual(config["channel"]["occupancy"], 3)
        self.assertEqual(config["channel"]["msc_mode"], "64-QAM")
        self.assertEqual(config["channel"]["sdc_mode"], "16-QAM")
        self.assertEqual(config["channel"]["interleaving"], "long")
        self.assertEqual(config["channel"]["protection_b"], 2)
        self.assertEqual(config["channel"]["protection_a"], 0)
        self.assertEqual(config["output"]["sample_format"], "float32")
        self.assertEqual(config["output"]["format"], "real")
        self.assertEqual(config["output"]["if_hz"], 4_900.0)
        self.assertEqual(config["output"]["level_dbfs"], -15.0)
        self.assertTrue(config["output"]["band_limit"])
        self.assertEqual(len(config["service"]), 1)
        service = config["service"][0]
        self.assertEqual(service["label"], "Name Here")
        self.assertEqual(service["audio"]["text"], ["Description Here"])
        self.assertEqual(service["id"], 0x00704A)
        self.assertEqual(service["language"], "English")
        self.assertEqual(service["programme_type"], "Pop Music")
        self.assertEqual(service["iso_language"], "eng")
        self.assertEqual(service["iso_country"], "vn")
        self.assertNotIn("text", service)
        self.assertEqual(service["audio"]["codec"], "xhe-aac")
        self.assertTrue(service["audio"]["stereo"])
        self.assertEqual(service["audio"]["input"]["level_dbfs"], -12.0)
        self.assertEqual(
            service["audio"]["input"]["url"],
            "http://127.0.0.1:12345/playlist.m3u",
        )
        self.assertFalse(service["audio"]["input"]["stream_titles"])

    def test_song_filename_description_uses_stream_titles(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write_drm_station_config(
                Path(folder) / "station.toml",
                station_name="Example Radio",
                playlist_url="http://127.0.0.1:12345/playlist.m3u",
                description_mode="Song File Name",
            )
            service = tomllib.loads(path.read_text(encoding="utf-8"))["service"][0]

        self.assertEqual(service["label"], "Name Here")
        self.assertEqual(service["audio"]["text"], [])
        self.assertTrue(service["audio"]["input"]["stream_titles"])

    def test_drm_quality_profiles_select_occupancy_modulation_and_stereo(self):
        robust = drm_quality_profile_settings(DRM_QUALITY_PROFILES[0])
        quality = drm_quality_profile_settings(DRM_QUALITY_PROFILES[1])
        maximum = drm_quality_profile_settings(DRM_QUALITY_PROFILES[2])

        self.assertEqual(robust, {"occupancy": 0, "msc_mode": "16-QAM", "stereo": False})
        self.assertEqual(quality, {"occupancy": 2, "msc_mode": "16-QAM", "stereo": False})
        self.assertEqual(maximum, {"occupancy": 2, "msc_mode": "64-QAM", "stereo": True})
        with self.assertRaises(ValueError):
            drm_quality_profile_settings("Unknown profile")

    def test_writes_10khz_drm_channel_from_station_config(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write_drm_station_config(
                Path(folder) / "station.toml",
                station_name="Example Radio",
                input_device_name="default",
                msc_mode="64-QAM",
                occupancy=3,
                stereo=True,
            )
            config = tomllib.loads(path.read_text(encoding="utf-8"))

        self.assertEqual(config["channel"]["occupancy"], 3)
        self.assertEqual(config["output"]["if_hz"], 4_900.0)
        self.assertEqual(config["channel"]["msc_mode"], "64-QAM")
        self.assertTrue(config["service"][0]["audio"]["stereo"])

    def test_writes_4_5khz_drm_channel_with_a_valid_if(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write_drm_station_config(
                Path(folder) / "station.toml",
                station_name="Robust DRM station",
                input_device_name="default",
                msc_mode="16-QAM",
                occupancy=0,
                stereo=False,
            )
            config = tomllib.loads(path.read_text(encoding="utf-8"))

        self.assertEqual(config["channel"]["occupancy"], 0)
        self.assertEqual(config["output"]["if_hz"], 1_500.0)

    def test_writes_9khz_64qam_stereo_drm_channel(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write_drm_station_config(
                Path(folder) / "station.toml",
                station_name="Wide DRM station",
                input_device_name="default",
                msc_mode="64-QAM",
                occupancy=2,
                stereo=True,
            )
            config = tomllib.loads(path.read_text(encoding="utf-8"))

        self.assertEqual(config["channel"]["occupancy"], 2)
        self.assertEqual(config["output"]["if_hz"], 5_000.0)
        self.assertEqual(config["channel"]["msc_mode"], "64-QAM")
        self.assertTrue(config["service"][0]["audio"]["stereo"])

    def test_can_select_64_qam_for_higher_capacity(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write_drm_station_config(
                Path(folder) / "station.toml",
                station_name="Example Radio",
                input_device_name="default",
                msc_mode="64-QAM",
            )
            config = tomllib.loads(path.read_text(encoding="utf-8"))

        self.assertEqual(config["channel"]["msc_mode"], "64-QAM")
        self.assertEqual(DRM_MSC_MODES, ("16-QAM", "64-QAM"))

    def test_writes_custom_drm_service_metadata(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write_drm_station_config(
                Path(folder) / "station.toml",
                station_name="The BLABS Radio",
                service_label="BLABS Radio",
                service_id="0x123ABC",
                language="English",
                programme_type="Rock Music",
                iso_language="eng",
                iso_country="us",
                input_device_name="USB Microphone",
            )
            config = tomllib.loads(path.read_text(encoding="utf-8"))

        service = config["service"][0]
        self.assertEqual(service["label"], "BLABS Radio")
        self.assertEqual(service["id"], 0x123ABC)
        self.assertEqual(service["language"], "English")
        self.assertEqual(service["programme_type"], "Rock Music")
        self.assertEqual(service["iso_language"], "eng")
        self.assertEqual(service["iso_country"], "us")

    def test_station_metadata_defaults(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write_drm_station_config(
                Path(folder) / "station.toml",
                station_name="Example Radio",
                input_device_name="default",
            )
            service = tomllib.loads(path.read_text(encoding="utf-8"))["service"][0]

        self.assertEqual(service["label"], "Name Here")
        self.assertEqual(service["id"], 0x00704A)
        self.assertEqual(service["language"], "English")
        self.assertEqual(service["programme_type"], "Pop Music")
        self.assertEqual(service["iso_language"], "eng")
        self.assertEqual(service["iso_country"], "vn")
        self.assertEqual(service["audio"]["text"], ["Description Here"])

    def test_rejects_invalid_drm_metadata(self):
        invalid_values = (
            {"service_id": "0x1000000"},
            {"service_id": "not-hex"},
            {"language": "Klingon"},
            {"programme_type": "Dubstep"},
            {"msc_mode": "256-QAM"},
            {"occupancy": 1},
            {"occupancy": 6},
            {"iso_language": "english"},
            {"iso_country": "USA"},
        )
        for options in invalid_values:
            with self.subTest(options=options), tempfile.TemporaryDirectory() as folder:
                with self.assertRaises(ValueError):
                    write_drm_station_config(
                        Path(folder) / "station.toml",
                        station_name="Test",
                        input_device_name="default",
                        **options,
                    )

    def test_drm_metadata_options_match_decdrm_tables(self):
        self.assertIn("English", DRM_LANGUAGES)
        self.assertIn("Rock Music", DRM_PROGRAMME_TYPES)
        self.assertIn("No programme type", DRM_PROGRAMME_TYPES)

    def test_writes_legacy_he_aac_and_short_interleaving_when_selected(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write_drm_station_config(
                Path(folder) / "station.toml",
                station_name="Legacy DRM",
                input_device_name="default",
                audio_codec="HE-AAC",
                interleaving="short",
            )
            config = tomllib.loads(path.read_text(encoding="utf-8"))

        self.assertEqual(config["channel"]["interleaving"], "short")
        self.assertEqual(config["service"][0]["audio"]["codec"], "he-aac")
        self.assertEqual(config["service"][0]["audio"]["core_rate"], 12000)

    def test_rejects_unknown_drm_audio_codec_or_interleaving(self):
        invalid_values = (
            {"audio_codec": "MP3"},
            {"audio_codec": "AAC-LC"},
            {"interleaving": "medium"},
        )
        for options in invalid_values:
            with self.subTest(options=options), tempfile.TemporaryDirectory() as folder:
                with self.assertRaises(ValueError):
                    write_drm_station_config(
                        Path(folder) / "station.toml",
                        station_name="Test",
                        input_device_name="default",
                        **options,
                    )

    def test_drm_quality_choices_match_the_writer(self):
        self.assertEqual(DRM_AUDIO_CODECS, ("xHE-AAC", "HE-AAC"))
        self.assertEqual(DRM_INTERLEAVING_OPTIONS, ("long", "short"))

    def test_writes_microphone_device_input(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write_drm_station_config(
                Path(folder) / "station.toml",
                station_name="Mic",
                input_device_name="USB Microphone",
            )
            config = tomllib.loads(path.read_text(encoding="utf-8"))

        self.assertEqual(
            config["service"][0]["audio"]["input"]["device"],
            "USB Microphone",
        )
        self.assertNotIn("url", config["service"][0]["audio"]["input"])


    def test_requires_exactly_one_audio_input(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "station.toml"
            with self.assertRaises(ValueError):
                write_drm_station_config(path, station_name="Test")
            with self.assertRaises(ValueError):
                write_drm_station_config(
                    path,
                    station_name="Test",
                    input_device_name="default",
                    playlist_url="http://127.0.0.1/playlist.m3u",
                )

    def test_decdrm_output_patch_is_exact_and_idempotent(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "plan.rs"
            source = (
                "fn check_output() {\n"
                "    if out.file.is_none() && out.device.is_none() {\n"
                + '        p.push("output: set ' + chr(96) + 'file' + chr(96)
                + ' and/or ' + chr(96) + 'device' + chr(96) + '");\n'
                + "    }\n"
                "}\n"
            )
            path.write_text(source, encoding="utf-8")

            self.assertTrue(_patch_decdrm_output_validation(path))
            patched = path.read_text(encoding="utf-8")
            self.assertIn(
                "TXITPY consumes the samples returned by Station::transmit_frame()",
                patched,
            )
            self.assertNotIn("out.file.is_none()", patched)
            self.assertFalse(_patch_decdrm_output_validation(path))


class DRMPlaylistServerTests(unittest.TestCase):
    def test_serves_each_playlist_file_without_loading_the_playlist_into_memory(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            first = root / "first.ogg"
            second = root / "second.flac"
            skipped = root / "ignored.wav"
            first.write_bytes(b"first-track-data")
            second.write_bytes(b"second-track-data")
            skipped.write_bytes(b"not-a-drm-playlist-file")
            played = []

            server = LocalDRMPlaylistServer(
                [str(first), str(second), str(skipped)],
                loop=False,
                on_track=lambda *details: played.append(details),
            )
            try:
                playlist = urlopen(server.url, timeout=3).read().decode("utf-8")
                self.assertTrue(playlist.startswith("#EXTM3U\n"))
                self.assertIn("#EXTINF:-1,first", playlist)
                self.assertEqual(urlopen(playlist.splitlines()[2], timeout=3).read(), b"first-track-data")

                playlist = urlopen(server.url, timeout=3).read().decode("utf-8")
                self.assertIn("#EXTINF:-1,second", playlist)
                self.assertEqual(urlopen(playlist.splitlines()[2], timeout=3).read(), b"second-track-data")

                with self.assertRaises(HTTPError) as error:
                    urlopen(server.url, timeout=3)
                self.assertEqual(error.exception.code, 410)
                self.assertTrue(server.finished.is_set())
                self.assertEqual([entry[1] for entry in played], [1, 2])
                self.assertEqual([entry[2] for entry in played], [2, 2])
            finally:
                server.close()

    def test_serves_song_filename_as_icy_stream_title(self):
        with tempfile.TemporaryDirectory() as folder:
            track = Path(folder) / "Example Song Name.flac"
            audio = b"audio-data-" * 600
            track.write_bytes(audio)
            server = LocalDRMPlaylistServer([str(track)])
            try:
                playlist = urlopen(server.url, timeout=3).read().decode("utf-8")
                track_url = playlist.splitlines()[2]
                request = Request(track_url, headers={"Icy-MetaData": "1"})
                with urlopen(request, timeout=3) as response:
                    self.assertEqual(
                        response.headers.get("icy-metaint"),
                        str(ICY_METADATA_INTERVAL),
                    )
                    body = response.read()

                self.assertEqual(body[:ICY_METADATA_INTERVAL], audio[:ICY_METADATA_INTERVAL])
                metadata_length = body[ICY_METADATA_INTERVAL]
                metadata_start = ICY_METADATA_INTERVAL + 1
                metadata_end = metadata_start + metadata_length * 16
                metadata = body[metadata_start:metadata_end]
                self.assertIn(b"StreamTitle='Example Song Name';", metadata)
                self.assertEqual(
                    body[:ICY_METADATA_INTERVAL] + body[metadata_end:],
                    audio,
                )
            finally:
                server.close()

    def test_rejects_playlist_with_no_supported_files(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "audio.wav"
            path.write_bytes(b"wav")
            with self.assertRaisesRegex(ValueError, "OGG, MP3, or FLAC"):
                LocalDRMPlaylistServer([str(path)])


if __name__ == "__main__":
    unittest.main()
