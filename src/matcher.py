import json
from pathlib import Path
import re

from queue_db import get_connection, init_db, list_jobs, upsert_job

RESUME_PATH = Path("data/sample_resume.json")
JOBS_PATH = Path("data/jobs_feed.json")



def score_job(resume_skills: list[str], description: str) -> dict:
    jd_lower = description.lower()
    matched = [
        skill for skill in resume_skills
        if re.search(rf"\b{re.escape(skill.lower())}\b", jd_lower)
    ]
    missing = [skill for skill in resume_skills if skill not in matched]
    score = round((len(matched) / max(len(resume_skills), 1)) * 100, 1)
    return {
        "match_score": score,
        "matched_skills": matched,
        "missing_skills": missing,
    }


def run_pipeline() -> None:
    resume = json.loads(RESUME_PATH.read_text(encoding="utf-8"))
    jobs = json.loads(JOBS_PATH.read_text(encoding="utf-8"))
    skills = resume.get("skills", [])

    with get_connection() as conn:
        init_db(conn)
        for job in jobs:
            scored = score_job(skills, job.get("description", ""))
            upsert_job(conn, {**job, **scored})

        print("=== Job Review Queue ===")
        for row in list_jobs(conn):
            print(
                f"[{row['status']}] {row['company']} — {row['title']} "
                f"({row['match_score']}% match)\n"
                f"  Matched: {row['matched_skills'] or 'None'}\n"
                f"  Link   : {row['url']}\n"
            )


if __name__ == "__main__":
    run_pipeline()
