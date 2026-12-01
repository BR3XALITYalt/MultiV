# Developer guide

## Validation

Run these commands from the repository root:

```bash
python -m compileall -q .
python -m unittest discover -s tests -v
```

Run `python main.py` to inspect the desktop app. Test browser-panel changes through the local Web GUI. Unit tests do not verify audio hardware, live TXITY sessions, or receiver decoding.

## Packaging and releases

`.github/workflows/release-builds.yml` builds a PyInstaller Windows x64 directory package and a Linux x86_64 AppImage. Commits to `main` replace the `rolling` prerelease. Running the workflow manually also creates the next patch version release tag, beginning at `v0.1.0`.

The workflow writes `build_info.py` before packaging. The updater checks the rolling release manifest in `multiv-update.json`; its internal build number prevents downgrades. Stable package aliases remain available for older clients. New clients download immutable build-and-attempt-specific package assets, and the manifest includes SHA-256 checksums for both paths. The workflow publishes the manifest after the package assets are available. All visible app, tray, installer, and browser-panel icons come from `assets/logo.png`; the Windows `.ico` and Linux launcher icon are generated from that PNG during packaging.

The Windows package includes a separate console-mode `MultiVBrowserHelper.exe` beside `MultiV.exe`. `discord_auth.py` launches that helper in frozen builds so Python script arguments are never passed back to the PyInstaller application executable. Source runs continue to launch `discord_auth_browser.py` through the active Python interpreter.

The updater is for packaged desktop builds only. It verifies the downloaded package before scheduling installation after the running process exits. Windows launches the verified Inno Setup installer through UAC and restarts MultiV when installation finishes; Linux replaces the running AppImage file through a detached shell process. The user must approve the update.

## Product direction

MultiV is intended to support one desktop workflow across several virtual radio simulators. Keep audio-source selection separate from provider-specific connection code as backends are added.

See [ROADMAP.md](ROADMAP.md) for provider support and integration status. Keep this file focused on implementation details. Do not duplicate provider availability here.

## Main modules

- `main.py`: Tkinter desktop app and settings interface.
- `web_gui.py`: password-protected browser control panel.
- `transmitter.py`: shared audio capture, buffering, and output fan-out.
- `transmission_cycle.py`: validates repeating transmission restart intervals.
- `simtx_output.py`: SimTX game-ticket, TLS session, transmitter admission, and PCM output worker.
- `txity_client.py`: TXITY connection and account session.
- `drm_support.py` and `drm_encoder/`: DecDRM setup, station configuration, and encoder bridge.
- `nfm_modulator.py`: software NFM modulation and filtering.
- `freedv_rade.py` and `freedv_rade_tx.c`: FreeDV RADE V1 transmit encoder integration.
- `simtx_api.py`: SimTX account API and protocol-v25 primitives.
- `simtx_account.py`: SimTX device login, refresh rotation, OS credential-store integration, and account-directory worker.

Read [DESIGN.md](DESIGN.md) before changing an interface. Read [PRODUCT.md](PRODUCT.md) before changing product positioning. Keep the [README](README.md) as the user-facing entry page. Put detailed mode, configuration, and command-line guidance in the [reference pages](wiki/Home.md). Keep architecture and implementation notes here.

## SimTX implementation

`simtx_api.py` implements the documented SimTX account API and the protocol-v25 pieces used by MultiV. It includes:

- Device-code authorization and access/refresh credential handling.
- Discovery of online servers and persistent stations.
- Single-use game-ticket requests bound to a station.
- TLS connection setup and the v25 protocol preface.
- Protobuf frame encoding and decoding.
- Transmitter start and Float32 sample frames.
- TxTelemetry decoding and client Ping/Pong heartbeat framing.

The Accounts page calls `simtx_account.py` for device authorization, token refresh, and directory discovery. It requests only the `game.transmit` scope. The access credential remains in memory; the rotating refresh credential is stored through Python `keyring` in the platform credential manager (Windows Credential Manager, macOS Keychain, or a Linux Secret Service/KWallet backend). Plaintext keyring backends are rejected.

The transmitter fans out the shared 48 kHz PCM stream to SimTX independently of TXITY and Icecast. The SimTX worker requests a fresh single-use game ticket, opens a protocol-v25 TLS session, sends the station-bound transmitter settings, waits for admission, and streams paced Float32 audio frames. A dedicated reader consumes TxTelemetry and session-state frames while the sender is active. The worker sends a Ping every 10 seconds, tracks Pong responses, and reconnects after transport or heartbeat failures without stopping other outputs. The Transmit page shows frequency, forward power, VSWR, buffer level, and PA temperature. CW, DRM, and RADE are not supported by this SimTX audio path. Live-server interoperability and long-duration stability still require validation.

The account client keeps credentials in memory. Any caller that persists refresh credentials must use an operating-system credential store. Do not write refresh credentials to settings files or logs.

References: [SimTX API](https://wiki.simtx.net/index.php/SimTX_API) · [Device login](https://wiki.simtx.net/index.php/SimTX_API/Device_login) · [Transmitter session](https://wiki.simtx.net/index.php/SimTX_API/Transmitter_session).
