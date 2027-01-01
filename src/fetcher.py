import argparse
import http.client
import html
import json
import os
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from concurrent.futures import TimeoutError as FuturesTimeoutError
from pathlib import Path

from matcher import score_job
from queue_db import get_connection, init_db, list_jobs, upsert_job

# Guard against hanging Windows SSL handshakes
socket.setdefaulttimeout(12)


def load_dotenv(env_path: Path = Path(".env")) -> None:
    if not env_path.exists():
        return
    # utf-8-sig strips the BOM that some Windows editors add
    for line in env_path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            k = k.strip().removeprefix("export ").strip()
            os.environ.setdefault(k, v.strip().strip('"').strip("'"))


load_dotenv()

MY_RESUME_PATH = Path("data/my_resume.json")
SAMPLE_RESUME_PATH = Path("data/sample_resume.json")
RESUME_PATH = MY_RESUME_PATH if MY_RESUME_PATH.exists() else SAMPLE_RESUME_PATH
COMPANIES_PATH = Path("config/companies.json")

MAX_YEARS_ALLOWED = 3
MIN_MATCHED_SKILLS = 1
FETCH_TIMEOUT_SECONDS = 45

SENIOR_TITLE_WORDS = (
    "staff",
    "principal",
    "director",
    "vp ",
    "head of",
    "architect",
    "manager",
    "senior",
    "sr.",
    "sr ",
    "lead",
)

NON_TECH_TITLE_WORDS = (
    "accountant",
    "accounting",
    "legal",
    "controller",
    "recruiter",
    "recruiting",
    "people support",
    "payroll",
    "tax ",
    "counsel",
    "fraud",
    "financial crimes",
    "compliance",
    "audit",
    "billing",
    "operations associate",
)

# Desktop / end-user IT support roles, which often hide behind a generic title
EXCLUDED_DESCRIPTION_PATTERN = re.compile(r"\beuc\b|end[- ]user computing", re.IGNORECASE)

BANGALORE_TERMS = ("bangalore", "bengaluru")

CORE_SKILL_FALLBACKS = [
    "SQL",
    "MySQL",
    "Python",
    "REST API",
    "API",
    "JSON",
    "Postman",
    "cURL",
    "Webhook",
    "HTML",
    "CSS",
    "Node.js",
    "Express",
    "Salesforce",
    "Chrome DevTools",
    "Root Cause Analysis",
    "Troubleshooting",
]

WEB_SEARCH_QUERIES = [
    "technical support engineer",
    "support engineer",
    "integration engineer",
    "implementation engineer",
    "application support",
]


def build_url(host: str, path: str, query: str = "") -> str:
    return urllib.parse.urlunparse(("https", host, path, "", query, ""))


def strip_html(raw_html: str) -> str:
    text = html.unescape(raw_html or "")
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def is_bangalore_location(location: str) -> bool:
    loc = (location or "").lower()
    return any(term in loc for term in BANGALORE_TERMS)


def is_relevant_and_fit(title: str, description: str) -> bool:
    t = (title or "").lower()
    if any(word in t for word in SENIOR_TITLE_WORDS):
        return False
    if any(word in t for word in NON_TECH_TITLE_WORDS):
        return False
    if EXCLUDED_DESCRIPTION_PATTERN.search(description or ""):
        return False
    matches = re.findall(
        r"(\d{1,2})\s*(?:\+|-\s*\d{1,2}|\s*to\s*\d{1,2})?\s*(?:years?|yrs?)\s+(?:of\s+)?(?:[\w-]+\s+){0,3}experience",
        (description or "").lower(),
    )
    if matches:
        min_req_years = [int(m) for m in matches if 1 <= int(m) <= 15]
        if min_req_years and min(min_req_years) > MAX_YEARS_ALLOWED:
            return False
    return True


def normalize_boards(config: dict) -> list[tuple[str, str]]:
    items = []
    for ats in ("greenhouse", "lever", "ashby"):
        for slug in config.get(ats, []):
            items.append((ats, slug))
    return items


