"""Independent SimTX audio-output worker.

The worker owns its game ticket and TLS session. A SimTX failure never
changes TXITY or Icecast connection state.
"""
from __future__ import annotations

import queue
import threading
import time
from typing import Any, Callable

from simtx_api import SimTxGameConnection, SimTxSessionStatusError


class SimTxOutputWorker:
    def __init__(
        self,
        account: Any,
        settings: dict[str, Any],
        audio_queue: queue.Queue[bytes],
        events: queue.Queue[dict[str, Any]],
        stop_event: threading.Event,
        *,
        connection_factory: Callable[..., Any] = SimTxGameConnection.connect,
        on_activity: Callable[[], None] | None = None,
    ) -> None:
        self.account = account
        self.settings = dict(settings)
        self.audio_queue = audio_queue
        self.events = events
        self.stop_event = stop_event
        self.connection_factory = connection_factory
        self.on_activity = on_activity
        self._thread: threading.Thread | None = None
        self._connection: Any = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            raise RuntimeError("The SimTX output worker is already running.")
        self._thread = threading.Thread(
            target=self._run,
            daemon=True,
            name="simtx-audio-output",
        )
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self.stop_event.set()
        connection = self._connection
        if connection is not None:
            try:
                connection.close()
            except Exception:
                pass
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=max(0.0, timeout))

    def _emit(self, state: str, message: str) -> None:
        self.events.put({
            "kind": "tx_simtx_state",
            "state": state,
            "text": str(message)[:800],
        })

    def _open_session(self) -> Any:
        server_id = str(self.settings.get("server_id") or "")
        station_id = str(self.settings.get("station_id") or "")
        servers = self.account.list_servers()
        server = next((item for item in servers if item.server_id == server_id), None)
        if server is None:
            raise RuntimeError("The selected SimTX server is no longer in the online directory.")
        ticket = self.account.create_game_ticket(
            server_id=server_id,
            station_id=station_id,
            antenna_id=str(self.settings.get("antenna_id") or ""),
            rig_id=str(self.settings.get("rig_id") or ""),
        )
        connection = self.connection_factory(server, ticket.ticket)
        self._connection = connection
        try:
            connection.send_transmitter_start(
                station_id=station_id,
                antenna_id=str(self.settings.get("antenna_id") or ""),
                rig_id=str(self.settings.get("rig_id") or ""),
                modulation=str(self.settings.get("modulation") or "USB"),
                frequency_hz=float(self.settings["frequency_hz"]),
                power_watts=float(self.settings.get("power_watts", 10.0)),
                sample_rate=int(self.settings.get("sample_rate", 48_000)),
                audio_gain=float(self.settings.get("audio_gain", 1.0)),
                bandwidth_hz=float(self.settings.get("bandwidth_hz", 2_700.0)),
                audio_low_cut_hz=float(self.settings.get("audio_low_cut_hz", 300.0)),
                duty_cycle=float(self.settings.get("duty_cycle", 1.0)),
            )
            connection.wait_for_transmitter_accept(timeout=60.0)
        except Exception:
            connection.close()
            raise
        return connection

    def _run(self) -> None:
        import numpy as np

        retry = 0
        connection = None
        next_frame_at = 0.0
        terminal_error: str | None = None
        try:
            while not self.stop_event.is_set():
                if connection is None:
                    try:
                        self._emit("connecting", "Connecting to SimTX...")
                        connection = self._open_session()
                        self._connection = connection
                        retry = 0
                        self._emit("connected", "SimTX transmitter admitted.")
                        if self.on_activity is not None:
                            self.on_activity()
                    except SimTxSessionStatusError as exc:
                        terminal_error = str(exc)
                        break
                    except ValueError as exc:
                        terminal_error = f"Invalid SimTX output settings: {exc}"
                        break
                    except Exception as exc:
                        retry += 1
                        delay = min(15.0, float(2 ** min(retry - 1, 4)))
                        self._emit("reconnecting", f"SimTX connection failed: {exc}. Retrying in {delay:.0f} seconds.")
                        self.stop_event.wait(delay)
                        continue

                try:
                    frame = self.audio_queue.get(timeout=0.25)
                except queue.Empty:
                    continue
                try:
                    if len(frame) % 4:
                        raise ValueError("SimTX received an audio frame with an invalid Float32 byte length.")
                    samples = np.frombuffer(frame, dtype="<f4")
                    if not samples.size or not np.isfinite(samples).all():
                        raise ValueError("SimTX received an empty or non-finite audio frame.")
                    frame_duration = samples.size / max(1, int(self.settings.get("sample_rate", 48_000)))
                    now = time.monotonic()
                    if next_frame_at > now and self.stop_event.wait(next_frame_at - now):
                        break
                    connection.send_audio_samples(samples)
                    sent_at = time.monotonic()
                    next_frame_at = max(next_frame_at, sent_at) + frame_duration
                except Exception as exc:
                    self._emit("reconnecting", f"SimTX audio session was interrupted: {exc}")
                    try:
                        connection.close()
                    except Exception:
                        pass
                    connection = None
                    self._connection = None
        finally:
            if connection is not None:
                try:
                    connection.close()
                except Exception:
                    pass
            self._connection = None
            if terminal_error:
                self._emit("rejected", terminal_error)
            else:
                self._emit("disconnected", "SimTX output stopped.")
