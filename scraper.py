"""
JobRadar scraper — uses aiohttp if available, falls back to concurrent.futures + urllib
"""
import re
import json
import logging
import ssl
import urllib.request
import urllib.error
from datetime import datetime, timezone, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed
from bs4 import BeautifulSoup
from urllib.parse import urljoin
from companies import COMPANIES

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
}

MAX_WORKERS = 30   # parallel threads
TIMEOUT     = 15   # seconds per request

MONTH_MAP = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}


def now_utc():
    return datetime.now(timezone.utc)


def parse_relative_date(text: str):
    if not text:
        return None
    text = text.strip().lower()
    now = now_utc()

    if re.search(r'today|just now', text):
        return now
    m = re.search(r'(\d+)\s*(minute|min)\w*\s*ago', text, re.I)
    if m:
        return now - timedelta(minutes=int(m.group(1)))
    m = re.search(r'(\d+)\s*(hour|hr)\w*\s*ago', text, re.I)
    if m:
        return now - timedelta(hours=int(m.group(1)))
    m = re.search(r'(\d+)\s*day\w*\s*ago', text, re.I)
    if m:
        return now - timedelta(days=int(m.group(1)))
    m = re.search(r'(\d{4}-\d{2}-\d{2}T\d{2}:\d{2})', text)
    if m:
        try:
            return datetime.fromisoformat(m.group(1)).replace(tzinfo=timezone.utc)
        except Exception:
            pass
    m = re.search(r'(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*\s+(\d{1,2}),?\s+(\d{4})', text, re.I)
    if m:
        try:
            mo = MONTH_MAP[m.group(1)[:3].lower()]
            return datetime(int(m.group(3)), mo, int(m.group(2)), tzinfo=timezone.utc)
        except Exception:
            pass
    return None


def is_within_hours(dt, hours=24):
    if dt is None:
        return False
    return (now_utc() - dt).total_seconds() <= hours * 3600


def extract_jobs(html: str, base_url: str, keyword: str, company: dict) -> list:
    soup = BeautifulSoup(html, "lxml")
    kw = keyword.lower()
    jobs = []
    seen = set()

    # Strategy 1: JSON-LD JobPosting
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
            items = data if isinstance(data, list) else [data]
            for item in items:
                if not isinstance(item, dict) or item.get("@type") not in ("JobPosting",):
                    continue
                title = item.get("title") or item.get("name") or ""
                if kw not in title.lower():
                    continue
                date_str = item.get("datePosted") or item.get("datePublished") or ""
                posted_dt = parse_relative_date(date_str)
                url = item.get("url") or base_url
                if url in seen:
                    continue
                seen.add(url)
                jobs.append({
                    "title": title,
                    "company": company["name"],
                    "sector": company["sector"],
                    "url": url,
                    "posted_at": posted_dt.isoformat() if posted_dt else None,
                    "within_1h": is_within_hours(posted_dt, 1),
                    "within_24h": is_within_hours(posted_dt, 24),
                    "scraped_at": now_utc().isoformat(),
                })
        except Exception:
            pass

    if jobs:
        return jobs

    # Strategy 2: anchor scan
    containers = soup.find_all(
        ["article", "li", "div", "tr"],
        class_=re.compile(r'job|position|role|career|opening|listing|vacancy', re.I),
    ) or [soup]

    for container in containers:
        for link in container.find_all("a", href=True):
            text = link.get_text(separator=" ", strip=True)
            if kw not in text.lower():
                continue
            href = urljoin(base_url, link["href"])
            if href in seen or not href.startswith("http"):
                continue
            seen.add(href)

            # Walk up looking for a date
            date_text = ""
            parent = link.parent
            for _ in range(5):
                if parent is None:
                    break
                pt = parent.get_text(" ", strip=True)
                for pat in [
                    r'(\d+\s*(?:hour|hr|minute|min)\w*\s*ago)',
                    r'(posted\s+today)',
                    r'(\d{4}-\d{2}-\d{2}T\d{2}:\d{2})',
                    r'"datePosted"\s*:\s*"([^"]+)"',
                ]:
                    m = re.search(pat, pt, re.I)
                    if m:
                        date_text = m.group(1)
                        break
                if date_text:
                    break
                parent = parent.parent

            posted_dt = parse_relative_date(date_text) if date_text else None
            jobs.append({
                "title": text[:120],
                "company": company["name"],
                "sector": company["sector"],
                "url": href,
                "posted_at": posted_dt.isoformat() if posted_dt else None,
                "within_1h": is_within_hours(posted_dt, 1),
                "within_24h": True if posted_dt is None else is_within_hours(posted_dt, 24),
                "scraped_at": now_utc().isoformat(),
            })
    return jobs


def fetch_company(company: dict, keyword: str) -> dict:
    url = company["career_url"]
    result = {"company": company["name"], "sector": company["sector"],
              "career_url": url, "status": "error", "jobs": [], "error": None}
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    try:
        req = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=TIMEOUT, context=ctx) as resp:
            content_type = resp.headers.get("Content-Type", "")
            if "text" not in content_type and "html" not in content_type:
                result["status"] = "skipped"
                return result
            html = resp.read().decode("utf-8", errors="replace")
            jobs = extract_jobs(html, url, keyword, company)
            result["jobs"] = jobs
            result["status"] = "ok"
            logger.info(f"✓ {company['name']} — {len(jobs)} jobs")
    except Exception as e:
        result["error"] = str(e)[:80]
        logger.warning(f"✗ {company['name']} — {e}")
    return result


def run_scraper(keyword: str, time_filter: str = "24h") -> dict:
    hours = 1 if time_filter == "1h" else 24
    logger.info(f"Scanning {len(COMPANIES)} companies | keyword='{keyword}' | filter={time_filter}")

    results = []
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = {pool.submit(fetch_company, c, keyword): c for c in COMPANIES}
        for future in as_completed(futures):
            results.append(future.result())

    all_jobs = []
    company_results = []
    for r in results:
        company_results.append({
            "company": r["company"],
            "sector": r["sector"],
            "career_url": r["career_url"],
            "status": r["status"],
            "jobs_found": len(r["jobs"]),
            "error": r.get("error"),
        })
        for job in r["jobs"]:
            within = job["within_1h"] if hours == 1 else job["within_24h"]
            if within:
                all_jobs.append(job)

    all_jobs.sort(key=lambda j: j.get("posted_at") or "", reverse=True)

    return {
        "keyword": keyword,
        "time_filter": time_filter,
        "scraped_at": now_utc().isoformat(),
        "total_companies": len(COMPANIES),
        "companies_ok": sum(1 for r in company_results if r["status"] == "ok"),
        "total_jobs": len(all_jobs),
        "jobs": all_jobs,
        "company_results": company_results,
    }


# Alias for app.py
scrape_sync = run_scraper

if __name__ == "__main__":
    import sys, json
    kw = sys.argv[1] if len(sys.argv) > 1 else "software engineer"
    print(json.dumps(run_scraper(kw, "24h"), indent=2))
