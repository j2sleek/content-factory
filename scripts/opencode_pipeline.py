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
from scripts.pipeline_io import read_sheet, get_client, write_json

OPENCODE_BIN = os.environ.get('OPENCODE_BIN') or '/root/.opencode/bin/opencode'
if not os.path.exists(OPENCODE_BIN):
    OPENCODE_BIN = 'opencode'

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
        out, code = run_opencode(full_prompt, timeout=900)
        obj = extract_json(out)
        if obj and 'results' in obj:
            results.extend(obj['results'])
            print(f"  -> got {len(obj['results'])} results")
        else:
            print(f"  -> failed to parse (code {code})")
            # Save for debugging
            write_json(f'/tmp/opencode_nr_fail_{i}.json', {'out': out[:12000], 'batch_ids': [x.get('ID') or x.get('id') for x in batch]})
            with open(f'/tmp/opencode_nr_fail_{i}.txt','w') as f: f.write(out)
    return results

def stage_generate_scripts(deals, batch_size=5):
    prompt_path = os.path.join(os.path.dirname(__file__), '..', 'prompts', 'pipeline', 'generate_script.md')
    with open(prompt_path) as f:
        base_prompt = f.read()
    scripts = []
    for i in range(0, len(deals), batch_size):
        batch = deals[i:i+batch_size]
        payload = json.dumps({"deals": batch}, ensure_ascii=False)
        full_prompt = base_prompt + "\n\n## INPUT DEALS (JSON)\n" + payload + "\n\nReturn only the JSON output."
        print(f"Generating scripts batch {i//batch_size + 1} ({len(batch)} deals)...")
        out, code = run_opencode(full_prompt, timeout=600)
        obj = extract_json(out)
        if obj and 'scripts' in obj:
            scripts.extend(obj['scripts'])
            print(f"  -> got {len(obj['scripts'])} scripts")
        else:
            print(f"  -> failed to parse (code {code})")
            write_json(f'/tmp/opencode_script_fail_{i}.json', {'out': out[:12000]})
            with open(f'/tmp/opencode_script_fail_{i}.txt','w') as f: f.write(out)
    return scripts

def apply_normalization(nr_results):
    from scripts.pipeline_io import upsert_normalized, get_client
    client, sheet_id = get_client()
    ss = client.open_by_key(sheet_id)
    ws = ss.worksheet('normalized_deals')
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
            'Investors': ', '.join(r.get('investors',[])) if isinstance(r.get('investors'), list) else r.get('investors',''),
            'Countries': ', '.join(r.get('countries_of_operation',[])) if isinstance(r.get('countries_of_operation'), list) else r.get('Countries',''),
            'Sector': r.get('sector',''),
            'Round': r.get('round','') or '',
            'Amount': r.get('amount','') or '',
            'Currency': r.get('currency','') or '',
        }
        for col, val in mapping.items():
            if col in headers and val not in [None, '']:
                ws.update_cell(row, headers.index(col)+1, val)
        updated += 1
    print(f"Applied normalization: {updated} updated, {excluded} excluded")
    return updated

def write_scripts(script_results):
    from scripts.pipeline_io import get_client
    client, sheet_id = get_client()
    ss = client.open_by_key(sheet_id)
    try:
        ws = ss.worksheet('shorts_scripts')
        ss.del_worksheet(ws)
    except:
        pass
    ws = ss.add_worksheet('shorts_scripts', 1000, 15)
    ws.append_row(['Deal ID', 'Startup', 'Platform', 'Hook', 'Voiceover Script', 
                 'Caption', 'Hashtags', 'Visual Cues', 'On Screen Text', 
                 'Duration', 'Status', 'Generated At'])
    count = 0
    for s in script_results:
        script = s.get('voiceover_script','')
        if not script or len(script) < 50:
            continue
        name = s.get('canonical_company_name','')
        if name.lower() in ['normalized', '']:
            continue
        ws.append_row([
            s.get('id',''), name, 'shorts', '',
            script, s.get('caption',''),
            ', '.join(s.get('hashtags',[])),
            json.dumps(s.get('visual_cues',[])),
            json.dumps([name, '90s']),
            s.get('estimated_duration_seconds', 90),
            'ready', datetime.now(timezone.utc).isoformat()
        ])
        count += 1
    print(f"Wrote {count} scripts")
    return count

def main():
    stage = os.environ.get('PIPELINE_STAGE', 'all')
    print(f"Opencode pipeline starting (stage={stage}) at {datetime.now(timezone.utc).isoformat()}")
    print(f"Using opencode: {OPENCODE_BIN}")
    
    if stage in ('all', 'normalize', 'research'):
        # Get items needing normalization
        try:
            deals = read_sheet('normalized_deals')
        except Exception as e:
            print(f"Error reading normalized_deals: {e}")
            deals = []
        # Focus on deals with bad names or missing key info
        targets = []
        for d in deals:
            name = str(d.get('Startup Name','')).strip()
            if not name or name.lower() in ['normalized','one of africa'] or len(name) > 40 or 'shakes up' in name.lower():
                targets.append(d)
        print(f"Found {len(targets)} deals needing AI normalization/research")
        if targets:
            nr = stage_normalize_research(targets[:15])  # limit for safety/cost
            apply_normalization(nr)
            write_json('/tmp/pipeline_nr_results.json', nr)
    
    if stage in ('all', 'script', 'generate'):
        try:
            deals = read_sheet('normalized_deals')
        except:
            deals = []
        # Only valid deals
        valid = []
        for d in deals:
            name = str(d.get('Startup Name','')).strip()
            if name and name.lower() not in ['normalized','one of africa',''] and d.get('Amount'):
                valid.append(d)
        print(f"Found {len(valid)} valid deals for script generation")
        if valid:
            scripts = stage_generate_scripts(valid[:10])
            write_scripts(scripts)
            write_json('/tmp/pipeline_script_results.json', scripts)
    
    print("Done.")

if __name__ == '__main__':
    main()
