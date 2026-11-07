#!/usr/bin/env python3
"""
Deterministic I/O helpers for the pipeline (no business logic).
Used by the opencode orchestrator.
"""
import json
import os
import sys
from datetime import datetime, timezone
import gspread
from oauth2client.service_account import ServiceAccountCredentials

def get_client():
    sheet_id = os.environ.get('SHEET_ID')
    creds_path = os.environ.get('GOOGLE_SERVICE_ACCOUNT_JSON')
    if not sheet_id or not creds_path:
        raise ValueError("Missing SHEET_ID or GOOGLE_SERVICE_ACCOUNT_JSON")
    scope = ['https://spreadsheets.google.com/feeds', 'https://www.googleapis.com/auth/drive']
    creds = ServiceAccountCredentials.from_json_keyfile_name(creds_path, scope)
    return gspread.authorize(creds), sheet_id

def read_sheet(name):
    client, sheet_id = get_client()
    ss = client.open_by_key(sheet_id)
    ws = ss.worksheet(name)
    return ws.get_all_records()

def ensure_columns(ws, columns):
    """Append any missing columns to row 1 and return the current headers.

    Existing data is preserved: new columns are added at the far right so old
    rows simply read as empty for the new fields.
    """
    columns = list(columns)
    headers = ws.row_values(1)
    if not headers:
        ws.append_row(columns)
        return columns
    missing = [column for column in columns if column not in headers]
    if missing:
        ws.add_cols(len(missing))
        start = len(headers) + 1
        for offset, column in enumerate(missing):
            ws.update_cell(1, start + offset, column)
        headers = ws.row_values(1)
    return headers

def append_rows(name, rows, headers=None):
    client, sheet_id = get_client()
    ss = client.open_by_key(sheet_id)
    try:
        ws = ss.worksheet(name)
    except:
        ws = ss.add_worksheet(name, 2000, max(len(headers or []), 20))
        if headers:
            ws.append_row(headers)
    for row in rows:
        ws.append_row(row)
    return len(rows)

def upsert_normalized(deal_id, updates):
    """Update fields for a deal in normalized_deals by ID."""
    client, sheet_id = get_client()
    ss = client.open_by_key(sheet_id)
    ws = ss.worksheet('normalized_deals')
    headers = ws.row_values(1)
    recs = ws.get_all_records()
    for idx, r in enumerate(recs):
        if str(r.get('ID')) == str(deal_id):
            for key, val in updates.items():
                if key in headers:
                    ws.update_cell(idx + 2, headers.index(key) + 1, val)
            return True
    return False

def write_json(path, data):
    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

def read_json(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)

if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else ''
    if cmd == 'read':
        print(json.dumps(read_sheet(sys.argv[2])))
    elif cmd == 'write-json':
        write_json(sys.argv[2], json.loads(sys.stdin.read()))
        print('ok')
    else:
        print('usage: pipeline_io.py read <sheet> | write-json <path>')