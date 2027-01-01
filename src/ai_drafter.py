import json
import os
import urllib.error
import urllib.request
from pathlib import Path

MY_RESUME_PATH = Path("data/my_resume.json")
SAMPLE_RESUME_PATH = Path("data/sample_resume.json")
RESUME_PATH = MY_RESUME_PATH if MY_RESUME_PATH.exists() else SAMPLE_RESUME_PATH


def _offline_packet(resume: dict, job: dict) -> dict:
    skills = ", ".join(resume.get("skills", []))
    matched = job.get("matched_skills") or skills
    jd_excerpt = (job.get("description") or "")[:600]
    ats_resume = (
        f"{resume.get('name', 'Candidate')}\n"
        f"Target Role: {job['title']} ({job['company']})\n\n"
        f"SUMMARY\n"
        f"Support engineer with {resume.get('experience_years', 1.5)}+ years troubleshooting REST APIs, "
        f"SQL logs, and customer integrations. Aligned keywords: {matched}.\n\n"
        f"CORE SKILLS (ATS)\n"
        f"{skills}\n\n"
        f"JD FOCUS AREAS TO MIRROR (VERIFY BEFORE SUBMITTING)\n"
        f"{jd_excerpt}\n"
    )
    cover_letter = (
        f"Hi {job['company']} Hiring Team,\n\n"
        f"I am applying for the {job['title']} role in {job['location']}. "
        f"My background in API debugging, SQL log analysis, and customer escalations aligns directly "
        f"with this position, and I would welcome the opportunity to contribute.\n\n"
        f"Best regards,\n{resume.get('name', 'Candidate')}"
    )
    return {"ats_resume": ats_resume, "cover_letter": cover_letter}


def generate_application_packet(job: dict) -> dict:
    resume = json.loads(RESUME_PATH.read_text(encoding="utf-8")) if RESUME_PATH.exists() else {}
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        return _offline_packet(resume, job)

    prompt = (
        "You are a resume and career assistant. Using ONLY facts present in the candidate profile "
        "and the job description below (never invent companies, degrees, or metrics), return STRICT JSON "
        "with two keys: \"ats_resume\" and \"cover_letter\".\n"
        "- \"ats_resume\": plain-text ATS-friendly resume tailored to the JD, incorporating relevant "
        "JD keywords and key points naturally.\n"
        "- \"cover_letter\": concise 3-4 sentence cover letter tailored to the role.\n\n"
        f"CANDIDATE PROFILE:\n{json.dumps(resume)}\n\n"
        f"JOB: {job['company']} — {job['title']} ({job['location']})\n"
        f"JD:\n{(job.get('description') or '')[:4000]}"
    )

    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-2.5-flash:generateContent?key={api_key}"
    )
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json"},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
        parsed = json.loads(raw_text)
        return {
            "ats_resume": str(parsed.get("ats_resume", "")).strip(),
            "cover_letter": str(parsed.get("cover_letter", "")).strip(),
        }
    except (urllib.error.HTTPError, KeyError, ValueError, Exception):
        return _offline_packet(resume, job)
