# SimTX account

MultiV keeps SimTX authentication separate from TXITY's Discord session.

## Sign in

1. Open **Accounts**.
2. Find **SimTX account** and select **Sign in with SimTX**.
3. MultiV opens the SimTX approval page and displays a one-time device code.
4. Sign in to SimTX in the browser, enter or confirm the code, and approve MultiV.
5. Wait for the account status to change to **Connected to SimTX**.

The code is short-lived. The app polls the documented device-token endpoint while waiting for approval. You can cancel an unfinished sign-in from the Accounts page.

MultiV requests the `game.transmit` permission. It does not ask MultiV to handle your SimTX password.

## Account data

After sign-in, MultiV loads the online game-server directory and the persistent stations belonging to your account. Use **Refresh account data** to request updated lists.

## Credential storage

The short-lived access credential stays in memory. MultiV stores the rotating refresh credential in the operating-system credential store:

- Windows Credential Manager
- macOS Keychain
- Linux Secret Service/libsecret or KWallet

The app rejects plaintext keyring backends and does not write SimTX refresh credentials to its settings or logs. Linux desktop environments need a working credential service available to the logged-in user.

A saved session is checked automatically when MultiV starts. **Disconnect SimTX** removes the local refresh credential. It does not revoke the authorization on SimTX's servers; use your SimTX account page to revoke this device as well.

## Current limitations

The account directory also supplies the **SimTX** output selectors on the **Transmit** page. Choose an online server, persistent station or satellite, and antenna. The output uses a fresh game ticket and protocol-v25 TLS session, then streams paced Float32 audio frames independently of TXITY. Configure modulation, frequency, RF power in watts, audio gain, bandwidth, audio low-cut, and duty cycle in the SimTX output card. CW and RADE are not supported by this audio path. DRM uses the existing DecDRM encoder; its real-IF Float32 output is sent through SimTX USB with a 10 kHz bandwidth and zero audio low-cut.

While a SimTX session is active, a dedicated reader consumes server telemetry and session-state updates. MultiV sends a protocol Ping every 10 seconds, checks for Pong responses, and reconnects if a heartbeat is missing for 30 seconds. The output card displays the reported frequency, forward power, VSWR, playout buffer, and PA temperature. Automated tests cover the protocol reader and heartbeat handling; live-server interoperability and long-duration stability still need validation.

See the [SimTX API reference](https://wiki.simtx.net/index.php/SimTX_API), [device login](https://wiki.simtx.net/index.php/SimTX_API/Device_login), [server directory](https://wiki.simtx.net/index.php/SimTX_API/Server_directory), and [stations reference](https://wiki.simtx.net/index.php/SimTX_API/Stations).
