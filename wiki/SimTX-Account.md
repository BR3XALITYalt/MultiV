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

The account directory also supplies the **SimTX** output selectors on the **Transmit** page. Choose an online server, persistent station or satellite, and antenna. The output uses a fresh game ticket and protocol-v25 TLS session, then streams Float32 audio frames independently of TXITY. Configure modulation, frequency, RF power in watts, audio gain, bandwidth, audio low-cut, and duty cycle in the SimTX output card. Supported audio modulation names are **AM_DSB_FC**, **AM_DSB_SC**, **USB**, **LSB**, **NFM**, and **WFM**. NFM and WFM are distinct modes; the protocol does not accept a generic **FM** value. CW, DRM, and RADE are not supported by this audio path. Live-server interoperability and telemetry/heartbeat behavior still need validation.

See the [SimTX API reference](https://wiki.simtx.net/index.php/SimTX_API), [device login](https://wiki.simtx.net/index.php/SimTX_API/Device_login), [server directory](https://wiki.simtx.net/index.php/SimTX_API/Server_directory), and [stations reference](https://wiki.simtx.net/index.php/SimTX_API/Stations).
