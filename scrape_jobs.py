import os
import re
import json
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor, as_completed
import requests
import gspread

# --- CUSTOMIZE YOUR FILTERS HERE (all lowercase) ---
ROLE_KEYWORDS = ["backend", "node", "python", "full stack", "ruby on rails", "devOps engineer", "site reliability engineer", "reactJS", "frontend", "java", "engineer", "developer"]
EXCLUDE_COMPANIES = []  # e.g. ["coinbase", "spotify"]
ALLOWED_EMPLOYMENT_TYPES = ["full-time", "part-time", "contract", "hourly"]

# Only keep jobs matching these India / Global keywords (when no other country is locked)
ALLOW_LOCATION_TERMS = [
    "india", "apac", "asia", "worldwide", "global", "anywhere",
    "remote", "remote job", "homeoffice", "work from home"
]

# Reject any job restricted to specific non-India regions, countries, or cities
BLOCK_LOCATION_PATTERNS = [
    r"\bhybrid\b", r"\bhq\b", r"\boffice\b",
    r"\bus\b", r"\bu\.s\b", r"\busa\b", r"united states", r"north america", r"americas",
    r"\bcanada\b", r"\btoronto\b", r"\bvancouver\b", r"\bmexico\b", r"\blatam\b",
    r"\bbrazil\b", r"\bargentina\b", r"\bbuenos aires\b", r"\bcolombia\b",
    r"\buk\b", r"\bu\.k\b", r"united kingdom", r"\blondon\b", r"\bireland\b",
    r"\beu\b", r"\beurope\b", r"\bemea\b", r"\bgermany\b", r"\bberlin\b",
    r"\bfrance\b", r"\bparis\b", r"\bspain\b", r"\bmadrid\b", r"\bportugal\b",
    r"\bnetherlands\b", r"\bamsterdam\b", r"\bpoland\b", r"\bwarsaw\b",
    r"\bdenmark\b", r"\baustria\b", r"\bbulgaria\b", r"\bukraine\b", r"\bbucharest\b",
    r"\bphilippines\b", r"\bsingapore\b", r"\bkorea\b", r"\bpangyo\b",
    r"\bjapan\b", r"\btokyo\b", r"\bchina\b", r"\bvietnam\b",
    r"\baustralia\b", r"\bsydney\b", r"\bmelbourne\b", r"\bisrael\b", r"\btel aviv\b",
    r"\bnew york\b", r"\bsan francisco\b", r"\bsf\b", r"\bseattle\b",
    r"\bsunnyvale\b", r"\bwashington\b", r"\batlanta\b", r"\bcalifornia\b", r"\btexas\b"
]

REMOTE_SLUG_SOURCES = [
    ("greenhouse", f"https://{'raw'}.{'githubusercontent.com'}/Feashliaa/job-board-aggregator/main/data/greenhouse_companies.json"),
    ("lever", f"https://{'raw'}.{'githubusercontent.com'}/Feashliaa/job-board-aggregator/main/data/lever_companies.json"),
    ("ashby", f"https://{'raw'}.{'githubusercontent.com'}/Feashliaa/job-board-aggregator/main/data/ashby_companies.json"),
]
MAX_AUTO_SLUGS_PER_ATS = 80

def get_sheet():
    creds_info = json.loads(os.environ["GCP_SERVICE_ACCOUNT_JSON"])
    client = gspread.service_account_from_dict(creds_info)
    return client.open_by_key(os.environ["SHEET_ID"]).worksheet("Jobs")

def is_relevant(title: str, location: str, is_remote_flag: bool = False) -> bool:
    if ROLE_KEYWORDS and not any(kw in title.lower() for kw in ROLE_KEYWORDS):
        return False

    loc_lower = (location or "").strip().lower()

    # If location is blank, only trust it if the ATS explicitly flagged it remote
    if not loc_lower:
        return is_remote_flag

    # Always allow if "india" or "worldwide" is explicitly named (unless hybrid/office)
    if ("india" in loc_lower or "worldwide" in loc_lower) and not re.search(r"\b(hybrid|hq|office)\b", loc_lower):
        return True

    # Reject if location mentions any blocked country, city, or on-site/hybrid tag
    if any(re.search(pat, loc_lower) for pat in BLOCK_LOCATION_PATTERNS):
        return False

    # Keep only if it contains a generic remote/global term (e.g., "Remote", "Anywhere", "APAC")
    return any(term in loc_lower for term in ALLOW_LOCATION_TERMS)

