"""TXITY live-status text and Oddcast speech synthesis helpers."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from station_directory import BASE_URL, fetch_text, parse_users_listing

ODDCAST_API_URL = "https://cache-a.oddcast.com/tts/genC.php"
ODDCAST_API_PARAMETERS = {
    "EID": "4",
    "LID": "1",
    "VID": "3",
    "EXT": "mp3",
    "FNAME": "",
    "ACC": "9066743",
    "SceneID": "2770703",
    "HTTP_ERR": "",
}
MAX_TTS_TEXT_LENGTH = 500
MAX_AUDIO_RESPONSE_BYTES = 25_000_000
HTTP_TIMEOUT_SECONDS = 20

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/158.0.0.0 Safari/537.36"
)

METRIC_LABELS = (
    ("webClients", "web client", "web clients"),
    ("webAudioClients", "web audio client", "web audio clients"),
    ("sdrppClients", "SDR++ client", "SDR++ clients"),
    ("sdrppStreamingClients", "SDR++ streaming client", "SDR++ streaming clients"),
    ("sessions", "session", "sessions"),
    ("transmitting", "transmitting station", "transmitting stations"),
)


def _clean_station_names(values: list[str]) -> list[str]:
    names: list[str] = []
    for value in values:
        name = re.sub(r"[\x00-\x1f\x7f]", " ", str(value or ""))
        name = " ".join(name.split())[:120].strip()
        if name:
            names.append(name)
    return names


def _split_station_names(names: list[str], *, max_chars: int = 360) -> list[str]:
    """Split names at station boundaries so each TTS request stays bounded."""
    groups: list[str] = []
    current: list[str] = []
    current_length = 0

    for name in names:
        extra = len(name) + (2 if current else 0)
        if current and current_length + extra > max_chars:
            groups.append(", ".join(current))
            current = []
            current_length = 0
        current.append(name)
        current_length += len(name) + (2 if len(current) > 1 else 0)

    if current:
        groups.append(", ".join(current))
    return groups


def build_live_status_announcements(
    metrics: dict[str, Any],
    station_names: list[str],
    *,
    current_time: datetime | None = None,
) -> list[str]:
    """Build short spoken status segments from one TXITY public-status snapshot."""
    names = _clean_station_names(station_names)
    count = len(names)
    messages = [f"Current station count is {count}."]

    if names:
        for index, group in enumerate(_split_station_names(names)):
            prefix = (
                "Currently listed stations include: "
                if index == 0
                else "More currently listed stations are: "
            )
            messages.append(prefix + group + ".")
    else:
        messages.append("There are currently no stations listed.")

    reported_metrics: list[str] = []
    for key, singular, plural in METRIC_LABELS:
        value = metrics.get(key)
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            reported_metrics.append(f"{value} {singular if value == 1 else plural}")

    if reported_metrics:
        if len(reported_metrics) == 1:
            metric_text = reported_metrics[0]
        else:
            metric_text = ", ".join(reported_metrics[:-1]) + ", and " + reported_metrics[-1]
        messages.append("Other reported TXITY activity includes " + metric_text + ".")

    now = current_time or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    utc_now = now.astimezone(timezone.utc)
    minute_label = "minute" if utc_now.minute == 1 else "minutes"
    messages.append(
        f"Current UTC time is {utc_now.hour} hours and "
        f"{utc_now.minute} {minute_label} Coordinated Universal Time."
    )
    return messages


def fetch_live_status_announcements(
    *,
    current_time: datetime | None = None,
) -> list[str]:
    """Fetch the public TXITY station listing and turn it into speech segments."""
    payload = json.loads(fetch_text(f"{BASE_URL}/users.json"))
    metrics, stations = parse_users_listing(payload)
    return build_live_status_announcements(
        metrics,
        [station.name for station in stations],
        current_time=current_time,
    )


def synthesize_oddcast_audio(text: str) -> bytes:
    """Fetch the generated MP3 directly from Oddcast's genC.php endpoint."""
    spoken_text = " ".join(str(text or "").split())
    if not spoken_text:
        raise ValueError("The TXITY live-status speech request was empty.")
    if len(spoken_text) > MAX_TTS_TEXT_LENGTH:
        raise ValueError(
            f"The TXITY live-status speech segment exceeds {MAX_TTS_TEXT_LENGTH} characters."
        )

    parameters = [
        ("EID", ODDCAST_API_PARAMETERS["EID"]),
        ("LID", ODDCAST_API_PARAMETERS["LID"]),
        ("VID", ODDCAST_API_PARAMETERS["VID"]),
        ("TXT", spoken_text),
        ("EXT", ODDCAST_API_PARAMETERS["EXT"]),
        ("FNAME", ODDCAST_API_PARAMETERS["FNAME"]),
        ("ACC", ODDCAST_API_PARAMETERS["ACC"]),
        ("SceneID", ODDCAST_API_PARAMETERS["SceneID"]),
        ("HTTP_ERR", ODDCAST_API_PARAMETERS["HTTP_ERR"]),
    ]
    query = urlencode(parameters, quote_via=quote, safe="")
    request = Request(
        f"{ODDCAST_API_URL}?{query}",
        headers={
            "Accept": "audio/mpeg, application/octet-stream;q=0.9, */*;q=0.8",
            "User-Agent": USER_AGENT,
        },
        method="GET",
    )
    with urlopen(request, timeout=HTTP_TIMEOUT_SECONDS) as response:
        headers = getattr(response, "headers", None)
        content_type = ""
        if headers is not None:
            getter = getattr(headers, "get", None)
            if callable(getter):
                content_type = str(getter("Content-Type", "")).split(";", 1)[0].strip().lower()
        audio_data = response.read(MAX_AUDIO_RESPONSE_BYTES + 1)

    if len(audio_data) > MAX_AUDIO_RESPONSE_BYTES:
        raise RuntimeError("Oddcast returned an oversized audio response.")
    if not audio_data:
        raise RuntimeError("Oddcast returned an empty audio response.")
    if content_type.startswith("text/") or content_type in {
        "application/json",
        "application/xml",
    }:
        detail = " ".join(audio_data[:240].decode("utf-8", errors="replace").split())
        suffix = f" Response: {detail}" if detail else ""
        raise RuntimeError("Oddcast did not return MP3 audio." + suffix)
    return audio_data
