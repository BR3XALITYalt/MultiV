"""SimTX account lifecycle and secure credential storage for MultiV."""
from __future__ import annotations

import queue
import threading
from typing import Any, Callable

from simtx_api import (
    SimTxAccountClient,
    SimTxApiError,
    SimTxCredentialManager,
    SimTxCredentials,
    SimTxLoginCancelled,
    wait_for_device_login,
)

SERVICE_NAME = "BR3XALITY MultiV SimTX"
CREDENTIAL_NAME = "refresh-credential"
LOGIN_SCOPE = ("game.transmit",)

_SECURE_BACKEND_MODULES = (
    "keyring.backends.windows",
    "keyring.backends.macos",
    "keyring.backends.secretservice",
    "keyring.backends.libsecret",
    "keyring.backends.kwallet",
)


def _is_approved_credential_backend(backend: Any) -> bool:
    """Accept only native OS stores, including a chainer of only OS stores."""
    backend_class = type(backend)
    backend_module = backend_class.__module__.casefold()
    priority = getattr(backend, "priority", 0)

    if not isinstance(priority, (int, float)) or priority <= 0:
        return False

    if backend_module == "keyring.backends.chainer":
        chained_backends = getattr(backend, "backends", ())
        return bool(chained_backends) and all(
            _is_approved_credential_backend(item) for item in chained_backends
        )

    return backend_module in _SECURE_BACKEND_MODULES


class SimTxCredentialStoreError(RuntimeError):
    """The operating-system credential store is unavailable or unsuitable."""


class SimTxCredentialStore:
    """Store only SimTX refresh credentials in the OS credential manager.

    Access credentials are short-lived and remain in memory. A plaintext-file
    backend is deliberately not accepted as a fallback.
    """

    def __init__(self, keyring_module: Any = None) -> None:
        if keyring_module is None:
            try:
                import keyring as keyring_module
            except ImportError as exc:
                raise SimTxCredentialStoreError(
                    "Secure credential storage is unavailable. Install the MultiV requirements and restart."
                ) from exc

        try:
            backend = keyring_module.get_keyring()
        except Exception as exc:
            raise SimTxCredentialStoreError(
                f"Could not initialize the operating-system credential store: {exc}"
            ) from exc

        backend_class = type(backend)
        backend_module = backend_class.__module__.casefold()
        backend_name = f"{backend_module}.{backend_class.__name__}"

        if not _is_approved_credential_backend(backend):
            raise SimTxCredentialStoreError(
                "MultiV requires Windows Credential Manager, macOS Keychain, "
                "or a Linux Secret Service/libsecret/KWallet store. The selected "
                f"backend ({backend_name}) is not an approved secure store."
            )

        self._keyring = keyring_module

    def load(self) -> str | None:
        try:
            value = self._keyring.get_password(SERVICE_NAME, CREDENTIAL_NAME)
        except Exception as exc:
            raise SimTxCredentialStoreError(
                f"Could not read the SimTX credential from the operating-system store: {exc}"
            ) from exc
        return value if isinstance(value, str) and value else None

    def save(self, refresh_credential: str) -> None:
        if not isinstance(refresh_credential, str) or not refresh_credential:
            raise ValueError("A non-empty SimTX refresh credential is required.")
        try:
            self._keyring.set_password(SERVICE_NAME, CREDENTIAL_NAME, refresh_credential)
        except Exception as exc:
            raise SimTxCredentialStoreError(
                f"Could not save the SimTX credential in the operating-system store: {exc}"
            ) from exc

    def delete(self) -> None:
        try:
            if self._keyring.get_password(SERVICE_NAME, CREDENTIAL_NAME) is not None:
                self._keyring.delete_password(SERVICE_NAME, CREDENTIAL_NAME)
        except Exception as exc:
            raise SimTxCredentialStoreError(
                f"Could not remove the SimTX credential from the operating-system store: {exc}"
            ) from exc


