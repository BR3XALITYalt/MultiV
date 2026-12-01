# Signal modes

Mode availability depends on the selected simulator and its transport. The details below describe the current TXITY path.

## NFM

MultiV generates the FM signal in software and sends it through TXITY's USB or LSB audio transport. TXITY does not provide native NFM.

| Profile | Occupied bandwidth | IF | Peak deviation | Voice band |
| --- | ---: | ---: | ---: | ---: |
| Standard | 9 kHz | 5 kHz | 2.5 kHz | 30-2,000 Hz |
| Wide | 11 kHz | 6 kHz | 2.5 kHz | 100-3,000 Hz |

Each profile leaves 500 Hz between the IF and the sum of peak deviation and the upper voice-band limit.

The **NFM transport bandwidth** setting requests a TXITY passband from 1 to 20 kHz. The default is 12 kHz. A narrower passband can clip the generated signal.

NFM works only in TXITY's 7.000-8.000 MHz room. An independent receiver test has not verified this signal path. TXITY filtering and receiver settings can affect the result. The selected IF shifts the audio transport so the entered frequency remains the channel centre.

## FreeDV RADE V1

RADE V1 uses the RADE C modem and LPCNet/FARGAN speech encoder.

MultiV converts the modem output to a real 8 kHz audio waveform, resamples it to 48 kHz, and sends it through TXITY's USB audio transport. The entered frequency is the USB suppressed-carrier reference. The RADE audio centre is 1.5 kHz, and the transport passband is 3 kHz.

The first time RADE starts, MultiV downloads a platform-specific encoder package from a MultiV release and verifies its SHA-256 checksum before installation. Prebuilt packages are available for Windows x64 and Linux x86_64. Encoding uses significant CPU time. MultiV buffers audio before keying and stops with an error if the encoder cannot keep up.

TXITY does not provide a RADE decoder or receive-audio stream to MultiV. RADE mode is transmit-only.

For reception in OpenWebRX+, select **RADEU** for a MultiV transmission. MultiV sends RADE in USB with the modem signal above the suppressed-carrier reference; **RADEL** is the lower-sideband variant. Do not select the generic **FreeDV** mode, which invokes the separate FreeDV 1600 decoder.

OpenWebRX+ also requires the external `webrx_rade_decode` executable. It is not included in the default `codec2` package. OpenWebRX+'s Feature Report must show `digital_voice_rade` as available. Build the tools-only decoder from [peterbmarks/radae_decoder](https://github.com/peterbmarks/radae_decoder) with `-DBUILD_GUI=OFF`, then install `build/tools/webrx_rade_decode` somewhere on the receiver's `PATH` and restart OpenWebRX+.

References: [FreeDV RADE](https://freedv.org/radio-autoencoder/) and [RADE C](https://github.com/freedv/rade_c). The runtime package includes BSD and Opus notices.

## DRM (experimental)

MultiV uses a fixed DecDRM transmission profile:

| Parameter | Value |
| --- | --- |
| Robustness mode | A |
| Occupancy | 10 kHz (occupancy 3) |
| MSC | 64-QAM |
| SDC | 16-QAM |
| Interleaving | Long (2 s) |
| MSC protection | B = 2, A = 0 |
| Real IF | 4.9 kHz |
| Output level | -15 dBFS, band-limited |
| Default service label | Name Here |
| Default service ID | 0x00704A |
| Audio | xHE-AAC stereo |
| Default language / programme type | English / Pop Music |
| Default ISO language / country | eng / vn |

The service label, service ID, language, programme type, and optional ISO language and country codes are editable in **Advanced settings**. The description source can be **Fixed Text** (default: **Description Here**) or **Song File Name**, which uses the current playlist filename without its extension. Input audio is normalized at -12 dBFS before encoding. The modulation and channel parameters remain fixed.

The selected microphone or supported playlist remains configurable. The output device and file paths from a standalone DecDRM station TOML are not used by MultiV: its bridge consumes the encoder's real-IF Float32 samples directly, then routes them to the enabled simulator outputs. SimTX uses USB with a 10 kHz bandwidth and zero audio low-cut to carry the already-generated DRM waveform.

64-QAM and stereo provide more capacity but need a stronger, cleaner channel. Long interleaving adds about 2 seconds of delay and improves resistance to fading.

DRM accepts microphone input and OGG, MP3, or FLAC playlists. It does not support desktop-audio loopback. WAV and AIFF playlist entries are skipped in DRM mode.

### Encoder setup

When DRM is selected, MultiV checks for the encoder and asks before installing missing dependencies.

On Windows and supported Linux architectures, setup can install the official Rust toolchain, download DecDRM 0.7.1 and its codec dependencies, and build the encoder. MultiV checks the Rust installer checksum before running it. The build requires Git, CMake, and a working C/C++ compiler. On Windows, the compiler must be provided by Microsoft C++ Build Tools with the **Desktop development with C++** workload. Linux distributions may require their compiler and CMake development packages to be installed first.

TXITY does not provide native DRM. MultiV sends the generated waveform through TXITY's DSB audio transport. An independent DRM receiver test has not verified this path.

See the [third-party notices](../drm_encoder/NOTICE.md) for the encoder and codec license details.

## CW

Select **CW** as the signal type. Enter the text in **CW message**, set the speed, and select **Repeat CW message** to send it continuously.

