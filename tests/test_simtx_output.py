from __future__ import annotations

import queue
import threading
import time
import unittest
from types import SimpleNamespace

from simtx_api import SimTxSessionStatusError
from simtx_output import SimTxOutputWorker


class FakeConnection:
    def __init__(self) -> None:
        self.start_settings = None
        self.frames = []
        self.closed = False
        self.accepted = False

    def send_transmitter_start(self, **settings) -> None:
        self.start_settings = settings

    def wait_for_transmitter_accept(self, *, timeout: float) -> None:
        self.accepted = True

    def send_audio_samples(self, samples) -> None:
        self.frames.append(tuple(float(value) for value in samples))

    def close(self) -> None:
        self.closed = True


class FakeAccount:
    def __init__(self) -> None:
        self.ticket_requests = []

    def list_servers(self):
        return [SimpleNamespace(server_id="argon", host="argon.simtx.net", port=5556)]

    def create_game_ticket(self, **kwargs):
        self.ticket_requests.append(kwargs)
        return SimpleNamespace(ticket="single-use-ticket")


class SimTxOutputWorkerTests(unittest.TestCase):
    def test_opens_station_bound_session_and_streams_float32_frames(self) -> None:
        account = FakeAccount()
        events: queue.Queue[dict] = queue.Queue()
        audio: queue.Queue[bytes] = queue.Queue()
        stop = threading.Event()
        connection = FakeConnection()
        settings = {
            "server_id": "argon",
            "station_id": "station-uuid",
            "antenna_id": "antenna-uuid",
            "rig_id": "rig-uuid",
            "modulation": "USB",
            "frequency_hz": 14_230_000.0,
            "power_watts": 50.0,
            "sample_rate": 48_000,
            "audio_gain": 1.25,
            "bandwidth_hz": 2_700.0,
            "audio_low_cut_hz": 300.0,
            "duty_cycle": 0.8,
        }
        worker = SimTxOutputWorker(
            account,
            settings,
            audio,
            events,
            stop,
            connection_factory=lambda server, ticket: connection,
        )
        audio.put(b"\x00\x00\x00\x00" * 4)
        worker.start()
        deadline = time.monotonic() + 2.0
        while not connection.frames and time.monotonic() < deadline:
            time.sleep(0.01)
        worker.stop()

        self.assertEqual(account.ticket_requests, [{
            "server_id": "argon",
            "station_id": "station-uuid",
            "antenna_id": "antenna-uuid",
            "rig_id": "rig-uuid",
        }])
        self.assertTrue(connection.accepted)
        self.assertEqual(connection.start_settings["power_watts"], 50.0)
        self.assertEqual(connection.start_settings["audio_gain"], 1.25)
        self.assertEqual(connection.frames, [(0.0, 0.0, 0.0, 0.0)])
        self.assertTrue(connection.closed)
        kinds = []
        while not events.empty():
            kinds.append(events.get_nowait()["kind"])
        self.assertIn("tx_simtx_state", kinds)

    def test_explicit_server_rejection_does_not_retry(self) -> None:
        class RejectingConnection(FakeConnection):
            def wait_for_transmitter_accept(self, *, timeout: float) -> None:
                raise SimTxSessionStatusError(
                    state=2,
                    code=1,
                    reason="Unknown modulation: FM",
                )

        account = FakeAccount()
        events: queue.Queue[dict] = queue.Queue()
        connection = RejectingConnection()
        worker = SimTxOutputWorker(
            account,
            {
                "server_id": "argon",
                "station_id": "station-uuid",
                "modulation": "FM",
                "frequency_hz": 14_230_000.0,
            },
            queue.Queue(),
            events,
            threading.Event(),
            connection_factory=lambda server, ticket: connection,
        )

        worker._run()

        self.assertEqual(len(account.ticket_requests), 1)
        self.assertTrue(connection.closed)
        emitted = []
        while not events.empty():
            emitted.append(events.get_nowait())
        self.assertEqual(emitted[-1]["state"], "rejected")
        self.assertIn("state 2, code 1", emitted[-1]["text"])
        self.assertIn("Unknown modulation: FM", emitted[-1]["text"])

    def test_missing_selected_server_is_reported(self) -> None:
        account = FakeAccount()
        account.list_servers = lambda: []
        worker = SimTxOutputWorker(
            account,
            {"server_id": "missing", "station_id": "station-uuid", "frequency_hz": 1},
            queue.Queue(),
            queue.Queue(),
            threading.Event(),
        )
        with self.assertRaisesRegex(RuntimeError, "no longer in the online directory"):
            worker._open_session()


if __name__ == "__main__":
    unittest.main()
