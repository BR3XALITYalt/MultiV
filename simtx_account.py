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
    "keyring.backends.kwallet",
)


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
        priority = getattr(backend, "priority", 0)

        if not any(backend_module.startswith(name) for name in _SECURE_BACKEND_MODULES):
            raise SimTxCredentialStoreError(
                "MultiV requires Windows Credential Manager, macOS Keychain, "
                "or a Linux Secret Service/KWallet store. The selected backend "
                f"({backend_name}) is not an approved secure store."
            )
        if not isinstance(priority, (int, float)) or priority <= 0:
            raise SimTxCredentialStoreError(
                f"The selected credential store is not available: {backend_name}."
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
        self._closed = False

    def _emit(self, kind: str, **values: Any) -> None:
        with self._lock:
            if self._closed:
                return
        self.events.put({"kind": kind, **values})

    def _credential_store(self) -> Any:
        with self._lock:
            if self._store is None:
                self._store = SimTxCredentialStore()
            return self._store

    @property
    def connected(self) -> bool:
        with self._lock:
            return self._credential_manager is not None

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
            thread = threading.Thread(
                target=self._restore_worker,
                daemon=True,
                name="simtx-account-restore",
            )
            self._restore_thread = thread
        thread.start()
        return thread

    def _restore_worker(self) -> None:
        try:
            store = self._credential_store()
            refresh_credential = store.load()
            if not refresh_credential:
                self._emit("simtx_restore_missing")
                return

            credentials = self.account.refresh_credentials(refresh_credential)
            store.save(credentials.refresh_credential)
            self._set_credentials(credentials, store, restored=True)
            self._load_directory()
        except SimTxApiError as exc:
            if exc.code in {"invalid_grant", "refresh_reuse_detected", "expired_token"}:
                try:
                    self._credential_store().delete()
                except Exception:
                    pass
                self._clear_credentials()
                self._emit(
                    "simtx_restore_expired",
                    text="The saved SimTX sign-in has expired or was revoked. Sign in again.",
                )
            else:
                self._emit("simtx_error", text=str(exc))
        except Exception as exc:
            self._emit("simtx_error", text=str(exc))

    def start_login(self) -> threading.Thread:
        """Begin the SimTX device authorization flow."""
        with self._lock:
            if self._closed:
                raise RuntimeError("The SimTX account manager is closed.")
            if self._credential_manager is not None:
                raise RuntimeError("A SimTX account is already connected.")
            if self._login_thread is not None and self._login_thread.is_alive():
                raise RuntimeError("A SimTX sign-in is already in progress.")
            cancel_event = threading.Event()
            self._login_cancel = cancel_event
            thread = threading.Thread(
                target=self._login_worker,
                args=(cancel_event,),
                daemon=True,
                name="simtx-device-login",
            )
            self._login_thread = thread
        thread.start()
        return thread

    def _login_worker(self, cancel_event: threading.Event) -> None:
        try:
            store = self._credential_store()
            authorization = self.account.begin_device_login(
                client_name="MultiV",
                scopes=LOGIN_SCOPE,
            )
            if cancel_event.is_set():
                raise SimTxLoginCancelled("SimTX sign-in was cancelled.")

            self._emit(
                "simtx_authorization",
                user_code=authorization.user_code,
                verification_uri=authorization.verification_uri_complete,
                expires_in=authorization.expires_in,
            )

            credentials = self._login_waiter(
                self.account,
                authorization,
                on_wait=lambda interval: self._emit(
                    "simtx_waiting",
                    interval=int(interval),
                ),
                cancel_event=cancel_event,
            )
            if cancel_event.is_set():
                raise SimTxLoginCancelled("SimTX sign-in was cancelled.")

            # Save the rotated refresh token before exposing the new session.
            store.save(credentials.refresh_credential)
            self._set_credentials(credentials, store, restored=False)
            self._load_directory()
        except SimTxLoginCancelled:
            self._emit("simtx_cancelled")
        except Exception as exc:
            self._emit("simtx_error", text=str(exc))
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
        *,
        restored: bool,
    ) -> None:
        manager = SimTxCredentialManager(
            self.account,
            credentials,
            persist_refresh=store.save,
        )
        with self._lock:
            self._credential_manager = manager
        self._emit(
            "simtx_signed_in",
            restored=bool(restored),
            scope=credentials.scope,
        )

    def _clear_credentials(self) -> None:
        with self._lock:
            manager = self._credential_manager
            self._credential_manager = None
        if manager is not None:
            manager.clear()

    def sign_out(self) -> threading.Thread:
        """Forget local credentials; SimTX device revocation remains account-side."""
        self.cancel_login()
        self._clear_credentials()

        def worker() -> None:
            try:
                self._credential_store().delete()
                self._emit("simtx_signed_out")
            except Exception as exc:
                self._emit("simtx_error", text=str(exc))

        thread = threading.Thread(
            target=worker,
            daemon=True,
            name="simtx-account-signout",
        )
        thread.start()
        return thread

    def refresh_directory(self) -> threading.Thread | None:
        """Refresh online servers and the signed-in user's persistent stations."""
        if not self._directory_lock.acquire(blocking=False):
            return None

        def worker() -> None:
            try:
                self._load_directory()
            finally:
                self._directory_lock.release()

        thread = threading.Thread(
            target=worker,
            daemon=True,
            name="simtx-account-directory",
        )
        thread.start()
        return thread

    def _load_directory(self) -> None:
        try:
            with self._lock:
                manager = self._credential_manager
            if manager is None:
                return

            access = manager.access_credential()
            servers = self.account.list_servers(access)
            stations = self.account.list_stations(access)
            self._emit(
                "simtx_directory",
                servers=[
                    {
                        "server_id": item.server_id,
                        "display_name": item.display_name,
                        "host": item.host,
                        "port": item.port,
                        "description": item.description,
                        "features": list(item.features),
                    }
                    for item in servers
                ],
                stations=[
                    {
                        "station_id": str(item.get("stationId") or ""),
                        "name": str(item.get("name") or "Unnamed station"),
                        "callsign": str(item.get("callsign") or ""),
                        "kind": str(item.get("kind") or ""),
                        "state": str(item.get("state") or ""),
                    }
                    for item in stations
                ],
            )
        except Exception as exc:
            self._emit("simtx_directory_error", text=str(exc))

    def close(self) -> None:
        with self._lock:
            self._closed = True
            cancel_event = self._login_cancel
            manager = self._credential_manager
            self._credential_manager = None
        if cancel_event is not None:
            cancel_event.set()
        if manager is not None:
            manager.clear()
