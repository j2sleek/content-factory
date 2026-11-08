#!/usr/bin/env python3
"""
Deep Content Generator using opencode
Creates highly engaging shorts and long-form content with research
"""
import json
import os
import sys
from datetime import datetime, timezone
import gspread
from oauth2client.service_account import ServiceAccountCredentials
import requests
from bs4 import BeautifulSoup

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scrapers.utils import log_message

class DeepContentGenerator:
    def __init__(self):
        self.sheet_id = os.environ.get('SHEET_ID')
        self.creds_path = os.environ.get('GOOGLE_SERVICE_ACCOUNT_JSON')
        scope = ['https://spreadsheets.google.com/feeds','https://www.googleapis.com/auth/drive']
        creds = ServiceAccountCredentials.from_json_keyfile_name(self.creds_path, scope)
        self.client = gspread.authorize(creds)
        self.spreadsheet = self.client.open_by_key(self.sheet_id)
        self.session = requests.Session()
        self.session.headers.update({'User-Agent': 'Mozilla/5.0'})
    
    def get_deals(self):
        w = self.spreadsheet.worksheet('normalized_deals')
        recs = w.get_all_records()
        return [r for r in recs if r.get('Amount')]
    
    def scrape_article(self, url):
        try:
            r = self.session.get(url, timeout=30)
            soup = BeautifulSoup(r.content, 'html.parser')
            for tag in soup(['script','style','nav','footer','header','aside','iframe']):
                tag.decompose()
            art = soup.find('article') or soup.find('main') or soup.find('body')
            if art:
                text = art.get_text(strip=True, separator='\n')
                return '\n'.join([l.strip() for l in text.splitlines() if l.strip() and len(l.strip())>20][:60])
        except:
            pass
        return ""
    
    def create_deep_prompt(self, deal, article):
        name = deal.get('Startup Name') or deal.get('Title','').split()[0]
        amount = deal.get('Amount')
        currency = deal.get('Currency','USD')
        round_type = deal.get('Round','')
        countries = deal.get('Countries','')
        investors = deal.get('Investors','')
        
        amt_str = f"{amount} {currency}" if amount else ""
        if amount and currency == 'USD':
            try:
                if float(amount) >= 1000000:
                    amt_mill = float(amount) / 1000000
                    if amt_mill >= 1000:
                        amt_str = f"${amt_mill/1000:.1f} billion"
                    elif amt_mill == int(amt_mill):
                        amt_str = f"${int(amt_mill)} million"
                    else:
                        amt_str = f"${amt_mill:.1f} million"
                else:
                    amt_str = f"${int(amount):,}"
            except:
                pass
        
        return f"""You are writing a factual, news-style funding announcement transcript in the style of a tech news anchor.

DEAL DATA:
- Startup: {name}
- Title: {deal.get('Title')}
- Amount Raised: {amt_str}
- Funding Round: {round_type}
- Valuation: (if mentioned in article, include otherwise omit)
- Lead Investor / Investors: {investors}
- Location/Countries: {countries}
- Source URL: {deal.get('URL')}
- Source: {deal.get('Source')}

FULL ARTICLE CONTEXT:
{article}

YOUR TASK - Write a clean, factual transcript matching this style:

Examples:
"{name} has raised {amt_str} in its {round_type} funding round, bringing its valuation to $X billion. The round was led by [Lead Investor], with participation from [Investors], and others. Founded in [Year] by [Founders], {name} is [description of what it does]. [Company] aims to [goal/mission]."

Requirements:
- Write in third-person, news anchor style - objective and factual
- Start with: "{name} has raised {amt_str} in its {round_type} funding round" (adjust if no valuation mentioned)
- If valuation is mentioned, include "bringing its valuation to..."
- Include investors if available: "The round was led by X, with participation from Y, Z, and others."
- Include founders and founding year if available: "Founded in YYYY by [names], {name} is..."
- Describe what the company does concisely
- End with what the company aims to do or its mission
- Use natural spoken English, suitable for voiceover
- Keep it concise - 40-70 seconds max
- No hooks, no questions, no CTAs like "follow for more"
- No contractions
- No casual phrases like "here's why it matters"
- Only use facts from the article
- If information is missing (founders, valuation, lead investor), omit that sentence gracefully

OUTPUT FORMAT (JSON):
{{
  "deal_id": "{deal.get('ID')}",
  "startup_name": "{name}",
  "short_form": {{
    "voiceover_script": "Full transcript in news style...",
    "caption": "Concise caption",
    "hashtags": ["#AfricanStartups", "#TechAfrica", "#VentureCapital"],
    "visual_cues": [
      {{"time": "00:00", "action": "Show company logo/name", "text": "{name}"}},
      {{"time": "00:05", "action": "Show funding amount graphic", "text": "{amt_str}"}},
      {{"time": "00:15", "action": "Show company/product visual", "text": "What they do"}},
      {{"time": "00:30", "action": "Show map of {countries}", "text": "African tech"}}
    ],
    "duration_seconds": 50,
    "on_screen_text": ["{name}", "{amt_str}", "{round_type}"]
  }}
}}

Write the transcript now.
"""
    
    def generate_content(self):
        deals = self.get_deals()
        log_message(f"Generating content for {len(deals)} deals")
        
        # Ensure sheets exist
        try:
            self.spreadsheet.worksheet('shorts_scripts')
        except:
            w = self.spreadsheet.add_worksheet('shorts_scripts', 1000, 18)
            w.append_row(['Deal ID', 'Startup', 'Platform', 'Hook', 'Voiceover Script',
                         'Caption', 'Hashtags', 'Visual Cues', 'On Screen Text',
                         'Duration', 'Status', 'Generated At', 'YouTube Title',
                         'YouTube Description', 'Title Formula',
                         'Audio Path', 'Audio Status', 'Audio Generated At'])
        
        for deal in deals[:10]:
            name = deal.get('Startup Name') or 'Startup'
            article = self.scrape_article(deal.get('URL'))
            prompt = self.create_deep_prompt(deal, article)
            log_message(f"Prompt generated for {name} ({len(prompt)} chars)")
            # Save prompt for opencode to process
            with open(f'/tmp/prompt_{deal.get("ID")[:8]}.json', 'w') as f:
                json.dump({'deal': deal, 'prompt': prompt}, f)
        
        log_message("Prompts saved to /tmp/ for opencode processing")

def main():
    gen = DeepContentGenerator()
    gen.generate_content()

if __name__ == "__main__":
    main()
