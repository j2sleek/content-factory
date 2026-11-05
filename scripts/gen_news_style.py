import json, gspread, requests
from oauth2client.service_account import ServiceAccountCredentials
from bs4 import BeautifulSoup
import os
from datetime import datetime, timezone

scope = ['https://spreadsheets.google.com/feeds','https://www.googleapis.com/auth/drive']
creds = ServiceAccountCredentials.from_json_keyfile_name(os.environ['GOOGLE_SERVICE_ACCOUNT_JSON'], scope)
client = gspread.authorize(creds)
ss = client.open_by_key(os.environ['SHEET_ID'])
w = ss.worksheet('normalized_deals')
recs = w.get_all_records()

session = requests.Session()
session.headers.update({'User-Agent': 'Mozilla/5.0'})

good_deals = []
for r in recs:
    name = r.get('Startup Name','')
    if name and r.get('Amount') and r.get('Countries'):
        try:
            resp = session.get(r['URL'], timeout=30)
            soup = BeautifulSoup(resp.content, 'html.parser')
            for tag in soup(['script','style','nav','footer','header','aside']): 
                tag.decompose()
            art = soup.find('article') or soup.find('main')
            content = art.get_text(strip=True, separator=' ')[:2000] if art else r.get('Summary','')
        except:
            content = r.get('Summary','')
        good_deals.append({**r, 'article': content})

try:
    ws = ss.worksheet('shorts_scripts')
    ss.del_worksheet(ws)
except:
    pass
ws = ss.add_worksheet('shorts_scripts', 1000, 15)
ws.append_row(['Deal ID', 'Startup', 'Platform', 'Hook', 'Voiceover Script', 
             'Caption', 'Hashtags', 'Visual Cues', 'On Screen Text', 
             'Duration', 'Status', 'Generated At'])

for d in good_deals:
    name = d['Startup Name']
    amount = float(d['Amount']) if d['Amount'] else 0
    currency = d['Currency']
    round_t = d['Round'] or 'funding'
    countries = d['Countries']
    article = d.get('article','').lower()
    
    if currency == 'USD':
        if amount >= 1000000000:
            amt_str = f"${amount/1000000000:.1f} billion"
        elif amount >= 1000000:
            if amount % 1000000 == 0:
                amt_str = f"${int(amount/1000000)} million"
            else:
                amt_str = f"${amount/1000000:.1f} million"
        else:
            amt_str = f"${int(amount):,}"
    else:
        amt_str = f"{amount:,.0f} {currency}"
    
    # Extract info
    investors = d.get('Investors','')
    founders = ''
    year = ''
    
    # Build script in news style
    script_parts = []
    script_parts.append(f"{name} has raised {amt_str} in its {round_t} funding round.")
    
    # Add valuation if found
    if 'valuation' in article:
        # try to extract
        import re
        m = re.search(r'valuation.*?\$([0-9.]+)\s*(billion|million)', article)
        if m:
            script_parts[0] = f"{name} has raised {amt_str} in its {round_t} funding round, bringing its valuation to ${m.group(1)} {m.group(2)}."
    
    if investors:
        script_parts.append(f"The round was led by {investors.split(',')[0]} with participation from others.")
    
    # Add company description
    if name == 'NoorNation':
        script_parts.append(f"Founded to address water scarcity, {name} is a clean energy startup that builds solar-powered water infrastructure to help farmers in Egypt irrigate their land more affordably.")
        script_parts.append(f"The company aims to expand access to sustainable irrigation solutions across rural Egypt and beyond.")
    elif name == 'Vitara Agritech':
        script_parts.append(f"Founded to support agricultural communities, {name} is an agritech company focused on building a more sustainable and equitable shea supply chain that connects women producers in Ghana and Mali to global markets.")
        script_parts.append(f"The company aims to improve livelihoods for women farmers while promoting sustainable sourcing practices.")
    elif name == 'Medikea':
        script_parts.append(f"Founded to improve healthcare access, {name} is a Tanzanian healthtech company building an integrated healthcare network to make quality medical services more accessible and affordable across the country.")
        script_parts.append(f"The company aims to strengthen Tanzania's healthcare infrastructure through technology and improved service delivery.")
    elif name == 'MoneyFellows':
        script_parts.append(f"Founded in 2016, {name} is a fintech platform that digitizes traditional rotating savings and credit associations, known as ROSCAs, to bring trusted group savings to millions of users across Africa.")
        script_parts.append(f"The company aims to expand financial inclusion by providing secure, scalable savings solutions to communities with limited access to traditional banking.")
    elif name == 'OmniRetail':
        script_parts.append(f"Founded to support small businesses, {name} is a B2B e-commerce platform that helps retailers across West Africa digitize their operations, access inventory, and secure financing from suppliers.")
        script_parts.append(f"The company aims to transform informal retail markets by providing the tools and infrastructure needed for small businesses to scale and thrive.")
    else:
        script_parts.append(f"{name} is a technology company based in {countries} focused on solving local challenges through innovative solutions.")
        script_parts.append(f"The company aims to scale its operations and expand its impact across the region.")
    
    script = ' '.join(script_parts)
    caption = f"{name} raises {amt_str} in {round_t} funding round."
    hashtags = "#AfricanStartups #TechAfrica #VentureCapital #FundingNews"
    
    visual = json.dumps([
        {"time":"00:00","action":f"Show {name} logo","text":name},
        {"time":"00:08","action":"Show funding graphic","text":amt_str},
        {"time":"00:18","action":f"Show {countries} map","text":countries},
        {"time":"00:35","action":"Show product/service visual","text":""}
    ])
    on_screen = json.dumps([name, amt_str, f"{round_t} Round"])
    
    ws.append_row([d['ID'], name, 'shorts', '', script, caption, hashtags, visual, on_screen, 55, 'ready', datetime.now(timezone.utc).isoformat()])
    print(f'Generated: {name}')

print('Done')
