#!/usr/bin/env python3
"""
Opencode-orchestrated pipeline.
Opencode makes all business decisions (classification, normalization, research, scripting).
Deterministic code only handles I/O and JSON validation.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scripts.pipeline_io import read_sheet, get_client, write_json, ensure_columns
from scripts.script_quality import format_feedback, validate_script
from scripts.title_utils import (
    TITLE_FORMULAS,
    build_seo_title,
    build_youtube_description,
    choose_title_formula,
    load_channel_metadata,
    validate_title,
)

OPENCODE_BIN = os.environ.get('OPENCODE_BIN') or '/root/.opencode/bin/opencode'
if not os.path.exists(OPENCODE_BIN):
    OPENCODE_BIN = 'opencode'

SHORTS_COLUMNS = [
    'Deal ID', 'Startup', 'Platform', 'Hook', 'Voiceover Script',
    'Caption', 'Hashtags', 'Visual Cues', 'On Screen Text',
    'Duration', 'Status', 'Generated At', 'YouTube Title',
    'YouTube Description', 'Title Formula',
    'Audio Path', 'Audio Status', 'Audio Generated At',
]

NORMALIZED_COLUMNS = [
    'ID', 'Source', 'Title', 'URL', 'Summary', 'Published At', 'Amount',
    'Currency', 'Amount USD', 'Round', 'Countries', 'Sector', 'Investors',
    'Startup Name', 'Status', 'Normalized At', 'Run ID', 'Founders',
    'Founded Year', 'Description', 'Headquarters', 'Website', 'LinkedIn URL',
    'Crunchbase URL', 'Lead Investor', 'Valuation', 'Total Funding',
    'Use Of Funds', 'Company Awareness', 'Company Awareness Reason',
    'Lead Investor Notability', 'Lead Investor Notability Reason',
    'Recommended Title Formula', 'Title Research Sources', 'Research Sources',
    'Confidence',
]


def _join_values(value):
    if isinstance(value, (list, tuple)):
        return ', '.join(str(item) for item in value if str(item).strip())
    return value if value not in (None, '') else ''


def run_opencode(prompt_text, timeout=600):
    """Run opencode and return raw output."""
    cmd = [OPENCODE_BIN, 'run', '--auto', prompt_text]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        out = (r.stdout or '') + '\n' + (r.stderr or '')
        return out.strip(), r.returncode
    except subprocess.TimeoutExpired:
        return 'TIMEOUT', 124
    except Exception as e:
        return str(e), 1

def extract_json(text):
    # Try to find a JSON object/array in output
    if not text:
        return None
    text = text.strip()
    # Remove common opencode header lines
    text = re.sub(r'^>.*?\n', '', text)
    # Remove markdown fences
    text = re.sub(r'```(?:json)?\s*', '', text)
    text = re.sub(r'\s*```', '', text)
    # Find JSON candidates (prefer object with expected keys)
    candidates = []
    for m in re.finditer(r'\{', text):
        start = m.start()
        # try to parse from this position by finding matching end
        depth = 0
        in_str = False
        esc = False
        for i in range(start, len(text)):
            ch = text[i]
            if in_str:
                if esc: esc = False
                elif ch == '\\': esc = True
                elif ch == '"': in_str = False
            else:
                if ch == '"': in_str = True
                elif ch == '{': depth += 1
                elif ch == '}':
                    depth -= 1
                    if depth == 0:
                        candidates.append(text[start:i+1])
                        break
    for c in candidates:
        try:
            obj = json.loads(c)
            if isinstance(obj, dict) and ('scripts' in obj or 'results' in obj):
                return obj
        except: pass
    for c in candidates:
        try:
            return json.loads(c)
        except: pass
    # fallback regex
    m = re.search(r'(\{[\s\S]*\})', text)
    if m:
        try:
            return json.loads(m.group(1))
        except: pass
    return None

def _expected_ids(items):
    """Return unique non-empty deal/item IDs from a batch."""
    ids = []
    for item in items:
        value = item.get('ID') or item.get('id') or ''
        value = str(value).strip()
        if value and value not in ids:
            ids.append(value)
    return ids


def run_opencode_json(
    prompt,
    required_key,
    expected_ids,
    timeout,
    label,
    debug_path,
    validate=None,
):
    """Run opencode, validate its JSON, and retry once with a correction.

    Opencode owns the research and wording. This helper checks that the
    response is parseable, covers every input ID, and (when ``validate`` is
    supplied) passes the deterministic quality checks. A single corrective
    retry carries the exact problems back to the model; scripts that still fail
    are dropped rather than voiced.
    """
    attempt_prompt = prompt
    last_out = ''
    last_code = 0
    for attempt in (1, 2):
        print(f"  {label}: attempt {attempt}/2...")
        out, code = run_opencode(attempt_prompt, timeout=timeout)
        last_out = out
        last_code = code
        obj = extract_json(out)
        entries = obj.get(required_key) if isinstance(obj, dict) else None
        if isinstance(entries, list) and entries:
            entries = [entry for entry in entries if isinstance(entry, dict)]
            got_ids = {
                str(entry.get('id') or entry.get('deal_id') or entry.get('ID') or '').strip()
                for entry in entries
            }
            missing = [item_id for item_id in expected_ids if item_id not in got_ids]
            failures = []
            if validate:
                for entry in entries:
                    issues = validate(entry)
                    if issues:
                        failures.append(
                            (
                                str(entry.get('id') or entry.get('deal_id') or '?'),
                                issues,
                            )
                        )
            if not missing and not failures:
                return entries
            if missing:
                reason = f"missing required IDs: {', '.join(missing[:10])}"
            else:
                reason = (
                    f"{len(failures)} entr"
                    f"{'y' if len(failures) == 1 else 'ies'} failed quality checks"
                )
            # On the retry, keep a partial batch rather than discarding every
            # valid result. Missing deals will be picked up on the next run.
            if attempt == 2:
                if failures:
                    bad_ids = {entry_id for entry_id, _ in failures}
                    kept = [
                        entry
                        for entry in entries
                        if str(entry.get('id') or entry.get('deal_id') or '?') not in bad_ids
                    ]
                    print(
                        f"  -> {label}: dropping {len(entries) - len(kept)} script(s) "
                        "that still failed quality checks"
                    )
                    for entry_id, issues in failures:
                        print(f"     dropped {entry_id}: {'; '.join(issues)}")
                    return kept
                print(f"  -> {label}: accepted partial response ({reason})")
                return entries
        else:
            reason = f"missing or empty '{required_key}' array"
            failures = []

        print(f"  -> {label}: invalid response (code {code}): {reason}")
        if attempt == 1:
            attempt_prompt = (
                prompt
                + "\n\n## CORRECTIVE RETRY\n"
                + f"Your previous response was rejected: {reason}.\n"
                + f"Return only valid JSON with a non-empty '{required_key}' array. "
                + "Include exactly one entry for every input ID. "
                + "Do not add commentary, markdown fences, or explanations."
            )
            if failures:
                attempt_prompt += "\n\n" + format_feedback(failures)

    if debug_path:
        write_json(debug_path, {'out': last_out[:12000], 'expected_ids': expected_ids})
        with open(debug_path.replace('.json', '.txt'), 'w') as f:
            f.write(last_out)
    print(f"  -> {label}: failed after retry (code {last_code})")
    return []


def stage_normalize_research(items, batch_size=5):
    prompt_path = os.path.join(os.path.dirname(__file__), '..', 'prompts', 'pipeline', 'normalize_and_research.md')
    with open(prompt_path) as f:
        base_prompt = f.read()
    results = []
    for i in range(0, len(items), batch_size):
        batch = items[i:i+batch_size]
        payload = json.dumps({"items": batch}, ensure_ascii=False)
        full_prompt = base_prompt + "\n\n## INPUT ITEMS (JSON)\n" + payload + "\n\nReturn only the JSON output."
        print(f"Normalizing batch {i//batch_size + 1} ({len(batch)} items)...")
        batch_results = run_opencode_json(
            full_prompt,
            required_key='results',
            expected_ids=_expected_ids(batch),
            timeout=900,
            label=f"normalize batch {i//batch_size + 1}",
            debug_path=f'/tmp/opencode_nr_fail_{i}.json',
        )
        if batch_results:
            results.extend(batch_results)
            print(f"  -> got {len(batch_results)} results")
    return results

def stage_generate_scripts(deals, batch_size=5):
    prompt_path = os.path.join(os.path.dirname(__file__), '..', 'prompts', 'pipeline', 'generate_script.md')
    with open(prompt_path) as f:
        base_prompt = f.read()
    channel = load_channel_metadata()
    channel_prompt = {
        key: channel.get(key)
        for key in ('name', 'tagline', 'description', 'keywords', 'hashtags', 'title')
    }
    channel_block = "\n\n## CHANNEL METADATA (JSON)\n" + json.dumps(
        channel_prompt, ensure_ascii=False, indent=2
    )
    scripts = []
    gaps = []
    for deal in deals:
        deal_name = str(deal.get('Startup Name') or '').strip()
        if not deal_name:
            continue
        if not str(deal.get('Founders') or '').strip() or not str(deal.get('Lead Investor') or '').strip():
            gaps.append(deal_name)
    if gaps:
        print(
            "  -> research gaps (no founder or lead investor): " + ", ".join(gaps)
        )
    for i in range(0, len(deals), batch_size):
        batch = deals[i:i+batch_size]
        payload = json.dumps({"deals": batch}, ensure_ascii=False)
        full_prompt = (
            base_prompt
            + channel_block
            + "\n\n## INPUT DEALS (JSON)\n"
            + payload
            + "\n\nReturn only the JSON output."
        )
        print(f"Generating scripts batch {i//batch_size + 1} ({len(batch)} deals)...")
        deals_by_id = {
            str(deal.get('ID') or deal.get('id') or '').strip(): deal for deal in batch
        }

        def validate(entry, deals_by_id=deals_by_id):
            deal_id = str(entry.get('id') or entry.get('deal_id') or '').strip()
            return validate_script(entry, deals_by_id.get(deal_id, {}))

        batch_scripts = run_opencode_json(
            full_prompt,
            required_key='scripts',
            expected_ids=_expected_ids(batch),
            timeout=600,
            label=f"script batch {i//batch_size + 1}",
            debug_path=f'/tmp/opencode_script_fail_{i}.json',
            validate=validate,
        )
        if batch_scripts:
            scripts.extend(batch_scripts)
            print(f"  -> got {len(batch_scripts)} scripts")
    return scripts

def apply_normalization(nr_results):
    from scripts.pipeline_io import upsert_normalized, get_client
    client, sheet_id = get_client()
    ss = client.open_by_key(sheet_id)
    ws = ss.worksheet('normalized_deals')
    ensure_columns(ws, NORMALIZED_COLUMNS)
    headers = ws.row_values(1)
    recs = ws.get_all_records()
    # Build index
    id_to_idx = {}
    for idx, r in enumerate(recs):
        id_to_idx[str(r.get('ID'))] = idx + 2
    
    updated = 0
    excluded = 0
    for r in nr_results:
        did = str(r.get('id') or r.get('deal_id') or '')
        if not did or did not in id_to_idx:
            continue
        row = id_to_idx[did]
        if not r.get('include'):
            # Mark as excluded/skipped in raw or note it
            excluded += 1
            continue
        mapping = {
            'Startup Name': r.get('canonical_company_name',''),
            'Investors': _join_values(r.get('investors',[])),
            'Countries': _join_values(r.get('countries_of_operation',[])),
            'Sector': r.get('sector',''),
            'Round': r.get('round','') or '',
            'Amount': r.get('amount','') or '',
            'Currency': r.get('currency','') or '',
            'Founders': _join_values(r.get('founders',[])),
            'Founded Year': r.get('founded_year','') or '',
            'Description': r.get('description','') or '',
            'Headquarters': r.get('headquarters','') or '',
            'Website': r.get('website','') or '',
            'LinkedIn URL': r.get('linkedin_url','') or '',
            'Crunchbase URL': r.get('crunchbase_url','') or '',
            'Lead Investor': r.get('lead_investor','') or '',
            'Valuation': r.get('valuation','') or '',
            'Total Funding': r.get('total_funding','') or '',
            'Use Of Funds': r.get('use_of_funds','') or '',
            'Company Awareness': r.get('company_awareness','') or '',
            'Company Awareness Reason': r.get('company_awareness_reason','') or '',
            'Lead Investor Notability': r.get('lead_investor_notability','') or '',
            'Lead Investor Notability Reason': r.get('lead_investor_notability_reason','') or '',
            'Recommended Title Formula': r.get('recommended_title_formula','') or '',
            'Title Research Sources': _join_values(r.get('title_research_sources',[])),
            'Research Sources': _join_values(r.get('sources_used',[])),
            'Confidence': r.get('confidence','') if r.get('confidence') not in (None, '') else '',
        }
        for col, val in mapping.items():
            if col in headers and val not in [None, '']:
                ws.update_cell(row, headers.index(col)+1, val)
        updated += 1
    print(f"Applied normalization: {updated} updated, {excluded} excluded")
    return updated

def get_existing_script_companies():
    try:
        from scripts.pipeline_io import read_sheet
        rows = read_sheet('shorts_scripts')
        return {str(r.get('Startup','')).strip().lower() for r in rows if r.get('Startup')}
    except:
        return set()

def write_scripts(script_results, deals=None):
    from scripts.pipeline_io import get_client
    client, sheet_id = get_client()
    ss = client.open_by_key(sheet_id)
    channel = load_channel_metadata()
    regenerate = {
        part.strip().lower()
        for part in os.environ.get('REGENERATE_COMPANIES', '').split(',')
        if part.strip()
    }
    deals_by_id = {}
    deals_by_name = {}
    for deal in deals or []:
        deal_id = str(deal.get('ID', '')).strip()
        if deal_id:
            deals_by_id[deal_id] = deal
        deal_name = str(deal.get('Startup Name', '')).strip().lower()
        if deal_name:
            deals_by_name[deal_name] = deal

    try:
        ws = ss.worksheet('shorts_scripts')
        ensure_columns(ws, SHORTS_COLUMNS)
        headers = ws.row_values(1)
        existing = ws.get_all_records()
        row_by_company = {
            str(r.get('Startup', '')).strip().lower(): idx + 2
            for idx, r in enumerate(existing)
            if r.get('Startup')
        }
        existing_companies = set(row_by_company)
        existing_ids = {str(r.get('Deal ID','')).strip() for r in existing if r.get('Deal ID')}
        existing_titles = {str(r.get('YouTube Title','')).strip().lower() for r in existing if r.get('YouTube Title')}
        if regenerate:
            # A regenerated company keeps its own row, so its current title must
            # not block the new one as a duplicate.
            existing_titles -= {
                str(r.get('YouTube Title', '')).strip().lower()
                for r in existing
                if str(r.get('Startup', '')).strip().lower() in regenerate
                and r.get('YouTube Title')
            }
    except:
        ws = ss.add_worksheet('shorts_scripts', 1000, max(len(SHORTS_COLUMNS), 15))
        ws.append_row(SHORTS_COLUMNS)
        headers = list(SHORTS_COLUMNS)
        row_by_company = {}
        existing_companies = set()
        existing_ids = set()
        existing_titles = set()
    count = 0
    updated = 0
    seen_companies = set()
    seen_titles = set()
    for s in script_results:
        script = s.get('voiceover_script','')
        if not script or len(script) < 50:
            continue
        name = str(s.get('canonical_company_name','')).strip()
        if not name or name.lower() in ['normalized', '']:
            continue
        key = name.lower()
        deal_id = str(s.get('id',''))
        is_regenerate = key in regenerate and key in row_by_company
        # Skip duplicates (one script per company) and already existing rows,
        # unless this company was explicitly queued for regeneration.
        if key in seen_companies:
            continue
        if not is_regenerate and (key in existing_companies or deal_id in existing_ids):
            continue

        # Prefer the normalized sheet row for deterministic fallback metadata.
        deal = deals_by_id.get(deal_id) or deals_by_name.get(key) or {}

        title = str(s.get('youtube_title','') or '').strip()
        formula = str(s.get('title_formula','') or '').strip()
        if not title:
            title = build_seo_title(deal, channel, avoid=existing_titles | seen_titles)
            if not title:
                title = f"{name} Funding Round"
            formula = formula or choose_title_formula(deal)
        else:
            issues = validate_title(title, channel)
            blocking = {
                'empty', 'too_long', 'clickbait', 'hashtag_in_title',
                'punctuation_bait', 'all_caps',
            }
            if blocking.intersection(issues):
                rebuilt = build_seo_title(deal, channel, avoid=existing_titles | seen_titles)
                if rebuilt:
                    title = rebuilt
                else:
                    title = title[:80].rsplit(' ', 1)[0].rstrip(' ,.;:-')
                formula = choose_title_formula(deal)
            elif not formula:
                formula = choose_title_formula(deal)
        if formula not in TITLE_FORMULAS or formula == 'roundup':
            formula = choose_title_formula(deal)

        # Never publish duplicate titles. Rebuild with a different candidate,
        # then add a factual country qualifier as a last resort.
        if title.lower() in existing_titles or title.lower() in seen_titles:
            title = build_seo_title(deal, channel, avoid=existing_titles | seen_titles)
        if title.lower() in existing_titles or title.lower() in seen_titles:
            country = str(deal.get('Countries','') or '').split(',')[0].strip()
            if country and country.lower() not in title.lower():
                title = f"{title} ({country})"
        if not title:
            continue

        description = str(s.get('youtube_description','') or '').strip()
        if not description:
            description = build_youtube_description(deal, channel)
        channel_hashtags = ', '.join(channel.get('hashtags', []))
        if not description:
            description = f"{name} funding news. {channel.get('tagline', '')}".strip()
            if channel_hashtags:
                description = f"{description}\n\n{channel_hashtags}"

        hashtags = s.get('hashtags', [])
        if isinstance(hashtags, list):
            hashtags = ', '.join(hashtags)
        if not hashtags:
            hashtags = channel_hashtags

        seen_companies.add(key)
        seen_titles.add(title.lower())
        values = [
            deal_id, name, 'shorts', '',
            script, s.get('caption',''),
            hashtags,
            json.dumps(s.get('visual_cues',[]), ensure_ascii=False),
            json.dumps([name, '90s']),
            s.get('estimated_duration_seconds', 90),
            'ready', datetime.now(timezone.utc).isoformat(),
            title, description, formula,
        ]
        if is_regenerate:
            row = row_by_company[key]
            for offset, value in enumerate(values, start=1):
                if offset <= len(headers):
                    ws.update_cell(row, offset, value)
            # A new script invalidates the old audio.
            for column in ('Audio Path', 'Audio Status', 'Audio Generated At'):
                if column in headers:
                    ws.update_cell(row, headers.index(column) + 1, '')
            updated += 1
        else:
            ws.append_row(values)
            count += 1
    print(f"Wrote {count} new scripts, regenerated {updated} (skipped duplicates/existing)")
    return count + updated

def _is_recent(normalized_at, hours=48):
    if not normalized_at:
        return False
    try:
        # try ISO parse
        s = str(normalized_at).replace('Z', '+00:00')
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - dt).total_seconds() <= hours * 3600
    except:
        return False

def main():
    stage = os.environ.get('PIPELINE_STAGE', 'all')
    only_new = os.environ.get('ONLY_NEW', '1').lower() in ('1','true','yes')  # default: only process new data
    print(f"Opencode pipeline starting (stage={stage}, only_new={only_new}) at {datetime.now(timezone.utc).isoformat()}")
    print(f"Using opencode: {OPENCODE_BIN}")
    
    if stage in ('all', 'normalize', 'research'):
        # Get items needing normalization
        try:
            deals = read_sheet('normalized_deals')
        except Exception as e:
            print(f"Error reading normalized_deals: {e}")
            deals = []
        # Focus on deals that need normalization or title research. A good
        # company name is not enough: every new deal also needs awareness and
        # investor-notability research before a title can be written.
        try:
            existing_scripts = read_sheet('shorts_scripts')
            scripted_companies = {
                str(r.get('Startup', '')).strip().lower()
                for r in existing_scripts if r.get('Startup')
            }
        except Exception:
            scripted_companies = set()
        regenerate = {
            part.strip().lower()
            for part in os.environ.get('REGENERATE_COMPANIES', '').split(',')
            if part.strip()
        }
        targets = []
        for d in deals:
            name = str(d.get('Startup Name','')).strip()
            is_regenerate = bool(name) and name.lower() in regenerate
            needs_name = (not name or name.lower() in ['normalized','one of africa'] or len(name) > 40 or 'shakes up' in name.lower())
            has_title_research = bool(
                str(d.get('Company Awareness','')).strip()
                and str(d.get('Recommended Title Formula','')).strip()
            )
            if not needs_name and has_title_research and not is_regenerate:
                continue
            if name and name.lower() in scripted_companies and not is_regenerate:
                continue
            if only_new and not is_regenerate and not _is_recent(d.get('Normalized At'), hours=72):
                continue
            targets.append(d)
        # If only_new but nothing recent, skip (don't process old backlog)
        print(f"Found {len(targets)} deals needing AI normalization/research")
        nr = []
        if targets:
            nr = stage_normalize_research(targets[:15])  # limit for safety/cost
            apply_normalization(nr)
            write_json('/tmp/pipeline_nr_results.json', nr)
        if regenerate:
            refreshed = {
                str(r.get('canonical_company_name', '')).strip().lower()
                for r in nr
                if r.get('include')
            }
            missing = sorted(regenerate - refreshed)
            if missing:
                print(
                    "ERROR: research did not refresh these companies: "
                    + ", ".join(missing)
                    + ". Refusing to rewrite scripts or re-voice stale data."
                )
                return 1
    
    if stage in ('all', 'script', 'generate'):
        try:
            deals = read_sheet('normalized_deals')
        except:
            deals = []
        try:
            existing_scripts = read_sheet('shorts_scripts')
            existing_companies = {str(r.get('Startup','')).strip().lower() for r in existing_scripts if r.get('Startup')}
        except:
            existing_companies = set()
        regenerate = {
            part.strip().lower()
            for part in os.environ.get('REGENERATE_COMPANIES', '').split(',')
            if part.strip()
        }
        # Only valid deals, deduped by company name, skip companies that already have scripts
        valid = []
        seen = set()
        for d in deals:
            name = str(d.get('Startup Name','')).strip()
            if not name or name.lower() in ['normalized','one of africa',''] or not d.get('Amount'):
                continue
            key = name.lower()
            is_regenerate = key in regenerate
            if key in seen or (key in existing_companies and not is_regenerate):
                continue
            # If only_new, prefer recently normalized deals
            if (
                only_new
                and not _is_recent(d.get('Normalized At'), hours=72)
                and existing_companies
                and not is_regenerate
            ):
                # if we already have scripts in the system, only add recent ones
                continue
            seen.add(key)
            valid.append(d)
        if regenerate:
            found = {str(d.get('Startup Name', '')).strip().lower() for d in valid}
            for missing_name in sorted(regenerate - found):
                print(f"  -> regenerate target not found in normalized_deals: {missing_name}")
        print(f"Found {len(valid)} new valid deals for script generation (deduped, excluding existing)")
        if valid:
            scripts = stage_generate_scripts(valid[:10])
            write_scripts(scripts, valid)
            write_json('/tmp/pipeline_script_results.json', scripts)
    
    print("Done.")

if __name__ == '__main__':
    raise SystemExit(main())
