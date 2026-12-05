import json
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from txity_live_status import (
    ODDCAST_REQUEST_URL,
    build_live_status_announcements,
    synthesize_oddcast_audio,
)


class FakeResponse:
    def __init__(self, payload: bytes):
        self.payload = payload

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

    def test_oddcast_request_uses_captured_form_fields_and_downloads_mp3(self):
        response_body = json.dumps(
            {"audio_url": "/tts/assets/audio/sample.mp3"}
        ).encode("utf-8")
        with patch(
            "txity_live_status.urlopen",
            side_effect=[
                FakeResponse(response_body),
                FakeResponse(b"fake-mp3-data"),
            ],
        ) as mocked_urlopen:
            audio_data = synthesize_oddcast_audio("Current station count is 3.")

        self.assertEqual(audio_data, b"fake-mp3-data")
        self.assertEqual(mocked_urlopen.call_count, 2)

        post_request = mocked_urlopen.call_args_list[0].args[0]
        self.assertEqual(post_request.full_url, ODDCAST_REQUEST_URL)
        self.assertEqual(
            post_request.data,
            b"service=Oddcast&voice=2-1-1&text=Current%20station%20count%20is%203.",
        )
        self.assertEqual(post_request.get_method(), "POST")

        audio_request = mocked_urlopen.call_args_list[1].args[0]
        self.assertEqual(
            audio_request.full_url,
            "https://lazypy.ro/tts/assets/audio/sample.mp3",
        )
        self.assertEqual(audio_request.get_method(), "GET")


if __name__ == "__main__":
    unittest.main()
