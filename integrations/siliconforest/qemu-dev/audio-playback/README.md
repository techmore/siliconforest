# Guest sound on a Linux host (optional)

`sf_audio_playback.py` is the host end for sound from a QEMU guest (#32). The guest has no sound
device: `coreaudiod` writes to a pseudo-terminal (`COREAUDIOD_SPEAKER_DEVICE`), a guest program sends
those samples to `10.0.2.2`, and QEMU's user network delivers them to `127.0.0.1` here.

**Tested on the host only, with synthetic samples and a stand-in for `pw-cat`.** No guest has used
it and nothing has been played through PipeWire.

## Run

No option of a QEMU runner changes and nothing starts this by itself. It needs Python 3 and, to play,
`pw-cat` from PipeWire.

```sh
cd integrations/siliconforest/qemu-dev/audio-playback
python3 sf_audio_playback.py                                      # count only
python3 sf_audio_playback.py --sink file --output guest.wav       # silent, to a new file
python3 sf_audio_playback.py --sink pipewire --seconds 600        # audible
```

The guest end is `guest/media_check.py` of the media lab, which is not in this repository. Start the
lab's `bin/serve.py` and VM as its report says, so that `/tmp/m.py` is in the guest. Then, in a guest
terminal (the script connects to its port plus one; this leaves the lab's own 8097 and 8098 alone):

```sh
SF_MEDIA_PORT=8107 /opt/homebrew/bin/python3 /tmp/m.py bridge
```

Play something in another guest terminal, for example `sftone -r 48000 -f 440 -s 3 -d 20 -n test`.
Ctrl-C ends either side. The lab's script then says `no report`, as there is no web server on 8107.
Any other sender works too: one TCP connection, raw signed 16-bit little-endian stereo at 48000 Hz.

## Bounds

- Without `--sink pipewire` nothing is audible. The PipeWire stream starts with the guest's first
  sound, at `--volume` 0.25: the lab's bridge sets the guest's own level to 100.
- It listens on `127.0.0.1` only and takes one connection from a program of this user named
  `qemu-system-*` (`--peer`), so a web page or another user cannot play sound through it. It does not
  tell two of your QEMU machines apart.
- Sound goes one way. It never records, never writes to the guest, and changes no default device,
  routing or PipeWire setting. WirePlumber is asked not to remember the stream's level or target.
- A run ends after `--seconds` (at most 3600), and takes no more samples than that time holds.
- With PipeWire at most 0.5 s is queued, plus a 32 KiB pipe and PipeWire's own 50 ms. When the guest
  runs ahead the oldest sound is dropped; when it falls behind silence is added. Both are counted
  at the end and can be heard as gaps, which an emulated (TCG) guest may well cause.

Tests: `python3 -m unittest tests.test_qemu_audio_playback -v` from the repository root.