def load_all_companies() -> list[dict]:
    seen = set()
    all_companies = []

    if os.path.exists("companies.json"):
        with open("companies.json", "r", encoding="utf-8") as f:
            for c in json.load(f):
                key = (c["ats"].lower(), c["slug"].lower())
                if key not in seen and c["name"].lower() not in EXCLUDE_COMPANIES:
                    seen.add(key)
                    all_companies.append(c)

    for ats, url in REMOTE_SLUG_SOURCES:
        try:
            res = requests.get(url, timeout=15)
            if res.status_code == 200:
                slugs = res.json()
                added = 0
                for item in slugs:
                    slug = item if isinstance(item, str) else item.get("slug", "")
                    name = slug.replace("-", " ").title() if isinstance(item, str) else item.get("name", slug)
                    key = (ats, slug.lower())
                    if slug and key not in seen and name.lower() not in EXCLUDE_COMPANIES:
                        seen.add(key)
                        all_companies.append({"name": name, "ats": ats, "slug": slug})
                        added += 1
                        if added >= MAX_AUTO_SLUGS_PER_ATS:
                            break
        except Exception as e:
            print(f"Skipping auto-slug source ({ats}): {e}")

    return all_companies

def fetch_company_jobs(company: dict) -> list[dict]:
    name, ats, slug = company["name"], company["ats"].lower(), company["slug"]
    if name.lower() in EXCLUDE_COMPANIES:
        return []
    jobs = []
    try:
        if ats == "greenhouse":
            url = f"https://{'boards-api'}.{'greenhouse.io'}/v1/boards/{slug}/jobs"
            res = requests.get(url, timeout=12).json()
            for j in res.get("jobs", []):
                loc = j.get("location", {}).get("name", "")
                if is_relevant(j["title"], loc):
                    jobs.append({"company": name, "title": j["title"], "location": loc, "ats": "Greenhouse", "url": j["absolute_url"]})

        elif ats == "lever":
            url = f"https://{'api'}.{'lever.co'}/v0/postings/{slug}?mode=json"
            res = requests.get(url, timeout=12).json()
            if isinstance(res, list):
                for j in res:
                    loc = j.get("categories", {}).get("location", "")
                    remote_flag = j.get("workplaceType") == "remote"
                    if is_relevant(j["text"], loc, remote_flag):
                        jobs.append({"company": name, "title": j["text"], "location": loc or "Remote", "ats": "Lever", "url": j["hostedUrl"]})

        elif ats == "ashby":
            url = f"https://{'api'}.{'ashbyhq.com'}/posting-api/job-board/{slug}"
            res = requests.get(url, timeout=12).json()
            for j in res.get("jobs", []):
                loc = j.get("location", "")
                remote_flag = bool(j.get("isRemote")) or j.get("workplaceType") == "Remote"
                if is_relevant(j["title"], loc, remote_flag):
                    jobs.append({"company": name, "title": j["title"], "location": loc or "Remote", "ats": "Ashby", "url": j["jobUrl"]})

        elif ats == "workable":
            url = f"https://{'apply'}.{'workable.com'}/api/v3/accounts/{slug}/jobs"
            res = requests.post(url, json={"query": "", "location": [], "department": [], "worktype": [], "remote": []}, timeout=12).json()
            for j in res.get("results", []):
                loc = j.get("location", {}).get("country", "")
                remote_flag = bool(j.get("remote"))
                job_url = f"https://{'apply'}.{'workable.com'}/{slug}/j/{j['shortcode']}/"
                if is_relevant(j["title"], loc, remote_flag):
                    jobs.append({"company": name, "title": j["title"], "location": loc or "Remote", "ats": "Workable", "url": job_url})

        elif ats == "smartrecruiters":
            url = f"https://{'api'}.{'smartrecruiters.com'}/v1/companies/{slug}/postings"
            res = requests.get(url, timeout=12).json()
            for j in res.get("content", []):
                loc = j.get("location", {}).get("city", "") + " " + j.get("location", {}).get("country", "")
                remote_flag = bool(j.get("location", {}).get("remote"))
                job_url = f"https://{'jobs'}.{'smartrecruiters.com'}/{slug}/{j['id']}"
                if is_relevant(j["name"], loc, remote_flag):
                    jobs.append({"company": name, "title": j["name"], "location": loc.strip() or "Remote", "ats": "SmartRecruiters", "url": job_url})
    except Exception:
        pass
    return jobs

