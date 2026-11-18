# Voice, Music, and Brand Assets

Operational guide for the audio and visual identity of **The Africa Startup Ledger**.

## 1. Quick start

```bash
# Check tools and whether the API key/voice ID are configured
python3 scripts/voiceover.py --check

# List the voices available to the ElevenLabs account
python3 scripts/voiceover.py --list-voices

# Plan a single record without spending credits or calling the API
python3 scripts/voiceover.py --from-sheet --limit 1 --dry-run

# Generate the latest script from Google Sheets
python3 scripts/voiceover.py --from-sheet --limit 1

# Generate up to three records, skipping ones that already have a mix,
# and write the audio path/status back to shorts_scripts
python3 scripts/voiceover.py --from-sheet --limit 3 --only-missing --update-sheet

# Generate from a local text file and force the bundled theme
python3 scripts/voiceover.py \
  --text-file /tmp/script.txt \
  --name sample-brief \
  --music-provider bundled

# Regenerate the original music bed (optional; assets are committed)
pip install -r requirements-audio.txt
python3 scripts/make_brand_music.py

# Preview the MEGA archive command without uploading (optional)
python3 scripts/upload_mega.py --source output/audio --dry-run
```

The first real run needs:

```bash
export ELEVENLABS_API_KEY="..."
export ELEVENLABS_VOICE_ID="..."
export SHEET_ID="..."
export GOOGLE_SERVICE_ACCOUNT_JSON="/path/to/service-account.json"
```

## 2. How `config/channel.yaml` is consumed

`config/channel.yaml` is the single source of truth for channel identity. It is loaded by `scripts/title_utils.py:load_channel_metadata()` and used by:

| Consumer | What it reads |
|---|---|
| `scripts/title_utils.py` | Channel name, tagline, description, keywords, hashtags, title rules, and brand defaults for fallback titles/descriptions. |
| `scripts/opencode_pipeline.py` | Injects the channel name, tagline, description, keywords, hashtags, and title rules into the script prompt and uses them for fallback descriptions and hashtags. |
| `scripts/gen_news_style.py`, `scripts/generate_content.py` | Deterministic fallback generators use the channel name and hashtags. |
| `scripts/voiceover.py` / `config/audio.yaml` | Audio settings are separate; `channel.brand.music_theme` points at the active bundled theme for reference. |

To rebrand, edit the `channel:` block. The nested `brand:` block is deep-merged with safe defaults, so you can override one colour or one asset path without replacing the rest. The `availability:` block is documentation only; it is not used at runtime.

Important brand fields:

```yaml
channel:
  brand:
    short_name: "ASL"
    colors:
      ink: "#071A2B"
      gold: "#E8B44A"
      ivory: "#F6EEDC"
      teal: "#1C9C8F"
    assets:
      logo_mark_svg: "assets/brand/logo-mark.svg"
      logo_mark_transparent_svg: "assets/brand/logo-mark-transparent.svg"
      logo_horizontal_svg: "assets/brand/logo-horizontal.svg"
      logo_stacked_svg: "assets/brand/logo-stacked.svg"
      logo_mark_png: "assets/brand/logo-mark-1024.png"
      logo_horizontal_png: "assets/brand/logo-horizontal-4096.png"
      logo_stacked_png: "assets/brand/logo-stacked-2048.png"
      end_card_1080p: "assets/brand/end-card-1920x1080.png"
      end_card_4k: "assets/brand/end-card-3840x2160.png"
    music_theme: "assets/audio/ledger-theme-miromax-loop.mp3"
```

## 3. Why voice and music are separate

ElevenLabs text-to-speech returns a **dry voice track**. It does **not** attach a music bed to a TTS generation. The TTS `audio_effects` object can add a background **noise** bed, reverb, distance, filtering, and panning, but it is not a music composition feature. Confirmed against the official API reference:

- `POST https://api.elevenlabs.io/v1/text-to-speech/{voice_id}`
- `POST https://api.elevenlabs.io/v1/music`

The correct workflow is:

1. Normalize the script for speech.
2. Generate the voice with TTS.
3. Generate or select an instrumental bed.
4. Mix the two with ffmpeg sidechain ducking.
5. Loudness-normalize to a video-editing-friendly master.