def fetch_json(url: str, label: str, retries: int = 1):
    req = urllib.request.Request(url, headers={"User-Agent": "job-application-copilot/1.0"})
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                raw = resp.read()
            return json.loads(raw.decode("utf-8"))
        except urllib.error.HTTPError as e:
            print(f"  [Skip] {label}: HTTP {e.code}")
            return None
        except (http.client.IncompleteRead, TimeoutError, urllib.error.URLError, json.JSONDecodeError) as e:
            if attempt < retries:
                time.sleep(0.8)
                continue
            print(f"  [Skip] {label}: {e}")
            return None
        except Exception as e:
            print(f"  [Skip] {label}: {e}")
            return None


def fetch_board_jobs(ats: str, slug: str) -> list[dict]:
    normalized = []
    if ats == "greenhouse":
        url = build_url("boards-api.greenhouse.io", f"/v1/boards/{slug}/jobs", "content=true")
        data = fetch_json(url, f"gh:{slug}")
        for job in (data or {}).get("jobs", []):
            normalized.append({
                "job_id": f"GH-{slug}-{job['id']}",
                "company": slug.replace("-", " ").title(),
                "title": job.get("title", ""),
                "location": (job.get("location") or {}).get("name", "Not specified"),
                "url": job.get("absolute_url", ""),
                "description": strip_html(job.get("content", "")),
            })
    elif ats == "lever":
        url = build_url("api.lever.co", f"/v0/postings/{slug}", "mode=json")
        data = fetch_json(url, f"lever:{slug}", retries=2)
        for job in data or []:
            lists_text = " ".join(
                f"{sec.get('text', '')} {sec.get('content', '')}"
                for sec in (job.get("lists") or [])
            )
            desc = strip_html(f"{job.get('descriptionPlain', '')} {lists_text}")
            normalized.append({
                "job_id": f"LV-{slug}-{job['id']}",
                "company": slug.replace("-", " ").title(),
                "title": job.get("text", ""),
                "location": (job.get("categories") or {}).get("location", "Not specified"),
                "url": job.get("hostedUrl", ""),
                "description": desc,
            })
    elif ats == "ashby":
        url = build_url("api.ashbyhq.com", f"/posting-api/job-board/{slug}", "includeCompensation=false")
        data = fetch_json(url, f"ashby:{slug}")
        for job in (data or {}).get("jobs", []):
            normalized.append({
                "job_id": f"AB-{slug}-{job['id']}",
                "company": slug.replace("-", " ").title(),
                "title": job.get("title", ""),
                "location": job.get("location", "Not specified"),
                "url": job.get("jobUrl", ""),
                "description": strip_html(
                    job.get("descriptionHtml", "") or job.get("descriptionPlain", "")
                ),
            })
    return normalized


def fetch_single_web_query(app_id: str, app_key: str, query: str) -> list[dict]:
    qs = urllib.parse.urlencode({
        "app_id": app_id,
        "app_key": app_key,
        "what": query,
        "where": "Bangalore",
        "results_per_page": 25,
        "content-type": "application/json",
    })
    url = build_url("api.adzuna.com", "/v1/api/jobs/in/search/1", qs)
    data = fetch_json(url, f"web:{query}")
    results = []
    for item in (data or {}).get("results", []):
        results.append({
            "job_id": f"WEB-{item.get('id')}",
            "company": (item.get("company") or {}).get("display_name", "Unknown Company"),
            "title": strip_html(item.get("title", "")),
            "location": (item.get("location") or {}).get("display_name", "Bangalore"),
            "url": item.get("redirect_url", ""),
            "description": strip_html(item.get("description", "")),
        })
    return results


def purge_stale_rows(conn) -> int:
    clauses = [
        "(lower(location) NOT LIKE '%bangalore%' AND lower(location) NOT LIKE '%bengaluru%')",
    ]
    # Keep trailing spaces: stripping "sr " to "sr" would also delete "SRE" roles
    for word in (*SENIOR_TITLE_WORDS, *NON_TECH_TITLE_WORDS):
        clauses.append(f"lower(title) LIKE '%{word}%'")
    sql = f"DELETE FROM job_queue WHERE {' OR '.join(clauses)};"
    with conn:
        cur = conn.execute(sql)
    return cur.rowcount


