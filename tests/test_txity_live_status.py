import unittest
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

from txity_live_status import (
    ODDCAST_API_PARAMETERS,
    ODDCAST_API_URL,
    build_live_status_announcements,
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
