#!/usr/bin/env python3
"""
Generate news-style funding transcripts (90 seconds, factual)
"""
import json, gspread, requests
from oauth2client.service_account import ServiceAccountCredentials
from bs4 import BeautifulSoup
import os, sys, re
from datetime import datetime, timezone

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scripts.pipeline_io import ensure_columns
from scripts.title_utils import (
    build_seo_title,
    build_youtube_description,
    choose_title_formula,
    load_channel_metadata,
)

scope = ['https://spreadsheets.google.com/feeds','https://www.googleapis.com/auth/drive']
creds = ServiceAccountCredentials.from_json_keyfile_name(os.environ['GOOGLE_SERVICE_ACCOUNT_JSON'], scope)
client = gspread.authorize(creds)
ss = client.open_by_key(os.environ['SHEET_ID'])
w = ss.worksheet('normalized_deals')
recs = w.get_all_records()

session = requests.Session()
session.headers.update({'User-Agent': 'Mozilla/5.0'})

def is_valid_startup_deal(r):
    name = str(r.get('Startup Name','')).strip()
    if not name or name.lower() in ['normalized', 'one of africa', '']:
        return False
    title = str(r.get('Title','')).lower()
    # Exclude non-startup items
    bad = ['airlines raises', 'commercial paper', 'world bank', 'debt hit', 'repays', 'issuance closes']
    if any(b in title for b in bad):
        return False
    if not r.get('Amount'):
        return False
    return True

good_deals = []
for r in recs:
    if is_valid_startup_deal(r):
        try:
            resp = session.get(r['URL'], timeout=25)
            soup = BeautifulSoup(resp.content, 'html.parser')
            for tag in soup(['script','style','nav','footer','header','aside']):
                tag.decompose()
            art = soup.find('article') or soup.find('main')
            content = art.get_text(strip=True, separator=' ')[:2500] if art else r.get('Summary','')
        except:
            content = r.get('Summary','')
        good_deals.append({**r, 'article': content})

channel = load_channel_metadata()
SHORTS_COLUMNS = ['Deal ID', 'Startup', 'Platform', 'Hook', 'Voiceover Script',
                  'Caption', 'Hashtags', 'Visual Cues', 'On Screen Text',
                  'Duration', 'Status', 'Generated At', 'YouTube Title',
                  'YouTube Description', 'Title Formula',
                  'Audio Path', 'Audio Status', 'Audio Generated At']

try:
    ws = ss.worksheet('shorts_scripts')
    ensure_columns(ws, SHORTS_COLUMNS)
    existing = ws.get_all_records()
    existing_companies = {str(r.get('Startup','')).strip().lower() for r in existing if r.get('Startup')}
    existing_ids = {str(r.get('Deal ID','')).strip() for r in existing if r.get('Deal ID')}
    existing_titles = {str(r.get('YouTube Title','')).strip().lower() for r in existing if r.get('YouTube Title')}
except:
    ws = ss.add_worksheet('shorts_scripts', 1000, max(len(SHORTS_COLUMNS), 15))
    ws.append_row(SHORTS_COLUMNS)
    existing_companies = set()
    existing_ids = set()
    existing_titles = set()

def format_amount(amount, currency):
    try:
        amount = float(amount)
    except:
        return f"{amount} {currency}"
    if currency == 'USD':
        if amount >= 1000000000:
            return f"${amount/1000000000:.1f} billion"
        elif amount >= 1000000:
            if amount % 1000000 == 0:
                return f"${int(amount/1000000)} million"
            return f"${amount/1000000:.1f} million"
        else:
            return f"${int(amount):,}"
    return f"{amount:,.0f} {currency}"

# Known company details (enriched via research; can be expanded by AI normalization)
KNOWN = {
    'Minicor': {
        'founded': 'co-founded by Saheed Akinbile and Faizaan Chishtie',
        'location_note': 'a San Francisco-based artificial intelligence startup',
        'description': 'builds technology that allows AI applications to interact with legacy desktop software that lacks modern application programming interfaces',
        'mission': 'help businesses adopt artificial intelligence without replacing the software systems they already rely on',
        'investors': 'IA Ventures, Y Combinator, Paul Graham, Pioneer Fund, and Robinhood Ventures'
    },
    'NoorNation': {
        'description': 'is a clean energy startup that builds solar-powered water infrastructure to help farmers irrigate their land more affordably',
        'mission': 'expand access to sustainable irrigation solutions across rural Egypt and beyond'
    },
    'Vitara Agritech': {
        'description': 'is an agritech company focused on building a more sustainable and equitable shea supply chain that connects women producers in Ghana and Mali to global markets',
        'mission': 'improve livelihoods for women farmers while promoting sustainable sourcing practices'
    },
    'Medikea': {
        'description': 'is a Tanzanian healthtech company building an integrated healthcare network to make quality medical services more accessible and affordable',
        'mission': 'strengthen Tanzania\'s healthcare infrastructure through technology and improved service delivery'
    },
    'MoneyFellows': {
        'founded': 'founded in 2016',
        'description': 'is a fintech platform that digitizes traditional rotating savings and credit associations, known as ROSCAs, to bring trusted group savings to millions of users across Africa',
        'mission': 'expand financial inclusion by providing secure, scalable savings solutions to communities with limited access to traditional banking'
    },
    'OmniRetail': {
        'description': 'is a B2B e-commerce platform that helps retailers across West Africa digitize their operations, access inventory, and secure financing from suppliers',
        'mission': 'transform informal retail markets by providing the tools and infrastructure needed for small businesses to scale and thrive'
    }
}