class SimTxAccountManager:
    """Run SimTX account operations off the Tkinter thread and publish UI events."""

    def __init__(
        self,
        events: queue.Queue[dict[str, Any]],
        *,
        account_client: SimTxAccountClient | None = None,
        credential_store: Any = None,
        login_waiter: Callable[..., SimTxCredentials] | None = None,
    ) -> None:
        self.events = events
        self.account = account_client or SimTxAccountClient()
        self._store = credential_store
        self._login_waiter = login_waiter or wait_for_device_login
        self._lock = threading.RLock()
        self._directory_lock = threading.Lock()
        self._credential_manager: SimTxCredentialManager | None = None
        self._login_cancel: threading.Event | None = None
        self._login_thread: threading.Thread | None = None
        self._restore_thread: threading.Thread | None = None
        self._session_generation = 0
        self._signout_in_progress = False
        self._closed = False

    def _emit(self, kind: str, **values: Any) -> None:
        with self._lock:
            if not self._closed:
                self.events.put({"kind": kind, **values})

    def _emit_for_generation(self, generation: int, kind: str, **values: Any) -> bool:
        with self._lock:
            if self._closed or generation != self._session_generation:
                return False
            self.events.put({"kind": kind, **values})
            return True

    def _credential_store(self) -> Any:
        with self._lock:
            if self._store is None:
                self._store = SimTxCredentialStore()
            return self._store

    @property
    def connected(self) -> bool:
        with self._lock:
            return self._credential_manager is not None

    def list_servers(self) -> list[Any]:
        return self.account.list_servers(self.access_credential())

    def list_stations(self) -> list[dict[str, Any]]:
        return self.account.list_stations(self.access_credential())

    def create_game_ticket(
        self, *, server_id: str, station_id: str,
        antenna_id: str = "", rig_id: str = "",
    ) -> Any:
        return self.account.create_game_ticket(
            self.access_credential(), server_id=server_id, station_id=station_id,
            antenna_id=antenna_id or None, rig_id=rig_id or None,
        )

    def access_credential(self) -> str:
        """Return a valid access credential, refreshing and persisting rotation as needed."""
        with self._lock:
            manager = self._credential_manager
            if manager is None:
                raise RuntimeError("Sign in to SimTX before requesting an account credential.")
            return manager.access_credential()

    def restore_session(self) -> threading.Thread:
        """Restore the account using the stored refresh credential, if one exists."""
        with self._lock:
            if self._closed:
                raise RuntimeError("The SimTX account manager is closed.")
            if self._restore_thread is not None and self._restore_thread.is_alive():
                return self._restore_thread
            generation = self._session_generation
            thread = threading.Thread(
                target=self._restore_worker,
                args=(generation,),
                daemon=True,
                name="simtx-account-restore",
            )
            self._restore_thread = thread
        thread.start()
        return thread

    def _restore_worker(self, generation: int) -> None:
        try:
            store = self._credential_store()
            refresh_credential = store.load()
            if not refresh_credential:
                self._emit_for_generation(generation, "simtx_restore_missing")
                return

            credentials = self.account.refresh_credentials(refresh_credential)
            if not self._set_credentials(credentials, store, generation, restored=True):
                return
            self._load_directory(generation)
        except SimTxApiError as exc:
            if exc.code in {"invalid_grant", "refresh_reuse_detected", "expired_token"}:
                with self._lock:
                    if self._closed or generation != self._session_generation:
                        return
                    try:
                        self._credential_store().delete()
                    except Exception:
                        pass
                    old_manager = self._credential_manager
                    self._credential_manager = None
                    if old_manager is not None:
                        old_manager.clear()
                self._emit_for_generation(
                    generation,
                    "simtx_restore_expired",
                    text="The saved SimTX sign-in has expired or was revoked. Sign in again.",
                )
            else:
                self._emit_for_generation(generation, "simtx_error", text=str(exc))
        except Exception as exc:
            self._emit_for_generation(generation, "simtx_error", text=str(exc))

    def start_login(self) -> threading.Thread:
        """Begin the SimTX device authorization flow."""
        with self._lock:
            if self._closed:
                raise RuntimeError("The SimTX account manager is closed.")
            if self._signout_in_progress:
                raise RuntimeError("SimTX is still disconnecting. Try again when that finishes.")
            if self._credential_manager is not None:
                raise RuntimeError("A SimTX account is already connected.")
            if self._restore_thread is not None and self._restore_thread.is_alive():
                raise RuntimeError("The saved SimTX account is still being checked. Try again shortly.")
            if self._login_thread is not None and self._login_thread.is_alive():
                raise RuntimeError("A SimTX sign-in is already in progress.")
            generation = self._session_generation
            cancel_event = threading.Event()
            self._login_cancel = cancel_event
            thread = threading.Thread(
                target=self._login_worker,
                args=(cancel_event, generation),
                daemon=True,
                name="simtx-device-login",
            )
            self._login_thread = thread
        thread.start()
        return thread

    def _login_worker(
        self,
        cancel_event: threading.Event,
        generation: int,
    ) -> None:
        try:
            store = self._credential_store()
            authorization = self.account.begin_device_login(
                client_name="MultiV",
                scopes=LOGIN_SCOPE,
            )
            if cancel_event.is_set():
                raise SimTxLoginCancelled("SimTX sign-in was cancelled.")

            self._emit_for_generation(
                generation,
                "simtx_authorization",
                user_code=authorization.user_code,
                verification_uri=authorization.verification_uri_complete,
                expires_in=authorization.expires_in,
            )

            credentials = self._login_waiter(
                self.account,
                authorization,
                on_wait=lambda interval: self._emit_for_generation(
                    generation,
                    "simtx_waiting",
                    interval=int(interval),
                ),
                cancel_event=cancel_event,
            )
            if not self._set_credentials(
                credentials,
                store,
                generation,
                restored=False,
                cancel_event=cancel_event,
            ):
                raise SimTxLoginCancelled("SimTX sign-in was cancelled.")
            self._load_directory(generation)
        except SimTxLoginCancelled:
            self._emit_for_generation(generation, "simtx_cancelled")
        except Exception as exc:
            self._emit_for_generation(generation, "simtx_error", text=str(exc))
        finally:
            with self._lock:
                if self._login_cancel is cancel_event:
                    self._login_cancel = None
                if self._login_thread is threading.current_thread():
                    self._login_thread = None

    def cancel_login(self) -> None:
        with self._lock:
            cancel_event = self._login_cancel
        if cancel_event is not None:
            cancel_event.set()

    def _set_credentials(
        self,
        credentials: SimTxCredentials,
        store: Any,
        generation: int,
        *,
        restored: bool,
        cancel_event: threading.Event | None = None,
    ) -> bool:
        with self._lock:
            if (
                self._closed
                or generation != self._session_generation
                or (cancel_event is not None and cancel_event.is_set())
            ):
                return False

            # Persist the new refresh token before exposing the session.
            # Holding the manager lock prevents sign-out from racing this write.
            store.save(credentials.refresh_credential)
            manager = SimTxCredentialManager(
                self.account,
                credentials,
                persist_refresh=store.save,
            )
            self._credential_manager = manager
            self.events.put({
                "kind": "simtx_signed_in",
                "restored": bool(restored),
                "scope": credentials.scope,
            })
            return True

    def sign_out(self) -> threading.Thread:
        """Forget local credentials; SimTX device revocation remains account-side."""
        with self._lock:
            if self._closed:
                raise RuntimeError("The SimTX account manager is closed.")
            self._session_generation += 1
            generation = self._session_generation
            self._signout_in_progress = True
            cancel_event = self._login_cancel
            manager = self._credential_manager
            self._credential_manager = None
            if manager is not None:
                manager.clear()

        if cancel_event is not None:
            cancel_event.set()

        def worker() -> None:
            try:
                self._credential_store().delete()
            except Exception as exc:
                with self._lock:
                    if generation == self._session_generation:
                        self._signout_in_progress = False
                self._emit_for_generation(generation, "simtx_error", text=str(exc))
                return

            with self._lock:
                if self._closed or generation != self._session_generation:
                    return
                self._signout_in_progress = False
                self.events.put({"kind": "simtx_signed_out"})

        thread = threading.Thread(
            target=worker,
            daemon=True,
            name="simtx-account-signout",
        )
        thread.start()
        return thread

    def refresh_directory(self) -> threading.Thread | None:
        """Refresh online servers and the signed-in user's persistent stations."""
        with self._lock:
            if self._closed or self._credential_manager is None:
                return None
            generation = self._session_generation
        if not self._directory_lock.acquire(blocking=False):
            return None

        def worker() -> None:
            try:
                self._load_directory(generation)
            finally:
                self._directory_lock.release()

        thread = threading.Thread(
            target=worker,
            daemon=True,
            name="simtx-account-directory",
        )
        thread.start()
        return thread

    def _load_directory(self, generation: int) -> None:
        try:
            with self._lock:
                if self._closed or generation != self._session_generation:
                    return
                manager = self._credential_manager
                if manager is None:
                    return
                access = manager.access_credential()

            servers = self.account.list_servers(access)
            stations = self.account.list_stations(access)
            server_data = [
                {
                    "server_id": item.server_id,
                    "display_name": item.display_name,
                    "host": item.host,
                    "port": item.port,
                    "description": item.description,
                    "features": list(item.features),
                }
                for item in servers
            ]
            station_data = [
                {
                    **item,
                    "station_id": str(item.get("stationId") or item.get("station_id") or item.get("id") or ""),
                    "name": str(item.get("name") or "Unnamed station"),
                    "callsign": str(item.get("callsign") or ""),
                    "kind": str(item.get("kind") or ""),
                    "state": str(item.get("state") or ""),
                }
                for item in stations
            ]
            self._emit_for_generation(
                generation,
                "simtx_directory",
                servers=server_data,
                stations=station_data,
            )
        except Exception as exc:
            self._emit_for_generation(generation, "simtx_directory_error", text=str(exc))

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._session_generation += 1
            cancel_event = self._login_cancel
            manager = self._credential_manager
            self._credential_manager = None
        if cancel_event is not None:
            cancel_event.set()
        if manager is not None:
            manager.clear()
