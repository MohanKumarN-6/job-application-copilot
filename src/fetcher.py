import html
import json
import re
import urllib.error
import urllib.request
from pathlib import Path

from matcher import score_job
from queue_db import get_connection, init_db, list_jobs, upsert_job

RESUME_PATH = Path("data/sample_resume.json")

# Add any company Greenhouse board tokens you want to track
# (You can find a company's token from its boards.greenhouse.io/<token> URL)
GREENHOUSE_BOARDS = [
    "appsflyer",
    "razorpay",
    "stripe",
    "postman",
]

ROLE_KEYWORDS = (
    "support engineer",
    "technical support",
    "api support",
    "customer engineer",
    "solutions engineer",
)


def strip_html(raw_html: str) -> str:
    text = html.unescape(raw_html or "")
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def fetch_greenhouse_jobs(board_token: str) -> list[dict]:
    url = f"https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs?content=true"
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "job-application-copilot/1.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data.get("jobs", [])
    except urllib.error.HTTPError as e:
        print(f"  [Skip] {board_token}: HTTP {e.code}")
        return []
    except Exception as e:
        print(f"  [Skip] {board_token}: {e}")
        return []


def is_target_role(title: str) -> bool:
    t = title.lower()
    return any(keyword in t for keyword in ROLE_KEYWORDS)


def generate_suggestion(row: dict) -> str:
    score = row["match_score"]
    matched = row["matched_skills"]
    missing = row["missing_skills"]

    if score >= 50:
        priority = "HIGH PRIORITY — Apply today"
    elif score >= 25:
        priority = "MEDIUM — Good fit if location matches"
    else:
        priority = "LOW — Check JD before spending time"

    tips = []
    if matched:
        tips.append(f"Highlight these on top of your resume: {matched}")
    if missing:
        top_missing = ", ".join(missing.split(", ")[:3])
        tips.append(f"Consider adding/mentioning if you know them: {top_missing}")
    return f"{priority} | " + " ; ".join(tips)


def run_live_sync() -> None:
    resume = json.loads(RESUME_PATH.read_text(encoding="utf-8"))
    skills = resume.get("skills", [])

    total_saved = 0
    with get_connection() as conn:
        init_db(conn)

        for token in GREENHOUSE_BOARDS:
            print(f"Fetching public jobs from Greenhouse board: {token}...")
            jobs = fetch_greenhouse_jobs(token)
            for job in jobs:
                title = job.get("title", "")
                if not is_target_role(title):
                    continue

                description = strip_html(job.get("content", ""))
                scored = score_job(skills, f"{title} {description}")
                location = (job.get("location") or {}).get("name", "Not specified")

                upsert_job(
                    conn,
                    {
                        "job_id": f"GH-{token}-{job['id']}",
                        "company": token.title(),
                        "title": title,
                        "location": location,
                        "url": job.get("absolute_url", ""),
                        **scored,
                    },
                )
                total_saved += 1

        print(f"\nSaved/updated {total_saved} matching role(s) in SQLite.\n")
        print("=== Top Suggestions ===")
        for row in list_jobs(conn)[:10]:
            print(
                f"[{row['match_score']}%] {row['company']} — {row['title']} ({row['location']})\n"
                f"  Suggestion: {generate_suggestion(row)}\n"
                f"  Apply URL : {row['url']}\n"
            )


if __name__ == "__main__":
    run_live_sync()