for d in good_deals:
    name = d['Startup Name'].strip()
    amount = d['Amount']
    currency = d['Currency']
    round_t = d.get('Round') or 'funding'
    countries = d.get('Countries','')
    investors = d.get('Investors','')
    article = d.get('article','')
    deal_id = str(d.get('ID','')).strip()

    if name.lower() in existing_companies or deal_id in existing_ids:
        continue

    amt_str = format_amount(amount, currency)
    k = KNOWN.get(name, {})

    title = build_seo_title(d, channel, avoid=existing_titles)
    if not title:
        title = f"{name} Raises {amt_str}"
    if title.lower() in existing_titles:
        country = countries.split(',')[0].strip()
        if country and country.lower() not in title.lower():
            title = f"{title} ({country})"
    description = build_youtube_description(d, channel)
    formula = choose_title_formula(d)
    hashtags = ' '.join(channel.get('hashtags', []))

    parts = []
    # Opening
    if round_t and round_t.lower() != 'funding':
        parts.append(f"{name} has raised {amt_str} in its {round_t} funding round.")
    else:
        parts.append(f"{name} has raised {amt_str} in new funding.")
    
    # Valuation if found
    m = re.search(r'valuation (?:of )?\$([0-9.]+)\s*(billion|million)', article.lower())
    if m:
        parts.append(f"The company is valued at ${m.group(1)} {m.group(2)} following the round.")
    
    # Investors
    inv = investors or k.get('investors','')
    if inv and inv.lower() not in [name.lower(), '']:
        lead = inv.split(',')[0].strip()
        others = ', '.join([x.strip() for x in inv.split(',')[1:3]]) if ',' in inv else ''
        if others:
            parts.append(f"The round was led by {lead}, with participation from {others}, and others.")
        else:
            parts.append(f"The round included participation from {inv}.")
    
    # Founded/description - 90s scripts need more detail
    founded = k.get('founded','')
    loc = k.get('location_note','')
    desc = k.get('description','')
    if founded and loc:
        parts.append(f"{founded.capitalize()}, {name} is {loc} that {desc}.")
    elif founded and desc:
        parts.append(f"{founded.capitalize()}, {name} {desc}.")
    elif desc:
        parts.append(f"Based in {countries or 'Africa'}, {name} {desc}.")
    else:
        parts.append(f"{name} is a technology company focused on delivering solutions across {countries or 'the region'}.")
    
    # Additional context for 90 seconds
    parts.append(f"The funding will support the company's efforts to scale its platform, expand its operations, and reach more customers across its target markets.")
    
    mission = k.get('mission','')
    if mission:
        parts.append(f"The company aims to {mission}.")
    else:
        parts.append(f"The company aims to strengthen its position in the market and create lasting impact through innovation.")
    
    # Closing
    parts.append(f"This funding round highlights continued investor confidence in {name}'s business model and its potential for growth.")
    
    script = ' '.join(parts)
    caption = f"{name} raises {amt_str} in {round_t} funding." if round_t else f"{name} raises {amt_str} in new funding."
    
    visual = json.dumps([
        {"time":"00:00","action":f"Show {name} logo and name","text":name},
        {"time":"00:08","action":"Display funding amount","text":amt_str},
        {"time":"00:20","action":"Show investors (if available)","text":inv[:50] if inv else ""},
        {"time":"00:35","action":"Show product/platform visuals","text":"What they do"},
        {"time":"01:00","action":f"Show map highlighting {countries}","text":countries},
        {"time":"01:15","action":"Closing graphic","text":"Funding News"}
    ])
    on_screen = json.dumps([name, amt_str, f"{round_t} Round" if round_t else "Funding"])
    
    ws.append_row([d['ID'], name, 'shorts', '', script, caption, hashtags, visual, on_screen, 90, 'ready', datetime.now(timezone.utc).isoformat(), title, description, formula])
    existing_companies.add(name.lower())
    if deal_id:
        existing_ids.add(deal_id)
    existing_titles.add(title.lower())
    print(f'Generated: {name} ({len(script.split())} words) | {title}')

print('Done')
