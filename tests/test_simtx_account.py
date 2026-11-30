from __future__ import annotations

import queue
import unittest
from typing import Any

from simtx_account import (
    CREDENTIAL_NAME,
    SERVICE_NAME,
    SimTxAccountManager,
    SimTxCredentialStore,
    SimTxCredentialStoreError,
)
from simtx_api import (
    SimTxCredentials,
    SimTxDeviceAuthorization,
    SimTxServer,
)


class MemoryStore:
    def __init__(self, value: str | None = None) -> None:
        self.value = value

    def load(self) -> str | None:
        return self.value

    def save(self, value: str) -> None:
        self.value = value

    def delete(self) -> None:
        self.value = None


class FakeKeyring:
    def __init__(self) -> None:
        self.values: dict[tuple[str, str], str] = {}
        self.backend = type(
            "FakeWindowsBackend",
            (),
            {"__module__": "keyring.backends.Windows", "priority": 1},
        )()

    def get_keyring(self) -> Any:
        return self.backend

    def get_password(self, service: str, username: str) -> str | None:
        return self.values.get((service, username))

    def set_password(self, service: str, username: str, value: str) -> None:
        self.values[(service, username)] = value

    def delete_password(self, service: str, username: str) -> None:
        del self.values[(service, username)]


class FakeAccount:
    def __init__(self) -> None:
        self.login_scopes: tuple[str, ...] = ()
        self.refresh_inputs: list[str] = []

    def begin_device_login(
        self,
        *,
        client_name: str,
        scopes: tuple[str, ...],
    ) -> SimTxDeviceAuthorization:
        self.login_scopes = scopes
        return SimTxDeviceAuthorization(
            "device-code-secret",
            "ABCD-EF23",
            "https://auth.simtx.net/device",
            "https://auth.simtx.net/device?code=ABCD-EF23",
            600,
            5,
        )

    def refresh_credentials(self, refresh_credential: str) -> SimTxCredentials:
        self.refresh_inputs.append(refresh_credential)
        return SimTxCredentials("access-new", "refresh-rotated", 600, "game.transmit")

    def list_servers(self, access_credential: str) -> list[SimTxServer]:
        if access_credential != "access-new":
            raise AssertionError("Unexpected access credential.")
        return [SimTxServer("argon", "Argon", "argon.simtx.net", 5556)]

    def list_stations(self, access_credential: str) -> list[dict[str, Any]]:
        if access_credential != "access-new":
            raise AssertionError("Unexpected access credential.")
        return [{
            "stationId": "station-uuid",
            "name": "Home",
            "callsign": "N0CALL",
            "kind": "GROUND",
            "state": "ACTIVE",
        }]


