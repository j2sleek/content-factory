#!/usr/bin/env python3
"""
Apply AI normalization results back to Google Sheets
"""
import json
import os
import sys
import glob
import gspread
from oauth2client.service_account import ServiceAccountCredentials

class ApplyAINormalization:
    def __init__(self):
        self.sheet_id = os.environ.get('SHEET_ID')
        self.creds_path = os.environ.get('GOOGLE_SERVICE_ACCOUNT_JSON')
        self.setup_sheets()
    
    def setup_sheets(self):
        scope = ['https://spreadsheets.google.com/feeds','https://www.googleapis.com/auth/drive']
        creds = ServiceAccountCredentials.from_json_keyfile_name(self.creds_path, scope)
        self.client = gspread.authorize(creds)
        self.spreadsheet = self.client.open_by_key(self.sheet_id)
    
    def apply_results(self):
        # Look for result files
        result_files = glob.glob('/tmp/ai_normalize_result_*.json')
        if not result_files:
            print("No AI normalization results found in /tmp/ai_normalize_result_*.json")
            return
        
        try:
            w = self.spreadsheet.worksheet('normalized_deals')
            recs = w.get_all_records()
        except:
            print("No normalized_deals sheet")
            return
        
        updated = 0
        for result_file in result_files:
            try:
                with open(result_file) as f:
                    result = json.load(f)
                
                deal_id = result.get('deal_id')
                canonical_name = result.get('canonical_company_name', '').strip()
                
                if not canonical_name or canonical_name == '':
                    continue
                
                # Find row
                for idx, r in enumerate(recs):
                    if r.get('ID') == deal_id:
                        # Update startup name
                        w.update_cell(idx + 2, 14, canonical_name)
                        print(f"Updated {r.get('Title')[:40]} -> {canonical_name}")
                        
                        # Update other fields if present
                        if result.get('founders'):
                            # Try to add to sheet if column exists
                            pass
                        updated += 1
                        break
            except Exception as e:
                print(f"Error processing {result_file}: {e}")
        
        print(f"Updated {updated} deals")

if __name__ == "__main__":
    app = ApplyAINormalization()
    app.apply_results()