def run_live_sync(purge_stale: bool = False) -> None:
    resume = json.loads(RESUME_PATH.read_text(encoding="utf-8")) if RESUME_PATH.exists() else {}
    raw_skills = resume.get("skills", [])
    gate_skills = list(dict.fromkeys(raw_skills + CORE_SKILL_FALLBACKS))
    score_skills = raw_skills if raw_skills else gate_skills

    config = json.loads(COMPANIES_PATH.read_text(encoding="utf-8")) if COMPANIES_PATH.exists() else {}
    boards = normalize_boards(config)
    app_id = os.getenv("ADZUNA_APP_ID", "").strip()
    app_key = os.getenv("ADZUNA_APP_KEY", "").strip()

    print(f"Fetching {len(boards)} company boards + web search (max {FETCH_TIMEOUT_SECONDS}s)...")
    all_jobs: list[dict] = []

    pool = ThreadPoolExecutor(max_workers=12, thread_name_prefix="copilot-fetch")
    future_to_label = {}

    # Web queries go first so slow company boards cannot starve them
    if app_id and app_key:
        for query in WEB_SEARCH_QUERIES:
            future_to_label[pool.submit(fetch_single_web_query, app_id, app_key, query)] = f"web:{query}"
    else:
        print("Info: Set ADZUNA_APP_ID & ADZUNA_APP_KEY to also search across the entire web.")

    for ats, slug in boards:
        future_to_label[pool.submit(fetch_board_jobs, ats, slug)] = f"{ats}:{slug}"

    try:
        for future in as_completed(future_to_label, timeout=FETCH_TIMEOUT_SECONDS):
            label = future_to_label[future]
            try:
                items = future.result() or []
                all_jobs.extend(items)
                print(f"  [Done] {label} ({len(items)} jobs)")
            except Exception as e:
                print(f"  [Skip] {label}: {e}")
    except FuturesTimeoutError:
        slow = [lbl for fut, lbl in future_to_label.items() if not fut.done()]
        print(f"  [Timeout] Skipped slow sources: {', '.join(slow)}")
    except KeyboardInterrupt:
        print("\nInterrupted; finishing DB writes...")
    finally:
        # Cancel queued futures and avoid blocking on hung sockets at interpreter exit
        pool.shutdown(wait=False, cancel_futures=True)

    # The same Adzuna job can come back from several queries
    all_jobs = list({job["job_id"]: job for job in all_jobs}.values())

    stats = {"fetched": len(all_jobs), "bangalore": 0, "fit_ok": 0, "skill_ok": 0, "new": 0, "web_saved": 0}

    with get_connection() as conn:
        init_db(conn)
        if purge_stale:
            removed = purge_stale_rows(conn)
            print(f"Purged {removed} stale row(s) from SQLite.")

        for job in all_jobs:
            if not is_bangalore_location(job["location"]):
                continue
            stats["bangalore"] += 1

            if not is_relevant_and_fit(job["title"], job["description"]):
                continue
            stats["fit_ok"] += 1

            jd_text = f"{job['title']} {job['description']}"
            is_web = job["job_id"].startswith("WEB-")
            # Adzuna only returns a snippet, so don't require a skill match there
            gate_scored = score_job(gate_skills, jd_text)
            if not is_web and len(gate_scored.get("matched_skills", [])) < MIN_MATCHED_SKILLS:
                continue
            stats["skill_ok"] += 1

            scored = score_job(score_skills, jd_text)
            state = upsert_job(conn, {**job, **scored})
            if is_web:
                stats["web_saved"] += 1
            if state == "NEW":
                stats["new"] += 1

        print(
            f"\nSummary: Fetched={stats['fetched']} | Bangalore={stats['bangalore']} "
            f"| <=3 Yrs & Tech Fit={stats['fit_ok']} | Passed Skill Gate={stats['skill_ok']} "
            f"| From Web={stats['web_saved']} | New Saved={stats['new']}"
        )
        for row in list_jobs(conn)[:15]:
            print(f"[{row['match_score']}%] {row['company']} — {row['title']} ({row['location']})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Fetch live jobs into SQLite queue")
    parser.add_argument(
        "--purge-stale",
        action="store_true",
        help="Remove previously saved non-Bangalore, senior, or non-tech rows before syncing",
    )
    args = parser.parse_args()
    run_live_sync(purge_stale=args.purge_stale)