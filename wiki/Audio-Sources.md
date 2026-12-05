# Audio sources and playlists

MultiV uses one audio source for each transmission. It does not combine the microphone, desktop audio, and playlist into a single mix.

## Microphone

Open **Transmit**, select **Microphone**, and choose an input device.

## Desktop audio

Select **Desktop audio** and choose a Windows playback device. Desktop-audio capture is not available in DRM mode.


## TXITY Live Status

Select **TXITY Live Status** to generate spoken station updates instead of using a microphone or playlist. MultiV reads the public TXITY station listing, announces the current station count and station names, reports the available client and session metrics, then reads the current UTC time.

The announcement is synthesized as MP3 directly through Oddcast's genC.php endpoint. Individual speech requests are paced 1.5 seconds apart, and failed or rate-limited requests use an increasing retry delay. The station status refreshes once per minute while transmitting. The generated audio is sent through the enabled TXITY, SimTX, and Icecast outputs like any other selected audio source. The input-method list keeps this option visible in every signal mode, but transmission cannot start with this source selected while CW or DRM is active.

## Playlists

Select **Playlist** and add audio files or a folder. MultiV supports:

- MP3
- WAV
- FLAC
- OGG
- Opus
- M4A
- AIFF

Use **Shuffle playlist** to randomize playback order and **Loop playlist** to repeat the list.

When files in an imported folder change, MultiV refreshes the folder's contents. Changes to the active playlist take effect the next time playback starts.

### DRM restrictions

DRM mode accepts microphone input and OGG, MP3, or FLAC playlists. It does not accept desktop-audio loopback. WAV and AIFF entries are skipped while DRM is selected.

