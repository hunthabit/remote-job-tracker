Direct-to-ATS Remote Job Intelligence Engine

An automated, serverless job-discovery pipeline that bypasses noisy job aggregators by pulling open remote roles directly from 240+ company ATS endpoints (Greenhouse, Lever, Ashby, Workable, SmartRecruiters) and 10 global remote feeds every morning—delivering deduplicated, structured opportunities straight to Google Sheets at zero hosting cost.

Architecture & Key Features

• Concurrent Multi-Source Ingestion: Uses Python's ThreadPoolExecutor to query 240+ public ATS JSON endpoints alongside global RSS/JSON feeds in under 15 seconds per run.
• Smart Geo & Role Filtering: Applies regex-based location allowlisting and city/on-site exclusion rules to surface verified India-remote and Worldwide engineering roles without region-locked clutter.
• Employment-Type Classification: Automatically parses native ATS metadata and job titles to categorize roles into Full-Time, Part-Time, Contract, and Hourly.
• Zero-Cost Cloud Automation: Scheduled daily via GitHub Actions (cron) and authenticated via a Google Cloud Service Account (gspread) with URL-level deduplication against historical records.

Tech Stack

• Language & Concurrency: Python 3.11 (requests, concurrent.futures, xml.etree.ElementTree, re)
• Storage & Auth: Google Sheets API, Google Cloud Service Account (gspread)
• CI/CD & Scheduling: GitHub Actions

Setup & Configuration

1. Google Sheets & GCP: Enable the Google Sheets and Drive APIs, create a Service Account JSON key, and share a target spreadsheet (with a Jobs tab) with the service account email.
2. GitHub Secrets: Add SHEET_ID and GCP_SERVICE_ACCOUNT_JSON under Settings → Secrets and variables → Actions.
3. Custom Filters: Edit ROLE_KEYWORDS, EXCLUDE_COMPANIES, or companies.json to tailor target stacks, blocked companies, and priority ATS slugs.
