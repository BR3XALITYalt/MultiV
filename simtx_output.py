"""Independent SimTX audio-output worker.

The worker owns its game ticket and TLS session. A SimTX failure never
changes TXITY or Icecast connection state.
"""
from __future__ import annotations

import queue
import socket
import threading
import time
from typing import Any, Callable

from simtx_api import (
    SESSION_STATE_ENDED,
    SESSION_STATE_REJECTED,
    SimTxGameConnection,
    SimTxProtocolError,
    SimTxSessionStatusError,
    decode_proto_fields,
    decode_simtx_telemetry,
)


class SimTxOutputWorker:
    PING_INTERVAL_SECONDS = 10.0
    HEARTBEAT_TIMEOUT_SECONDS = 30.0
    TELEMETRY_EVENT_INTERVAL_SECONDS = 1.0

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

    def _read_session_frames(
        self,
        connection: Any,
        reader_stop: threading.Event,
        reader_errors: queue.Queue[BaseException],
        pending_pings: dict[int, float],
        ping_lock: threading.Lock,
    ) -> None:
        """Consume server telemetry and session state while audio is sent."""
        last_telemetry_event_at = 0.0

        while not reader_stop.is_set() and not self.stop_event.is_set():
            try:
                frame = connection.read_frame(timeout=0.5)
            except (socket.timeout, TimeoutError):
                continue
            except Exception as exc:
                if not reader_stop.is_set() and not self.stop_event.is_set():
                    try:
                        reader_errors.put_nowait(exc)
                    except queue.Full:
                        pass
                return

            try:
                if frame.member_number == 17:  # TxTelemetry
                    telemetry = decode_simtx_telemetry(frame.payload)
                    now = time.monotonic()
                    if now - last_telemetry_event_at >= self.TELEMETRY_EVENT_INTERVAL_SECONDS:
                        self.events.put({
                            "kind": "tx_simtx_telemetry",
                            "telemetry": telemetry,
                        })
                        last_telemetry_event_at = now
                elif frame.member_number == 10:  # SessionStatus
                    fields = decode_proto_fields(frame.payload)
                    status_values = fields.get(1, [])
                    status = int(status_values[0][1]) if status_values else 0
                    if status in {SESSION_STATE_REJECTED, SESSION_STATE_ENDED}:
                        reason_values = fields.get(2, [])
                        reason_value = reason_values[0][1] if reason_values else b""
                        reason = (
                            reason_value.decode("utf-8", "replace")
                            if isinstance(reason_value, bytes)
                            else str(reason_value)
                        )
                        code_values = fields.get(3, [])
                        code = int(code_values[0][1]) if code_values else 0
                        raise SimTxSessionStatusError(status, code, reason)
                elif frame.member_number == 3:  # Error
                    fields = decode_proto_fields(frame.payload)
                    code_values = fields.get(1, [])
                    code = int(code_values[0][1]) if code_values else 0
                    reason_values = fields.get(2, [])
                    reason_value = reason_values[0][1] if reason_values else b""
                    reason = (
                        reason_value.decode("utf-8", "replace")
                        if isinstance(reason_value, bytes)
                        else str(reason_value)
                    )
                    raise SimTxProtocolError(f"SimTX game error {code}: {reason}")
                elif frame.member_number == 2:  # Pong
                    fields = decode_proto_fields(frame.payload)
                    nonce_values = fields.get(1, [])
                    nonce = int(nonce_values[0][1]) if nonce_values else -1
                    with ping_lock:
                        sent_at = pending_pings.pop(nonce, None)
                    if sent_at is not None:
                        self.events.put({
                            "kind": "tx_simtx_heartbeat",
                            "round_trip_ms": max(0.0, (time.monotonic() - sent_at) * 1_000.0),
                        })
                # Unknown and currently unused frames are safely ignored.
            except Exception as exc:
                if not reader_stop.is_set() and not self.stop_event.is_set():
                    try:
                        reader_errors.put_nowait(exc)
                    except queue.Full:
                        pass
                return

    def _run(self) -> None:
        import numpy as np

        retry = 0
        connection = None
        reader_stop: threading.Event | None = None
        reader_thread: threading.Thread | None = None
        reader_errors: queue.Queue[BaseException] | None = None
        pending_pings: dict[int, float] = {}
        ping_lock = threading.Lock()
        next_frame_at = 0.0
        terminal_error: str | None = None
        ping_nonce = 1
        last_ping_at = 0.0

        def stop_reader_and_connection() -> None:
            nonlocal reader_stop, reader_thread, reader_errors, connection
            if reader_stop is not None:
                reader_stop.set()
            current = connection
            if current is not None:
                try:
                    current.close()
                except Exception:
                    pass
            if reader_thread is not None and reader_thread is not threading.current_thread():
                reader_thread.join(timeout=1.0)
            reader_stop = None
            reader_thread = None
            reader_errors = None
            connection = None
            self._connection = None

        try:
            while not self.stop_event.is_set():
                if connection is None:
                    try:
                        self._emit("connecting", "Connecting to SimTX...")
                        connection = self._open_session()
                        self._connection = connection
                        reader_stop = threading.Event()
                        reader_errors = queue.Queue(maxsize=1)
                        reader_thread = threading.Thread(
                            target=self._read_session_frames,
                            args=(
                                connection,
                                reader_stop,
                                reader_errors,
                                pending_pings,
                                ping_lock,
                            ),
                            daemon=True,
                            name="simtx-session-reader",
                        )
                        reader_thread.start()
                        pending_pings.clear()
                        ping_nonce = 1
                        last_ping_at = time.monotonic()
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
                        stop_reader_and_connection()
                        retry += 1
                        delay = min(15.0, float(2 ** min(retry - 1, 4)))
                        self._emit("reconnecting", f"SimTX connection failed: {exc}. Retrying in {delay:.0f} seconds.")
                        self.stop_event.wait(delay)
                        continue

                try:
                    if reader_errors is not None:
                        try:
                            read_error = reader_errors.get_nowait()
                        except queue.Empty:
                            read_error = None
                        if read_error is not None:
                            raise read_error

                    try:
                        frame = self.audio_queue.get(timeout=0.25)
                    except queue.Empty:
                        frame = None

                    now = time.monotonic()
                    if now - last_ping_at >= self.PING_INTERVAL_SECONDS:
                        with ping_lock:
                            pending_pings[ping_nonce] = now
                            expired = [
                                nonce for nonce, sent_at in pending_pings.items()
                                if now - sent_at > self.HEARTBEAT_TIMEOUT_SECONDS
                            ]
                        if expired:
                            raise TimeoutError("SimTX did not answer a protocol heartbeat within 30 seconds.")
                        try:
                            connection.send_ping(ping_nonce)
                        except Exception:
                            with ping_lock:
                                pending_pings.pop(ping_nonce, None)
                            raise
                        ping_nonce = (ping_nonce + 1) & 0x7FFFFFFFFFFFFFFF
                        last_ping_at = now

                    if frame is None:
                        continue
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
                except SimTxSessionStatusError as exc:
                    terminal_error = str(exc)
                    stop_reader_and_connection()
                    break
                except SimTxProtocolError as exc:
                    terminal_error = str(exc)
                    stop_reader_and_connection()
                    break
                except Exception as exc:
                    self._emit("reconnecting", f"SimTX audio session was interrupted: {exc}")
                    stop_reader_and_connection()
                    retry += 1
                    delay = min(15.0, float(2 ** min(retry - 1, 4)))
                    self.stop_event.wait(delay)
        finally:
            stop_reader_and_connection()
            if terminal_error:
                self._emit("rejected", terminal_error)
            else:
                self._emit("disconnected", "SimTX output stopped.")