`scripts/voiceover.py` does all five steps and writes separate stems plus the final mix.

## 4. ElevenLabs setup

### 4.1 API key and voice

1. Create an ElevenLabs account and an API key.
2. Pick a voice in the Voice Library, clone a voice you have explicit rights to use, or create a new synthetic voice with [Voice Design](VOICE_DESIGN_PROMPT.md).
3. Copy the voice ID. It is the long identifier in the voice URL, not the display name.
4. Set the values in the environment or in `config/audio.yaml`:

```yaml
voice:
  voice_id: "your_voice_id"
  model_id: eleven_multilingual_v2
  output_format: mp3_44100_192
```

`ELEVENLABS_VOICE_ID` overrides the YAML. Never commit the API key.

If you do not have a licensed voice yet, use the tuned [Voice Design prompt](VOICE_DESIGN_PROMPT.md). It creates a new synthetic narrator without cloning a real person and returns a normal voice ID for this pipeline.

### 4.2 Models and formats

- `eleven_multilingual_v2` is the stable long-form model used by default. It is a good fit for 90-second factual news reads.
- `eleven_v4` can be selected with `ELEVENLABS_TTS_MODEL=eleven_v4` after you verify the account has access and the voice sounds right. The script cleanup and mixing are model-independent.
- `mp3_44100_192` requires the Creator tier or above. The script automatically retries at `mp3_44100_128` if the account rejects 192 kbps.
- PCM/WAV at 44.1 kHz requires Pro tier or above. The default MP3 is decoded to 48 kHz PCM for mixing anyway.

### 4.3 Voice settings

The defaults in `config/audio.yaml` are tuned for a calm news read:

```yaml
voice_settings:
  stability: 0.45
  similarity_boost: 0.80
  style: 0.0
  use_speaker_boost: true
```

- Raise `stability` for a flatter, more consistent read.
- Lower it slightly if the voice sounds too flat, but verify factual pronunciation.
- Keep `style` at `0` for news. Style exaggeration can distort names and numbers.
- Do not use speed changes to fix a long script; cut words instead.

### 4.4 Pronunciation dictionaries

If a company or founder name is consistently wrong, create an ElevenLabs pronunciation dictionary and add its locator to `voice.pronunciation_dictionary_locators`. Do not add phonetic spellings to the script: they would appear in captions and on-screen text.

## 5. Script optimization for TTS

The active prompt is `prompts/pipeline/generate_script.md`. It now requires the `voiceover_script` field to be clean spoken prose:

- Plain text, no Markdown, hashtags, URLs, emojis, speaker labels, or stage directions.
- No SSML or audio tags. Punctuation is the pacing control.
- One fact per sentence, most sentences under 22 words.
- Symbols written as words: “12 million dollars”, “Kenyan shillings”, “percent”, “and”.
- No visual references (“as you can see”, “this chart”).
- No calls to action. The closing line is factual.
- Target 200–230 words, roughly 85–95 seconds at a natural news pace.

`scripts/tts_text.py` is a deterministic safety net. It:

- Removes Markdown, links, emails, hashtags, production labels, and bracketed stage directions.
- Expands currencies (`$12M`, `KSh 500M`, `₦2.5B`, `US$1.5B`, and others) into spoken words.
- Expands `%`, `&`, `+`, `=`, and common abbreviations.
- Preserves decimals (`1.5` does not become `1. 5`).
- Chunks long text at sentence boundaries.
- Estimates duration to size the music bed.

It never adds a fact or changes a company, amount, investor, round, or country.

## 6. Output files

Each run writes a self-contained folder under `output/audio/<slug>/`:

| File | Format | Use |
|---|---|---|
| `script.txt` | UTF-8 | The spoken script, stored next to the audio for a self-contained archive. |
| `mix.wav` | 48 kHz, stereo, 24-bit PCM | Primary editing master; import into Resolve/Premiere. |
| `mix.mp3` | 48 kHz stereo, 320 kbps | Review, upload, or quick sharing. |
| `voice.wav` | 48 kHz mono, 24-bit PCM | Dry voice stem for re-editing or alternate music. |
| `music.mp3` | 320 kbps (or Eleven Music output) | Music stem for re-balancing. |
| `metadata.json` | JSON | Provider, voice ID, model, script hash, durations, and file paths. |

