---
name: content-factory-pipeline
description: Orchestrates the African startup funding pipeline end-to-end: scrape intake, AI classification/normalization, deep web research (founders, investors, valuation), and 90-second news-style script generation. Uses structured JSON outputs and deterministic I/O.
---

## When to use
- Processing raw funding news into normalized deals and voiceover scripts
- Normalizing company names and researching funding details via web search
- Generating factual, 90-second news-style transcripts

## Workflow
1. **Intake**: Read raw/normalized deals from Google Sheets (via `scripts/pipeline_io.py` or sheet tools)
2. **Normalize + Deep Research**: For each item, determine if it's a startup funding deal; normalize canonical company name; use web search to verify founders, round, investors, valuation, HQ. Output JSON per `prompts/pipeline/normalize_and_research.md`.
3. **Validate & Persist**: Deterministic validation, then write updates to Google Sheets, including company-awareness and investor-notability research.
4. **Script + Title Generation**: Produce 90-second news-style scripts and research-driven SEO YouTube titles/descriptions per `prompts/pipeline/generate_script.md`. Output JSON.
5. **Persist Scripts**: Write to `shorts_scripts`, including `YouTube Title`, `YouTube Description`, and `Title Formula`; enforce one script per company and no duplicate titles.

## Rules
- No invented facts. Use web search for verification. Omit unknowns.
- Do not infer company recognition or investor prominence from round size; research and cite evidence.
- Exclude non-startup items (CP/debt issuances, fund closes, IPO filings, reports).
- All AI outputs must be valid JSON matching the specified schemas. Invalid or incomplete output gets one corrective retry.
- Opencode owns research and wording; deterministic code only validates, persists, deduplicates, and supplies fallback copy.
- Titles must front-load key facts, target 55–70 characters (hard maximum 80), and avoid clickbait.