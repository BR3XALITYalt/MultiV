import unittest
from datetime import datetime, timezone
import io
import threading
import wave
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

from txity_live_status import (
    ODDCAST_API_PARAMETERS,
    ODDCAST_API_URL,
    TemporaryAudioQueue,
    batch_live_status_announcements,
    build_live_status_announcements,
    build_propagation_test_wav,
    current_propagation_slot,
    synthesize_oddcast_audio,
)


class FakeResponse:
    def __init__(self, payload: bytes, content_type: str = "audio/mpeg"):
        self.payload = payload
        self.headers = {"Content-Type": content_type}

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, size: int = -1) -> bytes:
        return self.payload if size < 0 else self.payload[:size]


class LiveStatusAnnouncementTests(unittest.TestCase):
    def test_announcement_includes_station_names_metrics_and_utc_time(self):
        fixed_time = datetime(2026, 12, 5, 12, 13, tzinfo=timezone.utc)
        messages = build_live_status_announcements(
            {
                "webClients": 1,
                "webAudioClients": 2,
                "sdrppClients": 1,
                "sdrppStreamingClients": 0,
                "sessions": 3,
                "transmitting": 2,
            },
            ["Station One", "Station Two"],
            current_time=fixed_time,
        )
        spoken_text = " ".join(messages)

        self.assertIn("Current station count is 2.", spoken_text)
        self.assertIn("Currently listed stations include: Station One, Station Two.", spoken_text)
        self.assertIn("1 web client", spoken_text)
        self.assertIn("2 web audio clients", spoken_text)
        self.assertIn("0 SDR++ streaming clients", spoken_text)
        self.assertIn(
            "Current UTC time is 12 hours and 13 minutes Coordinated Universal Time.",
            spoken_text,
        )

    def test_station_uptime_is_spoken_for_each_station(self):
        messages = build_live_status_announcements(
            {},
            ["Station One", "Station Two"],
            station_uptimes=["2h 4m", "Not reported"],
            current_time=datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc),
        )
        self.assertIn("Station One has been on air for 2h 4m.", messages)
        self.assertIn("The uptime for Station Two is not reported.", messages)

    def test_announcements_are_batched_under_oddcast_character_limit(self):
        messages = [
            "Current station count is 12.",
            "Currently listed stations include: Station One, Station Two.",
            "Station One has been on air for 2h 4m.",
            "Station Two has been on air for 3h 8m.",
            "Current UTC time is 12 hours and 13 minutes Coordinated Universal Time.",
        ]

        batches = batch_live_status_announcements(messages, max_chars=100)

        self.assertGreater(len(messages), len(batches))
        self.assertTrue(all(len(batch) <= 100 for batch in batches))
        self.assertEqual(" ".join(batches), " ".join(messages))


    def test_empty_directory_is_reported(self):

        messages = build_live_status_announcements(
            {},
            [],
            current_time=datetime(2026, 12, 5, 0, 0, tzinfo=timezone.utc),
        )
        self.assertIn("Current station count is 0.", messages)
        self.assertIn("There are currently no stations listed.", messages)
        self.assertIn(
            "Current UTC time is 0 hours and 0 minutes Coordinated Universal Time.",
            messages,
        )

    def test_long_station_lists_are_split_into_bounded_speech_segments(self):
        names = [f"Station {index} " + ("X" * 100) for index in range(12)]
        messages = build_live_status_announcements({}, names)
        self.assertGreater(len(messages), 3)
        self.assertTrue(all(len(message) <= 500 for message in messages))

    def test_temporary_audio_queue_limit_includes_file_being_played(self):
        cache = TemporaryAudioQueue(max_items=2)
        stop_event = threading.Event()
        stopped = threading.Event()
        try:
            cache.put(b"first", suffix=".mp3", stop_event=stop_event)
            cache.put(b"second", suffix=".mp3", stop_event=stop_event)
            active = cache.get(timeout=0.01)
            self.assertIsNotNone(active)

            def stop_wait():
                stopped.wait(0.05)
                stop_event.set()

            stopper = threading.Thread(target=stop_wait)
            stopper.start()
            self.assertFalse(cache.wait_for_slot(stop_event))
            stopper.join()
            path, _cycle_end = active
            cache.release(path)
        finally:
            stop_event.set()
            cache.close()

    def test_temporary_audio_queue_is_bounded_fifo_and_cleans_up(self):
        stop_event = threading.Event()
        cache = TemporaryAudioQueue(max_items=2)
        directory = cache.directory
        try:
            self.assertTrue(cache.put(b"first", suffix=".mp3", stop_event=stop_event))
            self.assertTrue(cache.put(b"second", suffix=".wav", stop_event=stop_event, cycle_end=True))
            self.assertEqual(cache.qsize(), 2)
            first = cache.get(timeout=0.01)
            self.assertIsNotNone(first)
            first_path, first_cycle_end = first
            self.assertFalse(first_cycle_end)
            self.assertEqual(first_path.read_bytes(), b"first")
            cache.release(first_path)

            second = cache.get(timeout=0.01)
            self.assertIsNotNone(second)
            second_path, second_cycle_end = second
            self.assertTrue(second_cycle_end)
            self.assertEqual(second_path.suffix, ".wav")
            self.assertEqual(second_path.read_bytes(), b"second")
            cache.release(second_path)
            self.assertEqual(cache.qsize(), 0)
        finally:
            cache.close()
        self.assertFalse(directory.exists())

    def test_propagation_sweep_is_three_mono_48khz_pcm_sweeps(self):
        payload = build_propagation_test_wav()
        with wave.open(io.BytesIO(payload), "rb") as wav_file:
            self.assertEqual(wav_file.getnchannels(), 1)
            self.assertEqual(wav_file.getsampwidth(), 2)
            self.assertEqual(wav_file.getframerate(), 48_000)
            self.assertEqual(
                wav_file.getnframes(),
                int(6 * 48_000) * 3 + int(48_000) * 2,
            )
            self.assertTrue(any(wav_file.readframes(256)))

    def test_propagation_slots_are_aligned_to_utc_half_hours(self):
        self.assertEqual(
            current_propagation_slot(datetime(2026, 12, 5, 12, 29, 59, tzinfo=timezone.utc)),
            datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc),
        )
        self.assertEqual(
            current_propagation_slot(datetime(2026, 12, 5, 12, 30, 0, tzinfo=timezone.utc)),
            datetime(2026, 12, 5, 12, 30, tzinfo=timezone.utc),
        )

    def test_oddcast_request_uses_direct_genc_endpoint_and_txt_query(self):

        mp3_data = b"\\xff\\xfb\\x90\\x64fake-mp3-data"
        with patch(
            "txity_live_status.urlopen",
            return_value=FakeResponse(mp3_data),
        ) as mocked_urlopen:
            audio_data = synthesize_oddcast_audio("Current station count is 3.")

        self.assertEqual(audio_data, mp3_data)
        mocked_urlopen.assert_called_once()
        request = mocked_urlopen.call_args.args[0]
        parsed = urlsplit(request.full_url)

        self.assertEqual(parsed.scheme, "https")
        self.assertEqual(parsed.netloc, "cache-a.oddcast.com")
        self.assertEqual(parsed.path, "/tts/genC.php")
        self.assertEqual(request.get_method(), "GET")
        self.assertIsNone(request.data)

        query = parse_qs(parsed.query, keep_blank_values=True)
        self.assertEqual(query["TXT"], ["Current station count is 3."])
        for key, value in ODDCAST_API_PARAMETERS.items():
            self.assertEqual(query[key], [value])

    def test_oddcast_rejects_non_audio_responses(self):
        with patch(
            "txity_live_status.urlopen",
            return_value=FakeResponse(b"Service unavailable", "text/plain"),
        ):
            with self.assertRaisesRegex(RuntimeError, "Oddcast did not return MP3 audio"):
                synthesize_oddcast_audio("Current station count is 3.")

    def test_oddcast_rejects_empty_responses(self):
        with patch(
            "txity_live_status.urlopen",
            return_value=FakeResponse(b""),
        ):
            with self.assertRaisesRegex(RuntimeError, "empty audio response"):
                synthesize_oddcast_audio("Current station count is 3.")

    def test_oddcast_requires_non_empty_text(self):
        with self.assertRaisesRegex(ValueError, "speech request was empty"):
            synthesize_oddcast_audio("   ")


if __name__ == "__main__":
    unittest.main()
