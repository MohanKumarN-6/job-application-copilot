# Job Application Copilot (Bangalore Edition)

A lightweight, zero-dependency Python job-hunting assistant that aggregates open roles from multiple public ATS platforms, filters for **Bengaluru/Bangalore** technical roles matching your experience level, tracks application states in SQLite, and generates tailored **ATS-friendly resumes and cover letters** on demand using the Gemini API.

---

## Features

- **Multi-ATS Discovery (`src/fetcher.py`)**: Fetches live roles in parallel from **Greenhouse**, **Lever**, and **Ashby** public job boards configured in `config/companies.json` (plus optional **Adzuna** web search via API keys).
- **Strict Bangalore & Experience Filtering**: Keeps only Bengaluru/Bangalore roles, blocks senior/staff/non-technical titles, and filters out jobs exceeding your target years of experience (`MAX_YEARS_ALLOWED`).
- **Word-Boundary Skill Matching (`src/matcher.py`)**: Scores job descriptions accurately against your resume skills without false substring matches.
- **Persistent SQLite State Machine (`src/queue_db.py`)**: Tracks jobs across daily syncs using `PENDING`, `APPLIED`, and `SKIPPED` statuses—re-runs never overwrite your decisions or resurrect skipped roles.
- **Local Web Dashboard (`src/web_ui.py`)**:
  - `/` — Pending Bangalore job suggestions with one-click **Prepare Resume**, **Apply ↗**, **Applied**, and **Skip** actions.
  - `/applied` — Separate tracker for roles you have already applied to.
  - `/prepare?id=<job_id>` — View the full JD and generate/save a tailored ATS resume and cover letter.
- **On-Demand AI Tailoring (`src/ai_drafter.py`)**: Uses `gemini-2.5-flash` (with an automatic offline fallback) grounded in your private `data/my_resume.json` (falls back to `data/sample_resume.json`).
- **Daily Automation (`run_daily_sync.bat`)**: Ready for Windows Task Scheduler to sync fresh roles daily and log output to `logs/daily_sync.log`.

---

## Project Structure

```text
job-application-copilot/
├── config/
│   └── companies.json       # Greenhouse, Lever, and Ashby board slugs
├── data/
│   ├── sample_resume.json   # Safe template committed to Git
│   ├── my_resume.json       # Your real resume (git-ignored)
│   └── copilot.db           # SQLite database (auto-created, git-ignored)
├── logs/
│   └── daily_sync.log       # Output from scheduled syncs
├── src/
│   ├── fetcher.py           # Parallel multi-ATS job fetcher & filter
│   ├── matcher.py           # Word-boundary skill scoring
│   ├── queue_db.py          # SQLite schema, migrations & state helpers
│   ├── ai_drafter.py        # Gemini API resume & cover-letter generator
│   ├── web_ui.py            # Local HTTP dashboard (zero external deps)
│   └── cli.py               # Optional CLI for listing/updating jobs
├── run_daily_sync.bat       # Windows Task Scheduler runner
├── .gitignore
└── README.md
