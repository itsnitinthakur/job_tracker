# JobRadar India 🎯
Real-time job scanner across India's top 100 company career pages.

## What it does
- Scans **100 company career pages in parallel** (async/aiohttp)
- Matches your keyword against job titles
- Filters results to **last 1 hour** or **last 24 hours**
- Displays a live dashboard with company, sector, and apply link

## Setup

```bash
# 1. Clone / download this folder
cd job-tracker

# 2. Create virtual environment
python -m venv venv
source venv/bin/activate      # Windows: venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Run the app
python app.py
```

Open **http://localhost:5000** in your browser.

## Usage
1. Type a job role (e.g. `Data Engineer`, `Product Manager`, `Backend Developer`)
2. Choose **Last 24h** or **Last 1h**
3. Click **Scan Now**
4. Wait ~15–30 seconds while all 100 sites are scraped in parallel
5. Browse results, filter by sector, click **View Job** to apply

## Architecture
```
job-tracker/
├── app.py          # Flask web server + API endpoints
├── scraper.py      # Async scraper (aiohttp + BeautifulSoup)
├── companies.py    # 100 companies with career page URLs
├── templates/
│   └── index.html  # Dashboard UI (Bootstrap 5 + vanilla JS)
└── requirements.txt
```

## How scraping works
1. **Parallel requests** — all 100 companies hit simultaneously via `asyncio`
2. **Strategy 1** — JSON-LD `JobPosting` schema (most reliable, used by Google Jobs)
3. **Strategy 2** — HTML anchor scanning with date extraction near job links
4. **Date parsing** — handles "2 hours ago", "posted today", ISO dates, month-name dates
5. **Filtering** — only returns jobs within your chosen time window

## Limitations
- Some company sites use heavy JavaScript (Angular/React SPAs) — these won't be fully parsed by the HTML scraper. For those, consider adding Playwright/Selenium for a small subset.
- Career pages change structure over time — URL list may need periodic updates.

## Extending
- Add more companies in `companies.py`
- Add Playwright for JS-heavy sites (Naukri, LinkedIn, etc.)
- Add email/Slack notifications when new jobs found
- Deploy to Render/Railway/Fly.io for always-on scanning
