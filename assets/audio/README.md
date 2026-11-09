# The Africa Startup Ledger Theme

Original instrumental theme for the channel. It is generated from code in this
repository, contains no third-party samples, and is released under the same
licence as the repository.

## Files

| File | Format | Use |
|---|---|---|
| `ledger-theme-96s.wav` | 48 kHz, stereo, 24-bit PCM | Editing master; import into Resolve/Premiere. |
| `ledger-theme-96s.mp3` | 48 kHz stereo, 320 kbps | Quick review and fallback music bed. |
| `ledger-theme-96s-preview-30s.mp3` | 30-second preview, 192 kbps | Fast audition without loading the full master. |

## Musical details

- 100 BPM, 96 seconds, loop-friendly 4-chord progression: Fmaj7 / Cmaj7 / G6 / Am7.
- Warm pad, soft bass, marimba/kalimba-style plucks, restrained kick/clap/shaker.
- Sparse intro for the narrator, full groove in the body, quiet outro.
- No vocals, lyrics, or spoken word.

Measured on the 96-second WAV: mean volume approximately `-21.3 dB`, peak
approximately `-4.8 dB`. The mixer applies its own loudness normalization, so
this bed intentionally has headroom.

## Regenerate

The rendered files are committed so normal pipeline runs do not need numpy.

```bash
pip install -r requirements-audio.txt
python3 scripts/make_brand_music.py
```

The generator uses numpy and ffmpeg. Rendering takes roughly 25 seconds on the
current host.

## Using the theme

```bash
python3 scripts/voiceover.py \
  --from-sheet --limit 1 --music-provider bundled
```

`scripts/voiceover.py` loops the bed when the voice track is longer than 96
seconds, ducks it under the narrator, and exports the final mix at -16 LUFS /
-1.5 dBTP. The default music gain is `-10 dB` so the bed is audible; tune it in
`config/audio.yaml` or with `AUDIO_MUSIC_GAIN_DB`.

## Replacing the theme

The bundled theme is a default, not a permanent choice. To swap it, either
replace `ledger-theme-96s.mp3` with the new licensed track or point
`music.fallback_file` in `config/audio.yaml` at the new file. Keep the source
licence with the file, and re-check `music_gain_db` because a new track may be
mastered at a different level.