`shorts_scripts` also gets three operational columns: `Audio Path`, `Audio Status`, and `Audio Generated At`. Use `--update-sheet` to fill them after a successful mix. Matching is by `Deal ID`, then exact script text, then startup name. The workflow audio step enables this automatically.

The mix has a 600 ms voice delay, a 2 s tail, a 1.5 s fade-in, and a 3 s fade-out. The music bed is ducked under the voice with `sidechaincompress` and the final mix is normalized to **-16 LUFS**, **-1.5 dBTP**, LRA 11. These are sensible web-video targets; adjust `config/audio.yaml` if the edit needs a different standard.

`mix.music_gain_db` defaults to **-14 dB** for the current Miromax theme. The track is mastered at about -13 LUFS with a -0.1 dBTP peak, so it needs more attenuation than the original theme. At -14 dB the ducked bed sits at roughly the same level the original theme reached at -10 dB. The earlier `-22 dB` setting made the original bed effectively inaudible after ducking. Adjust the gain in `config/audio.yaml`, or override it for one run with `AUDIO_MUSIC_GAIN_DB`, for example:

```bash
AUDIO_MUSIC_GAIN_DB=-10 python3 scripts/voiceover.py --from-sheet --limit 1
```

### Re-rendering after a theme change

`metadata.json` records `music.theme_source` and `music.theme_sha256`, so every
mix states which bed it used. The runner logs the same identity on the
`Music bed:` line.

Rendering respects the sheet: rows whose `Audio Status` is `ready` are skipped,
so a normal run never re-bills an episode. To re-voice a specific set of
episodes after changing the theme:

```bash
python3 scripts/voiceover.py --from-sheet --force --only Minicor,OmniRetail --update-sheet
```

`--force` re-renders rows the sheet marks ready and overwrites the local mix.
The workflow equivalent is **Actions → Full Pipeline → Run workflow** with
`regenerate` set to `Minicor,OmniRetail`; that re-runs research, rewrites the
scripts, clears their old `Audio *` columns, re-voices, and replaces the MEGA
copy (`output/audio` only ever contains the current run's episodes, so the
upload always overwrites).

## 7. Music options

### 7.1 Eleven Music (opt-in when the plan supports it)

Set `music.provider: elevenlabs` to use model `music_v2_5`. The script requests an instrumental bed sized to the voice plus the mix tail, using a warm Afrobeat-inspired prompt. Eleven Music is a **paid** feature; if the account cannot use it, the script logs the reason and falls back to the bundled theme.

Important API detail: the Music API does not allow `seed` together with a text `prompt`, so the script does not send a seed. Output format is requested at 192 kbps and retried at 128 kbps if the plan rejects it.

### 7.2 Bundled theme (default)

The active default is `assets/audio/ledger-theme-miromax-loop.mp3`, a 60-second
loop edit of the full `assets/audio/ledger-theme-miromax.mp3` download
(`miromaxmusic-african-music-589896.mp3`):

- Loop edit: 60.0 seconds, 44.1 kHz stereo, 320 kbps MP3, -12.9 LUFS, -0.1 dBTP.
- Full source: 73.8 seconds, 44.1 kHz stereo, 256 kbps MP3, -13.0 LUFS, -0.1 dBTP.
- The raw track fades out over its final ~10 seconds, so looping it directly
  would leave a silent gap. The loop edit trims at 62 seconds and crossfades the
  last 2 seconds with the first 2 seconds (30 bars at ~120 BPM).
