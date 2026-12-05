"""TXITY live-status text and Oddcast speech synthesis helpers."""
from __future__ import annotations

import io
import json
import math
import queue
import re
import tempfile
import threading
import wave
from datetime import datetime, timedelta, timezone
from pathlib import Path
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
PROPAGATION_TEST_ANNOUNCEMENT = "The Blabs Radio will now transmit a propagation test."
PROPAGATION_SWEEP_START_HZ = 1.0
PROPAGATION_SWEEP_END_HZ = 22_500.0
PROPAGATION_SWEEP_COUNT = 3
PROPAGATION_SWEEP_SECONDS = 6.0
PROPAGATION_SWEEP_GAP_SECONDS = 1.0
PROPAGATION_SWEEP_SAMPLE_RATE = 48_000
PROPAGATION_SWEEP_AMPLITUDE = 0.25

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


class TemporaryAudioQueue:
    """Store generated speech and test audio as ordered temporary files."""

    def __init__(self, max_items: int = 10) -> None:
        if isinstance(max_items, bool) or int(max_items) < 1:
            raise ValueError("The temporary audio queue must allow at least one item.")
        self.max_items = int(max_items)
        self._queue: queue.Queue[tuple[Path, bool]] = queue.Queue(maxsize=self.max_items)
        self._temporary_directory = tempfile.TemporaryDirectory(
            prefix="multiv-live-status-"
        )
        self.directory = Path(self._temporary_directory.name)
        self._lock = threading.Lock()
        self._slots = threading.BoundedSemaphore(self.max_items)
        self._sequence = 0
        self._closed = False

    def qsize(self) -> int:
        """Return the number of cached audio files waiting for playback."""
        return self._queue.qsize()

    def wait_for_slot(self, stop_event: threading.Event) -> bool:
        """Wait for a file slot, counting queued and currently decoded files."""
        while not stop_event.is_set() and not self._closed:
            if self._slots.acquire(timeout=0.1):
                self._slots.release()
                return True
        return False

    def put(
        self,
        audio_data: bytes,
        *,
        suffix: str,
        stop_event: threading.Event,
        cycle_end: bool = False,
    ) -> bool:
        """Atomically save an audio file without exceeding the total file limit."""
        file_suffix = str(suffix).casefold()
        if file_suffix not in {".mp3", ".wav"}:
            raise ValueError("Temporary status audio must be MP3 or WAV.")
        payload = bytes(audio_data)
        if not payload:
            raise ValueError("Cannot cache an empty audio file.")
        if self._closed:
            return False

        acquired = False
        while not stop_event.is_set() and not self._closed:
            if self._slots.acquire(timeout=0.1):
                acquired = True
                break
        if not acquired:
            return False

        with self._lock:
            self._sequence += 1
            sequence = self._sequence

        audio_path = self.directory / f"audio-{sequence:08d}{file_suffix}"
        partial_path = self.directory / f".audio-{sequence:08d}{file_suffix}.part"
        queued = False
        try:
            partial_path.write_bytes(payload)
            partial_path.replace(audio_path)
            while not stop_event.is_set() and not self._closed:
                try:
                    self._queue.put((audio_path, bool(cycle_end)), timeout=0.2)
                    queued = True
                    return True
                except queue.Full:
                    continue
            return False
        finally:
            if not queued:
                for path in (partial_path, audio_path):
                    try:
                        path.unlink(missing_ok=True)
                    except OSError:
                        pass
                self._slots.release()

    def get(self, timeout: float = 0.2) -> tuple[Path, bool] | None:
        """Return the next cached audio file and its cycle-end flag."""
        try:
            return self._queue.get(timeout=max(0.0, float(timeout)))
        except queue.Empty:
            return None

    def release(self, audio_path: Path) -> None:
        """Remove a played file and release its queue slot."""
        try:
            audio_path.unlink(missing_ok=True)
        finally:
            self._queue.task_done()
            self._slots.release()

    def close(self) -> None:
        """Remove queued files and the per-transmission temporary directory."""
        if self._closed:
            return
        self._closed = True
        while True:
            try:
                audio_path, _cycle_end = self._queue.get_nowait()
            except queue.Empty:
                break
            try:
                audio_path.unlink(missing_ok=True)
            except OSError:
                pass
            finally:
                self._queue.task_done()
                self._slots.release()
        self._temporary_directory.cleanup()


def current_propagation_slot(current_time: datetime | None = None) -> datetime:
    """Return the most recent UTC half-hour boundary."""
    now = current_time or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    utc_now = now.astimezone(timezone.utc)
    return utc_now.replace(
        minute=30 if utc_now.minute >= 30 else 0,
        second=0,
        microsecond=0,
    )


def build_propagation_test_wav() -> bytes:
    """Create three low-to-high logarithmic sine sweeps as 48 kHz mono PCM WAV."""
    import numpy as np

    sample_rate = PROPAGATION_SWEEP_SAMPLE_RATE
    sweep_frames = int(round(PROPAGATION_SWEEP_SECONDS * sample_rate))
    gap_frames = int(round(PROPAGATION_SWEEP_GAP_SECONDS * sample_rate))
    time_axis = np.arange(sweep_frames, dtype=np.float64) / sample_rate
    log_ratio = math.log(PROPAGATION_SWEEP_END_HZ / PROPAGATION_SWEEP_START_HZ)
    phase = (
        2.0
        * math.pi
        * PROPAGATION_SWEEP_START_HZ
        * PROPAGATION_SWEEP_SECONDS
        / log_ratio
        * (np.exp(log_ratio * time_axis / PROPAGATION_SWEEP_SECONDS) - 1.0)
    )
    sweep = np.rint(
        np.sin(phase) * PROPAGATION_SWEEP_AMPLITUDE * 32_767
    ).astype("<i2").tobytes()
    silence = bytes(gap_frames * 2)

    output = io.BytesIO()
    with wave.open(output, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        for sweep_index in range(PROPAGATION_SWEEP_COUNT):
            wav_file.writeframes(sweep)
            if sweep_index + 1 < PROPAGATION_SWEEP_COUNT:
                wav_file.writeframes(silence)
    return output.getvalue()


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
    station_uptimes: list[str] | None = None,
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

        uptimes = station_uptimes or []
        for index, station_name in enumerate(names):
            uptime = (
                str(uptimes[index]).strip()
                if index < len(uptimes)
                else ""
            )
            if uptime and uptime.casefold() != "not reported":
                messages.append(f"{station_name} has been on air for {uptime}.")
            else:
                messages.append(f"The uptime for {station_name} is not reported.")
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
        station_uptimes=[station.on_air for station in stations],
        current_time=current_time,
    )


def batch_live_status_announcements(
    announcements: list[str],
    *,
    max_chars: int = MAX_TTS_TEXT_LENGTH,
) -> list[str]:
    """Combine short status lines into larger requests without exceeding Oddcast's limit."""
    limit = int(max_chars)
    if limit < 1:
        raise ValueError("The speech batch limit must be positive.")

    batches: list[str] = []
    current = ""

    for announcement in announcements:
        text = " ".join(str(announcement or "").split())
        if not text:
            continue
        if len(text) > limit:
            raise ValueError(
                f"A live-status announcement exceeds the {limit}-character speech limit."
            )

        candidate = f"{current} {text}".strip()
        if current and len(candidate) > limit:
            batches.append(current)
            current = text
        else:
            current = candidate

    if current:
        batches.append(current)
    return batches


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
