#!/usr/bin/env python3
"""
AI-powered normalization using opencode-style reasoning
Normalizes company names and researches company details
"""
import json
import os
import sys
import gspread
from oauth2client.service_account import ServiceAccountCredentials
import requests
from bs4 import BeautifulSoup

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

class AINormalizer:
    def __init__(self):
        self.sheet_id = os.environ.get('SHEET_ID')
        self.creds_path = os.environ.get('GOOGLE_SERVICE_ACCOUNT_JSON')
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
        })
        self.setup_sheets()
    
    def setup_sheets(self):
        scope = ['https://spreadsheets.google.com/feeds','https://www.googleapis.com/auth/drive']
        creds = ServiceAccountCredentials.from_json_keyfile_name(self.creds_path, scope)
        self.client = gspread.authorize(creds)
        self.spreadsheet = self.client.open_by_key(self.sheet_id)
    
    def load_prompt(self):
        with open('prompts/ai_normalize.md', 'r', encoding='utf-8') as f:
            return f.read()
    
    def scrape_article(self, url):
        try:
            resp = self.session.get(url, timeout=30)
            resp.raise_for_status()
            soup = BeautifulSoup(resp.content, 'html.parser')
            for tag in soup(['script', 'style', 'nav', 'footer', 'header', 'aside']):
                tag.decompose()
            art = soup.find('article') or soup.find('main')
            if art:
                return art.get_text(strip=True, separator=' ')[:4000]
            return soup.get_text(strip=True, separator=' ')[:4000]
        except:
            return ""
    
    def normalize_with_ai(self, deal):
        prompt_template = self.load_prompt()
        article = self.scrape_article(deal.get('URL'))
        
        context = f"""{prompt_template}

## DEAL TO NORMALIZE

Title: {deal.get('Title')}
URL: {deal.get('URL')}
Summary: {deal.get('Summary')}
Amount: {deal.get('Amount')} {deal.get('Currency')}
Round: {deal.get('Round')}
Countries: {deal.get('Countries')}
Source: {deal.get('Source')}

Article Content:
{article[:3000]}

Analyze and return the normalized company information in JSON format.
"""
        return {
            'deal_id': deal.get('ID'),
            'prompt': context,
            'deal': deal
        }
    
    def run(self):
        try:
            w = self.spreadsheet.worksheet('normalized_deals')
            recs = w.get_all_records()
        except Exception as e:
            print(f"No normalized_deals sheet: {e}")
            return
        
        to_normalize = []
        for idx, r in enumerate(recs):
            name = str(r.get('Startup Name', ''))
            if not name or name.lower() == 'normalized' or 'shakes up' in name.lower() or len(name) > 40 or name.lower() == 'one of africa':
                to_normalize.append((idx+2, r))
        
        print(f"Found {len(to_normalize)} deals needing AI normalization")
        
        for row_idx, deal in to_normalize:
            result = self.normalize_with_ai(deal)
            prompt_file = f"/tmp/ai_normalize_{deal.get('ID')[:8]}.json"
            with open(prompt_file, 'w') as f:
                json.dump(result, f, indent=2)
            print(f"Generated prompt for {deal.get('Title')[:60]} -> {prompt_file}")
        
        print("\nProcess these prompts with opencode to get normalized company data.")

if __name__ == "__main__":
    norm = AINormalizer()
    norm.run()
