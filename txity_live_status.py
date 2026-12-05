"""TXITY live-status text and Oddcast speech synthesis helpers."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote, urlencode, urljoin, urlsplit
from urllib.request import Request, urlopen

from station_directory import BASE_URL, fetch_text, parse_users_listing

ODDCAST_REQUEST_URL = "https://lazypy.ro/tts/request_tts.php"
ODDCAST_TTS_PAGE = "https://lazypy.ro/tts/"
ODDCAST_SERVICE = "Oddcast"
ODDCAST_VOICE = "2-1-1"
MAX_TTS_TEXT_LENGTH = 500
MAX_TTS_RESPONSE_BYTES = 1_000_000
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
    """Request MP3 speech using the Oddcast form fields captured from LazyPy."""
    spoken_text = " ".join(str(text or "").split())
    if not spoken_text:
        raise ValueError("The TXITY live-status speech request was empty.")
    if len(spoken_text) > MAX_TTS_TEXT_LENGTH:
        raise ValueError(
            f"The TXITY live-status speech segment exceeds {MAX_TTS_TEXT_LENGTH} characters."
        )

    form_values = {
        "service": ODDCAST_SERVICE,
        "voice": ODDCAST_VOICE,
        "text": spoken_text,
    }
    encoded_form = urlencode(form_values, quote_via=quote).encode("utf-8")
    referer_values = {
        "voice": ODDCAST_VOICE,
        "service": ODDCAST_SERVICE,
        "text": spoken_text,
        "lang": "English",
        "g": "A",
    }
    referer = ODDCAST_TTS_PAGE + "?" + urlencode(referer_values, quote_via=quote)

    request = Request(
        ODDCAST_REQUEST_URL,
        data=encoded_form,
        headers={
            "Accept": "*/*",
            "Content-Type": "application/x-www-form-urlencoded",
            "Origin": "https://lazypy.ro",
            "Referer": referer,
            "User-Agent": USER_AGENT,
        },
        method="POST",
    )
    with urlopen(request, timeout=HTTP_TIMEOUT_SECONDS) as response:
        response_payload = response.read(MAX_TTS_RESPONSE_BYTES + 1)
    if len(response_payload) > MAX_TTS_RESPONSE_BYTES:
        raise RuntimeError("The Oddcast speech service returned an oversized response.")

    try:
        result = json.loads(response_payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("The Oddcast speech service returned invalid JSON.") from exc
    if not isinstance(result, dict):
        raise RuntimeError("The Oddcast speech service returned an unexpected response.")

    raw_audio_url = result.get("audio_url")
    if not isinstance(raw_audio_url, str) or not raw_audio_url.strip():
        detail = result.get("error") or result.get("message")
        suffix = f" {str(detail)[:240]}" if detail else ""
        raise RuntimeError("The Oddcast speech service did not return an audio URL." + suffix)

    audio_url = urljoin(ODDCAST_TTS_PAGE, raw_audio_url.strip())
    parsed_url = urlsplit(audio_url)
    if (
        parsed_url.scheme != "https"
        or (parsed_url.hostname or "").casefold() not in {"lazypy.ro", "www.lazypy.ro"}
        or not parsed_url.path.startswith("/tts/assets/audio/")
    ):
        raise RuntimeError("The Oddcast speech service returned an unexpected audio URL.")

    audio_request = Request(
        audio_url,
        headers={
            "Accept": "audio/mpeg,*/*",
            "Referer": referer,
            "User-Agent": USER_AGENT,
        },
        method="GET",
    )
    with urlopen(audio_request, timeout=HTTP_TIMEOUT_SECONDS) as response:
        audio_data = response.read(MAX_AUDIO_RESPONSE_BYTES + 1)

    if len(audio_data) > MAX_AUDIO_RESPONSE_BYTES:
        raise RuntimeError("The Oddcast speech service returned an oversized audio file.")
    if not audio_data:
        raise RuntimeError("The Oddcast speech service returned an empty audio file.")
    return audio_data