def fetch_global_remote_feeds() -> list[dict]:
    jobs = []

    try:
        url = f"https://{'remotive'}.{'com'}/api/remote-jobs"
        res = requests.get(url, timeout=20).json()
        for j in res.get("jobs", []):
            company = j.get("company_name", "")
            title = j.get("title", "")
            loc = j.get("candidate_required_location", "Worldwide")
            if company.lower() not in EXCLUDE_COMPANIES and is_relevant(title, loc, True):
                jobs.append({"company": company, "title": title, "location": loc, "ats": "Remotive", "url": j["url"]})
    except Exception as e:
        print(f"Remotive error: {e}")

    try:
        url = f"https://{'jobicy'}.{'com'}/api/v2/remote-jobs?count=50"
        res = requests.get(url, timeout=20).json()
        for j in res.get("jobs", []):
            company = j.get("companyName", "")
            title = j.get("jobTitle", "")
            loc = j.get("jobGeo", "Worldwide")
            if company.lower() not in EXCLUDE_COMPANIES and is_relevant(title, loc, True):
                jobs.append({"company": company, "title": title, "location": loc, "ats": "Jobicy", "url": j["url"]})
    except Exception as e:
        print(f"Jobicy error: {e}")

    try:
        url = f"https://{'www'}.{'arbeitnow.com'}/api/job-board-api"
        res = requests.get(url, timeout=20).json()
        for j in res.get("data", []):
            if j.get("remote"):
                company = j.get("company_name", "")
                title = j.get("title", "")
                loc = j.get("location", "Remote")
                if company.lower() not in EXCLUDE_COMPANIES and is_relevant(title, loc, True):
                    jobs.append({"company": company, "title": title, "location": loc, "ats": "Arbeitnow", "url": j["url"]})
    except Exception as e:
        print(f"Arbeitnow error: {e}")

    try:
        url = f"https://{'himalayas'}.{'app'}/jobs/api?limit=50"
        res = requests.get(url, timeout=20).json()
        for j in res.get("jobs", []):
            company = j.get("companyName", "")
            title = j.get("title", "")
            locs = j.get("locationRestrictions") or ["Worldwide"]
            loc_str = ", ".join(locs) if isinstance(locs, list) else str(locs)
            job_url = j.get("applicationLink") or j.get("guid", "")
            if job_url and company.lower() not in EXCLUDE_COMPANIES and is_relevant(title, loc_str, True):
                jobs.append({"company": company, "title": title, "location": loc_str, "ats": "Himalayas", "url": job_url})
    except Exception as e:
        print(f"Himalayas error: {e}")

        # We Work Remotely (Official Programming RSS)
    try:
        url = f"https://{'weworkremotely'}.{'com'}/categories/remote-programming-jobs.rss"
        root = ET.fromstring(requests.get(url, timeout=15).text)
        for item in root.findall("./channel/item"):
            raw_title = item.findtext("title", "")
            job_url = item.findtext("link", "")
            loc = item.findtext("region", "Worldwide")
            company, title = [p.strip() for p in raw_title.split(":", 1)] if ":" in raw_title else ("WeWorkRemotely", raw_title)
            if job_url and company.lower() not in EXCLUDE_COMPANIES and is_relevant(title, loc, True):
                jobs.append({"company": company, "title": title, "location": loc, "ats": "WeWorkRemotely", "url": job_url})
    except Exception as e:
        print(f"WeWorkRemotely error: {e}")

    # Verified working RSS feeds
    
    extra_rss_feeds = [
        ("CryptoJobsList", f"https://{'cryptojobslist'}.{'com'}/rss"),
        ("NoDesk", f"https://{'nodesk'}.{'co'}/remote-jobs/index.xml"),
        ("EURemoteJobs", f"https://{'euremotejobs'}.{'com'}/feed/"),
    ]
    for source_name, rss_url in extra_rss_feeds:
        try:
            xml_text = requests.get(rss_url, headers={"User-Agent": "Mozilla/5.0"}, timeout=15).text
            root = ET.fromstring(xml_text)
            for item in root.findall("./channel/item"):
                raw_title = item.findtext("title", "").strip()
                job_url = item.findtext("link", "").strip()
                company = item.findtext("company", "").strip()
                title = raw_title

                # Extract company name if embedded in title ("Role at Company" or "Company: Role")
                if not company:
                    if " at " in raw_title:
                        title, company = [p.strip() for p in raw_title.rsplit(" at ", 1)]
                    elif ":" in raw_title:
                        company, title = [p.strip() for p in raw_title.split(":", 1)]
                    else:
                        company = source_name

                if job_url and company.lower() not in EXCLUDE_COMPANIES and is_relevant(title, "Worldwide", True):
                    jobs.append({"company": company, "title": title, "location": "Worldwide", "ats": source_name, "url": job_url})
        except Exception as e:
            print(f"{source_name} error: {e}")


    # RemoteOK Official JSON API
    try:
        url = f"https://{'remoteok'}.{'com'}/api"
        res = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=15).json()
        for j in res[1:]:
            company = j.get("company", "")
            title = j.get("position", "")
            loc = j.get("location", "Worldwide") or "Worldwide"
            job_url = j.get("url", "")
            if job_url and company.lower() not in EXCLUDE_COMPANIES and is_relevant(title, loc, True):
                jobs.append({"company": company, "title": title, "location": loc, "ats": "RemoteOK", "url": job_url})
    except Exception as e:
        print(f"RemoteOK error: {e}")

    # Working Nomads Official JSON API
    try:
        url = f"https://{'www'}.{'workingnomads.com'}/api/exposed_jobs/"
        res = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=15).json()
        for j in res:
            company = j.get("company_name", "")
            title = j.get("title", "")
            loc = j.get("location", "Worldwide") or "Worldwide"
            job_url = j.get("url", "")
            if job_url and company.lower() not in EXCLUDE_COMPANIES and is_relevant(title, loc, True):
                jobs.append({"company": company, "title": title, "location": loc, "ats": "WorkingNomads", "url": job_url})
    except Exception as e:
        print(f"WorkingNomads error: {e}")

    return jobs

def main():
    sheet = get_sheet()
    existing_urls = set(sheet.col_values(6)[1:])
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    companies = load_all_companies()
    print(f"Scanning {len(companies)} ATS boards + 4 global remote feeds...")

    new_rows = []
    with ThreadPoolExecutor(max_workers=15) as executor:
        futures = [executor.submit(fetch_company_jobs, c) for c in companies]
        for future in as_completed(futures):
            for job in future.result():
                if job["url"] not in existing_urls:
                    new_rows.append([today, job["company"], job["title"], job["location"], job["ats"], job["url"]])
                    existing_urls.add(job["url"])

    for job in fetch_global_remote_feeds():
        if job["url"] not in existing_urls:
            new_rows.append([today, job["company"], job["title"], job["location"], job["ats"], job["url"]])
            existing_urls.add(job["url"])

    if new_rows:
        sheet.append_rows(new_rows, value_input_option="USER_ENTERED")
        print(f"Success: Added {len(new_rows)} new remote jobs.")
    else:
        print("No new matching jobs found today.")

if __name__ == "__main__":
    main()
