![MultiV](assets/banner.svg)

**A multi-source, multi-stream client for virtual radio simulators.**

MultiV is a desktop app for setting up a station and transmitting audio through a supported simulator. Choose one audio source for each transmission. The interface uses a blue Material Design theme, with dark mode enabled by default and a light-mode switch in the top bar.

## Install

MultiV requires Python 3.12 or newer.

### Windows

Install the Microsoft Edge WebView2 Runtime, then run these commands from the project folder:

```powershell
python -m pip install -r requirements.txt
python main.py
```

### Linux

On Ubuntu or Debian, install the desktop, audio, and build dependencies:

```bash
sudo apt update
sudo apt install python3-tk python3-venv portaudio19-dev libportaudio2 build-essential cmake git pkg-config
```

Create a virtual environment using Python 3.12 or newer, then install MultiV:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python main.py
```

The Linux requirements install the Qt WebView backend used for Discord sign-in. Your desktop session must provide a working Qt display environment. SimTX sign-in also requires an available desktop credential service such as Secret Service/libsecret or KWallet; MultiV will not save SimTX refresh credentials in a plain-text file.

MultiV uses PortAudio for microphone input. Desktop-audio capture uses a PulseAudio or PipeWire monitor source exposed as an input device. Select **Desktop audio (output loopback)** and choose the matching monitor source.

The prebuilt RADE encoder is available for Windows x64 and Linux x86_64. DRM builds its encoder locally on Linux and can install the Rust toolchain automatically. DRM also needs Git, CMake, and a C/C++ compiler. Headless operation can run under a Linux systemd user service; see the [command-line guide](wiki/Configuration-and-CLI.md).

## Packaged builds

Download the [latest rolling build](https://github.com/BR3XALITYalt/MultiV/releases/tag/rolling) or choose a numbered release from the [releases page](https://github.com/BR3XALITYalt/MultiV/releases).

- **Windows:** Run the installer. It defaults to `C:\Program Files\MultiV`; the desktop shortcut is optional during setup.
- **Linux:** Run `chmod +x MultiV-linux-x86_64-*.AppImage`, then open the AppImage file.

Packaged builds check for updates when they start. MultiV asks before installing an update and restarting. Windows updates launch the installer with an elevation prompt; Linux updates replace the AppImage in its current folder.

## Accounts

On first launch, choose the output providers you plan to use. You can skip this step and change provider choices later on the **Transmit** page. You do not need to sign in to finish setup or use other providers.

Open **Accounts** to manage simulator identities. TXITY uses its official Discord sign-in flow, but that sign-in is only required when transmitting through TXITY. SimTX uses its own device authorization: MultiV opens the SimTX approval page, displays a one-time code, and stores the rotating refresh credential in the operating-system credential manager. Icecast uses the server credentials you configure on the Transmit page.

The **Transmit** page supports TXITY, SimTX, and Icecast as independent outputs. SimTX lets you choose an online server, persistent station or satellite, and antenna, then configure modulation, frequency, RF power in watts, audio gain, bandwidth, audio low-cut, and duty cycle. SimTX uses its own game ticket and TLS session; it does not depend on TXITY sign-in. MultiV reads live transmitter telemetry and sends periodic protocol pings while connected; the SimTX card displays frequency, forward power, VSWR, buffer level, and PA temperature. Live-server interoperability and long-duration stability still need validation.

## Start a transmission

1. Open **Transmit**.
2. Enter your station name, frequency, and signal type.
3. Choose an audio source.
4. Enable and configure at least one output provider.
5. Select **Start transmission**.

Only sign in to the account required by the provider you actually use. TXITY needs its Discord sign-in; SimTX has a separate account flow; Icecast needs server details.

MultiV uses one audio source at a time. It does not mix the microphone, desktop audio, and playlist together.

In **Advanced settings**, you can enable a repeating transmission restart cycle. At the configured interval, all enabled outputs stop together and start again using the same settings.

## Audio sources

- **Microphone**
- **Desktop audio** through Windows WASAPI or Linux PulseAudio/PipeWire monitor sources
- **Playlist** from audio files or a folder
- **TXITY Live Status** for spoken station counts, station names, live metrics, and UTC time

See the [audio and playlist guide](wiki/Audio-Sources.md) for supported formats and playlist behavior.

## Icecast outputs

Add up to eight Icecast destinations on the **Transmit** page. Each destination uses its server URL and mountpoint, source username, and source password. Choose a format and bitrate separately for every destination. Available formats depend on the encoders in the installed FFmpeg/PyAV build: MP3, AAC+ (HE-AAC), Ogg Vorbis, Ogg Opus, and Ogg FLAC. Ogg FLAC is lossless and has no bitrate setting.

TXITY, SimTX, and Icecast have independent enable switches. SimTX and Icecast can run without a TXITY session, using the selected microphone, desktop-audio, or playlist source. SimTX supports AM_DSB_FC, AM_DSB_SC, USB, LSB, NFM, and WFM audio modes. When the station mode is DRM, MultiV uses a fixed DecDRM transmission profile (Mode A, 10 kHz occupancy, 64-QAM stereo, long interleaving, 4.9 kHz real IF) and can route its Float32 output through SimTX USB with a 10 kHz bandwidth. Station metadata is editable in Advanced settings; the modulation profile remains fixed. The service description can use fixed text or the current song filename. Icecast is unavailable in DRM and CW modes. Each output maintains its own connection state. See the [Icecast output guide](wiki/Icecast-Outputs.md) for configuration and connection details.

## Signal modes

MultiV includes AM, sideband, NFM, FreeDV RADE V1, DRM (experimental), and CW. RADE V1 is transmit-only. Signal behavior and compatibility depend on the selected mode and simulator.

See the [signal mode reference](wiki/Signal-Modes.md) before using NFM, RADE, or DRM.

## Station controls

Use **Settings** to edit your station profile and logo. Use the **TXITY** menu to open the station directory.

MultiV also includes a browser control panel for station settings and transmission controls. The panel uses HTTP and is intended for a trusted local network only. Do not expose it to the public internet. See the [browser control panel guide](wiki/Browser-Control-Panel.md).

## Documentation

- [Reference guide](wiki/Home.md)
- [Audio sources and playlists](wiki/Audio-Sources.md)
- [Icecast outputs](wiki/Icecast-Outputs.md)
- [Built-in Icecast-compatible server](wiki/Built-in-Icecast-Server.md)
- [Signal modes](wiki/Signal-Modes.md)
- [Browser control panel](wiki/Browser-Control-Panel.md)
- [Configuration and command line](wiki/Configuration-and-CLI.md)
- [Provider support](ROADMAP.md)
- [SimTX account](wiki/SimTX-Account.md)



## Built-in Icecast-compatible server

Enable **Host a stream from MultiV** in the Icecast section to publish a stream from MultiV. Choose its audio format and bitrate, then configure the TCP port, mountpoint, optional listener password, and maximum simultaneous listeners. The server starts with audio transmission and stops when transmission stops.

Available formats depend on the encoders in the installed FFmpeg/PyAV build: Ogg Opus, Ogg Vorbis, AAC+ (HE-AAC), Ogg FLAC, and MP3. Ogg FLAC is lossless and has no bitrate setting. Ogg Opus is the preferred default when available. AAC+ requires the libfdk_aac encoder and is limited to 128 kbps.

The built-in server provides one HTTP mount. It is an embedded Icecast-compatible listener endpoint, not the full upstream Icecast daemon: it does not provide the full Icecast administration API, source protocol, relay configuration, multiple mounts, or statistics document.

The default bind address is all network interfaces. The local URL is `http://127.0.0.1:8000/live` when using the default port and mountpoint. Other devices on the LAN can use the host computer's LAN IP. Internet listeners may require router port forwarding and firewall access. Use a listener password when the stream should not be openly accessible.
