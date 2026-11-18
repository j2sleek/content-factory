# Complete Step-by-Step Deployment Guide

This guide is for deploying the African Startup Funding Pipeline using **GitHub Actions + Apps Script + Google Sheets (100% Free)**. No GCP billing required.

## Table of Contents
1. [Prerequisites](#prerequisites)
2. [Environment Variables & Secrets](#environment-variables--secrets)
3. [Step 1: Google Sheets Setup](#step-1-google-sheets-setup)
4. [Step 2: Google Apps Script Router Setup](#step-2-google-apps-script-router-setup)
5. [Step 3: GitHub Secrets Configuration](#step-3-github-secrets-configuration)
6. [Step 4: Test the Pipeline](#step-4-test-the-pipeline)
7. [Step 5: Channel metadata and YouTube titles](#step-5-channel-metadata-and-youtube-titles)
8. [Step 6: Enable Daily Automation](#step-6-enable-daily-automation)
9. [Troubleshooting](#troubleshooting)
10. [Monitoring & Maintenance](#monitoring--maintenance)

---

## Prerequisites

Before starting, ensure you have:
- [ ] Google Account (for Sheets & Apps Script)
- [ ] GitHub Account with access to [j2sleek/content-factory](https://github.com/j2sleek/content-factory)
- [ ] Repository already cloned/pushed (done)
- [ ] SSH access to GitHub configured (done)

---

## Environment Variables & Secrets

### GitHub Secrets (Required for the core pipeline)
Go to: `https://github.com/j2sleek/content-factory/settings/secrets/actions`

| Secret Name | Where to Get | Description |
|-------------|---------------|-------------|
| `APPS_SCRIPT_ROUTER_URL` | Step 2.7 | Apps Script Web App URL (ends with `/exec`) |
| `SHEET_ID` | Step 1.3 | Google Sheet ID from URL |
| `GOOGLE_SERVICE_ACCOUNT_JSON` | Step 1.6 | Entire contents of service account JSON file |
| `ELEVENLABS_API_KEY` | [elevenlabs.io](https://elevenlabs.io) | Optional: enables voiceover generation. The pipeline runs without it and skips the audio step. |
| `ELEVENLABS_VOICE_ID` | ElevenLabs voice page | Optional: the licensed channel voice ID. Required with the API key for audio. |
| `MEGA_EMAIL` | MEGA account | Optional: enables the MEGA audio archive. |
| `MEGA_PASSWORD` | MEGA account | Optional: MEGA password, obscured at runtime. Use `MEGA_PASSWORD_OBSCURED` instead if preferred. |
| `MEGA_PASSWORD_OBSCURED` | `rclone obscure -` | Optional alternative to `MEGA_PASSWORD`; only used when `MEGA_PASSWORD` is empty. Must be the obscured output, not the plain password. |
| `MEGA_2FA` | MEGA account | Optional: a current time-based code for a one-off manual run; not suitable for scheduled uploads. |
| `MEGA_2FA_SECRET` | MEGA authenticator setup | Optional: base32 TOTP secret; the script generates a fresh code per upload. |

### GitHub Variables (Optional)
Go to: `https://github.com/j2sleek/content-factory/settings/variables/actions`

| Variable Name | Value | Description |
|---------------|-------|-------------|
| `OPENCODE_MODEL` | `big-pickle` | Model for AI content generation |
| `MEGA_REMOTE_PATH` | `AfricaStartupLedger/audio` | Base MEGA folder for archived audio. |

### Apps Script Properties (Required)
Go to: Apps Script Project > Project Settings > Script Properties

| Property | Where to Get | Description |
|----------|---------------|-------------|
| `SHEET_ID` | Step 1.3 | Same as GitHub secret |

### Local Environment (.env for testing)
Create `.env` in project root (never commit):

```bash
APPS_SCRIPT_ROUTER_URL=https://script.google.com/macros/s/YOUR_SCRIPT_ID/exec
SHEET_ID=your_sheet_id
GOOGLE_SERVICE_ACCOUNT_JSON=/path/to/service-account.json
```

---

## Step 1: Google Sheets Setup

### 1.1 Create Google Sheet
1. Go to [sheets.google.com](https://sheets.google.com)
2. Click `+ Blank` to create new spreadsheet
3. Rename to: `Content Factory - African Funding`

### 1.2 Get Sheet ID
Copy from URL:
```
https://docs.google.com/spreadsheets/d/[SHEET_ID_HERE]/edit
```
Save this ID for later steps.

### 1.3 Create Service Account
1. Go to [console.cloud.google.com/iam-admin/serviceaccounts](https://console.cloud.google.com/iam-admin/serviceaccounts)
2. Select your project (or create one - no billing required for this)
3. Click `+ CREATE SERVICE ACCOUNT`
4. Fill in:
   - Service account name: `content-factory-scraper`
   - Service account ID: (auto-filled)
   - Description: `Service account for Content Factory pipeline`
5. Click `CREATE AND CONTINUE` (skip roles/permissions)
6. Click `DONE`

### 1.4 Download Service Account Key
1. Click on the service account you just created
2. Go to `Keys` tab
3. Click `ADD KEY` > `Create new key`
4. Key type: `JSON`
5. Click `CREATE`
6. Save the downloaded JSON file securely - **NEVER commit this to Git**

### 1.5 Share Sheet with Service Account
1. Open your Google Sheet
2. Click `Share` button (top right)
3. Paste the service account email (e.g., `content-factory-scraper@project-id.iam.gserviceaccount.com`)
4. Set permission to `Editor`
5. Uncheck `Notify people`
6. Click `Share`

---

## Step 2: Google Apps Script Router Setup

### 2.1 Create Apps Script Project
1. Go to [script.google.com](https://script.google.com)
2. Click `+ New project`
3. Rename project to: `Content Factory Router`

### 2.2 Add Code Files
1. Delete default content in `Code.gs`
2. Copy entire contents from `apps-script/Code.gs` in your repo and paste
3. Click gear icon (`Project Settings`) bottom left
4. Check `Show "appsscript.json" manifest file in editor`
5. Go back to editor, click `appsscript.json` tab
6. Replace contents with `apps-script/appsscript.json` from repo

### 2.3 Set Script Properties
1. Go to `Project Settings` > `Script Properties`
2. Click `Add script property`
3. Add:
   - Property: `SHEET_ID`
   - Value: Your Sheet ID from Step 1.2
4. Click `Save script properties`

### 2.4 Deploy as Web App
1. Click `Deploy` > `New deployment`
2. Click gear icon next to "Type" > Select `Web app`
3. Fill in:
   - Description: `Content Factory Pub/Sub Router v1`
   - Execute as: `Me (your-email@gmail.com)`
   - Who has access: `Anyone`
4. Click `Deploy`
5. Click `Authorize access` and complete OAuth flow
6. **Copy the Web app URL** - this is your `APPS_SCRIPT_ROUTER_URL`
   - Format: `https://script.google.com/macros/s/AKfyc.../exec`

### 2.5 Initialize Sheets
1. In Apps Script editor, select function `setupSheets` from dropdown (top toolbar)
2. Click `Run` button
3. Check your Google Sheet - you should now see tabs: `raw_deals`, `normalized_deals`, `shorts_scripts`, `weekly_roundup`, `pipeline_state`, `errors`
4. Check `Executions` tab for any errors

---

## Step 3: GitHub Secrets Configuration

### 3.1 Add Secrets
Go to: `https://github.com/j2sleek/content-factory/settings/secrets/actions`

Click `New repository secret` for each:

| Name | Value |
|------|-------|
| `APPS_SCRIPT_ROUTER_URL` | Web app URL from Step 2.4 |
| `SHEET_ID` | Sheet ID from Step 1.2 |
| `GOOGLE_SERVICE_ACCOUNT_JSON` | Open downloaded JSON file, copy entire contents (including `{}`), paste as-is |

### 3.2 Verify
All three secrets should appear in the list (values hidden).

### 3.3 Audio secrets (optional)
The audio step is skipped until both ElevenLabs values exist. Add them after the core pipeline works:

```bash
gh secret set ELEVENLABS_API_KEY --repo j2sleek/content-factory
gh secret set ELEVENLABS_VOICE_ID --repo j2sleek/content-factory
```

Paste each value when prompted. If GitHub CLI is not installed, use **Settings → Secrets and variables → Actions → New repository secret** in the repository. The committed default is `music.provider: bundled`, so no paid Music API is required. To use Eleven Music later, set the repository variable `ELEVENLABS_MUSIC_PROVIDER=elevenlabs`.

### 3.4 MEGA archive (optional)
The MEGA upload step is skipped until `MEGA_EMAIL` and a MEGA password exist. Add them after audio generation works:

```bash
gh secret set MEGA_EMAIL --repo j2sleek/content-factory
gh secret set MEGA_PASSWORD --repo j2sleek/content-factory
```

Optionally set the repository variable `MEGA_REMOTE_PATH` (default `AfricaStartupLedger/audio`). The production layout is `mega:<MEGA_REMOTE_PATH>/<slug>/`. For 2FA accounts, either use a dedicated account without 2FA or add `MEGA_2FA_SECRET` (base32 TOTP) so the script can generate a fresh code per upload. See [`docs/MEGA_UPLOAD.md`](docs/MEGA_UPLOAD.md).

---

## Step 4: Test the Pipeline

### 4.1 Test Scraper Locally (Optional but Recommended)
```bash
cd /home/projects/content-factory
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
export APPS_SCRIPT_ROUTER_URL="YOUR_ROUTER_URL"
export SHEET_ID="YOUR_SHEET_ID"
export GOOGLE_SERVICE_ACCOUNT_JSON="/path/to/service-account.json"
PYTHONPATH=. python scripts/run_scraper.py
```

Expected output:
- Should scrape deals from RSS feeds
- Should post to router or write directly to sheets
- Check Google Sheet `raw_deals` tab for new rows

### 4.2 Test via GitHub Actions
1. Go to: `https://github.com/j2sleek/content-factory/actions`
2. Click `Daily Funding Scrape` workflow (left sidebar)
3. Click `Run workflow` dropdown > `Run workflow`
4. Wait 1-2 minutes, click on the running workflow to see logs
5. Check logs for success

### 4.3 Verify Data Flow
1. **raw_deals tab** - Should have new rows with deal data
2. **normalized_deals tab** - Run normalizer to populate (filters for actual funding deals only)
3. **shorts_scripts tab** - Run content generator to create voiceover-ready scripts
4. **weekly_roundup tab** - Generated as part of content creation

### 4.4 Test Normalizer
The normalizer now writes directly to Google Sheets as fallback if router is unavailable:
```bash
PYTHONPATH=. SHEET_ID=YOUR_ID GOOGLE_SERVICE_ACCOUNT_JSON=/path/to/key.json python scripts/run_normalizer.py
```

### 4.5 Test AI Content Generation
```bash
PYTHONPATH=. SHEET_ID=YOUR_ID GOOGLE_SERVICE_ACCOUNT_JSON=/path/to/key.json python scripts/generate_deep_content.py
PYTHONPATH=. SHEET_ID=YOUR_ID GOOGLE_SERVICE_ACCOUNT_JSON=/path/to/key.json python /tmp/gen_content.py
```

---

## Step 5: Channel metadata and YouTube titles

Channel identity is configured in `config/channel.yaml`. The pipeline reads it for the channel name, tagline, description style, keywords, hashtags, and title limits. To rebrand, edit that file and rerun the pipeline; no prompt edits are required.

### 5.1 Title research
The AI normalization stage researches and stores these columns in `normalized_deals`:
- `Company Awareness` (`well_known`, `emerging`, `unknown`) and `Company Awareness Reason`
- `Lead Investor Notability` (`notable`, `emerging`, `unknown`) and `Lead Investor Notability Reason`
- `Recommended Title Formula`
- `Title Research Sources`
- `Use Of Funds` and the other researched company fields (founders, description, headquarters, website, valuation, total funding)

Existing rows without these columns are handled automatically: the pipeline appends the new headers at the far right and treats missing values as `unknown`.

### 5.2 Title rules
Titles front-load the company, amount, round, country, or investor. Target 55–70 characters (hard maximum 80), use `$12M`-style numerals, use natural verbs (`Raises`, `Secures`, `Closes`, `Backs`, `Leads`), and avoid clickbait, questions, emojis, hashtags, and keyword stuffing. The formulas are:

| Situation | Formula |
|-----------|---------|
| Well-known company | `[Company] Raises $[Amount] [Round] to [Outcome]` |
| Emerging/unknown company | `[Country] [Sector] Startup [Company] Raises $[Amount] [Round] to [Outcome]` |
| Notable investor | `[Investor] Leads $[Amount] [Round] in [Company]` |
| Analysis | `What [Company]'s $[Amount] [Round] Means for [Sector] in [Country]` |
| Roundup | `This Week in African Startup Funding: $[Amount] Across [N] Deals` |

### 5.3 Channel name checks
`The Africa Startup Brief` was rejected because Double Feather Partners already publishes a recurring "DFP Africa Startup Brief" covering African startup funding. The selected name is **The Africa Startup Ledger** (`@AfricaStartupLedger`). The config file records the YouTube, X, domain, and trademark checks, the rejected alternatives, and the caveat that this is an availability screen, not legal clearance. Confirm with an IP lawyer before filing.

### 5.4 Sheet columns
`shorts_scripts` now includes `YouTube Title`, `YouTube Description`, `Title Formula`, `Audio Path`, `Audio Status`, and `Audio Generated At`. The pipeline adds these columns automatically to an existing sheet and keeps one script per company. It also avoids duplicate titles.

Opencode is the primary generator for research, titles, descriptions, and scripts. Invalid, truncated, or incomplete JSON triggers one corrective retry. Deterministic code only validates, persists, deduplicates, and falls back to `scripts/title_utils.py` when AI output is still missing or hard-invalid.

Run the tests locally:

```bash
python3 -m unittest discover -s tests -v
```

### 5.5 Voiceover, music, and brand assets

The audio step is separate from the script pipeline. `scripts/voiceover.py` cleans the script for speech, calls ElevenLabs TTS, gets an instrumental bed from the bundled Miromax theme by default (or Eleven Music when enabled), mixes the two with ffmpeg sidechain ducking, and writes 48 kHz/24-bit WAV plus 320 kbps MP3, stems, and metadata.

ElevenLabs TTS does not attach music to a voice generation. The TTS audio-effects feature can add a noise bed, not a music composition. Music is always a separate track. The committed default is `music.provider: bundled`, so every mix has music without a paid Eleven Music plan.

```bash
python3 scripts/voiceover.py --check
python3 scripts/voiceover.py --from-sheet --limit 1 --update-sheet
python3 scripts/voiceover.py --from-sheet --limit 3 --only-missing --update-sheet
python3 scripts/voiceover.py --text-file /tmp/script.txt --name sample --music-provider bundled
```

Add `ELEVENLABS_API_KEY` and `ELEVENLABS_VOICE_ID` to GitHub Secrets to enable the optional workflow audio step. The step is skipped when either secret is absent, and finished audio is uploaded as a workflow artifact rather than committed. See [`docs/VOICE_AND_MUSIC.md`](VOICE_AND_MUSIC.md) for setup, music options, open-source cloning licences, and the brand asset inventory.

Add `MEGA_EMAIL` and `MEGA_PASSWORD` to archive each finished folder (script, voice stem, WAV/MP3 mix, and metadata) to MEGA. The upload is optional and non-fatal; see [`docs/MEGA_UPLOAD.md`](docs/MEGA_UPLOAD.md) for the folder layout and 2FA caveat.

Brand files are in `assets/brand/` (SVG masters, 1024/2048/4096 px marks, horizontal/stacked lockups, 1080p/4K end cards). The original 96-second theme is in `assets/audio/`.

---

## Step 6: Enable Daily Automation

Daily automation runs through `.github/workflows/full-pipeline.yml` on the self-hosted runner:

```yaml
on:
  schedule:
    - cron: '0 6 * * *'   # 06:00 UTC daily
```

The fallback workflow `.github/workflows/scrape-trigger.yml` is **manual-only** (`workflow_dispatch`, `ubuntu-latest`) and is used only when the self-hosted runner is unavailable.

> **Scheduled runs use opencode by default.** On `schedule` events, `inputs.process_ai` is `null`, so the workflow explicitly enables the opencode step for schedules and reserves the deterministic fallback for manual dispatches with `process_ai=false`.

### 6.1 Keep the runner online only during the window

GitHub scheduled workflows can be delayed. This repository has observed the 06:00 UTC run arriving around **13:00–13:30 UTC**, so the runner stays online long enough to cover that delay. `scripts/runner_scheduler.sh` starts the runner at **05:00 UTC** and stops it at **15:00 UTC**, waiting for any active job before shutdown.

This host is an Ubuntu chroot inside Android/Termux. Termux's cron implementation is **cronie** (`pkg install cronie`), which provides `crond` and `crontab`. Termux does not auto-start `crond`; it must be started manually or supervised by Termux:Boot / termux-services. Native Termux uses cronie's user crontab (`crontab -e`); the root-owned `/etc/cron.d` installer below is for this Ubuntu chroot, which uses the same upstream package via `apt`:

```bash
apt-get install -y --no-install-recommends cronie
```

Install the schedule and start the UTC cron daemon:

```bash
./scripts/runner_scheduler.sh cron-install
```

`cron-install` stops the legacy tmux scheduler if it is running, writes `/etc/cron.d/content-factory`, and starts `crond` detached with `TZ=UTC`.

Installed entries:
- **05:00 UTC** - start the runner.
- **15:00 UTC** - stop the runner only after any `Runner.Worker` job has finished.
- **Every 5 minutes, 05:00-15:55 UTC** - watchdog: start/restart the runner inside the window, stop it outside the window.

Cron actions are serialized with `flock`, so a long-running stop waits for the active job and later invocations skip instead of racing it.

Useful commands:

```bash
./scripts/runner_scheduler.sh cron-status   # crond + installed cron entries
./scripts/runner_scheduler.sh status        # runner, cron, window state
./scripts/runner_scheduler.sh start         # manual override: start runner now
./scripts/runner_scheduler.sh stop          # manual override: stop runner now (waits for jobs)
./scripts/runner_scheduler.sh cron-remove   # remove schedule; stops a running runner
```

Behavior:
- Starts the runner at 05:00 UTC, 60 minutes before the 06:00 UTC workflow.
- Restarts the runner if it exits during the window (watchdog every 5 minutes).
- At 15:00 UTC, stops the runner only after any `Runner.Worker` job has finished.
- The watchdog stops a runner found running outside the window while the watchdog is active.
- Logs to `logs/runner-cron.log`, `logs/runner-scheduler.log`, and `logs/runner.log`.

Override the window and regenerate the cron entries:

```bash
WINDOW_START=04:30 WINDOW_END=16:00 ./scripts/runner_scheduler.sh cron-install
```

Cron schedule evaluation uses the daemon's timezone, so `crond` must run with `TZ=UTC`. The installed crontab also sets `TZ=UTC` for job commands (cron job environments do not inherit the daemon's `TZ`). Both are verified by `cron-status` and `TZ=UTC cronnext -a -c`.

The host local timezone is `America/New_York`, but the scheduler explicitly uses UTC (`TZ=UTC`, `date -u`), matching GitHub Actions cron. `crond` survives shell exits here because it is detached with `setsid`, but it does **not** survive a host/chroot restart; rerun `cron-install` after reboot. On native Termux, run cronie's `crond` under Termux:Boot or termux-services.

Legacy fallback if cron is unavailable:

```bash
./scripts/runner_scheduler.sh daemon       # start persistent tmux loop
./scripts/runner_scheduler.sh stop-daemon  # graceful shutdown
```

---

## Troubleshooting

| Issue | Cause | Solution |
|-------|-------|----------|
| "APPS_SCRIPT_ROUTER_URL not set" | Missing GitHub secret | Add secret in GitHub Settings > Secrets |
| "Permission denied" on Google Sheets | Service account not shared | Share sheet with service account email as Editor |
| Apps Script "Cannot read properties of null" | SHEET_ID not in Script Properties | Add SHEET_ID to Apps Script Project Settings > Script Properties |
| Router returns 404 | Wrong URL or not deployed | Redeploy Apps Script as Web App, copy correct URL |
| No deals scraped | All feeds filtered out or down | Check logs - our test showed 43 deals, should be fine |
| Normalizer finds 0 items | raw_deals all have status 'normalized' | Reset statuses to 'new' for testing |
| GitHub Actions fails on pip install | Requirements issue | Check requirements.txt, Python version is 3.11 |

---

## Monitoring & Maintenance

### Daily Checks
- Check `pipeline_state` tab for errors
- Check GitHub Actions runs (should show daily success)
- Review `shorts_scripts` for generated content
- Run `./scripts/runner_scheduler.sh status` to confirm the runner/cron state
- Run `./scripts/runner_scheduler.sh cron-status` to confirm the UTC cron schedule is installed

### Weekly Checks
- Review `weekly_roundup` tab
- Check for failed workflows in GitHub Actions
- Monitor sheet size (Google Sheets has 10M cell limit, more than enough)

### Tips
- **Proxy not needed**: We tested - RSS scraping works fine from GitHub Actions IPs
- **Costs**: Everything is free (GitHub Actions 2000 min/month, Google Sheets free, Apps Script free)
- **Voiceover ready**: All scripts in `shorts_scripts` have `Voiceover Script`, `Duration`, `Visual Cues`, and `YouTube Title`/`YouTube Description` fields
- **Idempotency**: Deduplication by ID prevents duplicates
- **Chaining**: Apps Script ensures each stage triggers only after previous completes

---

## Quick Reference

**Files Modified/Created:**
- `scripts/run_scraper.py` - GitHub Actions scraper runner
- `scripts/run_normalizer.py` - Production normalizer with Sheets integration
- `scripts/opencode_pipeline.py` - AI normalization, title research, 90-second script pipeline
- `scripts/title_utils.py` - Deterministic SEO title/description helpers and validation
- `scripts/tts_text.py` - Deterministic speech normalization and chunking
- `scripts/voiceover.py` - ElevenLabs TTS + bundled theme (or Eleven Music) + ffmpeg mix
- `scripts/make_brand_music.py` - Original 96-second instrumental theme generator
- `config/audio.yaml` - Voice, music, ducking, loudness, and output settings
- `assets/brand/` - SVG/PNG marks, lockups, and 1080p/4K end cards
- `assets/audio/` - Original theme WAV/MP3 and preview
- `docs/VOICE_AND_MUSIC.md` - Audio setup, music workflow, licensing, and open-source comparison
- `config/channel.yaml` - Channel name, handle, tagline, keywords, hashtags, brand, and availability checks
- `prompts/pipeline/normalize_and_research.md` - Company-awareness and investor-notability research schema
- `prompts/pipeline/generate_script.md` - SEO title formulas, description rules, and script output schema
- `tests/test_title_utils.py` - Title formula, length, formatting, and factual-grounding tests
- `tests/test_tts_text.py` - Currency expansion, markup cleanup, and chunking tests
- `tests/test_voiceover.py` - Config/URL tests plus a local audio-mix integration test
- `tests/test_opencode_retry.py` - Corrective retry behavior for invalid or incomplete AI JSON
- `scripts/runner_scheduler.sh` - UTC cron-based 2-hour runner window scheduler (tmux loop fallback)
- `.github/workflows/full-pipeline.yml` - Daily self-hosted pipeline (06:00 UTC)
- `.github/workflows/scrape-trigger.yml` - Manual fallback scrape
- `apps-script/Code.gs` - Fixed setupSheets to use properties

**Test Commands:**
```bash
# Local test scraper
PYTHONPATH=. APPS_SCRIPT_ROUTER_URL=YOUR_URL python scripts/run_scraper.py

# Local test normalizer
PYTHONPATH=. APPS_SCRIPT_ROUTER_URL=YOUR_URL SHEET_ID=YOUR_ID GOOGLE_SERVICE_ACCOUNT_JSON=/path/to/key.json python scripts/run_normalizer.py
``` 

All code is pushed to GitHub. Follow steps in order for successful deployment.