class SimTxCredentialStoreTests(unittest.TestCase):
    def test_reads_writes_and_deletes_from_secure_keyring(self) -> None:
        keyring = FakeKeyring()
        store = SimTxCredentialStore(keyring_module=keyring)

        self.assertIsNone(store.load())
        store.save("stx_rt1_refresh")
        self.assertEqual(store.load(), "stx_rt1_refresh")
        self.assertEqual(keyring.values[(SERVICE_NAME, CREDENTIAL_NAME)], "stx_rt1_refresh")

        store.delete()
        self.assertIsNone(store.load())

    def test_rejects_plaintext_file_backend(self) -> None:
        keyring = FakeKeyring()
        keyring.backend = type(
            "PlaintextBackend",
            (),
            {"__module__": "keyring.backends.file", "priority": 1},
        )()
        with self.assertRaises(SimTxCredentialStoreError):
            SimTxCredentialStore(keyring_module=keyring)

    def test_accepts_native_libsecret_backend(self) -> None:
        keyring = FakeKeyring()
        keyring.backend = type(
            "LibSecretBackend",
            (),
            {"__module__": "keyring.backends.libsecret", "priority": 5},
        )()
        store = SimTxCredentialStore(keyring_module=keyring)
        store.save("refresh-token")
        self.assertEqual(store.load(), "refresh-token")

    def test_accepts_chainer_with_only_os_backends(self) -> None:
        keyring = FakeKeyring()
        windows = type(
            "WindowsBackend",
            (),
            {"__module__": "keyring.backends.Windows", "priority": 5},
        )()
        libsecret = type(
            "LibSecretBackend",
            (),
            {"__module__": "keyring.backends.libsecret", "priority": 5},
        )()
        keyring.backend = type(
            "ChainerBackend",
            (),
            {
                "__module__": "keyring.backends.chainer",
                "priority": 10,
                "backends": [windows, libsecret],
            },
        )()
        store = SimTxCredentialStore(keyring_module=keyring)
        store.save("refresh-token")
        self.assertEqual(store.load(), "refresh-token")

    def test_rejects_chainer_containing_unapproved_backend(self) -> None:
        keyring = FakeKeyring()
        windows = type(
            "WindowsBackend",
            (),
            {"__module__": "keyring.backends.Windows", "priority": 5},
        )()
        plaintext = type(
            "PlaintextBackend",
            (),
            {"__module__": "keyring.backends.file", "priority": 1},
        )()
        keyring.backend = type(
            "ChainerBackend",
            (),
            {
                "__module__": "keyring.backends.chainer",
                "priority": 10,
                "backends": [windows, plaintext],
            },
        )()
        with self.assertRaises(SimTxCredentialStoreError):
            SimTxCredentialStore(keyring_module=keyring)


class SimTxAccountManagerTests(unittest.TestCase):
    def test_restore_rotates_refresh_credential_and_loads_directory(self) -> None:
        events: queue.Queue[dict[str, Any]] = queue.Queue()
        store = MemoryStore("refresh-old")
        account = FakeAccount()
        manager = SimTxAccountManager(
            events,
            account_client=account,  # type: ignore[arg-type]
            credential_store=store,
        )

        worker = manager.restore_session()
        worker.join(timeout=3)

        self.assertFalse(worker.is_alive())
        self.assertEqual(account.refresh_inputs, ["refresh-old"])
        self.assertEqual(store.value, "refresh-rotated")
        self.assertTrue(manager.connected)

        received = []
        while not events.empty():
            received.append(events.get_nowait())
        kinds = [event["kind"] for event in received]
        self.assertIn("simtx_signed_in", kinds)
        directory = next(event for event in received if event["kind"] == "simtx_directory")
        self.assertEqual(directory["servers"][0]["display_name"], "Argon")
        self.assertEqual(directory["stations"][0]["name"], "Home")

    def test_device_login_stores_only_refresh_credential(self) -> None:
        events: queue.Queue[dict[str, Any]] = queue.Queue()
        store = MemoryStore()
        account = FakeAccount()

        def login_waiter(
            _account: Any,
            _authorization: SimTxDeviceAuthorization,
            **_kwargs: Any,
        ) -> SimTxCredentials:
            return SimTxCredentials("access-new", "refresh-from-login", 600, "game.transmit")

        manager = SimTxAccountManager(
            events,
            account_client=account,  # type: ignore[arg-type]
            credential_store=store,
            login_waiter=login_waiter,
        )

        worker = manager.start_login()
        worker.join(timeout=3)

        self.assertFalse(worker.is_alive())
        self.assertEqual(store.value, "refresh-from-login")
        self.assertEqual(account.login_scopes, ("game.transmit",))
        self.assertTrue(manager.connected)

        received = []
        while not events.empty():
            received.append(events.get_nowait())
        authorization = next(event for event in received if event["kind"] == "simtx_authorization")
        self.assertEqual(authorization["user_code"], "ABCD-EF23")
        self.assertNotIn("device_code", authorization)
        self.assertIn("simtx_signed_in", [event["kind"] for event in received])


if __name__ == "__main__":
    unittest.main()