- Default mix gain: `-14 dB`.
- Licensed under the [Pixabay Content License](https://pixabay.com/service/license-summary/), which permits monetized YouTube use. Keep the repository private and do not redistribute the raw MP3 as a standalone download. Suggested credit: "Music: 'African Music' by MiroMaxMusic via Pixabay."

Use it as the default bed:

```bash
python3 scripts/voiceover.py --from-sheet --limit 1 --music-provider bundled
```

The mixer loops the bed if the voice is longer than the available music.

The original 96-second instrumental remains at
`assets/audio/ledger-theme-96s.wav` and `.mp3` as an alternate. It is generated
by `scripts/make_brand_music.py`, contains no third-party samples, and uses the
repository licence. Its musical details are in
[`assets/audio/README.md`](../assets/audio/README.md).

To replace the active theme permanently, replace
`assets/audio/ledger-theme-miromax-loop.mp3` or point `music.fallback_file` in
`config/audio.yaml` at the new file, and update `channel.brand.music_theme` in
`config/channel.yaml`. The mixer loops short beds automatically. The new
track's mastering level may differ, so re-check `music_gain_db` after a swap.

### 7.3 Custom music

```bash
python3 scripts/voiceover.py \
  --text-file /tmp/script.txt \
  --name sample \
  --music-file /path/to/licensed-track.wav
```

Only use music you have the rights to monetize. The original 96-second theme
is original to this repository; the active Miromax theme is used under the
Pixabay Content License. See
[`assets/audio/README.md`](../assets/audio/README.md) for the source and
attribution details.

### 7.4 Voice only

```bash
python3 scripts/voiceover.py --text-file /tmp/script.txt --name sample --no-music
```

## 8. Brand assets

All assets live in `assets/brand/`:

| Asset | Size / format | Use |
|---|---|---|
| `logo-mark.svg` | vector, 1024×1024 | Primary avatar/social mark with ink tile. |
| `logo-mark-1024.png` | 1024×1024 RGBA | YouTube avatar, thumbnails, lower thirds. |
| `logo-mark-2048.png`, `logo-mark-4096.png` | high-resolution RGBA | Print/export or high-DPI overlays. |
| `logo-mark-transparent.svg` | vector, transparent | Overlay on dark video/photo. |
| `logo-mark-mono-ink.svg` | vector, transparent | One-colour use on light backgrounds. |
| `logo-mark-mono-ivory.svg` | vector, transparent | One-colour use on dark photography. |
| `logo-horizontal.svg` / `logo-horizontal-4096.png` | 2400×800 viewBox, 4096 px PNG | Title cards, banners, descriptions. |
| `logo-stacked.svg` / `logo-stacked-2048.png` | 1600×1600 viewBox, 2048 px PNG | Square posts and end cards. |
| `end-card.svg` | 1920×1080 vector | Master end card. |
| `end-card-1920x1080.png` | 1080p PNG | Direct import into a 1080p timeline. |
| `end-card-3840x2160.png` | 4K PNG | 4K timeline or downscaled 1080p. |

Design: a gold/ivory “A” built from ledger strokes, a teal crossbar, and an ink tile. Palette: ink `#071A2B`, gold `#E8B44A`, ivory `#F6EEDC`, teal `#1C9C8F`.

To render after editing an SVG:

```bash
cd assets/brand
rsvg-convert -w 1920 -h 1080 end-card.svg -o end-card-1920x1080.png
rsvg-convert -w 3840 -h 2160 end-card.svg -o end-card-3840x2160.png
rsvg-convert -w 4096 logo-horizontal.svg -o logo-horizontal-4096.png
```

## 9. Open-source voice cloning assessment

ElevenLabs remains the primary provider for quality, speed, and operational simplicity. This section is for a future self-hosted/GPU fallback.

| Project | Code/weights licence | Cloning | Hardware | Commercial notes |
|---|---|---|---|---|
| **Chatterbox** (Resemble AI) | MIT | Yes, short reference clip | CPU/GPU; 0.5B model | MIT permits commercial use, but upstream was retired/unmaintained in Aug 2026. Treat as a frozen fallback and audit the code you deploy. |
| **OpenVoice** (MyShell) | MIT | Tone-colour cloning | CPU/GPU | Permissive and lightweight. Quality and emotion transfer are below ElevenLabs. Good CPU fallback if a reference clip is available. |
| **Zonos v0.1** (Zyphra) | Apache-2.0 | Yes, 10–30 s reference | GPU strongly recommended; 1.6B model | High-quality 44.1 kHz output and expressive controls. Apache-2.0 is commercial-friendly. Needs a GPU host. |
| **CosyVoice 2/3** (FunAudioLLM) | Apache-2.0 | Zero-shot cloning | GPU | Strong multilingual/zero-shot system. English is supported, but the project is Chinese-first; test English names and accents. |
| **Coqui XTTS-v2** | CPML | Yes | GPU/CPU | **Non-commercial** licence. Do not use for a monetized channel without a separate commercial licence. |
| **F5-TTS** | Code MIT; official weights CC-BY-NC | Yes | GPU | **Official pretrained weights are non-commercial.** Fine for research, not for monetized output unless you train on licensed data. |
| **Piper** | MIT engine; per-voice licences vary | No | CPU | Fast CPU TTS, but no cloning. Check each voice's licence before monetizing. |
| **Kokoro** | Apache-2.0 | No | CPU | High-quality lightweight TTS, but no cloning. Good for scratch/timing tracks, not identity matching. |

### Recommendation

1. **Narrator now:** ElevenLabs Voice Design (see [the tuned prompt](VOICE_DESIGN_PROMPT.md)) or a licensed Professional Voice Clone. Voice Design avoids cloning consent and works with this pipeline; PVC is higher quality.
2. **Production now:** ElevenLabs TTS + bundled theme. This is the committed default and needs no paid Music API.
3. **Production later:** ElevenLabs TTS + Eleven Music when the plan supports it. Switch `music.provider` to `elevenlabs`.
4. **Self-hosted quality:** Zonos v0.1 or CosyVoice on a CUDA GPU host. Both are Apache-2.0; test the exact English/African-name pronunciation and measure latency.
5. **Lightweight CPU fallback:** OpenVoice. Lower quality, but MIT and CPU-capable.
6. **Avoid for monetized output:** Coqui XTTS-v2 and F5-TTS official weights without a commercial licence.

This host is **ARM64, 8 GB RAM, no NVIDIA GPU, Python 3.14**, and has no PyTorch. Local cloning is not practical here. Run a GPU-oriented model on a separate host and call it through the `local.command` template:

```yaml
provider: command
local:
  command: >-
    python /opt/zonos/run_tts.py
    --text-file {text_file}
    --reference {reference_audio}
    --out {output_file}
  reference_audio: /secure/reference-voice.wav
  timeout_seconds: 900
```

The command must write a WAV file to `{output_file}`. `voiceover.py` then normalizes it and runs the same mix. Never point `reference_audio` at a voice you do not have written permission to clone.

## 10. GitHub Actions and secrets

Add these repository secrets:

| Secret | Required | Purpose |
|---|---|---|
| `ELEVENLABS_API_KEY` | For audio generation | TTS and optional Eleven Music. |
| `ELEVENLABS_VOICE_ID` | For audio generation | The licensed channel voice. |
| `SHEET_ID` | Already required | Reads `shorts_scripts`. |
| `GOOGLE_SERVICE_ACCOUNT_JSON` | Already required | Google Sheets access. |
| `MEGA_EMAIL` | For MEGA archive | MEGA account email. |
| `MEGA_PASSWORD` | For MEGA archive | MEGA password; obscured at runtime. |
| `MEGA_PASSWORD_OBSCURED` | Optional alternative | Pre-obscured password from `rclone obscure`. |
| `MEGA_2FA` | Optional/manual only | A current time-based code; not suitable for scheduled runs. |
| `MEGA_2FA_SECRET` | Optional automation | Base32 TOTP secret; the script generates a fresh code per upload. |

The workflow exposes the ElevenLabs values as job-level environment variables and only runs the audio step when both are present. It runs `--from-sheet --limit 3 --only-missing --update-sheet`, so the sheet records the audio path/status. Generated audio is uploaded as a workflow artifact; it is not committed to Git. See `.github/workflows/full-pipeline.yml`.

When MEGA credentials are present, the same workflow also archives `script.txt`, the voice stem, both mix formats, and `metadata.json` under `mega:<MEGA_REMOTE_PATH>/<slug>/`. See [MEGA_UPLOAD.md](MEGA_UPLOAD.md) for setup, the 2FA caveat, and troubleshooting. The MEGA step is non-fatal so a storage outage does not discard a finished audio run.

To verify the secrets without running the full pipeline, open **Actions → ElevenLabs Audio Test → Run workflow**. That manual-only workflow uses a fixed sample script and the bundled theme, then uploads its audio artifact. If MEGA is configured, it also uploads to `<MEGA_REMOTE_PATH>/test/`. It does not read or write the Google Sheet.

Add the audio secrets with GitHub CLI (paste each value when prompted), or use **Settings → Secrets and variables → Actions → New repository secret**:

```bash
gh secret set ELEVENLABS_API_KEY --repo j2sleek/content-factory
gh secret set ELEVENLABS_VOICE_ID --repo j2sleek/content-factory
gh secret set MEGA_EMAIL --repo j2sleek/content-factory
gh secret set MEGA_PASSWORD --repo j2sleek/content-factory
```

Optional repository variables: `ELEVENLABS_TTS_MODEL` (for example `eleven_v4`), `ELEVENLABS_MUSIC_PROVIDER` (`elevenlabs`, `bundled`, or `none`), and `MEGA_REMOTE_PATH` (default `AfricaStartupLedger/audio`). The workflow defaults `ELEVENLABS_MUSIC_PROVIDER` to `bundled`, so no Music API plan is required.

## 11. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `ELEVENLABS_API_KEY is not set` | Missing secret | Add the repository secret or export it locally. |
| `No voice ID configured` | Blank `voice.voice_id` | Set `ELEVENLABS_VOICE_ID` or edit `config/audio.yaml`. |
| TTS returns 401/403 | Bad key or plan limitation | Recheck the key; confirm the account tier for 192 kbps/PCM. |
| Music falls back to bundled | Music API requires a paid plan, or the prompt/model is rejected | Upgrade the plan or keep `music.provider: bundled`. |
| Mix is too quiet/too loud | Target loudness or gain mismatch | Adjust `mix.loudness.target_lufs`, `music_gain_db`, or `voice_gain_db`. |
| Music is barely audible | Bed gain too low for the track's mastering | Raise `music_gain_db` (default is `-14`) or use `AUDIO_MUSIC_GAIN_DB`. |
| Music overwhelms the voice | Ducking not strong enough | Lower `music_gain_db` or raise `ducking.ratio` / lower `threshold`. |
| MEGA upload says rclone is missing | Binary not installed on the runner | `bash scripts/install_rclone.sh`. |
| MEGA upload fails on a scheduled run | Stale code or email/SMS 2FA | Use `MEGA_2FA_SECRET` for TOTP or a dedicated account without 2FA; see [MEGA_UPLOAD.md](MEGA_UPLOAD.md). |
| `make_brand_music.py` fails on numpy | Audio extras not installed | `pip install -r requirements-audio.txt`. |
| SVG text renders with a fallback font | Inter not installed | Install Inter, or edit the `font-family` fallback. |
| `shorts_scripts` cannot be read | Missing Google credentials | Set `SHEET_ID` and `GOOGLE_SERVICE_ACCOUNT_JSON`, or use `--text-file`. |

## 12. MEGA audio archive

The full pipeline and the manual audio test can archive finished audio to MEGA
with rclone. Configure `MEGA_EMAIL`, `MEGA_PASSWORD` (or
`MEGA_PASSWORD_OBSCURED`), and the optional `MEGA_REMOTE_PATH` variable. The
production layout is `mega:<MEGA_REMOTE_PATH>/<slug>/`; the manual test uses
`mega:<MEGA_REMOTE_PATH>/test/<slug>/`.

```bash
python3 scripts/upload_mega.py --check
python3 scripts/upload_mega.py --source output/audio --dry-run
```

See [MEGA_UPLOAD.md](MEGA_UPLOAD.md) for account setup, the important 2FA
caveat, and troubleshooting.

## 13. Licensing and consent

- **Voice:** Only clone a voice with explicit, documented consent from the speaker. A public figure's voice is not automatically licensed for commercial impersonation. Review the provider's terms for the specific voice and plan.
- **Music:** Eleven Music output is subject to ElevenLabs' terms and your plan. The active Miromax theme is used under the Pixabay Content License; see [`assets/audio/README.md`](../assets/audio/README.md). The original 96-second alternate is original to this repository and uses the repository licence.
- **Open-source models:** A permissive code licence does not always cover the pretrained weights or the training data. Check both. XTTS-v2 (CPML) and F5-TTS official weights (CC-BY-NC) are not suitable for monetized output without separate permission.
- **Output:** Keep the `metadata.json` for each published brief so you can trace the voice, model, script hash, and music source.
