# ElevenLabs Voice Design for The Africa Startup Ledger

How to create a custom channel narrator with ElevenLabs Voice Design, plus a
copy-paste prompt tuned for 90-second African startup funding news.

## Verdict

**Yes, with caveats.** Voice Design can create a distinctive, commercially usable
narrator without cloning a real person. It fits this project because the voice is
saved once and then reused through the normal TTS API, so `scripts/voiceover.py`
and the mixing pipeline do not need to change.

Why it fits:

- It creates a new synthetic voice from a text description, with no reference
  recording and no speaker-consent workflow.
- The saved voice works through the standard text-to-speech endpoint, so the
  script cleanup, request stitching, music mix, and loudness normalization all
  still apply.
- It is available on the Free plan, but **commercial use requires a paid plan**
  (Starter or above). The Free plan is non-commercial with attribution.
- One saved Voice Design voice uses one custom voice slot.
- Generation produces three options and charges once for the preview text.

Caveats:

- ElevenLabs currently labels Voice Design **experimental**. Quality varies by
  prompt, and Professional Voice Clones are still the highest-quality option.
- Generated voices are **not guaranteed to be unique**. The Terms note that
  different users may receive the same or similar output.
- The prompt cannot guarantee pronunciation of company or founder names. Use a
  pronunciation dictionary for recurring names.
- It cannot reproduce a specific real person's voice. Do not name a celebrity or
  other real person in the prompt.
- It does not attach music. The existing bundled-theme or Eleven Music mix is
  still a separate step.

## Primary prompt (female narrator)

Paste this into **Voices -> My Voices -> Add a new voice -> Voice Design**.

The prompt uses a specific East African English variant rather than a generic
"African accent." ElevenLabs warns that vague accent prompts produce inconsistent
results, and the continent has many distinct English accents. Swap the dialect
phrase in the alternate section if you want a different regional identity.

```text
Native English, neutral East African broadcast English with a soft Kenyan cadence. Female, 34-40. Studio quality.
Persona: trusted business journalist. Emotion: warm, curious, composed.
Clear, grounded timbre with a slight low register; crisp consonants and open vowels; smooth, supported tone, never airy, raspy, or sing-song. Delivers funding news at a measured, conversational pace with calm authority and subtle energy on the key number, company, round, and country. Natural sentence pauses, clean articulation of African company names, currencies, and place names, and consistent energy across a 90-second read. Close-mic, noise-free, broadcast-ready signal with natural breaths.
```

## Preview text

Use a longer, realistic preview rather than a short phrase; ElevenLabs says
longer preview text produces more stable results. This is illustrative preview
copy, not a factual funding claim.

```text
Welcome to The Africa Startup Ledger, your ninety-second briefing on the capital moving across the continent. A Nairobi-based climate finance company has raised twenty-four million dollars to expand solar credit across East Africa. In Lagos, a payments platform closed a Series B round led by a local growth fund. And in Cape Town, a health-tech company is partnering with clinics in Nairobi and Accra to widen access to diagnostics. We'll break down the rounds, the investors, and what the capital signals for founders and funders. Let's get into the numbers.
```

## Settings

| Setting | Recommendation |
|---|---|
| Design model | `eleven_ttv_v3` if the account offers it; otherwise `eleven_multilingual_ttv_v2`. |
| Guidance scale | Start at 30% in the UI (API `3.0`). Raise to 35% / `3.5` if the accent drifts; lower if the read sounds stiff. |
| Loudness | Leave the default (50% / `0.5`). The mixer normalizes the final track. |
| Voice name | `Ledger Anchor - Female` |
| Labels | `use_case: news`, `accent: East African`, `gender: female`, `age: 30s`, `description: warm authoritative funding news` |

Generate three previews and listen for:

- natural breath and sentence pauses;
- clear consonants, no swallowed word endings;
- correct stress on `Nairobi`, `Lagos`, `Accra`, `Series B`, and the amount;
- no upward inflection at the end of every sentence;
- the same energy at the end of the read as at the start.

## Alternate: male narrator

```text
Native English, neutral East African broadcast English with a soft Kenyan cadence. Male, 38-45. Studio quality.
Persona: trusted business journalist. Emotion: warm, curious, composed.
Deep but not booming; smooth, grounded timbre with crisp consonants and open vowels; measured, conversational pacing; calm authority; subtle energy on the key number, company, round, and country. Natural sentence pauses, clean articulation of African company names, currencies, and place names, and consistent energy across a 90-second read. Close-mic, noise-free, broadcast-ready signal with natural breaths.
```

To shift the regional colour, replace `neutral East African broadcast English
with a soft Kenyan cadence` with one of:

- `neutral West African broadcast English with a soft Lagos cadence`
- `neutral Ghanaian broadcast English with a soft Accra cadence`
- `neutral Southern African broadcast English with a soft Johannesburg cadence`

Keep the rest of the prompt unchanged so the comparison is fair.

## After you save the voice

1. Save the preferred preview. Copy the new voice ID.
2. Add it as the GitHub repository secret `ELEVENLABS_VOICE_ID`. Do not commit it
   to `config/audio.yaml` unless you intentionally want it in Git.
3. Confirm the pipeline sees it:

   ```bash
   python3 scripts/voiceover.py --check
   ```

4. Generate one real sample with the bundled theme:

   ```bash
   python3 scripts/voiceover.py --from-sheet --limit 1 --music-provider bundled --update-sheet
   ```

5. A/B the TTS model on the same script. Start with the current
   `eleven_multilingual_v2`. If the voice sounds too flat, set the repository
   variable `ELEVENLABS_TTS_MODEL=eleven_v3` or `eleven_v4` and compare.
6. Keep the voice settings in `config/audio.yaml` near `stability: 0.45-0.55`,
   `similarity_boost: 0.75-0.85`, `style: 0.0`, and `use_speaker_boost: true`.
7. Add a pronunciation dictionary for names that recur across episodes.

## Cost planning

A 90-second script is roughly 1,300-1,500 characters, so a daily episode is
roughly 40,000-45,000 credits per month at the standard v2 rate. Starter includes
30,000 credits; Creator includes 121,000 and is the safer fit for daily output.
The Voice Design preview itself is charged once for the preview text, even though
three options are generated. Check the current plan and credit rate in the
account before committing to a schedule.

## Sources

- [Voice Design guide](https://elevenlabs.io/docs/eleven-creative/voices/voice-design)
- [Design a voice API](https://elevenlabs.io/docs/api-reference/text-to-voice/design)
- [Create a voice from a preview](https://elevenlabs.io/docs/api-reference/text-to-voice/create)
- [Voices overview](https://elevenlabs.io/docs/overview/capabilities/voices)
- [Billing and commercial rights](https://elevenlabs.io/docs/overview/administration/billing)
- [Pricing](https://elevenlabs.io/pricing)
- [Terms of Service](https://elevenlabs.io/terms-of-use)
